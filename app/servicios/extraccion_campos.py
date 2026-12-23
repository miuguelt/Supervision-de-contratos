"""Del texto del expediente a los modelos del dominio.

Cada tipo de documento tiene su propio lector. Todos registran la página de donde salió el
dato, porque el informe de supervisión tiene que poder citar su fuente, y porque cuando la
extracción se equivoca el supervisor necesita saber dónde mirar.

Ningún lector adivina: si un dato no está, el campo queda vacío y la interfaz lo marca como
pendiente de diligenciar.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.dominio.evidencias_obligaciones import fusionar_garantias
from app.dominio.financiero import deduplicar_registros_presupuestales
from app.dominio.verificacion_polizas import validar_extraccion_poliza
from app.dominio.modelos import (
    AfectacionPresupuestal,
    Amparo,
    AporteSeguridadSocial,
    CertificadoAntecedente,
    CertificadoDisponibilidad,
    Clasificacion,
    Cotizacion,
    DatosPublicosSecop,
    DocumentoExpediente,
    Expediente,
    FacturaExpediente,
    Garantia,
    GarantiaExigida,
    GrupoObligacion,
    HitoCronograma,
    ItemPrecio,
    ModalidadSeleccion,
    ModificacionContrato,
    Obligacion,
    Origen,
    Proponente,
    RegistroPresupuestal,
    SoporteEjecucion,
    TipoDocumento,
    TipoOrigen,
)
from app.dominio.normalizacion import (
    a_decimal,
    a_fecha,
    clave_rotulo,
    colapsar_espacios,
    limpiar_cortes_pdf,
    solo_digitos,
)
from app.puertos.extraccion import DocumentoLeido, Fila, Tabla

# --------------------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------------------

_RE_PROCESO = re.compile(
    r"\b(?:MC|SA|LP|CM|CD|SASI)[-\s]?[A-Z]{2,4}[-\s]?[A-Z]{2,5}[-\s]?\d{2,4}[-\s]?\d{4}\b"
)
_RE_MONTO_PARENTESIS = re.compile(r"\(\s*\$\s*([\d.,]+)\s*\)")
_RE_PLAZO = re.compile(r"\((\d{1,4})\)\s*(d[ií]as|meses)", re.IGNORECASE)
_RE_FECHA_HORA = re.compile(r"\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}:\d{2}\s*[AP]M")
_RE_NIT = re.compile(r"\bNIT[:\s.]*([\d.,]{6,15}\s*-?\s*\d?)", re.IGNORECASE)
_RE_UNSPSC = re.compile(r"\b(\d{8})\s*-\s*[A-Za-zÁÉÍÓÚÑáéíóúñ]")

MODALIDADES = (
    ("MINIMA CUANTIA", ModalidadSeleccion.MINIMA_CUANTIA),
    ("SELECCION ABREVIADA", ModalidadSeleccion.SELECCION_ABREVIADA),
    ("LICITACION PUBLICA", ModalidadSeleccion.LICITACION_PUBLICA),
    ("CONCURSO DE MERITOS", ModalidadSeleccion.CONCURSO_MERITOS),
    ("CONTRATACION DIRECTA", ModalidadSeleccion.CONTRATACION_DIRECTA),
    ("REGIMEN ESPECIAL", ModalidadSeleccion.REGIMEN_ESPECIAL),
)

AMPAROS_CONOCIDOS = (
    "Cumplimiento del contrato",
    "Calidad y correcto funcionamiento de los bienes",
    "Calidad del servicio",
    "Pago de salarios, prestaciones sociales legales e indemnizaciones laborales",
    "Estabilidad y calidad de la obra",
    "Devolución del pago anticipado",
    "Buen manejo y correcta inversión del anticipo",
    "Responsabilidad civil extracontractual",
    "Seriedad de la oferta",
)

HITOS_CRONOGRAMA = (
    "Publicación de la invitación",
    "Publicación de estudios previos",
    "Plazo máximo para expedir adendas",
    "Presentación de Ofertas",
    "Apertura de sobres",
    "Informe de presentación de ofertas",
    "Publicación del informe de evaluación de las Ofertas",
    "Presentación de observaciones al informe de verificación o evaluación",
    "Aceptación de ofertas",
    "Entrega de las garantías de ejecución del contrato",
    "Aprobación de las garantías de ejecución del contrato",
)


@dataclass
class DocumentoClasificado:
    """Documento leído junto con el tipo que se le asignó."""

    documento: DocumentoLeido
    tipo: TipoDocumento
    codigo_formato: str | None = None
    tipo_confirmado_por_usuario: bool = False


def _texto_plano(documento: DocumentoLeido) -> str:
    return colapsar_espacios(documento.texto())


def _texto_de_tablas(documento: DocumentoLeido) -> str:
    """Texto reconstruido desde las tablas, que mantiene juntos rótulo y valor.

    La exportación del SECOP II usa dos columnas visuales. En el texto plano de la página los
    rótulos quedan en un bloque y los valores en otro, así que buscar «Tipo de contrato» y
    leer lo que sigue devuelve el rótulo siguiente, no el valor. Las filas de las tablas sí
    conservan la adyacencia visual.
    """
    partes = [
        " ".join(celda for celda in fila if celda)
        for tabla in documento.tablas
        for fila in tabla.filas
    ]
    return colapsar_espacios("\n".join(partes))


def _filas(tablas: tuple[Tabla, ...]) -> list[tuple[int, Fila]]:
    return [(tabla.pagina, fila) for tabla in tablas for fila in tabla.filas]


def valor_tras_rotulo(tablas: tuple[Tabla, ...], rotulo: str) -> str:
    """Primer valor no vacío que sigue a una celda con ese rótulo."""
    objetivo = clave_rotulo(rotulo)
    for _, fila in _filas(tablas):
        for indice, celda in enumerate(fila):
            if clave_rotulo(celda) != objetivo:
                continue
            for siguiente in fila[indice + 1 :]:
                if siguiente.strip():
                    return siguiente.strip()
    return ""


def _primer_grupo(patron: re.Pattern[str], texto: str) -> str:
    coincidencia = patron.search(texto)
    return coincidencia.group(1).strip() if coincidencia else ""


# --------------------------------------------------------------------------------------
# Exportación del SECOP II
# --------------------------------------------------------------------------------------


def leer_exportacion_secop(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae los datos del proceso desde la exportación en PDF del SECOP II."""
    documento = clasificado.documento
    texto = _texto_de_tablas(documento) or _texto_plano(documento)
    datos: dict[str, object] = {}

    proceso = _RE_PROCESO.search(texto)
    if proceso:
        datos["numero_proceso"] = colapsar_espacios(proceso.group(0)).replace(" ", "")

    presupuesto = re.search(r"Precio estimado total:\s*([\d.,]+)\s*COP", texto)
    if presupuesto:
        datos["presupuesto_oficial"] = a_decimal(presupuesto.group(1))

    objeto = _objeto_desde_texto(texto)
    if objeto:
        datos["objeto"] = objeto

    tipo = re.search(r"Tipo de contrato\s+([A-Za-zÁÉÍÓÚÑáéíóúñ ]{4,40}?)\s+(?:Justificaci|Datos)", texto)
    if tipo:
        datos["tipo_contrato"] = colapsar_espacios(tipo.group(1))

    duracion = re.search(r"Duraci[óo]n del contrato:\s*(\d{1,4})\s*\(\s*(D[ií]as|Meses)", texto)
    if duracion:
        dias = int(duracion.group(1))
        datos["plazo_dias"] = dias * 30 if duracion.group(2).lower().startswith("mes") else dias

    lugar = re.search(
        r"(SENA Centro de Gesti[óo]n[^,]{0,90}?)\s+Direcci[óo]n de ejecuci[óo]n", texto
    ) or re.search(
        r"Lugar de ejecuci[óo]n[:\s]+(.{4,120}?)(?=\s+(?:Direcci[óo]n|Modalidad|Tipo de|C[óo]digo)|$)",
        texto,
        re.IGNORECASE,
    )
    if lugar:
        datos["lugar_ejecucion"] = colapsar_espacios(lugar.group(1))

    for marca, modalidad in MODALIDADES:
        if marca in clave_rotulo(texto):
            datos["modalidad"] = modalidad
            break

    identificador = re.search(r"\bCO1\.(?:AWD|NTC|PCCNTR)\.\d+\b", texto)
    if identificador:
        datos["identificador_secop"] = identificador.group(0)

    codigos = tuple(dict.fromkeys(_RE_UNSPSC.findall(texto)))
    if codigos:
        datos["unspsc"] = codigos

    adjudicacion = _adjudicacion(documento.tablas)
    datos.update(adjudicacion)

    ofertas = _ofertas_recibidas(documento.tablas)
    if ofertas:
        datos["ofertas_recibidas"] = ofertas

    garantias = _garantias_exigidas(texto)
    if garantias:
        datos["garantias_exigidas"] = garantias

    cronograma = _cronograma(texto)
    if cronograma:
        datos["cronograma"] = cronograma

    return datos


_RE_OBJETO = re.compile(
    r"\b(Contratar|Adquirir|Suministrar|Prestar|Realizar|Ejecutar|Comprar)\b\s+(.{30,700}?)"
    r"(?=\s+(?:Limitaci[óo]n|Tipo de proceso|CLASIFICACI|PROPONENTE|Grupo Gesti[óo]n)|\.\s|$)",
    re.IGNORECASE | re.DOTALL,
)


def _objeto_desde_texto(texto: str) -> str:
    """Objeto contractual, reconocido por el verbo con el que siempre empieza.

    El rótulo «Descripción:» de la exportación del SECOP II aparece incrustado en medio de la
    frase, así que anclar en el rótulo devuelve el objeto partido. Anclar en el verbo lo
    devuelve completo.
    """
    coincidencia = _RE_OBJETO.search(texto)
    if coincidencia is None:
        return ""
    bruto = colapsar_espacios(coincidencia.group(0))
    # La exportación intercala el rótulo dentro de la frase; se retira. En la ficha del
    # proceso el rótulo es «Descripción:»; en la del contrato, «Objeto del contrato».
    bruto = re.sub(r"\s*Descripci[óo]n:\s*", " ", bruto)
    bruto = re.sub(r"\s*Objeto del contrato\s*", " ", bruto)
    return limpiar_cortes_pdf(bruto)


def _adjudicacion(tablas: tuple[Tabla, ...]) -> dict[str, object]:
    """Adjudicatario y valor adjudicado, tomados de la tabla de selección."""
    datos: dict[str, object] = {}
    filas = _filas(tablas)
    for indice, (_, fila) in enumerate(filas):
        claves = [clave_rotulo(c) for c in fila]
        if "ADJUDICATARIO" not in claves or indice + 1 >= len(filas):
            continue
        siguiente = filas[indice + 1][1]
        nombre = siguiente[0].strip() if siguiente else ""
        if nombre:
            datos["adjudicatario"] = colapsar_espacios(nombre)
        for celda in siguiente[1:]:
            if "COP" in celda:
                valor = a_decimal(celda)
                if valor is not None:
                    datos["valor_adjudicado"] = valor
                break
        break
    return datos


