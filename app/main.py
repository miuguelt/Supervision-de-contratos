"""Servidor de la aplicación.

Expone la interfaz y la API en ``127.0.0.1``. El análisis corre dentro de la petición porque
un expediente completo del Centro tarda menos de medio minuto; la interfaz muestra el avance
y el resultado llega en la misma respuesta, sin cola de trabajos que mantener.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import uuid
import zipfile
from collections import Counter
from contextvars import ContextVar
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Sequence
from urllib.parse import quote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app import config
from app.adaptadores.asistente_ia import crear_asistente
from app.adaptadores.autenticacion_google import (
    AdaptadorGoogleOAuth,
    GestorSesiones,
    generar_pkce,
)
from app.adaptadores.contrasenas import (
    cifrar_contrasena,
    validar_politica_contrasena,
    verificar_contrasena,
)
from app.adaptadores.lector_poliza_ia import crear_lector_poliza_vision
from app.adaptadores.extractores import (
    extraer_hojas_excel_solicitud,
    generar_excel_items_modificacion,
    leer_documento,
    renderizar_pagina_imagen,
)
from app.adaptadores.clasificador import clasificar_por_nombre
from app.adaptadores.fuentes_precio import (
    FuenteIpcArchivo,
    FuenteSecopDatosAbiertos,
    FuenteTiendaVirtual,
)
from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.adaptadores.repositorio_postgres import RepositorioPostgres
from app.adaptadores.repositorio_sqlite import RepositorioSqlite
from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.adaptadores.secop_abierto import ClienteSecopAbierto
from app.adaptadores.serializacion import a_dict, desde_dict
from app.puertos.autenticacion import (
    ErrorAutenticacion,
    EventoAuditoria,
    ProveedorOAuthGoogle,
    RolUsuario,
    Usuario,
)
from app.puertos.ia import AsistenteNoDisponible
from app.puertos.precios import FuenteNoDisponible
from app.servicios.extraccion_campos import DocumentoClasificado, enriquecer_con_secop
from app.dominio.borrador_informe import completar_borrador
from app.dominio.evidencias_obligaciones import enriquecer_obligaciones, fusionar_garantias
from app.dominio.fuentes_documentales import (
    CATALOGO_FUENTES,
    NOMBRE_ETAPA,
    cobertura,
    faltantes,
    fuente_de_campo,
)
from app.dominio.modelos import (
    AccionBitacora,
    AdvertenciaModificacion,
    BitacoraModificaciones,
    ConsultaExterna,
    DetalleJustificacionModificacion,
    DocumentoExpediente,
    EstadoAdvertencia,
    EstadoConsulta,
    EstadoElementoEntrega,
    EstadoResaltado,
    Expediente,
    FacturaExpediente,
    FuenteModificacion,
    Garantia,
    InformeSupervision,
    ItemModificacion,
    TipoDocumento,
    TipoFuenteModificacion,
    TipoModificacion,
    VerificacionEntrega,
    nombre_modalidad,
)
from app.dominio.verificacion_polizas import (
    CATALOGO_PORTALES_POLIZA,
    aplicar_verificacion_poliza,
    parsear_resultado_portal_poliza,
    preparar_verificacion_poliza,
    validar_extraccion_poliza,
)
from app.dominio.bitacora_modificaciones import (
    acumular_modificacion_en_expediente,
    advertencias_de_diagnostico,
    advertencias_de_facturacion,
    advertencias_de_parseo,
    advertencias_persistentes,
    buscar_advertencia,
    combinar_advertencias,
    fusionar_advertencias,
    marcar_advertencia,
    registrar,
    resumen_integridad,
    retirar_facturas_de_soporte,
    retirar_fuentes_por_archivo,
    verificar,
)
from app.dominio.modificaciones import (
    CATALOGO_MODIFICACIONES,
    analizar_viabilidad_modificacion,
    aplicar_modificacion_a_informe,
    completar_detalle_minimo,
    consolidar_solicitudes_items,
    parsear_solicitud_filas,
    parsear_solicitud_items_csv,
    sugerir_ajuste_tope_50,
)
from app.dominio.normalizacion import a_decimal, a_fecha, colapsar_espacios
from app.dominio.destino_carga import proceso_comparable
from app.dominio.entrega_elementos import (
    agregar_elemento_manual,
    agregar_evidencia_elemento,
    anular_recibida,
    avisos_de_adiciones,
    conteo_elementos_con_adicion,
    lotes_de_adicion,
    asegurar_recibida_en_curso,
    configurar_enlace_publico,
    editar_elemento_manual,
    eliminar_elemento_manual,
    eliminar_evidencia_elemento,
    finalizar_recibida,
    reabrir_recibida,
    recibida_en_curso,
    registrar_partida_recibida,
    registrar_verificacion_elemento,
    resumen_entrega,
    sincronizar_elementos_desde_expediente,
)
from app.dominio.plan_accion import plan_de_accion
from app.dominio.tramite_pago import GestionPagosContrato, valor_vigente_contrato
from app.dominio.tramite_modificacion import preparar_tramite
from app.dominio.reglas.catalogo import CATALOGO, evaluar, resumen, resumen_por_perspectiva
from app.dominio.reglas.base import ContextoAnalisis
from app.puertos.repositorio import AnalisisGuardado, ConflictoVersion, RepositorioNoDisponible
from app.servicios.analisis import NOMBRE_SECOP, ServicioAnalisis
from app.servicios.anexo_analisis import generar_anexo
from app.servicios.entrega import (
    eliminar_archivo_evidencia,
    generar_acta_entrega_docx,
    generar_qr_svg,
    generar_reporte_html_entrega,
    generar_zip_evidencias,
    guardar_archivo_evidencia,
    guardar_firma_data_url,
    ruta_archivo_evidencia,
)
from app.servicios.generador_informe import generar_informe
from app.servicios.extraccion_ejecucion import (
    construir_garantia_desde_vision,
    garantia_necesita_respaldo_vision,
    leer_factura,
    leer_poliza,
    reforzar_extraccion_poliza_con_pasada2,
)
from app.servicios.ingesta import (
    CARPETA_FUENTES,
    EXTENSIONES_ADMITIDAS,
    Expedientes,
    ResultadoCarga,
    clasificar_documentos,
    nombre_carpeta_proyecto,
    nombre_seguro,
    recibir_archivos,
    rutas_admitidas,
)
from app.servicios.inventario_documentos import (
    eliminar_inventario,
    escribir_inventario,
    leer_inventario,
    resumen_con_inventario,
)
from app.servicios.sincronia import CANDADO_ANALISIS
from app.servicios.carga_documentos import buscar_destino, respuesta_de_carga
from app.servicios.extraccion_campos import construir_expediente, proceso_citado
from app.servicios.huellas import sha256_archivo, sha256_bytes
from app.servicios.respaldos import ServicioRespaldos
from app.servicios.rutas_analisis import crear_router_analisis
from app.servicios.rutas_auth import crear_router_auth
from app.servicios.rutas_entregas import crear_router_entregas
from app.servicios.rutas_entregas_publicas import crear_router_entregas_publicas
from app.servicios.rutas_entregas_recibidas import crear_router_entregas_recibidas
from app.servicios.rutas_expedientes import crear_router_expedientes
from app.servicios.rutas_garantias import crear_router_garantias
from app.servicios.rutas_informes import crear_router_informes
from app.servicios.rutas_modificaciones import crear_router_modificaciones
from app.servicios.rutas_modificaciones_archivos import crear_router_modificaciones_archivos
from app.servicios.acceso_compartido import (
    clasificar_con_cache,
    evaluar_preflight_archivos,
    indexar_documentos_contrato,
)
from app.servicios.rutas_colaboracion import crear_router_colaboracion
from app.servicios.rutas_respaldos import crear_router_respaldos
from app.servicios.rutas_usuarios import crear_router_usuarios
from app.servicios.vista_previa import generar_vista_previa

CONFIGURACION = config.cargar()
RAIZ_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
COOKIE_SESION = "supervision_sesion"
COOKIE_OAUTH_ESTADO = "supervision_oauth_estado"
_USUARIO_ACTUAL: ContextVar[Usuario | None] = ContextVar("usuario_actual", default=None)
_GESTOR_SESIONES = GestorSesiones(
    secreto=CONFIGURACION.sesion_secreto,
    ttl_segundos=CONFIGURACION.sesion_ttl_seg,
)
_PROVEEDOR_OAUTH: ProveedorOAuthGoogle = AdaptadorGoogleOAuth(
    client_id=CONFIGURACION.google_client_id,
    client_secret=CONFIGURACION.google_client_secret,
)

aplicacion = FastAPI(
    title="Supervisión de contratos — Centro de Gestión Agroempresarial del Oriente",
    description=(
        "Analiza expedientes contractuales del SECOP II y genera el informe de supervisión "
        "GCCON-F-031."
    ),
    version="0.1.0",
)
# La misma instancia sirve las dos rutas: la de siempre y la versionada. Delegar en ella deja
# que Starlette resuelva tipos, ETag, rangos y la protección contra rutas con «..».
_ESTATICOS = StaticFiles(directory=os.path.join(RAIZ_WEB, "static"))
aplicacion.mount("/estaticos", _ESTATICOS, name="estaticos")

PREFIJO_ESTATICOS_VERSIONADOS = "/estaticos-v"
_HUELLA_VALIDA = re.compile(r"[0-9a-f]{8,64}")


@aplicacion.get(PREFIJO_ESTATICOS_VERSIONADOS + "/{huella}/{recurso:path}")
async def recursos_versionados(huella: str, recurso: str, peticion: Request) -> Response:
    """Sirve los recursos bajo una ruta que lleva la huella del contenido.

    La huella viaja en la ruta, no en la consulta, porque las hojas y los módulos se importan
    con rutas relativas: así cada ``@import`` y cada ``import`` hereda la versión sin tener que
    tocar una sola línea dentro de los recursos.
    """
    if not _HUELLA_VALIDA.fullmatch(huella):
        raise HTTPException(status_code=404, detail="Versión de recursos no reconocida.")
    return await _ESTATICOS.get_response(recurso, peticion.scope)


def _usuario_desde_peticion(peticion: Request) -> Usuario | None:
    token = peticion.cookies.get(COOKIE_SESION, "")
    datos = _GESTOR_SESIONES.verificar(token)
    if not datos:
        return None
    usuario_id = str(datos.get("uid") or "").strip()
    if not usuario_id:
        return None
    repositorio, _ = _repositorio()
    try:
        usuario = repositorio.obtener_usuario(usuario_id)
    except Exception:
        usuario = _MEMORIA.obtener_usuario(usuario_id)
    # Al vincular la cuenta con Google cambia su origen, y con él dejan de valer las sesiones
    # abiertas antes con contraseña: pudo abrirlas alguien que registró un correo ajeno.
    if usuario is None or datos.get("origen") != usuario.origen:
        return None
    return usuario


def _es_ruta_coordinacion(ruta: str) -> bool:
    return (
        ruta == "/api/respaldos"
        or ruta.startswith("/api/respaldos/")
        or ruta == "/api/almacen/limpiar-huerfanas"
        or ruta == "/api/auditoria"
        or ruta == "/api/usuarios"
        or ruta.startswith("/api/usuarios/")
    )


def _es_ruta_auth_publica(ruta: str) -> bool:
    return ruta in {
        "/api/auth/estado",
        "/api/auth/registro",
        "/api/auth/ingresar",
        "/api/auth/dev/ingresar",
        "/api/auth/google/iniciar",
        "/api/auth/google/callback",
        "/api/auth/cerrar",
    } or ruta.startswith("/api/publico/entregas/")


@aplicacion.middleware("http")
async def sin_copias_viejas(peticion: Request, siguiente):
    """Gestiona la sesión del usuario, protege la API y evita copias viejas en navegador."""
    ruta = peticion.url.path
    usuario = _usuario_desde_peticion(peticion) if ruta.startswith("/api/") else None

    if CONFIGURACION.auth_obligatoria and ruta.startswith("/api/") and not _es_ruta_auth_publica(ruta):
        if usuario is None:
            return JSONResponse(
                status_code=401,
                content={"detail": "Debe iniciar sesión para acceder a este recurso."},
            )
        if _es_ruta_coordinacion(ruta) and usuario.rol != "coordinacion":
            return JSONResponse(
                status_code=403,
                content={"detail": "Esta acción requiere rol de coordinación."},
            )

    peticion.state.usuario = usuario
    marca = _USUARIO_ACTUAL.set(usuario)
    try:
        respuesta = await siguiente(peticion)
    finally:
        _USUARIO_ACTUAL.reset(marca)

    if ruta.startswith(PREFIJO_ESTATICOS_VERSIONADOS + "/"):
        # La URL cambia cuando cambia el contenido, así que la copia puede guardarse sin
        # revalidar. Con una huella que ya no está vigente se vuelve a revalidar: es la
        # ventana en la que una pestaña abierta antes del despliegue sigue pidiendo la
        # versión anterior, y no hay que dejarle una copia perpetua de lo que ya cambió.
        huella_pedida = ruta[len(PREFIJO_ESTATICOS_VERSIONADOS) + 1 :].split("/", 1)[0]
        if huella_pedida == version_de_recursos():
            respuesta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            respuesta.headers["Cache-Control"] = "no-cache"
    elif ruta == "/" or ruta.startswith("/estaticos/"):
        respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta


_CANDADO_RECURSOS = threading.Lock()
_HUELLA_RECURSOS: str = ""
_HUELLA_RECURSOS_SELLO: float = 0.0
# En desarrollo los archivos cambian en caliente, así que la huella se revisa a lo sumo una
# vez por segundo: se ve el cambio al recargar sin recorrer el disco en cada petición.
VIGENCIA_HUELLA_RECURSOS_SEG = 1.0


_ENTORNO_PAGINAS = Environment(
    loader=FileSystemLoader(os.path.join(RAIZ_WEB, "templates")),
    autoescape=select_autoescape(["html", "xml"]),
    # Una variable olvidada tiene que romper la página en la primera petición. Con el reemplazo
    # de texto que había antes, un enlace que dejaba de coincidir simplemente no se versionaba
    # y la página seguía sirviéndose como si todo estuviera bien.
    undefined=StrictUndefined,
)


def _pagina(nombre: str, **contexto: Any) -> HTMLResponse:
    """Entrega una página de la interfaz con la base versionada de recursos ya resuelta."""
    huella = version_de_recursos()
    plantilla = _ENTORNO_PAGINAS.get_template(nombre)
    pagina = plantilla.render(
        base_estaticos=f"{PREFIJO_ESTATICOS_VERSIONADOS}/{huella}",
        huella_recursos=huella,
        commit=CONFIGURACION.commit or "desconocido",
        **contexto,
    )
    return HTMLResponse(pagina, headers={"Cache-Control": "no-cache"})


def _calcular_version_de_recursos() -> str:
    """Huella del contenido de los recursos de la interfaz.

    Se mide el contenido y no la fecha de modificación: cada despliegue reclona el repositorio
    y renueva las fechas, de modo que una huella por fecha cambiaría sin que el CSS cambie y
    obligaría a redescargar todo; y dos réplicas publicarían URLs distintas para lo mismo.
    """
    raiz_estaticos = os.path.join(RAIZ_WEB, "static")
    resumen = hashlib.sha256()
    for carpeta, subcarpetas, archivos in os.walk(raiz_estaticos):
        subcarpetas.sort()
        for nombre in sorted(archivos):
            ruta = os.path.join(carpeta, nombre)
            relativa = os.path.relpath(ruta, raiz_estaticos).replace("\\", "/")
            resumen.update(relativa.encode())
            resumen.update(b"|ruta|")
            with open(ruta, "rb") as archivo:
                for bloque in iter(lambda: archivo.read(65536), b""):
                    resumen.update(bloque)
            resumen.update(b"|fin|")
    return resumen.hexdigest()[:12]


def version_de_recursos() -> str:
    """Huella vigente de los recursos, para que cada cambio tenga su propia URL.

    En producción el proceso corre sin recarga automática y la imagen es de solo lectura, así
    que la huella se calcula una vez y no se vuelve a mirar el disco.
    """
    global _HUELLA_RECURSOS, _HUELLA_RECURSOS_SELLO
    with _CANDADO_RECURSOS:
        if _HUELLA_RECURSOS:
            if CONFIGURACION.es_produccion:
                return _HUELLA_RECURSOS
            if (time.monotonic() - _HUELLA_RECURSOS_SELLO) < VIGENCIA_HUELLA_RECURSOS_SEG:
                return _HUELLA_RECURSOS
        _HUELLA_RECURSOS = _calcular_version_de_recursos()
        _HUELLA_RECURSOS_SELLO = time.monotonic()
        return _HUELLA_RECURSOS

expedientes = Expedientes(raiz=CONFIGURACION.carpeta_almacen)
respaldos = ServicioRespaldos(
    raiz=CONFIGURACION.carpeta_respaldos,
    max_instantaneas=CONFIGURACION.max_instantaneas_respaldo,
)

_SQLITE = RepositorioSqlite(CONFIGURACION.ruta_sqlite)
_MEMORIA = RepositorioMemoria()

# Cuando PostgreSQL está configurado pero no responde, el resultado se recuerda un tiempo y se
# opera sobre SQLite local para no perder avances ni archivos al reiniciar el servidor.
VIGENCIA_ESTADO_PERSISTENCIA_SEG = 60.0
_estado_persistencia: tuple[float, object, str] | None = None
# Guarda la instancia ya preparada, no un booleano: al recargar el módulo (lo hacen las
# pruebas) se crea un ``_SQLITE`` nuevo apuntando a otra ruta, y un hilo de
# ``precalentar_ejemplo`` que todavía corra podía leer el ``True`` anterior y dar por
# preparada una base sin tablas. Comparar la identidad cierra esa ventana.
_sqlite_preparado: object | None = None


def _asegurar_sqlite() -> tuple[object, str]:
    global _sqlite_preparado
    try:
        if _sqlite_preparado is not _SQLITE:
            _SQLITE.preparar()
            _sqlite_preparado = _SQLITE
        return _SQLITE, ""
    except RepositorioNoDisponible as error:
        return _MEMORIA, str(error)


def _repositorio():
    """Repositorio SQLite persistente por defecto (o PostgreSQL si se configura así)."""
    global _estado_persistencia
    motor = CONFIGURACION.motor_bd
    if motor == "memoria":
        return _MEMORIA, "Base configurada en memoria."
    if motor != "postgres":
        return _asegurar_sqlite()

    ahora = time.monotonic()
    if (
        _estado_persistencia is not None
        and ahora - _estado_persistencia[0] < VIGENCIA_ESTADO_PERSISTENCIA_SEG
    ):
        return _estado_persistencia[1], _estado_persistencia[2]

    try:
        postgres = RepositorioPostgres(CONFIGURACION.postgres())
        postgres.preparar()
        _estado_persistencia = (ahora, postgres, "")
    except (RepositorioNoDisponible, ValueError) as error:
        if CONFIGURACION.bd_estricta:
            raise
        respaldo_db, aviso_sqlite = _asegurar_sqlite()
        aviso = f"{error}. Se usa SQLite local para conservar los datos."
        if aviso_sqlite:
            aviso = f"{error}; {aviso_sqlite}"
        _estado_persistencia = (ahora, respaldo_db, aviso)
    return _estado_persistencia[1], _estado_persistencia[2]


def _fuentes_precio():
    fuentes = []
    habilitadas = CONFIGURACION.fuentes_habilitadas
    if "secop" in habilitadas:
        fuentes.append(
            FuenteSecopDatosAbiertos(
                dominio=CONFIGURACION.dominio_socrata,
                dataset_procesos=CONFIGURACION.dataset_procesos,
                token=CONFIGURACION.token_socrata,
                tiempo_espera=CONFIGURACION.tiempo_espera,
            )
        )
    if "tienda_virtual" in habilitadas:
        fuentes.append(FuenteTiendaVirtual(tiempo_espera=CONFIGURACION.tiempo_espera))
    return tuple(fuentes)


# Transporte compartido hacia datos.gov.co. Se crea una sola vez y se cierra al apagar: los
# servicios se arman por petición, pero la conexión no, porque abrirla de nuevo en cada
# consulta multiplicaba por cinco el tiempo del análisis y provocaba esperas agotadas que
# parecían caídas del portal.
_cliente_datos_abiertos: ClienteDatosAbiertos | None = None


def _datos_abiertos() -> ClienteDatosAbiertos:
    global _cliente_datos_abiertos
    if _cliente_datos_abiertos is None:
        _cliente_datos_abiertos = ClienteDatosAbiertos(
            dominio=CONFIGURACION.dominio_socrata,
            token=CONFIGURACION.token_socrata,
            tiempo_espera=CONFIGURACION.tiempo_espera,
            reintentos=CONFIGURACION.reintentos_fuente,
            ttl_cache=CONFIGURACION.cache_ttl,
            dias_rezago=CONFIGURACION.rezago_maximo_dias,
        )
    return _cliente_datos_abiertos


def cerrar_datos_abiertos() -> None:
    """Cierra el transporte compartido. Lo llama el apagado de la aplicación."""
    global _cliente_datos_abiertos
    if _cliente_datos_abiertos is not None:
        _cliente_datos_abiertos.cerrar()
        _cliente_datos_abiertos = None


def _fuente_secop_abierto() -> ClienteSecopAbierto | None:
    if "secop" not in CONFIGURACION.fuentes_habilitadas:
        return None
    return ClienteSecopAbierto(
        dominio=CONFIGURACION.dominio_socrata,
        token=CONFIGURACION.token_socrata,
        tiempo_espera=CONFIGURACION.tiempo_espera,
        cliente=_datos_abiertos(),
        dias_rezago=CONFIGURACION.rezago_maximo_dias,
        dataset_contratos=CONFIGURACION.dataset_contratos,
        dataset_procesos=CONFIGURACION.dataset_procesos,
        dataset_proponentes=CONFIGURACION.dataset_proponentes,
        dataset_garantias=CONFIGURACION.dataset_garantias,
        dataset_facturas=CONFIGURACION.dataset_facturas,
        dataset_adiciones=CONFIGURACION.dataset_adiciones,
        dataset_modificaciones=CONFIGURACION.dataset_modificaciones,
        dataset_proveedores=CONFIGURACION.dataset_proveedores,
    )


def _lector_poliza_vision():
    return crear_lector_poliza_vision(
        CONFIGURACION.proveedor_vision,
        CONFIGURACION.modelo_vision,
    )


def _servicio() -> ServicioAnalisis:
    repositorio, _ = _repositorio()
    return ServicioAnalisis(
        fuentes_precio=_fuentes_precio(),
        fuente_ipc=(
            FuenteIpcArchivo(ruta=CONFIGURACION.ruta_ipc)
            if "ipc" in CONFIGURACION.fuentes_habilitadas
            else None
        ),
        asistente=crear_asistente(CONFIGURACION.proveedor_ia, CONFIGURACION.modelo_ia),
        repositorio=repositorio,
        umbrales=CONFIGURACION.umbrales(),
        fuente_secop_abierto=_fuente_secop_abierto(),
        lector_vision=_lector_poliza_vision(),
    )


def _respaldar_ahora(repositorio: Any, crear_instantanea_zip: bool = False) -> None:
    """Sincroniza ``respaldos/`` de inmediato, en el hilo de quien llama."""
    if not hasattr(repositorio, "listar"):
        return
    try:
        respaldos.sincronizar(
            repositorio,
            expedientes,
            ruta_plantilla=CONFIGURACION.ruta_plantilla,
            ruta_ipc=CONFIGURACION.ruta_ipc,
            crear_instantanea_zip=crear_instantanea_zip,
        )
    except Exception:
        # No debe bloquear la respuesta. El motivo ya quedó en el registro y en el estado de
        # los respaldos, que la interfaz muestra.
        return


class _RespaldoEnSegundoPlano:
    """Saca la sincronización de respaldos de la petición que la provocó.

    Respaldar no es barato: copia caliente de la base, recorrido del almacén y manifiesto con
    huellas SHA-256 de todo el proyecto. Hacerlo dentro de la petición cobraba ese tiempo al
    supervisor —y cuando quien lo llamaba era un endpoint declarado ``async``, bloqueaba el
    bucle de eventos y con él todas las demás respuestas, incluida la descarga de un archivo
    que no tenía nada que ver.

    Aquí quien muta solo deja una marca y sigue. Un único hilo atiende las marcas, y las que
    lleguen mientras trabaja se juntan en una sola pasada más: el respaldo refleja el estado
    final, que es lo que importa, y no se encola una pasada por cada clic.

    La garantía que se conserva es la misma de antes: toda mutación persistente termina
    respaldada. Lo que cambia es quién espera. Al apagar el servidor, ``esperar`` deja que la
    pasada pendiente termine.
    """

    def __init__(self) -> None:
        self._cerrojo = threading.Lock()
        self._hay_trabajo = threading.Event()
        self._al_dia = threading.Event()
        self._al_dia.set()
        self._hilo: threading.Thread | None = None
        self._repositorio: Any = None
        self._con_zip = False

    @staticmethod
    def _en_linea() -> bool:
        """``SUPERVISION_RESPALDO_SINCRONO=1`` respalda dentro de la petición, como antes."""
        return os.environ.get("SUPERVISION_RESPALDO_SINCRONO", "").strip() in {"1", "si", "sí"}

    def pedir(self, repositorio: Any, crear_instantanea_zip: bool = False) -> None:
        """Marca que hay algo que respaldar. No espera a que ocurra."""
        if not hasattr(repositorio, "listar"):
            return
        if self._en_linea():
            _respaldar_ahora(repositorio, crear_instantanea_zip)
            return
        with self._cerrojo:
            self._repositorio = repositorio
            self._con_zip = self._con_zip or crear_instantanea_zip
            self._al_dia.clear()
            self._hay_trabajo.set()
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(
                    target=self._atender, name="respaldo-supervision", daemon=True
                )
                self._hilo.start()

    def _atender(self) -> None:
        while True:
            self._hay_trabajo.wait()
            with self._cerrojo:
                self._hay_trabajo.clear()
                repositorio = self._repositorio
                con_zip = self._con_zip
                self._repositorio = None
                self._con_zip = False
            if repositorio is not None:
                _respaldar_ahora(repositorio, con_zip)
            with self._cerrojo:
                if not self._hay_trabajo.is_set():
                    self._al_dia.set()

    def esperar(self, tiempo: float | None = 30.0) -> bool:
        """Espera a que no quede respaldo pendiente. Devuelve si quedó al día."""
        return self._al_dia.wait(tiempo)


_respaldo_en_segundo_plano = _RespaldoEnSegundoPlano()


def _toca_instantanea_automatica() -> bool:
    """Dice si el análisis que acaba de guardarse debe dejar además un paquete ``.zip``.

    La instantánea comprimida recomprime el proyecto entero, así que su costo crece con lo
    que el supervisor lleve archivado. Tomar una por cada análisis dejaba el disco ocupado
    de forma permanente en un expediente grande, y la ventana de recuperación seguía siendo
    de minutos, porque solo se conservan las últimas. Con cadencia, esas mismas copias
    cubren la jornada. La que el supervisor pide a mano no pasa por aquí: se toma siempre.
    """
    return respaldos.instantanea_vencida(CONFIGURACION.intervalo_instantaneas)


def _sincronizar_respaldos(repositorio: Any, crear_instantanea_zip: bool = False) -> None:
    """Pide la copia de seguridad de ``respaldos/`` tras una mutación persistente.

    No espera a que termine: la hace un hilo aparte. Para forzarla en el momento está
    ``_respaldar_ahora``, que usan los endpoints en que el supervisor pidió el respaldo de
    forma explícita.
    """
    _respaldo_en_segundo_plano.pedir(repositorio, crear_instantanea_zip=crear_instantanea_zip)


def _registrar_borrador_expediente(
    carpeta: str,
    clasificados=(),
    rutas: tuple[str, ...] = (),
    repositorio: Any = None,
    metadatos_extra: dict[str, str] | None = None,
) -> str:
    """Registra o actualiza en la base persistente un expediente cargado antes de analizarlo."""
    repo = repositorio
    if repo is None:
        repo, _ = _repositorio()

    documentos = tuple(
        DocumentoExpediente(
            nombre=c.documento.nombre,
            tipo=c.tipo,
            paginas=c.documento.total_paginas,
            codigo_formato=c.codigo_formato or "",
        )
        for c in clasificados
    )
    if not documentos and rutas:
        documentos = tuple(
            DocumentoExpediente(
                nombre=os.path.basename(ruta),
                tipo=clasificar_por_nombre(os.path.basename(ruta)) or TipoDocumento.DESCONOCIDO,
                paginas=0,
            )
            for ruta in rutas
        )

    with CANDADO_ANALISIS:
        existente = (
            repo.obtener_por_carpeta(carpeta)
            if hasattr(repo, "obtener_por_carpeta")
            else None
        )
        if existente is not None:
            existente.expediente = replace(existente.expediente, documentos=documentos)
            existente.metadatos["carpeta"] = carpeta
            existente.metadatos.setdefault("estado", "cargado")
            if metadatos_extra:
                existente.metadatos.update(metadatos_extra)
            guardado = existente
        else:
            ahora = datetime.now(timezone.utc)
            metadatos = {"carpeta": carpeta, "estado": "cargado"}
            if metadatos_extra:
                metadatos.update(metadatos_extra)
            guardado = AnalisisGuardado(
                identificador="",
                numero_proceso="",
                objeto="Expediente cargado (pendiente de análisis)",
                creado=ahora,
                actualizado=ahora,
                expediente=Expediente(documentos=documentos),
                informe=InformeSupervision(),
                hallazgos=(),
                sintesis="",
                metadatos=metadatos,
                usuario_id=_usuario_actual_id(),
            )
        try:
            clave = repo.guardar(guardado)
            indexar_documentos_contrato(
                repo,
                clave,
                rutas or expedientes.archivos(carpeta),
                clasificados=clasificados,
                subido_por=_usuario_actual_id(),
            )
            _sincronizar_respaldos(repo, crear_instantanea_zip=False)
            return clave
        except RepositorioNoDisponible:
            return _MEMORIA.guardar(guardado)


@aplicacion.on_event("shutdown")
def cerrar_fuentes_externas() -> None:
    """Cierra la conexión hacia datos.gov.co y espera el respaldo pendiente al apagar."""
    cerrar_datos_abiertos()
    _respaldo_en_segundo_plano.esperar()


@aplicacion.on_event("startup")
def inicializar_persistencia() -> None:
    """Prepara SQLite, recupera desde respaldo si falta la BD e indexa carpetas existentes."""
    db_existia = os.path.isfile(CONFIGURACION.ruta_sqlite)
    repositorio, _ = _repositorio()

    ruta_respaldo_db = os.path.join(respaldos.carpeta_actual, "supervision.db")
    if (
        isinstance(repositorio, RepositorioSqlite)
        and not db_existia
        and os.path.isfile(ruta_respaldo_db)
    ):
        try:
            repositorio.restaurar_desde(ruta_respaldo_db)
        except Exception:  # pragma: no cover
            logging.getLogger("supervision.respaldos").exception(
                "No se pudo recuperar la base desde el respaldo."
            )

    try:
        existentes = repositorio.listar(limite=0)
    except RepositorioNoDisponible:
        return

    carpetas_conocidas: set[str] = set()
    for item in existentes:
        if item.carpeta:
            carpetas_conocidas.add(item.carpeta)
            carpetas_conocidas.add(expedientes.resolver_identificador(item.carpeta))

    importados = False
    for carpeta in expedientes.listar_carpetas():
        if carpeta in carpetas_conocidas:
            continue
        rutas = expedientes.archivos(carpeta)
        if not rutas:
            continue
        _registrar_borrador_expediente(carpeta, rutas=rutas, repositorio=repositorio)
        importados = True

    # Un cierre forzado puede dejar la última mutación sin respaldar: se pone al día aquí.
    if importados or (existentes and respaldos.atrasado(existentes)):
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)


def _precalentar_inventarios(limite: int) -> int:
    """Deja listo el inventario de los contratos abiertos más recientemente.

    Devuelve cuántos construyó. Los que ya tienen un inventario al día no se tocan: comprobarlo
    cuesta un ``os.stat`` por archivo. Los demás pagan aquí la lectura completa, que es justo lo
    que se le quiere ahorrar al primer clic del día.
    """
    if limite <= 0:
        return 0
    repositorio, _ = _repositorio()
    try:
        filas = repositorio.listar(limite=limite)
    except RepositorioNoDisponible:
        return 0
    construidos = 0
    for fila in filas:
        carpeta = fila.carpeta or ""
        if not carpeta or not expedientes.existe(carpeta):
            continue
        rutas = expedientes.archivos(carpeta)
        if not rutas:
            continue
        if leer_inventario(expedientes.ruta(carpeta), rutas) is not None:
            continue
        escribir_inventario(
            expedientes.ruta(carpeta),
            rutas,
            _resumen_clasificados(clasificar_documentos(rutas)),
        )
        construidos += 1
    return construidos


# Estado del precalentamiento de arranque, publicado por ``/salud``. Mientras el hilo trabaja,
# la primera lectura del ejemplo cuesta minutos en vez de segundos, y una espera que se agota
# por eso parece un defecto de la interfaz. Publicarlo permite distinguir las dos cosas y
# permite que una prueba de interfaz espere a que el servidor esté de verdad listo.
_PRECALENTAMIENTO: dict[str, bool] = {"ejemplo": False, "inventarios": False}


def estado_precalentamiento() -> dict[str, bool]:
    """Dice si el trabajo pesado de arranque ya terminó.

    Cada valor es cierto cuando no queda trabajo pendiente, lo que incluye el caso en que no
    había nada que precalentar: quien espera no debe quedarse esperando algo que nunca ocurre.
    """
    return dict(_PRECALENTAMIENTO)


@aplicacion.on_event("startup")
def precalentar_ejemplo() -> None:
    """Lee el expediente de ejemplo y los contratos recientes en segundo plano al arrancar.

    La primera lectura de los PDF del ejemplo tarda desde unos veinte segundos hasta varios
    minutos, según cuántos archivos tenga la carpeta ``doc``. Hacerla al arrancar, en un hilo
    aparte, deja el botón «Analizar este ejemplo» respondiendo en pocos segundos. Después, en
    el mismo hilo —nunca dos trabajos pesados a la vez—, se construye el inventario de
    documentos de los contratos abiertos más recientemente, para que el primer clic del día en
    «Mis contratos» no espere. Si una carpeta no existe o un archivo falla, no pasa nada: la
    apertura del contrato lo hará cuando se pida. El avance queda en ``_PRECALENTAMIENTO``.
    """
    import threading

    origen = os.path.abspath("doc")
    limite = CONFIGURACION.precalentar_contratos
    hay_ejemplo = CONFIGURACION.precalentar_ejemplo and os.path.isdir(origen)
    if not hay_ejemplo:
        _PRECALENTAMIENTO["ejemplo"] = True
    if not hay_ejemplo and limite <= 0:
        _PRECALENTAMIENTO["inventarios"] = True
        return

    def leer() -> None:
        if hay_ejemplo:
            try:
                clasificar_documentos(rutas_admitidas(origen))
            except Exception:  # pragma: no cover - nunca debe tumbar el servidor
                pass
            _PRECALENTAMIENTO["ejemplo"] = True
        try:
            _precalentar_inventarios(limite)
        except Exception:  # pragma: no cover - nunca debe tumbar el servidor
            pass
        finally:
            _PRECALENTAMIENTO["inventarios"] = True

    threading.Thread(target=leer, name="precalentar-ejemplo", daemon=True).start()


# --------------------------------------------------------------------------------------
# Interfaz
# --------------------------------------------------------------------------------------


@aplicacion.get("/", response_class=HTMLResponse)
def inicio() -> HTMLResponse:
    """Entrega la página de la aplicación."""
    return _pagina("index.html", instructivos=instructivos_disponibles())


CONJUNTOS_SECOP = (
    ("Contratos", "dataset_contratos"),
    ("Procesos de contratación", "dataset_procesos"),
    ("Proponentes", "dataset_proponentes"),
    ("Garantías", "dataset_garantias"),
    ("Facturas", "dataset_facturas"),
    ("Adiciones", "dataset_adiciones"),
    ("Modificaciones", "dataset_modificaciones"),
    ("Proveedores", "dataset_proveedores"),
)


def _estado_fuentes_externas() -> dict[str, Any]:
    """Estado de los conjuntos públicos según lo último observado, sin salir a la red.

    ``/salud`` lo consulta la interfaz al abrir y el arnés de pruebas al arrancar, así que no
    puede depender de internet. Informa lo que la caché del proceso ya sabe; para sondear de
    verdad está ``POST /api/fuentes/comprobar``, que el supervisor dispara cuando quiere.
    """
    habilitado = "secop" in CONFIGURACION.fuentes_habilitadas
    conjuntos: list[dict[str, Any]] = []
    observadas = {c.dataset: c for c in _datos_abiertos().ultimas()} if habilitado else {}
    for rotulo, atributo in CONJUNTOS_SECOP:
        dataset = getattr(CONFIGURACION, atributo)
        conjuntos.append(
            {"nombre": rotulo, "dataset": dataset, **_resumen_consulta(observadas.get(dataset))}
        )
    return {
        "dominio": CONFIGURACION.dominio_socrata,
        "habilitado": habilitado,
        "rezago_maximo_dias": CONFIGURACION.rezago_maximo_dias,
        "conjuntos": conjuntos,
    }


def _resumen_consulta(consulta: ConsultaExterna | None) -> dict[str, Any]:
    """Lo que la interfaz necesita de una consulta para decir en qué estado quedó."""
    if consulta is None:
        return {
            "estado": EstadoConsulta.NO_CONSULTADO.value,
            "rotulo": "Sin consultar en esta sesión",
            "momento": None,
            "corte": None,
            "rezago_dias": None,
            "filas": 0,
        }
    corte = consulta.verdad_del_conjunto
    return {
        "estado": consulta.estado.value,
        "rotulo": consulta.rotulo(),
        "momento": consulta.momento.isoformat() if consulta.momento is not None else None,
        "corte": corte.isoformat() if corte is not None else None,
        "rezago_dias": consulta.rezago_dias(date.today()),
        "filas": consulta.filas,
    }


def _consultas_a_texto(consultas: tuple[ConsultaExterna, ...]) -> str:
    """Serializa el registro de consultas para guardarlo junto al análisis."""
    return json.dumps(a_dict(consultas), ensure_ascii=False)


def _consultas_guardadas(guardado: AnalisisGuardado) -> tuple[ConsultaExterna, ...]:
    """Relee el registro de consultas de un análisis guardado.

    Un análisis guardado antes de que existiera el registro no trae la clave; en ese caso
    solo queda la lista de texto, que se lee aparte.
    """
    crudo = guardado.metadatos.get("consultas", "")
    if not crudo:
        return ()
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError):
        return ()
    if not isinstance(datos, list):
        return ()
    recuperadas = desde_dict(tuple[ConsultaExterna, ...], datos)
    return tuple(c for c in recuperadas if c is not None)


def _fuentes_guardadas(guardado: AnalisisGuardado) -> tuple[str, ...]:
    """Lista de texto de las fuentes caídas, tal como se guardaba antes del registro."""
    return tuple(
        parte
        for parte in guardado.metadatos.get("fuentes_sin_respuesta", "").split("|")
        if parte
    )


def _contexto_guardado(
    guardado: AnalisisGuardado,
    expediente: Expediente,
    informe: InformeSupervision | None,
    fecha_analisis: date | None = None,
) -> ContextoAnalisis:
    """Contexto para volver a evaluar las reglas sobre un análisis ya guardado.

    Recupera la constancia de las consultas externas. Sin esto, al guardar el informe
    desaparecían de los hallazgos las reglas que dependen de fuentes externas, mientras los
    metadatos seguían diciendo que una fuente no había respondido: el análisis se
    contradecía consigo mismo.

    No se vuelve a salir a la red a propósito: repetir la consulta cambiaría el momento
    sellado de una verificación que ya se hizo.
    """
    return ContextoAnalisis(
        expediente=expediente,
        informe=informe,
        fuentes_sin_respuesta=_fuentes_guardadas(guardado),
        consultas_externas=_consultas_guardadas(guardado),
        umbrales=CONFIGURACION.umbrales(),
        fecha_analisis=fecha_analisis or date.today(),
    )


@aplicacion.post("/api/fuentes/comprobar")
def comprobar_fuentes_externas() -> dict[str, Any]:
    """Sondea cada conjunto público y devuelve en qué estado quedó.

    Es el único sitio que sale a la red por voluntad del supervisor: ``/salud`` informa lo
    último observado y no consulta nada. El sondeo pide una sola fila por conjunto, así que
    cuesta poco y respeta la pausa entre peticiones que pide el portal.
    """
    if "secop" not in CONFIGURACION.fuentes_habilitadas:
        raise HTTPException(
            status_code=503,
            detail="Las consultas a datos abiertos están deshabilitadas en la configuración.",
        )

    cliente = _datos_abiertos()
    resultados: list[dict[str, Any]] = []
    for rotulo, atributo in CONJUNTOS_SECOP:
        dataset = getattr(CONFIGURACION, atributo)
        try:
            respuesta = cliente.consultar(NOMBRE_SECOP, dataset, {"$limit": "1"})
        except FuenteNoDisponible as error:
            resultados.append(
                {
                    "nombre": rotulo,
                    "dataset": dataset,
                    **_resumen_consulta(error.consulta),
                }
            )
            continue
        resultados.append(
            {"nombre": rotulo, "dataset": dataset, **_resumen_consulta(respuesta.consulta)}
        )

    return {
        "dominio": CONFIGURACION.dominio_socrata,
        "momento": datetime.now(timezone.utc).isoformat(),
        "rezago_maximo_dias": CONFIGURACION.rezago_maximo_dias,
        "conjuntos": resultados,
    }


@aplicacion.get("/salud")
def salud() -> dict[str, Any]:
    """Estado de las dependencias, para saber qué está disponible y qué no."""
    repositorio, aviso = _repositorio()
    asistente = crear_asistente(CONFIGURACION.proveedor_ia, CONFIGURACION.modelo_ia)
    lector_vision = _lector_poliza_vision()
    if isinstance(repositorio, RepositorioSqlite):
        persistencia = "sqlite"
    elif isinstance(repositorio, RepositorioPostgres):
        persistencia = "postgresql"
    else:
        persistencia = "memoria"
    return {
        "estado": "listo",
        "momento": datetime.now(timezone.utc).isoformat(),
        # Sello de lo que está sirviendo este proceso. Es lo que permite distinguir «el
        # navegador guardó una copia vieja» de «el despliegue no tomó», que se ven igual.
        "version": {
            "aplicacion": aplicacion.version,
            "commit": CONFIGURACION.commit or "desconocido",
            "recursos": version_de_recursos(),
            "entorno": CONFIGURACION.entorno or "local",
        },
        "plantilla": os.path.exists(CONFIGURACION.ruta_plantilla),
        "persistencia": persistencia,
        "aviso_persistencia": aviso,
        "respaldos": respaldos.estado(),
        "asistente": {"proveedor": asistente.nombre, "disponible": asistente.disponible},
        "vision_polizas": {
            "proveedor": lector_vision.nombre,
            "disponible": lector_vision.disponible,
        },
        "lectura_poliza_local": "opencv+rapidocr+windows_ocr+zxing",
        "fuentes_precio": [
            {
                "nombre": getattr(f, "nombre", ""),
                "alcance": getattr(f, "alcance", ""),
            }
            for f in _fuentes_precio()
        ],
        "fuentes_externas": _estado_fuentes_externas(),
        "precalentamiento": estado_precalentamiento(),
        "reglas": len(CATALOGO),
    }


RUTA_EJEMPLO_COMPLETO = os.path.join("ejemplos", "informe_completo.json")


def _fuente_a_dict(fuente) -> dict[str, Any]:
    return {
        "tipo": fuente.tipo.value,
        "nombre": fuente.nombre,
        "etapa": fuente.etapa.value,
        "etapa_legible": NOMBRE_ETAPA[fuente.etapa],
        "expide": fuente.expide,
        "donde": fuente.donde,
        "campos": list(fuente.campos),
        "obligatorio": fuente.obligatorio_para_informe,
    }


def _cobertura(
    expediente: Expediente,
    informe: InformeSupervision,
    hallazgos: tuple = (),
    gestion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Estado de cada fuente y, por cada campo pendiente, dónde conseguir el dato."""
    from app.dominio.guias_hallazgos import guia_a_dict, guia_de_regla

    estados = cobertura(expediente, informe)
    pendientes = {}
    for rotulo in informe.pendientes():
        fuente = fuente_de_campo(rotulo)
        pendientes[rotulo] = _fuente_a_dict(fuente) if fuente else None
    plan = plan_de_accion(hallazgos, estados, expediente, informe, gestion=gestion)
    return {
        "plan_accion": {
            "listo_para_firmar": plan.listo_para_firmar,
            "urgentes_pendientes": plan.urgentes_pendientes,
            "hallazgos_resueltos": plan.hallazgos_resueltos,
            "documentos_faltantes": [
                {**_fuente_a_dict(e.fuente), "campos_pendientes": list(e.campos_pendientes)}
                for e in plan.documentos_faltantes
            ],
            "recomendaciones": [
                {
                    "regla": rec.regla,
                    "severidad": rec.severidad.value,
                    "titulo": rec.titulo,
                    "accion": rec.accion,
                    "casos": rec.casos,
                    "casos_resueltos": rec.casos_resueltos,
                    "por_verificar": rec.por_verificar,
                    "acciones_adicionales": list(rec.acciones_adicionales),
                    "guia": guia_a_dict(guia_de_regla(rec.regla)),
                }
                for rec in plan.recomendaciones
            ],
            "semaforo_juridico": [
                {
                    "identificador": criterio.identificador,
                    "decision": criterio.decision,
                    "estado": criterio.estado,
                    "resumen": criterio.resumen,
                    "accion": criterio.accion,
                    "reglas_relacionadas": list(criterio.reglas_relacionadas),
                }
                for criterio in plan.semaforo_juridico
            ],
            "riesgos_sancion": [
                {
                    "identificador": riesgo.identificador,
                    "frente": riesgo.frente,
                    "nivel": riesgo.nivel,
                    "norma": riesgo.norma,
                    "consecuencia_potencial": riesgo.consecuencia_potencial,
                    "diagnostico": riesgo.diagnostico,
                    "recomendacion_preventiva": riesgo.recomendacion_preventiva,
                    "reglas_relacionadas": list(riesgo.reglas_relacionadas),
                    "documentos_relacionados": list(riesgo.documentos_relacionados),
                    "requiere_verificacion_manual": riesgo.requiere_verificacion_manual,
                }
                for riesgo in plan.riesgos_sancion
            ],
        },
        "fuentes": [
            {**_fuente_a_dict(e.fuente), "presente": e.presente, "campos_pendientes": list(e.campos_pendientes)}
            for e in estados
        ],
        "faltantes": [
            {**_fuente_a_dict(e.fuente), "campos_pendientes": list(e.campos_pendientes)}
            for e in faltantes(estados)
        ],
        "fuente_por_campo": pendientes,
    }


