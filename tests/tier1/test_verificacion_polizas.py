"""Tier 1 — verificación web asistida de pólizas (dominio puro)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.dominio.modelos import (
    Amparo,
    ConsultaExterna,
    DatosPublicosSecop,
    EstadoConsulta,
    EstadoResaltado,
    Garantia,
    GarantiaExigida,
    ProveedorSecop,
)
from app.dominio.verificacion_polizas import (
    aplicar_verificacion_poliza,
    buscar_portal_aseguradora,
    generar_variantes_codigo_seguridad,
    parsear_resultado_portal_poliza,
    preparar_verificacion_poliza,
    validar_extraccion_poliza,
)

pytestmark = pytest.mark.tier1


def test_buscar_portal_aseguradora_reconoce_alias_y_desconocidas() -> None:
    portal_mundial = buscar_portal_aseguradora("COMPAÑÍA MUNDIAL DE SEGUROS S.A.")
    assert portal_mundial is not None
    assert portal_mundial.url_consulta == "https://productos.mundialseguros.com.co"

    portal_estado = buscar_portal_aseguradora("Seguros del Estado")
    assert portal_estado is not None
    assert "segurosdelestado.com" in portal_estado.url_consulta

    assert buscar_portal_aseguradora("") is None
    assert buscar_portal_aseguradora("Aseguradora Inexistente") is None


def test_generar_variantes_codigo_seguridad_cubre_vacio_sin_ambiguos_y_ambiguos() -> None:
    assert generar_variantes_codigo_seguridad("  ") == ()
    assert generar_variantes_codigo_seguridad("ABCDEF") == ("ABCDEF",)

    variantes = generar_variantes_codigo_seguridad("L2rE1qZPvO1TIQHuUqUnfg==")
    assert variantes[0] == "L2rE1qZPvO1TIQHuUqUnfg=="
    assert "L2rE1qZPv01TIQHuUqUnfg==" in variantes
    assert len(variantes) <= 4

    variantes_pad = generar_variantes_codigo_seguridad("L2rE1qZPv01TIQHuUqUnfg=")
    assert "L2rE1qZPv01TIQHuUqUnfg==" in variantes_pad
    assert "L2rE1qZPvO1TIQHuUqUnfg==" in variantes_pad
    assert len(variantes_pad) <= 4


def test_preparar_verificacion_poliza_detecta_faltantes_y_variantes() -> None:
    garantia_incompleta = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        numero_poliza="",
        certificado="",
        codigo_seguridad="L2rE1qZPvO1TIQHuUqUnfg==",
        estado_secop_contrato="Aprobada",
        id_garantia_secop="CO1.WRT.21179912",
        fecha_entrega_secop=date(2026, 11, 20),
    )
    ficha = preparar_verificacion_poliza(
        garantia_incompleta,
        nit_contratista="901498034-6",
        numero_contrato="CO1.PCCNTR.10147763",
    )
    assert ficha.url_consulta == "https://productos.mundialseguros.com.co"
    assert ficha.requiere_captcha is True
    assert "Número de póliza" in ficha.campos_faltantes
    assert "Anexo o certificado" in ficha.campos_faltantes
    assert "Código de seguridad" not in ficha.campos_faltantes
    assert any("confusión visual" in adv for adv in ficha.advertencias)
    assert any("CAPTCHA" in adv for adv in ficha.advertencias)
    assert any("20/11/2026" in adv for adv in ficha.advertencias)
    assert ficha.contraste_secop["id_garantia_secop"] == "CO1.WRT.21179912"
    assert ficha.contraste_secop["fecha_entrega_secop"] == "20/11/2026"

    garantia_sin_codigo = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        numero_poliza="B-100087722",
        anexo="0",
    )
    ficha_sin_codigo = preparar_verificacion_poliza(garantia_sin_codigo)
    assert ficha_sin_codigo.campos_faltantes == ("Código de seguridad",)
    assert len(ficha_sin_codigo.advertencias) == 1

    garantia_desconocida = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Aseguradora Regional",
        numero_poliza="999",
        certificado="1",
    )
    ficha_desc = preparar_verificacion_poliza(garantia_desconocida)
    assert ficha_desc.portal is None
    assert ficha_desc.url_consulta == ""
    assert ficha_desc.advertencias == ()
    assert "Ítem 2" in ficha_desc.instrucciones


def test_parsear_resultado_portal_poliza_extrae_campos_y_amparos() -> None:
    texto_portal = """
    COMPAÑÍA MUNDIAL DE SEGUROS S.A.
    Estado de la póliza: Vigente
    No. Póliza: B-100087722
    No. Anexo: 0
    No. Certificado: 22340752
    Código de Seguridad: L2rE1qZPv01TIQHuUqUnfg==
    Fecha de expedición: 19/11/2026
    Tomador: GRAN COMERCIALIZADORA DE SANTANDER S.A.S
    Asegurado / Beneficiario: SENA REGIONAL SANTANDER
    Póliza de Seguro de Cumplimiento Entidades Estatales
    Cumplimiento del contrato Desde 18/11/2026 Hasta 18/06/2027 Valor $1.031.819,30
    Calidad y correcto funcionamiento de los bienes Desde 18/11/2026 Hasta 18/06/2027 Valor $2.063.638,60
    Salarios y prestaciones sociales texto sin fechas ni monto
    """
    resultado = parsear_resultado_portal_poliza(texto_portal)
    assert resultado.aseguradora == "Compañía Mundial de Seguros S.A."
    assert resultado.numero_poliza == "B-100087722"
    assert resultado.anexo == "0"
    assert resultado.certificado == "22340752"
    assert resultado.codigo_seguridad == "L2rE1qZPv01TIQHuUqUnfg=="
    assert resultado.fecha_expedicion == date(2026, 11, 19)
    assert resultado.estado_poliza == "Vigente"
    assert len(resultado.amparos) == 2
    assert resultado.amparos[0].valor == Decimal("1031819.30")
    assert resultado.amparos[1].valor == Decimal("2063638.60")
    assert resultado.fuente == "https://productos.mundialseguros.com.co"


def test_parsear_resultado_portal_poliza_rechaza_vacio_o_ilegible() -> None:
    with pytest.raises(ValueError, match="Pega el resultado"):
        parsear_resultado_portal_poliza("   ")

    with pytest.raises(ValueError, match="No se reconocieron campos"):
        parsear_resultado_portal_poliza("Texto cualquiera sin datos de póliza.")

    resultado_minimo = parsear_resultado_portal_poliza(
        "Estado: Vigente\nCumplimiento del contrato 18/11/2026 al 18/06/2027",
        aseguradora_referencia="Aseguradora Propia",
    )
    assert resultado_minimo.aseguradora == "Aseguradora Propia"
    assert resultado_minimo.fuente == "Portal aseguradora"
    assert resultado_minimo.amparos[0].valor is None


def test_aplicar_verificacion_poliza_actualiza_garantia_y_quita_resaltado() -> None:
    garantia_previa = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        numero_poliza="",
        certificado="",
        amparos=(
            Amparo(
                nombre="Cumplimiento del contrato",
                desde=date(2026, 11, 18),
                hasta=date(2027, 6, 18),
                valor=Decimal("1031819"),
                resaltado_valor=EstadoResaltado.POR_CONFIRMAR,
            ),
            Amparo(
                nombre="Calidad y correcto funcionamiento de los bienes",
                desde=date(2026, 11, 18),
                hasta=date(2027, 6, 18),
                valor=Decimal("2063639"),
                resaltado_valor=EstadoResaltado.POR_CONFIRMAR,
            ),
        ),
    )
    resultado = parsear_resultado_portal_poliza(
        "No. Póliza: B-100087722\n"
        "No. Anexo: 0\n"
        "No. Certificado: 22340752\n"
        "Fecha de expedición: 19/11/2026\n"
        "Cumplimiento Desde 18/11/2026 Hasta 18/06/2027 $1.031.819\n"
        "Calidad y correcto funcionamiento de los bienes Desde 18/11/2026 Hasta 18/06/2027\n"
        "Responsabilidad civil extracontractual Desde 18/11/2026 Hasta 18/06/2027 $5.000.000\n",
        aseguradora_referencia="Seguros mundial",
    )
    actualizada = aplicar_verificacion_poliza(garantia_previa, resultado)
    assert actualizada.numero_poliza == "B-100087722"
    assert actualizada.anexo == "0"
    assert actualizada.certificado == "22340752"
    assert actualizada.estado_verificacion_web == "verificada_portal"
    assert actualizada.amparos[0].valor == Decimal("1031819")
    assert actualizada.amparos[0].resaltado_valor is EstadoResaltado.NINGUNO
    # El amparo sin monto nuevo conserva el resaltado previo; el nuevo amparo queda agregado.
    assert actualizada.amparos[1].resaltado_valor is EstadoResaltado.POR_CONFIRMAR
    assert len(actualizada.amparos) == 3

    sin_amparos_nuevos = aplicar_verificacion_poliza(
        garantia_previa,
        parsear_resultado_portal_poliza("No. Póliza: B-100087722", aseguradora_referencia="Seguros mundial"),
    )
    assert len(sin_amparos_nuevos.amparos) == 2

    rce = parsear_resultado_portal_poliza(
        "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL\n"
        "ASEGURADORA\tSEGUROS DEL ESTADO\n"
        "NRO. DE PÓLIZA\t18-40-101085052\n"
        "CERTIFICADO O ANEXO\t0\n"
        "FECHA EXPEDICIÓN\t19/06/2026\n"
        "FECHA APROBACIÓN\t19/06/2026\n"
        "Responsabilidad civil extracontractual\t19/06/2026\t18/12/2026\t$350.181.000\n"
    )
    assert rce.titulo == "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    assert rce.numero_poliza == "18-40-101085052"
    assert rce.certificado == "0"
    assert rce.fecha_expedicion == date(2026, 6, 19)
    assert rce.fecha_aprobacion == date(2026, 6, 19)
    assert rce.amparos[0].valor == Decimal("350181000")


def test_preparar_verificacion_incluye_contraste_secop_y_proveedor() -> None:
    garantia = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        numero_poliza="B-100087722",
        anexo="0",
    )
    secop_publicada = DatosPublicosSecop(
        consultado=True,
        garantias=(Garantia("Cumplimiento", numero_poliza="B-100087722"),),
        proveedor_publico=ProveedorSecop(
            nit="901498034",
            nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS",
            activo=True,
            direccion="CALLE 10 # 20 - 45",
            telefono="3164203401",
            municipio="Bucaramanga",
            departamento="Santander",
        ),
    )
    ficha_pub = preparar_verificacion_poliza(garantia, datos_secop=secop_publicada)
    assert "Publicada en gjp9-cutm" in ficha_pub.contraste_secop["estado_secop_garantias"]
    assert ficha_pub.contraste_secop["proveedor_activo"] == "Activo"
    assert ficha_pub.contraste_secop["proveedor_telefono"] == "3164203401"
    assert ficha_pub.contraste_secop["proveedor_ubicacion"] == "Bucaramanga, Santander"

    secop_rechazada = DatosPublicosSecop(
        consultado=True,
        garantias_rechazadas=(Garantia("Rechazada", numero_poliza="B-999"),),
        proveedor_publico=ProveedorSecop(activo=False),
    )
    ficha_rec = preparar_verificacion_poliza(garantia, datos_secop=secop_rechazada)
    assert "rechazada(s)" in ficha_rec.contraste_secop["estado_secop_garantias"]
    assert ficha_rec.contraste_secop["proveedor_activo"] == "Inactivo"
    assert "proveedor_nombre" not in ficha_rec.contraste_secop
    assert "proveedor_ubicacion" not in ficha_rec.contraste_secop

    secop_sin_estado = DatosPublicosSecop(
        consultado=True,
        proveedor_publico=ProveedorSecop(nit="901", activo=None),
    )
    ficha_sin_estado = preparar_verificacion_poliza(garantia, datos_secop=secop_sin_estado)
    assert "proveedor_activo" not in ficha_sin_estado.contraste_secop
    assert ficha_sin_estado.contraste_secop["proveedor_nit"] == "901"

    secop_vacio = DatosPublicosSecop(consultado=True)
    ficha_vacio = preparar_verificacion_poliza(garantia, datos_secop=secop_vacio)
    assert "Sin publicación" in ficha_vacio.contraste_secop["estado_secop_garantias"]

    assert preparar_verificacion_poliza(garantia, datos_secop=DatosPublicosSecop(consultado=False)).contraste_secop == {}


def test_contraste_secop_muestra_corte_rezagado_y_estado_aprobado_sin_fecha() -> None:
    garantia = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        numero_poliza="B-100087722",
        anexo="0",
        fecha_expedicion=date(2026, 11, 19),
        estado_secop_contrato="Aprobada",
        url_qr="https://productos.mundialseguros.com.co/qr/abc",
    )
    secop_rezagada = DatosPublicosSecop(
        consultado=True,
        consultas=(
            ConsultaExterna(
                fuente="SECOP II (datos abiertos)",
                dataset="gjp9-cutm",
                estado=EstadoConsulta.SIN_COINCIDENCIA,
                verdad_del_conjunto=datetime(2026, 10, 27, 4, 13),
            ),
        ),
    )
    ficha = preparar_verificacion_poliza(garantia, datos_secop=secop_rezagada)
    assert ficha.url_qr == "https://productos.mundialseguros.com.co/qr/abc"
    assert ficha.contraste_secop["corte_secop_garantias"] == "27/10/2026"
    assert "anterior a la póliza" in ficha.contraste_secop["estado_secop_garantias"]
    assert any("reporta la garantía en estado «Aprobada»" in adv for adv in ficha.advertencias)


def test_validar_extraccion_poliza_cubre_cruce_exacto_discrepancia_suma_y_sin_referencia() -> None:
    exigidas = (
        GarantiaExigida("Cumplimiento del contrato", porcentaje=Decimal("10")),
        GarantiaExigida("Calidad y correcto funcionamiento de los bienes", porcentaje=Decimal("20")),
        GarantiaExigida("Sin porcentaje", porcentaje=None),
    )

    # Origen no imagen ni sin valores no se altera.
    no_imagen = Garantia(titulo="G", origen_extraccion="texto_pdf", amparos=(Amparo("Cumplimiento", valor=Decimal("100")),))
    assert validar_extraccion_poliza(no_imagen) is no_imagen

    sin_valores = Garantia(titulo="G", origen_extraccion="ocr_local", amparos=(Amparo("Cumplimiento"),))
    assert validar_extraccion_poliza(sin_valores) is sin_valores

    # Cruce mixto: uno exacto y otro con error OCR (0->8).
    mixto = Garantia(
        titulo="G",
        origen_extraccion="ocr_local",
        amparos=(
            Amparo("Cumplimiento", valor=Decimal("1031819.30")),
            Amparo("Calidad de los elementos", valor=Decimal("2863638.60")),
            Amparo("Salarios y prestaciones sociales", valor=None),
        ),
    )
    validado_mixto = validar_extraccion_poliza(
        mixto,
        valor_contrato=Decimal("10318193"),
        garantias_exigidas=exigidas,
        total_declarado=Decimal("3095457.90"),
    )
    assert validado_mixto.amparos[0].resaltado_valor is EstadoResaltado.NINGUNO
    assert validado_mixto.amparos[1].resaltado_valor is EstadoResaltado.POR_CONFIRMAR
    assert validado_mixto.amparos[2].valor is None
    assert "Revisar en carátula" in validado_mixto.nota_validacion

    # Cruce exacto contra total_declarado cuando no hay porcentajes exigidos.
    solo_total = Garantia(
        titulo="G",
        origen_extraccion="ia_vision",
        amparos=(
            Amparo("Cumplimiento", valor=Decimal("1031819.30")),
            Amparo("Calidad", valor=Decimal("2063638.60")),
        ),
    )
    validado_total = validar_extraccion_poliza(
        solo_total, total_declarado=Decimal("3095457.90")
    )
    assert all(a.resaltado_valor is EstadoResaltado.NINGUNO for a in validado_total.amparos)
    assert "Cruce aritmético verificado" in validado_total.nota_validacion

    # Sin referencia aritmética (ni contrato ni total coincidente).
    sin_ref = validar_extraccion_poliza(solo_total, valor_contrato=Decimal("0"))
    assert all(a.resaltado_valor is EstadoResaltado.POR_CONFIRMAR for a in sin_ref.amparos)
    assert "sin cruce aritmético completo" in sin_ref.nota_validacion
