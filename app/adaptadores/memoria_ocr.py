"""Memoria en disco del reconocimiento óptico, indexada por el contenido de cada imagen.

Reconocer una página escaneada cuesta varios segundos y una póliza pasa por el motor hasta
cinco veces con distintos tratamientos. El resultado depende solo de la imagen y del motor, así
que se guarda y no se vuelve a calcular: ni al analizar otra vez el mismo contrato, ni después
de reiniciar la aplicación.

Sigue las decisiones de ``cache_vista_previa``: la clave es el contenido y no la ruta, vive en
``datos/cache/`` para no engordar los respaldos y todo fallo de disco lleva a calcular de nuevo.
Borrar la carpeta es seguro. Al cambiar un motor sin cambiar su versión hay que subir
``VERSION_MEMORIA_OCR``.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid

VERSION_MEMORIA_OCR = 1
CARPETA_PREDETERMINADA = os.path.join("datos", "cache", "ocr")


def carpeta_memoria() -> str:
    """Carpeta de la memoria. ``SUPERVISION_CACHE_OCR`` la cambia; vacía la apaga."""
    bruto = os.environ.get("SUPERVISION_CACHE_OCR")
    return CARPETA_PREDETERMINADA if bruto is None else bruto.strip()


def _ruta(carpeta: str, motor: str, imagen: bytes) -> str:
    resumen = hashlib.sha256(f"{VERSION_MEMORIA_OCR}|{motor}|".encode())
    resumen.update(imagen)
    huella = resumen.hexdigest()
    return os.path.join(carpeta, huella[:2], f"{huella}.json")


def recordar_texto(motor: str, imagen: bytes) -> str | None:
    """Texto ya reconocido por ese motor en esa imagen, o ``None`` si hay que calcularlo."""
    carpeta = carpeta_memoria()
    if not carpeta:
        return None
    try:
        with open(_ruta(carpeta, motor, imagen), encoding="utf-8") as archivo:
            guardado = json.load(archivo)
    except (OSError, ValueError):
        return None
    texto = guardado.get("texto") if isinstance(guardado, dict) else None
    return texto if isinstance(texto, str) else None


def guardar_texto(motor: str, imagen: bytes, texto: str) -> bool:
    """Guarda el texto reconocido. Devuelve si quedó escrito; nunca interrumpe la lectura."""
    carpeta = carpeta_memoria()
    if not carpeta:
        return False
    destino = _ruta(carpeta, motor, imagen)
    temporal = f"{destino}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(temporal, "w", encoding="utf-8") as archivo:
            json.dump({"texto": texto}, archivo, ensure_ascii=False)
        os.replace(temporal, destino)
        return True
    except (OSError, ValueError):
        try:
            os.remove(temporal)
        except OSError:
            pass
        return False
