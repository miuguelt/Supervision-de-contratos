"""Borrar o reemplazar archivos que otro hilo puede tener abiertos.

El respaldo en segundo plano abre los archivos del almacén para copiarlos. En Windows, un
archivo abierto no se puede borrar ni reemplazar, así que la petición del supervisor fallaba
según el instante en que coincidieran. Aquí se insiste cerca de un segundo; si el archivo sigue
en uso, el ``PermissionError`` se conserva y quien llama decide.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

INTENTOS_ARCHIVO_EN_USO = 20
PAUSA_ARCHIVO_EN_USO_SEG = 0.05


def insistir_si_esta_en_uso(accion: Callable[[], None]) -> None:
    """Repite la acción por un momento si otro hilo tiene abierto el archivo."""
    for _ in range(INTENTOS_ARCHIVO_EN_USO - 1):
        try:
            accion()
            return
        except PermissionError:
            time.sleep(PAUSA_ARCHIVO_EN_USO_SEG)
    accion()


def eliminar_aunque_este_en_uso(ruta: str) -> None:
    """Borra el archivo y espera un momento si el respaldo lo está copiando."""
    insistir_si_esta_en_uso(lambda: os.remove(ruta))
