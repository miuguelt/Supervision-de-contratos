"""Infraestructura común del catálogo de reglas.

Una regla es una función pura que recibe el contexto del análisis y devuelve los hallazgos
que encuentra. No lanza excepciones para señalar un problema del expediente: un problema del
expediente es un hallazgo, no un error del programa.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    EstadoConsulta,
    EstadoResaltado,
    Evidencia,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Origen,
    Perspectiva,
    PrecioReferencia,
    Severidad,
)


@dataclass(frozen=True)
class Umbrales:
    """Valores que calibran las reglas y que la entidad puede ajustar sin tocar el código."""

    dispersion_maxima: Decimal = Decimal("0.30")
    desviacion_atipica: Decimal = Decimal("0.50")
    desviacion_referencia: Decimal = Decimal("0.25")
    antiguedad_cotizacion_meses: int = 6
    minimo_cotizaciones: int = 3
    tope_adiciones_porcentaje: Decimal = Decimal("50")
    tolerancia_monto: Decimal = Decimal("1")
    tolerancia_porcentaje: Decimal = Decimal("0.05")
    menor_cuantia_entidad: Decimal | None = None
    dias_publicidad_secop: int = 3
    dias_vigencia_antecedentes: int = 30
    dias_alerta_vencimiento_contrato: int = 15
    meses_liquidacion_bilateral: int = 4
    meses_liquidacion_unilateral: int = 2
    # Días de rezago del conjunto público a partir de los cuales el dato deja de confirmar.
    # Quince, porque el ciclo de decisión del supervisor es el del pago: un conjunto con más
    # rezago no puede confirmar una póliza aprobada la semana pasada.
    dias_rezago_fuente: int = 15


@dataclass
class ContextoAnalisis:
    """Todo lo que una regla necesita para decidir, sin tocar disco ni red.

    ``consultas_externas`` es el registro de lo que se le preguntó a cada fuente pública.
    ``fuentes_sin_respuesta`` es la lista de texto anterior al registro, que se conserva
    porque un análisis guardado antes de este cambio solo trae esa lista: ambas se leen
    juntas por ``sin_respuesta()``.
    """

    expediente: Expediente
    informe: InformeSupervision | None = None
    referencias: dict[int, tuple[PrecioReferencia, ...]] = field(default_factory=dict)
    textos: dict[str, tuple[str, ...]] = field(default_factory=dict)
    ipc: dict[str, Decimal] = field(default_factory=dict)
    fuentes_sin_respuesta: tuple[str, ...] = ()
    consultas_externas: tuple[ConsultaExterna, ...] = ()
    fecha_analisis: date = field(default_factory=date.today)
    umbrales: Umbrales = field(default_factory=Umbrales)

    def sin_respuesta(self) -> tuple[str, ...]:
        """Rótulos de las fuentes que no respondieron, del registro y de la lista heredada."""
        del_registro = tuple(
            consulta.rotulo()
            for consulta in self.consultas_en(EstadoConsulta.SIN_RESPUESTA)
        )
        return self.fuentes_sin_respuesta + del_registro

    def consultas_en(self, *estados: EstadoConsulta) -> tuple[ConsultaExterna, ...]:
        """Consultas del registro cuyo resultado es uno de los estados pedidos."""
        return tuple(
            consulta for consulta in self.consultas_externas if consulta.estado in estados
        )


Evaluador = Callable[[ContextoAnalisis], Iterable[Hallazgo]]


@dataclass(frozen=True)
class DefinicionRegla:
    """Declaración de una regla del catálogo."""

    identificador: str
    perspectiva: Perspectiva
    titulo: str
    fundamento: str
    evaluador: Evaluador


def evidencia_de(origen: Origen | None, texto: str, respaldo: str = "") -> tuple[Evidencia, ...]:
    """Construye la tupla de evidencia de un hallazgo, si hay de dónde citarla."""
    if origen is None:
        return ()
    return (Evidencia(origen=origen, texto=texto if not respaldo else f"{texto} — {respaldo}"),)


def hallazgo(
    definicion: DefinicionRegla,
    severidad: Severidad,
    descripcion: str,
    recomendacion: str,
    evidencias: tuple[Evidencia, ...] = (),
    certeza: Certeza = Certeza.VERIFICADO,
) -> Hallazgo:
    """Crea un hallazgo heredando identificador, perspectiva, título y fundamento de la regla."""
    return Hallazgo(
        regla=definicion.identificador,
        perspectiva=definicion.perspectiva,
        severidad=severidad,
        titulo=definicion.titulo,
        descripcion=descripcion,
        recomendacion=recomendacion,
        fundamento=definicion.fundamento,
        certeza=certeza,
        evidencias=evidencias,
    )


def informe_sin_diligenciar(informe: InformeSupervision | None) -> bool:
    """Indica si el informe es todavia un borrador recien precargado.

    Importa porque un expediente precontractual no tiene polizas, facturas ni planillas: las
    reglas que revisan el informe no deben reportar como defecto lo que el supervisor aun no
    ha escrito. Mientras el informe este en blanco, se reporta una sola vez que falta
    diligenciarlo.
    """
    if informe is None:
        return True
    return (
        not informe.garantias
        and not informe.avance_financiero
        and not informe.seguridad_social
        and not any(
            obligacion.actividad.strip() and obligacion.resaltado is EstadoResaltado.NINGUNO
            for obligacion in informe.obligaciones
        )
    )


def mediana(valores: tuple[Decimal, ...]) -> Decimal | None:
    """Mediana de una serie de montos."""
    if not valores:
        return None
    ordenados = sorted(valores)
    medio = len(ordenados) // 2
    if len(ordenados) % 2 == 1:
        return ordenados[medio]
    return (ordenados[medio - 1] + ordenados[medio]) / Decimal(2)


def promedio(valores: tuple[Decimal, ...]) -> Decimal | None:
    """Promedio aritmético de una serie de montos."""
    if not valores:
        return None
    return sum(valores, Decimal(0)) / Decimal(len(valores))


def coeficiente_variacion(valores: tuple[Decimal, ...]) -> Decimal | None:
    """Dispersión relativa de una serie, como desviación estándar sobre el promedio.

    Devuelve ``None`` con menos de dos valores o con promedio cero, porque en esos casos la
    dispersión relativa no está definida.
    """
    if len(valores) < 2:
        return None
    media = promedio(valores)
    if media is None or media == 0:
        return None
    varianza = sum(((v - media) ** 2 for v in valores), Decimal(0)) / Decimal(len(valores))
    desviacion = varianza.sqrt()
    return desviacion / media


def desviacion_relativa(valor: Decimal, referencia: Decimal) -> Decimal | None:
    """Diferencia proporcional entre un valor y su referencia."""
    if referencia == 0:
        return None
    return (valor - referencia) / referencia


__all__ = [
    "ContextoAnalisis",
    "DefinicionRegla",
    "Evaluador",
    "Umbrales",
    "coeficiente_variacion",
    "desviacion_relativa",
    "evidencia_de",
    "hallazgo",
    "informe_sin_diligenciar",
    "mediana",
    "promedio",
    "Certeza",
    "Expediente",
    "Perspectiva",
    "Severidad",
]
