"""Reglas de análisis técnico y de ingeniería.

Miran la calidad de la especificación y la trazabilidad de la ejecución: si un ítem se puede
recibir con criterio objetivo, si la descripción direcciona la compra hacia una marca y si
cada obligación del contrato tiene una evidencia que un auditor pueda abrir.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from app.dominio.modelos import (
    Certeza,
    Hallazgo,
    Perspectiva,
    Severidad,
)
from app.dominio.normalizacion import clave_rotulo, colapsar_espacios
from app.dominio.reglas.base import (
    ContextoAnalisis,
    DefinicionRegla,
    evidencia_de,
    hallazgo,
    informe_sin_diligenciar,
)

SELECCION_OBJETIVA = (
    "Ley 1150 de 2007, artículo 5, y Decreto 1082 de 2015, artículo 2.2.1.1.2.1.1: las "
    "especificaciones técnicas deben permitir una comparación objetiva de las ofertas."
)
SUPERVISION = (
    "Ley 1474 de 2011, artículo 83: el seguimiento técnico del contrato debe constar en el "
    "expediente con soportes verificables."
)

# Expresiones que dejan el recibo a satisfacción al criterio de quien recibe.
FRASES_ABIERTAS = (
    "a convenir",
    "a escoger",
    "según indicación",
    "segun indicacion",
    "o similar",
    "o equivalente",
    "entre otros",
    "etc",
    "las demás que",
    "las demas que",
)

# Marcas, sellos y referencias que pueden direccionar la compra.
MARCAS_Y_SELLOS = (
    "fifa",
    "dimayor",
    "fivb",
    "thermotech",
    "thermobonded",
    "enebe",
    "yumbolon",
    "lacoste",
    "montecatine",
)

# Términos que, en una descripción, indican que hay magnitud verificable.
SENALES_MEDIBLES = (
    "cm",
    "mm",
    "kg",
    "gr",
    "g)",
    "metro",
    "litro",
    "pulgada",
    "watt",
    "voltio",
    "norma",
    "iso",
    "ntc",
    "%",
)

# Referencias de catálogo: «AB-1234», «CTT900» y también «9819D», como la malla de tenis de
# mesa del expediente real, donde el código empieza por dígitos.
_RE_REFERENCIA = re.compile(r"\b[A-Z]{1,4}-?\d{3,5}[A-Z]?\b|\b\d{4,6}[A-Z]\b")


def _descripcion(texto: str) -> str:
    return colapsar_espacios(texto).lower()


# --------------------------------------------------------------------------------------
# IN-01
# --------------------------------------------------------------------------------------


def in_01_especificacion_abierta(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Señala los ítems cuya especificación deja el recibo a satisfacción al criterio."""
    for item in contexto.expediente.items:
        texto = _descripcion(item.descripcion)
        encontradas = [f for f in FRASES_ABIERTAS if f in texto]
        if not encontradas:
            continue
        yield hallazgo(
            IN_01,
            Severidad.MEDIA,
            f"La especificación del ítem {item.numero} queda abierta por la expresión "
            f"«{encontradas[0]}»: el recibo a satisfacción dependería del criterio de quien "
            "reciba, no de una condición verificable.",
            "Fijar la condición en el estudio previo (talla, color, modelo o referencia) o "
            "definir el procedimiento de aprobación previa por el supervisor.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


IN_01 = DefinicionRegla(
    identificador="IN-01",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Especificación técnica no verificable",
    fundamento=SELECCION_OBJETIVA,
    evaluador=in_01_especificacion_abierta,
)


# --------------------------------------------------------------------------------------
# IN-02
# --------------------------------------------------------------------------------------


def in_02_marca_o_referencia(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Detecta marcas, sellos de certificación privada y referencias de catálogo."""
    for item in contexto.expediente.items:
        texto = _descripcion(item.descripcion)
        marcas = sorted({m for m in MARCAS_Y_SELLOS if m in texto})
        referencias = sorted(set(_RE_REFERENCIA.findall(item.descripcion)))
        if not marcas and not referencias:
            continue
        detalle = []
        if marcas:
            detalle.append("marcas o sellos: " + ", ".join(m.upper() for m in marcas))
        if referencias:
            detalle.append("referencias de catálogo: " + ", ".join(referencias[:3]))
        yield hallazgo(
            IN_02,
            Severidad.MEDIA if marcas else Severidad.INFORMATIVA,
            f"La descripción del ítem {item.numero} incluye " + "; ".join(detalle) + ". Exigir "
            "una certificación privada o una referencia de catálogo restringe la oferta a un "
            "fabricante.",
            "Reemplazar la marca o el sello por las características técnicas verificables que se "
            "requieren (material, capacidad, rendimiento, dimensiones o norma técnica) y admitir "
            "cualquier producto que las cumpla.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


IN_02 = DefinicionRegla(
    identificador="IN-02",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Marca, sello o referencia que direcciona la compra",
    fundamento=SELECCION_OBJETIVA,
    evaluador=in_02_marca_o_referencia,
)


# --------------------------------------------------------------------------------------
# IN-03
# --------------------------------------------------------------------------------------


def in_03_unidades_de_medida(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa que las unidades de medida de la tabla sean consistentes y estén presentes."""
    items = contexto.expediente.items
    if not items:
        return

    sin_unidad = [i for i in items if not i.unidad.strip()]
    if sin_unidad:
        numeros = ", ".join(str(i.numero) for i in sin_unidad)
        yield hallazgo(
            IN_03,
            Severidad.MEDIA,
            f"Los ítems {numeros} no indican unidad de medida.",
            "Declarar la unidad de medida de cada ítem: sin ella no hay forma de verificar la "
            "cantidad entregada.",
            (),
        )

    variantes: dict[str, set[str]] = {}
    for item in items:
        if not item.unidad.strip():
            continue
        variantes.setdefault(clave_rotulo(item.unidad), set()).add(item.unidad.strip())
    mezcladas = {clave: formas for clave, formas in variantes.items() if len(formas) > 1}
    if mezcladas:
        detalle = "; ".join(
            f"{clave}: " + ", ".join(sorted(formas)) for clave, formas in sorted(mezcladas.items())
        )
        yield hallazgo(
            IN_03,
            Severidad.INFORMATIVA,
            f"La tabla escribe la misma unidad de varias formas ({detalle}). No afecta el "
            "resultado, pero dificulta consolidar cantidades y cargarlas al SECOP II.",
            "Unificar la escritura de las unidades de medida en el estudio y en la lista de "
            "artículos.",
            (),
        )


IN_03 = DefinicionRegla(
    identificador="IN-03",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Unidades de medida de la lista de ítems",
    fundamento=SELECCION_OBJETIVA,
    evaluador=in_03_unidades_de_medida,
)


# --------------------------------------------------------------------------------------
# IN-04
# --------------------------------------------------------------------------------------


def in_04_descripcion_sin_magnitud(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Marca los ítems cuya descripción no contiene ninguna magnitud verificable."""
    for item in contexto.expediente.items:
        texto = _descripcion(item.descripcion)
        if len(texto) < 20:
            yield hallazgo(
                IN_04,
                Severidad.ALTA,
                f"El ítem {item.numero} tiene una descripción demasiado breve para contratar: "
                f"«{item.descripcion}».",
                "Redactar la ficha técnica del ítem con material, dimensiones, tolerancias y "
                "garantía.",
                evidencia_de(item.origen, item.descripcion[:200]),
            )
            continue
        if any(senal in texto for senal in SENALES_MEDIBLES):
            continue
        yield hallazgo(
            IN_04,
            Severidad.MEDIA,
            f"La descripción del ítem {item.numero} no contiene ninguna magnitud, norma técnica "
            "ni tolerancia que permita verificar lo entregado.",
            "Agregar al menos una magnitud medible o la norma técnica aplicable.",
            evidencia_de(item.origen, item.descripcion[:200]),
        )


IN_04 = DefinicionRegla(
    identificador="IN-04",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Descripción sin magnitud verificable",
    fundamento=SELECCION_OBJETIVA,
    evaluador=in_04_descripcion_sin_magnitud,
)


# --------------------------------------------------------------------------------------
# IN-05
# --------------------------------------------------------------------------------------


def in_05_codigo_unspsc(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Comprueba que los ítems tengan clasificación UNSPSC asociada al proceso."""
    expediente = contexto.expediente
    if not expediente.items:
        return
    if not expediente.unspsc:
        yield hallazgo(
            IN_05,
            Severidad.MEDIA,
            "El proceso no declara códigos UNSPSC, así que no es posible clasificar los bienes "
            "ni comparar precios con el histórico del mercado público.",
            "Clasificar el objeto con el código UNSPSC correspondiente antes de publicar.",
            (),
        )
        return
    sin_codigo = [i for i in expediente.items if not i.unspsc]
    if sin_codigo and len(sin_codigo) == len(expediente.items):
        yield hallazgo(
            IN_05,
            Severidad.INFORMATIVA,
            f"El proceso declara {len(expediente.unspsc)} códigos UNSPSC, pero ninguno está "
            "asignado a un ítem concreto: el contraste de precios por código queda limitado.",
            "Asociar cada ítem a su código UNSPSC en la lista de artículos del SECOP II.",
            (),
            Certeza.SIN_VERIFICAR,
        )


IN_05 = DefinicionRegla(
    identificador="IN-05",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Clasificación UNSPSC de los ítems",
    fundamento=(
        "Decreto 1082 de 2015, artículo 2.2.1.1.1.3.1: el plan anual de adquisiciones y los "
        "documentos del proceso identifican los bienes con el clasificador de bienes y servicios."
    ),
    evaluador=in_05_codigo_unspsc,
)


# --------------------------------------------------------------------------------------
# IN-06
# --------------------------------------------------------------------------------------


def in_06_trazabilidad_obligaciones(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Revisa que cada obligación incluida del informe tenga actividad y evidencia identificable."""
    informe = contexto.informe
    if informe is None or not informe.obligaciones or informe_sin_diligenciar(informe):
        return

    aplicables = [o for o in informe.obligaciones if o.incluida]
    if not aplicables:
        return

    sin_actividad = [o for o in aplicables if not o.actividad.strip()]
    if sin_actividad:
        numeros = ", ".join(str(o.numero) for o in sin_actividad)
        yield hallazgo(
            IN_06,
            Severidad.ALTA,
            f"Las obligaciones {numeros} no reportan actividad realizada en el periodo.",
            "Describir qué se hizo frente a cada obligación, o escribir «no se ha presentado» "
            "cuando la obligación no se activó en el periodo.",
            (),
        )

    sin_evidencia = [
        o
        for o in aplicables
        if o.actividad.strip()
        and not o.evidencia.strip()
        and clave_rotulo(o.actividad) not in {"NO SE HA PRESENTADO", "N/A"}
    ]
    if sin_evidencia:
        numeros = ", ".join(str(o.numero) for o in sin_evidencia)
        yield hallazgo(
            IN_06,
            Severidad.ALTA,
            f"Las obligaciones {numeros} reportan actividad sin indicar producto ni evidencia.",
            "Señalar para cada obligación el soporte concreto: acta, informe, certificado o "
            "registro fotográfico, con su ubicación en el expediente.",
            (),
        )

    genericas = [
        o
        for o in aplicables
        if o.evidencia.strip() and _evidencia_generica(o.evidencia)
    ]
    if genericas:
        numeros = ", ".join(str(o.numero) for o in genericas)
        yield hallazgo(
            IN_06,
            Severidad.MEDIA,
            f"La evidencia de las obligaciones {numeros} remite a un archivo sin identificar el "
            "documento (por ejemplo «se encuentra en el archivo de la gestión financiera»). Un "
            "auditor no puede abrirla con esa referencia.",
            "Citar el documento con su nombre, número y fecha, y anexarlo al informe.",
            (),
        )


def _evidencia_generica(texto: str) -> bool:
    clave = clave_rotulo(texto)
    sin_numero = not any(c.isdigit() for c in texto)
    remite_a_archivo = "ARCHIVO" in clave or "DOCUMENTOS DEL PROVEEDOR" in clave
    return remite_a_archivo and sin_numero


IN_06 = DefinicionRegla(
    identificador="IN-06",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Trazabilidad entre obligación, actividad y evidencia",
    fundamento=SUPERVISION,
    evaluador=in_06_trazabilidad_obligaciones,
)


# --------------------------------------------------------------------------------------
# IN-07
# --------------------------------------------------------------------------------------


def in_07_obligaciones_sin_reportar(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Compara las obligaciones exigibles de los estudios previos con las del informe."""
    from app.dominio.evidencias_obligaciones import _RE_NO_APLICA

    informe = contexto.informe
    expediente = contexto.expediente
    if informe is None or not expediente.obligaciones:
        return
    reportadas = {clave_rotulo(o.texto)[:80] for o in informe.obligaciones}
    faltantes = [
        o
        for o in expediente.obligaciones
        if not _RE_NO_APLICA.search(clave_rotulo(o.texto))
        and clave_rotulo(o.texto)[:80] not in reportadas
    ]
    if not faltantes:
        return
    yield hallazgo(
        IN_07,
        Severidad.MEDIA,
        f"{len(faltantes)} obligaciones de los estudios previos no aparecen en la tabla de "
        f"ejecución del informe (por ejemplo, la número {faltantes[0].numero}).",
        "Incluir en el informe todas las obligaciones del contrato: el informe es el documento "
        "donde consta su cumplimiento.",
        evidencia_de(faltantes[0].origen, faltantes[0].texto[:200]),
    )


IN_07 = DefinicionRegla(
    identificador="IN-07",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Obligaciones del contrato ausentes del informe",
    fundamento=SUPERVISION,
    evaluador=in_07_obligaciones_sin_reportar,
)


# --------------------------------------------------------------------------------------
# IN-08
# --------------------------------------------------------------------------------------


def in_08_plazo_frente_al_objeto(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando el plazo de entrega resulta corto frente al número de ítems."""
    expediente = contexto.expediente
    if expediente.plazo_dias is None or not expediente.items:
        return
    items_por_dia = len(expediente.items) / max(expediente.plazo_dias, 1)
    if items_por_dia <= 1:
        return
    yield hallazgo(
        IN_08,
        Severidad.INFORMATIVA,
        f"El proceso exige entregar {len(expediente.items)} ítems distintos en "
        f"{expediente.plazo_dias} días ({items_por_dia:.1f} ítems por día en promedio). "
        "Ese ritmo de entrega es exigente y requiere seguimiento cercano.",
        "Verificar con el contratista el cronograma de entregas parciales y dejarlo acordado en "
        "el acta de inicio.",
        (),
    )


IN_08 = DefinicionRegla(
    identificador="IN-08",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Plazo de ejecución frente al volumen del objeto",
    fundamento=(
        "Decreto 1082 de 2015, artículo 2.2.1.1.2.1.1: los estudios previos deben establecer el "
        "plazo en función de las condiciones técnicas del objeto."
    ),
    evaluador=in_08_plazo_frente_al_objeto,
)


# --------------------------------------------------------------------------------------
# IN-09
# --------------------------------------------------------------------------------------


def in_09_obligaciones_siga(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica que el informe cubra las obligaciones del sistema integrado de gestión."""
    informe = contexto.informe
    if informe is None or informe_sin_diligenciar(informe):
        return
    if informe.obligaciones_siga:
        return
    if not informe.obligaciones:
        return
    yield hallazgo(
        IN_09,
        Severidad.MEDIA,
        "El informe no relaciona las obligaciones del Sistema Integrado de Gestión y "
        "Autocontrol (SIGA) aplicables al objeto contractual: registro fotográfico, entrega de "
        "elementos de protección personal, reporte de incidentes, afiliación a la administradora "
        "de riesgos laborales o manejo ambiental, según corresponda.",
        "Incorporar la sección del sistema integrado de gestión acorde al objeto del contrato, "
        "que debe presentarse tres días antes de finalizar el contrato.",
        (),
    )


IN_09 = DefinicionRegla(
    identificador="IN-09",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Obligaciones de seguridad, salud y ambiente",
    fundamento=(
        "Decreto 1072 de 2015, artículo 2.2.4.6.28, numeral 6: obligaciones del contratante "
        "frente al sistema de gestión de la seguridad y salud en el trabajo de sus contratistas."
    ),
    evaluador=in_09_obligaciones_siga,
)


# --------------------------------------------------------------------------------------
# IN-10
# --------------------------------------------------------------------------------------


def in_10_coherencia_tecnica_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Verifica correspondencia de ítems, unidades y repetidos en la modificación."""
    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    items_mod = informe.detalle_modificacion.items
    if not items_mod:
        return

    contrato = {item.numero: item for item in contexto.expediente.items}
    nuevos: list[int] = []
    unidades_distintas: list[int] = []
    repetidos: list[int] = []

    for item in items_mod:
        if "+" in item.origen_solicitud:
            repetidos.append(item.numero)
        ref = contrato.get(item.numero)
        if contrato and ref is None:
            nuevos.append(item.numero)
            continue
        if (
            ref is not None
            and ref.unidad.strip()
            and item.unidad.strip()
            and clave_rotulo(ref.unidad) != clave_rotulo(item.unidad)
        ):
            unidades_distintas.append(item.numero)

    if nuevos:
        yield hallazgo(
            IN_10,
            Severidad.MEDIA,
            "Los ítems "
            + ", ".join(str(n) for n in nuevos)
            + " de la modificación no figuran en los ítems del contrato inicial.",
            "Confirmar si corresponden a equivalencia técnica justificada o excluirlos si "
            "exceden el alcance pactado.",
            (),
        )
    if unidades_distintas:
        yield hallazgo(
            IN_10,
            Severidad.MEDIA,
            "Los ítems "
            + ", ".join(str(n) for n in unidades_distintas)
            + " cambian la unidad de medida frente al contrato inicial.",
            "Unificar la unidad de medida con la del estudio de mercado y la oferta adjudicada.",
            (),
        )
    if repetidos:
        yield hallazgo(
            IN_10,
            Severidad.INFORMATIVA,
            "Los ítems "
            + ", ".join(str(n) for n in repetidos)
            + " provienen de más de una solicitud de área y quedaron consolidados en la tabla.",
            "Confirmar con las áreas requirentes que las cantidades sumadas no están duplicadas.",
            (),
        )


IN_10 = DefinicionRegla(
    identificador="IN-10",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Coherencia técnica de los ítems en la modificación",
    fundamento=SELECCION_OBJETIVA,
    evaluador=in_10_coherencia_tecnica_modificacion,
)


# --------------------------------------------------------------------------------------
# IN-11
# --------------------------------------------------------------------------------------


def in_11_plazo_modificacion(contexto: ContextoAnalisis) -> Iterator[Hallazgo]:
    """Advierte cuando una adición se tramita sobre plazo vencido o muy próximo a vencer."""
    from app.dominio.modelos import TipoModificacion
    from app.dominio.normalizacion import a_fecha, formatear_fecha

    informe = contexto.informe
    if informe is None or not informe.detalle_modificacion.activa:
        return
    detalle = informe.detalle_modificacion
    if detalle.tipo is not TipoModificacion.ADICION_VALOR:
        return
    fin = a_fecha(informe.fecha_terminacion.valor)
    if fin is None:
        return
    dias_restantes = (fin - contexto.fecha_analisis).days
    if dias_restantes < 0:
        yield hallazgo(
            IN_11,
            Severidad.ALTA,
            f"Se solicita adicionar cantidades cuando el contrato venció el "
            f"{formatear_fecha(fin)}: no es procedente adicionar un contrato vencido.",
            "Verificar la fecha de terminación vigente o abstenerse de adicionar.",
            (),
        )
    elif dias_restantes <= 7 and len(detalle.items) >= 5:
        yield hallazgo(
            IN_11,
            Severidad.INFORMATIVA,
            f"Faltan {dias_restantes} días para el vencimiento ({formatear_fecha(fin)}) y la "
            f"adición incluye {len(detalle.items)} ítems distintos.",
            "Evaluar si el contratista alcanza a entregar en el plazo restante o tramitar "
            "modificación mixta (adición y prórroga).",
            (),
        )


IN_11 = DefinicionRegla(
    identificador="IN-11",
    perspectiva=Perspectiva.INGENIERIA,
    titulo="Viabilidad del plazo frente a la adición solicitada",
    fundamento=(
        "Decreto 1082 de 2015, artículo 2.2.1.1.2.1.1, y Ley 1474 de 2011, artículo 83: el "
        "plazo contractual debe permitir la entrega real de los bienes adicionados."
    ),
    evaluador=in_11_plazo_modificacion,
)


REGLAS_INGENIERIA: tuple[DefinicionRegla, ...] = (
    IN_01,
    IN_02,
    IN_03,
    IN_04,
    IN_05,
    IN_06,
    IN_07,
    IN_08,
    IN_09,
    IN_10,
    IN_11,
)
