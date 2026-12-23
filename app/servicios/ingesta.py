"""Ingesta de documentos del expediente.

Recibe archivos, los guarda en una carpeta propia por expediente, los lee y los clasifica.
La detección de tablas, que es la parte costosa, solo se pide para los tipos de documento que
la necesitan.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from collections.abc import Callable, Container, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import Any, IO

import rarfile

from app.adaptadores.clasificador import clasificar, clasificar_por_nombre, requiere_tablas
from app.adaptadores.extractores import leer_documento
from app.dominio.modelos import TipoDocumento
from app.servicios.archivos_en_uso import eliminar_aunque_este_en_uso
from app.servicios.extraccion_campos import DocumentoClasificado
from app.servicios.huellas import sha256_archivo

_RE_SEGURO = re.compile(r"[^A-Za-z0-9ÁÉÍÓÚÑáéíóúñ ._()\-]+")
EXTENSIONES_ADMITIDAS = (
    ".pdf",
    ".docx",
    ".dotx",
    ".xlsx",
    ".xlsm",
    ".xml",
    ".png",
    ".jpg",
    ".jpeg",
)
def _limite_entero_entorno(nombre: str, por_defecto: int) -> int:
    """Lee un límite entero positivo desde una variable de entorno."""
    bruto = (os.environ.get(nombre) or "").strip()
    if not bruto:
        return por_defecto
    try:
        valor = int(bruto)
    except ValueError:
        return por_defecto
    return valor if valor > 0 else por_defecto


MAX_ARCHIVOS_COMPRIMIDO = _limite_entero_entorno("SUPERVISION_MAX_ARCHIVOS_COMPRIMIDO", 200)
MAX_BYTES_COMPRIMIDO = _limite_entero_entorno(
    "SUPERVISION_MAX_BYTES_COMPRIMIDO", 150 * 1024 * 1024
)  # 150 MB
INTENTOS_RENOMBRAR = 10
PAUSA_RENOMBRAR_SEG = 0.1
MAX_ARCHIVOS_ZIP = MAX_ARCHIVOS_COMPRIMIDO
MAX_BYTES_ZIP = MAX_BYTES_COMPRIMIDO
CARPETA_FUENTES = "fuentes"
CARPETA_SALIDAS = "salidas"
# Los Excel de materiales y las facturas de la modificación se guardan aparte: son
# soportes del trámite modificatorio, no documentos del expediente, y no deben entrar a
# la clasificación ni al reanálisis del contrato.
CARPETA_MODIFICACION = "modificacion"
CARPETA_ENTREGAS = "entregas"
EXTENSIONES_MODIFICACION = (
    ".xlsx",
    ".xlsm",
    ".xls",
    ".csv",
    ".tsv",
    ".txt",
    ".pdf",
    ".xml",
    ".png",
    ".jpg",
    ".jpeg",
)
_RE_SLUG_PROYECTO = re.compile(r"[^A-Za-z0-9_-]+")


def nombre_carpeta_proyecto(nombre_proyecto: str) -> str:
    """Normaliza un número de proceso o contrato para usarlo como prefijo de carpeta."""
    limpio = _RE_SLUG_PROYECTO.sub("-", nombre_proyecto.strip()).strip("-_")
    return limpio[:60]


_CARPETAS_SIN_FUENTES = frozenset({CARPETA_SALIDAS, CARPETA_MODIFICACION, CARPETA_ENTREGAS})


def rutas_admitidas(carpeta: str) -> tuple[str, ...]:
    """Archivos admitidos de una carpeta y de sus subcarpetas, en orden de ruta.

    El expediente que descarga el SECOP II llega como una carpeta con subcarpetas: los
    documentos del requerimiento van en una, y los del cierre quedan al lado. Leer solo el
    primer nivel dejaría fuera los estudios previos, el estudio de mercado y el CDP.
    """
    encontrados: list[str] = []
    for raiz, directorios, nombres in os.walk(carpeta):
        directorios[:] = [
            d for d in sorted(directorios) if d not in _CARPETAS_SIN_FUENTES
        ]
        for nombre in sorted(nombres):
            if nombre.lower().endswith(EXTENSIONES_ADMITIDAS):
                encontrados.append(os.path.join(raiz, nombre))
    return tuple(sorted(encontrados))


def nombre_seguro(nombre: str) -> str:
    """Nombre de archivo sin rutas ni caracteres que puedan salirse de la carpeta."""
    base = os.path.basename(nombre.replace("\\", "/"))
    limpio = _RE_SEGURO.sub("_", base).strip()
    return limpio or "documento"


def _validar_ruta_comprimido(
    carpeta: str, nombre_entrada: str, etiqueta: str = "ZIP"
) -> str:
    """Valida que una entrada de un paquete comprimido no escape de la carpeta destino."""
    normalizada = nombre_entrada.replace("\\", "/")
    if normalizada.startswith("/") or re.match(r"^[A-Za-z]:", normalizada):
        raise ValueError(f"Ruta no permitida dentro del {etiqueta}: {nombre_entrada}")
    partes = PurePosixPath(normalizada).parts
    if any(parte == ".." for parte in partes):
        raise ValueError(f"Ruta transversal no permitida dentro del {etiqueta}: {nombre_entrada}")
    raiz_real = os.path.abspath(carpeta)
    objetivo = os.path.abspath(os.path.join(raiz_real, *partes))
    if os.path.commonpath([raiz_real, objetivo]) != raiz_real:
        raise ValueError(f"Ruta fuera de la carpeta del expediente: {nombre_entrada}")
    return nombre_seguro(normalizada)


def _validar_ruta_zip(carpeta: str, nombre_entrada: str) -> str:
    """Compatibilidad para validación de rutas dentro de archivos .zip."""
    return _validar_ruta_comprimido(carpeta, nombre_entrada, etiqueta="ZIP")


def _configurar_herramienta_rar() -> None:
    """Configura la herramienta de extracción RAR (incluyendo ``tar.exe``/``bsdtar`` en Windows)."""
    try:
        rarfile.tool_setup()
        return
    except rarfile.RarCannotExec:
        pass

    candidatos = [shutil.which("bsdtar"), shutil.which("tar")]
    if os.name == "nt":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidatos.append(os.path.join(system_root, "System32", "tar.exe"))

    for candidato in candidatos:
        if not candidato or not os.path.isfile(candidato):
            continue
        try:
            salida = subprocess.run(
                [candidato, "--version"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except OSError:
            continue
        if "bsdtar" in (salida.stdout or "").lower() or "libarchive" in (salida.stdout or "").lower():
            rarfile.BSDTAR_TOOL = candidato
            rarfile.tool_setup(force=True)
            return


def _destino_unico(carpeta: str, nombre: str) -> str:
    """Devuelve una ruta dentro de ``carpeta`` que no sobrescriba archivos previos."""
    limpio = nombre_seguro(nombre)
    existentes = (
        {n.lower() for n in os.listdir(carpeta)} if os.path.isdir(carpeta) else set()
    )
    if limpio.lower() not in existentes:
        return os.path.join(carpeta, limpio)
    base, extension = os.path.splitext(limpio)
    repeticion = 2
    while f"{base} ({repeticion}){extension}".lower() in existentes:
        repeticion += 1
    return os.path.join(carpeta, f"{base} ({repeticion}){extension}")


@dataclass(frozen=True)
class ArchivoRelacionado:
    """Archivo recibido y el nombre del archivo del expediente con el que se relaciona."""

    nombre: str
    existente: str


@dataclass(frozen=True)
class ResultadoCarga:
    """Qué pasó con cada archivo recibido.

    ``versiones`` son archivos guardados con otro nombre porque el suyo ya lo usaba un
    documento de contenido distinto; también aparecen en ``guardados``.
    """

    guardados: tuple[str, ...] = ()
    ya_cargados: tuple[ArchivoRelacionado, ...] = ()
    versiones: tuple[ArchivoRelacionado, ...] = ()
    rechazados: tuple[str, ...] = ()


@dataclass
class Expedientes:
    """Carpeta donde se guardan los documentos cargados, un subdirectorio ordenado por expediente."""

    raiz: str = "almacen"

    def crear(self) -> str:
        """Crea una carpeta nueva con subdirectorio ``fuentes`` y devuelve su identificador."""
        identificador = uuid.uuid4().hex[:12]
        os.makedirs(self._ruta_fuentes(identificador), exist_ok=True)
        return identificador

    def resolver_identificador(self, identificador: str) -> str:
        """Resuelve el nombre real de la carpeta, admitiendo el sufijo corto tras renombrar."""
        limpio = nombre_seguro(identificador)
        directo = os.path.join(self.raiz, limpio)
        if os.path.isdir(directo):
            return limpio
        if "__" not in limpio and os.path.isdir(self.raiz):
            sufijo = f"__{limpio}"
            for entrada in sorted(os.listdir(self.raiz)):
                if entrada.endswith(sufijo) and os.path.isdir(os.path.join(self.raiz, entrada)):
                    return entrada
        return limpio

    def ruta(self, identificador: str) -> str:
        return os.path.join(self.raiz, self.resolver_identificador(identificador))

    def _ruta_fuentes(self, identificador: str) -> str:
        carpeta = self.ruta(identificador)
        fuentes = os.path.join(carpeta, CARPETA_FUENTES)
        if os.path.isdir(fuentes) or not os.path.isdir(carpeta):
            return fuentes
        # Compatibilidad con expedientes previos que guardaban en la raíz de su carpeta.
        return fuentes if not self._archivos_en_carpeta(carpeta) else carpeta

    @staticmethod
    def _archivos_en_carpeta(carpeta: str) -> tuple[str, ...]:
        if not os.path.isdir(carpeta):
            return ()
        encontrados: list[str] = []
        for nombre in sorted(os.listdir(carpeta)):
            if nombre in {CARPETA_SALIDAS, CARPETA_FUENTES, CARPETA_MODIFICACION, CARPETA_ENTREGAS}:
                continue
            if not nombre.lower().endswith(EXTENSIONES_ADMITIDAS):
                continue
            ruta = os.path.join(carpeta, nombre)
            if os.path.isfile(ruta):
                encontrados.append(ruta)
        return tuple(encontrados)

    def existe(self, identificador: str) -> bool:
        return os.path.isdir(self.ruta(identificador))

    def guardar(self, identificador: str, nombre: str, contenido: bytes) -> str:
        """Guarda un archivo del expediente dentro de ``fuentes`` y devuelve su ruta."""
        carpeta = self._ruta_fuentes(identificador)
        os.makedirs(carpeta, exist_ok=True)
        destino = os.path.join(carpeta, nombre_seguro(nombre))
        with open(destino, "wb") as archivo:
            archivo.write(contenido)
        return destino

    def guardar_carga(
        self, identificador: str, nombre: str, contenido: bytes
    ) -> tuple[str, ...]:
        """Guarda un archivo individual o extrae de forma segura un paquete .zip o .rar."""
        if not contenido:
            return ()
        nombre_min = nombre.lower()
        if nombre_min.endswith(".zip"):
            return self.extraer_zip(identificador, contenido)
        if nombre_min.endswith(".rar"):
            return self.extraer_rar(identificador, contenido)
        if not nombre_min.endswith(EXTENSIONES_ADMITIDAS):
            return ()
        carpeta = self._ruta_fuentes(identificador)
        os.makedirs(carpeta, exist_ok=True)
        destino = _destino_unico(carpeta, nombre)
        with open(destino, "wb") as archivo:
            archivo.write(contenido)
        return (destino,)

    @staticmethod
    def _mensaje_limite_bytes(etiqueta: str, max_bytes: int) -> str:
        if max_bytes >= 1024 * 1024:
            return f"El {etiqueta} supera el límite de {max_bytes // (1024 * 1024)} MB descomprimidos."
        return f"El {etiqueta} supera el límite de {max_bytes} bytes descomprimidos."

    def _extraer_comprimido(
        self,
        identificador: str,
        entradas: Iterable[tuple[str, bool, int, Callable[[], IO[bytes]]]],
        *,
        etiqueta: str,
        max_archivos: int,
        max_bytes: int,
    ) -> tuple[str, ...]:
        """Extrae archivos admitidos desde un paquete comprimido controlando ruta, cantidad y tamaño."""
        carpeta = self._ruta_fuentes(identificador)
        os.makedirs(carpeta, exist_ok=True)
        guardados: list[str] = []
        total_bytes = 0
        total_archivos = 0
        for nombre_entrada, es_dir, tamano_declarado, abrir_flujo in entradas:
            if es_dir:
                continue
            normalizada = nombre_entrada.replace("\\", "/")
            if normalizada.startswith("__MACOSX/"):
                continue
            nombre_limpio = _validar_ruta_comprimido(carpeta, nombre_entrada, etiqueta=etiqueta)
            total_archivos += 1
            if total_archivos > max_archivos:
                raise ValueError(
                    f"El {etiqueta} supera el máximo de {max_archivos} archivos permitidos."
                )
            if tamano_declarado < 0 or total_bytes + tamano_declarado > max_bytes:
                raise ValueError(self._mensaje_limite_bytes(etiqueta, max_bytes))
            if not nombre_limpio.lower().endswith(EXTENSIONES_ADMITIDAS):
                continue
            with abrir_flujo() as origen:
                datos = origen.read(max_bytes - total_bytes + 1)
            total_bytes += len(datos)
            if total_bytes > max_bytes:
                raise ValueError(self._mensaje_limite_bytes(etiqueta, max_bytes))
            destino = _destino_unico(carpeta, nombre_limpio)
            with open(destino, "wb") as salida:
                salida.write(datos)
            guardados.append(destino)
        return tuple(guardados)

    def extraer_zip(self, identificador: str, contenido: bytes) -> tuple[str, ...]:
        """Extrae archivos admitidos desde un .zip protegiendo contra zip-slip y zip-bomb."""
        try:
            archivo_zip = zipfile.ZipFile(io.BytesIO(contenido))
        except zipfile.BadZipFile as error:
            raise ValueError("El archivo ZIP está dañado o no es válido.") from error

        with archivo_zip as zf:
            entradas = (
                (
                    info.filename,
                    info.is_dir(),
                    info.file_size,
                    lambda info=info: zf.open(info, "r"),
                )
                for info in zf.infolist()
            )
            return self._extraer_comprimido(
                identificador,
                entradas,
                etiqueta="ZIP",
                max_archivos=MAX_ARCHIVOS_ZIP,
                max_bytes=MAX_BYTES_ZIP,
            )

    def extraer_rar(self, identificador: str, contenido: bytes) -> tuple[str, ...]:
        """Extrae archivos admitidos desde un .rar protegiendo contra rar-slip y rar-bomb."""
        _configurar_herramienta_rar()
        try:
            archivo_rar = rarfile.RarFile(io.BytesIO(contenido))
        except rarfile.PasswordRequired as error:
            raise ValueError(
                "El archivo RAR está protegido con contraseña y no se puede descomprimir."
            ) from error
        except rarfile.RarCannotExec as error:
            raise ValueError(
                "No hay una herramienta de extracción RAR disponible en este entorno."
            ) from error
        except (rarfile.BadRarFile, rarfile.NotRarFile, rarfile.Error) as error:
            raise ValueError("El archivo RAR está dañado o no es válido.") from error

        def _abrir_entrada_rar(rf: rarfile.RarFile, info: rarfile.RarInfo) -> IO[bytes]:
            if info.needs_password():
                raise ValueError(
                    "El archivo RAR está protegido con contraseña y no se puede descomprimir."
                )
            return rf.open(info, "r")

        with archivo_rar as rf:
            try:
                entradas = (
                    (
                        info.filename,
                        info.is_dir(),
                        info.file_size,
                        lambda info=info: _abrir_entrada_rar(rf, info),
                    )
                    for info in rf.infolist()
                )
                return self._extraer_comprimido(
                    identificador,
                    entradas,
                    etiqueta="RAR",
                    max_archivos=MAX_ARCHIVOS_COMPRIMIDO,
                    max_bytes=MAX_BYTES_COMPRIMIDO,
                )
            except rarfile.PasswordRequired as error:
                raise ValueError(
                    "El archivo RAR está protegido con contraseña y no se puede descomprimir."
                ) from error
            except rarfile.RarCannotExec as error:
                raise ValueError(
                    "No hay una herramienta de extracción RAR disponible en este entorno."
                ) from error
            except (rarfile.BadRarFile, rarfile.NotRarFile, rarfile.Error) as error:
                raise ValueError("El archivo RAR está dañado o no es válido.") from error

    def agregar_archivos(
        self, identificador: str, archivos: Iterable[tuple[str, bytes]]
    ) -> ResultadoCarga:
        """Agrega documentos (también .zip y .rar) sin repetir los que ya tiene el expediente.

        Todo se recibe primero en una carpeta temporal: si un paquete viene dañado, el
        expediente queda como estaba.
        """
        if not self.existe(identificador):
            raise FileNotFoundError(f"No existe el expediente {identificador}.")
        with tempfile.TemporaryDirectory(prefix="supervision-carga-") as temporal:
            rutas, rechazados = recibir_archivos(temporal, archivos)
            resultado = self.incorporar(identificador, rutas)
        return replace(resultado, rechazados=rechazados)

    def huellas(self, identificador: str, tamanos: Container[int]) -> dict[str, str]:
        """Huella y nombre de los archivos del expediente que miden uno de esos tamaños."""
        encontradas: dict[str, str] = {}
        for ruta in self.archivos(identificador):
            try:
                if os.path.getsize(ruta) in tamanos:
                    encontradas.setdefault(sha256_archivo(ruta), os.path.basename(ruta))
            except OSError:  # se quitó mientras se comparaba
                continue
        return encontradas

    def incorporar(self, identificador: str, rutas: Sequence[str]) -> ResultadoCarga:
        """Copia al expediente los archivos cuyo contenido todavía no tiene."""
        carpeta = self._ruta_fuentes(identificador)
        os.makedirs(carpeta, exist_ok=True)
        presentes = self.huellas(identificador, {os.path.getsize(ruta) for ruta in rutas})
        guardados: list[str] = []
        ya_cargados: list[ArchivoRelacionado] = []
        versiones: list[ArchivoRelacionado] = []
        try:
            for ruta in rutas:
                nombre = os.path.basename(ruta)
                huella = sha256_archivo(ruta)
                if huella in presentes:
                    ya_cargados.append(ArchivoRelacionado(nombre, presentes[huella]))
                    continue
                destino = _destino_unico(carpeta, nombre)
                guardados.append(destino)
                shutil.copyfile(ruta, destino)
                final = os.path.basename(destino)
                presentes[huella] = final
                if final != nombre:
                    versiones.append(ArchivoRelacionado(nombre, final))
        except OSError:
            for destino in guardados:
                if os.path.exists(destino):
                    os.remove(destino)
            raise
        return ResultadoCarga(tuple(guardados), tuple(ya_cargados), tuple(versiones))

    def copiar_carpeta(self, identificador: str, origen: str) -> tuple[str, ...]:
        """Copia al expediente los archivos admitidos de una carpeta local y sus subcarpetas.

        Los nombres se aplanan en una sola carpeta. Si dos subcarpetas traen el mismo nombre
        de archivo, el segundo recibe un sufijo en lugar de sobrescribir al primero.
        """
        carpeta = self._ruta_fuentes(identificador)
        os.makedirs(carpeta, exist_ok=True)
        guardados: list[str] = []
        for ruta in rutas_admitidas(origen):
            destino = _destino_unico(carpeta, os.path.basename(ruta))
            shutil.copy2(ruta, destino)
            guardados.append(destino)
        return tuple(guardados)

    def organizar_carpeta(self, identificador: str, nombre_proyecto: str) -> str:
        """Renombra la carpeta del expediente con el número de proceso o contrato legible."""
        actual = self.resolver_identificador(identificador)
        if not actual or not os.path.isdir(os.path.join(self.raiz, actual)):
            return actual
        slug = nombre_carpeta_proyecto(nombre_proyecto)
        if not slug:
            return actual
        sufijo = actual.split("__")[-1] if "__" in actual else actual
        nuevo = f"{slug}__{sufijo}"
        if nuevo == actual:
            return actual
        origen = os.path.join(self.raiz, actual)
        destino = os.path.join(self.raiz, nuevo)
        if os.path.exists(destino):
            return actual
        for intento in range(INTENTOS_RENOMBRAR):
            try:
                os.replace(origen, destino)
                return nuevo
            except PermissionError:
                # Windows no renombra una carpeta mientras el respaldo lee uno de sus archivos.
                if intento + 1 < INTENTOS_RENOMBRAR:
                    time.sleep(PAUSA_RENOMBRAR_SEG)
        # El nombre legible es una comodidad: no vale perder por él un análisis terminado.
        return actual

    def listar_carpetas(self) -> tuple[str, ...]:
        """Lista las carpetas reales de expedientes en el almacén (excluye ejemplos)."""
        if not os.path.isdir(self.raiz):
            return ()
        carpetas: list[str] = []
        for nombre in sorted(os.listdir(self.raiz)):
            if nombre in {"ejemplos"} or nombre.startswith("."):
                continue
            ruta = os.path.join(self.raiz, nombre)
            if os.path.isdir(ruta) and self.archivos(nombre):
                carpetas.append(nombre)
        return tuple(carpetas)

    def ruta_salida(self, identificador: str, nombre: str) -> str:
        """Devuelve la ruta de un reporte generado, separado de los archivos fuente."""
        carpeta = os.path.join(self.ruta(identificador), CARPETA_SALIDAS)
        os.makedirs(carpeta, exist_ok=True)
        return os.path.join(carpeta, nombre_seguro(nombre))

    def archivos(self, identificador: str) -> tuple[str, ...]:
        """Lista únicamente los archivos fuente cargados en el expediente."""
        carpeta = self.ruta(identificador)
        if not os.path.isdir(carpeta):
            return ()
        en_fuentes = self._archivos_en_carpeta(os.path.join(carpeta, CARPETA_FUENTES))
        en_raiz = self._archivos_en_carpeta(carpeta)
        vistos = {os.path.basename(r).lower() for r in en_fuentes}
        combinados = list(en_fuentes) + [
            r for r in en_raiz if os.path.basename(r).lower() not in vistos
        ]
        return tuple(sorted(combinados, key=lambda r: os.path.basename(r).lower()))

    def _ruta_modificacion(self, identificador: str) -> str:
        return os.path.join(self.ruta(identificador), CARPETA_MODIFICACION)

    def guardar_fuente_modificacion(
        self, identificador: str, nombre: str, contenido: bytes
    ) -> str:
        """Guarda un soporte de la modificación y devuelve su ruta relativa al expediente.

        Devuelve cadena vacía cuando el archivo viene vacío o su extensión no sirve como
        soporte: así el llamador deja constancia del rechazo en lugar de guardar basura.
        """
        if not contenido:
            return ""
        limpio = nombre_seguro(nombre)
        if not limpio.lower().endswith(EXTENSIONES_MODIFICACION):
            return ""
        carpeta = self._ruta_modificacion(identificador)
        os.makedirs(carpeta, exist_ok=True)
        destino = _destino_unico(carpeta, limpio)
        with open(destino, "wb") as archivo:
            archivo.write(contenido)
        return os.path.join(CARPETA_MODIFICACION, os.path.basename(destino))

    def fuentes_modificacion(self, identificador: str) -> tuple[str, ...]:
        """Rutas de los soportes de la modificación guardados en este expediente."""
        carpeta = self._ruta_modificacion(identificador)
        if not os.path.isdir(carpeta):
            return ()
        encontrados = [
            os.path.join(carpeta, nombre)
            for nombre in sorted(os.listdir(carpeta))
            if nombre.lower().endswith(EXTENSIONES_MODIFICACION)
            and os.path.isfile(os.path.join(carpeta, nombre))
        ]
        return tuple(encontrados)

    def resolver_fuente_modificacion(self, identificador: str, nombre_o_ruta: str) -> str:
        """Resuelve de forma segura la ruta en disco de un archivo asociado a la modificación."""
        carpeta = os.path.abspath(self.ruta(identificador))
        if not os.path.isdir(carpeta):
            return ""
        limpio = nombre_o_ruta.replace("\\", "/").strip("/")
        candidatos: list[tuple[str, str]] = []
        if "/" in limpio:
            base = os.path.abspath(os.path.join(carpeta, os.path.dirname(limpio)))
            archivo = nombre_seguro(os.path.basename(limpio))
            candidatos.append((base, archivo))
        nombre = nombre_seguro(os.path.basename(limpio))
        candidatos.extend(
            [
                (os.path.abspath(self._ruta_modificacion(identificador)), nombre),
                (os.path.abspath(os.path.join(carpeta, CARPETA_FUENTES)), nombre),
                (carpeta, nombre),
            ]
        )
        for base_abs, archivo in candidatos:
            if os.path.commonpath([carpeta, base_abs]) != carpeta:
                continue
            objetivo = os.path.abspath(os.path.join(base_abs, archivo))
            if os.path.commonpath([base_abs, objetivo]) == base_abs and os.path.isfile(objetivo):
                return objetivo
        return ""

    def eliminar_archivo(self, identificador: str, nombre: str) -> bool:
        """Elimina un archivo puntual de la carpeta del expediente."""
        carpeta = os.path.abspath(self.ruta(identificador))
        if not os.path.isdir(carpeta):
            return False
        limpio = nombre_seguro(nombre)
        for base in (os.path.join(carpeta, CARPETA_FUENTES), carpeta):
            base_abs = os.path.abspath(base)
            objetivo = os.path.abspath(os.path.join(base_abs, limpio))
            if os.path.commonpath([base_abs, objetivo]) == base_abs and os.path.isfile(objetivo):
                eliminar_aunque_este_en_uso(objetivo)
                return True
        return False

    def eliminar_fuente_modificacion(
        self, identificador: str, nombre_o_ruta: str
    ) -> str:
        """Elimina un soporte guardado en la carpeta ``modificacion`` del expediente.

        Restringe el borrado estrictamente a ``modificacion/`` para nunca tocar los
        documentos del contrato principal. Devuelve el nombre del archivo eliminado o
        cadena vacía si no existía.
        """
        carpeta = os.path.abspath(self.ruta(identificador))
        if not os.path.isdir(carpeta):
            return ""
        base_mod = os.path.abspath(self._ruta_modificacion(identificador))
        if not os.path.isdir(base_mod):
            return ""
        limpio = nombre_o_ruta.replace("\\", "/").strip("/")
        nombre = nombre_seguro(os.path.basename(limpio))
        if not nombre:
            return ""
        objetivo = os.path.abspath(os.path.join(base_mod, nombre))
        if os.path.commonpath([base_mod, objetivo]) == base_mod and os.path.isfile(objetivo):
            eliminar_aunque_este_en_uso(objetivo)
            return os.path.basename(objetivo)
        return ""

    def limpiar_fuentes_modificacion(self, identificador: str) -> tuple[str, ...]:
        """Elimina todos los soportes de la carpeta ``modificacion`` del expediente."""
        eliminados: list[str] = []
        for ruta in self.fuentes_modificacion(identificador):
            if os.path.isfile(ruta):
                eliminar_aunque_este_en_uso(ruta)
                eliminados.append(os.path.basename(ruta))
        return tuple(eliminados)

    @staticmethod
    def _reintentar_solo_lectura(funcion, ruta: str, _error) -> None:
        """Quita el atributo de solo lectura en Windows y reintenta la operación."""
        try:
            os.chmod(ruta, stat.S_IWRITE)
        except OSError:
            pass
        funcion(ruta)

    def eliminar(self, identificador: str) -> bool:
        carpeta = self.ruta(identificador)
        if not os.path.isdir(carpeta):
            return False
        kwargs = (
            {"onexc": self._reintentar_solo_lectura}
            if sys.version_info >= (3, 12)
            else {"onerror": self._reintentar_solo_lectura}
        )
        for intento in range(3):
            try:
                shutil.rmtree(carpeta, **kwargs)
                return True
            except OSError:
                if intento == 2:
                    raise
                time.sleep(0.1)
        return True  # pragma: no cover

    def tamano_carpeta(self, identificador: str) -> int:
        """Suma el tamaño en bytes de todos los archivos dentro de la carpeta del expediente."""
        carpeta = self.ruta(identificador)
        if not os.path.isdir(carpeta):
            return 0
        total = 0
        for raiz, _, nombres in os.walk(carpeta):
            for nombre in nombres:
                try:
                    total += os.path.getsize(os.path.join(raiz, nombre))
                except OSError:
                    continue
        return total

    def carpetas_huerfanas(self, conocidas: set[str]) -> tuple[dict[str, Any], ...]:
        """Lista las carpetas de ``almacen`` que no corresponden a ningún contrato registrado."""
        if not os.path.isdir(self.raiz):
            return ()
        resueltas = {c for c in conocidas if c}
        for c in list(resueltas):
            resueltas.add(self.resolver_identificador(c))
        encontradas: list[dict[str, Any]] = []
        for nombre in sorted(os.listdir(self.raiz)):
            if nombre in {"ejemplos"} or nombre.startswith(".") or nombre in resueltas:
                continue
            ruta = os.path.join(self.raiz, nombre)
            if not os.path.isdir(ruta):
                continue
            archivos = 0
            total_bytes = 0
            for raiz, _, nombres in os.walk(ruta):
                for archivo in nombres:
                    archivos += 1
                    try:
                        total_bytes += os.path.getsize(os.path.join(raiz, archivo))
                    except OSError:
                        continue
            encontradas.append(
                {
                    "carpeta": nombre,
                    "archivos": archivos,
                    "bytes": total_bytes,
                }
            )
        return tuple(encontradas)


def recibir_archivos(
    carpeta: str, archivos: Iterable[tuple[str, bytes]]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Deja en ``carpeta`` los archivos recibidos y devuelve sus rutas y los rechazados."""
    recepcion = Expedientes(raiz=carpeta)
    identificador = recepcion.crear()
    rutas: list[str] = []
    rechazados: list[str] = []
    for nombre, contenido in archivos:
        guardados = recepcion.guardar_carga(identificador, nombre, contenido)
        rutas.extend(guardados)
        if not guardados:
            rechazados.append(nombre_seguro(nombre))
    return tuple(rutas), tuple(rechazados)


