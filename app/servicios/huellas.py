"""Huella SHA-256 de archivos y bytes: la identidad de un documento es su contenido."""

from __future__ import annotations

import hashlib


def sha256_bytes(datos: bytes) -> str:
    """Devuelve la huella SHA-256 en hexadecimal."""
    return hashlib.sha256(datos).hexdigest()


def sha256_archivo(ruta: str) -> str:
    """Calcula la huella SHA-256 de un archivo leyendo en bloques."""
    resumen = hashlib.sha256()
    with open(ruta, "rb") as archivo:
        while bloque := archivo.read(65536):
            resumen.update(bloque)
    return resumen.hexdigest()
