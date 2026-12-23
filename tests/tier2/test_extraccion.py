"""Tier 2 — extracción de campos desde el expediente real.

Las aserciones son contra los valores verificados a mano en el expediente
MC-RS-CGAO-032-2026. Si la extracción se rompe, estas cifras lo dicen.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.adaptadores.clasificador import (
    clasificar,
    clasificar_por_contenido,
    clasificar_por_nombre,
    codigo_formato,
    requiere_tablas,
)
from app.dominio.modelos import GrupoObligacion, ModalidadSeleccion, Origen, TipoDocumento
from app.puertos.extraccion import DocumentoLeido, Tabla
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    leer_cotizacion,
    valor_tras_rotulo,
)

pytestmark = pytest.mark.tier2


# --------------------------------------------------------------------------------------
# Clasificación
# --------------------------------------------------------------------------------------


def test_los_documentos_clave_del_expediente_se_clasifican(documentos_muestra) -> None:
    tipos = {c.documento.nombre: c.tipo for c in documentos_muestra}
    assert len(tipos) >= 21
    for clave in (
        "10. CDP_8526.pdf",
        "3.2 E.M MC RS CGAO 032 2026.pdf",
        "3.E.P MC- RS -CGAO -032- 2026.pdf",
        "CO1_PCCNTR_10147763.pdf",
        "CO1_PCCNTR_10147763_En ejecución.pdf",
        "COMPROMISO_389026.pdf",
        "GCCON-F-083_Carta_de_Aceptación_de_la_Oferta MC RS CGAO 032 2026.pdf",
    ):
        assert tipos[clave] is not TipoDocumento.DESCONOCIDO


def test_los_tipos_clave_quedan_bien_identificados(documentos_muestra) -> None:
    por_tipo: dict[TipoDocumento, list[str]] = {}
    for clasificado in documentos_muestra:
        por_tipo.setdefault(clasificado.tipo, []).append(clasificado.documento.nombre)

    assert len(por_tipo[TipoDocumento.COTIZACION]) >= 2
    assert por_tipo[TipoDocumento.ESTUDIOS_PREVIOS][0].startswith("3.E.P")
    assert por_tipo[TipoDocumento.ESTUDIO_MERCADO][0].startswith("3.2 E.M")
    assert por_tipo[TipoDocumento.ANALISIS_SECTOR][0].startswith("8. A.S")
    assert por_tipo[TipoDocumento.MATRIZ_RIESGOS][0].startswith("9. M.R")
    assert por_tipo[TipoDocumento.CDP][0].startswith("10. CDP")
    assert len(por_tipo[TipoDocumento.CONTRATO]) >= 3
    assert any(n == "CO1_PCCNTR_10147763.pdf" for n in por_tipo[TipoDocumento.CONTRATO])
    assert any(
        n == "CO1_PCCNTR_10147763_En ejecución.pdf"
        for n in por_tipo[TipoDocumento.CONTRATO]
    )


def test_el_codigo_de_formato_manda_sobre_el_nombre() -> None:
    documento = DocumentoLeido(
        nombre="cualquier cosa.pdf", paginas=("GCCON-F-046 V.06 ESTUDIOS PREVIOS",)
    )
    tipo, codigo = clasificar(documento)
    assert tipo is TipoDocumento.ESTUDIOS_PREVIOS
    assert codigo == "GCCON-F-046"


def test_un_codigo_desconocido_no_decide_el_tipo() -> None:
    documento = DocumentoLeido(nombre="raro.pdf", paginas=("GCCON-F-999 algo",))
    tipo, codigo = clasificar(documento)
    assert tipo is TipoDocumento.DESCONOCIDO
    assert codigo == "GCCON-F-999"


def test_el_nombre_clasifica_cuando_no_hay_codigo() -> None:
    assert clasificar_por_nombre("3.2 E.M MC RS CGAO 032 2026.pdf") is TipoDocumento.ESTUDIO_MERCADO
    assert clasificar_por_nombre("10. CDP_8526.pdf") is TipoDocumento.CDP
    assert clasificar_por_nombre("algo sin pistas.pdf") is None


def test_el_contenido_clasifica_la_exportacion_del_secop() -> None:
    documento = DocumentoLeido(
        nombre="25_11_2026.pdf",
        paginas=(
            "INFORMACIÓN DEL PROCEDIMIENTO Número del proceso MC-RS-CGAO-032-2026 "
            "Cronograma Lista de respuesta de proveedores",
        ),
    )
    assert clasificar_por_contenido(documento) is TipoDocumento.EXPORTACION_SECOP


def test_sin_pistas_devuelve_desconocido() -> None:
    documento = DocumentoLeido(nombre="x.pdf", paginas=("texto sin relación",))
    assert clasificar_por_contenido(documento) is None
    assert codigo_formato(documento) is None
    assert clasificar(documento)[0] is TipoDocumento.DESCONOCIDO


def test_solo_se_piden_tablas_donde_hacen_falta() -> None:
    assert requiere_tablas(TipoDocumento.ESTUDIO_MERCADO) is True
    assert requiere_tablas(TipoDocumento.ESTUDIOS_PREVIOS) is False


# --------------------------------------------------------------------------------------
# Expediente
# --------------------------------------------------------------------------------------


def test_los_datos_del_proceso_salen_del_expediente_real(expediente_muestra) -> None:
    expediente, _ = expediente_muestra

    assert expediente.numero_proceso == "MC-RS-CGAO-032-2026"
    assert expediente.modalidad is ModalidadSeleccion.MINIMA_CUANTIA
    assert expediente.tipo_contrato == "Compraventa"
    assert expediente.presupuesto_oficial == Decimal("12139050")
    assert expediente.valor_adjudicado == Decimal("10318193")
    assert expediente.adjudicatario == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert expediente.nit_adjudicatario == "901498034-6"
    assert expediente.plazo_dias == 30
    assert expediente.identificador_secop == "CO1.PCCNTR.10147763"
    assert expediente.ofertas_recibidas == 0
    assert expediente.objeto.startswith("Contratar la compra de materiales de formación")


def test_los_veinticinco_items_del_estudio_de_mercado(expediente_muestra) -> None:
    expediente, _ = expediente_muestra

    assert len(expediente.items) == 25
    item = expediente.items[1]
    assert item.numero == 2
    assert item.valores == (Decimal("1150000"), Decimal("1950000"))
    assert item.promedio_declarado == Decimal("1150000")
    assert item.origen is not None and item.origen.pagina == 1

    total_por_fila = sum(
        i.promedio_declarado for i in expediente.items if i.promedio_declarado is not None
    )
    assert total_por_fila == expediente.presupuesto_oficial


def test_las_cotizaciones_quedan_fechadas(expediente_muestra) -> None:
    expediente, _ = expediente_muestra
    fechas = {
        cotizacion.proveedor: cotizacion.fecha
        for item in expediente.items
        for cotizacion in item.cotizaciones
    }
    assert all(fecha is not None for fecha in fechas.values())


def test_las_obligaciones_salen_de_los_estudios_previos(expediente_muestra) -> None:
    expediente, _ = expediente_muestra
    por_grupo: dict[GrupoObligacion, list[str]] = {}
    for obligacion in expediente.obligaciones:
        por_grupo.setdefault(obligacion.grupo, []).append(obligacion.texto)

    assert len(expediente.obligaciones) == 38
    assert len(por_grupo[GrupoObligacion.GENERAL]) == 17
    assert len(por_grupo[GrupoObligacion.ESPECIFICA]) == 14
    assert len(por_grupo[GrupoObligacion.SEGURIDAD_SALUD]) == 1
    assert len(por_grupo[GrupoObligacion.AMBIENTAL]) == 6
    assert all(obligacion.origen is not None for obligacion in expediente.obligaciones)

    # Sin duplicados entre general y específica ni arrastre de secciones posteriores o pies.
    textos = [obligacion.texto for obligacion in expediente.obligaciones]
    assert len(set(textos)) == 38
    for texto in textos:
        assert "2.8.2" not in texto
        assert "2.8.3" not in texto
        assert "2.8.4" not in texto
        assert "2.8.5" not in texto
        assert "OBLIGACIONES DEL SENA" not in texto.upper()
        assert "GCCON-F-046" not in texto
    assert por_grupo[GrupoObligacion.AMBIENTAL][-1].endswith("obligaciones ambientales.")

    # Cada obligación conserva la página exacta donde inicia en el PDF (no solo la del título de sección).
    generales = [o for o in expediente.obligaciones if o.grupo is GrupoObligacion.GENERAL]
    especificas = [o for o in expediente.obligaciones if o.grupo is GrupoObligacion.ESPECIFICA]
    sst = [o for o in expediente.obligaciones if o.grupo is GrupoObligacion.SEGURIDAD_SALUD]
    ambientales = [o for o in expediente.obligaciones if o.grupo is GrupoObligacion.AMBIENTAL]
    assert generales[0].origen.pagina == 11
    assert generales[-1].origen.pagina == 12
    assert especificas[0].origen.pagina == 12
    assert especificas[-1].origen.pagina == 13
    assert sst[0].origen.pagina == 13
    assert ambientales[0].origen.pagina == 14


def test_respaldo_extrae_obligaciones_del_contrato_o_invitacion_sin_estudios_previos() -> None:
    contrato = DocumentoLeido(
        nombre="minuta_contrato.pdf",
        paginas=(
            "CONTRATO NRO. CO1.PCCNTR.999000\n",
            "OBLIGACIONES DEL CONTRATISTA\n"
            "1) Suministrar los insumos requeridos en la sede del Centro.\n"
            "2) Entregar factura electrónica validada ante la DIAN.\n"
            "OBLIGACIONES DE LA ENTIDAD\n"
            "1) Efectuar el pago pactado.\n",
        ),
    )
    invitacion = DocumentoLeido(
        nombre="invitacion.pdf",
        paginas=(
            "OBLIGACIONES DEL CONTRATISTA\n"
            "1) Obligación de la invitación pública que no debe pisar la minuta.\n",
        ),
    )
    expediente, _ = construir_expediente(
        (
            DocumentoClasificado(invitacion, TipoDocumento.INVITACION_PUBLICA),
            DocumentoClasificado(contrato, TipoDocumento.CONTRATO),
        )
    )
    assert len(expediente.obligaciones) == 2
    assert all(o.origen is not None and o.origen.documento == "minuta_contrato.pdf" for o in expediente.obligaciones)
    assert [o.origen.pagina for o in expediente.obligaciones] == [2, 2]

    exp_ip, _ = construir_expediente(
        (DocumentoClasificado(invitacion, TipoDocumento.INVITACION_PUBLICA),)
    )
    assert len(exp_ip.obligaciones) == 1
    assert exp_ip.obligaciones[0].origen == Origen("invitacion.pdf", 1)


def test_corte_limpio_entre_secciones_de_obligaciones_y_pies_de_formato() -> None:
    from app.servicios.extraccion_campos import leer_estudios_previos

    paginas = (
        "2.8.1 OBLIGACIONES GENERALES DEL CONTRATISTA\n"
        "1) Cumplir con el objeto contractual pactado en el proceso.\n"
        "12\nGCCON-F-046 V.06\n"
        "2.8.2 Obligaciones específicas del contratista\n"
        "1) Entregar los bienes dentro del plazo acordado con el supervisor.\n"
        "13 GCCON-F-046 V.06\n",
        "2.8.3 Obligaciones de seguridad y salud en el trabajo\n"
        "Relación del personal con pago de seguridad social y certificados de afiliación.\n"
        "14\nGCCON-F-046 V.06\n"
        "2.8.4 Obligaciones ambientales del contratista\n"
        "1.Cumplir la normatividad ambiental vigente aplicable al objeto.\n"
        "2.Separar y disponer adecuadamente los residuos de las obligaciones ambientales.\n"
        "2.8.5 Obligaciones del SENA\n"
        "1) Pagar la contraprestación pactada al contratista.\n",
    )
    datos = leer_estudios_previos(
        DocumentoClasificado(
            DocumentoLeido(nombre="ep.pdf", paginas=paginas),
            TipoDocumento.ESTUDIOS_PREVIOS,
        )
    )
    obligaciones = datos["obligaciones"]
    assert [o.grupo for o in obligaciones] == [
        GrupoObligacion.GENERAL,
        GrupoObligacion.ESPECIFICA,
        GrupoObligacion.SEGURIDAD_SALUD,
        GrupoObligacion.AMBIENTAL,
        GrupoObligacion.AMBIENTAL,
    ]
    assert all("GCCON-F-046" not in o.texto for o in obligaciones)
    assert all("Obligaciones del SENA" not in o.texto for o in obligaciones)
    assert obligaciones[-1].texto.endswith("obligaciones ambientales.")


def test_corte_por_encabezados_en_mayusculas_sin_numeracion() -> None:
    from app.servicios.extraccion_campos import leer_estudios_previos

    pagina = (
        "OBLIGACIONES GENERALES DEL CONTRATISTA "
        "1) Cumplir el contrato con calidad y oportunidad establecidas. "
        "OBLIGACIONES ESPECÍFICAS "
        "1) Suministrar los elementos requeridos por la entidad. "
        "OBLIGACIONES DE SEGURIDAD Y SALUD EN EL TRABAJO "
        "Presentar planilla y afiliación de personal autorizado. "
        "OBLIGACIONES AMBIENTALES "
        "1) Gestionar residuos y empaques sin afectar el entorno. "
        "OBLIGACIONES DE LA ENTIDAD "
        "1) Ejercer la supervisión del contrato."
    )
    datos = leer_estudios_previos(
        DocumentoClasificado(
            DocumentoLeido(nombre="ep_sin_num.pdf", paginas=(pagina,)),
            TipoDocumento.ESTUDIOS_PREVIOS,
        )
    )
    obligaciones = datos["obligaciones"]
    assert [o.grupo for o in obligaciones] == [
        GrupoObligacion.GENERAL,
        GrupoObligacion.ESPECIFICA,
        GrupoObligacion.SEGURIDAD_SALUD,
        GrupoObligacion.AMBIENTAL,
    ]
    assert all("Ejercer la supervisión" not in o.texto for o in obligaciones)


def test_las_garantias_exigidas_son_las_dos_del_proceso(expediente_muestra) -> None:
    expediente, _ = expediente_muestra
    exigidas = {g.amparo: g.porcentaje for g in expediente.garantias_exigidas}

    assert exigidas == {
        "Cumplimiento del contrato": Decimal("10.00"),
        "Calidad y correcto funcionamiento de los bienes": Decimal("20.00"),
    }


def test_el_cronograma_queda_en_orden() -> None:
    from app.servicios.extraccion_campos import leer_exportacion_secop

    tablas = (
        Tabla(
            pagina=1,
            filas=(
                (
                    "Publicación de la invitación 10/11/2026 8:00:00 AM "
                    "Presentación de Ofertas 13/11/2026 5:00:00 PM "
                    "Apertura de sobres 13/11/2026 5:15:00 PM "
                    "Publicación del informe de evaluación de las Ofertas 14/11/2026 4:00:00 PM "
                    "Aceptación de ofertas 17/11/2026 6:00:00 PM",
                ),
            ),
        ),
    )
    datos = leer_exportacion_secop(
        DocumentoClasificado(
            DocumentoLeido(nombre="exportacion.pdf", paginas=("",), tablas=tablas),
            TipoDocumento.EXPORTACION_SECOP,
        )
    )
    fechas = [hito.fecha for hito in datos["cronograma"]]

    assert len(fechas) == 5
    assert fechas == sorted(fechas)


def test_el_certificado_de_disponibilidad_presupuestal(expediente_muestra) -> None:
    expediente, _ = expediente_muestra

    assert expediente.cdp is not None
    assert expediente.cdp.numero == "8526"
    assert expediente.cdp.valor_total == Decimal("17000000.00")
    assert expediente.cdp.saldo == Decimal("17000000.00")
    # La posición del catálogo del gasto; 36-02-00-068-954610 es la unidad ejecutora.
    assert expediente.cdp.rubro.startswith("C-3603-1300-20-20305C-3603025-02 ADQUIS. DE BYS")
    assert [(a.dependencia[:6], a.fuente, a.recurso) for a in expediente.cdp.afectaciones] == [
        ("954642", "Propios", "20"),
        ("954645", "Nación", "10"),
    ]


def test_el_proponente_evaluado_y_su_resultado() -> None:
    from app.servicios.extraccion_campos import leer_informe_evaluacion

    tabla = Tabla(
        pagina=1,
        filas=(
            ("PROPONENTE", "EVALUACION JURIDICA", "EVALUACION FINANCIERA", "EVALUACION TECNICA", "RESULTADO"),
            ("GRAN COMERCIALIZADORA DE SANTANDER SAS", "CUMPLE", "CUMPLE", "CUMPLE", "CUMPLE"),
        ),
    )
    datos = leer_informe_evaluacion(
        DocumentoClasificado(
            DocumentoLeido(
                nombre="evaluacion.pdf",
                paginas=("OBJETO: Contratar la compra. Proceso MC-RS-CGAO-032-2026.",),
                tablas=(tabla,),
            ),
            TipoDocumento.INFORME_EVALUACION,
        )
    )

    assert len(datos["proponentes"]) == 1
    assert datos["proponentes"][0].resultado == "CUMPLE"
    assert datos["proponentes"][0].evaluacion_juridica == "CUMPLE"
    assert datos["numero_proceso"] == "MC-RS-CGAO-032-2026"


def test_la_forma_de_pago_llega_completa_en_el_expediente_real(expediente_muestra) -> None:
    expediente, extras = expediente_muestra
    forma_pago = str(extras["forma_pago"])
    assert "pago único" in forma_pago
    assert "treinta (30) días hábiles" in forma_pago
    assert "artículo 616-1 y 617 del estatuto tributario" in forma_pago
    # Las obligaciones reales llegan limpias sin cortes de espaciado del PDF.
    texto_unido = " ".join(o.texto for o in expediente.obligaciones)
    for corte in ("calida d", "pena l", "v iolencia", "marc o", "autor idades", "satisfacció n"):
        assert corte not in texto_unido


def test_los_codigos_unspsc_del_proceso_salen_de_la_exportacion_secop() -> None:
    from app.servicios.extraccion_campos import leer_exportacion_secop

    tablas = (
        Tabla(
            pagina=1,
            filas=(
                (
                    "Número del proceso MC-RS-CGAO-032-2026 "
                    "Precio estimado total: 12.139.050 COP "
                    "Contratar la compra de materiales de formación del área de deportes Descripción: para apoyar programas del Centro Limitación nacional "
                    "Tipo de contrato Compraventa Datos generales "
                    "Duración del contrato: 30 ( Días ) "
                    "SENA Centro de Gestión Agroempresarial del Oriente Dirección de ejecución "
                    "Modalidad Mínima cuantía CO1.AWD.2740072 "
                    "Cumplimiento del contrato 10,00 18/11/2026 8:00:00 AM 18/06/2027 6:00:00 PM "
                    "49161504 - Balones de fútbol "
                    "49161600 - Equipos de deportes de cancha",
                ),
            ),
        ),
    )
    datos = leer_exportacion_secop(
        DocumentoClasificado(
            DocumentoLeido(nombre="exportacion.pdf", paginas=("",), tablas=tablas),
            TipoDocumento.EXPORTACION_SECOP,
        )
    )
    assert "49161504" in datos["unspsc"]
    assert "49161600" in datos["unspsc"]
    assert datos["identificador_secop"] == "CO1.AWD.2740072"
    assert datos["lugar_ejecucion"].startswith("SENA Centro de Gestión")
    assert datos["objeto"].startswith("Contratar la compra")
    assert datos["garantias_exigidas"][0].porcentaje == Decimal("10.00")

    tabla_otro_lugar = (
        Tabla(
            pagina=1,
            filas=(
                ("Lugar de ejecución: Bucaramanga, Santander Dirección de ejecución Calle 16",),
            ),
        ),
    )
    datos_otro = leer_exportacion_secop(
        DocumentoClasificado(
            DocumentoLeido(nombre="otro.pdf", paginas=("",), tablas=tabla_otro_lugar),
            TipoDocumento.EXPORTACION_SECOP,
        )
    )
    assert datos_otro["lugar_ejecucion"] == "Bucaramanga, Santander"


# --------------------------------------------------------------------------------------
# Utilidades de extracción
# --------------------------------------------------------------------------------------


def test_valor_tras_rotulo_salta_las_celdas_vacias() -> None:
    tablas = (Tabla(pagina=1, filas=(("Numero:", "", "8526"),)),)
    assert valor_tras_rotulo(tablas, "Numero:") == "8526"
    assert valor_tras_rotulo(tablas, "Inexistente") == ""


def test_una_cotizacion_sin_fecha_no_la_inventa() -> None:
    documento = DocumentoLeido(nombre="cotizacion.pdf", paginas=("Señores SENA, cordial saludo",))
    datos = leer_cotizacion(DocumentoClasificado(documento, TipoDocumento.COTIZACION))
    assert "fecha" not in datos


def test_una_cotizacion_con_fecha_en_letras_se_interpreta() -> None:
    documento = DocumentoLeido(
        nombre="cotizacion.pdf", paginas=("Bucaramanga Septiembre 02 de 2.026 Señores SENA",)
    )
    datos = leer_cotizacion(DocumentoClasificado(documento, TipoDocumento.COTIZACION))
    assert str(datos["fecha"]) == "2026-09-02"


def test_un_expediente_sin_documentos_no_falla() -> None:
    expediente, extras = construir_expediente(())
    assert expediente.documentos == ()
    assert extras["ofertas_recibidas"] == 0


def test_el_tipo_elegido_a_mano_queda_registrado() -> None:
    documento = DocumentoLeido(nombre="raro.pdf", paginas=("texto",))
    expediente, _ = construir_expediente(
        (
            DocumentoClasificado(
                documento, TipoDocumento.POLIZA, None, tipo_confirmado_por_usuario=True
            ),
        )
    )
    assert expediente.documentos[0].tipo_confirmado_por_usuario is True
    assert expediente.documentos[0].tipo is TipoDocumento.POLIZA


def test_el_contrato_clausulado_extrae_clasificacion_y_conserva_la_previa() -> None:
    from app.dominio.modelos import Clasificacion
    from app.servicios.extraccion_campos import leer_contrato_secop

    clausulado = DocumentoLeido(
        nombre="GCCON-F-021CLAUSULADO.pdf",
        paginas=(
            "GCCON-F-021 V.05 CONTRATO NRO. CO1.PCCNTR.10147763 "
            "CLASIFICACIÓN DE LA INFORMACIÓN Pública x Pública Clasificada Pública Reservada",
        ),
        tablas=(
            Tabla(
                pagina=1,
                filas=(
                    ("CLASIFICACIÓN DE LA INFORMACIÓN",),
                    ("Pública x", "Pública Clasificada", "Pública Reservada"),
                ),
            ),
        ),
    )
    datos = leer_contrato_secop(
        DocumentoClasificado(clausulado, TipoDocumento.CONTRATO, "GCCON-F-021")
    )
    assert datos["clasificacion"] is Clasificacion.PUBLICA
    assert datos["numero_contrato"] == "CO1.PCCNTR.10147763"

    carta_previa = DocumentoLeido(
        nombre="carta.pdf",
        paginas=(
            "GCCON-F-083 CARTA DE ACEPTACIÓN DE LA OFERTA "
            "CLASIFICACIÓN DE LA INFORMACIÓN Pública Pública Clasificada x Pública Reservada",
        ),
    )
    _, extras = construir_expediente(
        (
            DocumentoClasificado(carta_previa, TipoDocumento.CARTA_ACEPTACION, "GCCON-F-083"),
            DocumentoClasificado(clausulado, TipoDocumento.CONTRATO, "GCCON-F-021"),
        )
    )
    assert extras["clasificacion"] is Clasificacion.PUBLICA_CLASIFICADA


def test_el_contrato_en_ejecucion_extrae_proceso_modalidad_presupuesto_y_unspsc(
    documentos_muestra,
) -> None:
    from app.servicios.extraccion_campos import leer_contrato_secop

    contrato = next(
        c for c in documentos_muestra if c.documento.nombre == "CO1_PCCNTR_10147763_En ejecución.pdf"
    )
    datos = leer_contrato_secop(contrato)

    assert datos["numero_proceso"] == "MC-RS-CGAO-032-2026"
    assert datos["modalidad"] is ModalidadSeleccion.MINIMA_CUANTIA
    assert datos["presupuesto_oficial"] == Decimal("12139050.00")
    assert datos["unspsc"] == ("49161504",)
    assert datos["garantias_constituidas"][0].fecha_aprobacion is None


def test_unspsc_en_contrato_ignora_tablas_sin_encabezado_y_corta_en_documentos() -> None:
    from app.servicios.extraccion_campos import leer_contrato_secop

    tablas = (
        Tabla(
            pagina=3,
            filas=(
                ("Ref. Artículo", "Código UNSPSC", "Descripción"),
                ("1", "49161504", "Balones de fútbol 12.139.050,00"),
                ("Documentos del Proveedor", "", "12345678"),
            ),
        ),
    )
    documento = DocumentoLeido(
        nombre="CO1_PCCNTR_10147763_En ejecución.pdf",
        paginas=("CO1.PCCNTR.10147763",),
        tablas=tablas,
    )
    datos = leer_contrato_secop(DocumentoClasificado(documento, TipoDocumento.CONTRATO))
    assert datos["unspsc"] == ("49161504",)
