"""Tier 2 — los documentos con que se cierra una mínima cuantía.

En la mínima cuantía no hay minuta: el contrato lo forman la carta de aceptación de la
oferta (GCCON-F-083), el clausulado anexo (GCCON-F-021) y los estudios previos, según el
numeral 7 del artículo 2.2.1.2.1.5.2 del Decreto 1082 de 2015. Junto a ellos, el expediente
trae el registro presupuestal del compromiso y el certificado del repositorio de datos de la
contratación, que es el acuse de que el contrato quedó guardado.

Las cifras se verificaron a mano contra los PDF del proceso MC-RS-CGAO-032-2026.

Este archivo también vigila lo que cada lector NO debe aportar. El certificado del
repositorio abrevia la razón social y cita el proceso con una sigla distinta de la que usa
el resto del expediente; si esos datos entraran al expediente, taparían la discrepancia que
la regla de coherencia documental tiene que encontrar.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.adaptadores.clasificador import clasificar, clasificar_por_contenido, clasificar_por_nombre
from app.dominio.modelos import Clasificacion, ModalidadSeleccion, TipoDocumento
from app.puertos.extraccion import DocumentoLeido
from app.servicios.analisis import precargar_informe
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    leer_carta_aceptacion,
    leer_certificado_repositorio,
    leer_cdp,
    leer_registro_presupuestal,
)

pytestmark = pytest.mark.tier2


# --------------------------------------------------------------------------------------
# Documentos de prueba, copiados de los PDF del expediente real
# --------------------------------------------------------------------------------------


TEXTO_CARTA = (
    "1 \nGCCON-F-083 V.01 \n"
    "CARTA DE ACEPTACIÓN DE LA OFERTA \n"
    "Vélez, \n"
    "Señor \n"
    "SANCHEZ SANABRIA JENNY KATERINE \n"
    "Representante legal del oferente \n"
    "GRAN COMERCIALIZADORA DE SANTANDER SAS \n"
    "NIT: 901498034-6 \n"
    "gcomercializadoradesantander@gmail.com \n"
    "Ciudad. \n"
    "Asunto: Aceptación de oferta \n"
    "Referencia: Proceso de selección de mínima cuantía nro. MC RS CGAO 032 2026 \n"
    "Cordial saludo, señor, \n"
    "De conformidad con lo previsto en el numeral 7 del artículo 2.2.1.2.1.5.2 del Decreto "
    "1082 de 2015, me permito comunicarle la aceptación expresa e incondicional de la oferta "
    "presentada por usted, teniendo en cuenta lo establecido en los Estudios previos, l a "
    "Invitación pública y las condiciones de la oferta presentada y cuyo objeto es "
    "“Contratar la compra de materiales de formación del área de deportes para apoyar los "
    "programas de formación titulada y el programa de bienestar al aprendiz en el Centro de "
    "Gestión Agroempresarial del Oriente. ” En ese sentido, es importante aclarar que los "
    "referidos documentos, junto con el clausulado que se adjunta a esta comunicación "
    "conforman el contrato. \n"
    "PROCESO \nGESTIÓN CONTRACTUAL \n"
    "NOMBRE DEL FORMATO \nCARTA DE ACEPTACIÓN DE LA OFERTA \n"
    "CLASIFICACIÓN DE LA INFORMACIÓN \n"
    "Pública x Pública Clasificada  Pública Reservada \n"
    "2 \nGCCON-F-083 V.01 \n"
    "Finalmente, me permito informar que el supervisor del contrato será el instructor "
    "MIGUEL ANGEL \nTEJEDOR MENDOZA \n"
    "Sin otro particular, \n"
    "CLARA INES PEÑA CARDENAS \n"
    "Subdirectora (e) Centro de Gestión Agroempresarial del Oriente \n"
    "Elaboró: Karen Pinzón León- Abogada Contratista \n"
)

TEXTO_CERTIFICADO = (
    "BlackBox 2 \nRepositorio de Datos de la Contratación \nCertificado \n"
    "BlackBox certifica que el contrato CO1.PCCNTR.10147763 de 2026 de el Centro de Gestión \n"
    "Agroempresarial del Oriente - Santander, ha sido guardado correctamente y se encuentra "
    "listo para recibir el \nnúmero de Registro Presupuestal (RP). \n"
    "MÍNIMA CUANTÍA No. MC-STD-CGAO-032-2026 \n"
    "Tipo de Contrato: Compraventa y/o suministro \n"
    "Contrato No. CO1.PCCNTR.10147763 DE 2026 \n"
    "Contratar la compra de materiales de formación del área de deportes para apoyar los "
    "programas de \nformación titulada y el programa de bienestar al aprendiz en el Centro "
    "de Gestión Agroempresarial del \nOriente. \n"
    "$ 10.318.193,00 \n"
    "(DIEZ MILLONES TRESCIENTOS DIECIOCHO MIL CIENTO NOVENTA Y TRES PESOS CON \nCERO CENTAVOS) \n"
    "Fecha de suscripción: 17/11/2026 \n"
    "Fecha de registro Blackbox: 24/11/2026 \n"
    "Contratista: GRAN COMERCIALIZADORA DE SANTANDER S.A.S. (NIT 901.498.034) \n"
    "Este contrato puede verificarse en BlackBox con el código 26882. \n"
    "Líder del proceso de contratación: Karen Dayan Pinzón León \n"
)

TEXTO_REGISTRO = (
    "REGISTRO PRESUPUESTAL DEL COMPROMISO \n"
    "Con base en el CDP No: 8526  de fecha 2026-06-26. Se hizo el registro presupuestal con "
    "el siguiente detalle \n"
    "Número: \n389026 \n"
    "Fecha Registro: \n2026-11-24 \n"
    "Unidad / Subunidad Ejecutora: \n36-02-00-068-954610  CENTRO DE GESTION AGROEMPRESARIAL "
    "DEL ORIENTE- \nSANTANDER \n"
    "Vigencia Presupuestal \nActual \n"
    "Estado: \nGenerado \n"
    "Tipo de Moneda: \nCOP-Pesos \n"
    "Valor Inicial: \n10.318.193,00 \n"
    "Valor Total Operaciones: \n0,00 \n"
    "Valor Actual: \n10.318.193,00 \n"
    "Saldo x Obligar: \n10.318.193,00 \n"
    "TERCERO ORIGINAL \n"
    "Identificación: NIT \n901498034 \n"
    "Razón Social: \nGRAN COMERCIALIZADORA DE SANTANDER SAS \n"
    "Medio de Pago: \nAbono en cuenta \n"
    "CUENTA BANCARIA \nNúmero: \n046090610554 \nBanco: \nBANCO DAVIVIENDA S.A. \n"
    "Tipo: \nAhorro \nEstado: \nActiva \n"
    "ORDENADOR DEL GASTO \nIdentificación: \n63484617 \nNombre: \nCLARA INES PEÑA CARDENAS \n"
    "DOCUMENTO SOPORTE \n"
    "Número: \nCO1.PCCNTR.10147763 \n"
    "Tipo: \nCONTRATO DE COMPRA VENTA Y SUMINISTROS \n"
    "Fecha: \n2026-11-24 \n"
)


def documento(nombre: str, texto: str) -> DocumentoClasificado:
    leido = DocumentoLeido(nombre=nombre, paginas=tuple(texto.split("\f")))
    tipo, codigo = clasificar(leido)
    return DocumentoClasificado(leido, tipo, codigo)


# --------------------------------------------------------------------------------------
# Clasificación
# --------------------------------------------------------------------------------------


def test_la_carta_de_aceptacion_se_reconoce_por_su_codigo_de_formato() -> None:
    clasificado = documento("GCCON-F-083_Carta_de_Aceptación.pdf", TEXTO_CARTA)

    assert clasificado.tipo is TipoDocumento.CARTA_ACEPTACION
    assert clasificado.codigo_formato == "GCCON-F-083"


def test_el_clausulado_anexo_se_reconoce_como_contrato_por_su_codigo() -> None:
    leido = DocumentoLeido(
        nombre="anexo.pdf",
        paginas=("GCCON-F-021 V.03 CLAUSULADO ANEXO AL CONTRATO DE BIENES Y SERVICIOS",),
    )
    assert clasificar(leido) == (TipoDocumento.CONTRATO, "GCCON-F-021")


def test_el_registro_presupuestal_se_reconoce_por_el_nombre_que_descarga_el_siif() -> None:
    assert (
        clasificar_por_nombre("COMPROMISO_389026.pdf") is TipoDocumento.REGISTRO_PRESUPUESTAL
    )


def test_el_registro_presupuestal_se_reconoce_por_contenido_aunque_lo_renombren() -> None:
    leido = DocumentoLeido(nombre="descarga.pdf", paginas=(TEXTO_REGISTRO,))

    assert clasificar_por_contenido(leido) is TipoDocumento.REGISTRO_PRESUPUESTAL


def test_el_certificado_del_repositorio_se_reconoce_por_contenido() -> None:
    clasificado = documento("BB-MÍNIMA_CUANTÍA_CO1.PCCNTR.10147763.pdf", TEXTO_CERTIFICADO)

    assert clasificado.tipo is TipoDocumento.CERTIFICADO_REPOSITORIO


def test_la_designacion_del_comite_evaluador_no_se_confunde_con_el_estructurador() -> None:
    evaluador = "CPE No. 68-9-2026-050011 - DESIGNACIÓN INTEGRANTES COMITÉ EVALUADOR.pdf"
    estructurador = "1. COMITE ESTRUCTURADOR CPE No. 68-9-2026-044682.pdf"

    assert clasificar_por_nombre(evaluador) is TipoDocumento.COMITE_EVALUADOR
    assert clasificar_por_nombre(estructurador) is TipoDocumento.COMITE_ESTRUCTURADOR


# --------------------------------------------------------------------------------------
# Carta de aceptación de la oferta
# --------------------------------------------------------------------------------------


def test_la_carta_de_aceptacion_trae_el_contratista_el_objeto_y_el_supervisor() -> None:
    datos = leer_carta_aceptacion(documento("carta.pdf", TEXTO_CARTA))

    assert datos["adjudicatario"] == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert datos["nit_adjudicatario"] == "901498034-6"
    assert datos["numero_proceso"] == "MC-RS-CGAO-032-2026"
    assert datos["modalidad"] is ModalidadSeleccion.MINIMA_CUANTIA
    assert datos["supervisor"] == "MIGUEL ANGEL TEJEDOR MENDOZA"
    assert datos["objeto"] == (
        "Contratar la compra de materiales de formación del área de deportes para apoyar "
        "los programas de formación titulada y el programa de bienestar al aprendiz en el "
        "Centro de Gestión Agroempresarial del Oriente."
    )
    assert datos["clasificacion"] is Clasificacion.PUBLICA


def test_la_carta_de_una_persona_natural_toma_el_nombre_que_precede_al_documento() -> None:
    texto = (
        "GCCON-F-083 V.01 CARTA DE ACEPTACIÓN DE LA OFERTA Señor \n"
        "CARLOS ANDRES EJEMPLO PRUEBA \nCC: 1000000001 \n"
        "Referencia: Proceso de selección de mínima cuantía nro. MC RS CGAO 018 2026 \n"
    )
    datos = leer_carta_aceptacion(documento("carta.pdf", texto))

    assert datos["adjudicatario"] == "CARLOS ANDRES EJEMPLO PRUEBA"
    assert datos["nit_adjudicatario"] == "1000000001"


def test_la_carta_sin_marca_de_clasificacion_no_elige_ninguna() -> None:
    texto = TEXTO_CARTA.replace("Pública x Pública Clasificada", "Pública Pública Clasificada")

    assert "clasificacion" not in leer_carta_aceptacion(documento("carta.pdf", texto))


def test_la_carta_con_dos_marcas_de_clasificacion_no_elige_ninguna() -> None:
    texto = TEXTO_CARTA.replace(
        "Pública x Pública Clasificada  Pública Reservada",
        "Pública x Pública Clasificada x Pública Reservada",
    )

    assert "clasificacion" not in leer_carta_aceptacion(documento("carta.pdf", texto))


# --------------------------------------------------------------------------------------
# Certificado del repositorio de datos
# --------------------------------------------------------------------------------------


def test_el_certificado_del_repositorio_trae_el_contrato_su_valor_y_su_fecha() -> None:
    datos = leer_certificado_repositorio(documento("certificado.pdf", TEXTO_CERTIFICADO))

    assert datos["numero_contrato"] == "CO1.PCCNTR.10147763"
    assert datos["identificador_secop"] == "CO1.PCCNTR.10147763"
    assert datos["valor_adjudicado"] == Decimal("10318193")
    assert str(datos["valor_adjudicado"]) == "10318193"
    assert datos["fecha_suscripcion"] == date(2026, 11, 17)


def test_el_certificado_del_repositorio_no_aporta_contratista_ni_numero_de_proceso() -> None:
    """Abrevia la razón social, omite el dígito de verificación y cita otra sigla del proceso.

    El certificado dice ``MC-STD-CGAO-032-2026`` donde el resto del expediente dice
    ``MC-RS-CGAO-032-2026``. Si este lector impusiera ese número, la discrepancia quedaría
    tapada y el expediente mostraría un proceso que no existe. Por lo mismo no aporta el
    tipo de contrato: lo escribe en sus términos, no en los del SECOP II.
    """
    datos = leer_certificado_repositorio(documento("certificado.pdf", TEXTO_CERTIFICADO))

    assert "numero_proceso" not in datos
    assert "adjudicatario" not in datos
    assert "nit_adjudicatario" not in datos
    assert "tipo_contrato" not in datos


# --------------------------------------------------------------------------------------
# Registro presupuestal del compromiso
# --------------------------------------------------------------------------------------


def test_el_registro_presupuestal_trae_el_compromiso_que_respalda_el_contrato() -> None:
    registro = leer_registro_presupuestal(documento("compromiso.pdf", TEXTO_REGISTRO))

    assert registro is not None
    assert registro.numero == "389026"
    assert registro.fecha == date(2026, 11, 24)
    assert registro.valor_inicial == Decimal("10318193")
    assert registro.valor_actual == Decimal("10318193")
    assert registro.saldo_por_obligar == Decimal("10318193")
    assert registro.estado == "Generado"
    assert registro.cdp_numero == "8526"
    assert registro.tercero == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert registro.nit_tercero == "901498034"
    assert registro.contrato == "CO1.PCCNTR.10147763"


@pytest.mark.parametrize(
    ("impreso", "esperada"),
    [
        ("\n24/11/2026 12:00:00 p. m.\n", date(2026, 11, 24)),
        ("\n2026-12-14-5:12 p. m.\n", date(2026, 12, 14)),
        (" sin fecha\n", None),
    ],
)
def test_el_registro_presupuestal_trae_la_fecha_en_que_se_imprimio(impreso, esperada) -> None:
    """Distingue la versión vigente: la fecha de registro no cambia al adicionar el compromiso."""
    base = TEXTO_REGISTRO.partition("Fecha y Hora Sistema:")[0]
    registro = leer_registro_presupuestal(
        documento("compromiso.pdf", f"{base}\nFecha y Hora Sistema:{impreso}")
    )
    assert registro is not None
    assert registro.fecha == date(2026, 11, 24)
    assert registro.fecha_reporte == esperada


def test_el_registro_presupuestal_distingue_su_numero_del_de_la_cuenta_bancaria() -> None:
    """El formato del SIIF repite el rótulo «Número» en la cuenta bancaria del tercero."""
    registro = leer_registro_presupuestal(documento("compromiso.pdf", TEXTO_REGISTRO))

    assert registro is not None
    assert registro.numero != "046090610554"


def test_el_registro_presupuestal_conserva_los_centavos_cuando_no_son_cero() -> None:
    """``10.318.193,00`` y ``10318193`` son el mismo valor; ``,50`` no se puede redondear."""
    texto = TEXTO_REGISTRO.replace("Valor Inicial: \n10.318.193,00", "Valor Inicial: \n10.318.193,50")

    registro = leer_registro_presupuestal(documento("compromiso.pdf", texto))

    assert registro is not None
    assert registro.valor_inicial == Decimal("10318193.50")
    assert str(registro.valor_actual) == "10318193"


def _linea_siif(dependencia: str, fuente: str, recurso: str, valor: str) -> str:
    """Una fila de «Ítem para afectación de gasto» tal como la parte el PDF del SIIF."""
    return (
        f"{dependencia} \nC-3603-1300-20-20305C-3603025-02 \nADQUIS. DE BYS - SERVICIO DE \n"
        f"FORMACIÓN   PROFESIONAL \n{fuente}\n{recurso}\nCSF\nFECHA OPERACIÓN\nVALOR INICIAL\n"
        f"Total:\n{valor}\n0,00\n{valor}\n{valor}\n"
    )


LINEA_BIENESTAR = _linea_siif(
    "954642  CENTRO DE \nGESTION DEL \nORIENTE-\nSANTANDER - \nBIENESTAR APRENDICES.",
    "Propios", "20", "12.000.000,00",
)
LINEA_FORMACION = _linea_siif(
    "954645  CENTRO DE \nGESTION - SERVICIOS", "Nación", "10", "5.000.000,00"
)
RUBRO_SIIF = "C-3603-1300-20-20305C-3603025-02 ADQUIS. DE BYS - SERVICIO DE FORMACIÓN PROFESIONAL"


def test_el_registro_presupuestal_lee_linea_cuenta_y_ordenador() -> None:
    texto = TEXTO_REGISTRO.replace(
        "DOCUMENTO SOPORTE", "Cargo: \nSUBDIRECTOR DEL \nCENTRO \nCAJA MENOR\nDOCUMENTO SOPORTE"
    )
    registro = leer_registro_presupuestal(documento("compromiso.pdf", texto + LINEA_BIENESTAR))

    assert registro is not None
    (linea,) = registro.lineas
    assert linea.dependencia == (
        "954642 CENTRO DE GESTION DEL ORIENTE-SANTANDER - BIENESTAR APRENDICES"
    )
    assert linea.posicion_gasto == RUBRO_SIIF
    assert (linea.fuente, linea.recurso, linea.situacion) == ("Propios", "20", "CSF")
    assert linea.valor_actual == Decimal("12000000")
    assert (registro.dependencia, registro.fuente) == (linea.dependencia, "Propios")
    assert (registro.banco, registro.tipo_cuenta) == ("Davivienda", "ahorros")
    assert registro.numero_cuenta == "046090610554"
    assert registro.ordenador_nombre == "CLARA INES PEÑA CARDENAS"
    assert registro.ordenador_cargo == "SUBDIRECTOR DEL CENTRO"


def test_un_registro_sin_tabla_no_toma_la_unidad_ejecutora_como_dependencia() -> None:
    registro = leer_registro_presupuestal(documento("compromiso.pdf", TEXTO_REGISTRO))
    assert registro is not None
    assert registro.lineas == ()
    assert (registro.dependencia, registro.fuente) == ("", "")


@pytest.mark.parametrize("separador", ["", "1\nde\n2\nPágina\n\f"])
def test_el_certificado_y_el_registro_conservan_todas_sus_lineas(separador) -> None:
    tabla = LINEA_BIENESTAR + separador + LINEA_FORMACION
    registro = leer_registro_presupuestal(documento("compromiso.pdf", TEXTO_REGISTRO + tabla))
    certificado = leer_cdp(
        DocumentoClasificado(
            DocumentoLeido(nombre="cdp.pdf", paginas=tuple(f"Numero:\n8526\n{tabla}".split("\f"))),
            TipoDocumento.CDP,
        )
    )
    assert registro is not None and certificado is not None
    assert registro.lineas == certificado.afectaciones
    assert [(a.dependencia[:6], a.fuente, a.recurso, a.valor_inicial) for a in registro.lineas] == [
        ("954642", "Propios", "20", Decimal("12000000")),
        ("954645", "Nación", "10", Decimal("5000000")),
    ]
    assert certificado.rubro == RUBRO_SIIF


def test_varios_soportes_con_la_misma_copia_de_rp_no_suman_el_compromiso_dos_veces() -> None:
    clasificados = (
        documento("COMPROMISO_389026.pdf", TEXTO_REGISTRO),
        documento("COMPROMISO_389026 (copia).pdf", TEXTO_REGISTRO),
    )

    expediente, _ = construir_expediente(clasificados)

    assert len(expediente.registros_presupuestales) == 1
    assert expediente.registros_presupuestales[0].numero == "389026"
    assert expediente.registro_presupuestal == expediente.registros_presupuestales[0]


def test_un_documento_sin_los_datos_del_compromiso_no_produce_registro() -> None:
    texto = "REGISTRO PRESUPUESTAL DEL COMPROMISO \nEstado: \nGenerado \n"

    assert leer_registro_presupuestal(documento("compromiso.pdf", texto)) is None


# --------------------------------------------------------------------------------------
# El expediente real
# --------------------------------------------------------------------------------------


def test_los_documentos_del_cierre_quedan_clasificados_en_el_expediente_real(
    documentos_muestra,
) -> None:
    tipos = {c.tipo for c in documentos_muestra}

    assert TipoDocumento.CARTA_ACEPTACION in tipos
    assert TipoDocumento.REGISTRO_PRESUPUESTAL in tipos
    assert TipoDocumento.CERTIFICADO_REPOSITORIO in tipos
    assert TipoDocumento.COMITE_EVALUADOR in tipos


def test_el_expediente_real_arma_el_contrato_con_la_carta_y_el_certificado(
    expediente_muestra,
) -> None:
    expediente, _ = expediente_muestra

    assert expediente.numero_contrato == "CO1.PCCNTR.10147763"
    assert expediente.fecha_suscripcion == date(2026, 11, 17)
    assert expediente.valor_adjudicado == Decimal("10318193")
    assert expediente.adjudicatario == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert expediente.supervisor == "MIGUEL ANGEL TEJEDOR MENDOZA"
    assert expediente.modalidad is ModalidadSeleccion.MINIMA_CUANTIA
    assert expediente.numero_proceso == "MC-RS-CGAO-032-2026"


def test_el_nit_del_expediente_real_conserva_el_digito_de_verificacion(
    expediente_muestra,
) -> None:
    """El certificado publica ``901.498.034``; la carta de aceptación, ``901498034-6``."""
    expediente, _ = expediente_muestra

    assert expediente.nit_adjudicatario == "901498034-6"


def test_el_registro_presupuestal_del_expediente_real_respalda_el_valor_del_contrato(
    expediente_muestra,
) -> None:
    expediente, _ = expediente_muestra

    assert expediente.registro_presupuestal is not None
    assert expediente.registro_presupuestal.numero == "389026"
    # El reporte vigente puede incluir una adición, y hay una sola versión de cada compromiso.
    assert expediente.registro_presupuestal.valor_actual >= expediente.valor_adjudicado
    assert [r.numero for r in expediente.registros_presupuestales] == ["389026"]
    assert expediente.cdp is not None
    assert expediente.registro_presupuestal.cdp_numero == expediente.cdp.numero


def test_la_precarga_del_expediente_real_llena_los_campos_del_contrato(
    expediente_muestra,
) -> None:
    expediente, extras = expediente_muestra

    informe = precargar_informe(expediente, extras)

    assert informe.numero_contrato.valor == "CO1.PCCNTR.10147763"
    assert informe.fecha_suscripcion.valor == "17/11/2026"
    assert informe.contratista.valor == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert informe.documento_contratista.valor == "901498034-6"
    assert informe.valor_inicial.valor == "$10.318.193"
    assert informe.valor_actual.valor == "$10.318.193"
    assert informe.clasificacion is Clasificacion.PUBLICA


def test_el_periodo_del_informe_es_lo_unico_que_el_expediente_no_puede_llenar(
    expediente_muestra,
) -> None:
    """Ningún documento del expediente dice qué periodo cubre el informe: lo fija el supervisor."""
    expediente, extras = expediente_muestra

    informe = precargar_informe(expediente, extras)

    assert informe.pendientes() == ("PERIODO DEL INFORME",)
