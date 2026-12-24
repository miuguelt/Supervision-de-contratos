"""Persistencia del histórico de análisis y expedientes cargados en SQLite.

Guarda cada expediente desde que se cargan sus documentos iniciales, conserva el informe, los
hallazgos y los ítems de precio en un archivo SQLite dentro del volumen persistente, y permite
realizar copias en caliente sin bloquear el servicio.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal

from app.adaptadores.colaboracion_sqlite import (
    ColaboracionSqliteMixin,
    asegurar_columnas_colaboracion_sqlite,
)
from app.adaptadores.serializacion import a_dict, desde_dict
from app.dominio.modelos import (
    BitacoraModificaciones,
    Expediente,
    Hallazgo,
    InformeSupervision,
    VerificacionEntrega,
)
from app.dominio.tramite_pago import GestionPagosContrato
from app.dominio.normalizacion import sin_tildes
from app.puertos.autenticacion import EventoAuditoria, RolUsuario, Usuario
from app.puertos.repositorio import (
    AnalisisGuardado,
    ConflictoVersion,
    PrecioHistorico,
    RepositorioNoDisponible,
    ResumenAnalisis,
)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id               TEXT PRIMARY KEY,
    google_sub       TEXT NOT NULL UNIQUE,
    correo           TEXT NOT NULL,
    nombre           TEXT NOT NULL DEFAULT '',
    rol              TEXT NOT NULL DEFAULT 'supervisor',
    acepto_datos_en  TEXT,
    version_politica TEXT NOT NULL DEFAULT '',
    clave_hash       TEXT NOT NULL DEFAULT '',
    origen           TEXT NOT NULL DEFAULT 'google',
    creado           TEXT NOT NULL,
    ultimo_acceso    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS registro_auditoria (
    id             TEXT PRIMARY KEY,
    usuario_id     TEXT NOT NULL,
    accion         TEXT NOT NULL,
    recurso_tipo   TEXT NOT NULL DEFAULT '',
    recurso_id     TEXT NOT NULL DEFAULT '',
    propietario_id TEXT NOT NULL DEFAULT '',
    detalle        TEXT NOT NULL DEFAULT '',
    creado         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS auditoria_creado_idx
    ON registro_auditoria (creado DESC);

CREATE TABLE IF NOT EXISTS perfiles_supervisor (
    usuario_id   TEXT PRIMARY KEY,
    datos_json   TEXT NOT NULL,
    actualizado  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analisis (
    id               TEXT PRIMARY KEY,
    usuario_id       TEXT NOT NULL DEFAULT '',
    numero_proceso   TEXT NOT NULL DEFAULT '',
    objeto           TEXT NOT NULL DEFAULT '',
    estado           TEXT NOT NULL DEFAULT 'analizado',
    carpeta          TEXT NOT NULL DEFAULT '',
    creado           TEXT NOT NULL,
    actualizado      TEXT NOT NULL,
    valor_adjudicado TEXT,
    expediente       TEXT NOT NULL,
    informe          TEXT NOT NULL,
    hallazgos        TEXT NOT NULL DEFAULT '[]',
    sintesis         TEXT NOT NULL DEFAULT '',
    metadatos        TEXT NOT NULL DEFAULT '{}',
    bitacora         TEXT NOT NULL DEFAULT '{}',
    verificacion_entrega TEXT NOT NULL DEFAULT '{}',
    token_entrega    TEXT NOT NULL DEFAULT '',
    gestion_pagos    TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS analisis_numero_proceso_idx
    ON analisis (numero_proceso);

CREATE INDEX IF NOT EXISTS analisis_carpeta_idx
    ON analisis (carpeta);

CREATE INDEX IF NOT EXISTS analisis_actualizado_idx
    ON analisis (actualizado DESC);

CREATE TABLE IF NOT EXISTS item_precio (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    analisis_id    TEXT NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    numero_proceso TEXT NOT NULL DEFAULT '',
    numero         INTEGER NOT NULL,
    descripcion    TEXT NOT NULL,
    unidad         TEXT NOT NULL DEFAULT '',
    cantidad       TEXT NOT NULL DEFAULT '1',
    valor          TEXT,
    registrado     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS item_precio_analisis_idx
    ON item_precio (analisis_id);
"""


