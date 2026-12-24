"""Servicios de colaboración, indexación SHA-256, preflight y clasificación con caché."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from typing import Any

from app.dominio.destino_carga import (
    CandidatoCompartido,
    NivelCoincidencia,
    evaluar_acceso_compartido,
)
from app.puertos.repositorio import EntradaIndiceDocumento, RepositorioNoDisponible
from app.servicios.cache_documentos import guardar_en_cache, obtener_de_cache
from app.servicios.extraccion_campos import DocumentoClasificado
from app.servicios.huellas import sha256_archivo
from app.servicios.ingesta import clasificar_documentos

_REGISTRO = logging.getLogger("supervision.acceso_compartido")


def indexar_documentos_contrato(
    repositorio: Any,
    analisis_id: str,
    rutas: Sequence[str],
    *,
    clasificados: Sequence[DocumentoClasificado] = (),
    subido_por: str = "",
) -> None:
    """Actualiza ``documentos_indice`` con la huella SHA-256 de cada archivo del contrato."""
    if not analisis_id or not rutas or not hasattr(repositorio, "registrar_documentos_indice"):
        return
    tipos_por_nombre = {c.documento.nombre: c.tipo.value for c in clasificados}
    entradas: list[EntradaIndiceDocumento] = []
    for ruta in rutas:
        if not os.path.isfile(ruta):
            continue
        nombre = os.path.basename(ruta)
        try:
            huella = sha256_archivo(ruta)
            tamano = os.path.getsize(ruta)
        except OSError:
            continue
        entradas.append(
            EntradaIndiceDocumento(
                analisis_id=analisis_id,
                sha256=huella,
                nombre_archivo=nombre,
                ruta_relativa=nombre,
                tamano_bytes=tamano,
                tipo_documento=tipos_por_nombre.get(nombre, "desconocido"),
                subido_por=subido_por,
            )
        )
    if not entradas:
        return
    try:
        repositorio.registrar_documentos_indice(analisis_id, entradas)
    except RepositorioNoDisponible:
        return
    except Exception as error:
        _REGISTRO.debug("No se pudo indexar documentos de %s: %s", analisis_id, error)


def clasificar_con_cache(
    repositorio: Any,
    rutas: tuple[str, ...],
    tipos_elegidos: dict[str, str] | None = None,
    clasificar_fn: Callable[..., tuple[DocumentoClasificado, ...]] = clasificar_documentos,
) -> tuple[DocumentoClasificado, ...]:
    """Clasifica documentos reutilizando ``cache_lectura_documento`` por SHA-256."""
    elegidos = tipos_elegidos or {}
    resultados: list[DocumentoClasificado | None] = [None] * len(rutas)
    pendientes_idx: list[int] = []
    pendientes_rutas: list[str] = []
    huellas_pendientes: list[str] = []

    for indice, ruta in enumerate(rutas):
        nombre = os.path.basename(ruta)
        try:
            huella = sha256_archivo(ruta)
        except OSError:
            huella = ""
        tipo_manual = elegidos.get(nombre)
        acierto = (
            obtener_de_cache(
                repositorio, huella, nombre=nombre, ruta=ruta, tipo_manual=tipo_manual
            )
            if huella
            else None
        )
        if acierto is not None:
            resultados[indice] = acierto
        else:
            pendientes_idx.append(indice)
            pendientes_rutas.append(ruta)
            huellas_pendientes.append(huella)

    if pendientes_rutas:
        calculados = clasificar_fn(tuple(pendientes_rutas), tipos_elegidos)
        for indice, huella, clasificado in zip(pendientes_idx, huellas_pendientes, calculados):
            resultados[indice] = clasificado
            if huella:
                guardar_en_cache(repositorio, huella, clasificado)

    return tuple(r for r in resultados if r is not None)


def evaluar_preflight_archivos(
    *,
    repositorio: Any,
    archivos: Sequence[dict[str, Any]],
    numero_proceso: str,
    usuario_id: str,
    registrar_auditoria: Callable[..., None] | None = None,
    es_coordinacion: bool = False,
) -> dict[str, Any]:
    """Resuelve por SHA-256 si los archivos ya pertenecen a un contrato existente.

    - Vínculo fuerte (mismo propietario, coordinación o prueba fuerte): vincula como
      colaborador (si no lo era) y devuelve solo los archivos faltantes por subir.
    - Coincidencia débil con contrato ajeno: no revela contenido y crea una solicitud
      de acceso pendiente para el propietario y coordinación.
    - Sin coincidencia: devuelve ``estado = "nuevo"`` para carga normal.
    """
    hashes = [str(a.get("sha256") or "").strip().lower() for a in archivos if a.get("sha256")]
    if not hashes and not (numero_proceso or "").strip():
        return {"estado": "nuevo", "faltantes": [a.get("nombre", "") for a in archivos]}
    if not hasattr(repositorio, "buscar_contratos_por_sha256"):
        return {"estado": "nuevo", "faltantes": [a.get("nombre", "") for a in archivos]}

    encontrados = repositorio.buscar_contratos_por_sha256(hashes, numero_proceso)
    if not encontrados:
        return {"estado": "nuevo", "faltantes": [a.get("nombre", "") for a in archivos]}

    # Prioriza si el usuario ya tiene acceso (propietario o colaborador).
    propios = [
        f
        for f in encontrados
        if usuario_id
        and (
            f["usuario_id"] == usuario_id
            or repositorio.usuario_tiene_acceso(str(f["identificador"]), usuario_id)
        )
    ]
    pool = propios or list(encontrados)
    candidatos = [
        CandidatoCompartido(
            identificador=str(f["identificador"]),
            numero_proceso=str(f["numero_proceso"]),
            coincidencias=int(f["coincidencias"]),
            total_documentos_contrato=int(f["total_documentos_contrato"]),
            actualizado=f["actualizado"],  # type: ignore[arg-type]
        )
        for f in pool
    ]
    evaluacion = evaluar_acceso_compartido(candidatos, numero_proceso)
    if evaluacion.nivel is NivelCoincidencia.NINGUNA:
        return {"estado": "nuevo", "faltantes": [a.get("nombre", "") for a in archivos]}

    fila_elegida = next(f for f in pool if str(f["identificador"]) == evaluacion.analisis_id)
    coincidentes = set(str(h).lower() for h in (fila_elegida.get("hashes_coincidentes") or ()))  # type: ignore[union-attr]
    faltantes = [
        str(a.get("nombre") or "")
        for a in archivos
        if str(a.get("sha256") or "").strip().lower() not in coincidentes
    ]
    ya_tiene_acceso = bool(
        not usuario_id
        or es_coordinacion
        or fila_elegida["usuario_id"] == usuario_id
        or repositorio.usuario_tiene_acceso(evaluacion.analisis_id, usuario_id)
    )

    if ya_tiene_acceso or evaluacion.nivel is NivelCoincidencia.FUERTE:
        vinculado = False
        if usuario_id and not ya_tiene_acceso:
            repositorio.agregar_colaborador(
                analisis_id=evaluacion.analisis_id,
                usuario_id=usuario_id,
                rol="colaborador",
                origen_vinculo="automatico_sha256",
                agregado_por=usuario_id,
            )
            vinculado = True
            if registrar_auditoria is not None:
                registrar_auditoria(
                    usuario_id=usuario_id,
                    accion="vincular_colaborador_automatico",
                    recurso_tipo="analisis",
                    recurso_id=evaluacion.analisis_id,
                    propietario_id=str(fila_elegida["usuario_id"]),
                    detalle=evaluacion.motivo,
                )
        return {
            "estado": "existente_completo" if not faltantes else "existente_parcial",
            "analisis": evaluacion.analisis_id,
            "numero_proceso": str(fila_elegida["numero_proceso"]),
            "vinculado": vinculado,
            "reutilizado": True,
            "faltantes": faltantes,
            "coincidencias": evaluacion.coincidencias,
            "total_archivos": len(archivos),
            "mensaje": (
                "Este contrato ya existe en el sistema. Se vinculó a tu cuenta y se abrirá "
                "sin volver a subir los archivos repetidos."
                if vinculado and not faltantes
                else (
                    "Este contrato ya existe en el sistema. Se vinculó a tu cuenta: "
                    f"solo se subirán {len(faltantes)} archivos nuevos."
                    if vinculado
                    else (
                        "Todos estos archivos ya están cargados en el contrato."
                        if not faltantes
                        else f"El contrato ya existe: solo se subirán {len(faltantes)} archivos nuevos."
                    )
                )
            ),
        }

    # Coincidencia débil con contrato ajeno: no revelar datos sensibles y crear solicitud.
    solicitud = repositorio.crear_solicitud_acceso(
        analisis_id=evaluacion.analisis_id,
        solicitante_id=usuario_id,
        evidencia_resumen=evaluacion.motivo,
        documentos_coincidentes=evaluacion.coincidencias,
    )
    if registrar_auditoria is not None:
        registrar_auditoria(
            usuario_id=usuario_id,
            accion="solicitar_acceso_contrato",
            recurso_tipo="solicitud_acceso",
            recurso_id=solicitud.identificador,
            propietario_id=str(fila_elegida["usuario_id"]),
            detalle=evaluacion.motivo,
        )
    return {
        "estado": "solicitud_creada",
        "solicitud_id": solicitud.identificador,
        "coincidencias": evaluacion.coincidencias,
        "total_archivos": len(archivos),
        "faltantes": [],
        "mensaje": (
            "Se encontró un contrato coincidente registrado por otro supervisor, pero los "
            "documentos no alcanzan la prueba mínima para vincularlo automáticamente. "
            "Se envió una solicitud de acceso al propietario y a coordinación."
        ),
    }
