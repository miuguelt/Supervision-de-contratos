"""Tier 2 — generación del informe GCCON-F-031.

La prueba dorada es la aceptación observable del encargo: el informe generado a partir de
los campos del informe real debe reproducir ese informe. Se compara el volcado normalizado y
su huella SHA-256, así que cualquier cambio en la plantilla o en el generador que altere el
documento hace fallar la prueba.
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.adaptadores.documento_docx import MARCA_PENDIENTE
from app.adaptadores.volcado_docx import huella, volcar_documento
from app.dominio.modelos import (
    EstadoConsulta,
    ConsultaExterna,
    Amparo,
    Campo,
    Clasificacion,
    DetalleJustificacionModificacion,
    Expediente,
    Firma,
    Garantia,
    InformeSupervision,
    ItemModificacion,
    Obligacion,
    RegistroFinanciero,
    TipoModificacion,
)
from app.dominio.modificaciones import aplicar_modificacion_a_informe
from app.servicios.generador_informe import PLANTILLA_PREDETERMINADA, generar_informe

pytestmark = pytest.mark.tier2

HUELLA_REFERENCIA = "c4702f8a28af9a5359358aaf0b6aadc0c7cd4397ca93b2ea8702900c4a6b38f1"


@pytest.fixture(autouse=True)
def plantilla_disponible() -> None:
    if not os.path.exists(PLANTILLA_PREDETERMINADA):
        pytest.skip("Falta la plantilla; ejecute herramientas/derivar_plantilla.py")


def test_prueba_dorada_el_informe_generado_reproduce_el_real(
    informe_ejemplo, informe_referencia, tmp_path
) -> None:
    destino = str(tmp_path / "informe.docx")

    resultado = generar_informe(informe_ejemplo, destino)
    volcado = volcar_documento(resultado.ruta)

    assert volcado == informe_referencia
    assert huella(volcado) == HUELLA_REFERENCIA


def test_informe_de_adicion_inviable_no_autoriza_la_firma_del_otrosi(tmp_path) -> None:
    expediente = Expediente(valor_adjudicado=Decimal("1000000"))
    informe = InformeSupervision(valor_inicial=Campo("$1.000.000"))
    detalle = DetalleJustificacionModificacion(
        activa=True,
        tipo=TipoModificacion.ADICION_VALOR,
        items=(
            ItemModificacion(
                1,
                "Elementos deportivos",
                cantidad_modificada=Decimal("1"),
                valor_unitario=Decimal("600000"),
            ),
        ),
    )
    informe_actualizado, _, diagnostico = aplicar_modificacion_a_informe(
        expediente, informe, detalle, date(2026, 11, 29)
    )

    assert diagnostico.cumple_tope_50 is False
    volcado = volcar_documento(
        generar_informe(informe_actualizado, str(tmp_path / "adicion-inviable.docx")).ruta
    )

    assert "no autoriza la suscripción del otrosí" in volcado
    assert "autorizo la adición al contrato" not in volcado


def test_el_informe_generado_no_deja_marcas_de_plantilla(informe_ejemplo, tmp_path) -> None:
    destino = str(tmp_path / "informe.docx")
    volcado = volcar_documento(generar_informe(informe_ejemplo, destino).ruta)
    assert "{{" not in volcado


def test_los_campos_sin_dato_salen_marcados(tmp_path) -> None:
    informe = InformeSupervision(numero_contrato=Campo("CO1.PCCNTR.1 de 2026"))
    destino = str(tmp_path / "informe.docx")

    resultado = generar_informe(informe, destino)
    volcado = volcar_documento(resultado.ruta)

    assert MARCA_PENDIENTE in volcado
    assert "FECHA DE SUSCRIPCIÓN" in volcado
    assert "OBJETO" in resultado.campos_pendientes


def test_la_clasificacion_elegida_queda_marcada(tmp_path) -> None:
    informe = InformeSupervision(clasificacion=Clasificacion.PUBLICA_RESERVADA)
    volcado = volcar_documento(
        generar_informe(informe, str(tmp_path / "informe.docx")).ruta
    )
    assert "Pública Reservada | X" in volcado
    assert volcado.count("CLASIFICACIÓN DE LA INFORMACIÓN") == 1


def test_sin_clasificacion_no_se_marca_ninguna_casilla(tmp_path) -> None:
    informe = InformeSupervision(clasificacion=Clasificacion.NO_MARCADA)
    volcado = volcar_documento(
        generar_informe(informe, str(tmp_path / "informe.docx")).ruta
    )
    assert "| X" not in volcado


def test_dos_polizas_generan_dos_tablas_independientes(tmp_path) -> None:
    informe = InformeSupervision(
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="SEGUROS DEL ESTADO",
                numero_poliza="18-44-101114888",
                certificado="0",
                fecha_expedicion=date(2026, 6, 19),
                fecha_aprobacion=date(2026, 6, 19),
                amparos=(
                    Amparo("Cumplimiento", date(2026, 6, 19), date(2027, 6, 18), Decimal("11209000")),
                    Amparo("Calidad del servicio", date(2026, 6, 19), date(2027, 6, 18), Decimal("11209000")),
                ),
            ),
            Garantia(
                titulo="GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL",
                aseguradora="SEGUROS DEL ESTADO",
                numero_poliza="18-40-101085052",
                certificado="0",
                amparos=(
                    Amparo("Responsabilidad civil extracontractual", date(2026, 6, 19), date(2026, 12, 18), Decimal("350181000")),
                ),
            ),
        )
    )

    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)

    assert volcado.count("ASEGURADORA | SEGUROS DEL ESTADO") == 2
    assert "Calidad del servicio" in volcado
    assert "Responsabilidad civil extracontractual" in volcado
    # La segunda tabla no arrastra los amparos de la primera.
    posicion_segunda = volcado.index("GARANTÍA DE RESPONSABILIDAD CIVIL")
    assert "Calidad del servicio" not in volcado[posicion_segunda:]


def test_una_poliza_sin_amparos_queda_marcada(tmp_path) -> None:
    informe = InformeSupervision(garantias=(Garantia(titulo="GARANTÍA ÚNICA"),))
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert MARCA_PENDIENTE in volcado


def test_las_obligaciones_crecen_con_la_tabla(tmp_path) -> None:
    informe = InformeSupervision(
        obligaciones=tuple(
            Obligacion(numero, f"Obligación {numero}", actividad="Cumplida", evidencia="Acta 1")
            for numero in range(1, 21)
        )
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert "Obligación 20" in volcado
    assert volcado.count("| Cumplida | Acta 1") == 20


def test_las_obligaciones_se_alinean_a_la_izquierda_para_facilitar_su_lectura(tmp_path) -> None:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    informe = InformeSupervision(
        obligaciones=(Obligacion(1, "Entregar los bienes adquiridos", actividad="Acta de recibo"),)
    )
    documento = docx.Document(
        generar_informe(informe, str(tmp_path / "obligaciones.docx")).ruta
    )
    tabla = next(
        tabla
        for tabla in documento.tables
        if tabla.rows[0].cells[0].text.strip() == "OBLIGACIONES"
    )

    assert tabla.rows[1].cells[0].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert tabla.rows[0]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None


def test_tabla_de_seccion_siete_repite_encabezado_y_conserva_filas(tmp_path) -> None:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    from app.dominio.modelos import (
        DetalleJustificacionModificacion,
        ItemModificacion,
        TipoModificacion,
    )

    informe = InformeSupervision(
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            items=(
                ItemModificacion(
                    numero=6,
                    descripcion="Balón de voleibol profesional para entrenamiento y competencia.",
                    unidad="UND",
                    cantidad_modificada=Decimal("4"),
                    valor_unitario=Decimal("187000"),
                    origen_solicitud="Bienestar",
                ),
            ),
        )
    )
    ruta = generar_informe(informe, str(tmp_path / "seccion_siete.docx")).ruta
    documento = docx.Document(ruta)
    tabla = next(
        tabla
        for tabla in documento.tables
        if tabla.rows[0].cells[0].text == "ITEM"
        and tabla.rows[0].cells[1].text == "DESCRIPCIÓN DEL ELEMENTO"
    )

    assert len(tabla.rows) == 2
    assert tabla.columns[1].width > tabla.columns[0].width * 4
    assert tabla.rows[1].cells[1].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert tabla.rows[0]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None
    assert all(
        fila._tr.get_or_add_trPr().find(qn("w:cantSplit")) is not None
        for fila in tabla.rows
    )


def test_informe_final_reemplaza_tabla_de_adicion_por_constancia_corta(tmp_path) -> None:
    import docx

    from app.dominio.modelos import (
        DetalleJustificacionModificacion,
        ItemModificacion,
        TipoModificacion,
    )

    informe = InformeSupervision(
        adicion=Campo("1"),
        valor_actual=Campo("$15.477.100"),
        detalle_modificacion=DetalleJustificacionModificacion(
            activa=True,
            tipo=TipoModificacion.ADICION_VALOR,
            valor_modificacion=Decimal("5158907"),
            items=(
                ItemModificacion(
                    numero=6,
                    descripcion="Balón de voleibol profesional.",
                    unidad="UND",
                    cantidad_modificada=Decimal("10"),
                    valor_unitario=Decimal("187000"),
                ),
            ),
        ),
    )
    ruta_final = generar_informe(
        informe, str(tmp_path / "informe_final.docx"), modo_seccion_7="final"
    ).ruta
    doc_final = docx.Document(ruta_final)
    texto_final = "\n".join(p.text for p in doc_final.paragraphs)

    assert "Constancia histórica:" in texto_final
    assert "$5.158.907" in texto_final
    assert "$15.477.100" in texto_final
    assert not any(
        t.rows[0].cells[0].text == "ITEM"
        and t.rows[0].cells[1].text == "DESCRIPCIÓN DEL ELEMENTO"
        for t in doc_final.tables
    )


def test_la_obligacion_sin_actividad_sale_marcada(tmp_path) -> None:
    informe = InformeSupervision(obligaciones=(Obligacion(1, "Entregar los bienes"),))
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert f"Entregar los bienes | {MARCA_PENDIENTE} | {MARCA_PENDIENTE}" in volcado


def test_el_avance_financiero_escribe_los_montos_del_formato(tmp_path) -> None:
    informe = InformeSupervision(
        valor_inicial=Campo("$112.090.000"),
        valor_actual=Campo("$112.090.000"),
        avance_financiero=(
            RegistroFinanciero(
                fecha=date(2026, 7, 30),
                numero_factura="2210",
                valor_facturado=Decimal("57762500"),
                valor_ejecutado=Decimal("57762500"),
                saldo=Decimal("54327500"),
                porcentaje=Decimal("51.53"),
            ),
        ),
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert "30/07/2026 | 2210 | $ 57.762.500 | $ 57.762.500 | $ 54.327.500 | 51,53%" in volcado


def test_la_seguridad_social_admite_varios_periodos(tmp_path) -> None:
    from app.dominio.modelos import AporteSeguridadSocial

    informe = InformeSupervision(
        seguridad_social=(
            AporteSeguridadSocial(periodo="Mes de Junio", planilla="8642267119"),
            AporteSeguridadSocial(
                periodo="2026-11",
                planilla="9514562449",
                fecha_pago=date(2026, 12, 3),
            ),
            AporteSeguridadSocial(
                periodo="2026-12",
                planilla="",
                fecha_pago=date(2026, 12, 20),
            ),
        )
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert "Mes de Junio" in volcado
    assert "9514562449 del 03/12/2026" in volcado
    assert "Pago del 20/12/2026" in volcado


def test_la_firma_de_apoyo_se_llena_como_el_formato(tmp_path) -> None:
    informe = InformeSupervision(firmas=(Firma("ANA LUCÍA PÉREZ", "Supervisor(a) del contrato"),))
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert "ANA LUCÍA PÉREZ / Supervisor(a) del contrato" in volcado
    assert "N/A / Apoyo a la supervisión" in volcado


def test_el_informe_se_guarda_en_la_ruta_pedida(informe_ejemplo, tmp_path) -> None:
    destino = str(tmp_path / "subcarpeta" / "informe.docx")
    resultado = generar_informe(informe_ejemplo, destino)
    assert os.path.exists(resultado.ruta)
    assert resultado.ruta == destino


def test_el_informe_sin_obligaciones_del_sistema_de_gestion_usa_la_nota(tmp_path) -> None:
    informe = InformeSupervision(obligaciones_siga=())
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert "Decreto 1072/2015" in volcado


def test_los_antecedentes_vacios_quedan_marcados(informe_ejemplo, tmp_path) -> None:
    informe = replace(informe_ejemplo, antecedentes_verificados=())
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)
    assert MARCA_PENDIENTE in volcado


def test_borrador_completo_resalta_amarillo_y_turquesa_en_word(tmp_path) -> None:
    import docx
    from docx.enum.text import WD_COLOR_INDEX

    from app.dominio.modelos import EstadoResaltado

    informe = InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.10147763"),
        valor_actual=Campo("$10.318.193"),
        periodo_informe=Campo(
            "Desde el 25/11/2026 al 27/11/2026",
            resaltado=EstadoResaltado.POR_CONFIRMAR,
        ),
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="Seguros mundial",
                amparos=(
                    Amparo(
                        "Cumplimiento del contrato",
                        date(2026, 11, 18),
                        date(2027, 6, 18),
                        Decimal("1031819"),
                        resaltado_valor=EstadoResaltado.POR_CONFIRMAR,
                    ),
                ),
            ),
        ),
        obligaciones=(
            Obligacion(
                1,
                "Ejecutar el objeto",
                actividad="Borrador sugerido",
                evidencia="Acta por adjuntar",
                resaltado=EstadoResaltado.POR_CONFIRMAR,
            ),
            Obligacion(
                2,
                "Obligación excluida",
                actividad="No aplica según estudios previos.",
                evidencia="Exclusión expresa.",
                resaltado=EstadoResaltado.ELIMINAR_EJEMPLO,
            ),
        ),
        obligaciones_siga=(
            "1. Presentar informe detallado:",
            "* Relación de las sustancias químicas utilizadas.",
        ),
        resaltado_siga=(EstadoResaltado.NINGUNO, EstadoResaltado.ELIMINAR_EJEMPLO),
        observaciones="Observación sugerida.",
        resaltado_observaciones=EstadoResaltado.POR_CONFIRMAR,
        constancia_firma="Para constancia se firma.",
        resaltado_constancia=EstadoResaltado.POR_CONFIRMAR,
        borrador_activo=True,
    )

    ruta = generar_informe(informe, str(tmp_path / "borrador.docx")).ruta
    doc = docx.Document(ruta)
    colores_parrafos = [
        run.font.highlight_color
        for p in doc.paragraphs
        for run in p.runs
        if run.font.highlight_color is not None
    ]
    colores_tablas = [
        run.font.highlight_color
        for t in doc.tables
        for fila in t.rows
        for celda in fila.cells
        for p in celda.paragraphs
        for run in p.runs
        if run.font.highlight_color is not None
    ]
    todos = set(colores_parrafos + colores_tablas)
    assert WD_COLOR_INDEX.YELLOW in todos
    assert WD_COLOR_INDEX.TURQUOISE in todos
    volcado = volcar_documento(ruta)
    assert "POR DILIGENCIAR" in volcado
    assert "Pendiente factura" not in volcado
    assert "Pendiente planilla PILA" not in volcado
    assert "Confirmar en carátula / Detalle SECOP II" in volcado


def test_las_obligaciones_excluidas_no_salen_en_el_informe_word(tmp_path) -> None:
    informe = InformeSupervision(
        obligaciones=(
            Obligacion(
                1,
                "Obligación vigente del contrato nuevo",
                actividad="Cumplida en el periodo.",
                evidencia="Acta 01.",
                incluida=True,
            ),
            Obligacion(
                2,
                "Obligación excluida por el supervisor",
                actividad="No aplica.",
                evidencia="Excluida.",
                incluida=False,
            ),
        )
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "filtrado.docx")).ruta)
    assert "Obligación vigente del contrato nuevo" in volcado
    assert "Obligación excluida por el supervisor" not in volcado


def test_la_numeracion_de_obligaciones_en_word_es_continua_entre_secciones(tmp_path) -> None:
    informe = InformeSupervision(
        obligaciones=(
            Obligacion(1, "1. Ejecutar el contrato con calidad.", actividad="A", evidencia="E"),
            Obligacion(2, "2. Mantener los precios ofertados.", actividad="A", evidencia="E"),
            Obligacion(3, "1. Suministrar los bienes pactados.", actividad="A", evidencia="E"),
            Obligacion(4, "Relación de personal SST sin numeral.", actividad="A", evidencia="E"),
            Obligacion(5, "1. Cumplir la normatividad ambiental.", actividad="A", evidencia="E"),
        )
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "continua.docx")).ruta)
    assert "1. Ejecutar el contrato con calidad." in volcado
    assert "2. Mantener los precios ofertados." in volcado
    assert "3. Suministrar los bienes pactados." in volcado
    assert "4. Relación de personal SST sin numeral." in volcado
    assert "5. Cumplir la normatividad ambiental." in volcado


def test_la_garantia_con_certificado_y_anexo_se_escribe_completa_en_word(tmp_path) -> None:
    informe = InformeSupervision(
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="Compañía Mundial de Seguros S.A.",
                numero_poliza="B-100087722",
                certificado="22340752",
                anexo="0",
                fecha_expedicion=date(2026, 11, 19),
                fecha_aprobacion=date(2026, 11, 20),
                amparos=(
                    Amparo(
                        "Cumplimiento del contrato",
                        date(2026, 11, 18),
                        date(2027, 6, 18),
                        Decimal("1031819"),
                    ),
                ),
            ),
        )
    )
    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "garantia_completa.docx")).ruta)
    assert "B-100087722" in volcado
    assert "22340752 (Anexo 0)" in volcado
    assert "$1.031.819" in volcado

    solo_anexo = replace(
        informe,
        garantias=(replace(informe.garantias[0], certificado="", anexo="1"),),
    )
    volcado_anexo = volcar_documento(
        generar_informe(solo_anexo, str(tmp_path / "garantia_anexo.docx")).ruta
    )
    assert "Anexo 1" in volcado_anexo


# --------------------------------------------------------------------------------------
# Lo que el informe firmado dice de una verificación pública
# --------------------------------------------------------------------------------------


def test_una_poliza_verificada_en_el_secop_dice_contra_que_conjunto_y_cuando(
    tmp_path,
) -> None:
    """La plantilla GCCON-F-031 no se toca: el rastro se escribe en el contenido que el
    formato ya tiene. Donde antes decía «Confirmar en carátula / Detalle SECOP II» sin más,
    ahora dice contra qué conjunto público se verificó y en qué momento."""
    informe = InformeSupervision(
        borrador_activo=True,
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="SEGUROS DEL ESTADO",
                estado_verificacion_web="verificada_secop",
                fuente_verificacion="SECOP II (gjp9-cutm)",
                verificacion=ConsultaExterna(
                    fuente="SECOP II (datos abiertos)",
                    dataset="gjp9-cutm",
                    estado=EstadoConsulta.CONFIRMADO,
                    momento=datetime(2026, 11, 30, 14, 12),
                    filas=1,
                ),
            ),
        )
    )

    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)

    assert "gjp9-cutm" in volcado
    assert "30/11/2026" in volcado


def test_una_poliza_verificada_contra_un_conjunto_rezagado_lo_advierte(tmp_path) -> None:
    informe = InformeSupervision(
        borrador_activo=True,
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                verificacion=ConsultaExterna(
                    fuente="SECOP II (datos abiertos)",
                    dataset="gjp9-cutm",
                    estado=EstadoConsulta.REZAGADO,
                    momento=datetime(2026, 11, 30, 14, 12),
                    verdad_del_conjunto=datetime(2026, 10, 27, 9, 13),
                    filas=1,
                ),
            ),
        )
    )

    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)

    assert "rezagados" in volcado or "rezago" in volcado


def test_una_poliza_sin_verificacion_publica_conserva_el_aviso_de_siempre(tmp_path) -> None:
    informe = InformeSupervision(
        borrador_activo=True, garantias=(Garantia(titulo="GARANTÍA ÚNICA"),)
    )

    volcado = volcar_documento(generar_informe(informe, str(tmp_path / "informe.docx")).ruta)

    assert "Confirmar en carátula / Detalle SECOP II" in volcado
