"""Clasificador y redactor semántico determinista de obligaciones contractuales.

Es dominio puro: no lee archivos ni consulta red. Analiza el contenido de cada obligación y
el contexto real del expediente (objeto, tipo de contrato, lugar, aseguradora) para redactar
una actividad y un producto o evidencia esperados acordes a esa obligación concreta, siempre
en español de Colombia y sin inventar números, fechas ni archivos inexistentes.
"""

from __future__ import annotations

import re

from app.dominio.evidencias_obligaciones import _es_obligacion_garantia
from app.dominio.modelos import Expediente, GrupoObligacion, Obligacion
from app.dominio.normalizacion import clave_rotulo

_RE_FUERZA_MAYOR = re.compile(r"\b(?:FUERZA MAYOR|CASO FORTUITO)\b")
_RE_EVENTUAL_OTRO = re.compile(
    r"\b(?:RECLAMACION|AMENAZAS?|EMERGENCIA|IRREGULARIDAD|INDEMNE|PETICIONES O AMENAZAS)\b"
)
_RE_FACTURA = re.compile(
    r"\b(?:FACTUR\w*|CUENTAS? DE COBRO|DOCUMENTOS? EQUIVALENTES?|TRAMITE DE PAGO)\b"
)
_RE_ANTECEDENTES = re.compile(
    r"\b(?:ANTECEDENTES?|RESPONSABLES FISCALES|MEDIDAS CORRECTIVAS|INHABILIDAD\w*)\b"
)
_RE_CUENTA_BANCARIA = re.compile(
    r"\b(?:CUENTA BANCARIA|CERTIFICACION BANCARIA|CERTIFICADO BANCARIO)\b"
)
_RE_SST_INGRESO = re.compile(
    r"\b(?:PERSONAL QUE INGRESA|AFILIACION\w*\s+A\s+EPS|CERTIFICADOS? DE AFILIACION)\b"
)
_RE_SEGURIDAD_SOCIAL = re.compile(
    r"\b(?:SEGURIDAD SOCIAL|PILA|PARAFISCAL(?:ES)?|CARGA SALARIAL)\b"
)
_RE_PRECIOS = re.compile(r"\b(?:MANTENER\b.*\bPRECIOS?|PRECIOS? INCLUIDOS|PRECIOS? OFERTADOS)\b")
_RE_SOBREEJECUCION = re.compile(r"\b(?:SOBRE\s*EJECUCION|CONTROLAR LA EJECUCION)\b")
_RE_AMB_RESIDUOS = re.compile(
    r"\b(?:RECOGER|SEPARAR|DISPONER|DISPOSICION|APROVECHABLES)\b.*\b(?:RESIDUOS?|EMPAQUES?)\b"
    r"|\b(?:RESIDUOS?)\b.*\b(?:SEPARAR|DISPONER|GESTIONAR|RECOGER)\b"
)
_RE_AMB_EMPAQUES = re.compile(r"\b(?:EMPAQUES?|EMBALAJES?|REUTILIZACION|RECICLAJE)\b")
_RE_AMB_TRANSPORTE = re.compile(r"\b(?:DERRAMES?|CONTAMINACION|IMPACTOS AMBIENTALES|TRANSPORTE)\b")
_RE_VBG = re.compile(r"\b(?:VIOLENCIAS?|ACOSO SEXUAL|PROTOCOLO SENA)\b")
_RE_CONFIDENCIALIDAD = re.compile(r"\b(?:CONFIDENCIALIDAD|RESERVA DE LA INFORMACION|DIVULGACION)\b")
_RE_BUENA_FE = re.compile(r"\b(?:BUENA FE|LEALTAD|EVITANDO DILACIONES)\b")
_RE_RESTITUIR = re.compile(r"\b(?:RESTITUIR|COLOCADO A SU DISPOSICION)\b")
_RE_REPOSICION = re.compile(r"\b(?:CAMBIO O REPOSICION|SIN COSTO ADICIONAL|REPOSICION)\b")
_RE_GARANTIA_TECNICA = re.compile(
    r"\b(?:TERMINO DE GARANTIA|GARANTIA TECNICA|GARANTIA DE FABRICA|"
    r"GARANTIA DEL FABRICANTE|DEFECTOS DE FABRICACION)\b"
)
_RE_SUSTITUCIONES = re.compile(r"\b(?:SUSTITUCIONES|SIN PREVIA AUTORIZACION|REFERENCIAS)\b")
_RE_NUEVOS_ORIGINALES = re.compile(
    r"\b(?:NUEVOS|ORIGINALES|OPTIMAS CONDICIONES|LIBRES DE DEFECTOS)\b"
)
_RE_APTITUD_USO = re.compile(r"\b(?:APTOS PARA EL USO|USO PREVISTO|DESTINADOS)\b")
_RE_ENTREGA_COMPLETA_MANUALES = re.compile(
    r"\b(?:ENTREGA COMPLETA|MANUALES|CERTIFICADOS? DE GARANTIA)\b"
)
_RE_ENTREGA_LUGAR_PLAZO = re.compile(
    r"\b(?:LUGAR O LUGARES|DENTRO DEL PLAZO|TIEMPO OPORTUNO)\b"
)
_RE_COORDINAR_ENTREGA = re.compile(
    r"\b(?:COORDINAR CON EL SUPERVISOR|FACILITAR SU RECEPCION|RECEPCION, VERIFICACION)\b"
)
_RE_REQUERIMIENTOS = re.compile(
    r"\b(?:REQUERIMIENTOS?|OBSERVACIONES|ACLARACION|ACATAR LAS INSTRUCCIONES)\b"
)
_RE_ESPECIFICACIONES_OFERTA = re.compile(r"\b(?:ESPECIFICACIONES TECNICAS|PRESENTADAS EN LA OFERTA)\b")
_RE_SUMINISTRO_OBJETO = re.compile(
    r"\b(?:SUMINISTRAR|EJECUTAR EL OBJETO|ENTREGAR LOS|PROVEER EL SERVICIO|MANTENIMIENTO)\b"
)
_RE_NATURALEZA_BIENES = re.compile(
    r"\b(?:COMPRAVENTA|SUMINISTRO|COMPRA|ADQUISICION|BIENES|MATERIALES|ELEMENTOS|IMPLEMENTOS)\b"
)
_RE_NATURALEZA_MANTENIMIENTO = re.compile(r"\b(?:MANTENIMIENTO|REPARACION|OBRA|ADEQUACION)\b")


