"""Migración idempotente: fusiona duplicados previos y rellena ``documentos_indice``.

Ejecución manual:
    .venv\\Scripts\\python.exe -m herramientas.migrar_duplicados
"""

from __future__ import annotations

import json

from app import config
from app.adaptadores.repositorio_postgres import RepositorioPostgres
from app.adaptadores.repositorio_sqlite import RepositorioSqlite
from app.servicios.acceso_compartido import indexar_documentos_contrato
from app.servicios.ingesta import Expedientes


def main() -> int:
    cfg = config.cargar()
    expedientes = Expedientes(raiz=cfg.carpeta_almacen)
    if cfg.motor_bd == "postgres":
        repo = RepositorioPostgres(cfg.postgres())
    else:
        repo = RepositorioSqlite(cfg.ruta_sqlite)
    repo.preparar()
    resultado = repo.fusionar_duplicados()
    indexados = 0
    for fila in repo.listar(limite=0):
        carpeta = fila.carpeta or ""
        if carpeta and expedientes.existe(carpeta):
            rutas = expedientes.archivos(carpeta)
            indexar_documentos_contrato(
                repo, fila.identificador, rutas, subido_por=fila.usuario_id
            )
            indexados += len(rutas)
    salida = {
        "motor": cfg.motor_bd,
        "grupos_procesados": resultado.grupos_procesados,
        "duplicados_archivados": resultado.duplicados_archivados,
        "archivos_indexados": indexados,
        "detalles": list(resultado.detalles),
    }
    print(json.dumps(salida, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
