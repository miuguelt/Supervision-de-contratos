"""Operaciones colaborativas, índice SHA-256, caché persistente y fusión en SQLite."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime, timezone

from app.dominio.destino_carga import (
    CandidatoFusion,
    elegir_principal_fusion,
    proceso_comparable,
)
from app.puertos.repositorio import (
    CacheLecturaDocumento,
    ColaboradorContrato,
    EntradaIndiceDocumento,
    ResultadoMigracionDuplicados,
    SolicitudAccesoContrato,
)

ESQUEMA_COLABORACION_SQLITE = """
CREATE TABLE IF NOT EXISTS analisis_colaboradores (
    analisis_id    TEXT NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    usuario_id     TEXT NOT NULL,
    rol            TEXT NOT NULL DEFAULT 'colaborador',
    origen_vinculo TEXT NOT NULL DEFAULT 'automatico_sha256',
    agregado_por   TEXT NOT NULL DEFAULT '',
    creado         TEXT NOT NULL,
    PRIMARY KEY (analisis_id, usuario_id)
);

CREATE INDEX IF NOT EXISTS analisis_colaboradores_usuario_idx
    ON analisis_colaboradores (usuario_id);

CREATE TABLE IF NOT EXISTS solicitudes_acceso_contrato (
    id                      TEXT PRIMARY KEY,
    analisis_id             TEXT NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    solicitante_id          TEXT NOT NULL,
    estado                  TEXT NOT NULL DEFAULT 'pendiente',
    evidencia_resumen       TEXT NOT NULL DEFAULT '',
    documentos_coincidentes INTEGER NOT NULL DEFAULT 0,
    revisado_por            TEXT NOT NULL DEFAULT '',
    revisado_en             TEXT,
    creado                  TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS solicitudes_acceso_pendiente_unico
    ON solicitudes_acceso_contrato (analisis_id, solicitante_id)
    WHERE estado = 'pendiente';

CREATE TABLE IF NOT EXISTS documentos_indice (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    analisis_id    TEXT NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    sha256         TEXT NOT NULL,
    nombre_archivo TEXT NOT NULL,
    ruta_relativa  TEXT NOT NULL DEFAULT '',
    tamano_bytes   INTEGER NOT NULL DEFAULT 0,
    tipo_documento TEXT NOT NULL DEFAULT 'desconocido',
    subido_por     TEXT NOT NULL DEFAULT '',
    creado         TEXT NOT NULL,
    UNIQUE (analisis_id, sha256)
);

CREATE INDEX IF NOT EXISTS documentos_indice_sha256_idx
    ON documentos_indice (sha256);

CREATE TABLE IF NOT EXISTS cache_lectura_documento (
    sha256            TEXT NOT NULL,
    version_extractor INTEGER NOT NULL,
    datos_json        TEXT NOT NULL,
    paginas           INTEGER NOT NULL DEFAULT 0,
    paginas_sin_texto TEXT NOT NULL DEFAULT '[]',
    codigo_formato    TEXT NOT NULL DEFAULT '',
    actualizado       TEXT NOT NULL,
    PRIMARY KEY (sha256, version_extractor)
);
"""


def asegurar_columnas_colaboracion_sqlite(
    conexion: sqlite3.Connection, existentes: set[str]
) -> None:
    """Agrega las columnas nuevas de colaboración y versión si faltan en SQLite."""
    if "version" not in existentes:
        conexion.execute("ALTER TABLE analisis ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
    if "archivado_en" not in existentes:
        conexion.execute("ALTER TABLE analisis ADD COLUMN archivado_en TEXT")
    if "fusionado_en_id" not in existentes:
        conexion.execute("ALTER TABLE analisis ADD COLUMN fusionado_en_id TEXT")
    conexion.executescript(ESQUEMA_COLABORACION_SQLITE)


def _cargar_json(bruto: object) -> dict:
    if isinstance(bruto, dict):
        return bruto
    try:
        dato = json.loads(str(bruto or "{}"))
        return dato if isinstance(dato, dict) else {}
    except ValueError:
        return {}


def _contar_campos(informe_raw: object) -> int:
    informe = _cargar_json(informe_raw)
    return sum(
        1 for v in informe.values() if isinstance(v, dict) and str(v.get("valor") or "").strip()
    )


def _tiene_trabajo(fila: sqlite3.Row) -> bool:
    if str(fila["estado"] or "") not in ("", "cargado"):
        return True
    for campo in ("bitacora", "verificacion_entrega", "gestion_pagos"):
        if any(_cargar_json(fila[campo]).values()):
            return True
    return False


def _tiene_edicion_guardada(fila: sqlite3.Row) -> bool:
    """Distingue trabajo guardado por el supervisor frente a un análisis recién ejecutado."""
    if str(fila["estado"] or "") == "informe_guardado":
        return True
    if any(_cargar_json(fila["bitacora"]).values()):
        return True
    pagos = _cargar_json(fila["gestion_pagos"])
    if any(
        pagos.get(k) for k in ("tramites", "validaciones_prefactura", "siif_registrado_supervisor")
    ):
        return True
    entrega = _cargar_json(fila["verificacion_entrega"])
    return any(
        entrega.get(k) for k in ("recibidas", "token_publico", "enlace_publico_activo", "cerrada")
    )


class ColaboracionSqliteMixin:
    """Métodos de colaboración, índice SHA-256, caché y fusión para ``RepositorioSqlite``."""

    def agregar_colaborador(
        self,
        *,
        analisis_id: str,
        usuario_id: str,
        rol: str = "colaborador",
        origen_vinculo: str = "automatico_sha256",
        agregado_por: str = "",
    ) -> ColaboradorContrato:
        ahora_dt = datetime.now(timezone.utc)
        ahora = ahora_dt.isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    """
                    INSERT INTO analisis_colaboradores (
                        analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (analisis_id, usuario_id) DO UPDATE SET rol = excluded.rol
                    """,
                    (analisis_id, usuario_id, rol, origen_vinculo, agregado_por, ahora),
                )
                fila = conexion.execute(
                    "SELECT * FROM analisis_colaboradores WHERE analisis_id = ? AND usuario_id = ?",
                    (analisis_id, usuario_id),
                ).fetchone()
        return ColaboradorContrato(
            analisis_id=str(fila["analisis_id"]),
            usuario_id=str(fila["usuario_id"]),
            rol=str(fila["rol"]),
            origen_vinculo=str(fila["origen_vinculo"]),
            agregado_por=str(fila["agregado_por"]),
            creado=datetime.fromisoformat(str(fila["creado"])),
        )

    def listar_colaboradores(self, analisis_id: str) -> tuple[ColaboradorContrato, ...]:
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(
                """
                SELECT c.*, COALESCE(u.correo, '') AS correo, COALESCE(u.nombre, '') AS nombre
                  FROM analisis_colaboradores c
                  LEFT JOIN usuarios u ON u.id = c.usuario_id
                 WHERE c.analisis_id = ?
                 ORDER BY c.creado ASC
                """,
                (analisis_id,),
            ).fetchall()
        return tuple(
            ColaboradorContrato(
                analisis_id=str(f["analisis_id"]),
                usuario_id=str(f["usuario_id"]),
                rol=str(f["rol"]),
                origen_vinculo=str(f["origen_vinculo"]),
                agregado_por=str(f["agregado_por"]),
                creado=datetime.fromisoformat(str(f["creado"])),
                correo=str(f["correo"] or ""),
                nombre=str(f["nombre"] or ""),
            )
            for f in filas
        )

    def retirar_colaborador(self, analisis_id: str, usuario_id: str) -> bool:
        with closing(self._conectar()) as conexion:
            with conexion:
                cur = conexion.execute(
                    "DELETE FROM analisis_colaboradores WHERE analisis_id = ? AND usuario_id = ?",
                    (analisis_id, usuario_id),
                )
                return cur.rowcount > 0

    def usuario_tiene_acceso(self, analisis_id: str, usuario_id: str) -> bool:
        if not usuario_id:
            return False
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                """
                SELECT 1
                  FROM analisis a
                 WHERE a.id = ?
                   AND a.archivado_en IS NULL
                   AND (
                       a.usuario_id = ?
                       OR EXISTS (
                           SELECT 1 FROM analisis_colaboradores c
                            WHERE c.analisis_id = a.id AND c.usuario_id = ?
                       )
                   )
                """,
                (analisis_id, usuario_id, usuario_id),
            ).fetchone()
        return fila is not None

    def crear_solicitud_acceso(
        self,
        *,
        analisis_id: str,
        solicitante_id: str,
        evidencia_resumen: str,
        documentos_coincidentes: int,
    ) -> SolicitudAccesoContrato:
        ahora = datetime.now(timezone.utc).isoformat()
        nuevo_id = str(uuid.uuid4())
        with closing(self._conectar()) as conexion:
            with conexion:
                existente = conexion.execute(
                    """
                    SELECT * FROM solicitudes_acceso_contrato
                     WHERE analisis_id = ? AND solicitante_id = ? AND estado = 'pendiente'
                    """,
                    (analisis_id, solicitante_id),
                ).fetchone()
                if existente is not None:
                    return self._a_solicitud(existente)
                conexion.execute(
                    """
                    INSERT INTO solicitudes_acceso_contrato (
                        id, analisis_id, solicitante_id, estado, evidencia_resumen,
                        documentos_coincidentes, creado
                    )
                    VALUES (?, ?, ?, 'pendiente', ?, ?, ?)
                    """,
                    (
                        nuevo_id,
                        analisis_id,
                        solicitante_id,
                        evidencia_resumen,
                        documentos_coincidentes,
                        ahora,
                    ),
                )
                fila = conexion.execute(
                    "SELECT * FROM solicitudes_acceso_contrato WHERE id = ?", (nuevo_id,)
                ).fetchone()
        return self._a_solicitud(fila)

    def listar_solicitudes_acceso(
        self,
        usuario_id: str,
        es_coordinacion: bool = False,
        solo_pendientes: bool = True,
    ) -> tuple[SolicitudAccesoContrato, ...]:
        conds: list[str] = []
        params: list[object] = []
        if solo_pendientes:
            conds.append("s.estado = 'pendiente'")
        if not es_coordinacion:
            conds.append("a.usuario_id = ?")
            params.append(usuario_id)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(
                f"""
                SELECT s.*, a.numero_proceso,
                       COALESCE(u.correo, '') AS solicitante_correo,
                       COALESCE(u.nombre, '') AS solicitante_nombre
                  FROM solicitudes_acceso_contrato s
                  JOIN analisis a ON a.id = s.analisis_id
                  LEFT JOIN usuarios u ON u.id = s.solicitante_id
                  {where}
                 ORDER BY s.creado DESC
                """,
                tuple(params),
            ).fetchall()
        return tuple(self._a_solicitud(f) for f in filas)

    def resolver_solicitud_acceso(
        self,
        solicitud_id: str,
        estado: str,
        revisado_por: str,
    ) -> SolicitudAccesoContrato | None:
        if estado not in {"aprobada", "rechazada"}:
            return None
        ahora = datetime.now(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                cur = conexion.execute(
                    """
                    UPDATE solicitudes_acceso_contrato
                       SET estado = ?, revisado_por = ?, revisado_en = ?
                     WHERE id = ? AND estado = 'pendiente'
                    """,
                    (estado, revisado_por, ahora, solicitud_id),
                )
                if cur.rowcount == 0:
                    return None
                fila = conexion.execute(
                    "SELECT * FROM solicitudes_acceso_contrato WHERE id = ?", (solicitud_id,)
                ).fetchone()
                if estado == "aprobada":
                    conexion.execute(
                        """
                        INSERT OR IGNORE INTO analisis_colaboradores (
                            analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                        )
                        VALUES (?, ?, 'colaborador', 'solicitud_aprobada', ?, ?)
                        """,
                        (fila["analisis_id"], fila["solicitante_id"], revisado_por, ahora),
                    )
        return self._a_solicitud(fila)

    def registrar_documentos_indice(
        self, analisis_id: str, entradas: Sequence[EntradaIndiceDocumento]
    ) -> None:
        if not entradas:
            return
        ahora = datetime.now(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                for e in entradas:
                    conexion.execute(
                        """
                        INSERT INTO documentos_indice (
                            analisis_id, sha256, nombre_archivo, ruta_relativa,
                            tamano_bytes, tipo_documento, subido_por, creado
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (analisis_id, sha256) DO UPDATE SET
                            nombre_archivo = excluded.nombre_archivo,
                            ruta_relativa = excluded.ruta_relativa,
                            tipo_documento = CASE
                                WHEN excluded.tipo_documento <> 'desconocido' THEN excluded.tipo_documento
                                ELSE documentos_indice.tipo_documento
                            END
                        """,
                        (
                            analisis_id,
                            e.sha256.lower(),
                            e.nombre_archivo,
                            e.ruta_relativa,
                            e.tamano_bytes,
                            e.tipo_documento,
                            e.subido_por,
                            ahora,
                        ),
                    )

    def buscar_contratos_por_sha256(
        self, hashes: Sequence[str], numero_proceso: str = ""
    ) -> tuple[dict[str, object], ...]:
        limpios = [h.strip().lower() for h in hashes if h and h.strip()]
        proceso = proceso_comparable(numero_proceso)
        if not limpios and not proceso:
            return ()
        placeholders = ",".join("?" for _ in (limpios or [""]))
        with closing(self._conectar()) as conexion:
            filas = conexion.execute(
                f"""
                SELECT a.id, a.usuario_id, a.numero_proceso, a.actualizado
                  FROM analisis a
                 WHERE a.archivado_en IS NULL
                   AND (
                       (? <> '' AND upper(replace(a.numero_proceso, ' ', '')) = ?)
                       OR EXISTS (
                           SELECT 1 FROM documentos_indice d
                            WHERE d.analisis_id = a.id AND d.sha256 IN ({placeholders})
                       )
                   )
                """,
                (proceso, proceso, *(limpios or [""])),
            ).fetchall()
            conjunto = set(limpios)
            salida: list[dict[str, object]] = []
            for f in filas:
                docs = conexion.execute(
                    "SELECT sha256 FROM documentos_indice WHERE analisis_id = ?",
                    (f["id"],),
                ).fetchall()
                existentes = {str(d["sha256"]).lower() for d in docs}
                salida.append(
                    {
                        "identificador": str(f["id"]),
                        "usuario_id": str(f["usuario_id"] or ""),
                        "numero_proceso": str(f["numero_proceso"] or ""),
                        "actualizado": datetime.fromisoformat(str(f["actualizado"])),
                        "total_documentos_contrato": len(existentes),
                        "coincidencias": len(conjunto & existentes),
                        "hashes_coincidentes": sorted(conjunto & existentes),
                    }
                )
        return tuple(salida)

    def obtener_cache_lectura(
        self, sha256: str, version_extractor: int
    ) -> CacheLecturaDocumento | None:
        with closing(self._conectar()) as conexion:
            fila = conexion.execute(
                """
                SELECT * FROM cache_lectura_documento
                 WHERE sha256 = ? AND version_extractor = ?
                """,
                (sha256.lower(), int(version_extractor)),
            ).fetchone()
        if fila is None:
            return None
        sin_texto_raw = json.loads(str(fila["paginas_sin_texto"] or "[]"))
        return CacheLecturaDocumento(
            sha256=str(fila["sha256"]),
            version_extractor=int(fila["version_extractor"]),
            datos_json=_cargar_json(fila["datos_json"]),
            paginas=int(fila["paginas"] or 0),
            paginas_sin_texto=tuple(int(p) for p in sin_texto_raw),
            codigo_formato=str(fila["codigo_formato"] or ""),
            actualizado=datetime.fromisoformat(str(fila["actualizado"])),
        )

    def guardar_cache_lectura(self, entrada: CacheLecturaDocumento) -> None:
        ahora = datetime.now(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                conexion.execute(
                    """
                    INSERT INTO cache_lectura_documento (
                        sha256, version_extractor, datos_json, paginas,
                        paginas_sin_texto, codigo_formato, actualizado
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (sha256, version_extractor) DO UPDATE SET
                        datos_json = excluded.datos_json,
                        paginas = excluded.paginas,
                        paginas_sin_texto = excluded.paginas_sin_texto,
                        codigo_formato = excluded.codigo_formato,
                        actualizado = excluded.actualizado
                    """,
                    (
                        entrada.sha256.lower(),
                        int(entrada.version_extractor),
                        json.dumps(entrada.datos_json, ensure_ascii=False),
                        int(entrada.paginas),
                        json.dumps(list(entrada.paginas_sin_texto)),
                        entrada.codigo_formato,
                        ahora,
                    ),
                )

    def fusionar_duplicados(self) -> ResultadoMigracionDuplicados:
        grupos: dict[str, list[sqlite3.Row]] = defaultdict(list)
        detalles: list[dict[str, str]] = []
        duplicados_total = 0
        ahora = datetime.now(timezone.utc).isoformat()
        with closing(self._conectar()) as conexion:
            with conexion:
                filas = conexion.execute(
                    """
                    SELECT id, usuario_id, numero_proceso, estado, actualizado,
                           expediente, informe, bitacora, verificacion_entrega, gestion_pagos
                      FROM analisis
                     WHERE archivado_en IS NULL AND numero_proceso <> ''
                    """
                ).fetchall()
                for fila in filas:
                    clave = proceso_comparable(str(fila["numero_proceso"]))
                    if clave:
                        grupos[clave].append(fila)
                grupos_dup = {k: v for k, v in grupos.items() if len(v) > 1}
                for clave_proc, grupo in grupos_dup.items():
                    candidatos = [
                        CandidatoFusion(
                            identificador=str(f["id"]),
                            campos_informe_llenos=_contar_campos(f["informe"]),
                            total_documentos=len(
                                _cargar_json(f["expediente"]).get("documentos") or []
                            ),
                            tiene_trabajo_propio=_tiene_trabajo(f),
                            actualizado=datetime.fromisoformat(str(f["actualizado"])),
                            tiene_edicion_guardada=_tiene_edicion_guardada(f),
                        )
                        for f in grupo
                    ]
                    principal_id = elegir_principal_fusion(candidatos)
                    principal = next(f for f in grupo if str(f["id"]) == principal_id)
                    for dup in grupo:
                        dup_id = str(dup["id"])
                        if dup_id == principal_id:
                            continue
                        dup_usuario = str(dup["usuario_id"] or "")
                        if dup_usuario and dup_usuario != str(principal["usuario_id"] or ""):
                            conexion.execute(
                                """
                                INSERT OR IGNORE INTO analisis_colaboradores (
                                    analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                                )
                                VALUES (?, ?, 'colaborador', 'migracion_duplicado', 'sistema', ?)
                                """,
                                (principal_id, dup_usuario, ahora),
                            )
                        conexion.execute(
                            """
                            INSERT OR IGNORE INTO analisis_colaboradores (
                                analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                            )
                            SELECT ?, usuario_id, rol, 'migracion_duplicado', agregado_por, creado
                              FROM analisis_colaboradores
                             WHERE analisis_id = ?
                            """,
                            (principal_id, dup_id),
                        )
                        conexion.execute(
                            """
                            INSERT OR IGNORE INTO documentos_indice (
                                analisis_id, sha256, nombre_archivo, ruta_relativa,
                                tamano_bytes, tipo_documento, subido_por, creado
                            )
                            SELECT ?, sha256, nombre_archivo, ruta_relativa,
                                   tamano_bytes, tipo_documento, subido_por, creado
                              FROM documentos_indice
                             WHERE analisis_id = ?
                            """,
                            (principal_id, dup_id),
                        )
                        conexion.execute(
                            "UPDATE analisis SET archivado_en = ?, fusionado_en_id = ? WHERE id = ?",
                            (ahora, principal_id, dup_id),
                        )
                        conexion.execute(
                            """
                            INSERT INTO registro_auditoria (
                                id, usuario_id, accion, recurso_tipo, recurso_id,
                                propietario_id, detalle, creado
                            )
                            VALUES (?, 'sistema', 'fusionar_duplicado', 'analisis', ?, ?, ?, ?)
                            """,
                            (
                                str(uuid.uuid4()),
                                dup_id,
                                str(principal["usuario_id"] or ""),
                                f"Duplicado de {clave_proc} fusionado en {principal_id}.",
                                ahora,
                            ),
                        )
                        duplicados_total += 1
                        detalles.append(
                            {
                                "numero_proceso": clave_proc,
                                "principal_id": principal_id,
                                "archivado_id": dup_id,
                            }
                        )
        return ResultadoMigracionDuplicados(
            grupos_procesados=len(grupos_dup),
            duplicados_archivados=duplicados_total,
            detalles=tuple(detalles),
        )

    @staticmethod
    def _a_solicitud(fila: sqlite3.Row) -> SolicitudAccesoContrato:
        claves = set(fila.keys())
        revisado_en_raw = fila["revisado_en"]
        return SolicitudAccesoContrato(
            identificador=str(fila["id"]),
            analisis_id=str(fila["analisis_id"]),
            solicitante_id=str(fila["solicitante_id"]),
            estado=str(fila["estado"]),
            evidencia_resumen=str(fila["evidencia_resumen"] or ""),
            documentos_coincidentes=int(fila["documentos_coincidentes"] or 0),
            creado=datetime.fromisoformat(str(fila["creado"])),
            revisado_por=str(fila["revisado_por"] or ""),
            revisado_en=datetime.fromisoformat(str(revisado_en_raw)) if revisado_en_raw else None,
            numero_proceso=str(fila["numero_proceso"] or "") if "numero_proceso" in claves else "",
            solicitante_correo=(
                str(fila["solicitante_correo"] or "") if "solicitante_correo" in claves else ""
            ),
            solicitante_nombre=(
                str(fila["solicitante_nombre"] or "") if "solicitante_nombre" in claves else ""
            ),
        )
