"""Reglas de análisis de precios.

Contrastan el estudio de mercado contra sí mismo, contra el presupuesto oficial y contra las
fuentes externas de referencia. Cuando una fuente externa no responde, el hallazgo sale con
certeza ``SIN_VERIFICAR``: nunca se completa con un valor supuesto.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

from app.dominio.financiero import indexar_por_ipc
from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    EstadoConsulta,
    Hallazgo,
    ItemPrecio,
    Perspectiva,
    Severidad,
)
from app.dominio.normalizacion import (
    formatear_pesos,
    formatear_porcentaje,
    meses_entre,
)
from app.dominio.reglas.base import (
    ContextoAnalisis,
    DefinicionRegla,
    coeficiente_variacion,
    desviacion_relativa,
    evidencia_de,
    hallazgo,
    mediana,
    promedio,
)

FUNDAMENTO_ESTUDIO_SECTOR = (
    "Decreto 1082 de 2015, artículo 2.2.1.1.1.6.1: la entidad debe hacer el análisis del "
    "sector y dejar constancia del estudio del mercado que soporta el presupuesto oficial."
)
FUNDAMENTO_SELECCION_OBJETIVA = (
    "Ley 1150 de 2007, artículo 5: la selección objetiva exige que el precio ofrecido se "
    "compare con valores de mercado verificables."
)


def _referencia_fila(item: ItemPrecio) -> Decimal | None:
    """Valor con el que la tabla representa la fila: el promedio declarado o el real."""
    if item.promedio_declarado is not None:
        return item.promedio_declarado
    return promedio(item.valores)


def _totales_por_lectura(items: tuple[ItemPrecio, ...]) -> tuple[Decimal, Decimal]:
    """Suma del estudio leyendo la columna como total de la fila y como precio unitario."""
    total_fila = Decimal(0)
    total_unitario = Decimal(0)
    for item in items:
        valor = _referencia_fila(item)
        if valor is None:
            continue
        total_fila += valor
        total_unitario += valor * item.cantidad
    return total_fila, total_unitario


# --------------------------------------------------------------------------------------
# PR-01
# --------------------------------------------------------------------------------------


def pr_01_lectura_del_precio(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Determina si la columna de precio se usa como total de la fila o como unitario.

    La tabla del estudio de mercado trae cantidad y precio sin decir si el precio es unitario.
    La regla resuelve la ambigüedad comparando ambas lecturas contra el presupuesto oficial y
    pide rotular la columna, porque de esa lectura depende el valor del contrato.
    """
    expediente = contexto.expediente
    presupuesto = expediente.presupuesto_oficial
    items = tuple(i for i in expediente.items if _referencia_fila(i) is not None)
    if presupuesto is None or not items:
        return
    if not any(item.cantidad > 1 for item in items):
        return

    total_fila, total_unitario = _totales_por_lectura(items)
    tolerancia = contexto.umbrales.tolerancia_monto
    cuadra_fila = abs(total_fila - presupuesto) <= tolerancia
    cuadra_unitario = abs(total_unitario - presupuesto) <= tolerancia

    if cuadra_fila and not cuadra_unitario:
        yield hallazgo(
            PR_01,
            Severidad.MEDIA,
            "La columna de precio del estudio de mercado se usa como valor total de la fila, "
            f"no como precio unitario: su suma da {formatear_pesos(total_fila)} y coincide con "
            f"el presupuesto oficial de {formatear_pesos(presupuesto)}. Leída como precio "
            f"unitario, la misma tabla daría {formatear_pesos(total_unitario)}. El encabezado "
            "no lo aclara, así que un tercero puede interpretar lo contrario.",
            "Rotular las columnas como «valor unitario» y «valor total» y agregar la fila de "
            "total del estudio, para que el presupuesto quede verificable sin interpretación.",
            _evidencia_items(items),
        )
        return

    if cuadra_unitario and not cuadra_fila:
        yield hallazgo(
            PR_01,
            Severidad.INFORMATIVA,
            "La columna de precio corresponde al valor unitario: multiplicada por las "
            f"cantidades suma {formatear_pesos(total_unitario)}, igual al presupuesto oficial.",
            "Dejar el rótulo explícito en la columna para evitar lecturas distintas.",
            _evidencia_items(items),
        )
        return

    yield hallazgo(
        PR_01,
        Severidad.ALTA,
        "Ninguna lectura de la tabla reproduce el presupuesto oficial de "
        f"{formatear_pesos(presupuesto)}: como valor total por fila suma "
        f"{formatear_pesos(total_fila)} y como precio unitario suma "
        f"{formatear_pesos(total_unitario)}.",
        "Reconstruir el estudio de mercado hasta que la suma de los ítems explique el "
        "presupuesto oficial, antes de continuar el proceso.",
        _evidencia_items(items),
    )


