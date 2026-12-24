"""Persistencia del histórico de análisis en PostgreSQL.

Usa el PostgreSQL nativo del equipo en ``127.0.0.1:5434``. El expediente, el informe y los
hallazgos se guardan como JSON porque el formato del SENA cambia de versión y una tabla por
campo quedaría desactualizada; los ítems de precio sí van a una tabla propia, porque sobre
ellos se consulta para comparar precios entre procesos del Centro.

Guardar es idempotente: dos análisis del mismo número de proceso actualizan la misma fila.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qsl, unquote, urlsplit

import psycopg
import psycopg.conninfo
from psycopg.rows import dict_row

from app.adaptadores.colaboracion_postgres import (
    ESQUEMA_COLABORACION_POSTGRES,
    ColaboracionPostgresMixin,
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
    id               uuid PRIMARY KEY,
    google_sub       text NOT NULL UNIQUE,
    correo           text NOT NULL,
    nombre           text NOT NULL DEFAULT '',
    rol              text NOT NULL DEFAULT 'supervisor',
    acepto_datos_en  timestamptz,
    version_politica text NOT NULL DEFAULT '',
    clave_hash       text NOT NULL DEFAULT '',
    origen           text NOT NULL DEFAULT 'google',
    creado           timestamptz NOT NULL DEFAULT now(),
    ultimo_acceso    timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE usuarios
    ADD COLUMN IF NOT EXISTS clave_hash text NOT NULL DEFAULT '';

ALTER TABLE usuarios
    ADD COLUMN IF NOT EXISTS origen text NOT NULL DEFAULT 'google';

CREATE INDEX IF NOT EXISTS usuarios_correo_idx
    ON usuarios (lower(correo));

CREATE TABLE IF NOT EXISTS registro_auditoria (
    id             uuid PRIMARY KEY,
    usuario_id     text NOT NULL,
    accion         text NOT NULL,
    recurso_tipo   text NOT NULL DEFAULT '',
    recurso_id     text NOT NULL DEFAULT '',
    propietario_id text NOT NULL DEFAULT '',
    detalle        text NOT NULL DEFAULT '',
    creado         timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS auditoria_creado_idx
    ON registro_auditoria (creado DESC);

CREATE TABLE IF NOT EXISTS perfiles_supervisor (
    usuario_id   text PRIMARY KEY,
    datos_json   jsonb NOT NULL,
    actualizado  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS analisis (
    id               uuid PRIMARY KEY,
    usuario_id       text NOT NULL DEFAULT '',
    numero_proceso   text NOT NULL DEFAULT '',
    objeto           text NOT NULL DEFAULT '',
    creado           timestamptz NOT NULL DEFAULT now(),
    actualizado      timestamptz NOT NULL DEFAULT now(),
    valor_adjudicado numeric,
    expediente       jsonb NOT NULL,
    informe          jsonb NOT NULL,
    hallazgos        jsonb NOT NULL DEFAULT '[]'::jsonb,
    sintesis         text NOT NULL DEFAULT '',
    metadatos        jsonb NOT NULL DEFAULT '{}'::jsonb,
    bitacora         jsonb NOT NULL DEFAULT '{}'::jsonb,
    verificacion_entrega jsonb NOT NULL DEFAULT '{}'::jsonb,
    token_entrega    text NOT NULL DEFAULT '',
    gestion_pagos    jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- La bitácora de la Sección 7 llegó después: las bases ya creadas necesitan la columna.
ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS bitacora jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS usuario_id text NOT NULL DEFAULT '';

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS verificacion_entrega jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS token_entrega text NOT NULL DEFAULT '';

ALTER TABLE analisis
    ADD COLUMN IF NOT EXISTS gestion_pagos jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS analisis_token_entrega_idx
    ON analisis (token_entrega);

DROP INDEX IF EXISTS analisis_numero_proceso_unico;

CREATE UNIQUE INDEX IF NOT EXISTS analisis_usuario_proceso_unico
    ON analisis (usuario_id, numero_proceso)
    WHERE numero_proceso <> '';

CREATE INDEX IF NOT EXISTS analisis_usuario_idx
    ON analisis (usuario_id);

CREATE TABLE IF NOT EXISTS item_precio (
    id             bigserial PRIMARY KEY,
    analisis_id    uuid NOT NULL REFERENCES analisis (id) ON DELETE CASCADE,
    numero_proceso text NOT NULL DEFAULT '',
    numero         integer NOT NULL,
    descripcion    text NOT NULL,
    unidad         text NOT NULL DEFAULT '',
    cantidad       numeric NOT NULL DEFAULT 1,
    valor          numeric,
    registrado     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS item_precio_descripcion
    ON item_precio USING gin (to_tsvector('spanish', descripcion));
"""