@aplicacion.get("/api/fuentes")
def fuentes() -> dict[str, Any]:
    """Catálogo de documentos que alimentan el informe y dónde conseguir cada uno."""
    return {"fuentes": [_fuente_a_dict(fuente) for fuente in CATALOGO_FUENTES]}


@aplicacion.get("/api/ejemplos/completo")
def ejemplo_completo() -> dict[str, Any]:
    """Informe real del contrato de mantenimiento, con todos sus campos diligenciados."""
    informe = _leer_ejemplo_completo()
    return {
        "informe": a_dict(informe),
        "pendientes": list(informe.pendientes()),
        "resumen": {
            "contrato": informe.numero_contrato.valor,
            "objeto": informe.objeto.valor,
            "contratista": informe.contratista.valor,
            "valor": informe.valor_actual.valor,
            "periodo": informe.periodo_informe.valor,
            "polizas": len(informe.garantias),
            "obligaciones": len(informe.obligaciones),
            "pagos": len(informe.avance_financiero),
        },
    }


@aplicacion.post("/api/ejemplos/completo/informe.docx")
def descargar_ejemplo_completo() -> FileResponse:
    """Genera el informe completo de referencia, idéntico al Word del formato."""
    informe = _leer_ejemplo_completo()
    destino = os.path.join(expedientes.raiz, "ejemplos", "Informe de supervision completo (ejemplo).docx")
    resultado = generar_informe(informe, destino, ruta_plantilla=CONFIGURACION.ruta_plantilla)
    return FileResponse(
        resultado.ruta,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="Informe de supervision completo (ejemplo).docx",
    )


