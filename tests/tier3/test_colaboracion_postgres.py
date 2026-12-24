"""Pruebas Tier 3 del contrato SQL colaborativo, advisory lock y versión en PostgreSQL."""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg
import pytest

from app.adaptadores.colaboracion_postgres import ESQUEMA_COLABORACION_POSTGRES
from app.adaptadores.repositorio_postgres import ConfiguracionPostgres, RepositorioPostgres
from app.dominio.modelos import Expediente, InformeSupervision
from app.puertos.repositorio import AnalisisGuardado, ConflictoVersion

pytestmark = pytest.mark.tier3


class _CursorFake:
    def __init__(self, sentencias: list[tuple[str, object]], fila_select=None, fila_ret=None) -> None:
        self._sentencias = sentencias
        self._fila_select = fila_select
        self._fila_ret = fila_ret
        self._ultimo_sql = ""

    def execute(self, sql: str, params: object = None) -> None:
        self._ultimo_sql = sql
        self._sentencias.append((sql, params))

    def fetchone(self):
        if "RETURNING version" in self._ultimo_sql:
            return self._fila_ret
        if "SELECT id, usuario_id, version FROM analisis" in self._ultimo_sql:
            return self._fila_select
        return None

    def __enter__(self) -> _CursorFake:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _ConexionFake:
    def __init__(self, sentencias: list[tuple[str, object]], fila_select=None, fila_ret=None) -> None:
        self._sentencias = sentencias
        self._fila_select = fila_select
        self._fila_ret = fila_ret

    def cursor(self) -> _CursorFake:
        return _CursorFake(self._sentencias, self._fila_select, self._fila_ret)

    def commit(self) -> None:
        return None

    def __enter__(self) -> _ConexionFake:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_esquema_colaboracion_postgres_incluye_indice_unico_global_y_tablas() -> None:
    sql = ESQUEMA_COLABORACION_POSTGRES
    assert "DROP INDEX IF EXISTS analisis_usuario_proceso_unico" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS analisis_proceso_unico" in sql
    assert "WHERE numero_proceso <> '' AND archivado_en IS NULL" in sql
    assert "CREATE TABLE IF NOT EXISTS analisis_colaboradores" in sql
    assert "CREATE TABLE IF NOT EXISTS solicitudes_acceso_contrato" in sql
    assert "CREATE TABLE IF NOT EXISTS documentos_indice" in sql
    assert "CREATE TABLE IF NOT EXISTS cache_lectura_documento" in sql
    assert "ADD COLUMN IF NOT EXISTS version bigint NOT NULL DEFAULT 1" in sql


def test_guardar_postgres_usa_advisory_lock_y_valida_version(monkeypatch: pytest.MonkeyPatch) -> None:
    sentencias: list[tuple[str, object]] = []
    cfg = ConfiguracionPostgres(host="127.0.0.1", puerto=5434, base="supervision_contratos")
    repo = RepositorioPostgres(cfg)
    aid = "11111111-1111-1111-1111-111111111111"
    analisis = AnalisisGuardado(
        identificador=aid,
        numero_proceso="MC-RS-CGAO-900-2026",
        objeto="Prueba lock",
        creado=datetime.now(timezone.utc),
        actualizado=datetime.now(timezone.utc),
        expediente=Expediente(),
        informe=InformeSupervision(),
        usuario_id="u-1",
    )

    # Caso 1: versión esperada distinta => ConflictoVersion
    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda *_a, **_kw: _ConexionFake(
            sentencias,
            fila_select={"id": aid, "usuario_id": "u-1", "version": 3},
        ),
    )
    with pytest.raises(ConflictoVersion) as err:
        repo.guardar(analisis, version_esperada=2)
    assert err.value.version_actual == 3
    assert any("pg_advisory_xact_lock" in sql for sql, _ in sentencias)

    # Caso 2: versión esperada coincide => UPDATE incrementa version
    sentencias.clear()
    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda *_a, **_kw: _ConexionFake(
            sentencias,
            fila_select={"id": aid, "usuario_id": "u-1", "version": 3},
            fila_ret={"version": 4},
        ),
    )
    devuelto = repo.guardar(analisis, version_esperada=3)
    assert devuelto == aid
    assert analisis.version == 4
    assert any("version = version + 1" in sql for sql, _ in sentencias)
