"""Tier 2 — extracción del contrato en ejecución exportado del SECOP II.

Las cifras se verificaron a mano contra `CO1_PCCNTR_10147763_En ejecución.pdf`, el contrato
del proceso MC-RS-CGAO-032-2026. Este documento es el único del expediente de muestra que
pertenece a la etapa contractual: trae el número del contrato, sus fechas, el supervisor
designado y la garantía que el contratista constituyó.

La pregunta que vigila este archivo no es solo qué se extrae, sino qué no: el SECOP II
publica el identificador de la garantía, no el número de la póliza de la aseguradora, y no
publica el valor de cada amparo por separado. Esos campos tienen que quedar vacíos.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.adaptadores.clasificador import clasificar_por_contenido, clasificar_por_nombre
from app.dominio.modelos import TipoDocumento
from app.puertos.extraccion import DocumentoLeido, Tabla
from app.servicios.analisis import precargar_informe
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    leer_contrato_secop,
)

pytestmark = pytest.mark.tier2


# --------------------------------------------------------------------------------------
# Clasificación
# --------------------------------------------------------------------------------------


def test_el_nombre_que_descarga_el_secop_se_reconoce_como_contrato() -> None:
    assert (
        clasificar_por_nombre("CO1_PCCNTR_10147763_En ejecución.pdf")
        is TipoDocumento.CONTRATO
    )


def test_el_contenido_reconoce_el_contrato_aunque_lo_renombren() -> None:
    documento = DocumentoLeido(
        nombre="descarga.pdf",
        paginas=(
            "Información general Identificación del contrato ID del contrato en SECOP "
            "CO1.PCCNTR.10147763 Estado de contrato En ejecución Aprobación del contrato",
        ),
    )
    assert clasificar_por_contenido(documento) is TipoDocumento.CONTRATO


def test_la_exportacion_del_proceso_no_se_confunde_con_el_contrato(documentos_muestra) -> None:
    por_nombre = {c.documento.nombre: c.tipo for c in documentos_muestra}
    assert por_nombre["CO1_PCCNTR_10147763.pdf"] is TipoDocumento.CONTRATO
    assert por_nombre["CO1_PCCNTR_10147763_En ejecución.pdf"] is TipoDocumento.CONTRATO

    exportacion = DocumentoLeido(
        nombre="25_11_2026.pdf",
        paginas=(
            "INFORMACIÓN DEL PROCEDIMIENTO Número del proceso MC-RS-CGAO-032-2026 "
            "Cronograma Lista de respuesta de proveedores",
        ),
    )
    assert clasificar_por_contenido(exportacion) is TipoDocumento.EXPORTACION_SECOP


# --------------------------------------------------------------------------------------
# Datos del contrato
# --------------------------------------------------------------------------------------


def test_los_datos_del_contrato_salen_del_expediente_real(expediente_muestra) -> None:
    expediente, _ = expediente_muestra

    assert expediente.numero_contrato == "CO1.PCCNTR.10147763"
    assert expediente.fecha_suscripcion == date(2026, 11, 17)
    assert expediente.fecha_inicio == date(2026, 11, 25)
    assert expediente.fecha_terminacion == date(2026, 12, 18)
    assert expediente.supervisor == "MIGUEL ANGEL TEJEDOR MENDOZA"


def test_el_nit_con_digito_de_verificacion_le_gana_al_que_no_lo_trae(
    expediente_muestra,
) -> None:
    """El contrato publica ``901498034``; el informe de evaluación, ``901498034-6``.

    El contrato se lee antes que el informe por orden alfabético del archivo, así que sin
    esta preferencia el expediente se quedaría con el NIT sin dígito de verificación y la
    comprobación de la DIAN no tendría nada que verificar.
    """
    expediente, _ = expediente_muestra
    assert expediente.nit_adjudicatario == "901498034-6"


# --------------------------------------------------------------------------------------
# Garantías constituidas
# --------------------------------------------------------------------------------------


def test_la_poliza_aprobada_queda_en_el_expediente(expediente_muestra) -> None:
    expediente, _ = expediente_muestra

    assert len(expediente.garantias_constituidas) == 1
    garantia = expediente.garantias_constituidas[0]
    assert garantia.titulo == "GARANTÍA ÚNICA DE CUMPLIMIENTO"
    assert garantia.aseguradora == "Seguros mundial"

    amparos = {amparo.nombre: amparo for amparo in garantia.amparos}
    assert set(amparos) == {
        "Cumplimiento del contrato",
        "Calidad y correcto funcionamiento de los bienes",
    }
    cumplimiento = amparos["Cumplimiento del contrato"]
    assert cumplimiento.desde == date(2026, 11, 18)
    assert cumplimiento.hasta == date(2027, 6, 18)


def test_la_poliza_no_inventa_lo_que_el_secop_no_publica(
    documentos_muestra, expediente_muestra
) -> None:
    """El contrato SECOP II solo publica el identificador; el OCR aporta la fecha de expedición.

    La exportación trae el identificador de la garantía en la plataforma
    (``CO1.WRT.21179912``), que no es el número de la póliza de la aseguradora. Al leer solo el
    contrato, ni el número de póliza ni las fechas quedan supuestos; en ``expediente_muestra``
    el OCR de la póliza y de su anexo 1 sí verifica la fecha de expedición real sin inventar
    el número ni los valores de amparos ilegibles.
    """
    contrato = next(
        c for c in documentos_muestra if c.documento.nombre == "CO1_PCCNTR_10147763_En ejecución.pdf"
    )
    garantia_contrato = leer_contrato_secop(contrato)["garantias_constituidas"][0]
    assert garantia_contrato.numero_poliza == ""
    assert garantia_contrato.certificado == ""
    assert garantia_contrato.fecha_expedicion is None
    assert garantia_contrato.fecha_aprobacion is None
    assert all(amparo.valor is None for amparo in garantia_contrato.amparos)

    expediente, _ = expediente_muestra
    garantia = expediente.garantias_constituidas[0]

    assert garantia.numero_poliza == "B-100087722"
    # El anexo 1, expedido por la adición, reemplaza al anexo 0 de la misma póliza.
    assert garantia.anexo == "1"
    assert garantia.certificado == "22345522"
    assert garantia.fecha_expedicion == date(2026, 12, 16)
    assert garantia.fecha_aprobacion is None
    assert garantia.amparos[0].valor is not None


# --------------------------------------------------------------------------------------
# Precarga del informe
# --------------------------------------------------------------------------------------


def test_el_informe_precargado_trae_el_contrato_y_su_garantia(expediente_muestra) -> None:
    expediente, extras = expediente_muestra
    informe = precargar_informe(expediente, extras)

    assert informe.numero_contrato.valor == "CO1.PCCNTR.10147763"
    assert informe.fecha_suscripcion.valor == "17/11/2026"
    assert informe.fecha_inicio.valor == "25/11/2026"
    assert informe.fecha_terminacion.valor == "18/12/2026"
    assert len(informe.garantias) == 1
    assert informe.garantias[0].aseguradora == "Seguros mundial"


def test_el_supervisor_designado_firma_el_informe(expediente_muestra) -> None:
    expediente, extras = expediente_muestra
    informe = precargar_informe(expediente, extras)

    assert informe.firmas[0].nombre == "MIGUEL ANGEL TEJEDOR MENDOZA"
    assert informe.firmas[0].rol == "Supervisor(a) del contrato"
    assert "MIGUEL ANGEL TEJEDOR MENDOZA" in informe.elaboro


def test_sin_contrato_el_informe_deja_esos_campos_pendientes() -> None:
    expediente, extras = construir_expediente(())
    informe = precargar_informe(expediente, extras)

    assert "CONTRATO NRO." in informe.pendientes()
    assert "FECHA DE SUSCRIPCIÓN" in informe.pendientes()
    assert informe.garantias == ()
    assert informe.firmas == ()


# --------------------------------------------------------------------------------------
# Lectura aislada
# --------------------------------------------------------------------------------------


def _contrato(texto: str, tablas: tuple[Tabla, ...] = ()) -> DocumentoClasificado:
    documento = DocumentoLeido(nombre="contrato.pdf", paginas=(texto,), tablas=tablas)
    return DocumentoClasificado(documento, TipoDocumento.CONTRATO)


def test_un_contrato_sin_datos_no_devuelve_campos() -> None:
    assert leer_contrato_secop(_contrato("Página en blanco")) == {}


def test_la_duracion_en_meses_se_convierte_a_dias() -> None:
    datos = leer_contrato_secop(_contrato("Duración del contrato 6Meses"))
    assert datos["plazo_dias"] == 180


def test_la_cuantia_del_contrato_se_lee_en_formato_colombiano() -> None:
    datos = leer_contrato_secop(_contrato("Cuantía del contrato 10.318.193 COP"))
    assert datos["valor_adjudicado"] == Decimal("10318193")


def test_una_garantia_de_responsabilidad_civil_lleva_su_propio_titulo() -> None:
    tablas = (
        Tabla(
            pagina=1,
            filas=(
                ("Id de la garantía", "Justificación", "Tipo de garantía", "Valor", "Emisor"),
                (
                    "CO1.WRT.1",
                    "Responsabilidad civil extracontractual",
                    "Contrato de seguro",
                    "350.181.000,00 COP",
                    "SEGUROS DEL ESTADO",
                ),
            ),
        ),
    )
    datos = leer_contrato_secop(_contrato("Garantías del proveedor:", tablas))
    garantias = datos["garantias_constituidas"]
    assert garantias[0].titulo == "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    assert garantias[0].aseguradora == "SEGUROS DEL ESTADO"


def test_una_garantia_de_amparo_desconocido_conserva_su_justificacion() -> None:
    tablas = (
        Tabla(
            pagina=1,
            filas=(
                ("Id de la garantía", "Justificación", "Tipo de garantía", "Valor", "Emisor"),
                ("CO1.WRT.2", "Patrimonio autónomo", "Fiducia", "1.000 COP", "FIDUCOLDEX"),
            ),
        ),
    )
    datos = leer_contrato_secop(_contrato("Garantías del proveedor:", tablas))
    assert datos["garantias_constituidas"][0].titulo == "PATRIMONIO AUTÓNOMO"


def test_una_fila_de_garantia_sin_emisor_no_se_toma_como_garantia() -> None:
    tablas = (
        Tabla(
            pagina=1,
            filas=(
                ("Id de la garantía", "Justificación", "Tipo de garantía", "Valor", "Emisor"),
                ("No existen resultados que cumplan con los criterios", "", "", "", ""),
            ),
        ),
    )
    assert "garantias_constituidas" not in leer_contrato_secop(_contrato("x", tablas))


def test_el_supervisor_se_lee_de_la_tabla_de_asignaciones() -> None:
    tablas = (
        Tabla(
            pagina=5,
            filas=(
                ("Posición", "Nombre", "Fecha de seguimiento", "Cambiado por"),
                ("Ordenador del Gasto", "CLARA INES PEÑA CARDENAS", "17/11/2026", "x"),
                ("Supervisor", "MIGUEL ANGEL TEJEDOR MENDOZA", "17/11/2026", "x"),
            ),
        ),
    )
    datos = leer_contrato_secop(_contrato("Histórico de asignaciones", tablas))
    assert datos["supervisor"] == "MIGUEL ANGEL TEJEDOR MENDOZA"