def _leer_ejemplo_completo() -> InformeSupervision:
    import json

    if not os.path.exists(RUTA_EJEMPLO_COMPLETO):
        raise HTTPException(status_code=404, detail="No se encontró el informe de ejemplo completo.")
    with open(RUTA_EJEMPLO_COMPLETO, encoding="utf-8") as archivo:
        informe = desde_dict(InformeSupervision, json.load(archivo))
    if informe is None:
        raise HTTPException(status_code=500, detail="El informe de ejemplo no es interpretable.")
    return informe


@aplicacion.get("/api/catalogo")
def catalogo() -> dict[str, Any]:
    """Catálogo de reglas, con su fundamento normativo."""
    return {
        "reglas": [
            {
                "identificador": regla.identificador,
                "perspectiva": regla.perspectiva.value,
                "titulo": regla.titulo,
                "fundamento": regla.fundamento,
            }
            for regla in CATALOGO
        ],
        "tipos_documento": [tipo.value for tipo in TipoDocumento],
        "extensiones": list(EXTENSIONES_ADMITIDAS),
        "modificaciones": [
            {
                "tipo": definicion.tipo.value,
                "nombre": definicion.nombre,
                "resumen": definicion.resumen,
                "verbo_autorizacion": definicion.verbo_autorizacion,
                "normas_base": list(definicion.normas_base),
                "cambios_esperados": list(definicion.cambios_esperados),
                "requiere_items": definicion.requiere_items,
                "requiere_plazo": definicion.requiere_plazo,
                "asunto_correo": definicion.asunto_correo,
                "peticion_correo": definicion.peticion_correo,
                "anexos_exigidos": list(definicion.anexos_exigidos),
            }
            for definicion in CATALOGO_MODIFICACIONES.values()
        ],
    }


