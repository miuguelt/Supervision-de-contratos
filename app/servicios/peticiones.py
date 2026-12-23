"""Lectura del cuerpo JSON de una petición con errores claros para quien la envía."""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException, Request


async def leer_cuerpo_json(peticion: Request, *, admite_vacio: bool = False) -> dict[str, Any]:
    """Devuelve el objeto JSON recibido o responde 400 si no lo es."""
    cuerpo = await peticion.body()
    if admite_vacio and not cuerpo:
        return {}
    try:
        datos = json.loads(cuerpo)
    except (ValueError, RecursionError) as error:
        raise HTTPException(
            status_code=400, detail="La solicitud no contiene un JSON válido."
        ) from error
    if not isinstance(datos, dict):
        raise HTTPException(status_code=400, detail="La solicitud debe ser un objeto JSON.")
    return datos
