"""Deriva la plantilla limpia del formato GRF-F-089 desde el ejemplo diligenciado del CGAO.

Se ejecuta una sola vez, o cuando el SENA publique una versión nueva del formato:

    .venv\\Scripts\\python.exe herramientas/derivar_plantilla_grf089.py

Conserva el encabezado institucional (Tabla 0), el pie de página ``GRF-F-089 V04``, los
cuadros de clasificación de la información, estilos, fuentes, márgenes y la estructura de
la Tabla 1 del Registro Presupuestal. Reemplaza los datos del contrato de ejemplo por
marcas ``{{TOKEN}}`` que ``app/servicios/generador_formatos_pago.py`` sustituye al generar.
"""

from __future__ import annotations

import os
import sys

import docx
from docx.oxml.ns import qn

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from app.adaptadores.documento_docx import (  # noqa: E402
    celdas_unicas,
    escribir_celda,
    escribir_parrafo,
)

ORIGEN = os.path.join(
    RAIZ,
    "doc",
    "Formatos",
    "GRF-F-089FormatoComunicacionInternaparaRegistrodeObligacion.docx",
)
DESTINO = os.path.join(
    RAIZ,
    "plantillas",
    "GRF-F-089-comunicacion-registro-obligacion.docx",
)

REEMPLAZOS_PARRAFO: tuple[tuple[str, str], ...] = (
    ("PARA:", "PARA: {{PARA}}"),
    ("DE:", "DE: {{DE}}"),
    ("ASUNTO:", "ASUNTO: {{ASUNTO}}"),
    ("Objeto:", "Objeto: {{OBJETO}}"),
    (
        "NOMBRE DE LA PERSONA JURIDICA O NATURAL:",
        "NOMBRE DE LA PERSONA JURIDICA O NATURAL: {{PROVEEDOR}}  NIT: {{NIT}}",
    ),
    ("TIPO DE DOCUMENTO CONTRACTUAL:", "TIPO DE DOCUMENTO CONTRACTUAL: {{TIPO_DOCUMENTO}}"),
    ("CONCEPTO DEL PAGO:", "CONCEPTO DEL PAGO: {{CONCEPTO_PAGO}}"),
    ("Valor antes de IVA", "Valor antes de IVA\t\t{{VALOR_ANTES_IVA}}"),
    ("Valor del IVA", "Valor del IVA\t\t{{VALOR_IVA}}"),
    ("Valor Total Notas Crédito", "Valor Total Notas Crédito\t{{VALOR_NOTAS_CREDITO}}"),
    ("Valor total Notas Debito", "Valor total Notas Debito\t{{VALOR_NOTAS_DEBITO}}"),
    ("Valor total Pago", "Valor total Pago\t\t{{VALOR_TOTAL_PAGO}}"),
    ("TABLA No. 1 Registro presupuestal", "TABLA No. 1 Registro presupuestal {{NUMERO_RP}} de {{ANIO_RP}}"),
    ("USO PRESUPUESTAL:", "USO PRESUPUESTAL: {{USO_PRESUPUESTAL}}"),
    (
        "El giro de los recursos debe realizarse",
        "El giro de los recursos debe realizarse a la cuenta {{TIPO_CUENTA}} No. {{NUMERO_CUENTA}} del Banco {{BANCO}}, a nombre de {{PROVEEDOR}} NIT: {{NIT}}.",
    ),
)


def _limpiar_casillas_clasificacion(documento: docx.Document) -> None:
    """Vacía la ``X`` heredada del ejemplo en los cuadros de clasificación."""
    for box in documento.element.findall(".//" + qn("w:txbxContent")):
        for t in box.findall(".//" + qn("w:t")):
            if t.text and t.text.strip().upper() == "X":
                t.text = ""


def _marcar_parrafos(documento: docx.Document) -> None:
    for parrafo in documento.paragraphs:
        texto = parrafo.text.strip()
        if not texto:
            continue
        for prefijo, marca in REEMPLAZOS_PARRAFO:
            if texto.startswith(prefijo):
                escribir_parrafo(parrafo, marca)
                break


def _limpiar_tabla_rp(tabla) -> None:
    """Deja el encabezado, una fila molde de datos y la fila Total vacía."""
    datos = celdas_unicas(tabla.rows[1])
    for celda in datos:
        escribir_celda(celda, "")
    total = celdas_unicas(tabla.rows[2])
    if len(total) >= 2:
        escribir_celda(total[1], "")


def derivar_plantilla(origen: str = ORIGEN, destino: str = DESTINO) -> str:
    documento = docx.Document(origen)
    _limpiar_casillas_clasificacion(documento)
    _marcar_parrafos(documento)
    if len(documento.tables) >= 2:
        _limpiar_tabla_rp(documento.tables[1])
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    documento.save(destino)
    return destino


if __name__ == "__main__":
    salida = derivar_plantilla()
    print(f"Plantilla GRF-F-089 generada en: {salida}")