# --------------------------------------------------------------------------------------
# Expedientes
# --------------------------------------------------------------------------------------


_EXTENSIONES_VISUALES = (".pdf", ".png", ".jpg", ".jpeg")


def _paginas_sin_texto_documento(documento) -> list[int]:
    """Combina páginas sin texto actual con las detectadas en imagen antes del OCR."""
    paginas = set(documento.paginas_sin_texto)
    crudo = documento.metadatos.get("paginas_en_imagen", "")
    for parte in crudo.split(","):
        texto = parte.strip()
        if texto.isdigit():
            paginas.add(int(texto))
    return sorted(paginas)


def _resumen_clasificados(clasificados) -> list[dict[str, Any]]:
    return [
        {
            "nombre": c.documento.nombre,
            "tipo": c.tipo.value,
            "paginas": c.documento.total_paginas,
            "paginas_sin_texto": _paginas_sin_texto_documento(c.documento),
            "visualizable": c.documento.nombre.lower().endswith(_EXTENSIONES_VISUALES),
            "previsualizable": True,
            "codigo_formato": c.codigo_formato,
            "error": c.documento.error,
        }
        for c in clasificados
    ]


def _filtrar_visuales(documentos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Los documentos del resumen que se pueden abrir en el visor.

    Vive aparte de la clasificación para poder aplicarse igual a un resumen recién construido
    y a uno que viene del inventario guardado en disco.
    """
    return [item for item in documentos if item["visualizable"] and item["paginas"] > 0]


def _documentos_visuales(clasificados) -> list[dict[str, Any]]:
    return _filtrar_visuales(_resumen_clasificados(clasificados))


def _guardar_inventario(carpeta: str, clasificados) -> None:
    """Deja escrito el inventario de un expediente que se acabó de clasificar completo.

    Se llama solo donde la clasificación es automática y cubre todos los archivos, para que la
    apertura del contrato lo encuentre listo. Nunca donde el supervisor eligió los tipos a
    mano: un tipo confirmado por él no significa lo mismo que uno detectado, y guardarlo aquí
    lo llevaría a reconfirmar después una elección vieja.
    """
    rutas = expedientes.archivos(carpeta)
    if not rutas:
        eliminar_inventario(expedientes.ruta(carpeta))
        return
    escribir_inventario(
        expedientes.ruta(carpeta), rutas, _resumen_clasificados(clasificados)
    )


def _resolver_archivo_expediente(identificador: str, nombre: str) -> str:
    _verificar_expediente(identificador)
    if not expedientes.existe(identificador):
        raise HTTPException(status_code=404, detail="No existe ese expediente.")
    for ruta in expedientes.archivos(identificador):
        if os.path.basename(ruta) == nombre:
            return ruta
    raise HTTPException(status_code=404, detail="No se encontró ese archivo en el expediente.")


_SIN_DOCUMENTOS_ADMITIDOS = (
    "Ninguno de los archivos recibidos tiene un formato admitido "
    "(PDF, Word, Excel, XML, imágenes, ZIP o RAR)."
)


def _contratos_que_pueden_recibir(propietario: str) -> list[Any]:
    """Contratos entre los que se busca el que ya tiene los documentos.

    Con sesión, solo los del propietario: ni la coordinación debe terminar cargando documentos
    en el contrato de otra persona, ni un aviso puede revelar que ese contrato existe.
    """
    repositorio, _ = _repositorio()
    filtro = propietario if _USUARIO_ACTUAL.get() is not None else None
    try:
        return list(repositorio.listar(limite=0, usuario_id=filtro))
    except RepositorioNoDisponible:
        return []


def _carpeta_del_contrato(clave: str) -> str:
    """Carpeta real del contrato; la crea y la registra si el contrato no tenía."""
    guardado = _buscar(clave)
    anterior = guardado.metadatos.get("carpeta", "")
    carpeta = _carpeta_del_analisis(guardado)
    if carpeta != anterior:
        _persistir(guardado)
    return expedientes.resolver_identificador(carpeta)


def _reconocer_contrato_ya_cargado(clave: str, rutas: Sequence[str]) -> dict[str, Any]:
    """Responde sin leer ningún documento cuando el contrato ya los tiene todos."""
    guardado = _buscar(clave)
    carpeta = _carpeta_del_contrato(clave)
    documentos, _, pendiente = _documentos_guardados(guardado, carpeta)
    return {
        "expediente": carpeta,
        "analisis": clave,
        "documentos": documentos,
        "inventario_pendiente": pendiente,
        "reutilizado": True,
        **respuesta_de_carga(expedientes.incorporar(carpeta, rutas)),
    }


def _procesar_carga_expediente(pares: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Recibe documentos y los lleva al contrato que les corresponde, nuevo o ya guardado.

    La lectura ocurre en una carpeta temporal y fuera del candado. La decisión se toma dentro,
    con la lista de contratos recién leída, para que dos envíos simultáneos no abran dos.
    """
    with tempfile.TemporaryDirectory(prefix="supervision-carga-") as temporal:
        try:
            rutas, rechazados = recibir_archivos(temporal, pares)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if not rutas:
            raise HTTPException(status_code=400, detail=_SIN_DOCUMENTOS_ADMITIDOS)

        propietario = _usuario_actual_id()
        usuario_actual = _USUARIO_ACTUAL.get()
        es_coord = bool(usuario_actual is not None and usuario_actual.rol == "coordinacion")
        archivos_meta = [
            {
                "nombre": os.path.basename(ruta),
                "tamano_bytes": os.path.getsize(ruta),
                "sha256": sha256_archivo(ruta),
            }
            for ruta in rutas
        ]
        with CANDADO_ANALISIS:
            destino, completo = buscar_destino(
                expedientes, _contratos_que_pueden_recibir(propietario), rutas
            )
            if completo:
                return _reconocer_contrato_ya_cargado(destino, rutas)
            if usuario_actual is not None:
                repositorio, _ = _repositorio()
                evaluacion = evaluar_preflight_archivos(
                    repositorio=repositorio,
                    archivos=archivos_meta,
                    numero_proceso="",
                    usuario_id=propietario,
                    registrar_auditoria=_registrar_evento_auditoria,
                    es_coordinacion=es_coord,
                )
                if evaluacion["estado"] == "solicitud_creada":
                    return {
                        "expediente": "",
                        "analisis": "",
                        "documentos": [],
                        "reutilizado": False,
                        "solicitud_creada": True,
                        "solicitud_id": evaluacion["solicitud_id"],
                        "agregados": 0,
                        "ya_cargados": [],
                        "rechazados": rechazados,
                        "mensaje": evaluacion["mensaje"],
                    }
                if evaluacion["estado"] in {"existente_completo", "existente_parcial"}:
                    destino_comp = str(evaluacion["analisis"])
                    carpeta_comp = _carpeta_del_contrato(destino_comp)
                    res_comp = replace(
                        expedientes.incorporar(carpeta_comp, rutas), rechazados=rechazados
                    )
                    if not res_comp.guardados:
                        guardado_comp = _buscar(destino_comp)
                        docs_comp, _, pend_comp = _documentos_guardados(guardado_comp, carpeta_comp)
                        return {
                            "expediente": carpeta_comp,
                            "analisis": destino_comp,
                            "documentos": docs_comp,
                            "inventario_pendiente": pend_comp,
                            "reutilizado": True,
                            "vinculado": bool(evaluacion.get("vinculado")),
                            **respuesta_de_carga(res_comp),
                            "mensaje": evaluacion["mensaje"],
                        }
                    datos_act = _actualizar_inventario_y_borrador(carpeta_comp, res_comp)
                    return {
                        **datos_act,
                        "reutilizado": True,
                        "vinculado": bool(evaluacion.get("vinculado")),
                        "mensaje": f"{evaluacion['mensaje']} {datos_act['mensaje']}".strip(),
                    }

        repo_cache, _ = _repositorio()
        clasificados = clasificar_con_cache(repo_cache, rutas, clasificar_fn=clasificar_documentos)
        proceso = construir_expediente(clasificados)[0].numero_proceso or proceso_citado(clasificados)
        with CANDADO_ANALISIS:
            destino, _ = buscar_destino(
                expedientes, _contratos_que_pueden_recibir(propietario), rutas, proceso
            )
            vinculado_proceso = False
            if not destino and usuario_actual is not None and proceso:
                repositorio, _ = _repositorio()
                evaluacion_proc = evaluar_preflight_archivos(
                    repositorio=repositorio,
                    archivos=archivos_meta,
                    numero_proceso=proceso,
                    usuario_id=propietario,
                    registrar_auditoria=_registrar_evento_auditoria,
                    es_coordinacion=es_coord,
                )
                if evaluacion_proc["estado"] == "solicitud_creada":
                    return {
                        "expediente": "",
                        "analisis": "",
                        "documentos": [],
                        "reutilizado": False,
                        "solicitud_creada": True,
                        "solicitud_id": evaluacion_proc["solicitud_id"],
                        "agregados": 0,
                        "ya_cargados": [],
                        "rechazados": rechazados,
                        "mensaje": evaluacion_proc["mensaje"],
                    }
                if evaluacion_proc["estado"] in {"existente_completo", "existente_parcial"}:
                    destino = str(evaluacion_proc["analisis"])
                    vinculado_proceso = bool(evaluacion_proc.get("vinculado"))
            carpeta = _carpeta_del_contrato(destino) if destino else expedientes.crear()
            try:
                resultado = replace(expedientes.incorporar(carpeta, rutas), rechazados=rechazados)
            except OSError:
                if not destino:
                    expedientes.eliminar(carpeta)
                raise
            if not destino:
                _registrar_borrador_expediente(carpeta, rutas=expedientes.archivos(carpeta))
    return {
        **_actualizar_inventario_y_borrador(carpeta, resultado),
        "reutilizado": bool(destino),
        "vinculado": vinculado_proceso,
    }


def _actualizar_inventario_y_borrador(
    identificador: str, resultado: ResultadoCarga
) -> dict[str, Any]:
    """Clasifica el expediente completo y registra sus documentos.

    Leer tarda: si mientras tanto otra petición agregó o quitó archivos, se repite con la lista
    vigente. Lo ya leído queda en memoria, así que repetir solo cuesta lo que cambió.
    """
    while True:
        if not expedientes.existe(identificador):
            raise HTTPException(status_code=404, detail="El contrato se eliminó durante la carga.")
        carpeta = expedientes.resolver_identificador(identificador)
        rutas = expedientes.archivos(carpeta)
        clasificados = clasificar_documentos(rutas)
        with CANDADO_ANALISIS:
            if expedientes.archivos(identificador) != rutas:
                continue
            _guardar_inventario(carpeta, clasificados)
            clave = _registrar_borrador_expediente(carpeta, clasificados=clasificados)
        return {
            "expediente": carpeta,
            "analisis": clave,
            "documentos": _resumen_clasificados(clasificados),
            **respuesta_de_carga(resultado),
        }


def _procesar_documentos_adicionales(
    identificador: str, pares: list[tuple[str, bytes]]
) -> dict[str, Any]:
    """Agrega documentos adicionales a un expediente existente y recalcula su inventario."""
    try:
        with CANDADO_ANALISIS:
            resultado = expedientes.agregar_archivos(identificador, pares)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not resultado.guardados and not resultado.ya_cargados:
        raise HTTPException(status_code=400, detail=_SIN_DOCUMENTOS_ADMITIDOS)
    if not resultado.guardados:
        carpeta = expedientes.resolver_identificador(identificador)
        repositorio, _ = _repositorio()
        guardado = repositorio.obtener_por_carpeta(carpeta)
        if guardado is not None:
            documentos, _, pendiente = _documentos_guardados(guardado, carpeta)
            return {
                "expediente": carpeta,
                "analisis": guardado.identificador,
                "documentos": documentos,
                "inventario_pendiente": pendiente,
                **respuesta_de_carga(resultado),
            }
    return _actualizar_inventario_y_borrador(identificador, resultado)


def _integrar_borrador_en_su_contrato(
    clave: str, carpeta: str, numero_proceso: str, tipos: dict[str, str]
) -> tuple[str, str, dict[str, str]] | None:
    """Pasa un borrador recién leído al contrato que ya existe para el mismo proceso.

    Ocurre cuando el número solo se conoce al analizar. Devuelve la clave y la carpeta del
    contrato, con los tipos que la persona eligió ya referidos a los nombres de allá; ``None``
    si no hay nada que integrar. Un borrador con trabajo propio nunca se toca.
    """
    proceso = proceso_comparable(numero_proceso)
    if not clave or not proceso:
        return None
    with CANDADO_ANALISIS:
        borrador = _buscar(clave)
        intacto = (
            not borrador.numero_proceso
            and borrador.metadatos.get("estado") == "cargado"
            and borrador.bitacora == BitacoraModificaciones()
            and borrador.verificacion_entrega == VerificacionEntrega()
            and borrador.gestion_pagos == GestionPagosContrato()
        )
        if not intacto:
            return None
        rutas = expedientes.archivos(carpeta)
        iguales = [
            fila
            for fila in _contratos_que_pueden_recibir(borrador.usuario_id)
            if fila.identificador != clave and proceso_comparable(fila.numero_proceso) == proceso
        ]
        destino, _ = buscar_destino(expedientes, iguales, rutas, numero_proceso)
        if not destino:
            return None
        carpeta_destino = _carpeta_del_contrato(destino)
        resultado = expedientes.incorporar(carpeta_destino, rutas)
        nombres = {
            os.path.basename(ruta): os.path.basename(ruta) for ruta in resultado.guardados
        }
        nombres.update(
            (r.nombre, r.existente) for r in (*resultado.versiones, *resultado.ya_cargados)
        )
        tamanos = {os.path.getsize(ruta) for ruta in rutas}
        copiados = expedientes.huellas(carpeta_destino, tamanos)
        if all(sha256_archivo(ruta) in copiados for ruta in rutas):
            repositorio, _ = _repositorio()
            try:
                expedientes.eliminar(carpeta)
                if not repositorio.eliminar(clave):
                    _MEMORIA.eliminar(clave)
            except (OSError, RepositorioNoDisponible):
                logging.getLogger("supervision.carga").warning(
                    "El borrador %s se integró al contrato %s, pero no se pudo retirar.",
                    clave,
                    destino,
                )
        return (
            destino,
            carpeta_destino,
            {nombres[nombre]: tipo for nombre, tipo in tipos.items() if nombre in nombres},
        )


# Rutas /api/expedientes/* y /api/secop/consultar enrutadas desde
# app/servicios/rutas_expedientes.py.


_TIPOS_ARCHIVO: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".xml": "application/xml",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv; charset=utf-8",
    ".tsv": "text/tab-separated-values; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
}