class RepositorioSqlite(ColaboracionSqliteMixin):
    """Repositorio persistente sobre SQLite local."""

    def __init__(self, ruta_archivo: str = os.path.join("datos", "supervision.db")) -> None:
        self.ruta_archivo = ruta_archivo

    def _conectar(self) -> sqlite3.Connection:
        try:
            carpeta = os.path.dirname(os.path.abspath(self.ruta_archivo))
            if carpeta:
                os.makedirs(carpeta, exist_ok=True)
            conexion = sqlite3.connect(self.ruta_archivo, timeout=15.0)
            conexion.row_factory = sqlite3.Row
            conexion.execute("PRAGMA foreign_keys = ON")
            conexion.execute("PRAGMA journal_mode = WAL")
            conexion.execute("PRAGMA synchronous = NORMAL")
            return conexion
        except sqlite3.Error as error:
            raise RepositorioNoDisponible(
                f"No se pudo abrir la base SQLite en {self.ruta_archivo}: {error}"
            ) from error

    def preparar(self) -> None:
        """Crea el archivo y las tablas si no existen. Es idempotente."""
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.executescript(ESQUEMA)
                self._asegurar_columnas(conexion)

    @staticmethod
    def _asegurar_columnas(conexion: sqlite3.Connection) -> None:
        """Agrega las columnas nuevas a una base creada por una versión anterior.

        ``CREATE TABLE IF NOT EXISTS`` no toca una tabla que ya existe, así que la bitácora
        de la Sección 7 quedaría sin su columna en los equipos que ya venían trabajando.
        """
        existentes = {
            str(fila["name"])
            for fila in conexion.execute("PRAGMA table_info(analisis)").fetchall()
        }
        if "bitacora" not in existentes:
            conexion.execute(
                "ALTER TABLE analisis ADD COLUMN bitacora TEXT NOT NULL DEFAULT '{}'"
            )
        if "usuario_id" not in existentes:
            conexion.execute(
                "ALTER TABLE analisis ADD COLUMN usuario_id TEXT NOT NULL DEFAULT ''"
            )
        if "verificacion_entrega" not in existentes:
            conexion.execute(
                "ALTER TABLE analisis ADD COLUMN verificacion_entrega TEXT NOT NULL DEFAULT '{}'"
            )
        if "token_entrega" not in existentes:
            conexion.execute(
                "ALTER TABLE analisis ADD COLUMN token_entrega TEXT NOT NULL DEFAULT ''"
            )
        if "gestion_pagos" not in existentes:
            conexion.execute(
                "ALTER TABLE analisis ADD COLUMN gestion_pagos TEXT NOT NULL DEFAULT '{}'"
            )
        existentes_usuarios = {
            str(fila["name"])
            for fila in conexion.execute("PRAGMA table_info(usuarios)").fetchall()
        }
        if "clave_hash" not in existentes_usuarios:
            conexion.execute(
                "ALTER TABLE usuarios ADD COLUMN clave_hash TEXT NOT NULL DEFAULT ''"
            )
        if "origen" not in existentes_usuarios:
            conexion.execute(
                "ALTER TABLE usuarios ADD COLUMN origen TEXT NOT NULL DEFAULT 'google'"
            )
        conexion.execute(
            "CREATE INDEX IF NOT EXISTS usuarios_correo_idx ON usuarios (lower(correo))"
        )
        conexion.execute(
            "CREATE INDEX IF NOT EXISTS analisis_usuario_idx ON analisis (usuario_id)"
        )
        conexion.execute(
            "CREATE INDEX IF NOT EXISTS analisis_token_entrega_idx ON analisis (token_entrega)"
        )
        asegurar_columnas_colaboracion_sqlite(conexion, existentes)

    def disponible(self) -> bool:
        """Indica si la base SQLite se puede abrir y consultar."""
        try:
            with closing(self._conectar()) as conexion:
                conexion.execute("SELECT 1")
                return True
        except RepositorioNoDisponible:
            return False

    def guardar(self, analisis: AnalisisGuardado, version_esperada: int | None = None) -> str:
        identificador = (analisis.identificador or "").strip()
        ahora_dt = datetime.now(timezone.utc)
        ahora = ahora_dt.isoformat()
        carpeta = str(analisis.metadatos.get("carpeta") or "").strip()
        estado = str(analisis.metadatos.get("estado") or "analizado").strip() or "analizado"
        valor_adj = (
            str(analisis.expediente.valor_adjudicado)
            if analisis.expediente.valor_adjudicado is not None
            else None
        )
        token_entrega = (
            analisis.verificacion_entrega.token_publico.strip()
            if analisis.verificacion_entrega.enlace_publico_activo
            else ""
        )
        verificacion_json = json.dumps(
            a_dict(analisis.verificacion_entrega), ensure_ascii=False
        )
        pagos_json = json.dumps(
            a_dict(analisis.gestion_pagos), ensure_ascii=False
        )

        with closing(self._conectar()) as conexion:
            with conexion:
                existente = self._buscar_fila(
                    conexion,
                    identificador,
                    analisis.numero_proceso,
                    carpeta,
                    analisis.usuario_id,
                )
                if existente is not None:
                    identificador = str(existente["id"])
                    creado = str(existente["creado"])
                    version_actual = int(existente["version"] or 1)
                    if version_esperada is not None and version_actual != int(version_esperada):
                        raise ConflictoVersion(identificador, version_actual, int(version_esperada))
                    usuario_final = str(existente["usuario_id"] or "") or analisis.usuario_id
                    version_nueva = version_actual + 1
                    conexion.execute(
                        """
                        UPDATE analisis
                           SET usuario_id = ?,
                               numero_proceso = ?,
                               objeto = ?,
                               estado = ?,
                               carpeta = ?,
                               actualizado = ?,
                               valor_adjudicado = ?,
                               expediente = ?,
                               informe = ?,
                               hallazgos = ?,
                               sintesis = ?,
                               metadatos = ?,
                               bitacora = ?,
                               verificacion_entrega = ?,
                               token_entrega = ?,
                               gestion_pagos = ?,
                               version = ?
                         WHERE id = ?
                        """,
                        (
                            usuario_final,
                            analisis.numero_proceso,
                            analisis.objeto,
                            estado,
                            carpeta,
                            ahora,
                            valor_adj,
                            json.dumps(a_dict(analisis.expediente), ensure_ascii=False),
                            json.dumps(a_dict(analisis.informe), ensure_ascii=False),
                            json.dumps(a_dict(analisis.hallazgos), ensure_ascii=False),
                            analisis.sintesis,
                            json.dumps(analisis.metadatos, ensure_ascii=False),
                            json.dumps(a_dict(analisis.bitacora), ensure_ascii=False),
                            verificacion_json,
                            token_entrega,
                            pagos_json,
                            version_nueva,
                            identificador,
                        ),
                    )
                else:
                    if not identificador:
                        identificador = str(uuid.uuid4())
                    creado = (
                        analisis.creado.astimezone(timezone.utc).isoformat()
                        if analisis.creado
                        else ahora
                    )
                    version_nueva = 1
                    conexion.execute(
                        """
                        INSERT INTO analisis (
                            id, usuario_id, numero_proceso, objeto, estado, carpeta, creado,
                            actualizado, valor_adjudicado, expediente, informe, hallazgos,
                            sintesis, metadatos, bitacora, verificacion_entrega, token_entrega,
                            gestion_pagos, version
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                        """,
                        (
                            identificador,
                            analisis.usuario_id,
                            analisis.numero_proceso,
                            analisis.objeto,
                            estado,
                            carpeta,
                            creado,
                            ahora,
                            valor_adj,
                            json.dumps(a_dict(analisis.expediente), ensure_ascii=False),
                            json.dumps(a_dict(analisis.informe), ensure_ascii=False),
                            json.dumps(a_dict(analisis.hallazgos), ensure_ascii=False),
                            analisis.sintesis,
                            json.dumps(analisis.metadatos, ensure_ascii=False),
                            json.dumps(a_dict(analisis.bitacora), ensure_ascii=False),
                            verificacion_json,
                            token_entrega,
                            pagos_json,
                        ),
                    )
                self._reemplazar_items(conexion, identificador, analisis, ahora)

        analisis.identificador = identificador
        analisis.creado = datetime.fromisoformat(creado)
        analisis.actualizado = ahora_dt
        analisis.version = version_nueva
        return identificador

    @staticmethod
    def _buscar_fila(
        conexion: sqlite3.Connection,
        identificador: str,
        numero_proceso: str,
        carpeta: str,
        usuario_id: str = "",
    ) -> sqlite3.Row | None:
        if identificador:
            fila = conexion.execute(
                "SELECT id, creado, usuario_id, COALESCE(version, 1) AS version FROM analisis WHERE id = ?",
                (identificador,),
            ).fetchone()
            if fila is not None:
                return fila
        if numero_proceso:
            fila = conexion.execute(
                "SELECT id, creado, usuario_id, COALESCE(version, 1) AS version FROM analisis "
                "WHERE numero_proceso = ? AND archivado_en IS NULL ORDER BY actualizado DESC LIMIT 1",
                (numero_proceso,),
            ).fetchone()
            if fila is not None:
                return fila
        if carpeta:
            fila = conexion.execute(
                "SELECT id, creado, usuario_id, COALESCE(version, 1) AS version FROM analisis "
                "WHERE carpeta = ? AND archivado_en IS NULL ORDER BY actualizado DESC LIMIT 1",
                (carpeta,),
            ).fetchone()
            if fila is not None:
                return fila
        return None

    @staticmethod
    def _reemplazar_items(
        conexion: sqlite3.Connection,
        identificador: str,
        analisis: AnalisisGuardado,
        registrado: str,
    ) -> None:
        conexion.execute("DELETE FROM item_precio WHERE analisis_id = ?", (identificador,))
        for item in analisis.expediente.items:
            valor = item.promedio_declarado
            if valor is None and item.cotizaciones:
                valor = sum((c.valor for c in item.cotizaciones), Decimal(0)) / Decimal(
                    len(item.cotizaciones)
                )
            conexion.execute(
                """
                INSERT INTO item_precio (
                    analisis_id, numero_proceso, numero, descripcion,
                    unidad, cantidad, valor, registrado
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    identificador,
                    analisis.numero_proceso,
                    item.numero,
                    item.descripcion[:4000],
                    item.unidad,
                    str(item.cantidad),
                    str(valor) if valor is not None else None,
                    registrado,
                ),
            )

    def obtener(self, identificador: str) -> AnalisisGuardado | None:
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT * FROM analisis WHERE id = ?", (identificador,)
            ).fetchone()
        if fila is None:
            return None
        return self._a_analisis(fila)

    def obtener_por_carpeta(self, carpeta: str) -> AnalisisGuardado | None:
        if not carpeta:
            return None
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT * FROM analisis WHERE carpeta = ? AND archivado_en IS NULL ORDER BY actualizado DESC LIMIT 1",
                (carpeta,),
            ).fetchone()
        if fila is None:
            return None
        return self._a_analisis(fila)

    def obtener_por_token_entrega(self, token: str) -> AnalisisGuardado | None:
        limpio = token.strip()
        if not limpio:
            return None
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT * FROM analisis WHERE token_entrega = ? ORDER BY actualizado DESC LIMIT 1",
                (limpio,),
            ).fetchone()
        if fila is None:
            return None
        analisis = self._a_analisis(fila)
        if not analisis.verificacion_entrega.enlace_publico_activo:
            return None
        return analisis

    def actualizar_carpeta(self, carpeta_anterior: str, carpeta_nueva: str) -> None:
        if not carpeta_anterior or not carpeta_nueva or carpeta_anterior == carpeta_nueva:
            return
        with closing(self._conectar()) as conexion:
            with conexion:
                filas = conexion.execute(
                    "SELECT id, metadatos FROM analisis WHERE carpeta = ?",
                    (carpeta_anterior,),
                ).fetchall()
                for fila in filas:
                    metadatos = json.loads(fila["metadatos"] or "{}")
                    metadatos["carpeta"] = carpeta_nueva
                    conexion.execute(
                        "UPDATE analisis SET carpeta = ?, metadatos = ? WHERE id = ?",
                        (carpeta_nueva, json.dumps(metadatos, ensure_ascii=False), fila["id"]),
                    )

    def contar(self) -> int:
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT COUNT(*) FROM analisis WHERE archivado_en IS NULL"
            ).fetchone()
        return int(fila[0]) if fila is not None else 0

    def listar(
        self, limite: int = 50, usuario_id: str | None = None
    ) -> tuple[ResumenAnalisis, ...]:
        condiciones = ["a.archivado_en IS NULL"]
        params: list[object] = []
        if usuario_id is not None:
            condiciones.append(
                "(a.usuario_id = ? OR EXISTS ("
                "SELECT 1 FROM analisis_colaboradores c "
                "WHERE c.analisis_id = a.id AND c.usuario_id = ?))"
            )
            params.extend((usuario_id, usuario_id))
        limite_sql = " LIMIT ?" if limite > 0 else ""
        if limite > 0:
            params.append(limite)
        sql = f"""
            SELECT a.id, a.usuario_id, a.numero_proceso, a.objeto, a.estado, a.carpeta,
                   a.actualizado, a.valor_adjudicado, a.hallazgos, a.expediente, a.informe,
                   a.metadatos, COALESCE(a.version, 1) AS version,
                   (SELECT COUNT(*) FROM analisis_colaboradores c WHERE c.analisis_id = a.id) AS extra_colab
              FROM analisis a
             WHERE {' AND '.join(condiciones)}
             ORDER BY a.actualizado DESC{limite_sql}
        """
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(sql, tuple(params)).fetchall()
        resumenes: list[ResumenAnalisis] = []
        for fila in filas:
            hallazgos = json.loads(fila["hallazgos"] or "[]")
            expediente_raw = json.loads(fila["expediente"] or "{}")
            informe_raw = json.loads(fila["informe"] or "{}")
            metadatos = json.loads(fila["metadatos"] or "{}")

            docs_raw = expediente_raw.get("documentos") or []
            documentos = tuple(
                {
                    "nombre": str(d.get("nombre") or ""),
                    "tipo": str(d.get("tipo") or "desconocido"),
                }
                for d in docs_raw
                if isinstance(d, dict) and d.get("nombre")
            )
            informe_obj = desde_dict(InformeSupervision, informe_raw) if informe_raw else None
            numero_contrato = (
                informe_obj.numero_contrato.valor.strip()
                if informe_obj is not None
                else ""
            )
            contratista = (
                (informe_obj.contratista.valor.strip() if informe_obj is not None else "")
                or str(expediente_raw.get("adjudicatario") or "").strip()
            )
            estado = str(fila["estado"] or metadatos.get("estado") or "analizado")
            pendientes = (
                len(informe_obj.pendientes())
                if informe_obj is not None and estado != "cargado"
                else 0
            )
            valor_adjudicado = (
                Decimal(fila["valor_adjudicado"])
                if fila["valor_adjudicado"] is not None
                else None
            )

            resumenes.append(
                ResumenAnalisis(
                    identificador=str(fila["id"]),
                    numero_proceso=fila["numero_proceso"],
                    objeto=fila["objeto"],
                    actualizado=datetime.fromisoformat(fila["actualizado"]),
                    hallazgos_altos=sum(1 for h in hallazgos if h.get("severidad") == "alta"),
                    valor_adjudicado=valor_adjudicado,
                    numero_contrato=numero_contrato,
                    contratista=contratista,
                    total_documentos=len(documentos),
                    documentos=documentos,
                    campos_pendientes=pendientes,
                    carpeta=str(fila["carpeta"] or metadatos.get("carpeta") or ""),
                    estado=estado,
                    usuario_id=str(fila["usuario_id"] or ""),
                    version=int(fila["version"] or 1),
                    rol_acceso=(
                        "propietario"
                        if usuario_id is None or str(fila["usuario_id"] or "") == usuario_id
                        else "colaborador"
                    ),
                    total_colaboradores=1 + int(fila["extra_colab"] or 0),
                )
            )
        return tuple(resumenes)

    def eliminar(self, identificador: str) -> bool:
        with closing(self._conectar()) as conexion:
            with conexion:
                cursor = conexion.execute("DELETE FROM analisis WHERE id = ?", (identificador,))
                borrados = cursor.rowcount
        return borrados > 0

    def precios_historicos(
        self, descripcion: str, limite: int = 20
    ) -> tuple[PrecioHistorico, ...]:
        claves = {p for p in sin_tildes(descripcion).lower().split() if len(p) > 3}
        if not claves:
            return ()
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(
                """
                SELECT numero_proceso, descripcion, unidad, cantidad, valor, registrado
                  FROM item_precio
                 WHERE valor IS NOT NULL
                 ORDER BY registrado DESC
                """
            ).fetchall()
        encontrados: list[PrecioHistorico] = []
        for fila in filas:
            texto = sin_tildes(fila["descripcion"]).lower()
            if not any(clave in texto for clave in claves):
                continue
            encontrados.append(
                PrecioHistorico(
                    numero_proceso=fila["numero_proceso"],
                    descripcion=fila["descripcion"],
                    unidad=fila["unidad"],
                    cantidad=Decimal(fila["cantidad"]),
                    valor=Decimal(fila["valor"]),
                    fecha=datetime.fromisoformat(fila["registrado"]),
                )
            )
            if len(encontrados) >= limite:
                break
        return tuple(encontrados)

    def copia_seguridad_en(self, ruta_destino: str) -> None:
        """Genera una copia caliente e íntegra de la base SQLite usando ``backup()``."""
        carpeta = os.path.dirname(os.path.abspath(ruta_destino))
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        ruta_temporal = f"{ruta_destino}.tmp"
        if os.path.exists(ruta_temporal):
            os.remove(ruta_temporal)
        with closing(self._conectar()) as origen:
            with closing(sqlite3.connect(ruta_temporal, timeout=15.0)) as destino:
                origen.backup(destino)
        os.replace(ruta_temporal, ruta_destino)

    def restaurar_desde(self, ruta_origen: str) -> None:
        """Restaura la base activa desde un archivo SQLite respaldado de forma consistente."""
        if not os.path.isfile(ruta_origen):
            raise FileNotFoundError(f"No existe el archivo de respaldo SQLite: {ruta_origen}")
        carpeta = os.path.dirname(os.path.abspath(self.ruta_archivo))
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        with closing(sqlite3.connect(ruta_origen, timeout=15.0)) as origen:
            chequeo = origen.execute("PRAGMA integrity_check").fetchone()
            if not chequeo or chequeo[0] != "ok":
                raise ValueError("La base de datos de respaldo está dañada.")
            with closing(sqlite3.connect(self.ruta_archivo, timeout=15.0)) as destino:
                origen.backup(destino)
        self.preparar()

    @staticmethod
    def _a_analisis(fila: sqlite3.Row) -> AnalisisGuardado:
        expediente_raw = json.loads(fila["expediente"])
        informe_raw = json.loads(fila["informe"])
        hallazgos_raw = json.loads(fila["hallazgos"] or "[]")
        metadatos = json.loads(fila["metadatos"] or "{}")
        if fila["carpeta"] and "carpeta" not in metadatos:
            metadatos["carpeta"] = fila["carpeta"]
        if fila["estado"] and "estado" not in metadatos:
            metadatos["estado"] = fila["estado"]
        return AnalisisGuardado(
            identificador=str(fila["id"]),
            numero_proceso=fila["numero_proceso"],
            objeto=fila["objeto"],
            creado=datetime.fromisoformat(fila["creado"]),
            actualizado=datetime.fromisoformat(fila["actualizado"]),
            expediente=desde_dict(Expediente, expediente_raw),
            informe=desde_dict(InformeSupervision, informe_raw),
            hallazgos=tuple(desde_dict(Hallazgo, h) for h in hallazgos_raw),
            sintesis=fila["sintesis"],
            metadatos=metadatos,
            bitacora=desde_dict(
                BitacoraModificaciones, json.loads(fila["bitacora"] or "{}")
            ),
            usuario_id=str(fila["usuario_id"] or ""),
            verificacion_entrega=desde_dict(
                VerificacionEntrega,
                json.loads(fila["verificacion_entrega"] or "{}")
                if "verificacion_entrega" in fila.keys()
                else {},
            ),
            gestion_pagos=desde_dict(
                GestionPagosContrato,
                json.loads(fila["gestion_pagos"] or "{}")
                if "gestion_pagos" in fila.keys()
                else {},
            ),
            version=int(fila["version"] or 1) if "version" in fila.keys() else 1,
        )

    def registrar_o_actualizar_usuario(
        self,
        *,
        google_sub: str,
        correo: str,
        nombre: str,
        rol_predeterminado: RolUsuario = "supervisor",
    ) -> Usuario:
        correo_norm = correo.strip().lower()
        ahora = datetime.now(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                fila = conexion.execute(
                    "SELECT * FROM usuarios WHERE google_sub = ?",
                    (google_sub,),
                ).fetchone()
                if fila is not None:
                    rol_actual = str(fila["rol"] or "supervisor")
                    rol_final: RolUsuario = (
                        "coordinacion"
                        if rol_predeterminado == "coordinacion" or rol_actual == "coordinacion"
                        else "supervisor"
                    )
                    nombre_previo = str(fila["nombre"] or "").strip()
                    nombre_limpio = nombre.strip()
                    nombre_final = (
                        nombre_previo
                        if nombre_previo and (not nombre_limpio or nombre_limpio.lower() == correo_norm)
                        else (nombre_limpio or nombre_previo or correo_norm)
                    )
                    conexion.execute(
                        """
                        UPDATE usuarios
                           SET correo = ?,
                               nombre = ?,
                               rol = ?,
                               ultimo_acceso = ?
                         WHERE id = ?
                        """,
                        (correo_norm, nombre_final, rol_final, ahora, fila["id"]),
                    )
                    fila_actualizada = conexion.execute(
                        "SELECT * FROM usuarios WHERE id = ?", (fila["id"],)
                    ).fetchone()
                    return self._a_usuario(fila_actualizada)

                fila_correo = conexion.execute(
                    "SELECT * FROM usuarios WHERE lower(correo) = ?",
                    (correo_norm,),
                ).fetchone()
                if fila_correo is not None:
                    sub_existente = str(fila_correo["google_sub"] or "")
                    if not sub_existente.startswith("local:"):
                        raise ValueError("El correo ya está asociado a otra cuenta de Google.")
                    rol_actual = str(fila_correo["rol"] or "supervisor")
                    rol_final = (
                        "coordinacion"
                        if rol_predeterminado == "coordinacion" or rol_actual == "coordinacion"
                        else "supervisor"
                    )
                    nombre_previo = str(fila_correo["nombre"] or "").strip()
                    nombre_limpio = nombre.strip()
                    nombre_final = (
                        nombre_previo
                        if nombre_previo and (not nombre_limpio or nombre_limpio.lower() == correo_norm)
                        else (nombre_limpio or nombre_previo or correo_norm)
                    )
                    conexion.execute(
                        """
                        UPDATE usuarios
                           SET google_sub = ?,
                               correo = ?,
                               nombre = ?,
                               rol = ?,
                               origen = 'google',
                               clave_hash = '',
                               ultimo_acceso = ?
                         WHERE id = ?
                        """,
                        (google_sub, correo_norm, nombre_final, rol_final, ahora, fila_correo["id"]),
                    )
                    fila_vinculada = conexion.execute(
                        "SELECT * FROM usuarios WHERE id = ?", (fila_correo["id"],)
                    ).fetchone()
                    return self._a_usuario(fila_vinculada)

                nuevo_id = str(uuid.uuid4())
                conexion.execute(
                    """
                    INSERT INTO usuarios (
                        id, google_sub, correo, nombre, rol, acepto_datos_en,
                        version_politica, origen, creado, ultimo_acceso
                    )
                    VALUES (?, ?, ?, ?, ?, NULL, '', 'google', ?, ?)
                    """,
                    (nuevo_id, google_sub, correo_norm, nombre, rol_predeterminado, ahora, ahora),
                )
                fila_nueva = conexion.execute(
                    "SELECT * FROM usuarios WHERE id = ?", (nuevo_id,)
                ).fetchone()
                return self._a_usuario(fila_nueva)

    def obtener_usuario(self, usuario_id: str) -> Usuario | None:
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
            ).fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def crear_usuario_local(
        self,
        *,
        correo: str,
        nombre: str,
        clave_hash: str,
        rol: RolUsuario = "supervisor",
        acepto_datos_en: datetime | None = None,
        version_politica: str = "",
    ) -> Usuario:
        correo_norm = correo.strip().lower()
        ahora = datetime.now(timezone.utc).isoformat()
        acepto_iso = acepto_datos_en.astimezone(timezone.utc).isoformat() if acepto_datos_en else None
        nuevo_id = str(uuid.uuid4())
        with closing(self._conectar()) as conexion:
            with conexion:
                existente = conexion.execute(
                    "SELECT id FROM usuarios WHERE lower(correo) = ?",
                    (correo_norm,),
                ).fetchone()
                if existente is not None:
                    raise ValueError("Ya existe una cuenta registrada con ese correo electrónico.")
                conexion.execute(
                    """
                    INSERT INTO usuarios (
                        id, google_sub, correo, nombre, rol, acepto_datos_en,
                        version_politica, clave_hash, origen, creado, ultimo_acceso
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'local', ?, ?)
                    """,
                    (
                        nuevo_id,
                        f"local:{nuevo_id}",
                        correo_norm,
                        nombre.strip(),
                        rol,
                        acepto_iso,
                        version_politica,
                        clave_hash,
                        ahora,
                        ahora,
                    ),
                )
                fila = conexion.execute(
                    "SELECT * FROM usuarios WHERE id = ?", (nuevo_id,)
                ).fetchone()
        return self._a_usuario(fila)

    def obtener_usuario_por_correo(self, correo: str) -> Usuario | None:
        correo_norm = correo.strip().lower()
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT * FROM usuarios WHERE lower(correo) = ? ORDER BY creado ASC LIMIT 1",
                (correo_norm,),
            ).fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def obtener_clave_hash_usuario(self, usuario_id: str) -> str:
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT clave_hash FROM usuarios WHERE id = ?", (usuario_id,)
            ).fetchone()
        if fila is None:
            return ""
        return str(fila["clave_hash"] or "")

    def registrar_ultimo_acceso(self, usuario_id: str, fecha: datetime) -> Usuario | None:
        fecha_iso = fecha.astimezone(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    "UPDATE usuarios SET ultimo_acceso = ? WHERE id = ?",
                    (fecha_iso, usuario_id),
                )
                fila = conexion.execute(
                    "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
                ).fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def listar_usuarios(self, limite: int = 200) -> tuple[Usuario, ...]:
        sql = "SELECT * FROM usuarios ORDER BY creado DESC"
        params: tuple[object, ...] = ()
        if limite > 0:
            sql += " LIMIT ?"
            params = (limite,)
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(sql, params).fetchall()
        return tuple(self._a_usuario(fila) for fila in filas)

    def actualizar_rol_usuario(self, usuario_id: str, rol: RolUsuario) -> Usuario | None:
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    "UPDATE usuarios SET rol = ? WHERE id = ?",
                    (rol, usuario_id),
                )
                fila = conexion.execute(
                    "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
                ).fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def registrar_aceptacion_datos(
        self,
        usuario_id: str,
        version_politica: str,
        fecha: datetime,
    ) -> Usuario | None:
        fecha_iso = fecha.astimezone(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    """
                    UPDATE usuarios
                       SET acepto_datos_en = ?,
                           version_politica = ?
                     WHERE id = ?
                    """,
                    (fecha_iso, version_politica, usuario_id),
                )
                fila = conexion.execute(
                    "SELECT * FROM usuarios WHERE id = ?", (usuario_id,)
                ).fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def registrar_auditoria(self, evento: EventoAuditoria) -> None:
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    """
                    INSERT INTO registro_auditoria (
                        id, usuario_id, accion, recurso_tipo, recurso_id,
                        propietario_id, detalle, creado
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        evento.identificador,
                        evento.usuario_id,
                        evento.accion,
                        evento.recurso_tipo,
                        evento.recurso_id,
                        evento.propietario_id,
                        evento.detalle,
                        evento.creado.astimezone(timezone.utc).isoformat(),
                    ),
                )

    def listar_auditoria(self, limite: int = 100) -> tuple[EventoAuditoria, ...]:
        sql = "SELECT * FROM registro_auditoria ORDER BY creado DESC"
        params: tuple[object, ...] = ()
        if limite > 0:
            sql += " LIMIT ?"
            params = (limite,)
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(sql, params).fetchall()
        return tuple(
            EventoAuditoria(
                identificador=str(fila["id"]),
                usuario_id=str(fila["usuario_id"]),
                accion=str(fila["accion"]),
                recurso_tipo=str(fila["recurso_tipo"]),
                recurso_id=str(fila["recurso_id"]),
                propietario_id=str(fila["propietario_id"]),
                detalle=str(fila["detalle"]),
                creado=datetime.fromisoformat(str(fila["creado"])),
            )
            for fila in filas
        )

    @staticmethod
    def _a_usuario(fila: sqlite3.Row) -> Usuario:
        rol_raw = str(fila["rol"] or "supervisor")
        rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"
        acepto_raw = fila["acepto_datos_en"]
        origen_raw = str(fila["origen"] or "google") if "origen" in fila.keys() else "google"
        return Usuario(
            identificador=str(fila["id"]),
            google_sub=str(fila["google_sub"]),
            correo=str(fila["correo"]),
            nombre=str(fila["nombre"]),
            rol=rol,
            creado=datetime.fromisoformat(str(fila["creado"])),
            ultimo_acceso=datetime.fromisoformat(str(fila["ultimo_acceso"])),
            acepto_datos_en=datetime.fromisoformat(str(acepto_raw)) if acepto_raw else None,
            version_politica=str(fila["version_politica"] or ""),
            origen="local" if origen_raw == "local" else "google",
        )

    def obtener_perfil_supervisor(self, usuario_id: str) -> PerfilSupervisor | None:
        from app.dominio.tramite_pago import PerfilSupervisor

        clave = (usuario_id or "__local__").strip() or "__local__"
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                "SELECT datos_json FROM perfiles_supervisor WHERE usuario_id = ?",
                (clave,),
            ).fetchone()
        if fila is None:
            return None
        return desde_dict(PerfilSupervisor, json.loads(str(fila["datos_json"])))

    def guardar_perfil_supervisor(
        self, usuario_id: str, perfil: PerfilSupervisor
    ) -> PerfilSupervisor:
        clave = (usuario_id or "__local__").strip() or "__local__"
        ahora = datetime.now(timezone.utc).isoformat()
        datos = json.dumps(a_dict(perfil), ensure_ascii=False)
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    """
                    INSERT INTO perfiles_supervisor (usuario_id, datos_json, actualizado)
                    VALUES (?, ?, ?)
                    ON CONFLICT(usuario_id) DO UPDATE SET
                        datos_json = excluded.datos_json,
                        actualizado = excluded.actualizado
                    """,
                    (clave, datos, ahora),
                )
        return perfil
