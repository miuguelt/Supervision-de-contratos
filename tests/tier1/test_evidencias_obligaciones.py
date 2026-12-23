"""Tier 1 — fusión de garantías y enriquecimiento de obligaciones con soportes reales."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.dominio.evidencias_obligaciones import (
    clave_amparo_canonica,
    enriquecer_obligaciones,
    fusionar_garantias,
)
from app.dominio.modelos import (
    Amparo,
    AporteSeguridadSocial,
    CertificadoAntecedente,
    DatosPublicosSecop,
    DocumentoExpediente,
    EstadoResaltado,
    Expediente,
    FacturaExpediente,
    Garantia,
    GrupoObligacion,
    ModificacionContrato,
    Obligacion,
    Origen,
    RegistroPresupuestal,
    SoporteEjecucion,
    TipoDocumento,
)

pytestmark = pytest.mark.tier1


def test_fusionar_garantias_enriquece_por_titulo_y_amparo_sin_duplicar() -> None:
    base = (
        Garantia(
            titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
            aseguradora="SEGUROS DEL ESTADO",
            amparos=(
                Amparo("Cumplimiento", date(2026, 6, 19), date(2027, 6, 18)),
                Amparo("Calidad del servicio"),
            ),
        ),
    )
    adicionales = (
        Garantia(
            titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
            aseguradora="SEGUROS DEL ESTADO",
            numero_poliza="18-44-101114888",
            certificado="0",
            fecha_expedicion=date(2026, 6, 19),
            amparos=(
                Amparo("Cumplimiento", valor=Decimal("11209000")),
                Amparo("Responsabilidad civil", date(2026, 6, 19), date(2026, 12, 18), Decimal("50000000")),
            ),
        ),
    )

    resultado = fusionar_garantias(base, adicionales, fecha_aprobacion_global=date(2026, 6, 20))

    assert len(resultado) == 1
    g = resultado[0]
    assert g.numero_poliza == "18-44-101114888"
    assert g.certificado == "0"
    assert g.fecha_expedicion == date(2026, 6, 19)
    assert g.fecha_aprobacion == date(2026, 6, 20)
    assert len(g.amparos) == 3
    assert g.amparos[0].valor == Decimal("11209000")
    assert g.amparos[0].desde == date(2026, 6, 19)


def test_fusionar_garantias_distingue_polizas_diferentes_y_une_por_poliza_o_aseguradora() -> None:
    poliza_1 = Garantia(
        titulo="Póliza A",
        aseguradora="Seguros del Estado",
        numero_poliza="18-44-001",
        fecha_aprobacion=date(2026, 6, 19),
        amparos=(Amparo("Cumplimiento"),),
    )
    poliza_2 = Garantia(
        titulo="Póliza B",
        aseguradora="Seguros del Estado",
        numero_poliza="18-44-002",
        amparos=(Amparo("Responsabilidad civil"),),
    )
    misma_por_poliza = Garantia(
        titulo="Otro nombre",
        aseguradora="Seguros del Estado",
        numero_poliza="18-44-001",
        certificado="2",
    )
    misma_por_amparo = Garantia(
        titulo="Garantía contractual",
        aseguradora="Seguros del Estado",
        amparos=(Amparo("Responsabilidad civil", valor=Decimal("1000000")),),
    )
    otra_aseguradora = Garantia(
        titulo="Garantía contractual",
        aseguradora="Seguros Bolívar",
        amparos=(Amparo("Salarios"),),
    )
    sin_amparos_misma_aseguradora = Garantia(
        titulo="Anexo",
        aseguradora="Seguros Bolívar",
        certificado="1",
    )

    resultado = fusionar_garantias(
        (poliza_1, poliza_2, otra_aseguradora),
        (misma_por_poliza, misma_por_amparo, sin_amparos_misma_aseguradora),
    )

    assert len(resultado) == 3
    assert resultado[0].certificado == "2"
    assert resultado[0].fecha_aprobacion == date(2026, 6, 19)
    assert resultado[1].amparos[0].valor == Decimal("1000000")
    assert resultado[2].certificado == "1"

    mundial = fusionar_garantias(
        (Garantia(titulo="GARANTÍA ÚNICA", aseguradora="Seguros mundial"),),
        (Garantia(titulo="GARANTÍA ÚNICA", aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS", numero_poliza="100087722"),),
    )
    assert len(mundial) == 1
    assert mundial[0].numero_poliza == "100087722"


def test_fusionar_garantias_prioriza_anexo_mas_reciente_de_la_misma_poliza() -> None:
    anexo_0 = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        certificado="22340752",
        anexo="0",
        fecha_expedicion=date(2026, 11, 19),
        fecha_aprobacion=date(2026, 11, 20),
        codigo_seguridad="COD0=",
        url_qr="https://mundial.example/0",
        amparos=(
            Amparo("Cumplimiento", date(2026, 11, 18), date(2027, 6, 18), Decimal("1031819.30")),
            Amparo("Calidad de los elementos", date(2026, 11, 18), date(2027, 6, 18), Decimal("2063638.60")),
        ),
    )
    anexo_1 = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        certificado="22345522",
        anexo="1",
        fecha_expedicion=date(2026, 12, 16),
        codigo_seguridad="COD1=",
        url_qr="https://mundial.example/1",
        amparos=(
            Amparo("Cumplimiento", date(2026, 11, 18), date(2027, 6, 18), Decimal("1547710.00")),
            Amparo("Calidad de los elementos", date(2026, 11, 18), date(2027, 6, 18), Decimal("3095420.00")),
        ),
    )

    resultado = fusionar_garantias((anexo_0,), (anexo_1,))
    assert len(resultado) == 1
    assert resultado[0].anexo == "1"
    assert resultado[0].certificado == "22345522"
    assert resultado[0].fecha_expedicion == date(2026, 12, 16)
    assert resultado[0].fecha_aprobacion == date(2026, 11, 20)
    assert resultado[0].codigo_seguridad == "COD1="
    assert resultado[0].url_qr == "https://mundial.example/1"
    assert resultado[0].amparos[0].valor == Decimal("1547710.00")
    assert resultado[0].amparos[1].valor == Decimal("3095420.00")

    # Orden inverso: el anexo 0 no pisa al anexo 1 ya guardado.
    inverso = fusionar_garantias((anexo_1,), (anexo_0,))
    assert inverso[0].anexo == "1"
    assert inverso[0].certificado == "22345522"
    assert inverso[0].amparos[0].valor == Decimal("1547710.00")

    # Anexo numérico mayor a 0 también actualiza una póliza sin anexo.
    sin_anexo = Garantia(
        titulo="GARANTÍA ÚNICA",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        certificado="22340752",
        anexo="",
    )
    desde_vacio = fusionar_garantias((sin_anexo,), (anexo_1,))
    assert desde_vacio[0].anexo == "1"
    assert desde_vacio[0].certificado == "22345522"

    # Mismo anexo: gana la fecha de expedición más reciente.
    anexo_1_posterior = Garantia(
        titulo="GARANTÍA ÚNICA",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        certificado="22345599",
        anexo="1",
        fecha_expedicion=date(2026, 12, 18),
    )
    por_fecha = fusionar_garantias((anexo_1,), (anexo_1_posterior,))
    assert por_fecha[0].certificado == "22345599"


def test_clave_amparo_canonica_y_fusion_de_sinonimos_y_origenes() -> None:
    assert clave_amparo_canonica("  ") == ""
    assert clave_amparo_canonica("Responsabilidad civil extracontractual") == "RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"
    assert clave_amparo_canonica("Pago de salarios y prestaciones sociales") == "SALARIOS Y PRESTACIONES SOCIALES"
    assert clave_amparo_canonica("Estabilidad y calidad de la obra") == "ESTABILIDAD Y CALIDAD DE LA OBRA"
    assert clave_amparo_canonica("Calidad del servicio") == "CALIDAD DEL SERVICIO"
    assert clave_amparo_canonica("Calidad de los elementos") == "CALIDAD DE LOS BIENES"
    assert clave_amparo_canonica("Buen manejo del anticipo") == "ANTICIPO"
    assert clave_amparo_canonica("Devolución del pago anticipado") == "PAGO ANTICIPADO"
    assert clave_amparo_canonica("Seriedad de la oferta") == "SERIEDAD DE LA OFERTA"
    assert clave_amparo_canonica("Cumplimiento del contrato") == "CUMPLIMIENTO"
    assert clave_amparo_canonica("Amparo especial ambiental") == "AMPARO ESPECIAL AMBIENTAL"

    desde_contrato = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="Seguros mundial",
        origen_extraccion="contrato_secop",
        estado_secop_contrato="Aprobada",
        amparos=(
            Amparo(
                "Cumplimiento del contrato",
                date(2026, 11, 18),
                date(2027, 6, 18),
                Decimal("1031819"),
                EstadoResaltado.POR_CONFIRMAR,
            ),
            Amparo(
                "Calidad y correcto funcionamiento de los bienes",
                date(2026, 11, 18),
                date(2027, 6, 18),
                Decimal("2063638.60"),
                EstadoResaltado.NINGUNO,
            ),
        ),
    )
    desde_ocr = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        origen_extraccion="ocr_local",
        url_qr="https://productos.mundialseguros.com.co/v/123",
        nota_validacion="Cruce verificado.",
        amparos=(
            Amparo("Cumplimiento", valor=Decimal("1031819.30"), resaltado_valor=EstadoResaltado.NINGUNO),
            Amparo("Calidad de los elementos", valor=Decimal("2863638.60"), resaltado_valor=EstadoResaltado.POR_CONFIRMAR),
        ),
    )
    # También verificamos que un origen menor (contrato_secop) no rebaje uno mayor (portal_web).
    desde_portal = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B-100087722",
        origen_extraccion="portal_web",
    )
    fusion = fusionar_garantias((desde_contrato,), (desde_ocr,))
    assert len(fusion) == 1
    assert len(fusion[0].amparos) == 2
    assert fusion[0].amparos[0].valor == Decimal("1031819.30")
    assert fusion[0].amparos[0].resaltado_valor is EstadoResaltado.NINGUNO
    # El valor NINGUNO confirmado no se deja pisar por un nuevo valor POR_CONFIRMAR.
    assert fusion[0].amparos[1].valor == Decimal("2063638.60")
    assert fusion[0].origen_extraccion == "ocr_local"
    assert fusion[0].estado_secop_contrato == "Aprobada"
    assert fusion[0].url_qr == "https://productos.mundialseguros.com.co/v/123"

    conserva_mayor = fusionar_garantias((desde_portal,), (desde_contrato,))
    assert conserva_mayor[0].origen_extraccion == "portal_web"

    # Fusión de nombre formal de aseguradora, código de seguridad íntegro, rango de amparo
    # válido y coincidencia de número de póliza con o sin guion.
    parcial = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="",
        numero_poliza="B-100087722",
        codigo_seguridad="2rE1qZPvo1TIQuuqunfg",
        amparos=(Amparo("Cumplimiento", date(2027, 6, 18), None),),
    )
    enriquecida = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="COMPAÑÍA MUNDIAL DE SEGUROS",
        numero_poliza="B100087722",
        codigo_seguridad="L2rE1qZPvO1TIQHuUqUnfg=",
        amparos=(Amparo("Cumplimiento", date(2026, 11, 18), date(2027, 6, 18)),),
    )
    sin_codigo = Garantia(
        titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
        aseguradora="",
        numero_poliza="B-100087722",
        codigo_seguridad="",
    )
    unida = fusionar_garantias((parcial,), (enriquecida, sin_codigo))
    assert len(unida) == 1
    assert unida[0].aseguradora == "COMPAÑÍA MUNDIAL DE SEGUROS"
    assert unida[0].codigo_seguridad == "L2rE1qZPvO1TIQHuUqUnfg="
    assert unida[0].amparos[0].desde == date(2026, 11, 18)
    assert unida[0].amparos[0].hasta == date(2027, 6, 18)
    assert fusionar_garantias((sin_codigo,), (parcial,))[0].codigo_seguridad == "2rE1qZPvo1TIQuuqunfg"


def test_enriquecer_obligaciones_respeta_existentes_y_deja_sin_soporte_vacias() -> None:
    obligaciones = (
        Obligacion(1, "Constituir póliza de cumplimiento", actividad="Ya diligenciada", evidencia="Manual"),
        Obligacion(2, "Mantener la reserva de la información del proceso"),
        Obligacion(3, "Constituir póliza de cumplimiento"),
        Obligacion(4, "Pagar aportes al sistema de seguridad social PILA"),
        Obligacion(5, "Radicar factura electrónica ante la supervisión"),
        Obligacion(6, "Acreditar antecedentes fiscales y disciplinarios"),
        Obligacion(7, "Contar con registro presupuestal del compromiso"),
        Obligacion(8, "Aportar certificación bancaria vigente"),
        Obligacion(9, "Entregar soportes SST de elementos de protección personal", grupo=GrupoObligacion.SEGURIDAD_SALUD),
        Obligacion(10, "Entregar el informe periódico de actividades y bienes"),
    )

    # Expediente sin soportes reales: únicamente respeta la ya diligenciada.
    sin_soportes = enriquecer_obligaciones(Expediente(), obligaciones)
    assert sin_soportes[0].actividad == "Ya diligenciada"
    for obligacion in sin_soportes[1:]:
        assert obligacion.actividad == ""
        assert obligacion.evidencia == ""


def test_enriquecer_obligaciones_cruza_todos_los_soportes_reales_con_archivo_y_sin_archivo() -> None:
    obligaciones = (
        Obligacion(1, "Constituir garantía única y póliza de cumplimiento"),
        Obligacion(2, "Efectuar pagos al sistema de seguridad social y PILA"),
        Obligacion(3, "Radicar factura electrónica validada por la DIAN"),
        Obligacion(4, "Verificar antecedentes fiscales y medidas correctivas"),
        Obligacion(5, "Contar con registro presupuestal CRP en SIIF"),
        Obligacion(6, "Indicar la cuenta bancaria mediante certificación bancaria"),
        Obligacion(7, "Presentar reporte de SST y gestión ambiental", grupo=GrupoObligacion.SIGA),
        Obligacion(8, "Entregar los bienes e informe de actividades del objeto"),
        Obligacion(9, "Obligación sin soporte verificable"),
    )

    expediente_con_archivos = Expediente(
        documentos=(
            DocumentoExpediente("poliza_1844.pdf", TipoDocumento.POLIZA, 2),
            DocumentoExpediente("pila_junio.pdf", TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, 1),
            DocumentoExpediente("rp_4512.pdf", TipoDocumento.REGISTRO_PRESUPUESTAL, 1),
            DocumentoExpediente("cert_banco.pdf", TipoDocumento.CERTIFICACION_BANCARIA, 1),
            DocumentoExpediente("informe_contratista.pdf", TipoDocumento.INFORME_CONTRATISTA, 3),
        ),
        garantias_constituidas=(
            Garantia(
                "Garantía única",
                numero_poliza="18-44-101",
                fecha_expedicion=date(2026, 6, 19),
                fecha_aprobacion=date(2026, 6, 20),
            ),
        ),
        aportes_seguridad_social=(
            AporteSeguridadSocial(
                periodo="Junio 2026",
                planilla="8642267119",
                fecha_pago=date(2026, 7, 23),
            ),
        ),
        facturas=(
            FacturaExpediente(
                numero="FE-2210",
                fecha=date(2026, 7, 30),
                valor=Decimal("57762500"),
                origen=Origen("factura_2210.xml"),
            ),
        ),
        antecedentes=(
            CertificadoAntecedente(
                tipo="fiscal",
                entidad="Contraloría",
                fecha=date(2026, 7, 29),
                origen=Origen("antecedentes.pdf", 1),
            ),
        ),
        registro_presupuestal=RegistroPresupuestal(
            numero="4512",
            fecha=date(2026, 6, 18),
            valor_actual=Decimal("112090000"),
        ),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA,
                numero="CB-01",
                fecha=date(2026, 6, 15),
                resumen="Cuenta de ahorros Bancolombia",
                origen=Origen("cert_banco.pdf"),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.INFORME_CONTRATISTA,
                numero="INF-01",
                fecha=date(2026, 7, 30),
                resumen="Ejecución del periodo",
                items_siga=("1. Reporte fotográfico y EPP.",),
                origen=Origen("informe_contratista.pdf"),
            ),
        ),
    )

    enriquecidas = enriquecer_obligaciones(expediente_con_archivos, obligaciones)
    assert "poliza_1844.pdf" in enriquecidas[0].evidencia
    assert "18-44-101" in enriquecidas[0].evidencia
    assert "pila_junio.pdf" in enriquecidas[1].evidencia
    assert "8642267119" in enriquecidas[1].evidencia
    assert "factura_2210.xml" in enriquecidas[2].evidencia
    assert "FE-2210" in enriquecidas[2].evidencia
    assert "antecedentes.pdf" in enriquecidas[3].evidencia
    assert "29/07/2026" in enriquecidas[3].evidencia
    assert "rp_4512.pdf" in enriquecidas[4].evidencia
    assert "4512" in enriquecidas[4].evidencia
    assert "cert_banco.pdf" in enriquecidas[5].evidencia
    assert "informe_contratista.pdf" in enriquecidas[6].evidencia
    assert "informe_contratista.pdf" in enriquecidas[7].evidencia
    assert enriquecidas[8].actividad == ""
    assert enriquecidas[8].evidencia == ""


def test_enriquecer_obligaciones_variantes_opcionales_y_sin_archivo() -> None:
    obligaciones = (
        Obligacion(1, "Póliza de cumplimiento"),
        Obligacion(2, "Planilla PILA seguridad social"),
        Obligacion(3, "Factura del periodo"),
        Obligacion(4, "Certificado de antecedentes"),
        Obligacion(5, "Registro presupuestal"),
        Obligacion(6, "Certificación bancaria"),
        Obligacion(7, "Soporte ambiental y residuos", grupo=GrupoObligacion.AMBIENTAL),
    )
    expediente_min = Expediente(
        garantias_constituidas=(
            Garantia("Única", numero_poliza="999", fecha_expedicion=date(2026, 6, 1)),
            Garantia("Única 2", numero_poliza="888", fecha_aprobacion=date(2026, 6, 2)),
        ),
        aportes_seguridad_social=(
            AporteSeguridadSocial(periodo="", planilla="777", fecha_pago=date(2026, 7, 1)),
            AporteSeguridadSocial(periodo="Julio", planilla="778", fecha_pago=None),
        ),
        facturas=(
            FacturaExpediente(numero="F-1", fecha=None, valor=Decimal("1000")),
            FacturaExpediente(numero="F-2", fecha=date(2026, 7, 2), valor=None),
        ),
        antecedentes=(CertificadoAntecedente(tipo="judicial", fecha=date(2026, 7, 3)),),
        registro_presupuestal=RegistroPresupuestal(numero="RP-1", fecha=None, valor_inicial=Decimal("1000")),
        soportes_ejecucion=(
            SoporteEjecucion(tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA, numero="123"),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 7, 4),
                resumen="Gestión ambiental de residuos",
            ),
        ),
    )

    resultado = enriquecer_obligaciones(expediente_min, obligaciones)
    assert "999" in resultado[0].evidencia
    assert "777" in resultado[1].evidencia
    assert "F-1" in resultado[2].evidencia
    assert "03/07/2026" in resultado[3].evidencia
    assert "RP-1" in resultado[4].evidencia
    assert "123" in resultado[5].evidencia
    assert "04/07/2026" in resultado[6].evidencia


def test_enriquecer_obligaciones_rp_vacio_o_sin_datos_y_modelos_nuevos() -> None:
    rp_sin_valores = Expediente(registro_presupuestal=RegistroPresupuestal(numero="RP-0"))
    obligaciones = (
        Obligacion(1, "Registro presupuestal"),
        Obligacion(2, "Certificación bancaria"),
        Obligacion(3, "Soporte SST", grupo=GrupoObligacion.SEGURIDAD_SALUD),
        Obligacion(4, "Entrega de bienes"),
    )
    resultado = enriquecer_obligaciones(rp_sin_valores, obligaciones)
    assert all(o.evidencia == "" for o in resultado)

    rp_solo_fecha = Expediente(
        registro_presupuestal=RegistroPresupuestal(numero="RP-2", fecha=date(2026, 6, 15))
    )
    res_rp = enriquecer_obligaciones(rp_solo_fecha, (Obligacion(1, "Registro presupuestal"),))
    assert "15/06/2026" in res_rp[0].evidencia

    # Verifica instanciación pura de los nuevos modelos del dominio
    mod = ModificacionContrato(numero="1", tipo="Prórroga", dias=15)
    secop = DatosPublicosSecop(id_contrato="CO1.PCCNTR.1", modificaciones=(mod,), consultado=True)
    assert secop.consultado is True
    assert secop.modificaciones[0].dias == 15


def test_enriquecer_obligacion_seguridad_salud_usa_sst_pila_o_ambos_sin_inventar() -> None:
    obligacion_sst_ingreso = Obligacion(
        1,
        "Relación del personal que ingresa a las instalaciones con su respectivo pago de "
        "seguridad social, certificados de afiliación a EPS, AFP y ARL.",
        grupo=GrupoObligacion.SEGURIDAD_SALUD,
    )
    obligacion_general_pila = Obligacion(
        2,
        "Cumplir cabalmente con sus obligaciones frente al Sistema de Seguridad Social "
        "Integral y parafiscales.",
        grupo=GrupoObligacion.GENERAL,
    )
    obligacion_sst_sistema = Obligacion(
        3,
        "Acreditar evaluación de estándares mínimos del SG-SST y licencia del responsable SST.",
        grupo=GrupoObligacion.SEGURIDAD_SALUD,
    )

    soporte_sst_precontractual_1 = SoporteEjecucion(
        tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
        numero="SST-01",
        fecha=date(2026, 7, 10),
        origen=Origen("SUBSANACION SST GG.pdf"),
    )
    soporte_sst_precontractual_2 = SoporteEjecucion(
        tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
        fecha=date(2026, 7, 11),
        origen=Origen("CERTIFICADO_20_HORAS_SST.pdf"),
    )
    soporte_sst_ingreso = SoporteEjecucion(
        tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
        fecha=date(2026, 7, 22),
        resumen="Listado de personal autorizado con afiliaciones EPS AFP ARL",
        origen=Origen("relacion_personal_afiliaciones.pdf"),
    )
    aporte_pila = AporteSeguridadSocial(
        periodo="Julio 2026",
        planilla="8642267119",
        fecha_pago=date(2026, 7, 23),
    )

    # 1) Soportes SST precontractuales (subsanación / 20 horas): NO acreditan ingreso de personal,
    #    pero SÍ acreditan obligaciones de evaluación SG-SST / licencia.
    solo_sst_pre = Expediente(
        soportes_ejecucion=(soporte_sst_precontractual_1, soporte_sst_precontractual_2)
    )
    res_pre = enriquecer_obligaciones(
        solo_sst_pre, (obligacion_sst_ingreso, obligacion_general_pila, obligacion_sst_sistema)
    )
    assert res_pre[0].actividad == ""
    assert res_pre[0].evidencia == ""
    assert res_pre[1].actividad == ""
    assert "SUBSANACION SST GG.pdf" in res_pre[2].evidencia
    assert "CERTIFICADO_20_HORAS_SST.pdf" in res_pre[2].evidencia

    # 2) Solo planilla PILA (sin soportes SST de ingreso): ambos usan PILA.
    solo_pila = Expediente(
        documentos=(DocumentoExpediente("pila_julio.pdf", TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, 1),),
        aportes_seguridad_social=(aporte_pila,),
    )
    res_pila = enriquecer_obligaciones(solo_pila, (obligacion_sst_ingreso, obligacion_general_pila))
    assert "8642267119" in res_pila[0].evidencia
    assert "pila_julio.pdf" in res_pila[0].evidencia
    assert "8642267119" in res_pila[1].evidencia

    # 3) PILA + soporte real de ingreso de personal: SEGURIDAD_SALUD combina ambos sin inventar.
    ambos = Expediente(
        documentos=(DocumentoExpediente("pila_julio.pdf", TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL, 1),),
        aportes_seguridad_social=(aporte_pila,),
        soportes_ejecucion=(soporte_sst_ingreso,),
    )
    res_ambos = enriquecer_obligaciones(ambos, (obligacion_sst_ingreso,))
    assert "8642267119" in res_ambos[0].evidencia
    assert "relacion_personal_afiliaciones.pdf" in res_ambos[0].evidencia
    assert "Seguridad Social Integral" in res_ambos[0].actividad
    assert "seguridad y salud en el trabajo" in res_ambos[0].actividad

    # 4) Sin PILA ni SST: ambos quedan vacíos.
    res_vacio = enriquecer_obligaciones(
        Expediente(), (obligacion_sst_ingreso, obligacion_general_pila)
    )
    assert res_vacio[0].evidencia == ""
    assert res_vacio[1].evidencia == ""


def test_enriquecer_obligaciones_detecta_exclusiones_explicitas_de_estudios_previos() -> None:
    # Casos reales de MC-RS-CGAO-032-2026 (obligaciones específicas 13 y 14)
    ep_origen = Origen("3.E.P MC- RS -CGAO -032- 2026.pdf", 13)
    excluidas = (
        Obligacion(
            13,
            "Teniendo en cuenta que el artículo 2.2.1.2.4.2.16. del Decreto 1860 de 2021, "
            "para el presente contrato, NO se exigirá dicha obligación, en tanto que puede "
            "tornarse de difícil cumplimiento por parte del contratista.",
            grupo=GrupoObligacion.ESPECIFICA,
            origen=ep_origen,
        ),
        Obligacion(
            14,
            "Las demás que se estimen de acuerdo con el objeto y ejecución del contrato. "
            "Como resultado de dicho análisis, para el presente proceso no se incluirá esta "
            "obligación, en atención a la naturaleza técnica del objeto contractual.",
            grupo=GrupoObligacion.ESPECIFICA,
            origen=ep_origen,
        ),
        Obligacion(
            15,
            "Esta obligación no es exigible en el periodo.",
            origen=None,
        ),
    )

    # Incluso con soporte de ejecución cargado, el numeral 14 no debe confundirse con ejecución.
    expediente_con_ep = Expediente(
        documentos=(DocumentoExpediente("3.E.P.pdf", TipoDocumento.ESTUDIOS_PREVIOS, 15),),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.ACTA_RECIBO,
                numero="ACTA-01",
                origen=Origen("acta.pdf"),
            ),
        ),
    )
    resultado = enriquecer_obligaciones(expediente_con_ep, excluidas)
    for obligacion in resultado[:2]:
        assert obligacion.actividad == "No aplica según estudios previos."
        assert "3.E.P MC- RS -CGAO -032- 2026.pdf, página 13" in obligacion.evidencia
    assert resultado[2].actividad == "No aplica según estudios previos."
    assert "3.E.P.pdf" in resultado[2].evidencia

    # Sin origen ni documento de estudios previos en el expediente: no inventa nombre de archivo.
    sin_archivo = enriquecer_obligaciones(Expediente(), (excluidas[2],))
    assert sin_archivo[0].actividad == "No aplica según estudios previos."
    assert sin_archivo[0].evidencia == "Exclusión expresa en estudios previos (del proceso)."

    # Control negativo: condicionales o prohibiciones vigentes no se marcan como no aplicables.
    vigentes = (
        Obligacion(
            9,
            "En el evento de no estar obligada al pago de aportes parafiscales, aportará "
            "certificación suscrita por el representante legal.",
        ),
        Obligacion(
            14,
            "No acceder a peticiones o amenazas de quienes actuando por fuera de la ley "
            "pretendan obligarlo a hacer u omitir algún acto.",
        ),
    )
    res_vigentes = enriquecer_obligaciones(Expediente(), vigentes)
    assert all(o.actividad == "" and o.evidencia == "" for o in res_vigentes)


def test_enriquecer_obligaciones_evita_falsos_positivos_de_garantia_comercial_y_cubre_variantes() -> None:
    obligaciones_garantia_comercial = (
        Obligacion(
            1,
            "Realizar la entrega completa de los elementos contratados, acompañada de los "
            "documentos, manuales, certificados de garantía o demás soportes de los bienes.",
            grupo=GrupoObligacion.ESPECIFICA,
        ),
        Obligacion(
            2,
            "Garantizar la calidad y funcionalidad de los bienes suministrados durante el "
            "término de garantía ofrecido o legalmente aplicable.",
            grupo=GrupoObligacion.ESPECIFICA,
        ),
        Obligacion(
            3,
            "Realizar el cambio o reposición de los bienes de conformidad con las "
            "condiciones contractuales y de garantía aplicables.",
            grupo=GrupoObligacion.ESPECIFICA,
        ),
        Obligacion(
            4,
            "Otorgar garantía técnica de los bienes sustituidos expedida por el fabricante.",
        ),
    )
    obligacion_poliza_y_comercial = Obligacion(
        5,
        "Constituir póliza de cumplimiento y entregar certificado de garantía técnica.",
    )
    obligacion_garantia_contractual = Obligacion(
        6,
        "Entregar dentro de los tres días hábiles siguientes la(s) garantía(s) exigida en los estudios previos.",
    )

    solo_poliza = Expediente(
        garantias_constituidas=(
            Garantia(
                "Garantía única",
                numero_poliza="100087722",
                fecha_expedicion=date(2026, 11, 10),
            ),
        ),
    )
    res_solo_poliza = enriquecer_obligaciones(
        solo_poliza,
        (*obligaciones_garantia_comercial, obligacion_poliza_y_comercial, obligacion_garantia_contractual),
    )
    # Las garantías comerciales de bienes NO deben cruzarse con la póliza contractual.
    for ob in res_solo_poliza[:4]:
        assert ob.actividad == ""
        assert ob.evidencia == ""
    assert "100087722" in res_solo_poliza[4].evidencia
    assert "100087722" in res_solo_poliza[5].evidencia

    # Variantes contractuales de factura/cuenta de cobro, bancaria, RP, salud/pensión y recibo a satisfacción.
    variantes = (
        Obligacion(1, "Presentar cuentas de cobro o documento equivalente según periodicidad."),
        Obligacion(2, "Aportar certificado bancario actualizado."),
        Obligacion(3, "Verificar los registros presupuestales del compromiso."),
        Obligacion(4, "Acreditar aportes en salud, pensión y riesgos laborales."),
        Obligacion(5, "Suscribir el recibo a satisfacción del contrato."),
    )
    exp_completo = Expediente(
        facturas=(FacturaExpediente(numero="CC-10", fecha=date(2026, 11, 15)),),
        aportes_seguridad_social=(
            AporteSeguridadSocial(periodo="2026-11", planilla="998877", fecha_pago=date(2026, 11, 14)),
        ),
        registro_presupuestal=RegistroPresupuestal(numero="389026", fecha=date(2026, 11, 5)),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.CERTIFICACION_BANCARIA,
                numero="CB-10",
                origen=Origen("cert_banco.pdf"),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.ACTA_RECIBO,
                numero="ACTA-10",
                origen=Origen("acta_recibo.pdf"),
            ),
        ),
    )
    res_variantes = enriquecer_obligaciones(
        exp_completo, (*obligaciones_garantia_comercial[:1], *variantes)
    )
    assert "acta_recibo.pdf" in res_variantes[0].evidencia
    assert "CC-10" in res_variantes[1].evidencia
    assert "cert_banco.pdf" in res_variantes[2].evidencia
    assert "389026" in res_variantes[3].evidencia
    assert "998877" in res_variantes[4].evidencia
    assert "acta_recibo.pdf" in res_variantes[5].evidencia


def test_enriquecer_obligaciones_reemplaza_borrador_por_evidencia_real() -> None:
    borrador_poliza = Obligacion(
        3,
        "Entregar, dentro de los tres (3) días hábiles siguientes, la garantía exigida.",
        actividad="Borrador sugerido",
        evidencia="Borrador evidencia",
        resaltado=EstadoResaltado.POR_CONFIRMAR,
    )
    borrador_sin_soporte = Obligacion(
        4,
        "Mantener los precios incluidos en su oferta.",
        actividad="Borrador precios",
        evidencia="Borrador oferta",
        resaltado=EstadoResaltado.POR_CONFIRMAR,
    )
    expediente = Expediente(
        garantias_constituidas=(
            Garantia("Garantía única", numero_poliza="100087722", fecha_expedicion=date(2026, 11, 10)),
        ),
    )
    resultado = enriquecer_obligaciones(expediente, (borrador_poliza, borrador_sin_soporte))
    assert "100087722" in resultado[0].evidencia
    assert resultado[0].resaltado is EstadoResaltado.NINGUNO
    assert resultado[1].actividad == "Borrador precios"
    assert resultado[1].resaltado is EstadoResaltado.POR_CONFIRMAR


def test_enriquecer_obligaciones_separa_sst_de_ambiental_deduplica_y_omite_ocr_crudo() -> None:
    obligaciones = (
        Obligacion(
            1,
            "Acreditar evaluación de estándares mínimos del SG-SST según Resolución 0312.",
            grupo=GrupoObligacion.SEGURIDAD_SALUD,
        ),
        Obligacion(
            2,
            "Recoger y disponer adecuadamente los empaques y residuos generados.",
            grupo=GrupoObligacion.AMBIENTAL,
        ),
        Obligacion(
            3,
            "Cumplir la normatividad ambiental vigente aplicable al objeto del contrato.",
            grupo=GrupoObligacion.AMBIENTAL,
        ),
        Obligacion(
            4,
            "Presentar los soportes ambientales del sistema integrado de gestión.",
            grupo=GrupoObligacion.SIGA,
        ),
    )
    expediente_solo_sst = Expediente(
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 4, 19),
                resumen="Calle 10 # 20-45 Bucaramanga Celular 316420341 texto OCR crudo",
                origen=Origen("SUBSANACION SST GG (1).pdf"),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 4, 19),
                resumen="Calle 10 # 20-45 Bucaramanga Celular 316420341 texto OCR crudo",
                origen=Origen("SUBSANACION SST GG.pdf"),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 4, 19),
                resumen="Otra copia más larga",
                origen=Origen("SUBSANACION SST GG (2).pdf"),
            ),
        ),
    )
    res_sst = enriquecer_obligaciones(expediente_solo_sst, obligaciones)
    # SST recibe solo el nombre limpio deduplicado y sin texto OCR crudo.
    assert "SUBSANACION SST GG.pdf" in res_sst[0].evidencia
    assert "(1)" not in res_sst[0].evidencia
    assert "(2)" not in res_sst[0].evidencia
    assert "Calle 10" not in res_sst[0].evidencia
    # Ambiental NO recibe certificados SST precontractuales.
    assert res_sst[1].actividad == ""
    assert res_sst[1].evidencia == ""

    # Certificación genérica de normatividad ambiental: respalda la obligación normativa (#3) y SIGA (#4),
    # pero NO la obligación física de empaques y residuos (#2).
    expediente_amb_normativo = Expediente(
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 11, 20),
                resumen="Declaración de cumplimiento de la normatividad ambiental vigente",
                origen=Origen("CERTIFICACIÓN DE CUMPLIMIENTO DE LA NORMATIVIDAD AMBIENTAL.pdf"),
            ),
        ),
    )
    res_amb_norm = enriquecer_obligaciones(expediente_amb_normativo, obligaciones)
    assert res_amb_norm[0].actividad == ""
    assert res_amb_norm[1].actividad == ""
    assert "NORMATIVIDAD AMBIENTAL" in res_amb_norm[2].evidencia
    assert "NORMATIVIDAD AMBIENTAL" in res_amb_norm[3].evidencia

    # Cuando sí existe un soporte ambiental operativo específico (residuos/empaques), respalda #2.
    expediente_ambiental = Expediente(
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 11, 26),
                resumen="Certificado de disposición final de residuos y empaques",
                origen=Origen("certificado_gestion_ambiental.pdf"),
            ),
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2026, 11, 26),
                resumen="Certificado ambiental sin archivo",
            ),
        ),
    )
    res_amb = enriquecer_obligaciones(expediente_ambiental, obligaciones[:2])
    assert res_amb[0].actividad == ""
    assert "certificado_gestion_ambiental.pdf" in res_amb[1].evidencia
    assert "disposición final" not in res_amb[1].evidencia


def test_enriquecer_obligaciones_no_cruza_pesv_con_sst_de_personal_y_respeta_excluidas() -> None:
    obligaciones = (
        Obligacion(
            1,
            "Relación del personal que ingresa a las instalaciones con afiliación ARL.",
            grupo=GrupoObligacion.SEGURIDAD_SALUD,
        ),
        Obligacion(
            2,
            "Cumplir con el Plan Estratégico de Seguridad Vial para transporte de bienes.",
            grupo=GrupoObligacion.SEGURIDAD_SALUD,
        ),
        Obligacion(
            3,
            "Presentar soportes de seguridad y salud en el trabajo y seguridad vial.",
            grupo=GrupoObligacion.SIGA,
        ),
        Obligacion(
            4,
            "Entregar póliza de cumplimiento.",
            incluida=False,
        ),
    )
    expediente = Expediente(
        garantias_constituidas=(
            Garantia("Única", numero_poliza="100087722", fecha_expedicion=date(2026, 11, 10)),
        ),
        soportes_ejecucion=(
            SoporteEjecucion(
                tipo_documento=TipoDocumento.SOPORTE_SST_AMBIENTAL,
                fecha=date(2022, 7, 12),
                resumen="Certificación de implementación del Plan Estratégico de Seguridad Vial",
                origen=Origen("CERTIFICACIÓN DE IMPLEMENTACIÓN DEL PLAN ESTRATÉGICO DE SEGURIDAD VIAL.pdf"),
            ),
        ),
    )

    resultado = enriquecer_obligaciones(expediente, obligaciones)
    assert resultado[0].actividad == ""
    assert resultado[0].evidencia == ""
    assert "PLAN ESTRATÉGICO DE SEGURIDAD VIAL" in resultado[1].evidencia
    assert "PLAN ESTRATÉGICO DE SEGURIDAD VIAL" in resultado[2].evidencia
    assert resultado[3].incluida is False
    assert resultado[3].actividad == ""


