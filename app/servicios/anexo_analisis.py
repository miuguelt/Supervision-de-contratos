"""Anexo con el resultado del análisis del expediente.

Es el documento que acompaña al informe de supervisión: dice qué revisó la herramienta, qué
encontró, en qué norma se funda cada hallazgo y qué fuentes no respondieron. Se construye
desde cero, sin plantilla, porque no corresponde a un formato del sistema de calidad del
SENA: es un anexo de trabajo del supervisor.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from datetime import date

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from app.dominio.guias_hallazgos import (
    ETIQUETAS_ESTADO_GESTION,
    ETIQUETAS_TIPO_CORRECCION,
    EstadoGestionHallazgo,
    RegistroGestionHallazgo,
    clave_estable_hallazgo,
    guia_de_regla,
)
from app.dominio.historial_hallazgos import (
    AsientoGestionHallazgo,
    verificar_historial,
)

from app.dominio.modelos import (
    FRASE_MOTIVO_FALLO,
    AccionBitacora,
    AdvertenciaModificacion,
    AsientoBitacora,
    BitacoraModificaciones,
    Certeza,
    ConsultaExterna,
    EstadoAdvertencia,
    EstadoConsulta,
    Expediente,
    Hallazgo,
    Perspectiva,
    Severidad,
    nombre_modalidad,
)
from app.dominio.bitacora_modificaciones import resumen_integridad
from app.dominio.normalizacion import formatear_fecha, formatear_pesos
from app.dominio.tramite_modificacion import (
    NOMBRE_RESPONSABLE,
    PasoTramite,
    Responsable,
    TramiteModificacion,
)
from app.dominio.reglas.catalogo import CATALOGO, resumen, resumen_por_perspectiva

NOMBRE_PERSPECTIVA = {
    Perspectiva.LEGAL: "Perspectiva legal",
    Perspectiva.INGENIERIA: "Perspectiva de ingeniería",
    Perspectiva.PRECIOS: "Perspectiva de precios",
    Perspectiva.FINANCIERA: "Perspectiva financiera",
}

NOMBRE_SEVERIDAD = {
    Severidad.ALTA: "Alta",
    Severidad.MEDIA: "Media",
    Severidad.INFORMATIVA: "Informativa",
}

NOMBRE_ACCION: dict[AccionBitacora, str] = {
    AccionBitacora.ITEMS_CARGADOS: "Materiales cargados",
    AccionBitacora.SOPORTE_AGREGADO: "Soporte de la modificación",
    AccionBitacora.SOPORTE_ELIMINADO: "Soporte eliminado",
    AccionBitacora.DOCUMENTO_AGREGADO: "Documento del expediente",
    AccionBitacora.MODIFICACION_APLICADA: "Modificación aplicada al informe",
    AccionBitacora.ADVERTENCIA_RESUELTA: "Advertencia revisada",
}

NOMBRE_ESTADO_ADVERTENCIA: dict[EstadoAdvertencia, str] = {
    EstadoAdvertencia.VIGENTE: "sin resolver",
    EstadoAdvertencia.ATENDIDA: "atendida",
    EstadoAdvertencia.ACEPTADA: "aceptada con constancia",
}

NOMBRE_ESTADO_PASO: dict[bool | None, str] = {
    True: "acreditado en el expediente",
    False: "sin cumplir",
    None: "sin verificar",
}

ADVERTENCIA = (
    "Este anexo recoge el resultado de un análisis automatizado del expediente. Las reglas "
    "citan la norma colombiana aplicable y señalan la evidencia en el documento donde "
    "aparece. El resultado apoya la decisión del supervisor: no la reemplaza ni certifica "
    "por él, y los hallazgos marcados como no verificados requieren comprobación manual."
)


def generar_anexo(
    expediente: Expediente,
    hallazgos: tuple[Hallazgo, ...],
    ruta_salida: str,
    sintesis: str = "",
    fuentes_sin_respuesta: tuple[str, ...] = (),
    fecha_analisis: date | None = None,
    consultas: tuple[ConsultaExterna, ...] = (),
    bitacora: BitacoraModificaciones | None = None,
    tramite: TramiteModificacion | None = None,
    gestion_hallazgos: Mapping[str, RegistroGestionHallazgo] | None = None,
    historial_hallazgos: Sequence[AsientoGestionHallazgo] | None = None,
) -> str:
    """Escribe el anexo de análisis en formato Word y devuelve su ruta.

    ``bitacora`` es la memoria de la Sección 7. Cuando llega, el anexo imprime sus asientos
    con la huella de cada uno, las advertencias con la constancia del supervisor y el
    resultado de comprobar la cadena: es la parte verificable del trámite modificatorio.

    ``tramite`` es el correo que se remite a la Subdirección y los pasos de cada parte.
    Cuando llega, el anexo los imprime al final, de modo que el expediente conserve qué se
    pidió, con qué fundamento y qué quedaba pendiente al momento del análisis.
    """
    documento = docx.Document()
    _ajustar_estilo(documento)

    documento.add_heading("Anexo de análisis del expediente contractual", level=0)
    # Dos fechas distintas que antes se confundían en una: cuándo se analizó el expediente y
    # cuándo se generó este archivo. Importa porque el análisis se puede reimprimir meses
    # después y las consultas públicas que lo sustentan son las de la primera fecha.
    documento.add_paragraph(
        "Centro de Gestión Agroempresarial del Oriente — "
        f"Análisis del {formatear_fecha(fecha_analisis or date.today())}, "
        f"documento generado el {formatear_fecha(date.today())}"
    )

    _escribir_identificacion(documento, expediente)
    _escribir_resumen(documento, hallazgos, sintesis)
    _escribir_hallazgos(documento, hallazgos, gestion_hallazgos=gestion_hallazgos)
    if historial_hallazgos:
        _escribir_historial_hallazgos(documento, historial_hallazgos)
    _escribir_fuentes_consultadas(documento, consultas, fecha_analisis or date.today())
    if bitacora is not None and bitacora.asientos:
        _escribir_bitacora_modificaciones(documento, bitacora)
    if tramite is not None:
        _escribir_tramite_modificacion(documento, tramite)
    _escribir_alcance(documento, fuentes_sin_respuesta)

    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    documento.save(ruta_salida)
    return ruta_salida


def _escribir_bitacora_modificaciones(
    documento, bitacora: BitacoraModificaciones
) -> None:
    """Imprime la memoria de la Sección 7 con sus huellas y su comprobación."""
    documento.add_heading("Bitácora de la modificación contractual", level=1)
    documento.add_paragraph(
        "Cada asiento guarda la huella SHA-256 de su contenido y la del asiento anterior. "
        "Recalcular la cadena permite comprobar que el registro no cambió después de "
        "escribirse."
    )
    documento.add_paragraph(resumen_integridad(bitacora))

    tabla = documento.add_table(rows=1 + len(bitacora.asientos), cols=5)
    tabla.style = "Table Grid"
    encabezado = tabla.rows[0].cells
    for columna, titulo in enumerate(("Nro.", "Fecha", "Movimiento", "Detalle", "Huella")):
        encabezado[columna].text = titulo
        for parrafo in encabezado[columna].paragraphs:
            for trozo in parrafo.runs:
                trozo.bold = True
    for fila_nro, asiento in enumerate(bitacora.asientos, start=1):
        celdas = tabla.rows[fila_nro].cells
        celdas[0].text = str(asiento.secuencia)
        celdas[1].text = asiento.registrado.strftime("%d/%m/%Y %H:%M")
        celdas[2].text = NOMBRE_ACCION.get(asiento.accion, asiento.accion.value)
        celdas[3].text = _detalle_asiento(asiento)
        celdas[4].text = asiento.huella

    if bitacora.advertencias:
        documento.add_heading("Advertencias registradas", level=2)
        for advertencia in bitacora.advertencias:
            _escribir_advertencia(documento, advertencia)

    if bitacora.fuentes:
        documento.add_heading("Archivos que sustentan la modificación", level=2)
        for fuente in bitacora.fuentes:
            partes = [fuente.nombre]
            if fuente.hoja:
                partes.append(f"hoja {fuente.hoja}")
            partes.append(f"{fuente.items_aportados} ítems")
            partes.append(f"SHA-256 {fuente.sha256}")
            documento.add_paragraph(" · ".join(partes), style="List Bullet")


def _escribir_tramite_modificacion(documento, tramite: TramiteModificacion) -> None:
    """Imprime el correo remitido a la Subdirección y los pasos legales de cada parte."""
    documento.add_heading("Trámite de la modificación contractual", level=1)
    documento.add_paragraph(
        "El correo que aparece a continuación es el que el supervisor remite a la Subdirección "
        "del Centro para que autorice la modificación. Los pasos se derivan del tipo de "
        "modificación y de lo que el expediente acredita: los que quedan «sin verificar» no "
        "están incumplidos, sino que no se pueden comprobar desde los documentos cargados."
    )

    if tramite.correo.advertencia_previa:
        parrafo = documento.add_paragraph()
        aviso = parrafo.add_run(f"ADVERTENCIA DE CONTROL: {tramite.correo.advertencia_previa}")
        aviso.bold = True

    documento.add_heading("Correo para la Subdirección del Centro", level=2)
    for rotulo, valor in (
        ("Para", tramite.correo.destinatario),
        ("Copia", ", ".join(tramite.correo.copias)),
        ("Asunto", tramite.correo.asunto),
    ):
        parrafo = documento.add_paragraph()
        titulo = parrafo.add_run(f"{rotulo}: ")
        titulo.bold = True
        parrafo.add_run(valor)
    documento.add_paragraph(tramite.correo.saludo)
    for cuerpo in tramite.correo.parrafos:
        documento.add_paragraph(cuerpo)
    documento.add_paragraph("Anexos:")
    for anexo in tramite.correo.anexos:
        documento.add_paragraph(anexo, style="List Bullet")
    documento.add_paragraph(tramite.correo.cierre)
    for linea in tramite.correo.firma:
        documento.add_paragraph(linea)

    for responsable in (Responsable.CONTRATISTA, Responsable.SUPERVISOR, Responsable.SUBDIRECCION):
        pasos = tramite.pasos_de(responsable)
        if not pasos:
            continue
        documento.add_heading(f"Pasos a cargo de: {NOMBRE_RESPONSABLE[responsable]}", level=2)
        for paso in pasos:
            _escribir_paso_tramite(documento, paso)


def _escribir_paso_tramite(documento, paso: PasoTramite) -> None:
    """Un paso con su estado, su oportunidad y la norma que lo exige."""
    parrafo = documento.add_paragraph(style="List Number")
    titulo = parrafo.add_run(f"{NOMBRE_ESTADO_PASO[paso.cumplido]}: ")
    titulo.bold = True
    parrafo.add_run(paso.accion)
    parrafo.add_run(f" Oportunidad: {paso.oportunidad} Fundamento: {paso.fundamento}")


def _detalle_asiento(asiento: AsientoBitacora) -> str:
    """Resumen legible de lo que quedó registrado en un asiento."""
    partes = [asiento.resumen] if asiento.resumen else []
    if asiento.items:
        partes.append(f"{len(asiento.items)} ítems")
    if asiento.valor_modificacion is not None:
        partes.append(formatear_pesos(asiento.valor_modificacion))
    if asiento.fuentes:
        partes.append(f"{len(asiento.fuentes)} archivos")
    if asiento.advertencias:
        partes.append(f"{len(asiento.advertencias)} advertencias")
    return " · ".join(partes)


def _escribir_advertencia(documento, advertencia: AdvertenciaModificacion) -> None:
    """Una advertencia con su severidad, su estado y la constancia del supervisor."""
    parrafo = documento.add_paragraph(style="List Bullet")
    titulo = parrafo.add_run(
        f"{advertencia.codigo} · {NOMBRE_SEVERIDAD[advertencia.severidad]} · "
        f"{NOMBRE_ESTADO_ADVERTENCIA[advertencia.estado]}: "
    )
    titulo.bold = True
    parrafo.add_run(advertencia.mensaje)
    if advertencia.fuente:
        parrafo.add_run(f" Origen: {advertencia.fuente}.")
    if advertencia.nota_supervisor:
        parrafo.add_run(f" Constancia del supervisor: {advertencia.nota_supervisor}")


def _ajustar_estilo(documento) -> None:
    estilo = documento.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(11)
    estilo.paragraph_format.space_after = Pt(6)
    estilo.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def _escribir_identificacion(documento, expediente: Expediente) -> None:
    documento.add_heading("Identificación del proceso", level=1)
    filas = (
        ("Número del proceso", expediente.numero_proceso or "Sin identificar"),
        ("Objeto", expediente.objeto or "Sin identificar"),
        ("Modalidad", nombre_modalidad(expediente.modalidad)),
        ("Tipo de contrato", expediente.tipo_contrato or "Sin identificar"),
        ("Presupuesto oficial", formatear_pesos(expediente.presupuesto_oficial) or "Sin dato"),
        ("Valor adjudicado", formatear_pesos(expediente.valor_adjudicado) or "Sin dato"),
        ("Adjudicatario", expediente.adjudicatario or "Sin identificar"),
        ("Documentos analizados", str(len(expediente.documentos))),
        ("Ítems del estudio de mercado", str(len(expediente.items))),
    )
    tabla = documento.add_table(rows=0, cols=2)
    tabla.style = "Table Grid"
    for rotulo, valor in filas:
        celdas = tabla.add_row().cells
        celdas[0].text = rotulo
        celdas[1].text = valor


def _escribir_resumen(documento, hallazgos: tuple[Hallazgo, ...], sintesis: str) -> None:
    documento.add_heading("Resumen del análisis", level=1)
    por_severidad = resumen(hallazgos)
    por_perspectiva = resumen_por_perspectiva(hallazgos)

    documento.add_paragraph(
        f"Se aplicaron {len(CATALOGO)} reglas y se encontraron {len(hallazgos)} hallazgos: "
        f"{por_severidad['alta']} de severidad alta, {por_severidad['media']} de severidad "
        f"media y {por_severidad['informativa']} informativos."
    )
    documento.add_paragraph(
        "Por perspectiva: "
        + ", ".join(
            f"{NOMBRE_PERSPECTIVA[Perspectiva(clave)].lower()} {valor}"
            for clave, valor in por_perspectiva.items()
        )
        + "."
    )
    if sintesis:
        documento.add_heading("Síntesis del asistente", level=2)
        parrafo = documento.add_paragraph(sintesis)
        parrafo.add_run(
            " Esta síntesis proviene de un asistente automatizado y requiere revisión."
        ).italic = True


def _escribir_historial_hallazgos(
    documento, historial: Sequence[AsientoGestionHallazgo]
) -> None:
    """Imprime la cadena inmutable SHA-256 de cambios de estado sobre los hallazgos."""
    documento.add_heading("Historial auditable de gestión de hallazgos", level=1)
    valida, detalle = verificar_historial(historial)
    verif = documento.add_paragraph()
    verif.add_run("Integridad de la cadena SHA-256: ").bold = True
    verif.add_run(detalle if valida else f"ALERTA — {detalle}")
    for asiento in historial:
        linea = documento.add_paragraph()
        linea.add_run(f"Asiento #{asiento.numero} · {asiento.clave} · ").bold = True
        linea.add_run(
            f"{ETIQUETAS_ESTADO_GESTION[asiento.estado]}"
            + (f" — {asiento.nota}" if asiento.nota else "")
            + (f" [{asiento.actualizado_en}]" if asiento.actualizado_en else "")
            + (f" ({asiento.actualizado_por})" if asiento.actualizado_por else "")
            + f" · SHA-256: {asiento.huella[:12]}…"
        )


def _escribir_hallazgos(
    documento,
    hallazgos: tuple[Hallazgo, ...],
    gestion_hallazgos: Mapping[str, RegistroGestionHallazgo] | None = None,
) -> None:
    documento.add_heading("Hallazgos", level=1)
    if not hallazgos:
        documento.add_paragraph("El análisis no encontró hallazgos con las reglas aplicadas.")
        return

    gestion = gestion_hallazgos or {}
    for perspectiva in Perspectiva:
        del_grupo = [h for h in hallazgos if h.perspectiva is perspectiva]
        if not del_grupo:
            continue
        documento.add_heading(NOMBRE_PERSPECTIVA[perspectiva], level=2)
        for hallazgo in del_grupo:
            encabezado = documento.add_paragraph()
            encabezado.add_run(f"{hallazgo.regla} · {hallazgo.titulo}").bold = True
            encabezado.add_run(f" (severidad {NOMBRE_SEVERIDAD[hallazgo.severidad].lower()}")
            if hallazgo.certeza is Certeza.SIN_VERIFICAR:
                encabezado.add_run(", sin verificar")
            registro = gestion.get(clave_estable_hallazgo(hallazgo))
            if registro is not None and registro.estado is not EstadoGestionHallazgo.PENDIENTE:
                encabezado.add_run(f", {ETIQUETAS_ESTADO_GESTION[registro.estado].lower()}")
            encabezado.add_run(")")

            documento.add_paragraph(hallazgo.descripcion)
            if hallazgo.recomendacion:
                recomendacion = documento.add_paragraph()
                recomendacion.add_run("Qué hacer: ").bold = True
                recomendacion.add_run(hallazgo.recomendacion)
            guia = guia_de_regla(hallazgo.regla)
            donde = documento.add_paragraph()
            donde.add_run("Dónde se corrige: ").bold = True
            donde.add_run(f"{guia.donde} ({ETIQUETAS_TIPO_CORRECCION[guia.tipo]}).")
            necesita = documento.add_paragraph()
            necesita.add_run("Qué necesitas: ").bold = True
            necesita.add_run(guia.que_necesitas)
            pasos_titulo = documento.add_paragraph()
            pasos_titulo.add_run("Cómo corregirlo paso a paso:").bold = True
            for numero, paso in enumerate(guia.pasos, start=1):
                documento.add_paragraph(f"{numero}. {paso}")
            verificar_p = documento.add_paragraph()
            verificar_p.add_run("Cómo verificar: ").bold = True
            verificar_p.add_run(guia.como_verificar)
            if registro is not None and registro.estado is not EstadoGestionHallazgo.PENDIENTE:
                gestion_p = documento.add_paragraph()
                gestion_p.add_run(f"Gestión del supervisor ({ETIQUETAS_ESTADO_GESTION[registro.estado]}): ").bold = True
                detalle = registro.nota or "Sin nota adicional."
                fecha_txt = f" [{registro.actualizado_en}]" if registro.actualizado_en else ""
                gestion_p.add_run(f"{detalle}{fecha_txt}")
            for evidencia in hallazgo.evidencias:
                cita = documento.add_paragraph(
                    f"Evidencia: {evidencia.origen.citar()} — {evidencia.texto}"
                )
                cita.runs[0].italic = True
            if hallazgo.fundamento:
                fundamento = documento.add_paragraph(f"Fundamento: {hallazgo.fundamento}")
                fundamento.runs[0].italic = True


RESULTADO_CONSULTA = {
    EstadoConsulta.CONFIRMADO: "Confirmada",
    EstadoConsulta.REZAGADO: "Confirmada con datos rezagados",
    EstadoConsulta.SIN_COINCIDENCIA: "Sin registro para lo consultado",
    EstadoConsulta.SIN_RESPUESTA: "La fuente no respondió",
    EstadoConsulta.NO_CONSULTADO: "No se consultó",
}


def _escribir_fuentes_consultadas(
    documento, consultas: tuple[ConsultaExterna, ...], fecha_analisis: date
) -> None:
    """Enumera cada consulta pública con su resultado y la frescura del conjunto.

    Es la contraparte de «Alcance y límites»: allí se dice qué no se pudo verificar, y aquí
    qué sí, contra qué conjunto y de cuándo son esos datos. Sin esta sección, un acierto no
    dejaba rastro y el supervisor no tenía con qué sostener el dato ante un tercero.

    El texto crudo de cualquier error se queda fuera del documento a propósito: un mensaje
    de la librería de red no es redacción para una pieza que se archiva.
    """
    if not consultas:
        return

    documento.add_heading("Fuentes públicas consultadas", level=1)
    tabla = documento.add_table(rows=1, cols=5)
    tabla.style = "Table Grid"
    encabezado = tabla.rows[0].cells
    for columna, titulo in enumerate(
        ("Fuente", "Conjunto", "Momento de la consulta", "Resultado", "Frescura del conjunto")
    ):
        encabezado[columna].text = titulo

    for consulta in consultas:
        celdas = tabla.add_row().cells
        celdas[0].text = consulta.fuente
        celdas[1].text = consulta.dataset or "No aplica"
        celdas[2].text = (
            consulta.momento.strftime("%d/%m/%Y a las %H:%M")
            if consulta.momento is not None
            else "No se consultó"
        )
        celdas[3].text = _resultado_en_palabras(consulta)
        celdas[4].text = _frescura_en_palabras(consulta, fecha_analisis)

    if any(c.estado is EstadoConsulta.SIN_COINCIDENCIA for c in consultas):
        documento.add_paragraph(
            "Cuando una fuente responde sin registro para lo consultado, el resultado se "
            "anota tal cual: que no haya registro no prueba que el hecho no exista, así que "
            "el punto queda sin verificar y la comprobación en el portal oficial sigue "
            "siendo necesaria."
        )


def _resultado_en_palabras(consulta: ConsultaExterna) -> str:
    base = RESULTADO_CONSULTA[consulta.estado]
    if consulta.estado is EstadoConsulta.SIN_RESPUESTA and consulta.codigo_http is not None:
        return f"{base} (HTTP {consulta.codigo_http})"
    if consulta.estado is EstadoConsulta.NO_CONSULTADO:
        return f"{base}: {FRASE_MOTIVO_FALLO[consulta.motivo]}".rstrip(": ")
    if consulta.trajo_datos():
        return f"{base}, {_plural(consulta.filas, 'registro')}"
    return base


def _plural(cantidad: int, singular: str, plural: str = "") -> str:
    """Concuerda el número con el sustantivo: «1 registro», «4 registros»."""
    if cantidad == 1:
        return f"{cantidad} {singular}"
    return f"{cantidad} {plural or singular + 's'}"


def _frescura_en_palabras(consulta: ConsultaExterna, fecha_analisis: date) -> str:
    if consulta.verdad_del_conjunto is None:
        return "El conjunto no publica su fecha de corte"
    corte = formatear_fecha(consulta.verdad_del_conjunto.date())
    dias = consulta.rezago_dias(fecha_analisis)
    if dias:
        return f"Actualizado el {corte} ({_plural(dias, 'día')} de rezago)"
    return f"Actualizado el {corte}"


def _escribir_alcance(documento, fuentes_sin_respuesta: tuple[str, ...]) -> None:
    documento.add_heading("Alcance y límites de este análisis", level=1)
    documento.add_paragraph(ADVERTENCIA)
    if fuentes_sin_respuesta:
        documento.add_paragraph(
            "Las siguientes fuentes externas no respondieron, así que el contraste de "
            "precios no las incluye:"
        )
        for fuente in fuentes_sin_respuesta:
            documento.add_paragraph(fuente, style="List Bullet")
    documento.add_paragraph(
        "La verificación de antecedentes fiscales, disciplinarios, judiciales y de medidas "
        "correctivas no se consulta de forma automática y queda a cargo del supervisor."
    )