def _ofertas_recibidas(tablas: tuple[Tabla, ...]) -> int:
    """Número de ofertas que llegaron, según la lista de respuesta de proveedores."""
    for tabla in tablas:
        claves = [clave_rotulo(c) for c in tabla.encabezado()]
        if "POSICION" in claves and "PROVEEDOR" in claves:
            return sum(1 for fila in tabla.filas[1:] if fila and fila[0].strip().isdigit())
    return 0


def _garantias_exigidas(texto: str) -> tuple[GarantiaExigida, ...]:
    """Amparos exigidos con su porcentaje, leídos de la configuración financiera."""
    exigidas: list[GarantiaExigida] = []
    for amparo in AMPAROS_CONOCIDOS:
        posicion = texto.find(amparo)
        if posicion < 0:
            continue
        ventana = texto[posicion + len(amparo) : _fin_de_ventana(texto, posicion, amparo)]
        porcentaje = re.search(r"(\d{1,3},\d{2})", ventana)
        if porcentaje is None:
            # Un amparo sin porcentaje en la configuración financiera no se exigió.
            continue
        fechas = _RE_FECHA_HORA.findall(ventana)
        meses_m = re.search(
            r"(?:liquidaci[óo]n|t[ée]rmino\s+del\s+contrato|plazo\s+del\s+contrato)\s*(?:m[áa]s|\+)\s*(\d{1,2})\s*(?:mes|meses)"
            r"|(\d{1,2})\s*meses\s+(?:adicionales|posteriores)",
            ventana,
            re.IGNORECASE,
        )
        meses_adicionales = int(meses_m.group(1) or meses_m.group(2)) if meses_m else 0
        exigidas.append(
            GarantiaExigida(
                amparo=amparo,
                porcentaje=a_decimal(porcentaje.group(1)),
                desde=a_fecha(fechas[0]) if fechas else None,
                hasta=a_fecha(fechas[1]) if len(fechas) > 1 else None,
                meses_adicionales=meses_adicionales,
            )
        )
    return tuple(exigidas)


def _fin_de_ventana(texto: str, posicion: int, amparo: str) -> int:
    """Hasta dónde leer los datos de un amparo: el siguiente amparo o 400 caracteres.

    Sin este corte, un amparo que el proceso no exigió toma prestado el porcentaje del
    amparo que viene a continuación y aparece como exigido.
    """
    inicio = posicion + len(amparo)
    limite = min(inicio + 400, len(texto))
    for otro in AMPAROS_CONOCIDOS:
        if otro == amparo:
            continue
        siguiente = texto.find(otro, inicio)
        if 0 <= siguiente < limite:
            limite = siguiente
    return limite


def _cronograma(texto: str) -> tuple[HitoCronograma, ...]:
    """Hitos del cronograma con su fecha, en el orden del formato del SECOP II."""
    hitos: list[HitoCronograma] = []
    for nombre in HITOS_CRONOGRAMA:
        posicion = texto.find(nombre)
        if posicion < 0:
            continue
        ventana = texto[posicion + len(nombre) : posicion + len(nombre) + 120]
        fecha = _RE_FECHA_HORA.search(ventana)
        if fecha is None:
            continue
        hitos.append(HitoCronograma(nombre=nombre, fecha=a_fecha(fecha.group(0))))
    return tuple(hitos)


# --------------------------------------------------------------------------------------
# Contrato celebrado, exportado del SECOP II
# --------------------------------------------------------------------------------------

_RE_IDENTIFICADOR_CONTRATO = re.compile(r"\bCO1\.PCCNTR\.\d+\b")
_RE_FECHA_SIMPLE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")

# Título con que el formato GCCON-F-031 encabeza cada tabla de garantía, según el amparo
# que la justifica en el SECOP II.
TITULOS_GARANTIA: tuple[tuple[str, str], ...] = (
    ("CUMPLIMIENTO", "GARANTÍA ÚNICA DE CUMPLIMIENTO"),
    ("RESPONSABILIDAD CIVIL", "GARANTÍA DE RESPONSABILIDAD CIVIL EXTRACONTRACTUAL"),
)