def _evidencia_items(items: tuple[ItemPrecio, ...]) -> tuple:
    primero = next((i for i in items if i.origen is not None), None)
    if primero is None:
        return ()
    return evidencia_de(primero.origen, f"Tabla del estudio de mercado, {len(items)} ítems")


PR_01 = DefinicionRegla(
    identificador="PR-01",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Lectura del precio por fila: unitario o total",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_01_lectura_del_precio,
)


# --------------------------------------------------------------------------------------
# PR-02
# --------------------------------------------------------------------------------------


def pr_02_dispersion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Señala los ítems cuyas cotizaciones se separan más de lo tolerado entre sí."""
    umbral = contexto.umbrales.dispersion_maxima
    for item in contexto.expediente.items:
        dispersion = coeficiente_variacion(item.valores)
        if dispersion is None or dispersion <= umbral:
            continue
        detalle = ", ".join(
            f"{c.proveedor}: {formatear_pesos(c.valor)}" for c in item.cotizaciones
        )
        yield hallazgo(
            PR_02,
            Severidad.MEDIA,
            f"El ítem {item.numero} tiene cotizaciones muy dispares "
            f"({formatear_porcentaje(dispersion * 100)} de dispersión): {detalle}. Una "
            "diferencia así suele indicar que los proveedores cotizaron bienes distintos.",
            "Revisar que los proveedores cotizaran la misma especificación y pedir aclaración "
            "antes de promediar; si la especificación cambió, actualizarla para todos.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


PR_02 = DefinicionRegla(
    identificador="PR-02",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Dispersión entre cotizaciones del mismo ítem",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_02_dispersion,
)


# --------------------------------------------------------------------------------------
# PR-03
# --------------------------------------------------------------------------------------


def pr_03_cotizacion_atipica(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Detecta la cotización que se aparta de la mediana del ítem.

    Necesita al menos tres cotizaciones: con dos, la mediana es el promedio y cualquier
    diferencia se repartiría por igual entre ambas, lo que no identifica a la atípica.
    """
    umbral = contexto.umbrales.desviacion_atipica
    for item in contexto.expediente.items:
        if len(item.cotizaciones) < 3:
            continue
        centro = mediana(item.valores)
        if centro is None or centro == 0:
            continue
        for cotizacion in item.cotizaciones:
            desviacion = desviacion_relativa(cotizacion.valor, centro)
            if desviacion is None or abs(desviacion) <= umbral:
                continue
            sentido = "por encima" if desviacion > 0 else "por debajo"
            lectura = (
                "posible sobrecosto"
                if desviacion > 0
                else "posible precio artificialmente bajo"
            )
            yield hallazgo(
                PR_03,
                Severidad.MEDIA,
                f"En el ítem {item.numero}, la cotización de {cotizacion.proveedor} por "
                f"{formatear_pesos(cotizacion.valor)} está {sentido} de la mediana "
                f"({formatear_pesos(centro)}) en "
                f"{formatear_porcentaje(abs(desviacion) * 100)}: {lectura}.",
                "Excluir del promedio la cotización atípica o sustentar por escrito por qué se "
                "mantiene, dejando la constancia en el estudio de mercado.",
                evidencia_de(item.origen, item.descripcion[:200]),
            )


PR_03 = DefinicionRegla(
    identificador="PR-03",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Cotización atípica frente a la mediana del ítem",
    fundamento=FUNDAMENTO_SELECCION_OBJETIVA,
    evaluador=pr_03_cotizacion_atipica,
)


# --------------------------------------------------------------------------------------
# PR-04
# --------------------------------------------------------------------------------------


