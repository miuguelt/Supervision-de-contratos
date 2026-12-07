"""Pruebas unitarias y de contrato para inicialización idempotente de PostgreSQL."""

from __future__ import annotations

import io
from dataclasses import dataclass

import psycopg
import pytest

from app import main as app_main
from app.adaptadores import inicializar_bd
from app.adaptadores.repositorio_postgres import ConfiguracionPostgres, RepositorioPostgres
from app.config import Configuracion
from app.puertos.repositorio import RepositorioNoDisponible


class _CursorFalso:
    def __init__(self, sentencias: list[str]) -> None:
        self._sentencias = sentencias

    def execute(self, sql: str) -> None:
        self._sentencias.append(sql)

    def __enter__(self) -> _CursorFalso:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _ConexionFalsa:
    def __init__(self, sentencias: list[str]) -> None:
        self._sentencias = sentencias

    def cursor(self) -> _CursorFalso:
        return _CursorFalso(self._sentencias)

    def commit(self) -> None:
        return None

    def __enter__(self) -> _ConexionFalsa:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_crear_base_si_falta_omite_creacion_cuando_la_base_ya_existe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = ConfiguracionPostgres(host="postgres", puerto=5432, base="supervision_contratos")
    conexiones: list[str] = []
    sentencias: list[str] = []

    def conectar_falso(conninfo: str, **_kwargs: object) -> _ConexionFalsa:
        conexiones.append(conninfo)
        return _ConexionFalsa(sentencias)

    monkeypatch.setattr(psycopg, "connect", conectar_falso)
    repo = RepositorioPostgres(cfg)

    creada = repo.preparar()

    assert creada is False
    assert all("dbname=postgres" not in item for item in conexiones)
    assert not any("CREATE DATABASE" in sql for sql in sentencias)
    assert any("CREATE TABLE IF NOT EXISTS analisis" in sql for sql in sentencias)


def test_crear_base_si_falta_crea_la_base_cuando_no_existe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = ConfiguracionPostgres(host="postgres", puerto=5432, base="supervision_nueva")
    conexiones: list[str] = []
    sentencias: list[str] = []
    estado = {"creada": False}

    def conectar_falso(conninfo: str, **_kwargs: object) -> _ConexionFalsa:
        conexiones.append(conninfo)
        if "dbname=supervision_nueva" in conninfo and not estado["creada"]:
            raise psycopg.OperationalError('database "supervision_nueva" does not exist')
        if "dbname=postgres" in conninfo:
            estado["creada"] = True
        return _ConexionFalsa(sentencias)

    monkeypatch.setattr(psycopg, "connect", conectar_falso)
    repo = RepositorioPostgres(cfg)

    creada = repo.preparar()

    assert creada is True
    assert any("dbname=postgres" in item for item in conexiones)
    assert any('CREATE DATABASE "supervision_nueva"' in sql for sql in sentencias)
    assert any("CREATE TABLE IF NOT EXISTS analisis" in sql for sql in sentencias)


@dataclass
class _ConfiguracionFalsa:
    motor_bd: str
    url: str = "postgresql://usuario:clave@postgres:5432/supervision_contratos"

    def postgres(self) -> ConfiguracionPostgres:
        return ConfiguracionPostgres.desde_url(self.url)


def test_inicializar_postgresql_omite_si_motor_no_es_postgres() -> None:
    salida = io.StringIO()
    error = io.StringIO()
    llamado = {"veces": 0}

    class _RepoNoUsado:
        def __init__(self, _cfg: ConfiguracionPostgres) -> None:
            llamado["veces"] += 1

        def preparar(self) -> bool:
            llamado["veces"] += 1
            return False

    codigo = inicializar_bd.inicializar_postgresql(
        _ConfiguracionFalsa(motor_bd="sqlite"),  # type: ignore[arg-type]
        fabrica_repo=_RepoNoUsado,
        salida=salida,
        salida_error=error,
    )

    assert codigo == 0
    assert llamado["veces"] == 0
    assert "se omite la inicialización de PostgreSQL" in salida.getvalue()
    assert error.getvalue() == ""


