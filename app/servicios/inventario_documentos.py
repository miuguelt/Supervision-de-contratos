"""Inventario de documentos de un expediente, guardado en disco.

Clasificar un expediente completo tarda decenas de segundos, y más de un minuto cuando sus
PDF traen páginas en imagen y hay que pasarlas por reconocimiento óptico. Abrir un contrato
guardado no necesita el texto de los documentos: necesita el resumen con el que se pinta la
tabla, es decir nombre, tipo, páginas y errores de lectura. Ese resumen se guarda en
``salidas/inventario-documentos.json`` junto con la firma de los archivos que lo produjeron, y
se vuelve a servir mientras la firma cuadre. Así el primer clic paga la lectura una vez y
todos los siguientes cuestan un ``os.stat`` por archivo, incluso tras reiniciar el servidor.

Dos fronteras que no se pueden cruzar:

1. **Este inventario alimenta pantallas, nunca el análisis.** Los hallazgos, los precios y las
   fechas se derivan siempre de ``clasificar_documentos`` sobre los archivos reales, con los
   tipos que el supervisor confirme. Nada de lo que vive aquí se convierte en un hallazgo.
2. **No se guarda un resumen con tipos elegidos a mano.** Un ``tipo`` confirmado por el
   supervisor no significa lo mismo que uno detectado por el clasificador, y servirlo después
   como si fuera automático lo llevaría a reconfirmar una elección vieja. ``escribir_inventario``
   rechaza todo resumen que no describa el expediente completo con las claves exactas.

Al cambiar el clasificador o la forma del resumen hay que subir ``VERSION_INVENTARIO`` a mano:
de lo contrario un expediente seguiría servido desde una caché construida con las reglas
anteriores.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from app.servicios.ingesta import CARPETA_SALIDAS

# Súbala a mano cuando cambie el clasificador o la forma del resumen.
VERSION_INVENTARIO = 1
INTENTOS_ARCHIVO_EN_USO = 20
PAUSA_ARCHIVO_EN_USO_SEG = 0.05
NOMBRE_INVENTARIO = "inventario-documentos.json"

# Las claves exactas que produce la interfaz para cada documento. Un resumen con una clave de
# menos o de más no describe lo mismo y no se guarda.
CLAVES_RESUMEN = frozenset(
    {
        "nombre",
        "tipo",
        "paginas",
        "paginas_sin_texto",
        "visualizable",
        "previsualizable",
        "codigo_formato",
        "error",
    }
)

Resumen = list[dict[str, Any]]
Firma = list[list[Any]]


def ruta_inventario(carpeta_expediente: str) -> str:
    """Ruta del inventario dentro de ``salidas``. No crea carpetas."""
    return os.path.join(carpeta_expediente, CARPETA_SALIDAS, NOMBRE_INVENTARIO)


def _nombre_relativo(carpeta_expediente: str, ruta: str) -> str:
    """Nombre del archivo relativo a la carpeta del expediente, con barras normales.

    Se guarda relativo y no absoluto para que la firma sobreviva al renombrado de la carpeta
    que hace ``organizar_carpeta`` cuando el expediente estrena número de proceso.
    """
    try:
        relativo = os.path.relpath(ruta, carpeta_expediente)
    except ValueError:  # otra unidad de disco: queda el nombre del archivo
        relativo = os.path.basename(ruta)
    return relativo.replace("\\", "/")


def firma_de_archivos(carpeta_expediente: str, rutas: Sequence[str]) -> Firma | None:
    """Firma de la carpeta: ``[[nombre_relativo, bytes, mtime_ns], ...]`` en orden de ``rutas``.

    Devuelve ``None`` si algún archivo desapareció mientras se leía su estado: sin firma
    completa no se valida ni se escribe nada.
    """
    firma: Firma = []
    for ruta in rutas:
        try:
            estado = os.stat(ruta)
        except OSError:
            return None
        firma.append(
            [_nombre_relativo(carpeta_expediente, ruta), estado.st_size, estado.st_mtime_ns]
        )
    return firma


def _resumen_bien_formado(documentos: Any) -> bool:
    """El resumen es una lista de diccionarios con exactamente ``CLAVES_RESUMEN``."""
    if not isinstance(documentos, list):
        return False
    for documento in documentos:
        if not isinstance(documento, dict) or set(documento) != CLAVES_RESUMEN:
            return False
    return True


def ordenar_como_rutas(rutas: Sequence[str], documentos: Resumen) -> Resumen:
    """Devuelve el resumen en el orden de ``rutas``.

    Si los nombres no corresponden uno a uno con los archivos, devuelve el resumen tal como
    llegó: ordenar no es su trabajo y nunca debe perder una entrada.
    """
    por_nombre: dict[str, dict[str, Any]] = {}
    for documento in documentos:
        nombre = str(documento.get("nombre") or "")
        if not nombre or nombre in por_nombre:
            return list(documentos)
        por_nombre[nombre] = documento
    esperados = [os.path.basename(ruta) for ruta in rutas]
    if sorted(esperados) != sorted(por_nombre):
        return list(documentos)
    return [por_nombre[nombre] for nombre in esperados]


def _describe_el_expediente(rutas: Sequence[str], documentos: Resumen) -> bool:
    """El resumen cubre exactamente los archivos del expediente, sin faltar ni sobrar."""
    nombres = [str(documento.get("nombre") or "") for documento in documentos]
    return sorted(nombres) == sorted(os.path.basename(ruta) for ruta in rutas)


def leer_inventario(carpeta_expediente: str, rutas: Sequence[str]) -> Resumen | None:
    """Resumen guardado si la versión y la firma cuadran; ``None`` en cualquier otro caso.

    Devuelve ``None`` sin propagar nada cuando el archivo falta, no es JSON legible, le falta
    una clave, trae otra versión o la firma cambió. Todo fallo lleva a reclasificar, que es
    lento pero siempre correcto.
    """
    firma_actual = firma_de_archivos(carpeta_expediente, rutas)
    if firma_actual is None:
        return None
    try:
        with open(ruta_inventario(carpeta_expediente), encoding="utf-8") as archivo:
            guardado = json.load(archivo)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(guardado, dict):
        return None
    if guardado.get("version") != VERSION_INVENTARIO:
        return None
    if guardado.get("firma") != firma_actual:
        return None
    documentos = guardado.get("documentos")
    if not _resumen_bien_formado(documentos):
        return None
    return documentos


def _insistir_si_esta_en_uso(accion: Callable[[], None]) -> None:
    """Repite la acción por un momento si otro hilo tiene abierto el archivo.

    El respaldo en segundo plano abre los archivos del almacén para copiarlos. En Windows, un
    archivo abierto no se puede borrar ni reemplazar, así que un inventario viejo se quedaba
    en disco según el instante en que coincidieran.
    """
    for _ in range(INTENTOS_ARCHIVO_EN_USO - 1):
        try:
            accion()
            return
        except PermissionError:
            time.sleep(PAUSA_ARCHIVO_EN_USO_SEG)
    accion()


def escribir_inventario(
    carpeta_expediente: str, rutas: Sequence[str], documentos: Resumen
) -> bool:
    """Guarda el resumen con la firma actual. Devuelve si quedó escrito.

    No escribe —y lo dice con ``False``— cuando el resumen no describe el expediente completo
    con las claves exactas: un resumen parcial, o uno con los tipos que el supervisor eligió a
    mano, envenenaría la caché para todas las aperturas siguientes.
    """
    if not _resumen_bien_formado(documentos) or not _describe_el_expediente(rutas, documentos):
        return False
    firma = firma_de_archivos(carpeta_expediente, rutas)
    if firma is None:
        return False

    destino = ruta_inventario(carpeta_expediente)
    contenido = {
        "version": VERSION_INVENTARIO,
        "generado_utc": datetime.now(timezone.utc).isoformat(),
        "firma": firma,
        "documentos": ordenar_como_rutas(rutas, documentos),
    }
    # Nombre temporal único: los endpoints síncronos se atienden en un pool de hilos y dos
    # peticiones de la misma carpeta pueden coincidir. ``os.replace`` es atómico, así que gana
    # la última y ambas describen el mismo estado. El manifiesto de respaldos salta los .tmp.
    temporal = f"{destino}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(temporal, "w", encoding="utf-8") as archivo:
            json.dump(contenido, archivo, ensure_ascii=False)
            archivo.flush()
            os.fsync(archivo.fileno())
        _insistir_si_esta_en_uso(lambda: os.replace(temporal, destino))
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if os.path.isfile(temporal):
            try:
                os.remove(temporal)
            except OSError:
                pass


def eliminar_inventario(carpeta_expediente: str) -> bool:
    """Borra el inventario. Devuelve si había uno que borrar."""
    try:
        _insistir_si_esta_en_uso(lambda: os.remove(ruta_inventario(carpeta_expediente)))
        return True
    except OSError:
        return False


def resumen_con_inventario(
    carpeta_expediente: str,
    rutas: Sequence[str],
    construir: Callable[[], Resumen],
) -> Resumen:
    """Resumen del expediente: del inventario si vale, o de ``construir``, que se guarda.

    ``construir`` es el único punto por donde entra el clasificador: este módulo no lo conoce,
    así que no puede quedarse con una lectura a medias ni decidir qué tipo tiene un documento.
    """
    guardado = leer_inventario(carpeta_expediente, rutas)
    if guardado is not None:
        return guardado
    documentos = ordenar_como_rutas(rutas, list(construir()))
    escribir_inventario(carpeta_expediente, rutas, documentos)
    return documentos
