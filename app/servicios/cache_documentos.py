"""Caché persistente de lectura y clasificación de documentos por huella SHA-256.

Complementa la memoria en RAM de ``leer_documento`` y la memoria OCR de ``memoria_ocr``
para que un PDF ya leído y clasificado no vuelva a procesarse al reiniciar el servidor ni
cuando otro contrato o usuario aporta el mismo archivo.

Si cambia la lógica de extracción o clasificación, hay que subir ``VERSION_CACHE_LECTURA``.
"""

from __future__ import annotations

import logging
from typing import Any

from app.dominio.modelos import TipoDocumento
from app.puertos.extraccion import DocumentoLeido, Tabla
from app.puertos.repositorio import CacheLecturaDocumento, RepositorioNoDisponible
from app.servicios.extraccion_campos import DocumentoClasificado

VERSION_CACHE_LECTURA = 1
_REGISTRO = logging.getLogger("supervision.cache_documentos")


def serializar_clasificado(clasificado: DocumentoClasificado) -> CacheLecturaDocumento:
    """Convierte un ``DocumentoClasificado`` a su entrada serializable para la base."""
    doc = clasificado.documento
    datos = {
        "paginas": list(doc.paginas),
        "tablas": [
            {"pagina": t.pagina, "filas": [list(fila) for fila in t.filas]}
            for t in doc.tablas
        ],
        "error": doc.error,
        "metadatos": dict(doc.metadatos),
        "tipo": clasificado.tipo.value,
        "codigo_formato": clasificado.codigo_formato or "",
    }
    return CacheLecturaDocumento(
        sha256="",
        version_extractor=VERSION_CACHE_LECTURA,
        datos_json=datos,
        paginas=doc.total_paginas,
        paginas_sin_texto=doc.paginas_sin_texto,
        codigo_formato=clasificado.codigo_formato or "",
    )


def deserializar_clasificado(
    entrada: CacheLecturaDocumento,
    *,
    nombre: str,
    ruta: str,
    tipo_manual: str | None = None,
) -> DocumentoClasificado | None:
    """Reconstruye ``DocumentoClasificado`` usando el nombre y ruta actuales."""
    datos = entrada.datos_json or {}
    paginas = tuple(str(p) for p in (datos.get("paginas") or ()))
    tablas = tuple(
        Tabla(
            pagina=int(t.get("pagina") or 1),
            filas=tuple(tuple(str(c) for c in fila) for fila in (t.get("filas") or ())),
        )
        for t in (datos.get("tablas") or ())
        if isinstance(t, dict)
    )
    metadatos_raw = datos.get("metadatos") or {}
    metadatos = {str(k): str(v) for k, v in metadatos_raw.items()} if isinstance(metadatos_raw, dict) else {}
    error = str(datos.get("error") or "")
    if error:
        return None
    tipo_raw = str(datos.get("tipo") or TipoDocumento.DESCONOCIDO.value)
    try:
        tipo = TipoDocumento(tipo_raw)
    except ValueError:
        tipo = TipoDocumento.DESCONOCIDO
    confirmado = False
    if tipo_manual:
        try:
            tipo = TipoDocumento(tipo_manual)
            confirmado = True
        except ValueError:
            confirmado = False
    codigo = str(datos.get("codigo_formato") or entrada.codigo_formato or "") or None
    documento = DocumentoLeido(
        nombre=nombre,
        paginas=paginas,
        tablas=tablas,
        ruta=ruta,
        error="",
        metadatos=metadatos,
    )
    return DocumentoClasificado(documento, tipo, codigo, confirmado)


def obtener_de_cache(
    repositorio: Any,
    sha256: str,
    *,
    nombre: str,
    ruta: str,
    tipo_manual: str | None = None,
) -> DocumentoClasificado | None:
    """Lee una entrada vigente de caché sin propagar fallos de persistencia."""
    if not sha256 or not hasattr(repositorio, "obtener_cache_lectura"):
        return None
    try:
        entrada = repositorio.obtener_cache_lectura(sha256, VERSION_CACHE_LECTURA)
    except RepositorioNoDisponible:
        return None
    except Exception as error:
        _REGISTRO.debug("No se pudo leer cache_lectura_documento (%s): %s", sha256[:12], error)
        return None
    if entrada is None:
        return None
    return deserializar_clasificado(entrada, nombre=nombre, ruta=ruta, tipo_manual=tipo_manual)


def guardar_en_cache(repositorio: Any, sha256: str, clasificado: DocumentoClasificado) -> None:
    """Persiste un resultado de lectura/clasificación si no tuvo error."""
    if (
        not sha256
        or clasificado.documento.error
        or clasificado.tipo_confirmado_por_usuario
        or not hasattr(repositorio, "guardar_cache_lectura")
    ):
        return
    base = serializar_clasificado(clasificado)
    entrada = CacheLecturaDocumento(
        sha256=sha256.lower(),
        version_extractor=base.version_extractor,
        datos_json=base.datos_json,
        paginas=base.paginas,
        paginas_sin_texto=base.paginas_sin_texto,
        codigo_formato=base.codigo_formato,
    )
    try:
        repositorio.guardar_cache_lectura(entrada)
    except RepositorioNoDisponible:
        return
    except Exception as error:
        _REGISTRO.debug("No se pudo escribir cache_lectura_documento (%s): %s", sha256[:12], error)