TIPOS_ALTA_PRECISION_OCR: frozenset[TipoDocumento] = frozenset(
    {TipoDocumento.POLIZA, TipoDocumento.APROBACION_GARANTIA}
)


def clasificar_documentos(
    rutas: tuple[str, ...], tipos_elegidos: dict[str, str] | None = None
) -> tuple[DocumentoClasificado, ...]:
    """Lee y clasifica cada archivo del expediente.

    ``tipos_elegidos`` permite que el supervisor corrija la clasificación desde la interfaz;
    esa elección manda sobre la automática.
    """
    elegidos = tipos_elegidos or {}
    clasificados: list[DocumentoClasificado] = []
    for ruta in rutas:
        nombre = os.path.basename(ruta)
        manual_preliminar = elegidos.get(nombre)
        tipo_preliminar = None
        if manual_preliminar:
            try:
                tipo_preliminar = TipoDocumento(manual_preliminar)
            except ValueError:
                tipo_preliminar = None
        if tipo_preliminar is None:
            tipo_preliminar = clasificar_por_nombre(nombre)

        alta_inicial = tipo_preliminar in TIPOS_ALTA_PRECISION_OCR
        tablas_inicial = bool(tipo_preliminar is not None and requiere_tablas(tipo_preliminar))
        documento = leer_documento(
            ruta, con_tablas=tablas_inicial, alta_precision=alta_inicial
        )
        if documento.error and documento.metadatos.get("sin_capa_texto") != "true":
            clasificados.append(
                DocumentoClasificado(documento, TipoDocumento.DESCONOCIDO, None)
            )
            continue
        if documento.error:
            tipo = clasificar_por_nombre(documento.nombre) or TipoDocumento.DESCONOCIDO
            codigo = None
        else:
            tipo, codigo = clasificar(documento)
        manual = elegidos.get(documento.nombre)
        confirmado = False
        if manual:
            try:
                tipo = TipoDocumento(manual)
                confirmado = True
            except ValueError:
                confirmado = False
        necesita_tablas = requiere_tablas(tipo) and not tablas_inicial
        reintento_desconocido = (
            tipo is TipoDocumento.DESCONOCIDO
            and bool(documento.metadatos.get("paginas_en_imagen"))
        )
        necesita_alta = (
            (tipo in TIPOS_ALTA_PRECISION_OCR) or reintento_desconocido
        ) and not alta_inicial
        if not documento.error and (necesita_tablas or necesita_alta):
            documento = leer_documento(
                ruta,
                con_tablas=tablas_inicial or requiere_tablas(tipo),
                alta_precision=alta_inicial or (tipo in TIPOS_ALTA_PRECISION_OCR) or reintento_desconocido,
            )
            if reintento_desconocido and not confirmado:
                tipo, codigo = clasificar(documento)
        clasificados.append(DocumentoClasificado(documento, tipo, codigo, confirmado))
    return tuple(clasificados)