def pr_04_promedio_declarado(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Compara el promedio que declara la tabla con el promedio real de sus cotizaciones.

    Es la regla más importante del grupo: si el promedio está mal, el presupuesto oficial
    queda mal, y con él el valor del contrato.
    """
    tolerancia = contexto.umbrales.tolerancia_monto
    for item in contexto.expediente.items:
        if item.promedio_declarado is None or len(item.cotizaciones) < 2:
            continue
        # Con dos cotizaciones o más, el promedio siempre existe.
        real = promedio(item.valores)
        diferencia = item.promedio_declarado - real
        if abs(diferencia) <= tolerancia:
            continue
        coincide_con_menor = item.promedio_declarado == min(item.valores)
        coincide_con_mayor = item.promedio_declarado == max(item.valores)
        if coincide_con_menor:
            explicacion = "se tomó la cotización menor en lugar del promedio"
        elif coincide_con_mayor:
            explicacion = "se tomó la cotización mayor en lugar del promedio"
        else:
            explicacion = "el valor no corresponde a ninguna de las cotizaciones ni a su promedio"
        yield hallazgo(
            PR_04,
            Severidad.ALTA,
            f"El ítem {item.numero} declara un valor promedio de "
            f"{formatear_pesos(item.promedio_declarado)}, pero el promedio de sus cotizaciones "
            f"({', '.join(formatear_pesos(v) for v in item.valores)}) es "
            f"{formatear_pesos(real)}: {explicacion}. La diferencia de "
            f"{formatear_pesos(abs(diferencia))} entra directamente al presupuesto oficial.",
            "Corregir el promedio del ítem y recalcular el presupuesto oficial del proceso, o "
            "sustentar por escrito el criterio usado si la entidad decidió no promediar.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


PR_04 = DefinicionRegla(
    identificador="PR-04",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Promedio declarado distinto del promedio real",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_04_promedio_declarado,
)


# --------------------------------------------------------------------------------------
# PR-05
# --------------------------------------------------------------------------------------


def pr_05_adjudicado_sobre_promedio(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Compara el precio adjudicado de cada ítem contra el promedio del estudio de mercado."""
    for item in contexto.expediente.items:
        if item.valor_adjudicado is None:
            continue
        referencia = _referencia_fila(item)
        if referencia is None or referencia == 0:
            continue
        desviacion = desviacion_relativa(item.valor_adjudicado, referencia)
        if desviacion is None or desviacion <= 0:
            continue
        yield hallazgo(
            PR_05,
            Severidad.MEDIA if desviacion > contexto.umbrales.desviacion_referencia else Severidad.INFORMATIVA,
            f"El ítem {item.numero} se adjudicó en {formatear_pesos(item.valor_adjudicado)}, "
            f"{formatear_porcentaje(desviacion * 100)} por encima del valor de referencia del "
            f"estudio de mercado ({formatear_pesos(referencia)}).",
            "Verificar que la oferta aceptada corresponda a la especificación cotizada y dejar "
            "la justificación del mayor valor en el expediente.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


PR_05 = DefinicionRegla(
    identificador="PR-05",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Precio adjudicado superior al estudio de mercado",
    fundamento=FUNDAMENTO_SELECCION_OBJETIVA,
    evaluador=pr_05_adjudicado_sobre_promedio,
)


# --------------------------------------------------------------------------------------
# PR-06
# --------------------------------------------------------------------------------------


def pr_06_suma_contra_presupuesto(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Contrasta la suma del estudio de mercado con el presupuesto y con el valor adjudicado."""
    expediente = contexto.expediente
    items = tuple(i for i in expediente.items if _referencia_fila(i) is not None)
    if not items:
        return
    total_fila, total_unitario = _totales_por_lectura(items)
    tolerancia = contexto.umbrales.tolerancia_monto

    if expediente.presupuesto_oficial is not None:
        cuadra = (
            abs(total_fila - expediente.presupuesto_oficial) <= tolerancia
            or abs(total_unitario - expediente.presupuesto_oficial) <= tolerancia
        )
        if not cuadra:
            yield hallazgo(
                PR_06,
                Severidad.ALTA,
                f"La suma del estudio de mercado ({formatear_pesos(total_fila)} por fila o "
                f"{formatear_pesos(total_unitario)} por cantidad) no reproduce el presupuesto "
                f"oficial de {formatear_pesos(expediente.presupuesto_oficial)}.",
                "Conciliar el estudio de mercado con el presupuesto oficial antes de publicar "
                "la invitación.",
                _evidencia_items(items),
            )

    if expediente.valor_adjudicado is not None and expediente.presupuesto_oficial is not None:
        if expediente.valor_adjudicado > expediente.presupuesto_oficial:
            yield hallazgo(
                PR_06,
                Severidad.ALTA,
                f"El valor adjudicado ({formatear_pesos(expediente.valor_adjudicado)}) supera "
                f"el presupuesto oficial ({formatear_pesos(expediente.presupuesto_oficial)}).",
                "No celebrar el contrato por encima del presupuesto oficial: ajustar el valor o "
                "adelantar el trámite presupuestal correspondiente.",
                (),
            )
        else:
            ahorro = expediente.presupuesto_oficial - expediente.valor_adjudicado
            proporcion = desviacion_relativa(
                expediente.valor_adjudicado, expediente.presupuesto_oficial
            )
            yield hallazgo(
                PR_06,
                Severidad.INFORMATIVA,
                f"El proceso se adjudicó por {formatear_pesos(expediente.valor_adjudicado)}, "
                f"{formatear_pesos(ahorro)} por debajo del presupuesto oficial"
                + (
                    f" ({formatear_porcentaje(abs(proporcion) * 100)} menos)."
                    if proporcion is not None
                    else "."
                ),
                "Dejar registrado el saldo liberado del certificado de disponibilidad "
                "presupuestal.",
                (),
            )


PR_06 = DefinicionRegla(
    identificador="PR-06",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Suma del estudio frente al presupuesto y al valor adjudicado",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_06_suma_contra_presupuesto,
)


# --------------------------------------------------------------------------------------
# PR-07
# --------------------------------------------------------------------------------------


def pr_07_vigencia_cotizaciones(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Valora la antigüedad de las cotizaciones y las indexa con el IPC cuando hay serie."""
    umbral_meses = contexto.umbrales.antiguedad_cotizacion_meses
    referencia = contexto.expediente.fecha_suscripcion or contexto.fecha_analisis
    sin_fecha: list[str] = []
    for item in contexto.expediente.items:
        for cotizacion in item.cotizaciones:
            if cotizacion.fecha is None:
                if cotizacion.proveedor not in sin_fecha:
                    sin_fecha.append(cotizacion.proveedor)
                continue
            antiguedad = meses_entre(cotizacion.fecha, referencia)
            if antiguedad < umbral_meses:
                continue
            indexado = _indexar(contexto, cotizacion.valor, cotizacion.fecha, referencia)
            detalle_indexado = (
                f" Indexado con el IPC equivaldría hoy a {formatear_pesos(indexado)}."
                if indexado is not None
                else " No hay serie de IPC cargada para indexarlo."
            )
            yield hallazgo(
                PR_07,
                Severidad.MEDIA,
                f"La cotización de {cotizacion.proveedor} para el ítem {item.numero} tiene "
                f"{antiguedad} meses de antigüedad.{detalle_indexado}",
                "Solicitar cotización actualizada antes de fijar el presupuesto oficial.",
                evidencia_de(item.origen, item.descripcion[:200]),
                Certeza.VERIFICADO if indexado is not None else Certeza.SIN_VERIFICAR,
            )

    if sin_fecha:
        yield hallazgo(
            PR_07,
            Severidad.INFORMATIVA,
            "No se pudo establecer la fecha de las cotizaciones de "
            f"{', '.join(sin_fecha)}, así que no es posible valorar la vigencia de esos precios.",
            "Exigir que cada cotización traiga fecha de expedición y plazo de validez.",
            (),
            Certeza.SIN_VERIFICAR,
        )


def _indexar(contexto: ContextoAnalisis, valor: Decimal, desde, hasta) -> Decimal | None:
    origen = contexto.ipc.get(f"{desde.year}-{desde.month:02d}")
    destino = contexto.ipc.get(f"{hasta.year}-{hasta.month:02d}")
    return indexar_por_ipc(valor, origen, destino)


PR_07 = DefinicionRegla(
    identificador="PR-07",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Vigencia de las cotizaciones del estudio de mercado",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_07_vigencia_cotizaciones,
)


# --------------------------------------------------------------------------------------
# PR-08
# --------------------------------------------------------------------------------------


def pr_08_contraste_referencias(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Compara el valor de referencia de cada ítem con los precios hallados en otras fuentes."""
    umbral = contexto.umbrales.desviacion_referencia
    for item in contexto.expediente.items:
        referencias = contexto.referencias.get(item.numero, ())
        if not referencias:
            continue
        valor_item = _referencia_fila(item)
        if valor_item is None:
            continue
        centro = mediana(tuple(r.valor for r in referencias))
        if centro is None or centro == 0:
            continue
        desviacion = desviacion_relativa(valor_item, centro)
        if desviacion is None or abs(desviacion) <= umbral:
            continue
        fuentes = ", ".join(sorted({r.fuente for r in referencias}))
        sentido = "por encima" if desviacion > 0 else "por debajo"
        yield hallazgo(
            PR_08,
            Severidad.MEDIA if desviacion > 0 else Severidad.INFORMATIVA,
            f"El ítem {item.numero} está valorado en {formatear_pesos(valor_item)}, "
            f"{formatear_porcentaje(abs(desviacion) * 100)} {sentido} de la mediana de "
            f"{len(referencias)} precios de referencia ({formatear_pesos(centro)}) tomados de "
            f"{fuentes}.",
            "Contrastar la especificación con la de los precios de referencia y sustentar la "
            "diferencia en el estudio del sector.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


PR_08 = DefinicionRegla(
    identificador="PR-08",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Contraste con precios de referencia externos",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_08_contraste_referencias,
)


# --------------------------------------------------------------------------------------
# PR-09
# --------------------------------------------------------------------------------------


def pr_09_minimo_cotizaciones(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando un ítem se valoró con menos cotizaciones de las esperadas."""
    minimo = contexto.umbrales.minimo_cotizaciones
    insuficientes = [i for i in contexto.expediente.items if 0 < len(i.cotizaciones) < minimo]
    sin_cotizacion = [i for i in contexto.expediente.items if not i.cotizaciones]

    if insuficientes:
        numeros = ", ".join(str(i.numero) for i in insuficientes)
        yield hallazgo(
            PR_09,
            Severidad.MEDIA,
            f"{len(insuficientes)} ítems se valoraron con menos de {minimo} cotizaciones "
            f"(ítems {numeros}). Con dos precios, el promedio queda a merced de cualquiera de "
            "los dos.",
            f"Obtener al menos {minimo} cotizaciones por ítem o dejar constancia escrita de la "
            "imposibilidad de conseguirlas en el análisis del sector.",
            evidencia_de(insuficientes[0].origen, insuficientes[0].descripcion[:200]),
        )

    if sin_cotizacion:
        numeros = ", ".join(str(i.numero) for i in sin_cotizacion)
        yield hallazgo(
            PR_09,
            Severidad.ALTA,
            f"Los ítems {numeros} no tienen ninguna cotización que respalde su valor.",
            "Conseguir el respaldo de precio de esos ítems antes de publicar el proceso.",
            (),
        )


PR_09 = DefinicionRegla(
    identificador="PR-09",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Número de cotizaciones por ítem",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_09_minimo_cotizaciones,
)


# --------------------------------------------------------------------------------------
# PR-10
# --------------------------------------------------------------------------------------


def pr_10_fuentes_sin_respuesta(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Deja constancia de lo que las fuentes externas no alcanzaron a confirmar.

    Sin esta constancia, la ausencia de hallazgos se leería como que todo se verificó, y no
    es el caso. Son tres situaciones distintas y cada una sale como su propio hallazgo: la
    fuente no respondió, respondió sin registro, o respondió con datos rezagados.

    Una consulta que respondió sin registro **no** prueba que el registro no exista. Decirlo
    expresamente es lo que impide que un informe lea un conjunto vacío como una ausencia
    confirmada.
    """
    caidas = contexto.sin_respuesta()
    if caidas:
        yield hallazgo(
            PR_10,
            Severidad.INFORMATIVA,
            f"No se obtuvo respuesta de {', '.join(caidas)}. El contraste de este análisis "
            "no incluye esas fuentes.",
            "Repetir la consulta cuando las fuentes estén disponibles, o dejar constancia de "
            "la verificación manual en el expediente.",
            (),
            Certeza.SIN_VERIFICAR,
        )

    vacias = contexto.consultas_en(EstadoConsulta.SIN_COINCIDENCIA)
    if vacias:
        yield hallazgo(
            PR_10,
            Severidad.INFORMATIVA,
            f"{', '.join(consulta.rotulo() for consulta in vacias)}. Que una fuente responda "
            "sin registro no prueba que el registro no exista.",
            "Confirmar en el portal oficial de la fuente antes de dar el punto por verificado.",
            (),
            Certeza.SIN_VERIFICAR,
        )

    rezagadas = contexto.consultas_en(EstadoConsulta.REZAGADO)
    if rezagadas:
        yield hallazgo(
            PR_10,
            Severidad.INFORMATIVA,
            "Estos conjuntos respondieron con datos rezagados: "
            f"{'; '.join(_rezago_en_palabras(c, contexto) for c in rezagadas)}. Lo que ocurrió "
            "después del corte no aparece todavía.",
            "Confirmar el punto en el portal oficial, o repetir la consulta cuando el conjunto "
            "se actualice.",
            (),
            Certeza.SIN_VERIFICAR,
        )


def _rezago_en_palabras(consulta: ConsultaExterna, contexto: ContextoAnalisis) -> str:
    dias = consulta.rezago_dias(contexto.fecha_analisis)
    if dias is None:
        return consulta.rotulo()
    return f"{consulta.rotulo()}, {dias} días de rezago"


PR_10 = DefinicionRegla(
    identificador="PR-10",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Fuentes externas sin confirmar",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_10_fuentes_sin_respuesta,
)


# --------------------------------------------------------------------------------------
# PR-11
# --------------------------------------------------------------------------------------

# La clave 0 del diccionario de referencias está reservada para el proceso completo.
REFERENCIA_PROCESO = 0


def pr_11_proceso_contra_mercado_publico(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Compara el presupuesto del proceso con procesos equivalentes del mercado público.

    Los datos abiertos del SECOP II publican el valor por proceso, no por ítem, así que la
    comparación es de proceso contra proceso: sirve para detectar un presupuesto fuera de
    rango frente a contrataciones del mismo tipo.
    """
    expediente = contexto.expediente
    referencias = contexto.referencias.get(REFERENCIA_PROCESO, ())
    presupuesto = expediente.presupuesto_oficial
    if not referencias or presupuesto is None or presupuesto == 0:
        return
    centro = mediana(tuple(r.valor for r in referencias))
    if centro is None or centro == 0:
        return
    desviacion = desviacion_relativa(presupuesto, centro)
    if desviacion is None or abs(desviacion) <= contexto.umbrales.desviacion_referencia:
        return
    sentido = "por encima" if desviacion > 0 else "por debajo"
    fuentes = ", ".join(sorted({r.fuente for r in referencias}))
    yield hallazgo(
        PR_11,
        Severidad.INFORMATIVA,
        f"El presupuesto del proceso ({formatear_pesos(presupuesto)}) está "
        f"{formatear_porcentaje(abs(desviacion) * 100)} {sentido} de la mediana de "
        f"{len(referencias)} procesos comparables del mercado público "
        f"({formatear_pesos(centro)}), según {fuentes}. La comparación es por proceso, no por "
        "ítem, así que no prueba sobrecosto por sí sola.",
        "Revisar el análisis del sector y dejar constancia de por qué el alcance de este "
        "proceso difiere del promedio del mercado público.",
        (),
    )


PR_11 = DefinicionRegla(
    identificador="PR-11",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Presupuesto frente a procesos comparables del mercado público",
    fundamento=FUNDAMENTO_ESTUDIO_SECTOR,
    evaluador=pr_11_proceso_contra_mercado_publico,
)


# --------------------------------------------------------------------------------------
# PR-12
# --------------------------------------------------------------------------------------


def pr_12_invariabilidad_precios_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que la modificación mantenga los precios unitarios invariables adjudicados."""
    from app.dominio.modificaciones import analizar_viabilidad_modificacion

    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    if not informe.detalle_modificacion.items:
        return
    diag = analizar_viabilidad_modificacion(
        contexto.expediente,
        informe,
        informe.detalle_modificacion,
        contexto.umbrales.tope_adiciones_porcentaje,
    )
    for mensaje in diag.diferencias_precio:
        yield hallazgo(
            PR_12,
            Severidad.ALTA,
            mensaje,
            "Ajustar el precio unitario de la modificación al valor exacto de la oferta "
            "adjudicada, que es invariable durante la ejecución.",
            (),
        )
    for mensaje in diag.diferencias_redondeo:
        yield hallazgo(
            PR_12,
            Severidad.INFORMATIVA,
            mensaje,
            "Verificar el redondeo de centavos en el valor unitario frente al subtotal.",
            (),
        )


PR_12 = DefinicionRegla(
    identificador="PR-12",
    perspectiva=Perspectiva.PRECIOS,
    titulo="Invariabilidad de precios unitarios en la modificación",
    fundamento=(
        "Ley 80 de 1993, artículo 40, y Ley 1150 de 2007, artículo 5: las adiciones deben "
        "liquidarse respetando los precios unitarios fijos de la oferta adjudicada."
    ),
    evaluador=pr_12_invariabilidad_precios_modificacion,
)


REGLAS_PRECIOS: tuple[DefinicionRegla, ...] = (
    PR_01,
    PR_02,
    PR_03,
    PR_04,
    PR_05,
    PR_06,
    PR_07,
    PR_08,
    PR_09,
    PR_10,
    PR_11,
    PR_12,
)
