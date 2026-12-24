"""Copias de seguridad consistentes y restauración verificada del proyecto.

Mantiene una instantánea viva en ``respaldos/actual/`` (copia caliente de SQLite,
documentos de cada expediente, plantilla institucional y manifiesto con huellas SHA-256)
y genera paquetes ``.zip`` rotados e importables para reconstruir un contrato puntual o
todo el proyecto sin pérdida de información.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any

from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.modelos import (
    BitacoraModificaciones,
    Expediente,
    Hallazgo,
    InformeSupervision,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import GestionPagosContrato
from app.puertos.repositorio import AnalisisGuardado
from app.servicios.huellas import sha256_archivo, sha256_bytes
from app.servicios.ingesta import (
    CARPETA_ENTREGAS,
    CARPETA_FUENTES,
    CARPETA_MODIFICACION,
    CARPETA_SALIDAS,
    Expedientes,
    _limite_entero_entorno,
    nombre_seguro,
)

# Lo que la restauración acepta. Si el proyecto crece más, ``estado()`` lo avisa: una copia que
# no se puede restaurar no sirve. Se amplían por entorno según la memoria del servidor.
MAX_ARCHIVOS_RESPALDO = _limite_entero_entorno("SUPERVISION_MAX_ARCHIVOS_RESPALDO", 5000)
MAX_BYTES_RESPALDO = _limite_entero_entorno(
    "SUPERVISION_MAX_BYTES_RESPALDO", 500 * 1024 * 1024
)  # 500 MB
# El reloj del disco puede ir un poco por delante del reloj del proceso.
TOLERANCIA_RELOJ_SEG = 60.0

_MENSAJE_LIMITE = (
    f"El paquete de respaldo supera los {MAX_BYTES_RESPALDO // (1024 * 1024)} MB permitidos."
)

_REGISTRO = logging.getLogger("supervision.respaldos")


def _validar_entrada_zip(nombre_entrada: str) -> tuple[str, ...]:
    normalizada = nombre_entrada.replace("\\", "/")
    if normalizada.startswith("/") or re.match(r"^[A-Za-z]:", normalizada):
        raise ValueError(f"Ruta no permitida dentro del respaldo: {nombre_entrada}")
    partes = tuple(p for p in PurePosixPath(normalizada).parts if p not in ("", "."))
    if not partes or any(p == ".." for p in partes):
        raise ValueError(f"Ruta transversal no permitida dentro del respaldo: {nombre_entrada}")
    return partes


def _escribir_json(ruta: str, datos: Any) -> None:
    """Escribe el archivo completo o ninguno: un corte no deja un JSON a medias."""
    provisional = f"{ruta}.tmp"
    with open(provisional, "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2)
    os.replace(provisional, ruta)


def _copiar_si_cambia(origen: str, destino: str) -> None:
    """Copia el archivo solo si cambió de tamaño o de fecha.

    El recorrido va por el almacén vivo mientras la aplicación lo sigue usando, así que un
    archivo que ``os.walk`` acaba de listar puede estar borrado cuando se va a leer. Esa
    carrera no debe tumbar el respaldo: se omite el archivo y la próxima sincronización
    refleja la baja.
    """
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    try:
        if os.path.isfile(destino):
            est_orig = os.stat(origen)
            est_dest = os.stat(destino)
            if (
                est_orig.st_size == est_dest.st_size
                and int(est_orig.st_mtime) == int(est_dest.st_mtime)
            ):
                return
        shutil.copy2(origen, destino)
    except FileNotFoundError:
        return


@dataclass
class ServicioRespaldos:
    """Gestiona instantáneas automáticas y paquetes de reconstrucción."""

    raiz: str = "respaldos"
    max_instantaneas: int = 5
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _turno: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _instantanea_reservada: float | None = field(default=None, init=False, repr=False)
    _ultimo_error: str = field(default="", init=False, repr=False)
    _ultimo_error_utc: str = field(default="", init=False, repr=False)

    @property
    def carpeta_actual(self) -> str:
        return os.path.join(self.raiz, "actual")

    @property
    def carpeta_instantaneas(self) -> str:
        return os.path.join(self.raiz, "instantaneas")

    def sincronizar(
        self,
        repositorio: Any,
        expedientes: Expedientes,
        ruta_plantilla: str = "",
        ruta_ipc: str = "",
        crear_instantanea_zip: bool = False,
    ) -> dict[str, Any]:
        """Sincroniza ``respaldos/actual/`` y opcionalmente guarda un ``.zip`` rotado.

        Si falla, el motivo queda en el registro y en ``estado()`` hasta que una copia salga
        bien: un respaldo que falla callado se descubre el día que hace falta.
        """
        with self._lock:
            try:
                self._sincronizar_sin_lock(
                    repositorio, expedientes, ruta_plantilla, ruta_ipc, crear_instantanea_zip
                )
            except Exception as error:
                self._ultimo_error = getattr(error, "strerror", None) or str(error) or type(error).__name__
                self._ultimo_error_utc = datetime.now(timezone.utc).isoformat()
                _REGISTRO.exception("No se pudo sincronizar la copia de seguridad.")
                raise
            self._ultimo_error = self._ultimo_error_utc = ""
            return self._estado_sin_lock()

    def _sincronizar_sin_lock(
        self,
        repositorio: Any,
        expedientes: Expedientes,
        ruta_plantilla: str,
        ruta_ipc: str,
        crear_instantanea_zip: bool,
    ) -> None:
        inicio = datetime.now(timezone.utc).isoformat()
        actual = self.carpeta_actual
        os.makedirs(actual, exist_ok=True)

        # 1. Base de datos consistente
        ruta_db_respaldo = os.path.join(actual, "supervision.db")
        if hasattr(repositorio, "copia_seguridad_en"):
            repositorio.copia_seguridad_en(ruta_db_respaldo)
        else:
            if hasattr(repositorio, "obtener_todos"):
                completos = repositorio.obtener_todos()
            else:
                completos = tuple(
                    repositorio.obtener(item.identificador)
                    for item in repositorio.listar(limite=0)
                )
            registros = [
                self._serializar_analisis(completo)
                for completo in completos
                if completo is not None
            ]
            _escribir_json(os.path.join(actual, "analisis.json"), registros)
            if hasattr(repositorio, "exportar_cuentas"):
                _escribir_json(
                    os.path.join(actual, "cuentas.json"), repositorio.exportar_cuentas()
                )

        # 2. Expedientes en almacén
        destino_exp = os.path.join(actual, "expedientes")
        os.makedirs(destino_exp, exist_ok=True)
        carpetas_activas = set(expedientes.listar_carpetas())

        for existente in list(os.listdir(destino_exp)):
            if existente not in carpetas_activas:
                ruta_obsoleta = os.path.join(destino_exp, existente)
                if os.path.isdir(ruta_obsoleta):
                    shutil.rmtree(ruta_obsoleta)

        for carpeta in sorted(carpetas_activas):
            origen_carpeta = expedientes.ruta(carpeta)
            dest_carpeta = os.path.join(destino_exp, carpeta)
            self._sincronizar_arbol(origen_carpeta, dest_carpeta)

        # 3. Activos de construcción esenciales (plantilla e IPC si existen)
        if ruta_plantilla and os.path.isfile(ruta_plantilla):
            _copiar_si_cambia(
                ruta_plantilla,
                os.path.join(actual, "plantillas", os.path.basename(ruta_plantilla)),
            )
        if ruta_ipc and os.path.isfile(ruta_ipc):
            _copiar_si_cambia(
                ruta_ipc,
                os.path.join(actual, "datos", os.path.basename(ruta_ipc)),
            )

        # 4. Manifiesto con huellas SHA-256
        manifiesto = self._generar_manifiesto(actual, repositorio)
        # La fecha es la del inicio: lo que cambió mientras se copiaba no quedó respaldado.
        manifiesto["fecha_utc"] = inicio
        _escribir_json(os.path.join(actual, "manifiesto.json"), manifiesto)

        if crear_instantanea_zip:
            self._crear_instantanea_zip(actual)

    def instantanea_vencida(self, intervalo_segundos: float) -> bool:
        """Dice si toca una instantánea ``.zip`` automática y, cuando toca, reserva el turno.

        La copia caliente de ``respaldos/actual/`` se sincroniza en cada mutación y cuesta
        poco: copia solo lo que cambió. La instantánea comprimida es otra cosa, porque
        recomprime el árbol completo, de modo que su costo crece con lo que pese el
        proyecto. Tomar una por cada análisis no ensancha la ventana de recuperación: con
        cinco paquetes rotados, uno por análisis cubre los últimos cinco análisis, es
        decir unos minutos de trabajo. Con cadencia, esos mismos cinco paquetes cubren la
        jornada, y el disco queda libre para atender al supervisor.

        El turno se reserva dentro de un cerrojo corto —no el de la sincronización, que se
        sostiene mientras dura la copia— para que dos peticiones seguidas no pidan dos
        instantáneas del mismo estado.
        """
        if intervalo_segundos <= 0:
            return True
        ahora = time.time()
        with self._turno:
            ultima = self._instantanea_reservada
            if ultima is None:
                ultima = self._momento_ultima_instantanea()
            if ultima is not None and -TOLERANCIA_RELOJ_SEG <= ahora - ultima < intervalo_segundos:
                return False
            self._instantanea_reservada = ahora
            return True

    def _momento_ultima_instantanea(self) -> float | None:
        """Fecha de la instantánea más reciente en disco, o ``None`` si no hay ninguna."""
        carpeta = self.carpeta_instantaneas
        if not os.path.isdir(carpeta):
            return None
        momentos = [
            os.path.getmtime(os.path.join(carpeta, nombre))
            for nombre in os.listdir(carpeta)
            if nombre.endswith(".zip")
        ]
        return max(momentos) if momentos else None

    def _sincronizar_arbol(self, origen: str, destino: str) -> None:
        os.makedirs(destino, exist_ok=True)
        esperados: set[str] = set()
        for raiz, _, nombres in os.walk(origen):
            rel = os.path.relpath(raiz, origen)
            for nombre in nombres:
                # Los «.tmp» son escrituras atómicas a medio camino: «guardar_inventario»
                # crea uno y lo renombra enseguida. Copiarlos era una carrera perdida —el
                # archivo ya no estaba cuando «shutil.copy2» lo abría, y «POST
                # /api/respaldos/crear» moría con FileNotFoundError—, y además no describen
                # ningún estado. El manifiesto y el paquete .zip ya los saltaban; aquí
                # faltaba, que es donde empieza la copia caliente.
                if nombre.endswith(".tmp"):
                    continue
                ruta_orig = os.path.join(raiz, nombre)
                ruta_rel = nombre if rel == "." else os.path.join(rel, nombre)
                esperados.add(ruta_rel)
                _copiar_si_cambia(ruta_orig, os.path.join(destino, ruta_rel))

        for raiz, dirs, nombres in os.walk(destino, topdown=False):
            rel = os.path.relpath(raiz, destino)
            for nombre in nombres:
                ruta_rel = nombre if rel == "." else os.path.join(rel, nombre)
                if ruta_rel not in esperados:
                    os.remove(os.path.join(raiz, nombre))
            if rel != "." and not os.listdir(raiz):
                os.rmdir(raiz)

    @staticmethod
    def _huellas_previas(carpeta_actual: str) -> dict[str, tuple[int, int, str]]:
        """Indexa las huellas del manifiesto previo por ruta para evitar rehashear archivos intactos."""
        ruta_manifiesto = os.path.join(carpeta_actual, "manifiesto.json")
        if not os.path.isfile(ruta_manifiesto):
            return {}
        try:
            with open(ruta_manifiesto, encoding="utf-8") as archivo:
                previo = json.load(archivo)
        except Exception:
            return {}
        indice: dict[str, tuple[int, int, str]] = {}
        for entrada in previo.get("archivos") or []:
            ruta = str(entrada.get("ruta") or "")
            huella = str(entrada.get("sha256") or "")
            tamano = entrada.get("bytes")
            mtime_ns = entrada.get("mtime_ns")
            if ruta and huella and isinstance(tamano, int) and isinstance(mtime_ns, int):
                indice[ruta] = (tamano, mtime_ns, huella)
        return indice

    def _generar_manifiesto(self, carpeta_actual: str, repositorio: Any) -> dict[str, Any]:
        previos = self._huellas_previas(carpeta_actual)
        archivos: list[dict[str, Any]] = []
        total_bytes = 0
        for raiz, _, nombres in os.walk(carpeta_actual):
            for nombre in sorted(nombres):
                ruta = os.path.join(raiz, nombre)
                rel = os.path.relpath(ruta, carpeta_actual).replace("\\", "/")
                if rel == "manifiesto.json" or nombre.endswith(".tmp"):
                    continue
                estado_archivo = os.stat(ruta)
                tamano = estado_archivo.st_size
                mtime_ns = estado_archivo.st_mtime_ns
                total_bytes += tamano
                anterior = previos.get(rel)
                if (
                    rel != "supervision.db"
                    and anterior is not None
                    and anterior[0] == tamano
                    and anterior[1] == mtime_ns
                ):
                    huella = anterior[2]
                else:
                    huella = sha256_archivo(ruta)
                archivos.append(
                    {
                        "ruta": rel,
                        "bytes": tamano,
                        "mtime_ns": mtime_ns,
                        "sha256": huella,
                    }
                )
        total_contratos = (
            repositorio.contar()
            if hasattr(repositorio, "contar")
            else len(repositorio.listar(limite=0))
        )
        return {
            "version": 1,
            "tipo": "proyecto",
            "fecha_utc": datetime.now(timezone.utc).isoformat(),
            "total_contratos": total_contratos,
            "total_archivos": len(archivos),
            "total_bytes": total_bytes,
            "archivos": archivos,
        }

    def _crear_instantanea_zip(self, carpeta_actual: str) -> str:
        os.makedirs(self.carpeta_instantaneas, exist_ok=True)
        sello = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        nombre = f"respaldo_{sello}.zip"
        ruta_zip = os.path.join(self.carpeta_instantaneas, nombre)
        indice = 2
        while os.path.exists(ruta_zip):
            ruta_zip = os.path.join(self.carpeta_instantaneas, f"respaldo_{sello}_{indice}.zip")
            indice += 1

        # Se escribe al disco sobre la marcha, y no armando el paquete en memoria: un
        # proyecto de un gigabyte producía un paquete de ese orden dentro del proceso que
        # atiende al supervisor. El archivo provisional se renombra al final, de modo que
        # un corte de energía no deja una instantánea a medias haciéndose pasar por buena.
        provisional = f"{ruta_zip}.tmp"
        try:
            self._escribir_zip_carpeta(carpeta_actual, provisional)
        except BaseException:
            if os.path.isfile(provisional):
                os.remove(provisional)
            raise
        os.replace(provisional, ruta_zip)

        # Rotación: conserva únicamente las N instantáneas más recientes.
        existentes = sorted(
            (
                os.path.join(self.carpeta_instantaneas, n)
                for n in os.listdir(self.carpeta_instantaneas)
                if n.endswith(".zip")
            ),
            key=lambda r: os.path.getmtime(r),
            reverse=True,
        )
        for antigua in existentes[self.max_instantaneas :]:
            os.remove(antigua)
        # La cadencia se cuenta desde la última instantánea real, venga de la rutina o de
        # la que el supervisor pidió a mano.
        with self._turno:
            self._instantanea_reservada = time.time()
        return ruta_zip

    @staticmethod
    def _llenar_zip(zf: zipfile.ZipFile, carpeta: str) -> None:
        """Agrega al paquete cada archivo de la carpeta, con su ruta relativa."""
        for raiz, _, nombres in os.walk(carpeta):
            for nombre in sorted(nombres):
                if nombre.endswith(".tmp"):
                    continue
                ruta = os.path.join(raiz, nombre)
                rel = os.path.relpath(ruta, carpeta).replace("\\", "/")
                zf.write(ruta, arcname=rel)

    @classmethod
    def _escribir_zip_carpeta(cls, carpeta: str, destino: str) -> None:
        """Comprime la carpeta directamente sobre ``destino``, sin pasar por memoria."""
        with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            cls._llenar_zip(zf, carpeta)

    @classmethod
    def _empaquetar_carpeta(cls, carpeta: str) -> bytes:
        """Paquete en memoria, para las descargas que el navegador recibe en la respuesta."""
        bufer = io.BytesIO()
        with zipfile.ZipFile(bufer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            cls._llenar_zip(zf, carpeta)
        return bufer.getvalue()

    def exportar_zip_proyecto(
        self,
        repositorio: Any,
        expedientes: Expedientes,
        ruta_plantilla: str = "",
        ruta_ipc: str = "",
    ) -> bytes:
        """Sincroniza el respaldo vivo y devuelve el paquete ``.zip`` completo del proyecto."""
        self.sincronizar(
            repositorio,
            expedientes,
            ruta_plantilla=ruta_plantilla,
            ruta_ipc=ruta_ipc,
            crear_instantanea_zip=False,
        )
        with self._lock:
            return self._empaquetar_carpeta(self.carpeta_actual)

    def exportar_zip_contrato(
        self, analisis: AnalisisGuardado, ruta_carpeta_expediente: str = ""
    ) -> bytes:
        """Genera un paquete ``.zip`` autocontenido para un contrato puntual."""
        contrato_bytes = json.dumps(
            self._serializar_analisis(analisis), ensure_ascii=False, indent=2
        ).encode("utf-8")

        entradas: list[tuple[str, bytes]] = [("contrato.json", contrato_bytes)]
        if ruta_carpeta_expediente and os.path.isdir(ruta_carpeta_expediente):
            for raiz, _, nombres in os.walk(ruta_carpeta_expediente):
                for nombre in sorted(nombres):
                    ruta = os.path.join(raiz, nombre)
                    rel = os.path.relpath(ruta, ruta_carpeta_expediente).replace("\\", "/")
                    with open(ruta, "rb") as archivo:
                        entradas.append((rel, archivo.read()))

        archivos_manifiesto = [
            {
                "ruta": rel,
                "bytes": len(datos),
                "sha256": sha256_bytes(datos),
            }
            for rel, datos in entradas
        ]
        manifiesto = {
            "version": 1,
            "tipo": "contrato",
            "fecha_utc": datetime.now(timezone.utc).isoformat(),
            "numero_proceso": analisis.numero_proceso,
            "total_archivos": len(archivos_manifiesto),
            "archivos": archivos_manifiesto,
        }

        bufer = io.BytesIO()
        with zipfile.ZipFile(bufer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel, datos in entradas:
                zf.writestr(rel, datos)
            zf.writestr(
                "manifiesto.json",
                json.dumps(manifiesto, ensure_ascii=False, indent=2).encode("utf-8"),
            )
        return bufer.getvalue()

    def restaurar_zip(
        self,
        contenido_zip: bytes,
        repositorio: Any,
        expedientes: Expedientes,
    ) -> dict[str, Any]:
        """Valida huellas SHA-256 y restaura un respaldo completo o de un contrato puntual."""
        if not contenido_zip:
            raise ValueError("El archivo de respaldo está vacío.")
        try:
            zf = zipfile.ZipFile(io.BytesIO(contenido_zip))
        except zipfile.BadZipFile as error:
            raise ValueError("El archivo de respaldo no es un ZIP válido.") from error

        archivos_zip: dict[str, bytes] = {}
        total_bytes = 0
        with zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
            if len(infos) > MAX_ARCHIVOS_RESPALDO:
                raise ValueError("El paquete de respaldo supera el límite de archivos permitidos.")
            for info in infos:
                partes = _validar_entrada_zip(info.filename)
                if info.file_size < 0 or total_bytes + info.file_size > MAX_BYTES_RESPALDO:
                    raise ValueError(_MENSAJE_LIMITE)
                with zf.open(info, "r") as origen:
                    datos = origen.read(MAX_BYTES_RESPALDO - total_bytes + 1)
                total_bytes += len(datos)
                if total_bytes > MAX_BYTES_RESPALDO:
                    raise ValueError(_MENSAJE_LIMITE)
                archivos_zip["/".join(partes)] = datos

        if "manifiesto.json" in archivos_zip:
            self._verificar_manifiesto(archivos_zip)

        if "supervision.db" in archivos_zip or "analisis.json" in archivos_zip:
            return self._restaurar_proyecto(archivos_zip, repositorio, expedientes)
        if "contrato.json" in archivos_zip:
            return self._restaurar_contrato(archivos_zip, repositorio, expedientes)
        raise ValueError(
            "El archivo ZIP no contiene un respaldo reconocido (ni supervision.db ni contrato.json)."
        )

    @staticmethod
    def _verificar_manifiesto(archivos_zip: dict[str, bytes]) -> None:
        try:
            manifiesto = json.loads(archivos_zip["manifiesto.json"].decode("utf-8"))
        except Exception as error:
            raise ValueError("El manifiesto del respaldo está dañado.") from error
        for entrada in manifiesto.get("archivos") or []:
            ruta = str(entrada.get("ruta") or "")
            esperado = str(entrada.get("sha256") or "")
            if ruta not in archivos_zip:
                raise ValueError(f"Falta el archivo «{ruta}» declarado en el manifiesto.")
            if esperado and sha256_bytes(archivos_zip[ruta]) != esperado:
                raise ValueError(f"La verificación SHA-256 falló para «{ruta}».")

    def _restaurar_proyecto(
        self,
        archivos_zip: dict[str, bytes],
        repositorio: Any,
        expedientes: Expedientes,
    ) -> dict[str, Any]:
        archivos_restaurados = 0
        with tempfile.TemporaryDirectory() as tmpdir:
            if "supervision.db" in archivos_zip and hasattr(repositorio, "restaurar_desde"):
                ruta_tmp_db = os.path.join(tmpdir, "supervision.db")
                with open(ruta_tmp_db, "wb") as f:
                    f.write(archivos_zip["supervision.db"])
                repositorio.restaurar_desde(ruta_tmp_db)
            elif "analisis.json" in archivos_zip:
                registros = json.loads(archivos_zip["analisis.json"].decode("utf-8"))
                propietarios: dict[str, str] = {}
                if "cuentas.json" in archivos_zip and hasattr(repositorio, "importar_cuentas"):
                    propietarios = repositorio.importar_cuentas(
                        json.loads(archivos_zip["cuentas.json"].decode("utf-8"))
                    )
                for item in registros:
                    analisis = self._analisis_para_restaurar(item, repositorio)
                    analisis.usuario_id = propietarios.get(analisis.usuario_id, analisis.usuario_id)
                    repositorio.guardar(analisis)

            for rel, datos in archivos_zip.items():
                if not rel.startswith("expedientes/"):
                    continue
                sub = rel[len("expedientes/") :]
                partes = tuple(p for p in sub.split("/") if p)
                if len(partes) < 2:
                    continue
                carpeta_exp = nombre_seguro(partes[0])
                sub_rel = [nombre_seguro(p) for p in partes[1:]]
                destino = os.path.join(expedientes.raiz, carpeta_exp, *sub_rel)
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                with open(destino, "wb") as archivo:
                    archivo.write(datos)
                archivos_restaurados += 1

        contratos = len(repositorio.listar(limite=0))
        return {
            "tipo": "proyecto",
            "contratos_restaurados": contratos,
            "archivos_restaurados": archivos_restaurados,
        }

    def _restaurar_contrato(
        self,
        archivos_zip: dict[str, bytes],
        repositorio: Any,
        expedientes: Expedientes,
    ) -> dict[str, Any]:
        try:
            bruto = json.loads(archivos_zip["contrato.json"].decode("utf-8"))
            analisis = self._analisis_para_restaurar(bruto, repositorio)
        except Exception as error:
            raise ValueError("El archivo contrato.json del respaldo es inválido.") from error

        carpeta = analisis.metadatos.get("carpeta") or expedientes.crear()
        carpeta = nombre_seguro(carpeta)
        analisis.metadatos["carpeta"] = carpeta
        ruta_carpeta = os.path.join(expedientes.raiz, carpeta)
        os.makedirs(ruta_carpeta, exist_ok=True)

        archivos_restaurados = 0
        for rel, datos in archivos_zip.items():
            if rel in {"contrato.json", "manifiesto.json"}:
                continue
            partes = [nombre_seguro(p) for p in rel.split("/") if p]
            if not partes:
                continue
            if partes[0] not in {CARPETA_FUENTES, CARPETA_SALIDAS, CARPETA_MODIFICACION, CARPETA_ENTREGAS}:
                partes = [CARPETA_FUENTES, *partes]
            destino = os.path.join(ruta_carpeta, *partes)
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            with open(destino, "wb") as archivo:
                archivo.write(datos)
            archivos_restaurados += 1

        if analisis.numero_proceso:
            carpeta = expedientes.organizar_carpeta(carpeta, analisis.numero_proceso)
            analisis.metadatos["carpeta"] = carpeta

        clave = repositorio.guardar(analisis)
        return {
            "tipo": "contrato",
            "analisis": clave,
            "carpeta": carpeta,
            "archivos_restaurados": archivos_restaurados,
        }

    def estado(self) -> dict[str, Any]:
        """Devuelve el estado legible del último respaldo e instantáneas disponibles."""
        with self._lock:
            return self._estado_sin_lock()

    def _estado_sin_lock(self) -> dict[str, Any]:
        ruta_manifiesto = os.path.join(self.carpeta_actual, "manifiesto.json")
        manifiesto: dict[str, Any] = {}
        if os.path.isfile(ruta_manifiesto):
            try:
                with open(ruta_manifiesto, encoding="utf-8") as archivo:
                    manifiesto = json.load(archivo)
            except Exception:
                manifiesto = {}

        instantaneas: list[dict[str, Any]] = []
        if os.path.isdir(self.carpeta_instantaneas):
            for nombre in sorted(os.listdir(self.carpeta_instantaneas), reverse=True):
                if not nombre.endswith(".zip"):
                    continue
                ruta = os.path.join(self.carpeta_instantaneas, nombre)
                instantaneas.append(
                    {
                        "nombre": nombre,
                        "bytes": os.path.getsize(ruta),
                        "fecha_utc": datetime.fromtimestamp(
                            os.path.getmtime(ruta), tz=timezone.utc
                        ).isoformat(),
                    }
                )

        return {
            "disponible": bool(manifiesto),
            "carpeta": self.raiz,
            "fecha_utc": manifiesto.get("fecha_utc", ""),
            "total_contratos": manifiesto.get("total_contratos", 0),
            "total_archivos": manifiesto.get("total_archivos", 0),
            "total_bytes": manifiesto.get("total_bytes", 0),
            "instantaneas": instantaneas,
            "excede_limite_restauracion": (
                int(manifiesto.get("total_archivos") or 0) >= MAX_ARCHIVOS_RESPALDO
                or int(manifiesto.get("total_bytes") or 0) > MAX_BYTES_RESPALDO
            ),
            "ultimo_error": self._ultimo_error,
            "ultimo_error_utc": self._ultimo_error_utc,
        }

    def atrasado(self, resumenes: Any) -> bool:
        """Dice si la copia viva es anterior a algún cambio de los contratos dados."""
        estado = self.estado()
        if not estado["disponible"] or estado["total_contratos"] != len(resumenes):
            return True
        try:
            fecha = datetime.fromisoformat(estado["fecha_utc"])
        except ValueError:
            return True
        return any(item.actualizado > fecha for item in resumenes)

    def _analisis_para_restaurar(self, datos: dict[str, Any], repositorio: Any) -> AnalisisGuardado:
        """Reconstruye el análisis sin borrar lo que un paquete antiguo no traía.

        Los paquetes anteriores al 23 de diciembre de 2026 no incluyen los pagos ni el
        propietario. Restaurarlos tal cual vaciaría los del contrato que ya existe.
        """
        analisis = self._deserializar_analisis(datos)
        if "gestion_pagos" in datos and "usuario_id" in datos:
            return analisis
        previo = repositorio.obtener(analisis.identificador) if analisis.identificador else None
        if previo is not None:
            if "gestion_pagos" not in datos:
                analisis.gestion_pagos = previo.gestion_pagos
            if "usuario_id" not in datos:
                analisis.usuario_id = previo.usuario_id
        return analisis

    @staticmethod
    def _serializar_analisis(analisis: AnalisisGuardado) -> dict[str, Any]:
        return {
            "identificador": analisis.identificador,
            "numero_proceso": analisis.numero_proceso,
            "objeto": analisis.objeto,
            "creado": analisis.creado.isoformat(),
            "actualizado": analisis.actualizado.isoformat(),
            "expediente": a_dict(analisis.expediente),
            "informe": a_dict(analisis.informe),
            "hallazgos": a_dict(analisis.hallazgos),
            "sintesis": analisis.sintesis,
            "metadatos": analisis.metadatos,
            "bitacora": a_dict(analisis.bitacora),
            "verificacion_entrega": a_dict(analisis.verificacion_entrega),
            "gestion_pagos": a_dict(analisis.gestion_pagos),
            "usuario_id": analisis.usuario_id,
            "version": int(analisis.version or 1),
        }

    @staticmethod
    def _deserializar_analisis(datos: dict[str, Any]) -> AnalisisGuardado:
        return AnalisisGuardado(
            identificador=str(datos.get("identificador") or ""),
            numero_proceso=str(datos.get("numero_proceso") or ""),
            objeto=str(datos.get("objeto") or ""),
            creado=datetime.fromisoformat(datos["creado"]),
            actualizado=datetime.fromisoformat(datos["actualizado"]),
            expediente=desde_dict(Expediente, datos["expediente"]),
            informe=desde_dict(InformeSupervision, datos["informe"]),
            hallazgos=tuple(desde_dict(Hallazgo, h) for h in (datos.get("hallazgos") or [])),
            sintesis=str(datos.get("sintesis") or ""),
            metadatos=dict(datos.get("metadatos") or {}),
            bitacora=desde_dict(
                BitacoraModificaciones, datos.get("bitacora") or {}
            ),
            verificacion_entrega=desde_dict(
                VerificacionEntrega, datos.get("verificacion_entrega") or {}
            ),
            gestion_pagos=desde_dict(GestionPagosContrato, datos.get("gestion_pagos") or {}),
            usuario_id=str(datos.get("usuario_id") or ""),
            version=max(1, int(datos.get("version") or 1)),
        )