def test_inicializar_postgresql_reintenta_y_reporta_cuando_ya_existe() -> None:
    salida = io.StringIO()
    error = io.StringIO()
    esperas: list[float] = []
    intentos = {"cuenta": 0}

    class _RepoTransitorio:
        def __init__(self, _cfg: ConfiguracionPostgres) -> None:
            return None

        def preparar(self) -> bool:
            intentos["cuenta"] += 1
            if intentos["cuenta"] == 1:
                raise RepositorioNoDisponible("servidor arrancando")
            return False

    codigo = inicializar_bd.inicializar_postgresql(
        _ConfiguracionFalsa(motor_bd="postgres"),  # type: ignore[arg-type]
        reintentos=3,
        espera_seg=1.5,
        fabrica_repo=_RepoTransitorio,
        dormir=esperas.append,
        salida=salida,
        salida_error=error,
    )

    assert codigo == 0
    assert intentos["cuenta"] == 2
    assert esperas == [1.5]
    assert "ya existe; se omite su creación" in salida.getvalue()
    assert "Reintentando en 1.5 s" in error.getvalue()


def test_inicializar_postgresql_reporta_creacion_exitosa() -> None:
    salida = io.StringIO()
    error = io.StringIO()

    class _RepoCrea:
        def __init__(self, _cfg: ConfiguracionPostgres) -> None:
            return None

        def preparar(self) -> bool:
            return True

    codigo = inicializar_bd.inicializar_postgresql(
        _ConfiguracionFalsa(motor_bd="postgres"),  # type: ignore[arg-type]
        reintentos=1,
        fabrica_repo=_RepoCrea,
        salida=salida,
        salida_error=error,
    )

    assert codigo == 0
    assert "creada y esquema inicializado correctamente" in salida.getvalue()
    assert error.getvalue() == ""


def test_inicializar_postgresql_falla_al_agotar_reintentos_o_url_invalida() -> None:
    salida = io.StringIO()
    error = io.StringIO()
    esperas: list[float] = []

    class _RepoCaido:
        def __init__(self, _cfg: ConfiguracionPostgres) -> None:
            return None

        def preparar(self) -> bool:
            raise RepositorioNoDisponible("conexión rechazada")

    codigo_caido = inicializar_bd.inicializar_postgresql(
        _ConfiguracionFalsa(motor_bd="postgres"),  # type: ignore[arg-type]
        reintentos=2,
        espera_seg=0.5,
        fabrica_repo=_RepoCaido,
        dormir=esperas.append,
        salida=salida,
        salida_error=error,
    )

    assert codigo_caido == 1
    assert esperas == [0.5]
    assert "tras 2 intentos" in error.getvalue()

    error_url = io.StringIO()
    codigo_url = inicializar_bd.inicializar_postgresql(
        _ConfiguracionFalsa(motor_bd="postgres", url="mysql://mal/base"),  # type: ignore[arg-type]
        salida=salida,
        salida_error=error_url,
    )

    assert codigo_url == 1
    assert "Configuración de PostgreSQL inválida" in error_url.getvalue()


def test_repositorio_en_modo_estricto_no_cae_a_sqlite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _PostgresFalla:
        def __init__(self, _cfg: ConfiguracionPostgres) -> None:
            return None

        def preparar(self) -> bool:
            raise RepositorioNoDisponible("sin conexión a postgres")

    cfg_estricta = Configuracion(
        motor_bd="postgres",
        bd_estricta=True,
        dev_auth=False,
    )
    monkeypatch.setattr(app_main, "CONFIGURACION", cfg_estricta)
    monkeypatch.setattr(app_main, "_estado_persistencia", None)
    monkeypatch.setattr(app_main, "RepositorioPostgres", _PostgresFalla)

    with pytest.raises(RepositorioNoDisponible):
        app_main._repositorio()
