"""Operaciones colaborativas, índice SHA-256, caché persistente y fusión en PostgreSQL."""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone

from app.dominio.destino_carga import (
    CandidatoFusion,
    elegir_principal_fusion,
    proceso_comparable,
)
from app.puertos.autenticacion import EventoAuditoria
from app.puertos.repositorio import (
    CacheLecturaDocumento,
    ColaboradorContrato,
    EntradaIndiceDocumento,
    ResultadoMigracionDuplicados,
    SolicitudAccesoContrato,
)

ESQUEMA_COLABORACION_POSTGRES = """
ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS version bigint NOT NULL DEFAULT 1;

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS archivado_en timestamptz;

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS fusionado_en_id uuid;

DROP INDEX IF EXISTS analisis_usuario_proceso_unico;

CREATE UNIQUE INDEX IF NOT EXISTS analisis_proceso_unico
    ON analisis (numero_proceso)
    WHERE numero_proceso <> '' AND archivado_en IS NULL;

CREATE TABLE IF NOT EXISTS analisis_colaboradores (
    analisis_id    uuid NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    usuario_id     text NOT NULL,
    rol            text NOT NULL DEFAULT 'colaborador',
    origen_vinculo text NOT NULL DEFAULT 'automatico_sha256',
    agregado_por   text NOT NULL DEFAULT '',
    creado         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (analisis_id, usuario_id)
);

CREATE INDEX IF NOT EXISTS analisis_colaboradores_usuario_idx
    ON analisis_colaboradores (usuario_id);

CREATE TABLE IF NOT EXISTS solicitudes_acceso_contrato (
    id                      uuid PRIMARY KEY,
    analisis_id             uuid NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    solicitante_id          text NOT NULL,
    estado                  text NOT NULL DEFAULT 'pendiente',
    evidencia_resumen       text NOT NULL DEFAULT '',
    documentos_coincidentes integer NOT NULL DEFAULT 0,
    revisado_por            text NOT NULL DEFAULT '',
    revisado_en             timestamptz,
    creado                  timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS solicitudes_acceso_pendiente_unico
    ON solicitudes_acceso_contrato (analisis_id, solicitante_id)
    WHERE estado = 'pendiente';

CREATE INDEX IF NOT EXISTS solicitudes_acceso_analisis_idx
    ON solicitudes_acceso_contrato (analisis_id, estado);

CREATE TABLE IF NOT EXISTS documentos_indice (
    id             bigserial PRIMARY KEY,
    analisis_id    uuid NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    sha256         text NOT NULL,
    nombre_archivo text NOT NULL,
    ruta_relativa  text NOT NULL DEFAULT '',
    tamano_bytes   bigint NOT NULL DEFAULT 0,
    tipo_documento text NOT NULL DEFAULT 'desconocido',
    subido_por     text NOT NULL DEFAULT '',
    creado         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (analisis_id, sha256)
);

CREATE INDEX IF NOT EXISTS documentos_indice_sha256_idx
    ON documentos_indice (sha256);

CREATE TABLE IF NOT EXISTS cache_lectura_documento (
    sha256            text NOT NULL,
    version_extractor integer NOT NULL,
    datos_json        jsonb NOT NULL,
    paginas           integer NOT NULL DEFAULT 0,
    paginas_sin_texto jsonb NOT NULL DEFAULT '[]'::jsonb,
    codigo_formato    text NOT NULL DEFAULT '',
    actualizado       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sha256, version_extractor)
);
"""