def _media_type_archivo(ruta: str) -> str:
    ext = os.path.splitext(ruta)[1].lower()
    return _TIPOS_ARCHIVO.get(ext, "application/octet-stream")


# Los archivos del expediente no cambian: el almacén nunca reescribe uno cargado. El visor
# muestra el original y el botón de descarga pide el mismo archivo, así que sin esta cabecera
# el navegador lo bajaba dos veces. Cinco minutos es lo que ya usan las páginas en PNG.
_CABECERAS_ARCHIVO_ORIGINAL = {"Cache-Control": "private, max-age=300"}

# Permisos para abrir documentos y reconstruir sus tablas. Es trabajo de procesador puro que
# retiene el intérprete: dejarlo crecer hasta los cuarenta hilos del grupo de FastAPI dejaba
# sin turno a peticiones que solo tenían que leer un JSON o enviar un archivo. Con dos, una
# vista previa pesada nunca copa el servidor.
_PERMISOS_LECTURA_PESADA = threading.Semaphore(2)


def _tipo_para_vista_previa(
    ruta: str, tipo: str, clasificar_sin_tipo: bool = True
) -> tuple[str, str | None]:
    """Tipo y código de formato del archivo que se va a previsualizar.

    Cuando el supervisor ya eligió el tipo en la pantalla, se respeta sin volver a abrir el
    archivo. Clasificar por contenido cuesta una lectura completa del documento —texto, tablas
    y reconocimiento óptico de las páginas en imagen— y entrega ese mismo tipo, porque la
    elección manual manda sobre la automática. El código de formato lo deriva después
    ``generar_vista_previa`` del documento que sí necesita leer.
    """
    elegido = tipo.strip()
    if elegido:
        return elegido, None
    if not clasificar_sin_tipo:
        return "", None
    clasificados = clasificar_documentos((ruta,))
    if clasificados:
        return clasificados[0].tipo.value, clasificados[0].codigo_formato
    return "", None


# --------------------------------------------------------------------------------------
# Análisis guardados (rutas en app/servicios/rutas_analisis.py y rutas_informes.py)
# --------------------------------------------------------------------------------------


def _entrada_de_resumen(
    nombre: str,
    tipo: str,
    paginas: int,
    codigo_formato: str | None,
) -> dict[str, Any]:
    """Entrada del resumen con lo que se sabe sin abrir el archivo."""
    return {
        "nombre": nombre,
        "tipo": tipo,
        "paginas": paginas,
        "paginas_sin_texto": [],
        "visualizable": nombre.lower().endswith(_EXTENSIONES_VISUALES),
        "previsualizable": True,
        "codigo_formato": codigo_formato,
        "error": None,
    }