def _uuid_o_nulo(texto: str) -> uuid.UUID | None:
    """PostgreSQL falla al comparar una columna ``uuid`` con un texto que no lo es.

    Con ``NULL`` la consulta no encuentra ninguna fila, que es la respuesta correcta.
    """
    try:
        return uuid.UUID(texto)
    except (ValueError, AttributeError, TypeError):
        return None


@dataclass
class ConfiguracionPostgres:
    """Datos de conexión al PostgreSQL."""

    host: str = "127.0.0.1"
    puerto: int = 5434
    base: str = "supervision_contratos"
    usuario: str = "postgres"
    clave: str = ""
    espera_conexion_seg: int = 2
    parametros: dict[str, str] = field(default_factory=dict)

    @classmethod
    def desde_url(cls, url: str, espera_conexion_seg: int = 2) -> ConfiguracionPostgres:
        """Construye la configuración a partir de una cadena ``DATABASE_URL``."""
        bruto = url.strip()
        if not bruto:
            raise ValueError("DATABASE_URL no puede estar vacía.")
        partes = urlsplit(bruto)
        if partes.scheme.lower() not in {"postgres", "postgresql"}:
            raise ValueError(
                "DATABASE_URL debe usar el esquema postgres:// o postgresql://."
            )
        host = (partes.hostname or "").strip()
        if not host:
            raise ValueError("DATABASE_URL debe incluir el host del servidor PostgreSQL.")
        puerto = partes.port or 5432
        base = unquote(partes.path.lstrip("/")).strip() or "supervision_contratos"
        usuario = unquote(partes.username or "").strip() or "postgres"
        clave = unquote(partes.password or "")
        parametros = {
            clave_param: valor_param
            for clave_param, valor_param in parse_qsl(
                partes.query, keep_blank_values=False
            )
            if clave_param and valor_param
        }
        return cls(
            host=host,
            puerto=puerto,
            base=base,
            usuario=usuario,
            clave=clave,
            espera_conexion_seg=espera_conexion_seg,
            parametros=parametros,
        )

    def conninfo(self, base: str | None = None) -> str:
        argumentos: dict[str, str | int] = {
            "host": self.host,
            "port": self.puerto,
            "dbname": base or self.base,
            "user": self.usuario,
        }
        if self.clave:
            argumentos["password"] = self.clave
        for clave_param, valor_param in self.parametros.items():
            if clave_param not in argumentos and valor_param:
                argumentos[clave_param] = valor_param
        argumentos.setdefault("connect_timeout", self.espera_conexion_seg)
        return psycopg.conninfo.make_conninfo(**argumentos)