def leer_contrato_secop(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae los datos del contrato celebrado desde su exportación en PDF del SECOP II.

    Esta es la única fuente del expediente que conoce la etapa contractual: el número del
    contrato, la fecha en que la entidad lo aprobó, las fechas de inicio y terminación, el
    supervisor designado y la garantía que el contratista constituyó.

    Dos datos que la exportación trae no se extraen a propósito. El «Forma de pago» del
    SECOP II dice el medio —«Abono en cuenta»—, no la forma de pago que pide el informe, que
    está en los estudios previos. Y el identificador de la garantía (``CO1.WRT.…``) no es el
    número de la póliza de la aseguradora: ese número, el certificado y las fechas de
    expedición y aprobación solo se ven abriendo «Detalle» en la plataforma, así que quedan
    vacíos y el informe los marca como pendientes.
    """
    documento = clasificado.documento
    texto_plano = _texto_plano(documento)
    texto = _texto_de_tablas(documento) or texto_plano
    datos: dict[str, object] = {}

    identificador = re.search(
        r"N[úu]mero del contrato\s+(CO1\.PCCNTR\.\d+)", texto
    ) or _RE_IDENTIFICADOR_CONTRATO.search(texto)
    if identificador is None and texto is not texto_plano:
        identificador = _RE_IDENTIFICADOR_CONTRATO.search(texto_plano)
    if identificador:
        numero = identificador.group(1) if identificador.lastindex else identificador.group(0)
        datos["numero_contrato"] = numero
        datos["identificador_secop"] = numero

    proceso = re.search(
        r"Proceso de Contrataci[óo]n\s+(" + _RE_PROCESO.pattern + r")",
        texto,
        re.IGNORECASE,
    ) or _RE_PROCESO.search(texto)
    if proceso:
        bruto_proceso = proceso.group(1) if proceso.lastindex else proceso.group(0)
        datos["numero_proceso"] = _proceso_canonico(bruto_proceso)

    clave_texto = clave_rotulo(texto)
    ventana_modalidad = re.search(r"TIPO DE PROCESO\s+(.{3,80})", clave_texto)
    if ventana_modalidad:
        for nombre_modalidad, modalidad in MODALIDADES:
            if nombre_modalidad in ventana_modalidad.group(1):
                datos["modalidad"] = modalidad
                break

    objeto = _objeto_desde_texto(texto)
    if objeto:
        datos["objeto"] = objeto

    tipo = re.search(
        r"Tipo de [Cc]ontrato\s+([A-Za-zÁÉÍÓÚÑáéíóúñ ]{4,40}?)\s*(?=¿|Duraci[óo]n)", texto
    )
    if tipo:
        datos["tipo_contrato"] = colapsar_espacios(tipo.group(1))

    duracion = re.search(r"Duraci[óo]n del contrato\s+(\d{1,4})\s*(D[ií]as|Meses)", texto)
    if duracion:
        dias = int(duracion.group(1))
        datos["plazo_dias"] = dias * 30 if duracion.group(2).lower().startswith("mes") else dias

    inicio = _fecha_tras(texto, r"Fecha de inicio de contrato")
    if inicio is not None:
        datos["fecha_inicio"] = inicio

    terminacion = _fecha_tras(texto, r"Fecha de terminaci[óo]n del")
    if terminacion is not None:
        datos["fecha_terminacion"] = terminacion

    # El contrato se perfecciona con la firma de las partes; en la plataforma esa firma es
    # la aprobación de la Entidad Estatal, que es la última de las dos.
    suscripcion = re.search(
        r"Aprobador\s*[–—-]\s*Entidad Estatal.{0,200}?(\d{1,2}/\d{1,2}/\d{4})", texto, re.DOTALL
    )
    if suscripcion:
        datos["fecha_suscripcion"] = a_fecha(suscripcion.group(1))

    cuantia = re.search(r"Cuant[ií]a del contrato\s+([\d.,]+)\s*COP", texto)
    if cuantia:
        datos["valor_adjudicado"] = a_decimal(cuantia.group(1))

    presupuesto = re.search(
        r"Precio total estimado[^\d]{1,120}?(\d{1,3}(?:\.\d{3})+(?:,\d{2})?)",
        texto,
    )
    if presupuesto:
        valor_presupuesto = a_decimal(presupuesto.group(1))
        if valor_presupuesto is not None and valor_presupuesto > 0:
            datos["presupuesto_oficial"] = valor_presupuesto

    datos.update(_contratista(texto))

    lugar = re.search(
        r"Municipio de ejecuci[óo]n del contrato.{0,80}?\d+\s+(.{3,80}?)\s+COLOMBIA\s*>", texto
    )
    if lugar:
        datos["lugar_ejecucion"] = colapsar_espacios(lugar.group(1))

    supervisor = _supervisor(documento.tablas)
    if supervisor:
        datos["supervisor"] = supervisor

    codigos_unspsc = _unspsc_desde_tablas(documento.tablas)
    if codigos_unspsc:
        datos["unspsc"] = codigos_unspsc

    exigidas = _garantias_exigidas(texto)
    if exigidas:
        datos["garantias_exigidas"] = exigidas

    fecha_entrega_garantias = _fecha_tras(texto, r"Fecha de entrega de garant[ií]as")
    constituidas = _garantias_constituidas(
        documento.tablas, exigidas, fecha_entrega=fecha_entrega_garantias
    )
    if constituidas:
        datos["garantias_constituidas"] = constituidas

    clasificacion = _clasificacion_marcada(clave_texto)
    if clasificacion is None and texto is not texto_plano:
        clasificacion = _clasificacion_marcada(clave_rotulo(texto_plano))
    if clasificacion is not None:
        datos["clasificacion"] = clasificacion

    return datos


def _unspsc_desde_tablas(tablas: tuple[Tabla, ...]) -> tuple[str, ...]:
    """Códigos UNSPSC de 8 dígitos publicados en la tabla de bienes y servicios del contrato."""
    codigos: list[str] = []
    for tabla in tablas:
        en_items = False
        for fila in tabla.filas:
            clave_fila = clave_rotulo(" ".join(c for c in fila if c))
            if "CODIGO UNSPSC" in clave_fila:
                en_items = True
                continue
            if not en_items:
                continue
            if "DOCUMENTOS DEL PROVEEDOR" in clave_fila or "LISTA DE DOCUMENTOS" in clave_fila:
                break
            texto_fila = " ".join(c for c in fila if c)
            codigos.extend(re.findall(r"(?<![.\d-])\b(\d{8})\b(?![.\d-])", texto_fila))
    return tuple(dict.fromkeys(codigos))


def _fecha_tras(texto: str, rotulo: str) -> object | None:
    """Primera fecha que aparece después de un rótulo, dentro de su misma celda.

    La exportación escribe «Fecha de inicio de contrato 15 horas para terminar (25/11/2026
    8:00:00 AM…)»: el rótulo, una cuenta regresiva y la fecha entre paréntesis.
    """
    coincidencia = re.search(rotulo + r".{0,120}?(\d{1,2}/\d{1,2}/\d{4})", texto, re.DOTALL)
    return a_fecha(coincidencia.group(1)) if coincidencia else None


def _contratista(texto: str) -> dict[str, object]:
    """Nombre y documento del proveedor contratista.

    El número de documento se busca dentro del bloque del proveedor porque la exportación
    repite ese rótulo más abajo, en las asignaciones del ordenador del gasto.
    """
    inicio = re.search(r"Informaci[óo]n del Proveedor contratista\s+", texto)
    if inicio is None:
        return {}
    ventana = texto[inicio.end() : inicio.end() + 400]
    datos: dict[str, object] = {}

    nombre = re.match(r"(.{3,120}?)\s+COLOMBIA\s*,", ventana)
    if nombre:
        datos["adjudicatario"] = colapsar_espacios(nombre.group(1))

    documento = re.search(r"N[úu]mero de documento\s+(\d{6,15})", ventana)
    if documento:
        datos["nit_adjudicatario"] = documento.group(1)
    return datos


def _supervisor(tablas: tuple[Tabla, ...]) -> str:
    """Nombre del supervisor designado, según las asignaciones del contrato."""
    for tabla in tablas:
        claves = [clave_rotulo(c) for c in tabla.encabezado()]
        if "POSICION" not in claves or "NOMBRE" not in claves:
            continue
        columna = claves.index("NOMBRE")
        for fila in tabla.filas[1:]:
            if fila and clave_rotulo(fila[0]) == "SUPERVISOR" and columna < len(fila):
                return colapsar_espacios(fila[columna])
    return ""


def _garantias_constituidas(
    tablas: tuple[Tabla, ...],
    exigidas: tuple[GarantiaExigida, ...],
    fecha_entrega: object | None = None,
) -> tuple[Garantia, ...]:
    """Garantías que el contratista constituyó, según la tabla «Garantías del proveedor»."""
    constituidas: list[Garantia] = []
    filas = _filas_de_garantias(tablas)
    fecha_entrega_date = fecha_entrega if isinstance(fecha_entrega, date) else None
    for justificacion, emisor, estado, id_garantia in filas:
        constituidas.append(
            Garantia(
                titulo=_titulo_de_garantia(justificacion),
                aseguradora=emisor,
                amparos=_amparos_para(justificacion, exigidas, unica=len(filas) == 1),
                origen_extraccion="contrato_secop",
                estado_secop_contrato=estado,
                id_garantia_secop=id_garantia,
                fecha_entrega_secop=fecha_entrega_date,
            )
        )
    return tuple(constituidas)


def _filas_de_garantias(tablas: tuple[Tabla, ...]) -> tuple[tuple[str, str, str, str], ...]:
    """Cuaternas ``(justificación, emisor, estado, id_garantia)`` de cada garantía en SECOP II.

    Una fila sin emisor no es una garantía: es la leyenda de que no hay resultados.
    """
    encontradas: list[tuple[str, str, str, str]] = []
    for tabla in tablas:
        claves = [clave_rotulo(c) for c in tabla.encabezado()]
        indice_justificacion = _indice_que_contiene(claves, "JUSTIFICACION")
        indice_emisor = _indice_que_contiene(claves, "EMISOR")
        indice_estado = _indice_que_contiene(claves, "ESTADO")
        indice_id = _indice_que_contiene(claves, "ID DE LA GARANTIA")
        if indice_justificacion is None or indice_emisor is None:
            continue
        for fila in tabla.filas[1:]:
            emisor = _celda(fila, indice_emisor)
            justificacion = _celda(fila, indice_justificacion)
            estado = _celda(fila, indice_estado) if indice_estado is not None else ""
            id_garantia = _celda(fila, indice_id) if indice_id is not None else ""
            if emisor and justificacion:
                encontradas.append((justificacion, emisor, estado, id_garantia))
    return tuple(encontradas)


def _titulo_de_garantia(justificacion: str) -> str:
    clave = clave_rotulo(justificacion)
    for marca, titulo in TITULOS_GARANTIA:
        if clave.startswith(marca):
            return titulo
    return justificacion.upper()


def _amparos_para(
    justificacion: str, exigidas: tuple[GarantiaExigida, ...], unica: bool
) -> tuple[Amparo, ...]:
    """Amparos de una garantía, con la vigencia que el proceso les fijó.

    Cuando hay una sola garantía, ampara todo lo que el contrato exigió. Cuando hay varias,
    cada una se queda con los amparos que su justificación nombra. El valor asegurado de
    cada amparo no se calcula: la plataforma publica un único valor para toda la póliza y
    repartirlo por porcentaje daría una cifra que nadie firmó.
    """
    clave = clave_rotulo(justificacion)
    elegidas = (
        exigidas
        if unica
        else tuple(g for g in exigidas if clave_rotulo(g.amparo) in clave)
    )
    return tuple(
        Amparo(nombre=g.amparo, desde=g.desde, hasta=g.hasta, valor=None) for g in elegidas
    )


# --------------------------------------------------------------------------------------
# Estudio de mercado
# --------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------
# Cierre de la mínima cuantía: carta de aceptación, certificado del repositorio y registro
# presupuestal
# --------------------------------------------------------------------------------------

# Casillas de clasificación de la información del encabezado de los formatos del SENA. Se
# revisan de la etiqueta más larga a la más corta, porque «Pública» es prefijo de las otras
# dos y una búsqueda ingenua marcaría siempre la primera.
MARCAS_CLASIFICACION: tuple[tuple[str, Clasificacion], ...] = (
    (r"PUBLICA\s+RESERVADA\s+X\b", Clasificacion.PUBLICA_RESERVADA),
    (r"PUBLICA\s+CLASIFICADA\s+X\b", Clasificacion.PUBLICA_CLASIFICADA),
    (r"PUBLICA\s+X\b", Clasificacion.PUBLICA),
)


def leer_carta_aceptacion(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae los datos del contrato desde la carta de aceptación de la oferta.

    En la mínima cuantía no se firma minuta: la carta de aceptación, el clausulado anexo y
    los estudios previos conforman el contrato, según el numeral 7 del artículo
    2.2.1.2.1.5.2 del Decreto 1082 de 2015. Por eso esta carta es la fuente del nombre del
    contratista, de su documento con dígito de verificación, del objeto aceptado y del
    supervisor designado.

    La carta no dice cuándo empieza a ejecutarse el contrato ni cuándo termina: el plazo se
    cuenta desde el cumplimiento de los requisitos de ejecución, que es un hecho posterior.
    Esas dos fechas quedan pendientes a propósito.
    """
    texto = _texto_plano(clasificado.documento)
    clave = clave_rotulo(texto)
    datos: dict[str, object] = {}

    proceso = _RE_PROCESO.search(texto)
    if proceso:
        datos["numero_proceso"] = _proceso_canonico(proceso.group(0))

    for nombre, modalidad in MODALIDADES:
        if nombre in clave:
            datos["modalidad"] = modalidad
            break

    objeto = re.search(r"cuyo objeto es\s*[“\"']?\s*(.{20,800}?)\s*[”\"']", texto)
    if objeto:
        datos["objeto"] = colapsar_espacios(objeto.group(1))

    datos.update(_oferente(texto))

    supervisor = re.search(
        r"supervisor del contrato ser[áa]\s+(?:el|la)?\s*"
        r"(?:instructor[ae]?|funcionari[oa]|servidor[ae]?|contratista)?\s*"
        r"([A-ZÁÉÍÓÚÑ]{2,}(?:\s+[A-ZÁÉÍÓÚÑ]{2,}){1,5})",
        texto,
    )
    if supervisor:
        datos["supervisor"] = colapsar_espacios(supervisor.group(1))

    clasificacion = _clasificacion_marcada(clave)
    if clasificacion is not None:
        datos["clasificacion"] = clasificacion
    return datos


def _proceso_canonico(bruto: str) -> str:
    """Número del proceso con guiones, como lo escribe el SECOP II.

    Los documentos del Centro lo escriben de todas las formas: ``MC RS CGAO 032 2026``,
    ``MC- RS -CGAO -032- 2026``. El expediente guarda una sola forma para que las reglas
    puedan comparar el número entre documentos.
    """
    return re.sub(r"[\s-]+", "-", colapsar_espacios(bruto)).upper()


def _oferente(texto: str) -> dict[str, object]:
    """Nombre y documento del oferente a quien se acepta la oferta.

    Cuando el oferente es una persona jurídica, la carta pone la razón social debajo del
    rótulo del representante legal; cuando es una persona natural, el nombre va solo. En los
    dos casos el documento aparece inmediatamente después del nombre.
    """
    patrones = (
        r"Representante legal del oferente\s+(.{3,120}?)\s*"
        r"(?:NIT|C\.?C\.?|CC)[:\s.]*([\d.,]{6,15}-?\s?\d?)",
        r"([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ\s.&]{4,120}?)\s*"
        r"(?:NIT|C\.?C\.?|CC)[:\s.]*([\d.,]{6,15}-?\s?\d?)",
    )
    for patron in patrones:
        coincidencia = re.search(patron, texto)
        if coincidencia is None:
            continue
        nombre = colapsar_espacios(coincidencia.group(1))
        documento = _documento_canonico(coincidencia.group(2))
        if nombre and documento:
            return {"adjudicatario": nombre, "nit_adjudicatario": documento}
    return {}


def _documento_canonico(bruto: str) -> str:
    """NIT con su dígito de verificación separado por guion, o cédula en dígitos."""
    if "-" in bruto:
        base, _, verificacion = bruto.rpartition("-")
        digitos_base = solo_digitos(base)
        digito = solo_digitos(verificacion)
        if digitos_base and len(digito) == 1:
            return f"{digitos_base}-{digito}"
    return solo_digitos(bruto)


def _clasificacion_marcada(clave: str) -> Clasificacion | None:
    """Casilla de clasificación de la información marcada con «X», si hay una sola.

    El formato llega marcado a mano y a veces con dos casillas marcadas o con ninguna. Si la
    lectura no es inequívoca, no se elige: el informe reporta el campo como pendiente.
    """
    marcadas = [
        clasificacion
        for patron, clasificacion in MARCAS_CLASIFICACION
        if re.search(patron, clave)
    ]
    return marcadas[0] if len(marcadas) == 1 else None


def leer_certificado_repositorio(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae del certificado del repositorio de datos el contrato, su valor y su fecha.

    El certificado acusa que el contrato quedó guardado y listo para recibir el registro
    presupuestal. Es la única pieza del expediente que dice en qué fecha se suscribió y por
    cuánto.

    Tres datos que el certificado trae no se extraen. La razón social viene abreviada
    (``S.A.S.``) y el NIT sin dígito de verificación, así que el contratista se toma de la
    carta de aceptación. El número del proceso que cita difiere en una sigla del que usan los
    demás documentos: imponerlo aquí taparía una discrepancia que la regla de coherencia
    documental debe encontrar. Y el tipo de contrato lo escribe en sus propios términos
    («Compraventa y/o suministro»), no en los de la clasificación del SECOP II.
    """
    texto = clasificado.documento.texto()
    datos: dict[str, object] = {}

    identificador = _RE_IDENTIFICADOR_CONTRATO.search(texto)
    if identificador:
        datos["numero_contrato"] = identificador.group(0)
        datos["identificador_secop"] = identificador.group(0)

    valor = re.search(r"\$\s*([\d.][\d.,]{4,20})", texto)
    if valor:
        monto = a_decimal(valor.group(1))
        if monto is not None:
            datos["valor_adjudicado"] = _sin_centavos_nulos(monto)

    suscripcion = re.search(r"Fecha de suscripci[óo]n:\s*(\d{1,2}/\d{1,2}/\d{4})", texto)
    if suscripcion:
        datos["fecha_suscripcion"] = a_fecha(suscripcion.group(1))
    return datos


# Fila de «ítem para afectación de gasto» del SIIF, con el texto ya en una sola línea:
# dependencia, posición del catálogo de gasto, fuente, recurso y situación de fondos. La
# unidad ejecutora (36-02-00-068-954610) es el código PCI: no es ni dependencia ni rubro.
_RE_LINEA_SIIF = re.compile(
    r"(?<![\d-])(?P<codigo>\d{6})\s+(?P<nombre>[^:]{1,250}?)\s+"
    r"(?P<posicion>[A-C](?:-[0-9A-Z]+){2,})\s+(?P<descripcion>[^:]{1,800}?)\s+"
    r"(?P<fuente>Propios|Naci[óo]n)\s+(?P<recurso>\d{1,3})\s+(?P<situacion>CSF|SSF)\b"
)
_RE_TOTAL_SIIF = re.compile(r"Total:" + r"\s*([\d.]+,\d{2})" * 4)

_BANCOS_COLOMBIA: tuple[tuple[str, str], ...] = (
    ("BANCOLOMBIA", "Bancolombia"),
    ("BANCO DE BOGOTA", "Banco de Bogotá"),
    ("DAVIVIENDA", "Davivienda"),
    ("BBVA", "BBVA Colombia"),
    ("BANCO DE OCCIDENTE", "Banco de Occidente"),
    ("BANCO POPULAR", "Banco Popular"),
    ("BANCO AGRARIO", "Banco Agrario"),
    ("AV VILLAS", "Banco AV Villas"),
    ("SCOTIABANK COLPATRIA", "Scotiabank Colpatria"),
    ("COLPATRIA", "Scotiabank Colpatria"),
    ("ITAU", "Itaú"),
    ("CAJA SOCIAL", "Banco Caja Social"),
    ("BANCOOMEVA", "Bancoomeva"),
    ("FINANDINA", "Banco Finandina"),
    ("PICHINCHA", "Banco Pichincha"),
    ("NEQUI", "Nequi"),
    ("DAVIPLATA", "Daviplata"),
)


def banco_reconocido(texto: str) -> str:
    """Nombre corriente del banco que se menciona en el texto, o vacío si no se reconoce."""
    clave = clave_rotulo(texto)
    return next((nombre for patron, nombre in _BANCOS_COLOMBIA if patron in clave), "")


def _lineas_siif(texto: str) -> tuple[AfectacionPresupuestal, ...]:
    """Líneas de afectación de un CDP o de un registro presupuestal del SIIF Nación.

    El PDF parte cada celda en varios renglones, así que se lee sobre el texto corrido.
    """
    corrido = colapsar_espacios(texto)
    marcas = list(_RE_LINEA_SIIF.finditer(corrido))
    fines = [marca.start() for marca in marcas[1:]] + [len(corrido)]
    lineas = []
    for marca, fin in zip(marcas, fines):
        total = _RE_TOTAL_SIIF.search(corrido, marca.end(), fin)
        cifras = total.groups() if total else ("", "", "", "")
        inicial, _, actual, saldo = (_monto_siif(cifra) for cifra in cifras)
        nombre = re.sub(r"(\w)- (?=\w)", r"\1-", marca["nombre"]).rstrip(" .")
        lineas.append(
            AfectacionPresupuestal(
                dependencia=f"{marca['codigo']} {nombre}",
                fuente="Propios" if marca["fuente"] == "Propios" else "Nación",
                recurso=marca["recurso"],
                valor_inicial=inicial,
                saldo=saldo,
                posicion_gasto=f"{marca['posicion']} {marca['descripcion']}",
                situacion=marca["situacion"],
                valor_actual=actual,
            )
        )
    return tuple(lineas)


def _seccion_siif(texto: str, inicio: str, fin: str) -> str:
    """Texto entre dos encabezados del formato del SIIF, o vacío si falta el primero."""
    return texto.partition(inicio)[2].partition(fin)[0]


def leer_registro_presupuestal(
    clasificado: DocumentoClasificado,
) -> RegistroPresupuestal | None:
    """Extrae el registro presupuestal del compromiso que descarga el SIIF Nación.

    El formato del SIIF escribe el rótulo en una línea y el valor en la siguiente, y repite
    «Número» tres veces: el del compromiso, el de la cuenta bancaria del tercero y el del
    documento soporte. El del compromiso es el primero; el del contrato se busca por su
    identificador del SECOP II.

    Devuelve ``None`` cuando el documento no trae ni número ni valor, porque un registro sin
    esos dos datos no prueba nada.
    """
    texto = clasificado.documento.texto()
    numero = _tras_rotulo(texto, r"N[úu]mero:", r"\d{4,12}")
    valor_inicial = _monto_tras_rotulo(texto, r"Valor Inicial:")
    if not numero and valor_inicial is None:
        return None
    lineas = _lineas_siif(texto)
    principal = lineas[0] if lineas else AfectacionPresupuestal()
    cuenta = _seccion_siif(texto, "CUENTA BANCARIA", "ORDENADOR DEL GASTO")
    banco = colapsar_espacios(_tras_rotulo(cuenta, r"Banco:", r"[^\n:]+(?=\n|$)"))
    tipo_cuenta = _tras_rotulo(cuenta, r"Tipo:", r"Ahorro|Corriente")
    seccion_ordenador = _seccion_siif(
        texto.partition("DOCUMENTO SOPORTE")[0], "ORDENADOR DEL GASTO", "CAJA MENOR"
    )
    return RegistroPresupuestal(
        numero=numero,
        fecha=a_fecha(_tras_rotulo(texto, r"Fecha Registro:", r"\d{4}-\d{2}-\d{2}")),
        valor_inicial=valor_inicial,
        valor_actual=_monto_tras_rotulo(texto, r"Valor Actual:"),
        saldo_por_obligar=_monto_tras_rotulo(texto, r"Saldo x Obligar:"),
        estado=_tras_rotulo(texto, r"Estado:", r"[A-Za-zÁÉÍÓÚÑáéíóúñ]+"),
        cdp_numero=_tras_rotulo(texto, r"CDP No:?", r"\d{1,10}"),
        tercero=colapsar_espacios(_tras_rotulo(texto, r"Raz[óo]n Social:", r"[^\n]+")),
        nit_tercero=_tras_rotulo(
            texto,
            r"Identificaci[óo]n:\s*(?:NIT|C[ée]dula\s+de\s+Ciudadan[ií]a)",
            r"\d{6,15}",
        ),
        contrato=_tras_rotulo(texto, r"N[úu]mero:", r"CO1\.PCCNTR\.\d+"),
        dependencia=principal.dependencia,
        fuente=principal.fuente,
        lineas=lineas,
        banco=banco_reconocido(banco) or banco,
        tipo_cuenta={"Ahorro": "ahorros", "Corriente": "corriente"}.get(tipo_cuenta, ""),
        numero_cuenta=_tras_rotulo(cuenta, r"N[úu]mero:", r"\d[\d-]{4,19}"),
        ordenador_nombre=colapsar_espacios(
            _tras_rotulo(seccion_ordenador, r"Nombre:", r"[^\n:]+(?=\n|$)")
        ),
        ordenador_cargo=colapsar_espacios(_tras_rotulo(seccion_ordenador, r"Cargo:", r"[^:]+")),
        fecha_reporte=a_fecha(
            _tras_rotulo(
                texto, r"Fecha y Hora Sistema:", r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}"
            )
        ),
    )


def _monto_tras_rotulo(texto: str, rotulo: str) -> Decimal | None:
    """Monto que sigue a un rótulo del SIIF, sin los centavos en cero."""
    return _monto_siif(_tras_rotulo(texto, rotulo, r"[\d.,]+"))


def _monto_siif(cifra: str) -> Decimal | None:
    """Cifra del SIIF como número, sin los centavos en cero."""
    monto = a_decimal(cifra)
    return None if monto is None else _sin_centavos_nulos(monto)


def _sin_centavos_nulos(monto: Decimal) -> Decimal:
    """Quita los centavos cuando son cero.

    El certificado y el SIIF escriben ``10.318.193,00`` y el SECOP II, ``10318193``. Son el
    mismo valor, pero se guardan como texto en la base y se comparan como texto en la
    interfaz, así que el expediente conserva una sola forma.
    """
    return monto.to_integral_value() if monto == monto.to_integral_value() else monto


def _tras_rotulo(texto: str, rotulo: str, patron: str) -> str:
    """Primer valor que sigue a un rótulo, en la misma línea o en la siguiente."""
    coincidencia = re.search(rotulo + r"\s*(" + patron + r")", texto)
    return coincidencia.group(1).strip() if coincidencia else ""


def leer_estudio_mercado(clasificado: DocumentoClasificado) -> tuple[ItemPrecio, ...]:
    """Extrae la tabla de ítems del estudio de mercado, con una cotización por columna."""
    documento = clasificado.documento
    proveedores: tuple[str, ...] = ()
    columna_promedio = -1
    items: list[ItemPrecio] = []

    for tabla in documento.tablas:
        for fila in tabla.filas:
            claves = [clave_rotulo(c) for c in fila]
            if "ITEM" in claves and any("DESCRIPCION" in c for c in claves):
                proveedores, columna_promedio = _columnas_de_precio(fila)
                continue
            if not proveedores or not fila or not fila[0].strip().isdigit():
                continue
            item = _item_desde_fila(
                fila, proveedores, columna_promedio, documento.nombre, tabla.pagina
            )
            if item is not None:
                items.append(item)
    return tuple(items)


def _columnas_de_precio(encabezado: Fila) -> tuple[tuple[str, ...], int]:
    """Nombres de los cotizantes y posición de la columna de promedio."""
    proveedores: list[str] = []
    columna_promedio = -1
    for indice, celda in enumerate(encabezado):
        clave = clave_rotulo(celda)
        if not clave:
            continue
        if "PROMEDIO" in clave:
            columna_promedio = indice
            continue
        if clave in {"ITEM", "CANTIDAD"} or "DESCRIPCION" in clave or "UNIDAD" in clave:
            continue
        proveedores.append(colapsar_espacios(celda))
    return tuple(proveedores), columna_promedio


def _item_desde_fila(
    fila: Fila,
    proveedores: tuple[str, ...],
    columna_promedio: int,
    nombre_documento: str,
    pagina: int,
) -> ItemPrecio | None:
    numero = int(fila[0].strip())
    descripcion = colapsar_espacios(fila[1]) if len(fila) > 1 else ""
    unidad = colapsar_espacios(fila[2]) if len(fila) > 2 else ""
    cantidad = a_decimal(fila[3]) if len(fila) > 3 else None
    if not descripcion:
        return None

    cotizaciones: list[Cotizacion] = []
    for desplazamiento, proveedor in enumerate(proveedores):
        indice = 4 + desplazamiento
        if indice >= len(fila) or indice == columna_promedio:
            continue
        valor = a_decimal(fila[indice])
        if valor is None or valor <= 0:
            continue
        cotizaciones.append(Cotizacion(proveedor=proveedor, valor=valor))

    promedio = None
    if 0 <= columna_promedio < len(fila):
        promedio = a_decimal(fila[columna_promedio])

    return ItemPrecio(
        numero=numero,
        descripcion=descripcion,
        unidad=unidad,
        cantidad=cantidad if cantidad is not None else Decimal(1),
        cotizaciones=tuple(cotizaciones),
        promedio_declarado=promedio,
        origen=Origen(nombre_documento, pagina),
    )


# --------------------------------------------------------------------------------------
# Estudios previos
# --------------------------------------------------------------------------------------

_SECCIONES_OBLIGACIONES = (
    (
        r"(?i:OBLIGACIONES GENERALES DEL CONTRATISTA)|OBLIGACIONES GENERALES\b",
        GrupoObligacion.GENERAL,
    ),
    (
        r"(?i:OBLIGACIONES ESPEC[IÍ]FICAS DEL CONTRATISTA)|OBLIGACIONES ESPEC[IÍ]FICAS\b",
        GrupoObligacion.ESPECIFICA,
    ),
    (
        r"(?i:OBLIGACIONES DE SEGURIDAD Y SALUD EN EL TRABAJO)|OBLIGACIONES DE SEGURIDAD\b",
        GrupoObligacion.SEGURIDAD_SALUD,
    ),
    (
        r"(?i:OBLIGACIONES AMBIENTALES DEL CONTRATISTA)|OBLIGACIONES AMBIENTALES\b",
        GrupoObligacion.AMBIENTAL,
    ),
)
_SECCION_OBLIGACIONES_UNICA = (
    r"(?i:OBLIGACIONES\s+DEL\s+CONTRATISTA)\b",
    GrupoObligacion.ESPECIFICA,
)
_RE_CORTE_SECCION = re.compile(
    r"(?:^|\s)2\.(?:8\.[2-5]|9|10)\b"
    r"|(?i:(?:^|\s)OBLIGACIONES\s+(?:ESPEC[IÍ]FICAS\s+DEL\s+CONTRATISTA|DE\s+SEGURIDAD\s+Y\s+SALUD\s+EN\s+EL\s+TRABAJO|AMBIENTALES\s+DEL\s+CONTRATISTA|DEL\s+SENA|DE\s+LA\s+ENTIDAD)\b)"
    r"|(?:^|\s)(?:OBLIGACIONES\s+(?:ESPEC[IÍ]FICAS|DE\s+SEGURIDAD|AMBIENTALES|DEL\s+SENA|DE\s+LA\s+ENTIDAD)|PLAZO\s+DE\s+EJECUCI(?:[ÓO]N)?)\b"
    r"|(?:^|\n)\s*(?:Obligaciones\s+(?:espec[ií]ficas|de\s+seguridad|ambientales|del\s+SENA|de\s+la\s+[Ee]ntidad)|Plazo\s+de\s+[Ee]jecuci[óo]n)\b"
)
_RE_PIE_FORMATO = re.compile(
    r"(?:\b\d{1,3}\s+)?GCCON-[A-Z]-\d{3}(?:\s+V\.\d+)?",
    re.IGNORECASE,
)
_RE_NUMERAL = re.compile(
    r"(?:^|\s)(\d{1,2})\s*[\)\.](?:\s+(?=[A-ZÁÉÍÓÚÑa-z])|(?=[A-ZÁÉÍÓÚÑ]))"
)


def leer_estudios_previos(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae objeto, valor, plazo, lugar, forma de pago y obligaciones."""
    documento = clasificado.documento
    datos: dict[str, object] = {}
    paginas = documento.paginas
    texto = _texto_plano(documento)

    valor = _RE_MONTO_PARENTESIS.search(texto)
    if valor:
        datos["presupuesto_oficial"] = a_decimal(valor.group(1))

    plazo = re.search(
        r"t[ée]rmino de ejecuci[óo]n del negocio jur[ií]dico ser[áa] de\s+.{0,40}?"
        + _RE_PLAZO.pattern,
        texto,
        re.IGNORECASE,
    )
    if plazo is None:
        plazo = _RE_PLAZO.search(texto)
    if plazo:
        cantidad = int(plazo.group(1))
        datos["plazo_dias"] = cantidad * 30 if plazo.group(2).lower().startswith("mes") else cantidad

    lugar = re.search(
        r"lugar de ejecuci[óo]n del contrato ser[áa]\s+(.{10,160}?)\s*\.", texto, re.IGNORECASE
    )
    if lugar:
        datos["lugar_ejecucion"] = limpiar_cortes_pdf(lugar.group(1))

    texto_crudo = documento.texto()
    forma = re.search(
        r"El contrato se pagar[áa] de la siguiente forma:\s*(.{30,2500}?)"
        r"(?=\s+2\.1\d|\s+3\.|\n\s*REQUISITOS\s+PARA|\s+El desembolso|\s+En los dem[áa]s casos|$)",
        texto_crudo,
        re.IGNORECASE | re.DOTALL,
    )
    if forma:
        limpio = re.sub(
            r"\s+\d{1,3}\s+GCCON-[A-Z]-\d{3}(?:\s+V\.\d+)?\s*$",
            "",
            forma.group(1),
        )
        datos["forma_pago"] = limpiar_cortes_pdf(limpio)

    proceso = _RE_PROCESO.search(texto)
    if proceso:
        datos["numero_proceso"] = colapsar_espacios(proceso.group(0)).replace(" ", "")

    objeto = _objeto_desde_texto(texto)
    if objeto:
        datos["objeto"] = objeto

    obligaciones = _obligaciones(paginas, documento.nombre)
    if obligaciones:
        datos["obligaciones"] = obligaciones

    return datos


def _obligaciones(paginas: tuple[str, ...], nombre: str) -> tuple[Obligacion, ...]:
    """Obligaciones numeradas con la página exacta de cada numeral dentro del documento."""
    obligaciones: list[Obligacion] = []
    consecutivo = 0
    for patron, grupo in _SECCIONES_OBLIGACIONES:
        extraidas = _extraer_seccion_obligaciones(paginas, nombre, patron, grupo, consecutivo)
        obligaciones.extend(extraidas)
        consecutivo += len(extraidas)
    if not obligaciones:
        patron, grupo = _SECCION_OBLIGACIONES_UNICA
        extraidas = _extraer_seccion_obligaciones(paginas, nombre, patron, grupo, 0)
        obligaciones.extend(extraidas)
    return tuple(obligaciones)


def _extraer_seccion_obligaciones(
    paginas: tuple[str, ...],
    nombre: str,
    patron: str,
    grupo: GrupoObligacion,
    consecutivo_inicial: int,
) -> list[Obligacion]:
    encontradas: list[Obligacion] = []
    consecutivo = consecutivo_inicial
    for numero_pagina, texto_pagina in enumerate(paginas, start=1):
        inicio = re.search(patron, texto_pagina)
        if inicio is None:
            continue
        bloque, rangos = _bloque_con_paginas(paginas, numero_pagina - 1, inicio.end())
        for texto, pagina_exacta in _numerales_con_pagina(bloque, rangos, numero_pagina):
            consecutivo += 1
            encontradas.append(
                Obligacion(
                    numero=consecutivo,
                    texto=texto,
                    grupo=grupo,
                    origen=Origen(nombre, pagina_exacta),
                )
            )
        break
    return encontradas


def _bloque_con_paginas(
    paginas: tuple[str, ...], indice_pagina: int, desplazamiento: int
) -> tuple[str, tuple[tuple[int, int, int], ...]]:
    """Texto limpio desde una posición hasta la siguiente sección, conservando rango por página."""
    segmentos: list[tuple[int, str]] = [(indice_pagina + 1, paginas[indice_pagina][desplazamiento:])]
    for desfase, texto in enumerate(paginas[indice_pagina + 1 : indice_pagina + 4], start=1):
        segmentos.append((indice_pagina + 1 + desfase, texto))

    acumulado_bruto = ""
    rangos_brutos: list[tuple[int, int, int]] = []
    for num_pagina, fragmento in segmentos:
        if acumulado_bruto:
            acumulado_bruto += "\n"
        inicio = len(acumulado_bruto)
        acumulado_bruto += fragmento
        rangos_brutos.append((inicio, len(acumulado_bruto), num_pagina))

    corte = _RE_CORTE_SECCION.search(acumulado_bruto)
    limite = corte.start() if corte else len(acumulado_bruto)

    partes_limpias: list[str] = []
    rangos_limpios: list[tuple[int, int, int]] = []
    cursor = 0
    for inicio, fin, num_pagina in rangos_brutos:
        if inicio >= limite:
            break
        recorte = acumulado_bruto[inicio : min(fin, limite)]
        limpio = colapsar_espacios(_RE_PIE_FORMATO.sub(" ", recorte))
        if not limpio:
            continue
        if partes_limpias:
            cursor += 1
        inicio_limpio = cursor
        partes_limpias.append(limpio)
        cursor += len(limpio)
        rangos_limpios.append((inicio_limpio, cursor, num_pagina))
    return " ".join(partes_limpias), tuple(rangos_limpios)


def _pagina_en_posicion(
    rangos: tuple[tuple[int, int, int], ...], posicion: int, respaldo: int
) -> int:
    for inicio, fin, num_pagina in rangos:
        if inicio <= posicion < fin:
            return num_pagina
    return rangos[0][2] if rangos else respaldo


def _numerales_con_pagina(
    bloque: str,
    rangos: tuple[tuple[int, int, int], ...],
    pagina_inicio: int,
) -> tuple[tuple[str, int], ...]:
    """Fragmentos de texto que siguen a cada numeral junto con su página exacta."""
    marcas = list(_RE_NUMERAL.finditer(bloque))
    elementos: list[tuple[str, int]] = []
    for indice, marca in enumerate(marcas):
        final = marcas[indice + 1].start() if indice + 1 < len(marcas) else len(bloque)
        cuerpo = limpiar_cortes_pdf(bloque[marca.end() : final])
        if len(cuerpo) > 25:
            pagina = _pagina_en_posicion(rangos, marca.start(1), pagina_inicio)
            elementos.append((f"{marca.group(1)}. {cuerpo}", pagina))
    if not elementos:
        cuerpo = limpiar_cortes_pdf(bloque)
        if len(cuerpo) > 25:
            pagina = rangos[0][2] if rangos else pagina_inicio
            elementos.append((cuerpo[:1200], pagina))
    return tuple(elementos)


# --------------------------------------------------------------------------------------
# Informe de evaluación
# --------------------------------------------------------------------------------------


def leer_informe_evaluacion(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae proponentes, resultado de la evaluación y recomendación de adjudicación."""
    documento = clasificado.documento
    texto = _texto_plano(documento)
    datos: dict[str, object] = {}
    proponentes: list[Proponente] = []

    for tabla in documento.tablas:
        encabezado = [clave_rotulo(c) for c in tabla.encabezado()]
        if not any("PROPONENTE" in c for c in encabezado):
            continue
        indices = {
            "juridica": _indice_que_contiene(encabezado, "JURIDICA"),
            "financiera": _indice_que_contiene(encabezado, "FINANCIERA"),
            "tecnica": _indice_que_contiene(encabezado, "TECNICA"),
            "resultado": _indice_que_contiene(encabezado, "RESULTADO"),
        }
        columna_nombre = _indice_que_contiene(encabezado, "PROPONENTE")
        for fila in tabla.filas[1:]:
            if columna_nombre is None or columna_nombre >= len(fila):
                continue
            nombre = colapsar_espacios(fila[columna_nombre])
            if not nombre or clave_rotulo(nombre) in {"PROPONENTE", "NOMBRE PROPONENTE"}:
                continue
            proponentes.append(
                Proponente(
                    nombre=nombre,
                    evaluacion_juridica=_celda(fila, indices["juridica"]),
                    evaluacion_financiera=_celda(fila, indices["financiera"]),
                    evaluacion_tecnica=_celda(fila, indices["tecnica"]),
                    resultado=_celda(fila, indices["resultado"]),
                )
            )
        if proponentes:
            break

    if proponentes:
        datos["proponentes"] = tuple(proponentes)

    recomendado = re.search(
        r"adjudicar el proceso[^,]{0,120}?\s+a\s+la\s+proponente\s+(.{5,120}?)\s+identificad",
        texto,
        re.IGNORECASE,
    )
    if recomendado:
        datos["adjudicatario"] = colapsar_espacios(recomendado.group(1))

    nit = _RE_NIT.search(texto)
    if nit:
        datos["nit_adjudicatario"] = colapsar_espacios(nit.group(1)).replace(" ", "")

    objeto = re.search(r"OBJETO:?\s*(.{30,700}?)(?:\s+PROPONENTE|\s+CLASIFICACI|\s+NOTA)", texto, re.IGNORECASE)
    if objeto:
        datos["objeto"] = colapsar_espacios(objeto.group(1))

    proceso = _RE_PROCESO.search(texto)
    if proceso:
        datos["numero_proceso"] = colapsar_espacios(proceso.group(0)).replace(" ", "")

    return datos


def _indice_que_contiene(encabezado: list[str], fragmento: str) -> int | None:
    for indice, celda in enumerate(encabezado):
        if fragmento in celda:
            return indice
    return None


def _celda(fila: Fila, indice: int | None) -> str:
    if indice is None or indice >= len(fila):
        return ""
    return colapsar_espacios(fila[indice])


# --------------------------------------------------------------------------------------
# Certificado de disponibilidad presupuestal
# --------------------------------------------------------------------------------------


def leer_cdp(clasificado: DocumentoClasificado) -> CertificadoDisponibilidad | None:
    """Extrae número, valores y líneas de afectación del CDP.

    El rubro es la posición del catálogo de gasto de la primera línea. Si no se puede leer
    queda vacío: el código PCI de la unidad ejecutora no lo reemplaza.
    """
    documento = clasificado.documento
    tablas = documento.tablas
    texto_crudo = documento.texto()
    texto = _texto_plano(documento)

    numero = valor_tras_rotulo(tablas, "Numero:") or valor_tras_rotulo(tablas, "Número:")
    if not numero:
        numero = _primer_grupo(re.compile(r"N[úu]mero:\s*(\d{2,8})"), texto)
    valor_inicial = a_decimal(valor_tras_rotulo(tablas, "Valor Inicial:")) or a_decimal(
        _primer_grupo(re.compile(r"Valor Inicial:\s*([\d.,]+)"), texto)
    )
    saldo = a_decimal(valor_tras_rotulo(tablas, "Saldo x Comprometer:")) or a_decimal(
        _primer_grupo(re.compile(r"Saldo x\s*Comprometer:\s*([\d.,]+)"), texto)
    )
    estado = valor_tras_rotulo(tablas, "Estado:")
    afectaciones = _lineas_siif(texto_crudo)

    if not numero and valor_inicial is None:
        return None
    return CertificadoDisponibilidad(
        numero=numero,
        valor_total=valor_inicial,
        saldo=saldo,
        rubro=afectaciones[0].posicion_gasto if afectaciones else "",
        estado=estado,
        afectaciones=afectaciones,
    )


# --------------------------------------------------------------------------------------
# Cotizaciones
# --------------------------------------------------------------------------------------


def leer_cotizacion(clasificado: DocumentoClasificado) -> dict[str, object]:
    """Extrae proveedor y fecha de una cotización, para valorar la vigencia del precio."""
    documento = clasificado.documento
    texto = _texto_plano(documento)
    datos: dict[str, object] = {"documento": documento.nombre}

    fecha = a_fecha(texto)
    if fecha is None:
        mes = re.search(
            r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|"
            r"noviembre|diciembre)\s+(\d{1,2})\s+de\s+2\.?(\d{3})",
            texto,
            re.IGNORECASE,
        )
        if mes:
            fecha = a_fecha(f"{mes.group(2)} de {mes.group(1)} de 2{mes.group(3)}")
    if fecha is not None:
        datos["fecha"] = fecha

    nit = _RE_NIT.search(texto)
    if nit:
        datos["nit"] = colapsar_espacios(nit.group(1)).replace(" ", "")
    return datos


# --------------------------------------------------------------------------------------
# Construcción del expediente
# --------------------------------------------------------------------------------------

LECTORES_EXPEDIENTE = {
    TipoDocumento.EXPORTACION_SECOP: leer_exportacion_secop,
    TipoDocumento.ESTUDIOS_PREVIOS: leer_estudios_previos,
    TipoDocumento.INFORME_EVALUACION: leer_informe_evaluacion,
    TipoDocumento.CONTRATO: leer_contrato_secop,
    TipoDocumento.CARTA_ACEPTACION: leer_carta_aceptacion,
    TipoDocumento.CERTIFICADO_REPOSITORIO: leer_certificado_repositorio,
}

CAMPOS_SIMPLES = (
    "ofertas_recibidas",
    "numero_proceso",
    "objeto",
    "modalidad",
    "tipo_contrato",
    "presupuesto_oficial",
    "valor_adjudicado",
    "adjudicatario",
    "nit_adjudicatario",
    "plazo_dias",
    "lugar_ejecucion",
    "identificador_secop",
    "forma_pago",
    "numero_contrato",
    "fecha_suscripcion",
    "fecha_inicio",
    "fecha_terminacion",
    "fecha_acta_inicio",
    "fecha_liquidacion",
    "supervisor",
)

CAMPOS_COLECCION = (
    "unspsc",
    "proponentes",
    "cronograma",
    "garantias_exigidas",
    "garantias_constituidas",
    "obligaciones",
)


def _fusionar_garantias_exigidas(
    base: tuple[GarantiaExigida, ...], adicionales: tuple[GarantiaExigida, ...]
) -> tuple[GarantiaExigida, ...]:
    """Deduplica amparos exigidos conservando el registro más completo."""
    resultado: list[GarantiaExigida] = list(base)
    for nueva in adicionales:
        clave_nueva = clave_rotulo(nueva.amparo)
        indice = next(
            (i for i, actual in enumerate(resultado) if clave_rotulo(actual.amparo) == clave_nueva),
            None,
        )
        if indice is None:
            resultado.append(nueva)
            continue
        actual = resultado[indice]
        resultado[indice] = GarantiaExigida(
            amparo=actual.amparo or nueva.amparo,
            porcentaje=actual.porcentaje if actual.porcentaje is not None else nueva.porcentaje,
            desde=actual.desde or nueva.desde,
            hasta=actual.hasta or nueva.hasta,
        )
    return tuple(resultado)


def _precios_unitarios_cotizacion(clasificado: DocumentoClasificado) -> dict[int, Decimal]:
    """Extrae precios unitarios por ítem desde una oferta/cotización en PDF."""
    precios: dict[int, Decimal] = {}
    actual_num: int | None = None
    actual_cant: Decimal | None = None
    actual_sub: Decimal | None = None

    def _cerrar() -> None:
        nonlocal actual_num, actual_cant, actual_sub
        if (
            actual_num is not None
            and actual_num not in precios
            and actual_sub is not None
            and actual_cant is not None
            and actual_cant > 0
        ):
            precios[actual_num] = (actual_sub / actual_cant).quantize(Decimal("1"))
        actual_num = None
        actual_cant = None
        actual_sub = None

    for tabla in clasificado.documento.tablas:
        for fila in tabla.filas:
            if not fila:
                continue
            clave_fila = clave_rotulo(" ".join(c for c in fila if c))
            if "VALOR TOTAL" in clave_fila or "DESCRIPCION DEL ELEMENTO" in clave_fila:
                _cerrar()
                continue
            primera = colapsar_espacios(fila[0])
            if primera.isdigit():
                _cerrar()
                actual_num = int(primera)
                cant = a_decimal(fila[3]) if len(fila) > 3 else None
                vu = a_decimal(fila[4]) if len(fila) > 4 else None
                sub = a_decimal(fila[5]) if len(fila) > 5 else None
                if cant is not None and cant > 0:
                    actual_cant = cant
                if vu is not None and vu > 0:
                    precios[actual_num] = vu
                if sub is not None and sub > 0:
                    actual_sub = sub
            elif actual_num is not None and not primera:
                cant = a_decimal(fila[3]) if len(fila) > 3 else None
                vu = a_decimal(fila[4]) if len(fila) > 4 else None
                sub = a_decimal(fila[5]) if len(fila) > 5 else None
                if cant is not None and cant > 0 and actual_cant is None:
                    actual_cant = cant
                if vu is not None and vu > 0 and actual_num not in precios:
                    precios[actual_num] = vu
                if sub is not None and sub > 0 and actual_sub is None:
                    actual_sub = sub
    _cerrar()
    return precios


def _aplicar_precios_oferta_adjudicada(
    items: tuple[ItemPrecio, ...],
    cotizaciones_docs: Sequence[DocumentoClasificado],
    adjudicatario: str,
) -> tuple[ItemPrecio, ...]:
    if not items or not cotizaciones_docs or not adjudicatario.strip():
        return items
    palabras_adj = {p for p in clave_rotulo(adjudicatario).split() if len(p) > 3}
    if not palabras_adj:
        return items

    mejor_doc: DocumentoClasificado | None = None
    mejor_puntaje = 0
    for c_doc in cotizaciones_docs:
        texto_busqueda = clave_rotulo(
            f"{c_doc.documento.nombre} {c_doc.documento.texto()[:1500]}"
        )
        puntaje = sum(1 for p in palabras_adj if p in texto_busqueda)
        if puntaje > mejor_puntaje:
            mejor_puntaje = puntaje
            mejor_doc = c_doc

    if mejor_doc is None or mejor_puntaje == 0:
        return items
    precios = _precios_unitarios_cotizacion(mejor_doc)
    if not precios:
        return items
    return tuple(
        replace(item, precio_unitario_adjudicado=precios[item.numero])
        if item.numero in precios
        else item
        for item in items
    )


def proceso_citado(clasificados: tuple[DocumentoClasificado, ...]) -> str:
    """Único número de proceso que citan los documentos, sin importar su tipo.

    Sirve para saber de qué contrato son cuando ninguno es de los que aportan ese dato al
    expediente. Si citan varios procesos no se elige: queda vacío.
    """
    citados = {
        _proceso_canonico(hallado.group(0))
        for clasificado in clasificados
        for hallado in _RE_PROCESO.finditer(_texto_plano(clasificado.documento))
    }
    return citados.pop() if len(citados) == 1 else ""


def construir_expediente(
    clasificados: tuple[DocumentoClasificado, ...],
) -> tuple[Expediente, dict[str, object]]:
    """Arma el expediente a partir de los documentos clasificados.

    Devuelve el expediente y un diccionario con los datos que no caben en el modelo, como el
    número de ofertas recibidas y las fechas de las cotizaciones, que usan las reglas.
    """
    from app.servicios.extraccion_ejecucion import (
        es_pagina_antecedente,
        es_pagina_pila,
        leer_acta_inicio,
        leer_acta_liquidacion,
        leer_acta_recibo,
        leer_antecedentes,
        leer_aprobacion_garantia,
        leer_certificacion_bancaria,
        leer_certificacion_seguridad_social,
        leer_designacion_supervisor,
        leer_factura,
        leer_informe_contratista,
        leer_modificacion_contrato,
        leer_nota_entrada_almacen,
        leer_planilla_seguridad_social,
        leer_poliza,
        leer_soporte_ejecucion,
    )

    lectores_dict = {
        **LECTORES_EXPEDIENTE,
        TipoDocumento.POLIZA: leer_poliza,
        TipoDocumento.APROBACION_GARANTIA: leer_aprobacion_garantia,
        TipoDocumento.ACTA_INICIO: leer_acta_inicio,
        TipoDocumento.DESIGNACION_SUPERVISOR: leer_designacion_supervisor,
        TipoDocumento.ACTA_LIQUIDACION: leer_acta_liquidacion,
    }

    acumulado: dict[str, object] = {}
    extras: dict[str, object] = {}
    items: tuple[ItemPrecio, ...] = ()
    cdp: CertificadoDisponibilidad | None = None
    registros: list[RegistroPresupuestal] = []
    fechas_cotizacion: dict[str, object] = {}
    cotizaciones_docs: list[DocumentoClasificado] = []
    fecha_aprobacion_global = None
    total_asegurado_poliza: Decimal | None = None
    garantias_por_doc: list[tuple[Garantia, Decimal | None]] = []
    documentos: list[DocumentoExpediente] = []
    facturas: list[FacturaExpediente] = []
    aportes: list[AporteSeguridadSocial] = []
    antecedentes: list[CertificadoAntecedente] = []
    soportes: list[SoporteEjecucion] = []
    notas_almacen = []
    modificaciones: list[ModificacionContrato] = []

    obligaciones_respaldo: list[tuple[int, tuple[Obligacion, ...]]] = []

    for clasificado in clasificados:
        documento = clasificado.documento
        documentos.append(
            DocumentoExpediente(
                nombre=documento.nombre,
                tipo=clasificado.tipo,
                paginas=documento.total_paginas,
                ruta=documento.ruta,
                codigo_formato=clasificado.codigo_formato,
                tipo_confirmado_por_usuario=clasificado.tipo_confirmado_por_usuario,
            )
        )

        lector = lectores_dict.get(clasificado.tipo)
        if lector is not None:
            leido_doc = lector(clasificado)
            total_doc = (
                leido_doc.get("total_asegurado_poliza")
                if isinstance(leido_doc.get("total_asegurado_poliza"), Decimal)
                else None
            )
            garantias_doc_raw = leido_doc.get("garantias_constituidas")
            if isinstance(garantias_doc_raw, tuple) and garantias_doc_raw:
                garantias_por_doc.append((garantias_doc_raw[0], total_doc))
            for clave, valor in leido_doc.items():
                if clave == "ofertas_recibidas":
                    extras[clave] = valor
                    acumulado[clave] = valor
                elif clave == "nit_adjudicatario":
                    acumulado[clave] = _mejor_nit(acumulado.get(clave), valor)
                elif clave == "garantias_constituidas":
                    actual = acumulado.get(clave, ())
                    acumulado[clave] = fusionar_garantias(actual, valor)  # type: ignore[arg-type]
                elif clave == "garantias_exigidas":
                    actual_ex = acumulado.get(clave, ())
                    acumulado[clave] = _fusionar_garantias_exigidas(actual_ex, valor)  # type: ignore[arg-type]
                elif clave == "fecha_aprobacion_global":
                    fecha_aprobacion_global = fecha_aprobacion_global or valor
                elif clave == "total_asegurado_poliza":
                    if isinstance(valor, Decimal):
                        total_asegurado_poliza = valor
                elif clave not in acumulado or not acumulado[clave]:
                    acumulado[clave] = valor
            if (
                clasificado.tipo is TipoDocumento.CONTRATO
                and clasificado.codigo_formato != "GCCON-F-021"
                and not acumulado.get("obligaciones")
            ):
                respaldo_cto = _obligaciones(documento.paginas, documento.nombre)
                if respaldo_cto:
                    obligaciones_respaldo.append((1, respaldo_cto))
        elif clasificado.tipo is TipoDocumento.INVITACION_PUBLICA:
            respaldo_ip = _obligaciones(documento.paginas, documento.nombre)
            if respaldo_ip:
                obligaciones_respaldo.append((2, respaldo_ip))
        elif clasificado.tipo is TipoDocumento.ESTUDIO_MERCADO:
            leidos = leer_estudio_mercado(clasificado)
            if leidos:
                items = leidos
        elif clasificado.tipo is TipoDocumento.CDP:
            cdp = cdp or leer_cdp(clasificado)
        elif clasificado.tipo is TipoDocumento.REGISTRO_PRESUPUESTAL:
            rp = leer_registro_presupuestal(clasificado)
            if rp is not None:
                registros.append(rp)
        elif clasificado.tipo is TipoDocumento.COTIZACION:
            cotizaciones_docs.append(clasificado)
            datos = leer_cotizacion(clasificado)
            if "fecha" in datos:
                fechas_cotizacion[documento.nombre] = datos["fecha"]
        elif clasificado.tipo is TipoDocumento.FACTURA:
            factura = leer_factura(clasificado)
            if factura is not None:
                facturas.append(factura)
        elif clasificado.tipo is TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL:
            aporte = leer_planilla_seguridad_social(clasificado)
            if aporte is not None:
                aportes.append(aporte)
        elif clasificado.tipo is TipoDocumento.ANTECEDENTES:
            antecedentes.extend(leer_antecedentes(clasificado))
        elif clasificado.tipo is TipoDocumento.ACTA_RECIBO:
            soporte = leer_acta_recibo(clasificado)
            if soporte is not None:
                soportes.append(soporte)
        elif clasificado.tipo is TipoDocumento.INFORME_CONTRATISTA:
            soporte = leer_informe_contratista(clasificado)
            if soporte is not None:
                soportes.append(soporte)
        elif clasificado.tipo is TipoDocumento.CERTIFICACION_BANCARIA:
            soporte = leer_certificacion_bancaria(clasificado)
            if soporte is not None:
                soportes.append(soporte)
        elif clasificado.tipo is TipoDocumento.CERTIFICACION_SEGURIDAD_SOCIAL:
            soporte = leer_certificacion_seguridad_social(clasificado)
            if soporte is not None:
                soportes.append(soporte)
        elif clasificado.tipo is TipoDocumento.NOTA_ENTRADA_ALMACEN:
            notas_almacen.extend(leer_nota_entrada_almacen(clasificado))
        elif clasificado.tipo in (
            TipoDocumento.RUT,
            TipoDocumento.SOPORTE_SST_AMBIENTAL,
        ):
            soporte = leer_soporte_ejecucion(clasificado)
            if soporte is not None:
                soportes.append(soporte)
        elif clasificado.tipo is TipoDocumento.MODIFICACION_CONTRATO:
            modificacion = leer_modificacion_contrato(clasificado)
            if modificacion is not None:
                modificaciones.append(modificacion)
        elif clasificado.tipo is TipoDocumento.DESCONOCIDO:
            anexos_pila, anexos_ant = _extraer_anexos_en_desconocido(
                documento,
                es_pagina_pila=es_pagina_pila,
                es_pagina_antecedente=es_pagina_antecedente,
                leer_pila=leer_planilla_seguridad_social,
                leer_ant=leer_antecedentes,
            )
            aportes.extend(anexos_pila)
            antecedentes.extend(anexos_ant)

    if not acumulado.get("obligaciones") and obligaciones_respaldo:
        obligaciones_respaldo.sort(key=lambda par: par[0])
        acumulado["obligaciones"] = obligaciones_respaldo[0][1]

    if fecha_aprobacion_global is not None and acumulado.get("garantias_constituidas"):
        acumulado["garantias_constituidas"] = fusionar_garantias(
            acumulado["garantias_constituidas"],  # type: ignore[arg-type]
            (),
            fecha_aprobacion_global=fecha_aprobacion_global,
        )

    expediente = Expediente(documentos=tuple(documentos))
    for campo in CAMPOS_SIMPLES:
        if campo in acumulado and campo != "forma_pago":
            setattr(expediente, campo, acumulado[campo])
    for campo in CAMPOS_COLECCION:
        if campo in acumulado:
            setattr(expediente, campo, acumulado[campo])
    items_fechados = _fechar_cotizaciones(items, fechas_cotizacion)
    expediente.items = _aplicar_precios_oferta_adjudicada(
        items_fechados, cotizaciones_docs, expediente.adjudicatario
    )
    expediente.cdp = cdp
    expediente.registros_presupuestales = deduplicar_registros_presupuestales(tuple(registros))
    expediente.registro_presupuestal = (
        expediente.registros_presupuestales[0]
        if expediente.registros_presupuestales
        else None
    )
    expediente.facturas = tuple(facturas)
    expediente.aportes_seguridad_social = _deduplicar_aportes(aportes)
    expediente.antecedentes = _deduplicar_antecedentes(antecedentes)
    expediente.soportes_ejecucion = tuple(soportes)
    expediente.notas_entrada_almacen = tuple(notas_almacen)
    expediente.modificaciones = tuple(modificaciones)
    if garantias_por_doc:
        con_total = [(g, t) for g, t in garantias_por_doc if t is not None]
        if con_total:
            mejor_doc = max(
                con_total,
                key=lambda par: (
                    int(par[0].anexo) if par[0].anexo.strip().isdigit() else -1,
                    par[0].fecha_expedicion or date.min,
                ),
            )
            total_asegurado_poliza = mejor_doc[1]
    if expediente.garantias_constituidas:
        from app.dominio.financiero import valor_actual_contrato

        adiciones_valores = tuple(
            m.valor for m in expediente.modificaciones if m.valor is not None and m.valor > 0
        )
        valor_vigente = valor_actual_contrato(expediente.valor_adjudicado, adiciones_valores)
        expediente.garantias_constituidas = tuple(
            validar_extraccion_poliza(
                garantia,
                valor_contrato=valor_vigente,
                garantias_exigidas=expediente.garantias_exigidas,
                total_declarado=total_asegurado_poliza,
            )
            for garantia in expediente.garantias_constituidas
        )

    if "forma_pago" in acumulado:
        extras["forma_pago"] = acumulado["forma_pago"]
    if "clasificacion" in acumulado:
        extras["clasificacion"] = acumulado["clasificacion"]
    if total_asegurado_poliza is not None:
        extras["total_asegurado_poliza"] = total_asegurado_poliza
    extras.setdefault("ofertas_recibidas", 0)
    return expediente, extras


def _extraer_anexos_en_desconocido(
    documento: DocumentoLeido,
    *,
    es_pagina_pila,
    es_pagina_antecedente,
    leer_pila,
    leer_ant,
) -> tuple[list[AporteSeguridadSocial], list[CertificadoAntecedente]]:
    """Extrae planillas PILA y certificados embebidos en PDF combinados (p. ej. GCCON-F-031)."""
    aportes_hallados: list[AporteSeguridadSocial] = []
    antecedentes_hallados: list[CertificadoAntecedente] = []
    for num_pagina, texto_pagina in enumerate(documento.paginas, start=1):
        if not texto_pagina or not texto_pagina.strip():
            continue
        es_pila = es_pagina_pila(texto_pagina)
        es_ant = es_pagina_antecedente(texto_pagina)
        if not es_pila and not es_ant:
            continue
        tablas_pagina = tuple(t for t in documento.tablas if t.pagina == num_pagina)
        sub_doc = DocumentoLeido(
            nombre=documento.nombre,
            paginas=(texto_pagina,),
            tablas=tablas_pagina,
            ruta=documento.ruta,
        )
        if es_pila:
            aporte = leer_pila(
                DocumentoClasificado(sub_doc, TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL)
            )
            if aporte is not None:
                aportes_hallados.append(aporte)
        if es_ant:
            leidos = leer_ant(DocumentoClasificado(sub_doc, TipoDocumento.ANTECEDENTES))
            for cert in leidos:
                origen = (
                    replace(cert.origen, pagina=num_pagina)
                    if cert.origen is not None
                    else Origen(documento.nombre, num_pagina)
                )
                antecedentes_hallados.append(replace(cert, origen=origen))
    return aportes_hallados, antecedentes_hallados


def _deduplicar_aportes(
    aportes: list[AporteSeguridadSocial],
) -> tuple[AporteSeguridadSocial, ...]:
    """Deduplica planillas PILA por (planilla, periodo) conservando la lectura más completa."""
    por_clave: dict[tuple[str, str], AporteSeguridadSocial] = {}
    for aporte in aportes:
        clave = (aporte.planilla.strip(), aporte.periodo.strip())
        previo = por_clave.get(clave)
        if previo is None:
            por_clave[clave] = aporte
            continue
        mejor_fecha = previo.fecha_pago or aporte.fecha_pago
        mejor_conceptos = (
            aporte.conceptos
            if len(aporte.conceptos.split(",")) > len(previo.conceptos.split(","))
            and "PARAFISCALES" not in aporte.conceptos
            else previo.conceptos
        )
        # Preferir el detalle de conceptos sin falso positivo de parafiscales en cabecera.
        if "PARAFISCALES" in previo.conceptos and "PARAFISCALES" not in aporte.conceptos:
            mejor_conceptos = aporte.conceptos
        por_clave[clave] = replace(
            previo,
            fecha_pago=mejor_fecha,
            conceptos=mejor_conceptos,
        )
    return tuple(por_clave.values())


def _deduplicar_antecedentes(
    antecedentes: list[CertificadoAntecedente],
) -> tuple[CertificadoAntecedente, ...]:
    por_tipo: dict[str, CertificadoAntecedente] = {}
    for cert in antecedentes:
        previo = por_tipo.get(cert.tipo)
        if previo is None:
            por_tipo[cert.tipo] = cert
            continue
        reemplazar = False
        if previo.sin_novedad and not cert.sin_novedad:
            reemplazar = True
        elif previo.fecha is None and cert.fecha is not None:
            reemplazar = True
        elif (
            previo.fecha is not None
            and cert.fecha is not None
            and cert.fecha > previo.fecha
            and (previo.sin_novedad or not cert.sin_novedad)
        ):
            reemplazar = True
        elif (
            previo.fecha == cert.fecha
            and not previo.documento_consultado
            and cert.documento_consultado
        ):
            reemplazar = True
        if reemplazar:
            por_tipo[cert.tipo] = cert
    return tuple(por_tipo.values())


# Campos del expediente que el SECOP puede completar. Se comparan antes y después del
# enriquecimiento para saber cuáles llenó la consulta pública: así la lógica de arriba no se
# toca y la procedencia sale de lo que realmente cambió, no de una lista que haya que
# mantener en paralelo.
CAMPOS_ENRIQUECIBLES = (
    "numero_proceso",
    "identificador_secop",
    "numero_contrato",
    "objeto",
    "tipo_contrato",
    "presupuesto_oficial",
    "valor_adjudicado",
    "adjudicatario",
    "nit_adjudicatario",
    "plazo_dias",
    "lugar_ejecucion",
    "fecha_suscripcion",
    "fecha_inicio",
    "fecha_terminacion",
    "supervisor",
)


def _origen_de_la_consulta(secop: DatosPublicosSecop) -> Origen | None:
    """Origen web de los datos integrados, con el momento en que se consultaron.

    No se nombra un conjunto concreto a propósito: varios campos se completan indistintamente
    desde el conjunto de contratos o el de procesos, y citar uno de los dos sería afirmar
    algo que no se puede sostener. El detalle por conjunto queda en ``secop.consultas``, que
    es lo que el anexo enumera.
    """
    for consulta in secop.consultas:
        if consulta.trajo_datos():
            return Origen(
                documento=consulta.fuente,
                tipo=TipoOrigen.FUENTE_WEB,
                consultado_en=consulta.momento,
            )
    return None


def enriquecer_con_secop(
    expediente: Expediente,
    secop: DatosPublicosSecop | None,
    extras: dict[str, object] | None = None,
) -> Expediente:
    """Completa un expediente con datos de SECOP Abierto sin pisar lecturas de PDF locales."""
    if secop is None:
        return expediente
    expediente.datos_secop_abierto = secop
    if not secop.consultado:
        return expediente

    antes = {campo: getattr(expediente, campo) for campo in CAMPOS_ENRIQUECIBLES}

    if not expediente.numero_proceso and secop.numero_proceso:
        expediente.numero_proceso = secop.numero_proceso
    if not expediente.identificador_secop:
        expediente.identificador_secop = secop.id_contrato or secop.id_adjudicacion
    if not expediente.numero_contrato and secop.id_contrato.startswith("CO1.PCCNTR"):
        expediente.numero_contrato = secop.id_contrato
    if not expediente.objeto and secop.objeto:
        expediente.objeto = secop.objeto
    if not expediente.tipo_contrato and secop.tipo_contrato:
        expediente.tipo_contrato = secop.tipo_contrato
    if expediente.modalidad is ModalidadSeleccion.DESCONOCIDA and secop.modalidad:
        clave_mod = clave_rotulo(secop.modalidad)
        for marca, modalidad in MODALIDADES:
            if marca in clave_mod:
                expediente.modalidad = modalidad
                break
    if expediente.presupuesto_oficial is None and secop.presupuesto_oficial is not None:
        expediente.presupuesto_oficial = secop.presupuesto_oficial
    if expediente.valor_adjudicado is None and secop.valor_contrato is not None:
        expediente.valor_adjudicado = secop.valor_contrato
    if not expediente.adjudicatario and secop.contratista:
        expediente.adjudicatario = secop.contratista
    if secop.documento_contratista:
        expediente.nit_adjudicatario = str(
            _mejor_nit(expediente.nit_adjudicatario, secop.documento_contratista)
        )
    if expediente.plazo_dias is None and secop.plazo_dias is not None:
        expediente.plazo_dias = secop.plazo_dias
    if not expediente.lugar_ejecucion and secop.lugar_ejecucion:
        expediente.lugar_ejecucion = secop.lugar_ejecucion
    if expediente.fecha_suscripcion is None and secop.fecha_firma is not None:
        expediente.fecha_suscripcion = secop.fecha_firma
    if expediente.fecha_inicio is None and secop.fecha_inicio is not None:
        expediente.fecha_inicio = secop.fecha_inicio
    if expediente.fecha_terminacion is None and secop.fecha_fin is not None:
        expediente.fecha_terminacion = secop.fecha_fin
    if not expediente.supervisor and secop.supervisor:
        expediente.supervisor = secop.supervisor
    if not expediente.ofertas_recibidas and secop.ofertas_recibidas > 0:
        expediente.ofertas_recibidas = secop.ofertas_recibidas
        if extras is not None:
            extras["ofertas_recibidas"] = secop.ofertas_recibidas
    if not expediente.proponentes and secop.proponentes:
        expediente.proponentes = secop.proponentes
    if not expediente.cronograma and secop.cronograma:
        expediente.cronograma = secop.cronograma
    if secop.garantias:
        expediente.garantias_constituidas = fusionar_garantias(
            expediente.garantias_constituidas, secop.garantias
        )
    if secop.facturas:
        numeros_locales = {clave_rotulo(f.numero) for f in expediente.facturas if f.numero}
        faltantes = tuple(
            f for f in secop.facturas if clave_rotulo(f.numero) not in numeros_locales
        )
        if faltantes:
            expediente.facturas = expediente.facturas + faltantes
    if secop.modificaciones:
        claves_locales = {
            (clave_rotulo(m.numero), clave_rotulo(m.tipo)) for m in expediente.modificaciones
        }
        faltantes_mod = tuple(
            m
            for m in secop.modificaciones
            if (clave_rotulo(m.numero), clave_rotulo(m.tipo)) not in claves_locales
        )
        if faltantes_mod:
            expediente.modificaciones = expediente.modificaciones + faltantes_mod

    origen = _origen_de_la_consulta(secop)
    if origen is not None and extras is not None:
        completados = {
            campo: origen
            for campo in CAMPOS_ENRIQUECIBLES
            if getattr(expediente, campo) != antes[campo]
        }
        if completados:
            extras["origenes_secop"] = completados
    return expediente


def _mejor_nit(actual: object, nuevo: object) -> object:
    """Entre dos lecturas del mismo NIT, conserva la que trae dígito de verificación.

    El contrato del SECOP II publica el documento del proveedor sin dígito de verificación
    y el informe de evaluación sí lo trae. Sin esta preferencia el expediente se quedaría
    con el primero que se lea, y la comprobación de la DIAN no tendría qué verificar.
    """
    texto_actual = str(actual or "")
    texto_nuevo = str(nuevo or "")
    if not texto_actual:
        return texto_nuevo
    if "-" in texto_nuevo and "-" not in texto_actual:
        # Mismo NIT leído dos veces: la lectura completa reemplaza a la incompleta.
        if solo_digitos(texto_nuevo).startswith(solo_digitos(texto_actual)):
            return texto_nuevo
    return texto_actual


def _fechar_cotizaciones(
    items: tuple[ItemPrecio, ...], fechas: dict[str, object]
) -> tuple[ItemPrecio, ...]:
    """Asigna a cada cotización la fecha del documento del proveedor correspondiente.

    El emparejamiento es por coincidencia de palabras entre el nombre del cotizante de la
    tabla y el nombre del archivo de la cotización. Cuando no hay coincidencia, la cotización
    queda sin fecha y la regla PR-07 lo informa en lugar de suponer una.
    """
    if not fechas or not items:
        return items

    indice: list[tuple[set[str], object]] = []
    for nombre, fecha in fechas.items():
        palabras = {p for p in clave_rotulo(nombre).split() if len(p) > 3}
        indice.append((palabras, fecha))

    actualizados: list[ItemPrecio] = []
    for item in items:
        cotizaciones: list[Cotizacion] = []
        for cotizacion in item.cotizaciones:
            palabras_proveedor = {
                p for p in clave_rotulo(cotizacion.proveedor).split() if len(p) > 3
            }
            fecha = next(
                (f for palabras, f in indice if palabras & palabras_proveedor),
                None,
            )
            cotizaciones.append(replace(cotizacion, fecha=fecha) if fecha else cotizacion)
        actualizados.append(replace(item, cotizaciones=tuple(cotizaciones)))
    return tuple(actualizados)