def _naturaleza_contrato(expediente: Expediente) -> str:
    contexto = clave_rotulo(f"{expediente.tipo_contrato} {expediente.objeto}")
    if _RE_NATURALEZA_MANTENIMIENTO.search(contexto):
        return "mantenimiento"
    if _RE_NATURALEZA_BIENES.search(contexto):
        return "bienes"
    return "servicios"


def redactar_borrador_obligacion(
    expediente: Expediente, obligacion: Obligacion
) -> tuple[str, str]:
    """Redacta actividad y producto/evidencia esperados acordes a cada obligación.

    Devuelve ``(actividad, evidencia)`` en español de Colombia para confirmación del supervisor.
    """
    clave = clave_rotulo(obligacion.texto)
    naturaleza = _naturaleza_contrato(expediente)
    lugar = expediente.lugar_ejecucion.strip()

    if _RE_FUERZA_MAYOR.search(clave):
        return (
            "No se han presentado eventos de fuerza mayor o caso fortuito en el periodo.",
            "N/A — sin novedades reportadas por el supervisor.",
        )
    if _RE_EVENTUAL_OTRO.search(clave):
        return (
            "No se ha presentado en el periodo.",
            "N/A — sin novedades reportadas por el supervisor.",
        )
    if _es_obligacion_garantia(clave):
        aseguradoras = [
            g.aseguradora.strip()
            for g in expediente.garantias_constituidas
            if g.aseguradora.strip()
        ]
        if aseguradoras:
            return (
                f"El contratista constituyó la garantía exigida con {aseguradoras[0]} (pendiente confirmar número de póliza y aprobación).",
                f"Carátula de póliza de {aseguradoras[0]} y constancia de aprobación en el Ítem 2 del SECOP II (por confirmar).",
            )
        return (
            "Pendiente verificar la constitución y aprobación de las garantías exigidas en el contrato (por confirmar).",
            "Carátula de póliza y aprobación electrónica en el Ítem 2 del SECOP II (por confirmar).",
        )
    if _RE_FACTURA.search(clave):
        return (
            "Pendiente radicación y verificación de la factura electrónica o paquete documental para el trámite de pago (por confirmar).",
            "Factura electrónica validada por la DIAN (PDF/XML) y soportes de pago en el Ítem 7 del SECOP II (por confirmar).",
        )
    if _RE_ANTECEDENTES.search(clave):
        return (
            "Pendiente anexar y verificar las constancias vigentes de antecedentes fiscales, penales, disciplinarios y RNMC del contratista (por confirmar).",
            "Certificados vigentes de Contraloría, Procuraduría, Policía Nacional y RNMC anexos al informe (por confirmar).",
        )
    if _RE_CUENTA_BANCARIA.search(clave):
        return (
            "El contratista aportó la certificación de cuenta bancaria para el trámite de pago (por confirmar).",
            "Certificación bancaria vigente expedida por la entidad financiera en el Ítem 4 del SECOP II (por confirmar).",
        )
    if obligacion.grupo is GrupoObligacion.SEGURIDAD_SALUD or _RE_SST_INGRESO.search(clave):
        return (
            "Pendiente verificar la relación del personal autorizado que ingresa a las instalaciones con pago de seguridad social y afiliación vigente a EPS, AFP y ARL (por confirmar).",
            "Listado de personal autorizado, certificados de afiliación a EPS, AFP y ARL y planilla PILA vigente (por confirmar).",
        )
    if _RE_SEGURIDAD_SOCIAL.search(clave):
        return (
            "Pendiente acreditar el pago de aportes al Sistema de Seguridad Social Integral y parafiscales del periodo (por confirmar).",
            "Planilla PILA pagada o certificación suscrita por representante legal o revisor fiscal (por confirmar).",
        )
    if _RE_PRECIOS.search(clave):
        return (
            "Los precios facturados y ejecutados corresponden a los incluidos en la oferta adjudicada, sin incrementos (por confirmar).",
            "Oferta económica adjudicada y verificación contra factura del periodo en SECOP II (por confirmar).",
        )
    if _RE_SOBREEJECUCION.search(clave):
        return (
            "Se realizó seguimiento al saldo y avance financiero del contrato, evitando sobre-ejecución del valor y plazo pactados (por confirmar).",
            "Tabla de avance financiero del informe y control presupuestal en SECOP II (por confirmar).",
        )
    if obligacion.grupo is GrupoObligacion.AMBIENTAL:
        if _RE_AMB_RESIDUOS.search(clave):
            return (
                "El contratista recogió, separó y dispuso adecuadamente los residuos, empaques y embalajes generados durante la entrega conforme a los puntos del Centro (por confirmar).",
                "Registro fotográfico o constancia de entrega y gestión de residuos en las instalaciones del Centro (por confirmar).",
            )
        if _RE_AMB_EMPAQUES.search(clave):
            return (
                "La entrega de los elementos se realizó utilizando empaques y embalajes reutilizables o aprovechables, evitando generación innecesaria de residuos (por confirmar).",
                "Registro fotográfico de empaques en recepción y acta de recibo a satisfacción (por confirmar).",
            )
        if _RE_AMB_TRANSPORTE.search(clave):
            return (
                "Durante el transporte y entrega de los elementos se adoptaron medidas preventivas sin reporte de derrames ni afectaciones ambientales (por confirmar).",
                "Seguimiento de recepción en sitio y acta de recibo a satisfacción sin novedades ambientales (por confirmar).",
            )
        return (
            "El contratista dio cumplimiento a la normatividad y lineamientos ambientales vigentes aplicables al objeto del contrato (por confirmar).",
            "Certificación de cumplimiento de normatividad ambiental y seguimiento de supervisión del periodo (por confirmar).",
        )
    if _RE_VBG.search(clave):
        return (
            "El contratista conoce y acata el protocolo SENA de prevención de violencias basadas en género y acoso durante la ejecución contractual, sin novedades reportadas (por confirmar).",
            "Seguimiento de supervisión sin reportes ni quejas durante el periodo en SECOP II (por confirmar).",
        )
    if _RE_CONFIDENCIALIDAD.search(clave):
        return (
            "El contratista mantuvo la reserva y confidencialidad de la información institucional conocida en desarrollo del contrato (por confirmar).",
            "Seguimiento de supervisión sin novedades de divulgación indebida (por confirmar).",
        )
    if _RE_BUENA_FE.search(clave):
        return (
            "El contratista obró con lealtad y buena fe durante el periodo supervisado, sin dilaciones injustificadas (por confirmar).",
            "Seguimiento de supervisión y comunicaciones del contrato en SECOP II (por confirmar).",
        )
    if _RE_RESTITUIR.search(clave):
        return (
            "No se entregaron bienes institucionales a cargo del contratista durante el periodo o queda pendiente verificar su restitución al cierre (por confirmar).",
            "N/A — sin bienes del SENA asignados / acta de inventario y restitución al cierre, si aplica (por confirmar).",
        )
    if _RE_REPOSICION.search(clave):
        return (
            "No se requirieron cambios por defectos o el contratista atendió la reposición sin costo adicional previa verificación de supervisión (por confirmar).",
            "Acta de recibo a satisfacción y constancia de reposición, si aplica (por confirmar).",
        )
    if _RE_GARANTIA_TECNICA.search(clave):
        return (
            "Se verificó la cobertura de garantía técnica y funcionalidad de los bienes suministrados conforme al término legal u ofertado (por confirmar).",
            "Certificado de garantía técnica expedido por el proveedor o fabricante anexo al expediente (por confirmar).",
        )
    if _RE_SUSTITUCIONES.search(clave):
        return (
            "Los bienes entregados corresponden a las referencias y características contratadas, sin sustituciones ni modificaciones no autorizadas (por confirmar).",
            "Acta de recibo a satisfacción y lista de verificación contra las referencias ofertadas (por confirmar).",
        )
    if _RE_NUEVOS_ORIGINALES.search(clave):
        return (
            "Se verificó que los bienes entregados son nuevos, originales y se encuentran en óptimas condiciones de calidad y presentación, libres de defectos (por confirmar).",
            "Acta de recibo a satisfacción y registro fotográfico de los bienes recibidos (por confirmar).",
        )
    if _RE_APTITUD_USO.search(clave):
        return (
            "Se comprobó que los elementos entregados son aptos y funcionales para el uso institucional previsto en formación y bienestar (por confirmar).",
            "Acta de recibo a satisfacción y visto bueno técnico del área solicitante (por confirmar).",
        )
    if _RE_ENTREGA_COMPLETA_MANUALES.search(clave):
        return (
            "Se recibió la entrega completa de los elementos contratados junto con los manuales, fichas o soportes de garantía aplicables (por confirmar).",
            "Acta de recibo a satisfacción con inventario de ítems y soportes técnicos recibidos (por confirmar).",
        )
    if _RE_ENTREGA_LUGAR_PLAZO.search(clave):
        destino = f" en {lugar}" if lugar else " en el lugar pactado"
        return (
            f"El contratista realizó la entrega de los bienes{destino}, dentro del plazo contractual y atendiendo las indicaciones de supervisión (por confirmar).",
            "Acta de recibo a satisfacción con fecha y lugar de recepción en el Centro (por confirmar).",
        )
    if _RE_COORDINAR_ENTREGA.search(clave):
        return (
            "El contratista coordinó previamente con la supervisión la entrega, recepción y registro de los bienes suministrados (por confirmar).",
            "Comunicaciones de coordinación y comprobante de ingreso o recepción en almacén del Centro (por confirmar).",
        )
    if _RE_REQUERIMIENTOS.search(clave):
        return (
            "El contratista atendió oportunamente las observaciones, instrucciones y requerimientos formulados por la supervisión en el periodo (por confirmar).",
            "Registro de comunicaciones y seguimiento de supervisión en SECOP II (por confirmar).",
        )
    if _RE_ESPECIFICACIONES_OFERTA.search(clave):
        return (
            "Se verificó el cumplimiento de las especificaciones técnicas presentadas en la oferta adjudicada (por confirmar).",
            "Acta de recibo a satisfacción y verificación frente a la propuesta técnica en SECOP II (por confirmar).",
        )
    if _RE_SUMINISTRO_OBJETO.search(clave):
        if naturaleza == "mantenimiento":
            return (
                "El contratista ejecutó las actividades de mantenimiento objeto del contrato bajo las condiciones técnicas y de oportunidad pactadas (por confirmar).",
                "Acta de recibo a satisfacción, informe de actividades y registro fotográfico en Ítem 7 del SECOP II (por confirmar).",
            )
        if naturaleza == "bienes":
            return (
                "El contratista suministró y entregó los bienes objeto del contrato conforme a las cantidades, calidad y condiciones pactadas (por confirmar).",
                "Acta de recibo a satisfacción, ingreso a almacén e informe del contratista en Ítem 7 del SECOP II (por confirmar).",
            )
        return (
            "El contratista ejecutó las actividades y servicios objeto del contrato conforme a la calidad, oportunidad y condiciones pactadas (por confirmar).",
            "Acta de recibo a satisfacción e informe de actividades del contratista en Ítem 7 del SECOP II (por confirmar).",
        )
    return (
        "El contratista dio cumplimiento a las demás condiciones derivadas de la naturaleza del objeto contractual durante el periodo (por confirmar).",
        "Seguimiento de supervisión y soportes de ejecución del periodo en SECOP II (por confirmar).",
    )