class RepositorioPostgres(ColaboracionPostgresMixin):
    """Repositorio de análisis sobre PostgreSQL."""

    def __init__(self, configuracion: ConfiguracionPostgres | None = None) -> None:
        self.configuracion = configuracion or ConfiguracionPostgres()

    # ---------------------------------------------------------------- conexión

    def _conectar(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self.configuracion.conninfo(), row_factory=dict_row)
        except psycopg.Error as error:
            raise RepositorioNoDisponible(
                f"No se pudo conectar a PostgreSQL en {self.configuracion.host}:"
                f"{self.configuracion.puerto}: {error}"
            ) from error

    def preparar(self) -> bool:
        """Crea la base y el esquema si no existen.

        Devuelve ``True`` si creó la base de datos nueva o ``False`` si ya existía
        y se omitió su creación. Es idempotente.
        """
        creada = self._crear_base_si_falta()
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(ESQUEMA)
                cursor.execute(ESQUEMA_COLABORACION_POSTGRES)
            conexion.commit()
        return creada

    def _crear_base_si_falta(self) -> bool:
        try:
            with psycopg.connect(self.configuracion.conninfo()):
                return False
        except psycopg.OperationalError as error:
            if "does not exist" not in str(error) and "no existe" not in str(error):
                raise RepositorioNoDisponible(
                    f"No se pudo conectar a PostgreSQL: {error}"
                ) from error
        try:
            with psycopg.connect(
                self.configuracion.conninfo("postgres"), autocommit=True
            ) as conexion:
                with conexion.cursor() as cursor:
                    cursor.execute(f'CREATE DATABASE "{self.configuracion.base}"')
            return True
        except psycopg.Error as error:
            raise RepositorioNoDisponible(
                f"No se pudo crear la base {self.configuracion.base}: {error}"
            ) from error

    def disponible(self) -> bool:
        """Indica si la base responde, sin lanzar excepción."""
        try:
            with self._conectar():
                return True
        except RepositorioNoDisponible:
            return False

    # ---------------------------------------------------------------- escritura

    def guardar(self, analisis: AnalisisGuardado, version_esperada: int | None = None) -> str:
        identificador = analisis.identificador or str(uuid.uuid4())
        ahora = datetime.now(timezone.utc)
        token_entrega = (
            analisis.verificacion_entrega.token_publico.strip()
            if analisis.verificacion_entrega.enlace_publico_activo
            else ""
        )
        verificacion_json = json.dumps(a_dict(analisis.verificacion_entrega))
        pagos_json = json.dumps(a_dict(analisis.gestion_pagos))
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                clave_bloqueo = identificador or analisis.numero_proceso or "nuevo"
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (clave_bloqueo,))
                existente = self._buscar_fila(cursor, identificador, analisis.numero_proceso)
                if existente is not None:
                    identificador = str(existente["id"])
                    version_actual = int(existente.get("version") or 1)
                    if version_esperada is not None and version_actual != int(version_esperada):
                        raise ConflictoVersion(identificador, version_actual, int(version_esperada))
                    usuario_final = str(existente.get("usuario_id") or "") or analisis.usuario_id
                    cursor.execute(
                        """
                        UPDATE analisis
                           SET usuario_id = %s,
                               numero_proceso = %s,
                               objeto = %s,
                               actualizado = %s,
                               valor_adjudicado = %s,
                               expediente = %s,
                               informe = %s,
                               hallazgos = %s,
                               sintesis = %s,
                               metadatos = %s,
                               bitacora = %s,
                               verificacion_entrega = %s,
                               token_entrega = %s,
                               gestion_pagos = %s,
                               version = version + 1
                         WHERE id = %s
                     RETURNING version
                        """,
                        (
                            usuario_final,
                            analisis.numero_proceso,
                            analisis.objeto,
                            ahora,
                            analisis.expediente.valor_adjudicado,
                            json.dumps(a_dict(analisis.expediente)),
                            json.dumps(a_dict(analisis.informe)),
                            json.dumps(a_dict(analisis.hallazgos)),
                            analisis.sintesis,
                            json.dumps(analisis.metadatos),
                            json.dumps(a_dict(analisis.bitacora)),
                            verificacion_json,
                            token_entrega,
                            pagos_json,
                            identificador,
                        ),
                    )
                    fila_ver = cursor.fetchone()
                    analisis.version = int(fila_ver["version"]) if fila_ver else version_actual + 1
                else:
                    analisis.version = 1
                    cursor.execute(
                        """
                        INSERT INTO analisis (id, usuario_id, numero_proceso, objeto, creado,
                                              actualizado, valor_adjudicado, expediente, informe,
                                              hallazgos, sintesis, metadatos, bitacora,
                                              verificacion_entrega, token_entrega, gestion_pagos,
                                              version)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
                        """,
                        (
                            identificador,
                            analisis.usuario_id,
                            analisis.numero_proceso,
                            analisis.objeto,
                            analisis.creado or ahora,
                            ahora,
                            analisis.expediente.valor_adjudicado,
                            json.dumps(a_dict(analisis.expediente)),
                            json.dumps(a_dict(analisis.informe)),
                            json.dumps(a_dict(analisis.hallazgos)),
                            analisis.sintesis,
                            json.dumps(analisis.metadatos),
                            json.dumps(a_dict(analisis.bitacora)),
                            verificacion_json,
                            token_entrega,
                            pagos_json,
                        ),
                    )
                self._reemplazar_items(cursor, identificador, analisis)
            conexion.commit()
        analisis.identificador = identificador
        return identificador

    @staticmethod
    def _buscar_fila(cursor, identificador: str, numero_proceso: str):
        cursor.execute(
            "SELECT id, usuario_id, version FROM analisis WHERE id = %s",
            (_uuid_o_nulo(identificador),),
        )
        fila = cursor.fetchone()
        if fila is not None:
            return fila
        if not numero_proceso:
            return None
        cursor.execute(
            """
            SELECT id, usuario_id, version FROM analisis
             WHERE numero_proceso = %s AND archivado_en IS NULL
             ORDER BY actualizado DESC
             LIMIT 1
            """,
            (numero_proceso,),
        )
        return cursor.fetchone()

    @staticmethod
    def _reemplazar_items(cursor, identificador: str, analisis: AnalisisGuardado) -> None:
        cursor.execute("DELETE FROM item_precio WHERE analisis_id = %s", (identificador,))
        for item in analisis.expediente.items:
            valor = item.promedio_declarado
            if valor is None and item.cotizaciones:
                valor = sum((c.valor for c in item.cotizaciones), Decimal(0)) / Decimal(
                    len(item.cotizaciones)
                )
            cursor.execute(
                """
                INSERT INTO item_precio (analisis_id, numero_proceso, numero, descripcion,
                                         unidad, cantidad, valor)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    identificador,
                    analisis.numero_proceso,
                    item.numero,
                    item.descripcion[:4000],
                    item.unidad,
                    item.cantidad,
                    valor,
                ),
            )

    def eliminar(self, identificador: str) -> bool:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute("DELETE FROM analisis WHERE id = %s", (_uuid_o_nulo(identificador),))
                borrados = cursor.rowcount
            conexion.commit()
        return borrados > 0

    # ---------------------------------------------------------------- lectura

    def obtener(self, identificador: str) -> AnalisisGuardado | None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute("SELECT * FROM analisis WHERE id = %s", (_uuid_o_nulo(identificador),))
                fila = cursor.fetchone()
        if fila is None:
            return None
        return self._a_analisis(fila)

    def obtener_todos(self) -> tuple[AnalisisGuardado, ...]:
        """Todos los análisis en una sola consulta, para la copia de seguridad."""
        with self._conectar() as conexion, conexion.cursor() as cursor:
            cursor.execute("SELECT * FROM analisis ORDER BY actualizado DESC")
            return tuple(self._a_analisis(fila) for fila in cursor.fetchall())

    def obtener_por_carpeta(self, carpeta: str) -> AnalisisGuardado | None:
        if not carpeta:
            return None
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT * FROM analisis
                     WHERE metadatos->>'carpeta' = %s AND archivado_en IS NULL
                     ORDER BY actualizado DESC
                     LIMIT 1
                    """,
                    (carpeta,),
                )
                fila = cursor.fetchone()
        return self._a_analisis(fila) if fila is not None else None

    def obtener_por_token_entrega(self, token: str) -> AnalisisGuardado | None:
        limpio = token.strip()
        if not limpio:
            return None
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT * FROM analisis
                     WHERE token_entrega = %s
                     ORDER BY actualizado DESC
                     LIMIT 1
                    """,
                    (limpio,),
                )
                fila = cursor.fetchone()
        if fila is None:
            return None
        analisis = self._a_analisis(fila)
        if not analisis.verificacion_entrega.enlace_publico_activo:
            return None
        return analisis

    def contar(self) -> int:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) AS total FROM analisis WHERE archivado_en IS NULL")
                fila = cursor.fetchone()
        return int(fila["total"]) if fila is not None else 0

    def listar(
        self, limite: int = 50, usuario_id: str | None = None
    ) -> tuple[ResumenAnalisis, ...]:
        condiciones = ["a.archivado_en IS NULL"]
        params: list[object] = []
        if usuario_id is not None:
            condiciones.append(
                "(a.usuario_id = %s OR EXISTS ("
                "SELECT 1 FROM analisis_colaboradores c "
                "WHERE c.analisis_id = a.id AND c.usuario_id = %s))"
            )
            params.extend((usuario_id, usuario_id))
        limite_sql = " LIMIT %s" if limite > 0 else ""
        if limite > 0:
            params.append(limite)
        sql = f"""
            SELECT a.id, a.usuario_id, a.numero_proceso, a.objeto, a.actualizado,
                   a.valor_adjudicado, a.hallazgos, a.expediente, a.informe, a.metadatos,
                   COALESCE(a.version, 1) AS version,
                   (SELECT COUNT(*) FROM analisis_colaboradores c WHERE c.analisis_id = a.id) AS extra_colab
              FROM analisis a
             WHERE {' AND '.join(condiciones)}
             ORDER BY a.actualizado DESC{limite_sql}
        """
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(sql, tuple(params))
                filas = cursor.fetchall()
        resumenes: list[ResumenAnalisis] = []
        for fila in filas:
            hallazgos = fila["hallazgos"] or []
            expediente_raw = fila["expediente"] or {}
            informe_raw = fila["informe"] or {}
            metadatos = fila["metadatos"] or {}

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
            estado = str(metadatos.get("estado") or "analizado")
            pendientes = (
                len(informe_obj.pendientes())
                if informe_obj is not None and estado != "cargado"
                else 0
            )

            resumenes.append(
                ResumenAnalisis(
                    identificador=str(fila["id"]),
                    numero_proceso=fila["numero_proceso"],
                    objeto=fila["objeto"],
                    actualizado=fila["actualizado"],
                    hallazgos_altos=sum(1 for h in hallazgos if h.get("severidad") == "alta"),
                    valor_adjudicado=fila["valor_adjudicado"],
                    numero_contrato=numero_contrato,
                    contratista=contratista,
                    total_documentos=len(documentos),
                    documentos=documentos,
                    campos_pendientes=pendientes,
                    carpeta=str(metadatos.get("carpeta") or ""),
                    estado=estado,
                    usuario_id=str(fila.get("usuario_id") or ""),
                    version=int(fila.get("version") or 1),
                    rol_acceso=(
                        "propietario"
                        if usuario_id is None or str(fila.get("usuario_id") or "") == usuario_id
                        else "colaborador"
                    ),
                    total_colaboradores=1 + int(fila.get("extra_colab") or 0),
                )
            )
        return tuple(resumenes)

    def precios_historicos(
        self, descripcion: str, limite: int = 20
    ) -> tuple[PrecioHistorico, ...]:
        consulta = " | ".join(
            palabra for palabra in descripcion.split()[:8] if len(palabra) > 3
        )
        if not consulta:
            return ()
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT numero_proceso, descripcion, unidad, cantidad, valor, registrado
                      FROM item_precio
                     WHERE valor IS NOT NULL
                       AND to_tsvector('spanish', descripcion) @@ to_tsquery('spanish', %s)
                     ORDER BY registrado DESC
                     LIMIT %s
                    """,
                    (consulta, limite),
                )
                filas = cursor.fetchall()
        return tuple(
            PrecioHistorico(
                numero_proceso=fila["numero_proceso"],
                descripcion=fila["descripcion"],
                unidad=fila["unidad"],
                cantidad=fila["cantidad"],
                valor=fila["valor"],
                fecha=fila["registrado"],
            )
            for fila in filas
        )

    @staticmethod
    def _a_analisis(fila: dict) -> AnalisisGuardado:
        return AnalisisGuardado(
            identificador=str(fila["id"]),
            numero_proceso=fila["numero_proceso"],
            objeto=fila["objeto"],
            creado=fila["creado"],
            actualizado=fila["actualizado"],
            expediente=desde_dict(Expediente, fila["expediente"]),
            informe=desde_dict(InformeSupervision, fila["informe"]),
            hallazgos=tuple(desde_dict(Hallazgo, h) for h in (fila["hallazgos"] or [])),
            sintesis=fila["sintesis"],
            metadatos=fila["metadatos"] or {},
            bitacora=desde_dict(BitacoraModificaciones, fila.get("bitacora") or {}),
            usuario_id=str(fila.get("usuario_id") or ""),
            verificacion_entrega=desde_dict(
                VerificacionEntrega, fila.get("verificacion_entrega") or {}
            ),
            gestion_pagos=desde_dict(
                GestionPagosContrato, fila.get("gestion_pagos") or {}
            ),
            version=int(fila.get("version") or 1),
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
        ahora = datetime.now(timezone.utc)
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM usuarios WHERE google_sub = %s",
                    (google_sub,),
                )
                fila = cursor.fetchone()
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
                    cursor.execute(
                        """
                        UPDATE usuarios
                           SET correo = %s,
                               nombre = %s,
                               rol = %s,
                               ultimo_acceso = %s
                         WHERE id = %s
                     RETURNING *
                        """,
                        (correo_norm, nombre_final, rol_final, ahora, fila["id"]),
                    )
                    actualizada = cursor.fetchone()
                    conexion.commit()
                    return self._a_usuario(actualizada)

                cursor.execute(
                    "SELECT * FROM usuarios WHERE lower(correo) = %s",
                    (correo_norm,),
                )
                fila_correo = cursor.fetchone()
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
                    cursor.execute(
                        """
                        UPDATE usuarios
                           SET google_sub = %s,
                               correo = %s,
                               nombre = %s,
                               rol = %s,
                               origen = 'google',
                               clave_hash = '',
                               ultimo_acceso = %s
                         WHERE id = %s
                     RETURNING *
                        """,
                        (google_sub, correo_norm, nombre_final, rol_final, ahora, fila_correo["id"]),
                    )
                    vinculada = cursor.fetchone()
                    conexion.commit()
                    return self._a_usuario(vinculada)

                nuevo_id = str(uuid.uuid4())
                cursor.execute(
                    """
                    INSERT INTO usuarios (
                        id, google_sub, correo, nombre, rol, acepto_datos_en,
                        version_politica, origen, creado, ultimo_acceso
                    )
                    VALUES (%s, %s, %s, %s, %s, NULL, '', 'google', %s, %s)
                    RETURNING *
                    """,
                    (nuevo_id, google_sub, correo_norm, nombre, rol_predeterminado, ahora, ahora),
                )
                nueva = cursor.fetchone()
            conexion.commit()
        return self._a_usuario(nueva)

    def obtener_usuario(self, usuario_id: str) -> Usuario | None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute("SELECT * FROM usuarios WHERE id = %s", (_uuid_o_nulo(usuario_id),))
                fila = cursor.fetchone()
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
        ahora = datetime.now(timezone.utc)
        nuevo_id = str(uuid.uuid4())
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM usuarios WHERE lower(correo) = %s",
                    (correo_norm,),
                )
                if cursor.fetchone() is not None:
                    raise ValueError("Ya existe una cuenta registrada con ese correo electrónico.")
                cursor.execute(
                    """
                    INSERT INTO usuarios (
                        id, google_sub, correo, nombre, rol, acepto_datos_en,
                        version_politica, clave_hash, origen, creado, ultimo_acceso
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'local', %s, %s)
                    RETURNING *
                    """,
                    (
                        nuevo_id,
                        f"local:{nuevo_id}",
                        correo_norm,
                        nombre.strip(),
                        rol,
                        acepto_datos_en,
                        version_politica,
                        clave_hash,
                        ahora,
                        ahora,
                    ),
                )
                fila = cursor.fetchone()
            conexion.commit()
        return self._a_usuario(fila)

    def obtener_usuario_por_correo(self, correo: str) -> Usuario | None:
        correo_norm = correo.strip().lower()
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM usuarios WHERE lower(correo) = %s ORDER BY creado ASC LIMIT 1",
                    (correo_norm,),
                )
                fila = cursor.fetchone()
        return self._a_usuario(fila) if fila is not None else None

    def obtener_clave_hash_usuario(self, usuario_id: str) -> str:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT clave_hash FROM usuarios WHERE id = %s",
                    (_uuid_o_nulo(usuario_id),),
                )
                fila = cursor.fetchone()
        if fila is None:
            return ""
        return str(fila.get("clave_hash") or "")

    def registrar_ultimo_acceso(self, usuario_id: str, fecha: datetime) -> Usuario | None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "UPDATE usuarios SET ultimo_acceso = %s WHERE id = %s RETURNING *",
                    (fecha, _uuid_o_nulo(usuario_id)),
                )
                fila = cursor.fetchone()
            conexion.commit()
        return self._a_usuario(fila) if fila is not None else None

    def listar_usuarios(self, limite: int = 200) -> tuple[Usuario, ...]:
        sql = "SELECT * FROM usuarios ORDER BY creado DESC"
        params: tuple[object, ...] = ()
        if limite > 0:
            sql += " LIMIT %s"
            params = (limite,)
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(sql, params)
                filas = cursor.fetchall()
        return tuple(self._a_usuario(fila) for fila in filas)

    def actualizar_rol_usuario(self, usuario_id: str, rol: RolUsuario) -> Usuario | None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "UPDATE usuarios SET rol = %s WHERE id = %s RETURNING *",
                    (rol, _uuid_o_nulo(usuario_id)),
                )
                fila = cursor.fetchone()
            conexion.commit()
        return self._a_usuario(fila) if fila is not None else None

    def registrar_aceptacion_datos(
        self,
        usuario_id: str,
        version_politica: str,
        fecha: datetime,
    ) -> Usuario | None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE usuarios
                       SET acepto_datos_en = %s,
                           version_politica = %s
                     WHERE id = %s
                 RETURNING *
                    """,
                    (fecha, version_politica, usuario_id),
                )
                fila = cursor.fetchone()
            conexion.commit()
        return self._a_usuario(fila) if fila is not None else None

    def registrar_auditoria(self, evento: EventoAuditoria) -> None:
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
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
            conexion.commit()

    def listar_auditoria(self, limite: int = 100) -> tuple[EventoAuditoria, ...]:
        sql = "SELECT * FROM registro_auditoria ORDER BY creado DESC"
        params: tuple[object, ...] = ()
        if limite > 0:
            sql += " LIMIT %s"
            params = (limite,)
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(sql, params)
                filas = cursor.fetchall()
        return tuple(
            EventoAuditoria(
                identificador=str(fila["id"]),
                usuario_id=str(fila["usuario_id"]),
                accion=str(fila["accion"]),
                recurso_tipo=str(fila["recurso_tipo"]),
                recurso_id=str(fila["recurso_id"]),
                propietario_id=str(fila["propietario_id"]),
                detalle=str(fila["detalle"]),
                creado=fila["creado"],
            )
            for fila in filas
        )

    # ---------------------------------------------------------------- respaldo de cuentas

    _TABLAS_CUENTAS = {
        "usuarios": (
            "id", "google_sub", "correo", "nombre", "rol", "acepto_datos_en", "version_politica",
            "clave_hash", "origen", "creado", "ultimo_acceso",
        ),
        "perfiles_supervisor": ("usuario_id", "datos_json", "actualizado"),
        "registro_auditoria": (
            "id", "usuario_id", "accion", "recurso_tipo", "recurso_id", "propietario_id",
            "detalle", "creado",
        ),
    }

    def exportar_cuentas(self) -> dict[str, list[dict]]:
        """Usuarios, perfiles y auditoría para la copia de seguridad.

        Incluye las huellas de las contraseñas, igual que la copia de SQLite: sin ellas nadie
        podría volver a entrar con su cuenta local después de restaurar.
        """
        cuentas: dict[str, list[dict]] = {}
        with self._conectar() as conexion, conexion.cursor() as cursor:
            for tabla, columnas in self._TABLAS_CUENTAS.items():
                cursor.execute(f"SELECT {', '.join(columnas)} FROM {tabla}")
                cuentas[tabla] = [
                    {
                        columna: valor if isinstance(valor, dict) else a_dict(valor)
                        for columna, valor in fila.items()
                    }
                    for fila in cursor.fetchall()
                ]
        return cuentas

    def importar_cuentas(self, cuentas: dict[str, list[dict]]) -> dict[str, str]:
        """Agrega las cuentas que falten, sin pisar las vigentes.

        Devuelve a qué cuenta actual corresponde cada una del respaldo: si alguien volvió a
        registrarse con el mismo correo, sus contratos deben quedar en la cuenta que usa hoy.
        """
        equivalencias: dict[str, str] = {}
        with self._conectar() as conexion, conexion.cursor() as cursor:
            for fila in cuentas.get("usuarios") or []:
                cursor.execute(
                    "SELECT id FROM usuarios WHERE id::text = %s OR google_sub = %s "
                    "OR lower(correo) = lower(%s) ORDER BY (id::text = %s) DESC LIMIT 1",
                    (fila["id"], fila["google_sub"], fila["correo"], fila["id"]),
                )
                vigente = cursor.fetchone()
                if vigente is None:
                    self._insertar_cuenta(cursor, "usuarios", fila)
                equivalencias[fila["id"]] = str(vigente["id"]) if vigente else fila["id"]
            for fila in cuentas.get("perfiles_supervisor") or []:
                dueno = equivalencias.get(fila["usuario_id"], fila["usuario_id"])
                self._insertar_cuenta(
                    cursor,
                    "perfiles_supervisor",
                    {**fila, "usuario_id": dueno, "datos_json": json.dumps(fila["datos_json"])},
                )
            for fila in cuentas.get("registro_auditoria") or []:
                self._insertar_cuenta(cursor, "registro_auditoria", fila)
            conexion.commit()
        return equivalencias

    @classmethod
    def _insertar_cuenta(cls, cursor, tabla: str, fila: dict) -> None:
        columnas = cls._TABLAS_CUENTAS[tabla]
        cursor.execute(
            f"INSERT INTO {tabla} ({', '.join(columnas)}) "
            f"VALUES ({', '.join(['%s'] * len(columnas))}) ON CONFLICT DO NOTHING",
            [fila.get(columna) for columna in columnas],
        )

    @staticmethod
    def _a_usuario(fila: dict) -> Usuario:
        rol_raw = str(fila["rol"] or "supervisor")
        rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"
        origen_raw = str(fila.get("origen") or "google")
        return Usuario(
            identificador=str(fila["id"]),
            google_sub=str(fila["google_sub"]),
            correo=str(fila["correo"]),
            nombre=str(fila["nombre"]),
            rol=rol,
            creado=fila["creado"],
            ultimo_acceso=fila["ultimo_acceso"],
            acepto_datos_en=fila.get("acepto_datos_en"),
            version_politica=str(fila.get("version_politica") or ""),
            origen="local" if origen_raw == "local" else "google",
        )

    def obtener_perfil_supervisor(self, usuario_id: str) -> PerfilSupervisor | None:
        from app.dominio.tramite_pago import PerfilSupervisor

        clave = (usuario_id or "__local__").strip() or "__local__"
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    "SELECT datos_json FROM perfiles_supervisor WHERE usuario_id = %s",
                    (clave,),
                )
                fila = cursor.fetchone()
        if fila is None:
            return None
        bruto = fila["datos_json"]
        if isinstance(bruto, str):
            bruto = json.loads(bruto)
        return desde_dict(PerfilSupervisor, bruto)

    def guardar_perfil_supervisor(
        self, usuario_id: str, perfil: PerfilSupervisor
    ) -> PerfilSupervisor:
        clave = (usuario_id or "__local__").strip() or "__local__"
        datos = json.dumps(a_dict(perfil), ensure_ascii=False)
        with self._conectar() as conexion:
            with conexion.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO perfiles_supervisor (usuario_id, datos_json, actualizado)
                    VALUES (%s, %s::jsonb, now())
                    ON CONFLICT (usuario_id) DO UPDATE SET
                        datos_json = EXCLUDED.datos_json,
                        actualizado = now()
                    """,
                    (clave, datos),
                )
            conexion.commit()
        return perfil
