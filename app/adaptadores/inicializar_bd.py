"""Inicialización previa e idempotente de PostgreSQL al arrancar la aplicación.

Pensado para ejecutarse antes de ``uvicorn`` en contenedores Docker/Coolify:
verifica la disponibilidad del servidor PostgreSQL con reintentos breves, crea la
base de datos si aún no existe, omite la creación cuando ya existe y garantiza
que el esquema de tablas e índices esté aplicado.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any, Callable, TextIO

from app.adaptadores.repositorio_postgres import ConfiguracionPostgres, RepositorioPostgres
from app.config import Configuracion, cargar
from app.puertos.repositorio import RepositorioNoDisponible


def _leer_reintentos() -> int:
    bruto = os.environ.get("SUPERVISION_PG_REINTENTOS", "").strip()
    if not bruto:
        return 10
    try:
        return max(1, int(bruto))
    except ValueError:
        return 10


def _leer_espera_seg() -> float:
    bruto = os.environ.get("SUPERVISION_PG_ESPERA_REINTENTO_SEG", "").strip()
    if not bruto:
        return 2.0
    try:
        return max(0.0, float(bruto))
    except ValueError:
        return 2.0


def inicializar_postgresql(
    configuracion: Configuracion | None = None,
    *,
    reintentos: int | None = None,
    espera_seg: float | None = None,
    fabrica_repo: Callable[[ConfiguracionPostgres], Any] = RepositorioPostgres,
    dormir: Callable[[float], None] = time.sleep,
    salida: TextIO | None = None,
    salida_error: TextIO | None = None,
) -> int:
    """Verifica y crea la base de datos PostgreSQL y su esquema si faltan.

    Retorna ``0`` si la base quedó lista (o si el motor configurado no es
    ``postgres``) y ``1`` si la configuración es inválida o PostgreSQL no respondió
    tras agotar los reintentos.
    """
    out = salida or sys.stdout
    err = salida_error or sys.stderr
    cfg = configuracion or cargar()

    if cfg.motor_bd != "postgres":
        print(
            f"Motor de base de datos configurado en '{cfg.motor_bd}'; "
            "se omite la inicialización de PostgreSQL.",
            file=out,
            flush=True,
        )
        return 0

    try:
        cfg_pg = cfg.postgres()
    except ValueError as error:
        print(
            f"Configuración de PostgreSQL inválida: {error}",
            file=err,
            flush=True,
        )
        return 1

    total_reintentos = max(1, reintentos if reintentos is not None else _leer_reintentos())
    espera = max(0.0, espera_seg if espera_seg is not None else _leer_espera_seg())

    for intento in range(1, total_reintentos + 1):
        try:
            creada = fabrica_repo(cfg_pg).preparar()
        except RepositorioNoDisponible as error:
            if intento < total_reintentos:
                print(
                    f"PostgreSQL aún no está disponible (intento {intento}/{total_reintentos}): "
                    f"{error}. Reintentando en {espera:g} s...",
                    file=err,
                    flush=True,
                )
                if espera > 0:
                    dormir(espera)
                continue
            print(
                f"No se pudo inicializar PostgreSQL '{cfg_pg.base}' tras "
                f"{total_reintentos} intentos: {error}",
                file=err,
                flush=True,
            )
            return 1

        if creada:
            print(
                f"Base de datos PostgreSQL '{cfg_pg.base}' creada y esquema "
                "inicializado correctamente.",
                file=out,
                flush=True,
            )
        else:
            print(
                f"Base de datos PostgreSQL '{cfg_pg.base}' ya existe; se omite su "
                "creación y el esquema quedó verificado.",
                file=out,
                flush=True,
            )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(inicializar_postgresql())
