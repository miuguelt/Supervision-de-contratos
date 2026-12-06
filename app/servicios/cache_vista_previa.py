"""Caché en disco de la vista previa de un documento, indexada por el contenido del archivo.

Construir la vista previa de un PDF cuesta una lectura completa con `pypdf`, otra con
`pdfplumber` para reconstruir las tablas y, en las páginas sin capa de texto, reconocimiento
óptico. Son segundos por documento, y hasta minutos en un expediente escaneado. Ese trabajo
depende solo del contenido del archivo, nunca de quién lo pide ni de cuándo: el mismo PDF
produce siempre la misma vista. Así que se guarda su resultado en disco y el segundo clic —y el
primero después de reiniciar el servidor— no vuelve a pagarlo.

Tres decisiones que conviene no revertir sin pensarlo:

1. **La clave es la huella SHA-256 del contenido, no la ruta.** El almacén guarda el mismo PDF
   en varias carpetas (un expediente reorganizado, un contrato restaurado de un respaldo) y
   todas comparten la misma vista. Si cambia un solo byte, la huella cambia y no hay
   invalidación que calcular: la entrada vieja simplemente deja de buscarse.
2. **Vive fuera del expediente**, en `datos/cache/vistas-previas/` y no en
   `almacen/<carpeta>/salidas/`, a diferencia del inventario de documentos
   (`inventario_documentos.py`). El texto y las tablas de un expediente pesan bastante más que
   su inventario, y todo lo que está bajo `almacen/` entra en `respaldos/actual/` y en cada
   instantánea `.zip`, que ya ronda los 250 MB. Un respaldo no debe engordar por cargar una
   caché reconstruible.
3. **Guarda solo lo que depende del archivo.** El tipo documental, su código de formato y la
   ficha de procedencia los fija quien pide la vista previa, porque el supervisor puede cambiar
   el tipo de un documento sin tocar el archivo. Esos campos se sobrescriben al servir.

Al cambiar los extractores o la forma de la vista previa hay que subir ``VERSION_CACHE_VISTA``
a mano: de lo contrario un documento seguiría servido con el resultado de las reglas
anteriores.
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

from app.adaptadores.extractores import huella_contenido

# Súbala a mano cuando cambien los extractores o la forma de la vista previa.
VERSION_CACHE_VISTA = 1

CARPETA_PREDETERMINADA = os.path.join("datos", "cache", "vistas-previas")

# Tope por entrada. Un documento cuyo texto y tablas pesen más que esto no se guarda: devolver
# la vista cuesta menos que leer del disco un JSON enorme, y nada justifica llenar la unidad.
MAX_BYTES_ENTRADA = 16 * 1024 * 1024

# Claves que no se guardan porque no dependen del contenido del archivo, sino de quién pide la
# vista previa y de lo que el supervisor haya confirmado en la pantalla.
CLAVES_DE_QUIEN_PIDE = ("nombre", "tipo", "codigo_formato", "fuente", "tamano_bytes")


def carpeta_cache() -> str:
    """Carpeta donde viven las entradas. ``SUPERVISION_CACHE_VISTAS`` la cambia; vacía la apaga.

    Se lee en cada llamada y no al importar el módulo, para que las pruebas puedan apuntarla a
    una carpeta temporal sin reimportar nada.
    """
    bruto = os.environ.get("SUPERVISION_CACHE_VISTAS")
    if bruto is None:
        return CARPETA_PREDETERMINADA
    return bruto.strip()


def ruta_entrada(huella: str, carpeta: str = "") -> str:
    """Ruta de la entrada de ese contenido, repartida en subcarpetas por los dos primeros dígitos."""
    raiz = carpeta or carpeta_cache()
    return os.path.join(raiz, huella[:2], f"{huella}.json")


def leer_vista(ruta_archivo: str) -> dict[str, Any] | None:
    """Vista previa guardada para ese archivo, o ``None`` si no hay ninguna utilizable.

    Devuelve ``None`` sin propagar nada cuando la caché está apagada, el archivo no existe, la
    entrada falta, no es JSON legible o trae otra versión. Todo fallo lleva a reconstruir la
    vista, que es lento pero siempre correcto.
    """
    carpeta = carpeta_cache()
    if not carpeta:
        return None
    huella = huella_contenido(ruta_archivo)
    if huella is None:
        return None
    try:
        with open(ruta_entrada(huella, carpeta), encoding="utf-8") as archivo:
            guardado = json.load(archivo)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(guardado, dict):
        return None
    if guardado.get("version") != VERSION_CACHE_VISTA:
        return None
    vista = guardado.get("vista")
    if not isinstance(vista, dict) or not isinstance(vista.get("paginas"), list):
        return None
    return vista


def escribir_vista(ruta_archivo: str, vista: dict[str, Any]) -> bool:
    """Guarda la vista previa de ese archivo. Devuelve si quedó escrita.

    Nunca falla hacia arriba: si la unidad está llena o la carpeta no se puede crear, la
    aplicación sigue funcionando y solo pierde la ventaja de no recalcular.
    """
    carpeta = carpeta_cache()
    if not carpeta or not isinstance(vista.get("paginas"), list):
        return False
    huella = huella_contenido(ruta_archivo)
    if huella is None:
        return False

    guardable = {clave: valor for clave, valor in vista.items() if clave not in CLAVES_DE_QUIEN_PIDE}
    try:
        contenido = json.dumps(
            {"version": VERSION_CACHE_VISTA, "huella": huella, "vista": guardable},
            ensure_ascii=False,
        )
    except (ValueError, TypeError):
        return False
    if len(contenido.encode("utf-8")) > MAX_BYTES_ENTRADA:
        return False

    destino = ruta_entrada(huella, carpeta)
    # Nombre temporal único y ``os.replace`` atómico: los endpoints se atienden en un grupo de
    # hilos y dos peticiones del mismo documento pueden coincidir. Gana la última y ambas
    # describen el mismo contenido.
    temporal = f"{destino}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(temporal, "w", encoding="utf-8") as archivo:
            archivo.write(contenido)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, destino)
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if os.path.isfile(temporal):
            try:
                os.remove(temporal)
            except OSError:
                pass