def _uuid_o_nulo(texto: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(texto)
    except (ValueError, AttributeError, TypeError):
        return None


def _contar_campos_informe(informe_raw: object) -> int:
    if not isinstance(informe_raw, dict):
        return 0
    total = 0
    for valor in informe_raw.values():
        if isinstance(valor, dict) and str(valor.get("valor") or "").strip():
            total += 1
    return total


def _tiene_trabajo_propio(fila: dict) -> bool:
    metadatos = fila.get("metadatos") or {}
    if isinstance(metadatos, dict) and metadatos.get("estado") not in (None, "", "cargado"):
        return True
    for campo in ("bitacora", "verificacion_entrega", "gestion_pagos"):
        valor = fila.get(campo) or {}
        if isinstance(valor, dict) and any(valor.values()):
            return True
    return False


def _tiene_edicion_guardada(fila: dict) -> bool:
    """Distingue trabajo guardado por el supervisor frente a un análisis recién ejecutado."""
    metadatos = fila.get("metadatos") or {}
    if isinstance(metadatos, dict) and str(metadatos.get("estado") or "") == "informe_guardado":
        return True
    bitacora = fila.get("bitacora") or {}
    if isinstance(bitacora, dict) and any(bitacora.values()):
        return True
    pagos = fila.get("gestion_pagos") or {}
    if isinstance(pagos, dict) and any(
        pagos.get(k) for k in ("tramites", "validaciones_prefactura", "siif_registrado_supervisor")
    ):
        return True
    entrega = fila.get("verificacion_entrega") or {}
    if isinstance(entrega, dict) and any(
        entrega.get(k) for k in ("recibidas", "token_publico", "enlace_publico_activo", "cerrada")
    ):
        return True
    return False


class ColaboracionPostgresMixin:
    """Métodos de colaboración, índice SHA-256, caché y fusión para ``RepositorioPostgres``."""

    def agregar_colaborador(
        self,
        *,
        analisis_id: str,
        usuario_id: str,
        rol: str = "colaborador",
        origen_vinculo: str = "automatico_sha256",
        agregado_por: str = "",
    ) -> ColaboradorContrato:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None:
            raise ValueError("Identificador de contrato no válido.")
        ahora = datetime.now(timezone.utc)
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO analisis_colaboradores (
                    analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (analisis_id, usuario_id) DO UPDATE SET
                    rol = EXCLUDED.rol
                RETURNING analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                """,
                (aid, usuario_id, rol, origen_vinculo, agregado_por, ahora),
            )
            fila = cursor.fetchone()
            conexion.commit()
        return ColaboradorContrato(
            analisis_id=str(fila["analisis_id"]),
            usuario_id=str(fila["usuario_id"]),
            rol=str(fila["rol"]),
            origen_vinculo=str(fila["origen_vinculo"]),
            agregado_por=str(fila["agregado_por"]),
            creado=fila["creado"],
        )

    def listar_colaboradores(self, analisis_id: str) -> tuple[ColaboradorContrato, ...]:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None:
            return ()
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.analisis_id, c.usuario_id, c.rol, c.origen_vinculo,
                       c.agregado_por, c.creado,
                       COALESCE(u.correo, '') AS correo,
                       COALESCE(u.nombre, '') AS nombre
                  FROM analisis_colaboradores c
                  LEFT JOIN usuarios u ON u.id::text = c.usuario_id
                 WHERE c.analisis_id = %s
                 ORDER BY c.creado ASC
                """,
                (aid,),
            )
            filas = cursor.fetchall()
        return tuple(
            ColaboradorContrato(
                analisis_id=str(f["analisis_id"]),
                usuario_id=str(f["usuario_id"]),
                rol=str(f["rol"]),
                origen_vinculo=str(f["origen_vinculo"]),
                agregado_por=str(f["agregado_por"]),
                creado=f["creado"],
                correo=str(f.get("correo") or ""),
                nombre=str(f.get("nombre") or ""),
            )
            for f in filas
        )

    def retirar_colaborador(self, analisis_id: str, usuario_id: str) -> bool:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None:
            return False
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                "DELETE FROM analisis_colaboradores WHERE analisis_id = %s AND usuario_id = %s",
                (aid, usuario_id),
            )
            borrados = cursor.rowcount
            conexion.commit()
        return borrados > 0

    def usuario_tiene_acceso(self, analisis_id: str, usuario_id: str) -> bool:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None or not usuario_id:
            return False
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                  FROM analisis a
                 WHERE a.id = %s
                   AND a.archivado_en IS NULL
                   AND (
                       a.usuario_id = %s
                       OR EXISTS (
                           SELECT 1 FROM analisis_colaboradores c
                            WHERE c.analisis_id = a.id AND c.usuario_id = %s
                       )
                   )
                """,
                (aid, usuario_id, usuario_id),
            )
            return cursor.fetchone() is not None

    def crear_solicitud_acceso(
        self,
        *,
        analisis_id: str,
        solicitante_id: str,
        evidencia_resumen: str,
        documentos_coincidentes: int,
    ) -> SolicitudAccesoContrato:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None:
            raise ValueError("Identificador de contrato no válido.")
        ahora = datetime.now(timezone.utc)
        nuevo_id = uuid.uuid4()
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM solicitudes_acceso_contrato
                 WHERE analisis_id = %s AND solicitante_id = %s AND estado = 'pendiente'
                """,
                (aid, solicitante_id),
            )
            existente = cursor.fetchone()
            if existente is not None:
                return self._a_solicitud(existente)
            cursor.execute(
                """
                INSERT INTO solicitudes_acceso_contrato (
                    id, analisis_id, solicitante_id, estado, evidencia_resumen,
                    documentos_coincidentes, creado
                )
                VALUES (%s, %s, %s, 'pendiente', %s, %s, %s)
                RETURNING *
                """,
                (nuevo_id, aid, solicitante_id, evidencia_resumen, documentos_coincidentes, ahora),
            )
            fila = cursor.fetchone()
            conexion.commit()
        return self._a_solicitud(fila)

    def listar_solicitudes_acceso(
        self,
        usuario_id: str,
        es_coordinacion: bool = False,
        solo_pendientes: bool = True,
    ) -> tuple[SolicitudAccesoContrato, ...]:
        condiciones: list[str] = []
        params: list[object] = []
        if solo_pendientes:
            condiciones.append("s.estado = 'pendiente'")
        if not es_coordinacion:
            condiciones.append("a.usuario_id = %s")
            params.append(usuario_id)
        where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT s.*, a.numero_proceso,
                       COALESCE(u.correo, '') AS solicitante_correo,
                       COALESCE(u.nombre, '') AS solicitante_nombre
                  FROM solicitudes_acceso_contrato s
                  JOIN analisis a ON a.id = s.analisis_id
                  LEFT JOIN usuarios u ON u.id::text = s.solicitante_id
                  {where}
                 ORDER BY s.creado DESC
                """,
                tuple(params),
            )
            filas = cursor.fetchall()
        return tuple(self._a_solicitud(f) for f in filas)

    def resolver_solicitud_acceso(
        self,
        solicitud_id: str,
        estado: str,
        revisado_por: str,
    ) -> SolicitudAccesoContrato | None:
        sid = _uuid_o_nulo(solicitud_id)
        if sid is None or estado not in {"aprobada", "rechazada"}:
            return None
        ahora = datetime.now(timezone.utc)
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                UPDATE solicitudes_acceso_contrato
                   SET estado = %s, revisado_por = %s, revisado_en = %s
                 WHERE id = %s AND estado = 'pendiente'
                 RETURNING *
                """,
                (estado, revisado_por, ahora, sid),
            )
            fila = cursor.fetchone()
            if fila is not None and estado == "aprobada":
                cursor.execute(
                    """
                    INSERT INTO analisis_colaboradores (
                        analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                    )
                    VALUES (%s, %s, 'colaborador', 'solicitud_aprobada', %s, %s)
                    ON CONFLICT (analisis_id, usuario_id) DO NOTHING
                    """,
                    (fila["analisis_id"], fila["solicitante_id"], revisado_por, ahora),
                )
            conexion.commit()
        return self._a_solicitud(fila) if fila is not None else None

    def registrar_documentos_indice(
        self, analisis_id: str, entradas: Sequence[EntradaIndiceDocumento]
    ) -> None:
        aid = _uuid_o_nulo(analisis_id)
        if aid is None or not entradas:
            return
        with self._conectar() as conexion, conexion.cursor() as cursor:
            for e in entradas:
                cursor.execute(
                    """
                    INSERT INTO documentos_indice (
                        analisis_id, sha256, nombre_archivo, ruta_relativa,
                        tamano_bytes, tipo_documento, subido_por
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (analisis_id, sha256) DO UPDATE SET
                        nombre_archivo = EXCLUDED.nombre_archivo,
                        ruta_relativa = EXCLUDED.ruta_relativa,
                        tipo_documento = CASE
                            WHEN EXCLUDED.tipo_documento <> 'desconocido' THEN EXCLUDED.tipo_documento
                            ELSE documentos_indice.tipo_documento
                        END
                    """,
                    (
                        aid,
                        e.sha256.lower(),
                        e.nombre_archivo,
                        e.ruta_relativa,
                        e.tamano_bytes,
                        e.tipo_documento,
                        e.subido_por,
                    ),
                )
            conexion.commit()

    def buscar_contratos_por_sha256(
        self, hashes: Sequence[str], numero_proceso: str = ""
    ) -> tuple[dict[str, object], ...]:
        limpios = [h.strip().lower() for h in hashes if h and h.strip()]
        proceso = proceso_comparable(numero_proceso)
        if not limpios and not proceso:
            return ()
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT a.id, a.usuario_id, a.numero_proceso, a.actualizado,
                       (SELECT COUNT(*) FROM documentos_indice d WHERE d.analisis_id = a.id) AS total_docs,
                       (SELECT array_agg(d.sha256) FROM documentos_indice d WHERE d.analisis_id = a.id) AS hashes_contrato
                  FROM analisis a
                 WHERE a.archivado_en IS NULL
                   AND (
                       (%s <> '' AND upper(replace(a.numero_proceso, ' ', '')) = %s)
                       OR EXISTS (
                           SELECT 1 FROM documentos_indice d
                            WHERE d.analisis_id = a.id AND d.sha256 = ANY(%s)
                       )
                   )
                """,
                (proceso, proceso, limpios or [""]),
            )
            filas = cursor.fetchall()
        conjunto = set(limpios)
        salida: list[dict[str, object]] = []
        for f in filas:
            existentes = {str(h).lower() for h in (f.get("hashes_contrato") or [])}
            salida.append(
                {
                    "identificador": str(f["id"]),
                    "usuario_id": str(f.get("usuario_id") or ""),
                    "numero_proceso": str(f.get("numero_proceso") or ""),
                    "actualizado": f["actualizado"],
                    "total_documentos_contrato": int(f.get("total_docs") or 0),
                    "coincidencias": len(conjunto & existentes),
                    "hashes_coincidentes": sorted(conjunto & existentes),
                }
            )
        return tuple(salida)

    def obtener_cache_lectura(
        self, sha256: str, version_extractor: int
    ) -> CacheLecturaDocumento | None:
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT sha256, version_extractor, datos_json, paginas,
                       paginas_sin_texto, codigo_formato, actualizado
                  FROM cache_lectura_documento
                 WHERE sha256 = %s AND version_extractor = %s
                """,
                (sha256.lower(), int(version_extractor)),
            )
            fila = cursor.fetchone()
        if fila is None:
            return None
        sin_texto = tuple(int(p) for p in (fila.get("paginas_sin_texto") or []))
        return CacheLecturaDocumento(
            sha256=str(fila["sha256"]),
            version_extractor=int(fila["version_extractor"]),
            datos_json=dict(fila["datos_json"] or {}),
            paginas=int(fila.get("paginas") or 0),
            paginas_sin_texto=sin_texto,
            codigo_formato=str(fila.get("codigo_formato") or ""),
            actualizado=fila.get("actualizado"),
        )

    def guardar_cache_lectura(self, entrada: CacheLecturaDocumento) -> None:
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO cache_lectura_documento (
                    sha256, version_extractor, datos_json, paginas,
                    paginas_sin_texto, codigo_formato, actualizado
                )
                VALUES (%s, %s, %s::jsonb, %s, %s::jsonb, %s, now())
                ON CONFLICT (sha256, version_extractor) DO UPDATE SET
                    datos_json = EXCLUDED.datos_json,
                    paginas = EXCLUDED.paginas,
                    paginas_sin_texto = EXCLUDED.paginas_sin_texto,
                    codigo_formato = EXCLUDED.codigo_formato,
                    actualizado = now()
                """,
                (
                    entrada.sha256.lower(),
                    int(entrada.version_extractor),
                    json.dumps(entrada.datos_json, ensure_ascii=False),
                    int(entrada.paginas),
                    json.dumps(list(entrada.paginas_sin_texto)),
                    entrada.codigo_formato,
                ),
            )
            conexion.commit()

    def fusionar_duplicados(self) -> ResultadoMigracionDuplicados:
        grupos: dict[str, list[dict]] = defaultdict(list)
        detalles: list[dict[str, str]] = []
        duplicados_total = 0
        ahora = datetime.now(timezone.utc)
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, usuario_id, numero_proceso, actualizado, expediente, informe,
                       metadatos, bitacora, verificacion_entrega, gestion_pagos
                  FROM analisis
                 WHERE archivado_en IS NULL AND numero_proceso <> ''
                """
            )
            for fila in cursor.fetchall():
                clave = proceso_comparable(str(fila["numero_proceso"]))
                if clave:
                    grupos[clave].append(fila)
            grupos_dup = {k: v for k, v in grupos.items() if len(v) > 1}
            for clave_proc, filas in grupos_dup.items():
                candidatos = [
                    CandidatoFusion(
                        identificador=str(f["id"]),
                        campos_informe_llenos=_contar_campos_informe(f.get("informe")),
                        total_documentos=len((f.get("expediente") or {}).get("documentos") or []),
                        tiene_trabajo_propio=_tiene_trabajo_propio(f),
                        actualizado=f["actualizado"],
                        tiene_edicion_guardada=_tiene_edicion_guardada(f),
                    )
                    for f in filas
                ]
                principal_id = elegir_principal_fusion(candidatos)
                principal = next(f for f in filas if str(f["id"]) == principal_id)
                for dup in filas:
                    dup_id = str(dup["id"])
                    if dup_id == principal_id:
                        continue
                    dup_usuario = str(dup.get("usuario_id") or "")
                    if dup_usuario and dup_usuario != str(principal.get("usuario_id") or ""):
                        cursor.execute(
                            """
                            INSERT INTO analisis_colaboradores (
                                analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                            )
                            VALUES (%s, %s, 'colaborador', 'migracion_duplicado', 'sistema', %s)
                            ON CONFLICT (analisis_id, usuario_id) DO NOTHING
                            """,
                            (principal["id"], dup_usuario, ahora),
                        )
                    cursor.execute(
                        """
                        INSERT INTO analisis_colaboradores (
                            analisis_id, usuario_id, rol, origen_vinculo, agregado_por, creado
                        )
                        SELECT %s, usuario_id, rol, 'migracion_duplicado', agregado_por, creado
                          FROM analisis_colaboradores
                         WHERE analisis_id = %s
                        ON CONFLICT (analisis_id, usuario_id) DO NOTHING
                        """,
                        (principal["id"], dup["id"]),
                    )
                    cursor.execute(
                        """
                        INSERT INTO documentos_indice (
                            analisis_id, sha256, nombre_archivo, ruta_relativa,
                            tamano_bytes, tipo_documento, subido_por, creado
                        )
                        SELECT %s, sha256, nombre_archivo, ruta_relativa,
                               tamano_bytes, tipo_documento, subido_por, creado
                          FROM documentos_indice
                         WHERE analisis_id = %s
                        ON CONFLICT (analisis_id, sha256) DO NOTHING
                        """,
                        (principal["id"], dup["id"]),
                    )
                    cursor.execute(
                        """
                        UPDATE analisis
                           SET archivado_en = %s, fusionado_en_id = %s
                         WHERE id = %s
                        """,
                        (ahora, principal["id"], dup["id"]),
                    )
                    evento = EventoAuditoria(
                        identificador=str(uuid.uuid4()),
                        usuario_id="sistema",
                        accion="fusionar_duplicado",
                        recurso_tipo="analisis",
                        recurso_id=dup_id,
                        propietario_id=str(principal.get("usuario_id") or ""),
                        detalle=f"Duplicado de {clave_proc} fusionado en {principal_id}.",
                        creado=ahora,
                    )
                    cursor.execute(
                        """
                        INSERT INTO registro_auditoria (
                            id, usuario_id, accion, recurso_tipo, recurso_id,
                            propietario_id, detalle, creado
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            evento.identificador,
                            evento.usuario_id,
                            evento.accion,
                            evento.recurso_tipo,
                            evento.recurso_id,
                            evento.propietario_id,
                            evento.detalle,
                            evento.creado,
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
            conexion.commit()
        return ResultadoMigracionDuplicados(
            grupos_procesados=len(grupos_dup),
            duplicados_archivados=duplicados_total,
            detalles=tuple(detalles),
        )

    @staticmethod
    def _a_solicitud(fila: dict) -> SolicitudAccesoContrato:
        return SolicitudAccesoContrato(
            identificador=str(fila["id"]),
            analisis_id=str(fila["analisis_id"]),
            solicitante_id=str(fila["solicitante_id"]),
            estado=str(fila["estado"]),
            evidencia_resumen=str(fila.get("evidencia_resumen") or ""),
            documentos_coincidentes=int(fila.get("documentos_coincidentes") or 0),
            creado=fila["creado"],
            revisado_por=str(fila.get("revisado_por") or ""),
            revisado_en=fila.get("revisado_en"),
            numero_proceso=str(fila.get("numero_proceso") or ""),
            solicitante_correo=str(fila.get("solicitante_correo") or ""),
            solicitante_nombre=str(fila.get("solicitante_nombre") or ""),
        )
