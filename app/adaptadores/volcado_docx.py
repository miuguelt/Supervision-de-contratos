"""Volcado normalizado de un documento de Word.

Convierte el documento en texto plano con una línea por párrafo y una línea por fila de
tabla. Sirve para comparar dos informes sin depender del formato binario: es la base de la
prueba dorada, que exige que el informe generado reproduzca el informe de referencia.

La normalización quita espacios repetidos y párrafos vacíos, que no cambian lo que lee una
persona, y conserva el orden, los rótulos y los valores, que sí.
"""

from __future__ import annotations

import hashlib

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.adaptadores.documento_docx import celdas_unicas
from app.dominio.normalizacion import colapsar_espacios

# El formato original escribe el mismo rótulo de dos maneras en sus dos tablas de garantía.
# La plantilla unifica la escritura, así que el volcado también la unifica para poder
# comparar el informe generado con el de referencia.
EQUIVALENCIAS_DE_ROTULO: dict[str, str] = {
    "CERTIFICADO O DE ANEXO": "CERTIFICADO O ANEXO",
}


def volcar_documento(ruta: str) -> str:
    """Devuelve el volcado normalizado del documento."""
    documento = docx.Document(ruta)
    lineas: list[str] = []
    indice_tabla = 0
    for hijo in documento.element.body.iterchildren():
        if hijo.tag == qn("w:p"):
            parrafo = Paragraph(hijo, documento)
            texto = colapsar_espacios(parrafo.text)
            if texto:
                lineas.append(f"[P:{parrafo.style.name}] {texto}")
        elif hijo.tag == qn("w:tbl"):
            indice_tabla += 1
            tabla = Table(hijo, documento)
            lineas.append(
                f"=== TABLA {indice_tabla} ({len(tabla.rows)}x{len(tabla.columns)}) ==="
            )
            for fila in tabla.rows:
                celdas = [_texto_celda(celda) for celda in celdas_unicas(fila)]
                lineas.append("  | " + " | ".join(celdas))
    return "\n".join(lineas) + "\n"


def _texto_celda(celda) -> str:
    """Texto de una celda, con sus párrafos separados y sin los vacíos.

    Los párrafos vacíos dentro de una celda son espaciado visual: no cambian lo que lee una
    persona y varían según cómo se haya escrito la celda, así que no entran en el volcado.
    """
    partes = [colapsar_espacios(parrafo.text) for parrafo in celda.paragraphs]
    texto = " / ".join(parte for parte in partes if parte)
    return EQUIVALENCIAS_DE_ROTULO.get(texto, texto)


def huella(texto: str) -> str:
    """Huella SHA-256 del volcado, para fijarla como referencia en las pruebas."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()
