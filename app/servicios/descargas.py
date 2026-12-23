"""Nombres de archivo y cabecera ``Content-Disposition`` de las descargas.

Los nombres llevan datos que escribe el supervisor, como el número del acta o del proceso.
Una barra cambiaba la ruta y un guion largo no cabe en una cabecera HTTP: ambos terminaban en
un error 500 en lugar del archivo.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

from app.servicios.ingesta import nombre_seguro

_RE_BARRAS = re.compile(r"[\\/]+")
_RE_GUIONES = re.compile("[\u2010-\u2015\u2212]")


def nombre_de_archivo(texto: str) -> str:
    """Deja un texto libre como nombre de archivo válido: «001/2026» queda «001-2026»."""
    return nombre_seguro(_RE_GUIONES.sub("-", _RE_BARRAS.sub("-", texto)))


def disposicion(nombre: str, *, en_linea: bool = False) -> str:
    """Cabecera ``Content-Disposition`` con el nombre en ASCII y, si hace falta, en UTF-8."""
    limpio = nombre_de_archivo(nombre)
    simple = unicodedata.normalize("NFKD", limpio).encode("ascii", "ignore").decode("ascii")
    cabecera = f'{"inline" if en_linea else "attachment"}; filename="{simple}"'
    if simple != limpio:
        cabecera += f"; filename*=UTF-8''{quote(limpio, safe='')}"
    return cabecera
