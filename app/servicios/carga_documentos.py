"""Reconocimiento de documentos y contratos ya cargados, y el aviso que lo explica."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from typing import Any

from app.dominio.destino_carga import ContratoCandidato, elegir_destino
from app.servicios.huellas import sha256_archivo
from app.servicios.ingesta import Expedientes, ResultadoCarga

MAX_NOMBRES_EN_AVISO = 5


def buscar_destino(
    expedientes: Expedientes,
    filas: Iterable[Any],
    rutas: Sequence[str],
    numero_proceso: str = "",
) -> tuple[str, bool]:
    """Contrato que debe recibir ``rutas`` y si ya las contiene todas.

    ``filas`` son los contratos que la persona puede modificar: quien llama responde por ese
    filtro. Solo se calcula la huella de los archivos guardados cuyo tamaño coincide.
    """
    recibidas = {sha256_archivo(ruta) for ruta in rutas}
    tamanos = {os.path.getsize(ruta) for ruta in rutas}
    candidatos = [
        ContratoCandidato(
            identificador=fila.identificador,
            numero_proceso=fila.numero_proceso or "",
            coincidencias=len(
                recibidas & set(expedientes.huellas(fila.carpeta, tamanos)) if fila.carpeta else ()
            ),
            actualizado=fila.actualizado,
        )
        for fila in filas
    ]
    destino = elegir_destino(candidatos, numero_proceso, len(recibidas))
    completo = any(
        c.identificador == destino and c.coincidencias == len(recibidas) for c in candidatos
    )
    return destino, completo


def _enumerar(nombres: Sequence[str]) -> str:
    visibles = [f"«{nombre}»" for nombre in nombres[:MAX_NOMBRES_EN_AVISO]]
    resto = len(nombres) - len(visibles)
    if resto:
        visibles.append(f"{resto} más")
    if len(visibles) == 1:
        return visibles[0]
    return f"{', '.join(visibles[:-1])} y {visibles[-1]}"


def mensaje_de_carga(resultado: ResultadoCarga) -> str:
    """Explica en una o varias oraciones qué se guardó, qué ya estaba y qué no se admitió."""
    partes: list[str] = []
    total = len(resultado.guardados)
    if total:
        partes.append("Se agregó 1 documento." if total == 1 else f"Se agregaron {total} documentos.")
    repetidos = resultado.ya_cargados
    if len(repetidos) == 1:
        unico = repetidos[0]
        partes.append(
            f"«{unico.nombre}» ya está cargado en este contrato."
            if unico.nombre.lower() == unico.existente.lower()
            else f"«{unico.nombre}» ya está cargado en este contrato como «{unico.existente}»."
        )
    elif repetidos:
        partes.append(
            f"Ya están cargados en este contrato: {_enumerar([r.nombre for r in repetidos])}."
        )
    for version in resultado.versiones:
        partes.append(
            f"«{version.nombre}» tiene un contenido distinto del que ya estaba con ese nombre: "
            f"se guardó como «{version.existente}»."
        )
    if resultado.rechazados:
        partes.append(
            f"No se cargó {_enumerar(resultado.rechazados)}: está vacío o su formato no se admite."
            if len(resultado.rechazados) == 1
            else f"No se cargaron {_enumerar(resultado.rechazados)}: están vacíos o su formato "
            "no se admite."
        )
    return " ".join(partes)


def respuesta_de_carga(resultado: ResultadoCarga) -> dict[str, Any]:
    """Parte común de la respuesta de todas las rutas que reciben documentos."""
    return {
        "agregados": len(resultado.guardados),
        "ya_cargados": [
            {"nombre": r.nombre, "existente": r.existente} for r in resultado.ya_cargados
        ],
        "rechazados": list(resultado.rechazados),
        "mensaje": mensaje_de_carga(resultado),
    }
