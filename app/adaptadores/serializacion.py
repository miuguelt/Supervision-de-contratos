"""Conversión entre los modelos del dominio y estructuras JSON.

Se usa en tres sitios: la interfaz web, la persistencia en PostgreSQL y las pruebas doradas.
Por eso la conversión es de ida y vuelta exacta: un ``Decimal`` vuelve como ``Decimal`` y una
fecha como ``date``, no como texto.

El recorrido se guía por las anotaciones de tipo de cada ``dataclass``, así que agregar un
campo al modelo no obliga a tocar este módulo.
"""

from __future__ import annotations

import types
import typing
from dataclasses import MISSING, fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, get_args, get_origin


def a_dict(valor: Any) -> Any:
    """Convierte modelos del dominio a estructuras admitidas por JSON."""
    if valor is None or isinstance(valor, (str, int, float, bool)):
        return valor
    if isinstance(valor, Enum):
        return valor.value
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if is_dataclass(valor) and not isinstance(valor, type):
        return {campo.name: a_dict(getattr(valor, campo.name)) for campo in fields(valor)}
    if isinstance(valor, dict):
        return {str(clave): a_dict(elemento) for clave, elemento in valor.items()}
    if isinstance(valor, (list, tuple, set, frozenset)):
        return [a_dict(elemento) for elemento in valor]
    return str(valor)


def _sin_opcional(anotacion: Any) -> tuple[Any, bool]:
    """Separa ``X | None`` en ``X`` y la marca de opcionalidad."""
    origen = get_origin(anotacion)
    if origen in (typing.Union, types.UnionType):
        argumentos = [a for a in get_args(anotacion) if a is not type(None)]
        if len(argumentos) == 1:
            return argumentos[0], True
        return argumentos[0], True
    return anotacion, False


def desde_dict(tipo: Any, datos: Any) -> Any:
    """Reconstruye un valor del dominio a partir de su forma JSON.

    Cuando el dato viene vacío y el tipo admite ``None``, devuelve ``None``. Cuando el dato no
    se puede interpretar como el tipo pedido, devuelve ``None`` en lugar de fallar: los datos
    llegan de un formulario web y de un expediente, no de una fuente confiable.
    """
    anotacion, opcional = _sin_opcional(tipo)

    if datos is None:
        return None if opcional else _vacio(anotacion)

    if anotacion in (str, Any):
        return datos if isinstance(datos, str) else str(datos)
    if anotacion is bool:
        return bool(datos)
    if anotacion is int:
        try:
            return int(datos)
        except (TypeError, ValueError):
            return None
    if anotacion is float:
        try:
            return float(datos)
        except (TypeError, ValueError):
            return None
    if anotacion is Decimal:
        try:
            return Decimal(str(datos))
        except Exception:
            return None
    if anotacion is datetime:
        return _a_datetime(datos)
    if anotacion is date:
        return _a_date(datos)

    if isinstance(anotacion, type) and issubclass(anotacion, Enum):
        try:
            return anotacion(datos)
        except ValueError:
            return None

    origen = get_origin(anotacion)
    if origen in (tuple,):
        argumentos = get_args(anotacion)
        if len(argumentos) == 2 and argumentos[1] is Ellipsis:
            return tuple(desde_dict(argumentos[0], e) for e in (datos or ()))
        return tuple(desde_dict(a, e) for a, e in zip(argumentos, datos or ()))
    if origen in (list,):
        argumentos = get_args(anotacion) or (Any,)
        return [desde_dict(argumentos[0], e) for e in (datos or [])]
    if origen in (dict,):
        argumentos = get_args(anotacion) or (str, Any)
        return {
            str(clave): desde_dict(argumentos[1], elemento)
            for clave, elemento in (datos or {}).items()
        }
    if origen in (frozenset, set):
        argumentos = get_args(anotacion) or (Any,)
        constructor = frozenset if origen is frozenset else set
        return constructor(desde_dict(argumentos[0], e) for e in (datos or []))

    if is_dataclass(anotacion):
        if not isinstance(datos, dict):
            # Se pidió un modelo y llegó otra cosa: no se construye a medias.
            return None
        anotaciones = typing.get_type_hints(anotacion)
        argumentos_constructor: dict[str, Any] = {}
        for campo in fields(anotacion):
            if campo.name not in datos:
                continue
            argumentos_constructor[campo.name] = desde_dict(
                anotaciones[campo.name], datos[campo.name]
            )
        return anotacion(**argumentos_constructor)

    return datos


def _vacio(anotacion: Any) -> Any:
    origen = get_origin(anotacion)
    if anotacion is str:
        return ""
    if origen is tuple:
        return ()
    if origen is list:
        return []
    if origen is dict:
        return {}
    if is_dataclass(anotacion) and isinstance(anotacion, type):
        obligatorios = [
            campo
            for campo in fields(anotacion)
            if campo.default is MISSING and campo.default_factory is MISSING  # type: ignore[misc]
        ]
        if obligatorios:
            return None
        return anotacion()
    return None


def _a_datetime(datos: Any) -> datetime | None:
    if isinstance(datos, datetime):
        return datos
    try:
        return datetime.fromisoformat(str(datos))
    except ValueError:
        return None


def _a_date(datos: Any) -> date | None:
    if isinstance(datos, datetime):
        return datos.date()
    if isinstance(datos, date):
        return datos
    try:
        return date.fromisoformat(str(datos)[:10])
    except ValueError:
        return None
