"""Deriva la plantilla neutra del informe GCCON-F-031 desde un informe real diligenciado.

Se ejecuta una sola vez, y de nuevo cuando el SENA publique una versión nueva del formato:

    python herramientas/derivar_plantilla.py

Toma el informe de referencia, vacía los valores, deja un molde de fila por cada tabla que
crece y pone marcas ``{{TOKEN}}`` en los párrafos que el generador reemplaza. Conserva
estilos, encabezados, pie de página y el escudo de la entidad, que es lo que hace que el
informe generado sea idéntico al del formato.
"""

from __future__ import annotations

import os
import sys

import docx

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from app.adaptadores.documento_docx import (  # noqa: E402
    celdas_unicas,
    eliminar_fila,
    escribir_celda,
    escribir_parrafo,
)

ORIGEN = os.path.join(RAIZ, "GCCON-F-031InformedesupervisionUnificadoBySyPDS (1).docx")
DESTINO = os.path.join(RAIZ, "plantillas", "GCCON-F-031-informe-supervision.docx")

# Párrafos del cuerpo que se convierten en marcas, identificados por su texto inicial.
PARRAFOS_A_MARCAR: tuple[tuple[str, str], ...] = (
    ("INFORME DE SUPERVISIÓN –", "{{TITULO}}"),
    ("CONTRATO NRO.", "{{CONTRATO}}"),
    ("1. Presentar informe detallado", "{{SIGA}}"),
    ("A la fecha de presentación del presente informe, se certifica", "{{MULTAS}}"),
    ("Certificación de antecedentes fiscales", "{{ANTECEDENTES}}"),
    ("Con la firma del presente informe", "{{CERTIFICACION}}"),
    ("El contratista ha cumplido", "{{OBSERVACIONES}}"),
    ("Para constancia se firma", "{{CONSTANCIA}}"),
    ("Elaboró:", "{{ELABORO}}"),
)

# Párrafos que se eliminan porque el generador los vuelve a crear a partir de su molde.
PARRAFOS_A_ELIMINAR: tuple[str, ...] = (
    "* Registro fotográfico",
    "* Relación de las sustancias químicas",
    "* Soporte y/o evidencia de entrega",
    "* Reporte de incidentes",
    "* Observaciones y novedades",
    "* Certificado de afiliación a la ARL",
    "**Nota: Este informe debe ser presentado",
    "Certificación de antecedentes penales",
    "Certificación de antecedentes disciplinarios",
    "Certificación de registro nacional de medidas correctivas",
)


def _marcar_parrafos(documento) -> None:
    for parrafo in list(documento.paragraphs):
        texto = parrafo.text.strip()
        if not texto:
            continue
        if any(texto.startswith(inicio) for inicio in PARRAFOS_A_ELIMINAR):
            parrafo._element.getparent().remove(parrafo._element)
            continue
        for inicio, marca in PARRAFOS_A_MARCAR:
            if texto.startswith(inicio):
                escribir_parrafo(parrafo, marca)
                break
        else:
            if texto == "N/A":
                escribir_parrafo(parrafo, "{{JUSTIFICACION}}")


def _vaciar_aspectos_generales(tabla) -> None:
    for fila in tabla.rows:
        celdas = celdas_unicas(fila)
        if len(celdas) >= 2:
            escribir_celda(celdas[1], "")


def _preparar_garantia(tabla) -> None:
    """Deja una sola tabla de garantía con un molde de amparo vacío."""
    escribir_celda(celdas_unicas(tabla.rows[0])[0], "")
    for fila in tabla.rows[1:6]:
        celdas = celdas_unicas(fila)
        if len(celdas) >= 2:
            escribir_celda(celdas[1], "")
    for sobrante in list(tabla.rows[9:]):
        eliminar_fila(tabla, sobrante)
    for celda in celdas_unicas(tabla.rows[8]):
        escribir_celda(celda, "")


def _preparar_tabla_con_molde(tabla, filas_de_encabezado: int) -> None:
    """Conserva el encabezado y una fila de datos vacía como molde."""
    for sobrante in list(tabla.rows[filas_de_encabezado + 1 :]):
        eliminar_fila(tabla, sobrante)
    for celda in celdas_unicas(tabla.rows[filas_de_encabezado]):
        escribir_celda(celda, "")


def _eliminar_clasificacion_duplicada(documento) -> None:
    """Elimina la segunda tabla de «CLASIFICACIÓN DE LA INFORMACIÓN» si ya está en T0."""
    if len(documento.tables) < 2:
        return
    texto_t0 = " ".join(c.text for f in documento.tables[0].rows for c in f.cells)
    texto_t1 = " ".join(c.text for f in documento.tables[1].rows for c in f.cells)
    if (
        "CLASIFICACIÓN DE LA INFORMACIÓN" in texto_t0.upper()
        and "CLASIFICACIÓN DE LA INFORMACIÓN" in texto_t1.upper()
    ):
        documento.tables[1]._tbl.getparent().remove(documento.tables[1]._tbl)


def derivar() -> str:
    documento = docx.Document(ORIGEN)

    _marcar_parrafos(documento)
    _eliminar_clasificacion_duplicada(documento)

    aspectos, garantia_cumplimiento, garantia_civil = (
        documento.tables[1],
        documento.tables[2],
        documento.tables[3],
    )
    obligaciones, avance, seguridad_social, firmas = (
        documento.tables[4],
        documento.tables[5],
        documento.tables[6],
        documento.tables[7],
    )

    _vaciar_aspectos_generales(aspectos)
    _preparar_garantia(garantia_cumplimiento)
    garantia_civil._tbl.getparent().remove(garantia_civil._tbl)
    _preparar_tabla_con_molde(obligaciones, filas_de_encabezado=1)
    _preparar_tabla_con_molde(avance, filas_de_encabezado=2)
    for celda in celdas_unicas(seguridad_social.rows[0]):
        escribir_celda(celda, "")
    celdas_firma = celdas_unicas(firmas.rows[0])
    escribir_celda(celdas_firma[0], "{{FIRMA_1}}")
    if len(celdas_firma) > 1:
        escribir_celda(celdas_firma[1], "{{FIRMA_2}}")

    os.makedirs(os.path.dirname(DESTINO), exist_ok=True)
    documento.save(DESTINO)
    return DESTINO


if __name__ == "__main__":
    print(f"Plantilla escrita en {derivar()}")