def _resumen_desde_lo_guardado(
    guardado: AnalisisGuardado, rutas: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """Resumen de los documentos con lo que ya se sabe, sin leer un solo archivo.

    Es lo que se entrega mientras el inventario del expediente se construye. ``visualizable``
    se deriva de la extensión porque eso no cuesta nada y deja el visor usable de inmediato;
    ``paginas_sin_texto`` queda vacío hasta que la clasificación diga qué páginas van en imagen.

    Algunos contratos guardados no conservan la lista de sus documentos. Para esos se nombran
    los archivos que están en la carpeta, que es un hecho comprobable con un ``listdir``: así
    el supervisor ve de una vez qué hay en el expediente. El tipo queda en «desconocido»
    —no se adivina— hasta que la segunda fase lo determine.
    """
    if guardado.expediente.documentos:
        return [
            _entrada_de_resumen(d.nombre, d.tipo.value, d.paginas, d.codigo_formato)
            for d in guardado.expediente.documentos
        ]
    return [
        _entrada_de_resumen(os.path.basename(ruta), TipoDocumento.DESCONOCIDO.value, 0, None)
        for ruta in rutas
    ]


def _documentos_guardados(
    guardado: AnalisisGuardado, carpeta: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Devuelve (documentos, documentos_visuales, inventario_pendiente) de un contrato.

    Este camino nunca clasifica: leer y reconocer los documentos de un expediente tarda
    decenas de segundos y dejaba la apertura del contrato muda todo ese rato. Sirve el
    inventario guardado cuando la carpeta no ha cambiado y, si no lo hay, entrega lo ya
    persistido y avisa con ``inventario_pendiente`` para que la interfaz pida la segunda fase
    en ``GET /api/analisis/{clave}/documentos``, que sí clasifica y deja el inventario escrito.
    """
    if carpeta and expedientes.existe(carpeta):
        rutas = expedientes.archivos(carpeta)
        if rutas:
            del_inventario = leer_inventario(expedientes.ruta(carpeta), rutas)
            if del_inventario is not None:
                return del_inventario, _filtrar_visuales(del_inventario), False
            respaldo = _resumen_desde_lo_guardado(guardado, rutas)
            return respaldo, _filtrar_visuales(respaldo), True
    respaldo = _resumen_desde_lo_guardado(guardado)
    return respaldo, _filtrar_visuales(respaldo), False


def _carpetas_conocidas_repositorio(repositorio: Any, filas_visibles: Sequence[Any]) -> set[str]:
    """Reúne todas las carpetas asociadas a contratos en el repositorio y en memoria."""
    conocidas = {fila.carpeta for fila in filas_visibles if getattr(fila, "carpeta", "")}
    try:
        total = repositorio.contar() if hasattr(repositorio, "contar") else len(filas_visibles)
        if total > len(filas_visibles):
            todas = repositorio.listar(limite=0)
            conocidas.update(fila.carpeta for fila in todas if getattr(fila, "carpeta", ""))
    except RepositorioNoDisponible:
        pass
    conocidas.update(
        fila.carpeta for fila in _MEMORIA.listar(limite=0) if getattr(fila, "carpeta", "")
    )
    return conocidas


def _conteo_adiciones_de(identificador: str) -> int:
    """Elementos con adición de un análisis guardado; 0 si no se puede leer.

    El listado es una vista de apoyo: si un análisis concreto no se puede cargar, la lista
    debe seguir saliendo completa en lugar de fallar por un dato informativo.
    """
    repositorio, _ = _repositorio()
    try:
        guardado = repositorio.obtener(identificador)
    except Exception:
        guardado = None
    if guardado is None:
        return 0
    try:
        return conteo_elementos_con_adicion(
            guardado.expediente, guardado.informe, guardado.bitacora
        )
    except Exception:  # pragma: no cover - nunca debe tumbar el listado
        return 0


def _expediente_enriquecido_desde_informe(
    expediente: Expediente, informe: InformeSupervision
) -> Expediente:
    """Combina sobre copia los soportes ingresados por el supervisor en el informe."""
    garantias_informe = tuple(
        g for g in informe.garantias if g.numero_poliza.strip()
    )
    garantias = (
        fusionar_garantias(expediente.garantias_constituidas, garantias_informe)
        if garantias_informe
        else expediente.garantias_constituidas
    )

    facturas = expediente.facturas
    if not facturas:
        facturas_informe = tuple(
            FacturaExpediente(
                numero=fila.numero_factura.strip(),
                fecha=fila.fecha,
                valor=fila.valor_facturado,
            )
            for fila in informe.avance_financiero
            if fila.numero_factura.strip()
            and (fila.fecha is not None or fila.valor_facturado is not None)
        )
        if facturas_informe:
            facturas = facturas_informe

    aportes = expediente.aportes_seguridad_social
    if not aportes:
        aportes_informe = tuple(
            aporte
            for aporte in informe.seguridad_social
            if aporte.planilla.strip()
            and (aporte.periodo.strip() or aporte.fecha_pago is not None)
        )
        if aportes_informe:
            aportes = aportes_informe

    return replace(
        expediente,
        garantias_constituidas=garantias,
        facturas=facturas,
        aportes_seguridad_social=aportes,
    )


def _resolver_garantia_edicion(
    guardado: AnalisisGuardado, indice: int, datos: dict[str, Any]
) -> tuple[InformeSupervision, Garantia]:
    informe = guardado.informe
    bruto_informe = datos.get("informe")
    if isinstance(bruto_informe, dict):
        interpretado = desde_dict(InformeSupervision, bruto_informe)
        if interpretado is not None:
            informe = interpretado
    garantias = list(informe.garantias)
    bruto_garantia = datos.get("garantia")
    editada = desde_dict(Garantia, bruto_garantia) if isinstance(bruto_garantia, dict) else None
    if 0 <= indice < len(garantias):
        return informe, editada if editada is not None else garantias[indice]
    if editada is not None and indice == len(garantias):
        return replace(informe, garantias=(*garantias, editada)), editada
    raise HTTPException(status_code=404, detail="No existe la póliza indicada en el informe.")


# Rutas /api/garantias/portales, /api/analisis/{clave}/secop/contrastar y
# /api/analisis/{clave}/garantias/* (preparar/aplicar) enrutadas desde
# app/servicios/rutas_garantias.py.


def _respuesta_garantia_actualizada(
    guardado: AnalisisGuardado,
    informe: InformeSupervision,
    indice: int,
    actualizada: Garantia,
    version_esperada: int | None = None,
) -> dict[str, Any]:
    """Re-evalúa el expediente tras actualizar una garantía, persiste y arma la respuesta."""
    garantias_nuevas = list(informe.garantias)
    garantias_nuevas[indice] = actualizada
    informe_con_garantia = replace(informe, garantias=tuple(garantias_nuevas))

    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, informe_con_garantia
    )
    obligaciones_actualizadas = enriquecer_obligaciones(
        expediente_enriquecido, informe_con_garantia.obligaciones
    )
    informe_actualizado = replace(informe_con_garantia, obligaciones=obligaciones_actualizadas)
    contexto = _contexto_guardado(guardado, expediente_enriquecido, informe_actualizado)
    hallazgos = evaluar(contexto)

    guardado.expediente = expediente_enriquecido
    guardado.informe = informe_actualizado
    guardado.hallazgos = hallazgos
    guardado.metadatos["estado"] = "informe_guardado"
    aviso = _persistir(guardado, version_esperada=version_esperada)
    from app.dominio.guias_hallazgos import cargar_gestion_desde_metadatos
    from app.servicios.presentacion_hallazgos import resumen_hallazgos, serializar_hallazgos

    gestion = cargar_gestion_desde_metadatos(guardado.metadatos)
    return {
        "analisis": guardado.identificador,
        "version": int(guardado.version or 1),
        "aviso_persistencia": aviso,
        "garantia": a_dict(actualizada),
        "expediente": a_dict(expediente_enriquecido),
        "informe": a_dict(informe_actualizado),
        "hallazgos": serializar_hallazgos(hallazgos, guardado.metadatos),
        **resumen_hallazgos(hallazgos, guardado.metadatos),
        "pendientes": list(informe_actualizado.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe_actualizado, hallazgos, gestion=gestion),
    }


def _archivos_poliza_del_analisis(guardado: AnalisisGuardado) -> list[tuple[str, TipoDocumento]]:
    """Localiza los archivos de póliza o aprobación cargados en el expediente."""
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta:
        return []
    tipos_por_nombre = {
        doc.nombre: doc.tipo for doc in guardado.expediente.documentos
    }
    encontrados: list[tuple[str, TipoDocumento]] = []
    for ruta in expedientes.archivos(carpeta):
        nombre = os.path.basename(ruta)
        tipo = tipos_por_nombre.get(nombre) or clasificar_por_nombre(nombre)
        if tipo in (TipoDocumento.POLIZA, TipoDocumento.APROBACION_GARANTIA):
            encontrados.append((ruta, tipo))
    return encontrados


def _codigo_seguridad_truncado(codigo: str) -> bool:
    limpio = codigo.strip()
    return 20 <= len(limpio) <= 23 and not limpio.endswith("=")


def _garantia_requiere_relectura(garantia: Garantia) -> bool:
    """Indica si la garantía requiere lectura o refuerzo local desde la carátula en disco."""
    origen = garantia.origen_extraccion.strip()
    if not garantia.numero_poliza.strip() and origen in ("", "contrato_secop"):
        return True
    if origen == "ocr_local":
        falta_amparo = not garantia.amparos or any(
            a.desde is None or a.hasta is None or a.valor is None
            for a in garantia.amparos
        )
        return falta_amparo or _codigo_seguridad_truncado(garantia.codigo_seguridad)
    return False


_RE_ANEXO_NOMBRE_POLIZA = re.compile(
    r"(?:POL[_\s-]+\d+[_\s-]+\d+[_\s-]+\d+|CUM[_\s-]+\d+)[_\s-]+(\d{1,3})(?=[_\s.-]|$)",
    re.IGNORECASE,
)


def _anexo_en_nombre_poliza(ruta: str) -> int | None:
    coinc = _RE_ANEXO_NOMBRE_POLIZA.search(os.path.basename(ruta))
    return int(coinc.group(1)) if coinc else None


def _extraer_candidata_poliza(
    guardado: AnalisisGuardado,
    *,
    usar_ia: bool = False,
    garantia_base: Garantia | None = None,
) -> tuple[Garantia | None, Decimal | None]:
    """Lee la carátula de póliza desde el expediente (OCR local y respaldo multimodal)."""
    archivos_poliza = _archivos_poliza_del_analisis(guardado)
    if not archivos_poliza:
        return None, None

    leidas: list[Garantia] = []
    totales_por_garantia: list[tuple[Garantia, Decimal]] = []
    docs_para_ia: list[Any] = []
    total_declarado: Decimal | None = None
    for ruta, tipo in archivos_poliza:
        documento = leer_documento(
            ruta, con_tablas=True, usar_cache=False, alta_precision=True
        )
        if documento.error:
            continue
        extraido = leer_poliza(DocumentoClasificado(documento, tipo, None))
        total_doc = extraido.get("total_asegurado_poliza")
        garantias_doc = extraido.get("garantias_constituidas")
        if isinstance(garantias_doc, tuple):
            leidas.extend(garantias_doc)
            if isinstance(total_doc, Decimal) and garantias_doc:
                totales_por_garantia.append((garantias_doc[0], total_doc))
        elif isinstance(total_doc, Decimal):
            total_declarado = total_doc
        if (
            documento.metadatos.get("paginas_en_imagen")
            or documento.metadatos.get("es_imagen") == "true"
        ):
            docs_para_ia.append(documento)

    if totales_por_garantia:
        mejor = max(
            totales_por_garantia,
            key=lambda par: (
                int(par[0].anexo) if par[0].anexo.strip().isdigit() else -1,
                par[0].fecha_expedicion or date.min,
            ),
        )
        total_declarado = mejor[1]

    valor_vigente = valor_vigente_contrato(guardado.expediente, guardado.informe)
    candidata = fusionar_garantias((), tuple(leidas))[0] if leidas else None
    candidata, total_declarado = reforzar_extraccion_poliza_con_pasada2(
        docs_para_ia,
        candidata,
        total_declarado,
        valor_contrato=valor_vigente,
        garantias_exigidas=guardado.expediente.garantias_exigidas,
    )
    lector_vision = _lector_poliza_vision()
    debe_consultar_ia = usar_ia or (
        lector_vision.disponible
        and (candidata is None or garantia_necesita_respaldo_vision(candidata))
    )
    if usar_ia and not lector_vision.disponible:
        raise HTTPException(
            status_code=503,
            detail=(
                "No hay clave de visión multimodal configurada. Configure SUPERVISION_VISION_CLAVE, "
                "GEMINI_API_KEY o SUPERVISION_IA_CLAVE para usar lectura asistida por IA."
            ),
        )

    if debe_consultar_ia and lector_vision.disponible and docs_para_ia:
        for doc in docs_para_ia:
            imagenes: list[bytes] = []
            max_pag = (
                1 if doc.metadatos.get("es_imagen") == "true" else min(2, doc.total_paginas)
            )
            for pag in range(1, max_pag + 1):
                try:
                    imagenes.append(renderizar_pagina_imagen(doc.ruta, pagina=pag, escala=2.0))
                except Exception:
                    continue
            if not imagenes:
                continue
            try:
                datos_ia = lector_vision.leer_caratula(imagenes, doc.nombre)
            except AsistenteNoDisponible as error:
                if usar_ia:
                    raise HTTPException(status_code=502, detail=str(error)) from error
                continue
            garantia_ia, total_ia = construir_garantia_desde_vision(
                datos_ia, garantia_base=candidata or garantia_base
            )
            if total_ia is not None:
                total_declarado = total_ia
            candidata = (
                fusionar_garantias((candidata,), (garantia_ia,))[0]
                if candidata is not None
                else garantia_ia
            )
            break

    return candidata, total_declarado


def _hay_anexo_mas_reciente_en_disco(
    archivos_poliza: list[tuple[str, TipoDocumento]], garantias: tuple[Garantia, ...]
) -> bool:
    """Detecta si en disco hay un archivo de póliza con anexo mayor al guardado."""
    anexos_archivo = [
        num
        for ruta, _ in archivos_poliza
        if (num := _anexo_en_nombre_poliza(ruta)) is not None
    ]
    if not anexos_archivo:
        return False
    mayor_en_disco = max(anexos_archivo)
    anexos_actuales = [
        int(g.anexo.strip()) for g in garantias if g.anexo.strip().isdigit()
    ]
    return not anexos_actuales or mayor_en_disco > max(anexos_actuales)


def _sincronizar_polizas_si_faltantes(
    guardado: AnalisisGuardado,
    informe: InformeSupervision,
) -> tuple[Expediente, InformeSupervision, bool]:
    """Relee la póliza en disco si faltan datos o si hay un anexo más reciente."""
    archivos_poliza = _archivos_poliza_del_analisis(guardado)
    if not archivos_poliza:
        return guardado.expediente, informe, False
    hay_nuevo_anexo = _hay_anexo_mas_reciente_en_disco(archivos_poliza, informe.garantias)
    faltan_garantias = (
        not informe.garantias
        or hay_nuevo_anexo
        or any(_garantia_requiere_relectura(g) for g in informe.garantias)
    )
    if not faltan_garantias:
        return guardado.expediente, informe, False

    base = informe.garantias[0] if informe.garantias else None
    candidata, total_declarado = _extraer_candidata_poliza(
        guardado, usar_ia=False, garantia_base=base
    )
    if candidata is None:
        return guardado.expediente, informe, False

    valor_vigente = valor_vigente_contrato(guardado.expediente, informe)
    if informe.garantias:
        nuevas: list[Garantia] = []
        for g in informe.garantias:
            if hay_nuevo_anexo or _garantia_requiere_relectura(g):
                fusionada = fusionar_garantias((g,), (candidata,))[0]
                nuevas.append(
                    validar_extraccion_poliza(
                        fusionada,
                        valor_contrato=valor_vigente,
                        garantias_exigidas=guardado.expediente.garantias_exigidas,
                        total_declarado=total_declarado,
                    )
                )
            else:
                nuevas.append(g)
        garantias_actualizadas = tuple(nuevas)
    else:
        garantias_actualizadas = (
            validar_extraccion_poliza(
                candidata,
                valor_contrato=valor_vigente,
                garantias_exigidas=guardado.expediente.garantias_exigidas,
                total_declarado=total_declarado,
            ),
        )

    expediente_actualizado = replace(
        guardado.expediente, garantias_constituidas=garantias_actualizadas
    )
    informe_actualizado = replace(informe, garantias=garantias_actualizadas)
    return expediente_actualizado, informe_actualizado, True


def _ahora_utc() -> datetime:
    """Instante de registro de un movimiento de la bitácora."""
    return datetime.now(timezone.utc)


def _tipo_modificacion(crudo: str) -> TipoModificacion:
    """Tipo de modificación pedido por la interfaz, con la adición como valor seguro."""
    try:
        return TipoModificacion(crudo or "adicion_valor")
    except ValueError:
        return TipoModificacion.ADICION_VALOR


def _aviso_proceso_duplicado(identificador: str, numero_proceso: str) -> str:
    """Avisa cuando el mismo número de proceso ya tiene otros análisis guardados.

    Cada carga abre un expediente nuevo, así que el mismo contrato puede quedar varias veces
    en la lista. Si no se dice, se abre el análisis equivocado —uno sin la adición aplicada— y
    el alcance parece incompleto sin que nada haya fallado.
    """
    proceso = (numero_proceso or "").strip()
    if not proceso:
        return ""
    repositorio, _ = _repositorio()
    try:
        filas = repositorio.listar(limite=2000)
    except Exception:  # pragma: no cover - el aviso nunca debe tumbar el análisis
        return ""
    otros = [
        fila
        for fila in filas
        if (fila.numero_proceso or "").strip() == proceso and fila.identificador != identificador
    ]
    if not otros:
        return ""
    return (
        f"El proceso {proceso} ya tiene {len(otros) + 1} análisis guardados. Revisa en «Mis "
        "contratos» que estás trabajando sobre el expediente correcto: cada uno lleva su "
        "propia adición y su propia lista de entrega."
    )


def _persistir(
    guardado: AnalisisGuardado, version_esperada: int | None = None
) -> str:
    """Guarda el análisis y devuelve el aviso cuando hubo que recurrir a la memoria.

    Si ``version_esperada`` no coincide con la versión almacenada, traduce
    ``ConflictoVersion`` a HTTP 409 sin sobrescribir cambios previos.
    """
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado, version_esperada=version_esperada)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except ConflictoVersion as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RepositorioNoDisponible as error:
        try:
            _MEMORIA.guardar(guardado, version_esperada=version_esperada)
        except ConflictoVersion as conflicto:
            raise HTTPException(status_code=409, detail=str(conflicto)) from conflicto
        aviso = str(error)
    return aviso


def _respuesta_bitacora(guardado: AnalisisGuardado) -> dict[str, Any]:
    """Memoria de la Sección 7 y el resultado de comprobar su cadena de huellas."""
    bitacora = guardado.bitacora
    return {
        "bitacora": a_dict(bitacora),
        "advertencias": a_dict(bitacora.advertencias),
        "integridad": {
            "resumen": resumen_integridad(bitacora),
            "problemas": a_dict(verificar(bitacora)),
        },
    }


def _carpeta_del_analisis(guardado: AnalisisGuardado) -> str:
    """Carpeta del expediente en el almacén; la crea si el análisis aún no tiene una."""
    carpeta = guardado.metadatos.get("carpeta", "")
    if carpeta and expedientes.existe(carpeta):
        return carpeta
    nueva = expedientes.crear()
    guardado.metadatos["carpeta"] = nueva
    return nueva


def _guardar_soporte_modificacion(
    guardado: AnalisisGuardado,
    nombre: str,
    contenido: bytes,
    tipo: TipoFuenteModificacion,
    ahora: datetime,
    hoja: str = "",
    items_aportados: int = 0,
) -> FuenteModificacion:
    """Guarda el archivo en la carpeta de la modificación y lo describe para la bitácora."""
    carpeta = _carpeta_del_analisis(guardado)
    ruta = expedientes.guardar_fuente_modificacion(carpeta, nombre, contenido)
    return FuenteModificacion(
        nombre=nombre,
        hoja=hoja,
        tipo=tipo,
        sha256=sha256_bytes(contenido),
        bytes=len(contenido),
        items_aportados=items_aportados,
        cargada=ahora,
        ruta_relativa=ruta,
    )


def _advertencias_de_la_modificacion(
    guardado: AnalisisGuardado,
    expediente: Expediente,
    informe: InformeSupervision,
    detalle: DetalleJustificacionModificacion,
    diagnostico: Any,
    ahora: datetime,
    avisos: Sequence[tuple[str, str]] = (),
) -> tuple[AdvertenciaModificacion, ...]:
    """Deriva las advertencias del momento conservando lo que el supervisor ya decidió."""
    previas = guardado.bitacora.advertencias
    nuevas = combinar_advertencias(
        advertencias_persistentes(previas),
        advertencias_de_parseo(avisos, ahora),
        advertencias_de_diagnostico(detalle, diagnostico, ahora),
        advertencias_de_facturacion(expediente, informe, detalle, ahora),
    )
    return fusionar_advertencias(previas, nuevas, ahora)


def _fusionar_facturas(
    previas: tuple[FacturaExpediente, ...], nuevas: Sequence[FacturaExpediente]
) -> tuple[FacturaExpediente, ...]:
    """Agrega las facturas nuevas sin repetir una idéntica.

    Una factura con el mismo número y otro valor no reemplaza a la anterior: queda registrada
    para que la advertencia de duplicidad la señale en lugar de taparla.
    """
    resultado = list(previas)
    vistas = {(colapsar_espacios(f.numero), f.valor, f.fecha) for f in previas}
    for factura in nuevas:
        clave = (colapsar_espacios(factura.numero), factura.valor, factura.fecha)
        if clave in vistas:
            continue
        vistas.add(clave)
        resultado.append(factura)
    return tuple(resultado)


def _conservar_seccion_siete(
    anterior: InformeSupervision, nuevo: InformeSupervision
) -> InformeSupervision:
    """Traslada la Sección 7 al informe que acaba de reconstruirse desde los documentos.

    El reanálisis arma el informe a partir del expediente, y la modificación contractual no
    sale de ahí: la escribe el supervisor. Sin este traslado, subir una factura borraba los
    ítems, la justificación y la certificación del trámite modificatorio.
    """
    detalle = anterior.detalle_modificacion
    if not detalle.activa:
        return nuevo
    return replace(
        nuevo,
        detalle_modificacion=detalle,
        justificacion_modificacion=anterior.justificacion_modificacion,
        certificacion=anterior.certificacion,
        observaciones=anterior.observaciones or nuevo.observaciones,
    )


def _fuentes_de_documentos(
    pares: Sequence[tuple[str, bytes]], ahora: datetime
) -> tuple[FuenteModificacion, ...]:
    """Describe para la bitácora los documentos que acaban de entrar al expediente."""
    return tuple(
        FuenteModificacion(
            nombre=nombre,
            tipo=TipoFuenteModificacion.DOCUMENTO,
            sha256=sha256_bytes(contenido),
            bytes=len(contenido),
            cargada=ahora,
            ruta_relativa=os.path.join(CARPETA_FUENTES, nombre_seguro(nombre)),
        )
        for nombre, contenido in pares
    )


def _tipo_fuente_solicitud(nombre: str) -> TipoFuenteModificacion:
    limpio = nombre.lower().replace("ó", "o")
    if "cotiz" in limpio:
        return TipoFuenteModificacion.COTIZACION
    return TipoFuenteModificacion.SOLICITUD


def _clasificar_soporte_modificacion(
    fuente: FuenteModificacion, clasificado
) -> tuple[FuenteModificacion, FacturaExpediente | None]:
    nombre_normalizado = fuente.nombre.lower().replace("ó", "o")
    if clasificado.tipo is TipoDocumento.FACTURA:
        return (
            replace(fuente, tipo=TipoFuenteModificacion.FACTURA),
            leer_factura(clasificado),
        )
    if clasificado.tipo is TipoDocumento.COTIZACION or (
        clasificado.tipo is TipoDocumento.DESCONOCIDO and "cotiz" in nombre_normalizado
    ):
        return (replace(fuente, tipo=TipoFuenteModificacion.COTIZACION), None)
    if clasificado.tipo is TipoDocumento.DESCONOCIDO and "factura" in nombre_normalizado:
        return (replace(fuente, tipo=TipoFuenteModificacion.FACTURA), None)
    return (fuente, None)


def _resolver_archivo_modificacion(guardado: AnalisisGuardado, nombre: str) -> str:
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        raise HTTPException(
            status_code=404,
            detail="Este contrato no tiene archivos guardados en disco.",
        )
    for fuente in reversed(guardado.bitacora.fuentes):
        relativa = fuente.ruta_relativa or ""
        if not relativa:
            continue
        if nombre in (os.path.basename(relativa), fuente.nombre):
            resuelta = expedientes.resolver_fuente_modificacion(carpeta, relativa)
            if resuelta:
                return resuelta
    ruta = expedientes.resolver_fuente_modificacion(carpeta, nombre)
    if not ruta:
        raise HTTPException(
            status_code=404,
            detail="No se encontró ese archivo en la modificación.",
        )
    return ruta


def _registrar_items_cargados(
    clave: str,
    items: tuple[ItemModificacion, ...],
    tipo_crudo: str,
    archivos: Sequence[tuple[str, bytes, int]],
    avisos: Sequence[tuple[str, str]],
) -> dict[str, Any]:
    """Deja en la bitácora los materiales extraídos, sus archivos y sus advertencias."""
    with CANDADO_ANALISIS:
        guardado = _buscar(clave)
        ahora = _ahora_utc()
        detalle = replace(
            guardado.informe.detalle_modificacion,
            activa=True,
            tipo=_tipo_modificacion(tipo_crudo),
            items=items,
        )
        expediente = _expediente_enriquecido_desde_informe(
            guardado.expediente, guardado.informe
        )
        diagnostico = analizar_viabilidad_modificacion(
            expediente,
            guardado.informe,
            detalle,
            CONFIGURACION.umbrales().tope_adiciones_porcentaje,
        )
        fuentes = tuple(
            _guardar_soporte_modificacion(
                guardado,
                nombre,
                contenido,
                _tipo_fuente_solicitud(nombre),
                ahora,
                items_aportados=materiales,
            )
            for nombre, contenido, materiales in archivos
        )
        advertencias = _advertencias_de_la_modificacion(
            guardado, expediente, guardado.informe, detalle, diagnostico, ahora, avisos
        )
        guardado.bitacora = registrar(
            guardado.bitacora,
            AccionBitacora.ITEMS_CARGADOS,
            ahora,
            resumen=(
                f"Se integraron {len(items)} materiales desde {len(fuentes)} "
                + ("archivo" if len(fuentes) == 1 else "archivos")
                + "."
            ),
            tipo=detalle.tipo,
            estado_tramite=detalle.estado_tramite,
            valor_modificacion=diagnostico.valor_modificacion,
            items=items,
            advertencias=advertencias,
            fuentes=fuentes,
        )
        aviso = _persistir(guardado)
        return {
            **_respuesta_bitacora(guardado),
            "version": int(guardado.version or 1),
            "aviso_persistencia": aviso,
            "archivos_guardados": [
                os.path.basename(f.ruta_relativa) if f.ruta_relativa else ""
                for f in fuentes
            ],
        }


def _diagnostico_items_modificacion(
    items: tuple,
    tipo_crudo: str,
    analisis_id: str,
) -> tuple[dict[str, Any], tuple[ItemModificacion, ...]]:
    """Consolida los ítems, los diagnostica y devuelve también la versión tipada.

    La versión tipada la necesita la bitácora: volver a construirla desde el diccionario de
    la respuesta sería recorrer dos veces el mismo dato.
    """
    guardado = _buscar(analisis_id) if analisis_id else None
    expediente = guardado.expediente if guardado is not None else Expediente()
    informe = guardado.informe if guardado is not None else InformeSupervision()
    consolidados = consolidar_solicitudes_items(items, expediente)
    detalle_temp = DetalleJustificacionModificacion(
        activa=True,
        tipo=_tipo_modificacion(tipo_crudo),
        items=consolidados,
    )
    diagnostico = analizar_viabilidad_modificacion(
        expediente,
        informe,
        detalle_temp,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    return (
        {"items": a_dict(consolidados), "diagnostico": a_dict(diagnostico)},
        consolidados,
    )


# Rutas /api/modificaciones/* y /api/analisis/{clave}/modificacion/* enrutadas desde
# app/servicios/rutas_modificaciones.py y app/servicios/rutas_modificaciones_archivos.py.


# --------------------------------------------------------------------------------------
# Copias de seguridad y restauración (enrutadas desde app/servicios/rutas_respaldos.py)
# --------------------------------------------------------------------------------------


def _usuario_actual_id() -> str:
    usuario = _USUARIO_ACTUAL.get()
    return usuario.identificador if usuario is not None else ""


def _registrar_evento_auditoria(
    *,
    usuario_id: str,
    accion: str,
    recurso_tipo: str = "",
    recurso_id: str = "",
    propietario_id: str = "",
    detalle: str = "",
) -> None:
    repositorio, _ = _repositorio()
    evento = EventoAuditoria(
        identificador=str(uuid.uuid4()),
        usuario_id=usuario_id,
        accion=accion,
        recurso_tipo=recurso_tipo,
        recurso_id=recurso_id,
        propietario_id=propietario_id,
        detalle=detalle,
        creado=datetime.now(timezone.utc),
    )
    try:
        repositorio.registrar_auditoria(evento)
    except Exception:
        _MEMORIA.registrar_auditoria(evento)


def _verificar_acceso_analisis(guardado: AnalisisGuardado) -> None:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is None:
        return
    if guardado.usuario_id == usuario.identificador:
        return
    repositorio, _ = _repositorio()
    if hasattr(repositorio, "usuario_tiene_acceso"):
        try:
            if repositorio.usuario_tiene_acceso(guardado.identificador, usuario.identificador):
                return
        except RepositorioNoDisponible:
            pass
    if _MEMORIA.usuario_tiene_acceso(guardado.identificador, usuario.identificador):
        return
    if usuario.rol == "coordinacion":
        _registrar_evento_auditoria(
            usuario_id=usuario.identificador,
            accion="consultar_analisis_ajeno",
            recurso_tipo="analisis",
            recurso_id=guardado.identificador,
            propietario_id=guardado.usuario_id,
            detalle=f"Acceso de coordinación al proceso {guardado.numero_proceso or guardado.identificador}.",
        )
        return
    raise HTTPException(
        status_code=403,
        detail="No tiene permiso para acceder a este contrato.",
    )


def _verificar_propietario_o_coordinacion(guardado: AnalisisGuardado) -> None:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is None:
        return
    if guardado.usuario_id == usuario.identificador or usuario.rol == "coordinacion":
        return
    raise HTTPException(
        status_code=403,
        detail="Solo el propietario del contrato o coordinación pueden realizar esta acción.",
    )


def _verificar_expediente(identificador: str) -> None:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is None:
        return
    carpeta = expedientes.resolver_identificador(identificador)
    repositorio, _ = _repositorio()
    guardado = None
    if hasattr(repositorio, "obtener_por_carpeta"):
        try:
            guardado = repositorio.obtener_por_carpeta(carpeta)
        except RepositorioNoDisponible:
            guardado = None
    if guardado is None:
        guardado = _MEMORIA.obtener_por_carpeta(carpeta)
    if guardado is not None:
        _verificar_acceso_analisis(guardado)


def _serializar_usuario(usuario: Usuario) -> dict[str, Any]:
    return {
        "identificador": usuario.identificador,
        "correo": usuario.correo,
        "nombre": usuario.nombre,
        "rol": usuario.rol,
        "origen": usuario.origen,
        "acepto_datos": usuario.acepto_datos_en is not None,
        "acepto_datos_en": usuario.acepto_datos_en.isoformat() if usuario.acepto_datos_en else None,
        "version_politica": usuario.version_politica,
    }


def _emitir_cookie_sesion(respuesta: JSONResponse | RedirectResponse, usuario: Usuario) -> None:
    token_sesion = _GESTOR_SESIONES.firmar(
        {"uid": usuario.identificador, "rol": usuario.rol, "origen": usuario.origen}
    )
    respuesta.set_cookie(
        key=COOKIE_SESION,
        value=token_sesion,
        httponly=True,
        samesite="lax",
        secure=CONFIGURACION.cookie_segura,
        max_age=CONFIGURACION.sesion_ttl_seg,
        path="/",
    )


def _validar_correo_basico(correo: str) -> str:
    limpio = str(correo or "").strip().lower()
    if not limpio or "@" not in limpio or "." not in limpio.split("@", 1)[-1]:
        raise HTTPException(
            status_code=400,
            detail="Ingrese un correo electrónico válido.",
        )
    return limpio


def _exigir_coordinacion() -> Usuario | None:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is None:
        if CONFIGURACION.auth_obligatoria:
            raise HTTPException(status_code=401, detail="Debe iniciar sesión para continuar.")
        return None
    if usuario.rol != "coordinacion":
        raise HTTPException(status_code=403, detail="Esta acción requiere rol de coordinación.")
    return usuario


PERFILES_DEV_LOCAL: tuple[dict[str, str], ...] = (
    {
        "clave": "supervisor_a",
        "nombre": "Supervisor A (Local)",
        "correo": "dev.supervisor.a@local.test",
        "rol": "supervisor",
        "etiqueta": "Supervisor A",
    },
    {
        "clave": "supervisor_b",
        "nombre": "Supervisor B (Local)",
        "correo": "dev.supervisor.b@local.test",
        "rol": "supervisor",
        "etiqueta": "Supervisor B",
    },
    {
        "clave": "coordinacion",
        "nombre": "Coordinación CGAO (Local)",
        "correo": "dev.coordinacion@local.test",
        "rol": "coordinacion",
        "etiqueta": "Coordinación",
    },
)


def _es_peticion_loopback(peticion: Request) -> bool:
    """Verifica que la petición llegue exclusivamente desde loopback sin reenvío externo."""
    reenviado = (peticion.headers.get("x-forwarded-for") or "").strip()
    if reenviado:
        primer_ip = reenviado.split(",", 1)[0].strip().lower()
        if primer_ip not in {"127.0.0.1", "::1", "localhost"}:
            return False
    cliente = peticion.client
    if cliente is not None and cliente.host:
        host = cliente.host.strip().lower()
        if host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            return False
    return True


def _url_callback_google(peticion: Request) -> str:
    if CONFIGURACION.google_redirect_uri:
        return CONFIGURACION.google_redirect_uri
    if CONFIGURACION.url_publica:
        return f"{CONFIGURACION.url_publica.rstrip('/')}/api/auth/google/callback"
    proto_proxy = (peticion.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    host_proxy = (
        (peticion.headers.get("x-forwarded-host") or "").split(",", 1)[0].strip()
        or (peticion.headers.get("host") or "").strip()
        or peticion.url.netloc
    )
    if proto_proxy in {"http", "https"} and host_proxy:
        return f"{proto_proxy}://{host_proxy}/api/auth/google/callback"
    return str(peticion.url_for("callback_google"))


# Rutas /api/auth/*, /api/auditoria y /api/usuarios/* enrutadas desde
# app/servicios/rutas_auth.py y app/servicios/rutas_usuarios.py.


def _buscar(clave: str) -> AnalisisGuardado:
    repositorio, _ = _repositorio()
    try:
        guardado = repositorio.obtener(clave)
    except RepositorioNoDisponible:
        guardado = None
    if guardado is None and repositorio is not _SQLITE and os.path.isfile(CONFIGURACION.ruta_sqlite):
        try:
            guardado = _SQLITE.obtener(clave)
        except RepositorioNoDisponible:
            guardado = None
    if guardado is None:
        guardado = _MEMORIA.obtener(clave)
    if guardado is None:
        raise HTTPException(status_code=404, detail="No existe ese análisis.")
    _verificar_acceso_analisis(guardado)
    return guardado


def _base_url_publica(peticion: Request) -> str:
    if CONFIGURACION.url_publica:
        return CONFIGURACION.url_publica.rstrip("/")
    return str(peticion.base_url).rstrip("/")


def _url_es_local(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _datos_contrato_entrega(guardado: AnalisisGuardado) -> dict[str, str]:
    contrato = (
        guardado.informe.numero_contrato.valor.strip()
        or guardado.expediente.numero_contrato.strip()
        or guardado.numero_proceso
    )
    contratista = (
        guardado.informe.contratista.valor.strip()
        or guardado.expediente.adjudicatario.strip()
    )
    return {
        "contrato": contrato,
        "numero_proceso": guardado.numero_proceso,
        "objeto": guardado.objeto,
        "contratista": contratista,
    }


def _serializar_entrega_privada(
    guardado: AnalisisGuardado, peticion: Request, aviso: str = ""
) -> dict[str, Any]:
    base_url = _base_url_publica(peticion)
    token = guardado.verificacion_entrega.token_publico.strip()
    url_publica = f"{base_url}/verificar/{token}" if token else ""
    activa = recibida_en_curso(guardado.verificacion_entrega)
    activo_enlace = guardado.verificacion_entrega.enlace_publico_activo and bool(token)
    return {
        "analisis": guardado.identificador,
        "version": int(guardado.version or 1),
        "aviso_persistencia": aviso,
        **_datos_contrato_entrega(guardado),
        "verificacion": a_dict(guardado.verificacion_entrega),
        "resumen": resumen_entrega(guardado.verificacion_entrega),
        "avisos_adiciones": list(
            avisos_de_adiciones(guardado.expediente, guardado.informe, guardado.bitacora)
        ),
        "recibida_activa_id": activa.identificador if activa is not None else "",
        "url_publica": url_publica,
        "url_qr": (
            f"/api/analisis/{quote(guardado.identificador)}/entrega/qr.svg?t={quote(token[:8])}"
            if activo_enlace
            else ""
        ),
        "url_reporte": f"/api/analisis/{quote(guardado.identificador)}/entrega/reporte",
        "es_local": _url_es_local(base_url),
    }


def _serializar_entrega_publica(guardado: AnalisisGuardado) -> dict[str, Any]:
    verif = a_dict(guardado.verificacion_entrega)
    token = str(verif.pop("token_publico", "") or "").strip()
    activa = recibida_en_curso(guardado.verificacion_entrega)
    return {
        **_datos_contrato_entrega(guardado),
        "verificacion": verif,
        "resumen": resumen_entrega(guardado.verificacion_entrega),
        "recibida_activa_id": activa.identificador if activa is not None else "",
        "url_reporte": f"/verificar/{quote(token)}/reporte" if token else "",
    }


def _buscar_por_token_entrega(token: str) -> AnalisisGuardado:
    limpio = token.strip()
    if not limpio:
        raise HTTPException(
            status_code=404,
            detail="Este enlace público no existe o fue desactivado por el supervisor.",
        )
    repositorio, _ = _repositorio()
    guardado: AnalisisGuardado | None = None
    try:
        if hasattr(repositorio, "obtener_por_token_entrega"):
            guardado = repositorio.obtener_por_token_entrega(limpio)
    except RepositorioNoDisponible:
        guardado = None
    if guardado is None and repositorio is not _SQLITE and os.path.isfile(CONFIGURACION.ruta_sqlite):
        try:
            guardado = _SQLITE.obtener_por_token_entrega(limpio)
        except RepositorioNoDisponible:
            guardado = None
    if guardado is None:
        guardado = _MEMORIA.obtener_por_token_entrega(limpio)
    if (
        guardado is None
        or not guardado.verificacion_entrega.enlace_publico_activo
        or not secrets.compare_digest(guardado.verificacion_entrega.token_publico, limpio)
    ):
        raise HTTPException(
            status_code=404,
            detail="Este enlace público no existe o fue desactivado por el supervisor.",
        )
    return guardado


def _sincronizar_entrega_de(guardado: AnalisisGuardado) -> VerificacionEntrega:
    """Calcula la lista de entrega vigente del contrato con sus adiciones."""
    return sincronizar_elementos_desde_expediente(
        guardado.verificacion_entrega,
        guardado.expediente,
        guardado.informe,
        bitacora=guardado.bitacora,
        ahora=datetime.now(timezone.utc),
    )


def _asegurar_entrega_al_dia(guardado: AnalisisGuardado) -> tuple[AnalisisGuardado, str]:
    """Deja la lista de entrega al día con el contrato y con todas sus adiciones.

    Se recalcula en cada consulta, no solo cuando la lista está vacía: una adición aplicada
    después de abrir la entrega tiene que aparecer sin que nadie pulse «Sincronizar». El
    cálculo es idempotente y conserva chulos, notas y fotos, así que solo se persiste cuando
    el resultado cambia. Una recepción ya cerrada no se toca: cambiar las cantidades
    reabriría pendientes de un acta firmada.
    """
    verificacion = guardado.verificacion_entrega
    sin_alcance = (
        not verificacion.elementos
        and not guardado.expediente.items
        and not lotes_de_adicion(guardado.informe, guardado.bitacora)
    )
    if sin_alcance:
        return guardado, ""
    if verificacion.cerrada:
        propuesta = _sincronizar_entrega_de(guardado)
        if propuesta.elementos != verificacion.elementos:
            return guardado, (
                "La recepción está cerrada y el contrato tiene adiciones sin incorporar. "
                "Reabre la recepción para actualizar la lista de entrega."
            )
        return guardado, ""
    propuesta = _sincronizar_entrega_de(guardado)
    sin_cambios = (
        propuesta.elementos == verificacion.elementos
        and propuesta.recibidas == verificacion.recibidas
    )
    if sin_cambios:
        return guardado, ""
    guardado.verificacion_entrega = propuesta
    aviso = _persistir(guardado)
    return guardado, aviso


def _nombre_supervisor_defecto(guardado: AnalisisGuardado) -> str:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is not None and (usuario.nombre or usuario.correo):
        return usuario.nombre or usuario.correo
    return guardado.expediente.supervisor.strip() or "Supervisor"


# Rutas de entrega (privadas, recibidas y públicas) enrutadas desde
# app/servicios/rutas_entregas*.py.


from app.servicios.rutas_autorizacion_pago import crear_router_autorizacion_pago
from app.servicios.rutas_documentos_generables import crear_router_documentos_generables
from app.servicios.rutas_pagos import crear_router_pagos, instructivos_disponibles
from app.servicios.rutas_prefactura import crear_router_prefactura


def _obtener_perfil_supervisor_actual():
    usuario_id = _usuario_actual_id() or "__local__"
    repo, _ = _repositorio()
    try:
        return repo.obtener_perfil_supervisor(usuario_id)
    except RepositorioNoDisponible:
        return _MEMORIA.obtener_perfil_supervisor(usuario_id)


def _guardar_perfil_supervisor_actual(perfil):
    usuario_id = _usuario_actual_id() or "__local__"
    repo, _ = _repositorio()
    try:
        return repo.guardar_perfil_supervisor(usuario_id, perfil)
    except RepositorioNoDisponible:
        return _MEMORIA.guardar_perfil_supervisor(usuario_id, perfil)


aplicacion.include_router(
    crear_router_expedientes(
        obtener_expedientes=lambda: expedientes,
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        obtener_servicio=lambda: _servicio(),
        verificar_expediente=lambda *a, **kw: _verificar_expediente(*a, **kw),
        verificar_acceso_analisis=lambda *a, **kw: _verificar_acceso_analisis(*a, **kw),
        procesar_carga_expediente=lambda *a, **kw: _procesar_carga_expediente(*a, **kw),
        procesar_documentos_adicionales=lambda *a, **kw: _procesar_documentos_adicionales(*a, **kw),
        fuente_secop_abierto=lambda: _fuente_secop_abierto(),
        resumen_clasificados=_resumen_clasificados,
        documentos_visuales=_documentos_visuales,
        guardar_inventario=_guardar_inventario,
        registrar_borrador_expediente=_registrar_borrador_expediente,
        resolver_archivo_expediente=_resolver_archivo_expediente,
        media_type_archivo=_media_type_archivo,
        cabeceras_archivo_original=_CABECERAS_ARCHIVO_ORIGINAL,
        tipo_para_vista_previa=_tipo_para_vista_previa,
        permisos_lectura_pesada=_PERMISOS_LECTURA_PESADA,
        conservar_seccion_siete=_conservar_seccion_siete,
        consultas_a_texto=_consultas_a_texto,
        sincronizar_respaldos=_sincronizar_respaldos,
        toca_instantanea_automatica=_toca_instantanea_automatica,
        usuario_actual_id=_usuario_actual_id,
        aviso_proceso_duplicado=_aviso_proceso_duplicado,
        contratos_que_pueden_recibir=lambda: _contratos_que_pueden_recibir(_usuario_actual_id()),
        documentos_guardados=_documentos_guardados,
        integrar_borrador=_integrar_borrador_en_su_contrato,
        calcular_cobertura=_cobertura,
        respuesta_bitacora=_respuesta_bitacora,
    )
)
aplicacion.include_router(
    crear_router_analisis(
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        obtener_expedientes=lambda: expedientes,
        obtener_usuario_actual=lambda: _USUARIO_ACTUAL.get(),
        obtener_servicio=lambda: _servicio(),
        obtener_configuracion=lambda: CONFIGURACION,
        buscar_analisis=lambda *a, **kw: _buscar(*a, **kw),
        documentos_guardados=lambda *a, **kw: _documentos_guardados(*a, **kw),
        resumen_desde_lo_guardado=lambda *a, **kw: _resumen_desde_lo_guardado(*a, **kw),
        filtrar_visuales=lambda *a, **kw: _filtrar_visuales(*a, **kw),
        resumen_clasificados=lambda *a, **kw: _resumen_clasificados(*a, **kw),
        documentos_visuales=lambda *a, **kw: _documentos_visuales(*a, **kw),
        carpetas_conocidas_repositorio=lambda *a, **kw: _carpetas_conocidas_repositorio(*a, **kw),
        fuentes_de_documentos=lambda *a, **kw: _fuentes_de_documentos(*a, **kw),
        guardar_inventario=lambda *a, **kw: _guardar_inventario(*a, **kw),
        conservar_seccion_siete=lambda *a, **kw: _conservar_seccion_siete(*a, **kw),
        consultas_a_texto=lambda *a, **kw: _consultas_a_texto(*a, **kw),
        expediente_enriquecido_desde_informe=lambda *a, **kw: _expediente_enriquecido_desde_informe(*a, **kw),
        advertencias_de_la_modificacion=lambda *a, **kw: _advertencias_de_la_modificacion(*a, **kw),
        contexto_guardado=lambda *a, **kw: _contexto_guardado(*a, **kw),
        ahora_utc=lambda: _ahora_utc(),
        persistir=lambda *a, **kw: _persistir(*a, **kw),
        sincronizar_respaldos=lambda *a, **kw: _sincronizar_respaldos(*a, **kw),
        toca_instantanea_automatica=lambda: _toca_instantanea_automatica(),
        calcular_cobertura=lambda *a, **kw: _cobertura(*a, **kw),
        fuentes_guardadas=lambda *a, **kw: _fuentes_guardadas(*a, **kw),
        consultas_guardadas=lambda *a, **kw: _consultas_guardadas(*a, **kw),
        respuesta_bitacora=lambda *a, **kw: _respuesta_bitacora(*a, **kw),
        clasificar_docs=lambda *a, **kw: clasificar_documentos(*a, **kw),
    )
)
aplicacion.include_router(
    crear_router_informes(
        buscar_analisis=lambda *a, **kw: _buscar(*a, **kw),
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        obtener_expedientes=lambda: expedientes,
        obtener_configuracion=lambda: CONFIGURACION,
        sincronizar_polizas_si_faltantes=_sincronizar_polizas_si_faltantes,
        expediente_enriquecido_desde_informe=_expediente_enriquecido_desde_informe,
        contexto_guardado=_contexto_guardado,
        persistir=_persistir,
        sincronizar_respaldos=_sincronizar_respaldos,
        calcular_cobertura=_cobertura,
        fuentes_guardadas=_fuentes_guardadas,
        consultas_guardadas=_consultas_guardadas,
        carpetas_conocidas_repositorio=_carpetas_conocidas_repositorio,
        verificar_propietario_o_coordinacion=_verificar_propietario_o_coordinacion,
    )
)
aplicacion.include_router(
    crear_router_colaboracion(
        obtener_repositorio=lambda: _repositorio(),
        obtener_usuario_actual=lambda: _USUARIO_ACTUAL.get(),
        buscar_analisis=_buscar,
        verificar_propietario_o_coordinacion=_verificar_propietario_o_coordinacion,
        registrar_auditoria=_registrar_evento_auditoria,
    )
)
aplicacion.include_router(
    crear_router_entregas(
        candado_entregas=CANDADO_ANALISIS,
        buscar_analisis=_buscar,
        asegurar_entrega_al_dia=_asegurar_entrega_al_dia,
        sincronizar_entrega_de=_sincronizar_entrega_de,
        obtener_expedientes=lambda: expedientes,
        carpeta_del_analisis=_carpeta_del_analisis,
        nombre_supervisor_defecto=_nombre_supervisor_defecto,
        usuario_actual_id=_usuario_actual_id,
        registrar_evento_auditoria=_registrar_evento_auditoria,
        persistir=_persistir,
        serializar_entrega_privada=_serializar_entrega_privada,
        media_type_archivo=_media_type_archivo,
        cabeceras_archivo_original=_CABECERAS_ARCHIVO_ORIGINAL,
        base_url_publica=_base_url_publica,
        ahora_utc=_ahora_utc,
        version_de_recursos=version_de_recursos,
        obtener_configuracion=lambda: CONFIGURACION,
    )
)
aplicacion.include_router(
    crear_router_entregas_recibidas(
        candado_entregas=CANDADO_ANALISIS,
        buscar_analisis=_buscar,
        obtener_expedientes=lambda: expedientes,
        carpeta_del_analisis=_carpeta_del_analisis,
        nombre_supervisor_defecto=_nombre_supervisor_defecto,
        persistir=_persistir,
        serializar_entrega_privada=_serializar_entrega_privada,
    )
)
aplicacion.include_router(
    crear_router_entregas_publicas(
        candado_entregas=CANDADO_ANALISIS,
        buscar_por_token_entrega=_buscar_por_token_entrega,
        asegurar_entrega_al_dia=_asegurar_entrega_al_dia,
        obtener_expedientes=lambda: expedientes,
        carpeta_del_analisis=_carpeta_del_analisis,
        persistir=_persistir,
        serializar_entrega_publica=_serializar_entrega_publica,
        renderizar_pagina=_pagina,
        media_type_archivo=_media_type_archivo,
        cabeceras_archivo_original=_CABECERAS_ARCHIVO_ORIGINAL,
        ahora_utc=_ahora_utc,
        version_de_recursos=version_de_recursos,
        obtener_configuracion=lambda: CONFIGURACION,
    )
)
aplicacion.include_router(
    crear_router_garantias(
        buscar_analisis=lambda *a, **kw: _buscar(*a, **kw),
        resolver_garantia_edicion=lambda *a, **kw: _resolver_garantia_edicion(*a, **kw),
        fuente_secop_abierto=lambda: _fuente_secop_abierto(),
        expediente_enriquecido_desde_informe=lambda *a, **kw: _expediente_enriquecido_desde_informe(*a, **kw),
        contexto_guardado=lambda *a, **kw: _contexto_guardado(*a, **kw),
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        sincronizar_respaldos=_sincronizar_respaldos,
        calcular_cobertura=_cobertura,
        archivos_poliza_del_analisis=_archivos_poliza_del_analisis,
        extraer_candidata_poliza=_extraer_candidata_poliza,
        respuesta_garantia_actualizada=_respuesta_garantia_actualizada,
        nombre_seguro=nombre_seguro,
    )
)
aplicacion.include_router(
    crear_router_modificaciones(
        buscar_analisis=_buscar,
        obtener_configuracion=lambda: CONFIGURACION,
        diagnostico_items_modificacion=_diagnostico_items_modificacion,
        registrar_items_cargados=_registrar_items_cargados,
        expediente_enriquecido_desde_informe=_expediente_enriquecido_desde_informe,
        advertencias_de_la_modificacion=_advertencias_de_la_modificacion,
        contexto_guardado=_contexto_guardado,
        ahora_utc=_ahora_utc,
        candado_entregas=CANDADO_ANALISIS,
        sincronizar_entrega_de=_sincronizar_entrega_de,
        persistir=_persistir,
        calcular_cobertura=_cobertura,
        respuesta_bitacora=_respuesta_bitacora,
    )
)
aplicacion.include_router(
    crear_router_modificaciones_archivos(
        buscar_analisis=_buscar,
        obtener_configuracion=lambda: CONFIGURACION,
        obtener_expedientes=lambda: expedientes,
        carpeta_del_analisis=_carpeta_del_analisis,
        guardar_soporte_modificacion=_guardar_soporte_modificacion,
        clasificar_soporte_modificacion=_clasificar_soporte_modificacion,
        fusionar_facturas=_fusionar_facturas,
        expediente_enriquecido_desde_informe=_expediente_enriquecido_desde_informe,
        advertencias_de_la_modificacion=_advertencias_de_la_modificacion,
        contexto_guardado=_contexto_guardado,
        ahora_utc=_ahora_utc,
        persistir=_persistir,
        respuesta_bitacora=_respuesta_bitacora,
        resolver_archivo_modificacion=_resolver_archivo_modificacion,
        media_type_archivo=_media_type_archivo,
        cabeceras_archivo_original=_CABECERAS_ARCHIVO_ORIGINAL,
        tipo_para_vista_previa=_tipo_para_vista_previa,
        permisos_lectura_pesada=_PERMISOS_LECTURA_PESADA,
    )
)
aplicacion.include_router(
    crear_router_respaldos(
        obtener_repositorio=lambda: _repositorio(),
        obtener_respaldos=lambda: respaldos,
        obtener_expedientes=lambda: expedientes,
        obtener_configuracion=lambda: CONFIGURACION,
        buscar_analisis=_buscar,
        sincronizar_respaldos=_sincronizar_respaldos,
    )
)
aplicacion.include_router(
    crear_router_auth(
        obtener_usuario_actual=lambda: _USUARIO_ACTUAL.get(),
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        obtener_configuracion=lambda: CONFIGURACION,
        obtener_gestor_sesiones=lambda: _GESTOR_SESIONES,
        obtener_proveedor_oauth=lambda: _PROVEEDOR_OAUTH,
        es_peticion_loopback=_es_peticion_loopback,
        serializar_usuario=_serializar_usuario,
        emitir_cookie_sesion=_emitir_cookie_sesion,
        validar_correo_basico=_validar_correo_basico,
        registrar_evento_auditoria=_registrar_evento_auditoria,
        url_callback_google=_url_callback_google,
        perfiles_dev_local=PERFILES_DEV_LOCAL,
        cookie_sesion=COOKIE_SESION,
        cookie_oauth_estado=COOKIE_OAUTH_ESTADO,
    )
)
aplicacion.include_router(
    crear_router_usuarios(
        exigir_coordinacion=lambda: _exigir_coordinacion(),
        obtener_repositorio=lambda: _repositorio(),
        obtener_memoria=lambda: _MEMORIA,
        serializar_usuario=_serializar_usuario,
        validar_correo_basico=_validar_correo_basico,
        registrar_evento_auditoria=_registrar_evento_auditoria,
    )
)
aplicacion.include_router(
    crear_router_pagos(
        buscar=_buscar,
        persistir=_persistir,
        nombre_seguro=nombre_seguro,
        obtener_perfil=_obtener_perfil_supervisor_actual,
        guardar_perfil=_guardar_perfil_supervisor_actual,
    )
)
aplicacion.include_router(
    crear_router_autorizacion_pago(
        buscar=_buscar,
        persistir=_persistir,
        obtener_expedientes=lambda: expedientes,
        obtener_perfil=_obtener_perfil_supervisor_actual,
    )
)
aplicacion.include_router(
    crear_router_prefactura(
        buscar=_buscar,
        persistir=_persistir,
        nombre_seguro=nombre_seguro,
        obtener_perfil=_obtener_perfil_supervisor_actual,
    )
)
aplicacion.include_router(
    crear_router_documentos_generables(
        buscar=_buscar,
        obtener_expedientes=lambda: expedientes,
        obtener_configuracion=lambda: CONFIGURACION,
        expediente_enriquecido_desde_informe=_expediente_enriquecido_desde_informe,
    )
)


def ejecutar() -> None:  # pragma: no cover - punto de entrada
    import uvicorn

    uvicorn.run(
        "app.main:aplicacion",
        host=CONFIGURACION.host,
        port=CONFIGURACION.puerto,
        reload=False,
    )


if __name__ == "__main__":  # pragma: no cover
    ejecutar()
