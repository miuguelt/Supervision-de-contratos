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
from app.dominio.tramite_modificacion import preparar_tramite
from app.dominio.reglas.catalogo import CATALOGO, evaluar, resumen, resumen_por_perspectiva
from app.dominio.reglas.base import ContextoAnalisis
from app.puertos.repositorio import AnalisisGuardado, RepositorioNoDisponible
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
    clasificar_documentos,
    nombre_carpeta_proyecto,
    nombre_seguro,
    rutas_admitidas,
)
from app.servicios.inventario_documentos import (
    eliminar_inventario,
    escribir_inventario,
    leer_inventario,
    resumen_con_inventario,
)
from app.servicios.respaldos import ServicioRespaldos, sha256_bytes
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
        return repositorio.obtener_usuario(usuario_id)
    except Exception:
        return _MEMORIA.obtener_usuario(usuario_id)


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
    except Exception:  # pragma: no cover - no debe bloquear respuestas si falla un disco externo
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
            pass

    try:
        existentes = repositorio.listar(limite=500)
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

    if importados or (existentes and not respaldos.estado().get("disponible")):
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
    hay_ejemplo = os.path.isdir(origen)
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
    return _pagina("index.html")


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
    expediente: Expediente, informe: InformeSupervision, hallazgos: tuple = ()
) -> dict[str, Any]:
    """Estado de cada fuente y, por cada campo pendiente, dónde conseguir el dato."""
    estados = cobertura(expediente, informe)
    pendientes = {}
    for rotulo in informe.pendientes():
        fuente = fuente_de_campo(rotulo)
        pendientes[rotulo] = _fuente_a_dict(fuente) if fuente else None
    plan = plan_de_accion(hallazgos, estados, expediente, informe)
    return {
        "plan_accion": {
            "listo_para_firmar": plan.listo_para_firmar,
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
                    "por_verificar": rec.por_verificar,
                    "acciones_adicionales": list(rec.acciones_adicionales),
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


def _procesar_carga_expediente(pares: list[tuple[str, bytes]]) -> dict[str, Any]:
    """Guarda, descomprime, clasifica y registra en disco un expediente nuevo."""
    identificador = expedientes.crear()
    guardados: list[str] = []
    try:
        for nombre, contenido in pares:
            guardados.extend(expedientes.guardar_carga(identificador, nombre, contenido))
    except ValueError as error:
        expedientes.eliminar(identificador)
        raise HTTPException(status_code=400, detail=str(error)) from error

    if not guardados:
        expedientes.eliminar(identificador)
        raise HTTPException(
            status_code=400,
            detail=(
                "Ninguno de los archivos recibidos tiene un formato admitido "
                "(PDF, Word, Excel, XML, imágenes, ZIP o RAR)."
            ),
        )

    clasificados = clasificar_documentos(expedientes.archivos(identificador))
    _guardar_inventario(identificador, clasificados)
    borrador_id = _registrar_borrador_expediente(identificador, clasificados=clasificados)
    return {
        "expediente": identificador,
        "analisis": borrador_id,
        "documentos": _resumen_clasificados(clasificados),
    }


def _procesar_documentos_adicionales(
    identificador: str, pares: list[tuple[str, bytes]]
) -> dict[str, Any]:
    """Agrega documentos adicionales a un expediente existente y recalcula su inventario."""
    try:
        agregados = expedientes.agregar_archivos(identificador, pares)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not agregados:
        raise HTTPException(
            status_code=400,
            detail=(
                "Ninguno de los archivos recibidos tiene un formato admitido "
                "(PDF, Word, Excel, XML, imágenes, ZIP o RAR)."
            ),
        )
    carpeta_real = expedientes.resolver_identificador(identificador)
    clasificados = clasificar_documentos(expedientes.archivos(carpeta_real))
    _guardar_inventario(carpeta_real, clasificados)
    _registrar_borrador_expediente(carpeta_real, clasificados=clasificados)
    return {
        "expediente": carpeta_real,
        "agregados": len(agregados),
        "documentos": _resumen_clasificados(clasificados),
    }


@aplicacion.post("/api/expedientes")
async def cargar_expediente(archivos: list[UploadFile]) -> dict[str, Any]:
    """Recibe los documentos del expediente (incluyendo .xml, .zip y .rar) y los clasifica."""
    pares: list[tuple[str, bytes]] = []
    for archivo in archivos:
        contenido = await archivo.read()
        if contenido:
            pares.append((archivo.filename or "documento", contenido))
    if not pares:
        raise HTTPException(status_code=400, detail="Los archivos recibidos están vacíos.")
    return await asyncio.to_thread(_procesar_carga_expediente, pares)


@aplicacion.post("/api/expedientes/{identificador}/documentos")
async def agregar_documentos_expediente(
    identificador: str, archivos: list[UploadFile]
) -> dict[str, Any]:
    """Agrega documentos adicionales (.pdf, .docx, .xlsx, .xml, .zip o .rar) a un expediente."""
    _verificar_expediente(identificador)
    if not expedientes.existe(identificador):
        raise HTTPException(status_code=404, detail="No existe ese expediente.")
    pares: list[tuple[str, bytes]] = []
    for archivo in archivos:
        contenido = await archivo.read()
        if contenido:
            pares.append((archivo.filename or "documento", contenido))
    if not pares:
        raise HTTPException(
            status_code=400,
            detail="No se recibieron documentos admitidos o están vacíos.",
        )
    return await asyncio.to_thread(_procesar_documentos_adicionales, identificador, pares)


@aplicacion.post("/api/secop/consultar")
def consultar_secop(cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
    """Consulta en línea los Datos Abiertos del SECOP II para un contrato o proceso."""
    datos_peticion = cuerpo or {}
    id_contrato = str(datos_peticion.get("id_contrato") or "").strip()
    numero_proceso = str(datos_peticion.get("numero_proceso") or "").strip()
    if not id_contrato and not numero_proceso:
        raise HTTPException(
            status_code=400,
            detail="Indica el identificador del contrato o el número del proceso.",
        )
    fuente = _fuente_secop_abierto()
    if fuente is None:
        raise HTTPException(
            status_code=503,
            detail="La consulta al SECOP II está deshabilitada en la configuración.",
        )
    try:
        nit_peticion = str(datos_peticion.get("nit_contratista") or "").strip()
        argumentos: dict[str, str] = {
            "id_contrato": id_contrato,
            "numero_proceso": numero_proceso,
        }
        if nit_peticion:
            argumentos["nit_contratista"] = nit_peticion
        resultado = fuente.consultar(**argumentos)
    except FuenteNoDisponible as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {"secop": a_dict(resultado)}


def _firma_nombres_y_tamanos(rutas: tuple[str, ...]) -> tuple[tuple[str, int], ...]:
    """Firma ligera por nombre seguro y tamaño de archivo para reconocer copias intactas del ejemplo."""
    firma: list[tuple[str, int]] = []
    for ruta in rutas:
        try:
            tamano = os.path.getsize(ruta)
        except OSError:
            tamano = -1
        firma.append((nombre_seguro(os.path.basename(ruta)), tamano))
    return tuple(sorted(firma))


def _buscar_borrador_ejemplo_intacto(
    rutas_origen: tuple[str, ...],
) -> tuple[str, str, list[dict[str, Any]]] | None:
    """Devuelve ``(carpeta, analisis_id, documentos)`` si ya existe un borrador intacto del ejemplo."""
    repositorio, _ = _repositorio()
    try:
        filas = repositorio.listar(limite=100)
    except RepositorioNoDisponible:
        return None
    firma_origen = _firma_nombres_y_tamanos(rutas_origen)
    for fila in filas:
        if fila.estado != "cargado" or not fila.carpeta or not expedientes.existe(fila.carpeta):
            continue
        guardado = repositorio.obtener(fila.identificador)
        if guardado is None or guardado.metadatos.get("origen") != "ejemplo":
            continue
        rutas_actuales = expedientes.archivos(fila.carpeta)
        if _firma_nombres_y_tamanos(rutas_actuales) != firma_origen:
            continue
        documentos = resumen_con_inventario(
            expedientes.ruta(fila.carpeta),
            rutas_actuales,
            lambda r=rutas_actuales: _resumen_clasificados(clasificar_documentos(r)),
        )
        return fila.carpeta, guardado.identificador, documentos
    return None


@aplicacion.post("/api/expedientes/ejemplo")
def cargar_ejemplo() -> dict[str, Any]:
    """Carga el expediente de muestra que viene con el proyecto, en la carpeta ``doc``.

    Sirve para comprobar la instalación y para que el supervisor vea el resultado antes de
    subir un expediente propio. Si ya existe un borrador sin analizar idéntico, lo reutiliza
    para no duplicar copias en disco.
    """
    origen = os.path.abspath("doc")
    if not os.path.isdir(origen):
        raise HTTPException(
            status_code=404, detail="No se encontró la carpeta de ejemplo «doc»."
        )
    rutas_origen = rutas_admitidas(origen)
    if not rutas_origen:
        raise HTTPException(status_code=404, detail="La carpeta de ejemplo está vacía.")

    reutilizado = _buscar_borrador_ejemplo_intacto(rutas_origen)
    if reutilizado is not None:
        carpeta_existente, borrador_id, documentos = reutilizado
        return {
            "expediente": carpeta_existente,
            "analisis": borrador_id,
            "documentos": documentos,
            "reutilizado": True,
        }

    identificador = expedientes.crear()
    guardados = expedientes.copiar_carpeta(identificador, origen)
    if not guardados:  # pragma: no cover - verificado antes con rutas_admitidas
        expedientes.eliminar(identificador)
        raise HTTPException(status_code=404, detail="La carpeta de ejemplo está vacía.")
    clasificados = clasificar_documentos(guardados)
    _guardar_inventario(identificador, clasificados)
    borrador_id = _registrar_borrador_expediente(
        identificador,
        clasificados=clasificados,
        metadatos_extra={"origen": "ejemplo"},
    )
    return {
        "expediente": identificador,
        "analisis": borrador_id,
        "documentos": _resumen_clasificados(clasificados),
        "reutilizado": False,
    }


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


@aplicacion.get("/api/expedientes/{identificador}/archivos/{nombre}")
async def descargar_archivo_expediente(
    identificador: str, nombre: str, descargar: bool = False
) -> FileResponse:
    """Entrega un archivo original del expediente para verlo en línea o descargarlo.

    Declarado ``async`` a propósito, aunque no espere nada: solo resuelve una ruta y deja que
    ``FileResponse`` envíe el archivo por bloques. Siendo síncrono, FastAPI lo atendía en el
    grupo de hilos, el mismo donde se extrae texto y se hace reconocimiento óptico; cuando esos
    hilos estaban ocupados, descargar un PDF ya cargado esperaba su turno sin motivo.
    """
    ruta = _resolver_archivo_expediente(identificador, nombre)
    return FileResponse(
        ruta,
        media_type=_media_type_archivo(ruta),
        filename=os.path.basename(ruta),
        content_disposition_type="attachment" if descargar else "inline",
        headers=_CABECERAS_ARCHIVO_ORIGINAL,
    )


@aplicacion.get("/api/expedientes/{identificador}/archivos/{nombre}/pagina/{pagina}.png")
def renderizar_archivo_expediente(identificador: str, nombre: str, pagina: int) -> Response:
    """Renderiza como imagen PNG una página de un PDF o imagen del expediente."""
    ruta = _resolver_archivo_expediente(identificador, nombre)
    try:
        contenido = renderizar_pagina_imagen(ruta, pagina=pagina)
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return Response(
        content=contenido,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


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


@aplicacion.get("/api/expedientes/{identificador}/archivos/{nombre}/vista-previa")
def vista_previa_archivo_expediente(
    identificador: str, nombre: str, tipo: str = ""
) -> dict[str, Any]:
    """Entrega texto extraído, tablas, metadatos y procedencia de cualquier archivo del expediente."""
    ruta = _resolver_archivo_expediente(identificador, nombre)
    tipo_resuelto, codigo_formato = _tipo_para_vista_previa(ruta, tipo)
    try:
        with _PERMISOS_LECTURA_PESADA:
            return generar_vista_previa(
                ruta,
                tipo_documento=tipo_resuelto,
                codigo_formato=codigo_formato,
            )
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@aplicacion.delete("/api/expedientes/{identificador}/archivos/{nombre}")
def eliminar_archivo_expediente(identificador: str, nombre: str) -> dict[str, Any]:
    """Elimina un archivo puntual del expediente y devuelve la lista actualizada."""
    if not expedientes.existe(identificador):
        raise HTTPException(status_code=404, detail="No existe ese expediente.")
    if not expedientes.eliminar_archivo(identificador, nombre):
        raise HTTPException(status_code=404, detail="No se encontró ese archivo en el expediente.")
    carpeta_real = expedientes.resolver_identificador(identificador)
    rutas = expedientes.archivos(carpeta_real)
    clasificados = clasificar_documentos(rutas) if rutas else ()
    _guardar_inventario(carpeta_real, clasificados)
    _registrar_borrador_expediente(carpeta_real, clasificados=clasificados)
    return {
        "expediente": carpeta_real,
        "eliminado": True,
        "documentos": _resumen_clasificados(clasificados),
    }


@aplicacion.post("/api/expedientes/{identificador}/analizar")
def analizar(identificador: str, cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
    """Analiza el expediente y devuelve el informe precargado y los hallazgos."""
    _verificar_expediente(identificador)
    carpeta_actual = expedientes.resolver_identificador(identificador)
    rutas = expedientes.archivos(carpeta_actual)
    if not rutas:
        raise HTTPException(status_code=404, detail="El expediente no tiene documentos.")
    datos_cuerpo = cuerpo or {}
    tipos = datos_cuerpo.get("tipos") or {}
    analisis_id = str(datos_cuerpo.get("analisis_id") or "").strip()
    clasificados = clasificar_documentos(rutas, tipos)
    resultado = _servicio().analizar(clasificados, fecha_analisis=date.today())

    repositorio, aviso = _repositorio()
    previo: AnalisisGuardado | None = None
    if not analisis_id and hasattr(repositorio, "obtener_por_carpeta"):
        try:
            previo = repositorio.obtener_por_carpeta(carpeta_actual)
            if previo is not None:
                analisis_id = previo.identificador
        except RepositorioNoDisponible:
            pass
    elif analisis_id:
        try:
            previo = repositorio.obtener(analisis_id)
        except RepositorioNoDisponible:
            previo = None
    if previo is None and analisis_id:
        previo = _MEMORIA.obtener(analisis_id)

    carpeta_final = carpeta_actual
    if resultado.expediente.numero_proceso:
        carpeta_final = expedientes.organizar_carpeta(
            carpeta_actual, resultado.expediente.numero_proceso
        )
        if carpeta_final != carpeta_actual and hasattr(repositorio, "actualizar_carpeta"):
            try:
                repositorio.actualizar_carpeta(carpeta_actual, carpeta_final)
            except RepositorioNoDisponible:
                pass

    # Volver a analizar reconstruye el informe desde los documentos, pero la Sección 7 y su
    # bitácora son memoria del trámite: no salen del expediente y no se vuelven a derivar.
    informe_final = resultado.informe
    bitacora_previa = BitacoraModificaciones()
    if previo is not None:
        informe_final = _conservar_seccion_siete(previo.informe, resultado.informe)
        bitacora_previa = previo.bitacora

    guardado = AnalisisGuardado(
        identificador=analisis_id,
        numero_proceso=resultado.expediente.numero_proceso,
        objeto=resultado.expediente.objeto,
        creado=datetime.now(timezone.utc),
        actualizado=datetime.now(timezone.utc),
        expediente=resultado.expediente,
        informe=informe_final,
        hallazgos=resultado.hallazgos,
        sintesis=resultado.sintesis,
        metadatos={
            "carpeta": carpeta_final,
            "estado": "analizado",
            "fuentes_sin_respuesta": "|".join(resultado.fuentes_sin_respuesta),
            "consultas": _consultas_a_texto(resultado.consultas),
        },
        bitacora=bitacora_previa,
        usuario_id=(
            previo.usuario_id if previo is not None and previo.usuario_id else _usuario_actual_id()
        ),
    )
    try:
        clave = repositorio.guardar(guardado)
        _sincronizar_respaldos(
            repositorio, crear_instantanea_zip=_toca_instantanea_automatica()
        )
    except RepositorioNoDisponible as error:
        clave = _MEMORIA.guardar(guardado)
        aviso = str(error)

    return {
        "analisis": clave,
        "carpeta": carpeta_final,
        "documentos": _resumen_clasificados(clasificados),
        "documentos_visuales": _documentos_visuales(clasificados),
        "aviso_persistencia": aviso,
        "aviso_proceso_duplicado": _aviso_proceso_duplicado(
            clave, resultado.expediente.numero_proceso
        ),
        "asistente_disponible": resultado.asistente_disponible,
        "fuentes_sin_respuesta": list(resultado.fuentes_sin_respuesta),
        # El registro y las referencias viajan al cliente: el enlace y la fecha de cada
        # precio de referencia se quedaban en el servidor y no había cómo citarlos.
        "consultas": a_dict(resultado.consultas),
        "referencias": {
            str(numero): a_dict(valores)
            for numero, valores in resultado.referencias.items()
        },
        "expediente": a_dict(resultado.expediente),
        "modalidad_legible": nombre_modalidad(resultado.expediente.modalidad),
        "informe": a_dict(guardado.informe),
        "hallazgos": a_dict(resultado.hallazgos),
        "sintesis": resultado.sintesis,
        "conteo_severidad": resultado.conteo_por_severidad(),
        "conteo_perspectiva": resultado.conteo_por_perspectiva(),
        "pendientes": list(guardado.informe.pendientes()),
        "cobertura": _cobertura(resultado.expediente, guardado.informe, resultado.hallazgos),
        **_respuesta_bitacora(guardado),
    }


# --------------------------------------------------------------------------------------
# Análisis guardados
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


@aplicacion.get("/api/analisis")
def listar_analisis(limite: int = 500) -> dict[str, Any]:
    """Histórico de análisis y área de contratos guardados."""
    repositorio, aviso = _repositorio()
    limite_seguro = max(1, min(int(limite), 2000))
    usuario = _USUARIO_ACTUAL.get()
    filtro_usuario = (
        usuario.identificador if usuario is not None and usuario.rol != "coordinacion" else None
    )
    try:
        filas = repositorio.listar(limite=limite_seguro, usuario_id=filtro_usuario)
        total = (
            len(filas)
            if filtro_usuario is not None
            else (repositorio.contar() if hasattr(repositorio, "contar") else len(filas))
        )
    except RepositorioNoDisponible as error:
        return {
            "analisis": [],
            "total": 0,
            "tamano_total_bytes": 0,
            "carpetas_huerfanas": [],
            "aviso_persistencia": str(error),
        }

    # Cuando varios análisis comparten el número de proceso, la lista los muestra iguales y se
    # abre el equivocado. Para esas filas —y solo para esas, que es lo que acota el costo— se
    # calcula cuántos elementos crecieron por adición, para poder distinguirlas.
    repetidos = Counter(fila.numero_proceso or "" for fila in filas)
    procesos_ambiguos = {proceso for proceso, veces in repetidos.items() if proceso and veces > 1}

    analisis_dict: list[dict[str, Any]] = []
    tamano_contratos = 0
    for fila in filas:
        item = a_dict(fila)
        carpeta = fila.carpeta or ""
        if (fila.numero_proceso or "") in procesos_ambiguos:
            item["elementos_con_adicion"] = _conteo_adiciones_de(fila.identificador)
        disponible = bool(carpeta and expedientes.existe(carpeta))
        tamano = expedientes.tamano_carpeta(carpeta) if disponible else 0
        tamano_contratos += tamano
        item["carpeta_disponible"] = disponible
        item["tamano_bytes"] = tamano
        item["documentos_modificacion"] = (
            [
                {"nombre": os.path.basename(ruta)}
                for ruta in expedientes.fuentes_modificacion(carpeta)
            ]
            if disponible
            else []
        )
        analisis_dict.append(item)

    huerfanas: list[dict[str, Any]] = []
    if filtro_usuario is None:
        conocidas = _carpetas_conocidas_repositorio(repositorio, filas)
        huerfanas = list(expedientes.carpetas_huerfanas(conocidas))
    tamano_total = tamano_contratos + sum(int(h["bytes"]) for h in huerfanas)
    return {
        "analisis": analisis_dict,
        "total": total,
        "tamano_total_bytes": tamano_total,
        "carpetas_huerfanas": huerfanas,
        "aviso_persistencia": aviso,
    }


@aplicacion.get("/api/analisis/{clave}")
def obtener_analisis(clave: str) -> dict[str, Any]:
    """Devuelve un análisis guardado junto con el inventario de sus documentos."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    documentos, visuales, pendiente = _documentos_guardados(guardado, carpeta)
    return {
        "analisis": guardado.identificador,
        "carpeta": carpeta,
        "documentos": documentos,
        "documentos_visuales": visuales,
        "inventario_pendiente": pendiente,
        "expediente": a_dict(guardado.expediente),
        "modalidad_legible": nombre_modalidad(guardado.expediente.modalidad),
        "informe": a_dict(guardado.informe),
        "hallazgos": a_dict(guardado.hallazgos),
        "sintesis": guardado.sintesis,
        "conteo_severidad": resumen(guardado.hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(guardado.hallazgos),
        "pendientes": list(guardado.informe.pendientes()),
        "cobertura": _cobertura(guardado.expediente, guardado.informe, guardado.hallazgos),
        # Al reabrir un análisis guardado hay que ver las mismas advertencias que al
        # generarlo: qué fuente no respondió, cuál respondió sin registro y cuál venía
        # rezagada. Antes se perdían y el expediente parecía verificado por completo.
        "fuentes_sin_respuesta": list(_fuentes_guardadas(guardado)),
        "consultas": a_dict(_consultas_guardadas(guardado)),
        "verificacion_entrega": a_dict(guardado.verificacion_entrega),
        "resumen_entrega": resumen_entrega(guardado.verificacion_entrega),
        **_respuesta_bitacora(guardado),
    }


@aplicacion.get("/api/analisis/{clave}/documentos")
def documentos_del_analisis(clave: str) -> dict[str, Any]:
    """Inventario de documentos del contrato, clasificando si hace falta.

    Es la segunda fase de la apertura y el único camino de lectura que clasifica. La primera
    vez paga el costo completo —leer cada archivo y reconocer las páginas en imagen— y deja el
    inventario escrito en el expediente; de ahí en adelante responde en milisegundos, también
    después de reiniciar el servidor.
    """
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        respaldo = _resumen_desde_lo_guardado(guardado)
        return {
            "documentos": respaldo,
            "documentos_visuales": _filtrar_visuales(respaldo),
            "inventario_pendiente": False,
        }
    rutas = expedientes.archivos(carpeta)
    if not rutas:
        eliminar_inventario(expedientes.ruta(carpeta))
        respaldo = _resumen_desde_lo_guardado(guardado)
        return {
            "documentos": respaldo,
            "documentos_visuales": _filtrar_visuales(respaldo),
            "inventario_pendiente": False,
        }
    documentos = resumen_con_inventario(
        expedientes.ruta(carpeta),
        rutas,
        lambda: _resumen_clasificados(clasificar_documentos(rutas)),
    )
    return {
        "documentos": documentos,
        "documentos_visuales": _filtrar_visuales(documentos),
        "inventario_pendiente": False,
    }


@aplicacion.post("/api/analisis/{clave}/documentos")
async def agregar_documentos_contrato(
    clave: str, archivos: list[UploadFile], reanalizar: bool = True
) -> dict[str, Any]:
    """Agrega más documentos a un contrato guardado y opcionalmente actualiza su análisis."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        carpeta = expedientes.crear()
        guardado.metadatos["carpeta"] = carpeta

    pares: list[tuple[str, bytes]] = []
    for archivo in archivos:
        contenido = await archivo.read()
        if contenido:
            pares.append((archivo.filename or "documento", contenido))
    try:
        agregados = expedientes.agregar_archivos(carpeta, pares)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not agregados:
        raise HTTPException(
            status_code=400,
            detail="No se recibieron documentos admitidos o están vacíos.",
        )

    rutas = expedientes.archivos(carpeta)
    clasificados = clasificar_documentos(rutas)
    ahora = _ahora_utc()
    fuentes_documentos = _fuentes_de_documentos(pares, ahora)
    if not reanalizar:
        guardado.bitacora = registrar(
            guardado.bitacora,
            AccionBitacora.DOCUMENTO_AGREGADO,
            ahora,
            resumen=(
                f"Se agregaron {len(agregados)} "
                + ("documento" if len(agregados) == 1 else "documentos")
                + " al expediente, sin reanalizar."
            ),
            advertencias=guardado.bitacora.advertencias,
            fuentes=fuentes_documentos,
        )
        aviso = _persistir(guardado)
        _guardar_inventario(carpeta, clasificados)
        return {
            "analisis": guardado.identificador,
            "carpeta": carpeta,
            "agregados": len(agregados),
            "documentos": _resumen_clasificados(clasificados),
            "aviso_persistencia": aviso,
            **_respuesta_bitacora(guardado),
        }

    resultado = _servicio().analizar(clasificados, fecha_analisis=date.today())
    numero_proceso = resultado.expediente.numero_proceso or guardado.numero_proceso
    repositorio, aviso = _repositorio()
    if numero_proceso:
        carpeta_nueva = expedientes.organizar_carpeta(carpeta, numero_proceso)
        if carpeta_nueva != carpeta and hasattr(repositorio, "actualizar_carpeta"):
            try:
                repositorio.actualizar_carpeta(carpeta, carpeta_nueva)
            except RepositorioNoDisponible:
                pass
        carpeta = carpeta_nueva

    actualizado = AnalisisGuardado(
        identificador=guardado.identificador,
        numero_proceso=numero_proceso,
        objeto=resultado.expediente.objeto or guardado.objeto,
        creado=guardado.creado,
        actualizado=datetime.now(timezone.utc),
        expediente=resultado.expediente,
        # La Sección 7 no sale de los documentos: la escribe el supervisor y hay que
        # trasladarla al informe recién reconstruido.
        informe=_conservar_seccion_siete(guardado.informe, resultado.informe),
        hallazgos=resultado.hallazgos,
        sintesis=resultado.sintesis,
        metadatos={
            **guardado.metadatos,
            "carpeta": carpeta,
            "estado": "analizado",
            "fuentes_sin_respuesta": "|".join(resultado.fuentes_sin_respuesta),
            "consultas": _consultas_a_texto(resultado.consultas),
        },
        bitacora=guardado.bitacora,
    )

    detalle = actualizado.informe.detalle_modificacion
    advertencias = guardado.bitacora.advertencias
    cambios: tuple[Any, ...] = ()
    if detalle.activa:
        # Con la modificación activa, los documentos nuevos entran al diagnóstico y la
        # Sección 7 se vuelve a aplicar: así la factura recién cargada puede cambiar la
        # certificación en lugar de quedarse en un aviso de pantalla.
        enriquecido = _expediente_enriquecido_desde_informe(
            actualizado.expediente, actualizado.informe
        )
        diagnostico = analizar_viabilidad_modificacion(
            enriquecido,
            actualizado.informe,
            detalle,
            CONFIGURACION.umbrales().tope_adiciones_porcentaje,
        )
        advertencias = _advertencias_de_la_modificacion(
            guardado, enriquecido, actualizado.informe, detalle, diagnostico, ahora
        )
        informe_con_seccion, cambios, _ = aplicar_modificacion_a_informe(
            enriquecido,
            actualizado.informe,
            detalle,
            date.today(),
            advertencias=advertencias,
        )
        actualizado.informe = informe_con_seccion
        actualizado.hallazgos = evaluar(
            _contexto_guardado(actualizado, enriquecido, informe_con_seccion)
        )

    actualizado.bitacora = registrar(
        guardado.bitacora,
        AccionBitacora.DOCUMENTO_AGREGADO,
        ahora,
        resumen=(
            f"Se agregaron {len(agregados)} "
            + ("documento" if len(agregados) == 1 else "documentos")
            + " al expediente y se reanalizó el contrato."
        ),
        tipo=detalle.tipo,
        estado_tramite=detalle.estado_tramite,
        items=detalle.items,
        advertencias=advertencias,
        fuentes=fuentes_documentos,
        facturas=actualizado.expediente.facturas,
        cambios=cambios,
    )
    try:
        clave_final = repositorio.guardar(actualizado)
        _sincronizar_respaldos(
            repositorio, crear_instantanea_zip=_toca_instantanea_automatica()
        )
    except RepositorioNoDisponible as error:
        clave_final = _MEMORIA.guardar(actualizado)
        aviso = str(error)

    # Después de ``organizar_carpeta``, para que el inventario quede en la carpeta definitiva.
    _guardar_inventario(carpeta, clasificados)

    return {
        "analisis": clave_final,
        "carpeta": carpeta,
        "agregados": len(agregados),
        "documentos": _resumen_clasificados(clasificados),
        "documentos_visuales": _documentos_visuales(clasificados),
        "aviso_persistencia": aviso,
        "asistente_disponible": resultado.asistente_disponible,
        "fuentes_sin_respuesta": list(resultado.fuentes_sin_respuesta),
        # El registro y las referencias viajan al cliente: el enlace y la fecha de cada
        # precio de referencia se quedaban en el servidor y no había cómo citarlos.
        "consultas": a_dict(resultado.consultas),
        "referencias": {
            str(numero): a_dict(valores)
            for numero, valores in resultado.referencias.items()
        },
        "expediente": a_dict(actualizado.expediente),
        "modalidad_legible": nombre_modalidad(actualizado.expediente.modalidad),
        "informe": a_dict(actualizado.informe),
        "hallazgos": a_dict(actualizado.hallazgos),
        "sintesis": actualizado.sintesis,
        "conteo_severidad": resumen(actualizado.hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(actualizado.hallazgos),
        "pendientes": list(actualizado.informe.pendientes()),
        "cobertura": _cobertura(
            actualizado.expediente, actualizado.informe, actualizado.hallazgos
        ),
        "cambios": a_dict(cambios),
        **_respuesta_bitacora(actualizado),
    }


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


@aplicacion.put("/api/analisis/{clave}/informe")
async def guardar_informe(clave: str, peticion: Request) -> dict[str, Any]:
    """Guarda el informe editado y vuelve a correr las reglas, sin consultar la red."""
    guardado = _buscar(clave)
    datos = await peticion.json()
    informe = desde_dict(InformeSupervision, datos.get("informe") or {})
    if informe is None:
        raise HTTPException(status_code=400, detail="El informe recibido no es interpretable.")

    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, informe
    )
    previas = {(o.numero, o.texto): o for o in guardado.informe.obligaciones}
    obligaciones_normalizadas = []
    for ob in informe.obligaciones:
        previa = previas.get((ob.numero, ob.texto))
        if (
            previa is not None
            and ob.resaltado is not EstadoResaltado.NINGUNO
            and (ob.actividad != previa.actividad or ob.evidencia != previa.evidencia)
        ):
            obligaciones_normalizadas.append(replace(ob, resaltado=EstadoResaltado.NINGUNO))
        else:
            obligaciones_normalizadas.append(ob)
    informe.obligaciones = enriquecer_obligaciones(
        expediente_enriquecido, tuple(obligaciones_normalizadas)
    )

    contexto = _contexto_guardado(guardado, expediente_enriquecido, informe)
    hallazgos = evaluar(contexto)

    guardado.informe = informe
    guardado.hallazgos = hallazgos
    guardado.metadatos["estado"] = "informe_guardado"
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except RepositorioNoDisponible as error:
        _MEMORIA.guardar(guardado)
        aviso = str(error)

    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "informe": a_dict(informe),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(informe.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe, hallazgos),
    }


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


@aplicacion.get("/api/garantias/portales")
def portales_verificacion_garantias() -> dict[str, Any]:
    """Catálogo oficial de portales web para verificar pólizas de cumplimiento."""
    return {"portales": a_dict(CATALOGO_PORTALES_POLIZA)}


@aplicacion.post("/api/analisis/{clave}/garantias/{indice}/preparar-verificacion")
async def preparar_verificacion_garantia(
    clave: str, indice: int, peticion: Request
) -> dict[str, Any]:
    """Prepara la ficha de consulta web asistida para una póliza del informe."""
    guardado = _buscar(clave)
    try:
        datos = await peticion.json()
    except Exception:
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    informe, garantia = _resolver_garantia_edicion(guardado, indice, datos)
    numero_contrato = (
        informe.numero_contrato.valor.strip()
        or guardado.expediente.numero_contrato.strip()
    )
    ficha = preparar_verificacion_poliza(
        garantia,
        nit_contratista=guardado.expediente.nit_adjudicatario,
        numero_contrato=numero_contrato,
        datos_secop=guardado.expediente.datos_secop_abierto,
    )
    return {"ficha": a_dict(ficha)}


@aplicacion.post("/api/analisis/{clave}/secop/contrastar")
def contrastar_secop_analisis(clave: str) -> dict[str, Any]:
    """Vuelve a consultar SECOP II (datos.gov.co) y re-evalúa el análisis guardado."""
    guardado = _buscar(clave)
    expediente = guardado.expediente
    fuente = _fuente_secop_abierto()
    if fuente is None:
        raise HTTPException(
            status_code=503,
            detail="La consulta al SECOP II está deshabilitada en la configuración.",
        )
    id_contrato = (expediente.identificador_secop or "").strip()
    if not id_contrato.startswith("CO1.PCCNTR"):
        id_contrato = (
            expediente.numero_contrato.strip()
            if expediente.numero_contrato.strip().startswith("CO1.PCCNTR")
            else ""
        )
    numero_proceso = expediente.numero_proceso.strip()
    if not id_contrato and not numero_proceso:
        raise HTTPException(
            status_code=400,
            detail="El análisis no tiene identificador de contrato ni número de proceso.",
        )
    try:
        datos = fuente.consultar(
            id_contrato=id_contrato,
            numero_proceso=numero_proceso,
            nit_contratista=expediente.nit_adjudicatario,
        )
    except FuenteNoDisponible as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    expediente = enriquecer_con_secop(expediente, datos)
    informe = guardado.informe
    if datos.garantias:
        informe = replace(
            informe, garantias=fusionar_garantias(informe.garantias, datos.garantias)
        )
    expediente_enriquecido = _expediente_enriquecido_desde_informe(expediente, informe)
    informe = replace(
        informe,
        obligaciones=enriquecer_obligaciones(expediente_enriquecido, informe.obligaciones),
    )
    hallazgos = evaluar(
        _contexto_guardado(guardado, expediente_enriquecido, informe)
    )
    guardado.expediente = expediente_enriquecido
    guardado.informe = informe
    guardado.hallazgos = hallazgos
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except RepositorioNoDisponible as error:
        _MEMORIA.guardar(guardado)
        aviso = str(error)
    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "secop": a_dict(datos),
        "expediente": a_dict(expediente_enriquecido),
        "informe": a_dict(informe),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(informe.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe, hallazgos),
    }


@aplicacion.post("/api/analisis/{clave}/garantias/{indice}/aplicar-verificacion")
async def aplicar_verificacion_garantia(
    clave: str, indice: int, peticion: Request
) -> dict[str, Any]:
    """Aplica el resultado verificado en el portal de la aseguradora y re-evalúa el informe."""
    guardado = _buscar(clave)
    datos = await peticion.json()
    if not isinstance(datos, dict):
        raise HTTPException(status_code=400, detail="La solicitud recibida no es válida.")
    informe, garantia = _resolver_garantia_edicion(guardado, indice, datos)
    texto_portal = str(datos.get("texto_portal") or "")
    try:
        resultado = parsear_resultado_portal_poliza(
            texto_portal,
            aseguradora_referencia=garantia.aseguradora,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    actualizada = aplicar_verificacion_poliza(garantia, resultado)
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
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except RepositorioNoDisponible as error:
        _MEMORIA.guardar(guardado)
        aviso = str(error)

    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "garantia": a_dict(actualizada),
        "expediente": a_dict(expediente_enriquecido),
        "informe": a_dict(informe_actualizado),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(informe_actualizado.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe_actualizado, hallazgos),
    }


def _respuesta_garantia_actualizada(
    guardado: AnalisisGuardado,
    informe: InformeSupervision,
    indice: int,
    actualizada: Garantia,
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
    aviso = _persistir(guardado)
    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "garantia": a_dict(actualizada),
        "expediente": a_dict(expediente_enriquecido),
        "informe": a_dict(informe_actualizado),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(informe_actualizado.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe_actualizado, hallazgos),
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
    docs_para_ia: list[Any] = []
    total_declarado: Decimal | None = None
    for ruta, tipo in archivos_poliza:
        documento = leer_documento(
            ruta, con_tablas=True, usar_cache=False, alta_precision=True
        )
        if documento.error:
            continue
        extraido = leer_poliza(DocumentoClasificado(documento, tipo, None))
        if (
            isinstance(extraido.get("total_asegurado_poliza"), Decimal)
            and total_declarado is None
        ):
            total_declarado = extraido["total_asegurado_poliza"]  # type: ignore[assignment]
        garantias_doc = extraido.get("garantias_constituidas")
        if isinstance(garantias_doc, tuple):
            leidas.extend(garantias_doc)
        if (
            documento.metadatos.get("paginas_en_imagen")
            or documento.metadatos.get("es_imagen") == "true"
        ):
            docs_para_ia.append(documento)

    candidata = fusionar_garantias((), tuple(leidas))[0] if leidas else None
    candidata, total_declarado = reforzar_extraccion_poliza_con_pasada2(
        docs_para_ia,
        candidata,
        total_declarado,
        valor_contrato=guardado.expediente.valor_adjudicado,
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


def _sincronizar_polizas_si_faltantes(
    guardado: AnalisisGuardado,
    informe: InformeSupervision,
) -> tuple[Expediente, InformeSupervision, bool]:
    """Relee la póliza en disco si un análisis antiguo conserva campos vacíos sin origen OCR."""
    faltan_garantias = not informe.garantias or any(
        _garantia_requiere_relectura(g) for g in informe.garantias
    )
    if not faltan_garantias or not _archivos_poliza_del_analisis(guardado):
        return guardado.expediente, informe, False

    base = informe.garantias[0] if informe.garantias else None
    candidata, total_declarado = _extraer_candidata_poliza(
        guardado, usar_ia=False, garantia_base=base
    )
    if candidata is None:
        return guardado.expediente, informe, False

    if informe.garantias:
        nuevas: list[Garantia] = []
        for g in informe.garantias:
            if _garantia_requiere_relectura(g):
                fusionada = fusionar_garantias((g,), (candidata,))[0]
                nuevas.append(
                    validar_extraccion_poliza(
                        fusionada,
                        valor_contrato=guardado.expediente.valor_adjudicado,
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
                valor_contrato=guardado.expediente.valor_adjudicado,
                garantias_exigidas=guardado.expediente.garantias_exigidas,
                total_declarado=total_declarado,
            ),
        )

    expediente_actualizado = replace(
        guardado.expediente, garantias_constituidas=garantias_actualizadas
    )
    informe_actualizado = replace(informe, garantias=garantias_actualizadas)
    return expediente_actualizado, informe_actualizado, True


@aplicacion.post("/api/analisis/{clave}/garantias/{indice}/releer-caratula")
async def releer_caratula_garantia(
    clave: str, indice: int, peticion: Request
) -> dict[str, Any]:
    """Relee la carátula de póliza desde el expediente (OCR local y respaldo multimodal opcional)."""
    guardado = _buscar(clave)
    try:
        datos = await peticion.json()
    except Exception:
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    informe, garantia = _resolver_garantia_edicion(guardado, indice, datos)
    usar_ia = bool(datos.get("usar_ia"))

    if not _archivos_poliza_del_analisis(guardado):
        raise HTTPException(
            status_code=404,
            detail="No hay un archivo de póliza cargado en este expediente para releer.",
        )

    candidata, total_declarado = _extraer_candidata_poliza(
        guardado, usar_ia=usar_ia, garantia_base=garantia
    )
    if candidata is None:
        raise HTTPException(
            status_code=422,
            detail="No fue posible extraer datos legibles de la carátula de la póliza.",
        )

    fusionada = fusionar_garantias((garantia,), (candidata,))[0]
    actualizada = validar_extraccion_poliza(
        fusionada,
        valor_contrato=guardado.expediente.valor_adjudicado,
        garantias_exigidas=guardado.expediente.garantias_exigidas,
        total_declarado=total_declarado,
    )
    return _respuesta_garantia_actualizada(guardado, informe, indice, actualizada)


@aplicacion.post("/api/analisis/{clave}/garantias/{indice}/importar-verificacion")
async def importar_verificacion_garantia(
    clave: str, indice: int, archivo: UploadFile = File(...)
) -> dict[str, Any]:
    """Importa un PDF o captura descargada del portal de la aseguradora y aplica la verificación."""
    guardado = _buscar(clave)
    informe, garantia = _resolver_garantia_edicion(guardado, indice, {})
    nombre_limpio = nombre_seguro(archivo.filename or "verificacion.pdf")
    if not nombre_limpio.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
        raise HTTPException(
            status_code=400,
            detail="Solo se admiten archivos PDF o imágenes PNG/JPG descargados del portal.",
        )
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo de verificación está vacío.")

    with tempfile.TemporaryDirectory(prefix="cgao_verif_") as carpeta_tmp:
        ruta_tmp = os.path.join(carpeta_tmp, nombre_limpio)
        with open(ruta_tmp, "wb") as salida:
            salida.write(contenido)
        documento = leer_documento(
            ruta_tmp, con_tablas=True, usar_cache=False, alta_precision=True
        )

    if documento.error and not documento.texto().strip():
        raise HTTPException(status_code=422, detail=documento.error)

    filas_tablas = "\n".join(
        " | ".join(celda for celda in fila if celda)
        for tabla in documento.tablas
        for fila in tabla.filas
    )
    texto_portal = "\n".join(parte for parte in (documento.texto(), filas_tablas) if parte.strip())
    urls_qr = str(documento.metadatos.get("urls_qr") or "")
    url_qr = next(
        (
            linea.strip()
            for linea in urls_qr.splitlines()
            if linea.strip().lower().startswith(("http://", "https://"))
        ),
        "",
    )
    try:
        resultado = parsear_resultado_portal_poliza(
            texto_portal,
            aseguradora_referencia=garantia.aseguradora,
            fuente=f"Soporte portal ({nombre_limpio})",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if url_qr and not resultado.url_qr:
        resultado = replace(resultado, url_qr=url_qr)
    actualizada = aplicar_verificacion_poliza(garantia, resultado)
    return _respuesta_garantia_actualizada(guardado, informe, indice, actualizada)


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


def _persistir(guardado: AnalisisGuardado) -> str:
    """Guarda el análisis y devuelve el aviso cuando hubo que recurrir a la memoria."""
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except RepositorioNoDisponible as error:
        _MEMORIA.guardar(guardado)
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


@aplicacion.post("/api/modificaciones/parsear")
async def parsear_solicitudes_modificacion(peticion: Request) -> dict[str, Any]:
    """Interpreta una o varias solicitudes tabulares (CSV/TSV), consolida repetidos y diagnostica viabilidad."""
    datos = await peticion.json()
    solicitudes_crudas = datos.get("solicitudes") or []
    if not solicitudes_crudas and datos.get("texto"):
        solicitudes_crudas = [{"origen": datos.get("origen") or "Solicitud", "texto": datos["texto"]}]
    if not isinstance(solicitudes_crudas, list) or not solicitudes_crudas:
        raise HTTPException(
            status_code=400,
            detail="Envía al menos una solicitud tabular para interpretar.",
        )

    parseadas: list[tuple[str, tuple]] = []
    advertencias_parseo: list[str] = []
    avisos: list[tuple[str, str]] = []
    archivos: list[tuple[str, bytes, int]] = []
    for entrada in solicitudes_crudas:
        if not isinstance(entrada, dict):
            continue
        origen = str(entrada.get("origen") or "Solicitud").strip() or "Solicitud"
        texto = str(entrada.get("texto") or "")
        resultado = parsear_solicitud_items_csv(texto, origen=origen)
        for adv in resultado.advertencias:
            advertencias_parseo.append(f"{origen}: {adv}")
            avisos.append((origen, adv))
        if resultado.items:
            parseadas.append((origen, resultado.items))
        if texto.strip():
            # El texto pegado también se guarda: sin el archivo no hay nada que comprobar
            # después contra la huella del asiento.
            archivos.append(
                (f"{origen}.csv", texto.encode("utf-8"), len(resultado.items))
            )

    tipo = str(datos.get("tipo") or "adicion_valor")
    clave = str(datos.get("analisis_id") or "").strip()
    resumen_mod, consolidados = _diagnostico_items_modificacion(
        tuple(parseadas), tipo, clave
    )
    memoria: dict[str, Any] = {}
    if clave:
        memoria = _registrar_items_cargados(
            clave, consolidados, tipo, archivos, avisos
        )
    return {
        **resumen_mod,
        **memoria,
        "advertencias_parseo": advertencias_parseo,
    }


@aplicacion.post("/api/modificaciones/extraer-excel")
async def extraer_excel_modificacion(
    archivos: list[UploadFile],
    analisis_id: str = Form(""),
    tipo: str = Form("adicion_valor"),
) -> dict[str, Any]:
    """Extrae materiales desde uno o varios archivos Excel (.xlsx/.xlsm) o CSV/TSV."""
    if not archivos:
        raise HTTPException(
            status_code=400,
            detail="Adjunta al menos un archivo Excel (.xlsx) o CSV para extraer.",
        )

    parseadas: list[tuple[str, tuple]] = []
    advertencias_parseo: list[str] = []
    hojas_procesadas: list[str] = []
    archivos_procesados: list[dict[str, Any]] = []
    avisos: list[tuple[str, str]] = []
    contenidos: list[tuple[str, bytes, int]] = []

    for archivo in archivos:
        nombre = archivo.filename or "solicitud.xlsx"
        resumen_archivo: dict[str, Any] = {
            "nombre": nombre,
            "hojas": [],
            "materiales": 0,
            "advertencias": [],
        }
        contenido = await archivo.read()
        if not contenido:
            advertencia = f"{nombre}: el archivo está vacío."
            advertencias_parseo.append(advertencia)
            resumen_archivo["advertencias"].append(advertencia)
            archivos_procesados.append(resumen_archivo)
            continue
        ext = os.path.splitext(nombre)[1].lower()
        if ext in (".xlsx", ".xlsm", ".xls"):
            hojas, errores_excel = extraer_hojas_excel_solicitud(contenido, nombre)
            advertencias_parseo.extend(errores_excel)
            resumen_archivo["advertencias"].extend(errores_excel)
            avisos.extend((nombre, error) for error in errores_excel)
            for origen_hoja, filas in hojas:
                resultado = parsear_solicitud_filas(filas, origen=origen_hoja)
                if resultado.items:
                    parseadas.append((origen_hoja, resultado.items))
                    hojas_procesadas.append(origen_hoja)
                    resumen_archivo["hojas"].append(
                        {"nombre": origen_hoja, "materiales": len(resultado.items)}
                    )
                    resumen_archivo["materiales"] += len(resultado.items)
                else:
                    for adv in resultado.advertencias:
                        advertencia = f"{origen_hoja}: {adv}"
                        advertencias_parseo.append(advertencia)
                        resumen_archivo["advertencias"].append(advertencia)
                        avisos.append((origen_hoja, adv))
        elif ext in (".csv", ".tsv", ".txt"):
            try:
                texto = contenido.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = contenido.decode("latin-1", errors="replace")
            origen_csv = os.path.splitext(os.path.basename(nombre))[0] or "Solicitud"
            resultado = parsear_solicitud_items_csv(texto, origen=origen_csv)
            if resultado.items:
                parseadas.append((origen_csv, resultado.items))
                hojas_procesadas.append(origen_csv)
                resumen_archivo["hojas"].append(
                    {"nombre": origen_csv, "materiales": len(resultado.items)}
                )
                resumen_archivo["materiales"] += len(resultado.items)
            else:
                for adv in resultado.advertencias:
                    advertencia = f"{origen_csv}: {adv}"
                    advertencias_parseo.append(advertencia)
                    resumen_archivo["advertencias"].append(advertencia)
                    avisos.append((origen_csv, adv))
        else:
            advertencia = (
                f"{nombre}: formato no admitido. Usa .xlsx, .xlsm, .csv, .tsv o .txt."
            )
            advertencias_parseo.append(advertencia)
            resumen_archivo["advertencias"].append(advertencia)
            avisos.append((nombre, advertencia))
        archivos_procesados.append(resumen_archivo)
        contenidos.append((nombre, contenido, int(resumen_archivo["materiales"])))

    clave = analisis_id.strip()
    resumen_mod, consolidados = _diagnostico_items_modificacion(
        tuple(parseadas), tipo, clave
    )
    memoria: dict[str, Any] = {}
    if clave:
        memoria = _registrar_items_cargados(
            clave, consolidados, tipo, contenidos, avisos
        )
    return {
        **resumen_mod,
        **memoria,
        "hojas_procesadas": hojas_procesadas,
        "advertencias_parseo": advertencias_parseo,
        "archivos_procesados": archivos_procesados,
    }


@aplicacion.post("/api/modificaciones/exportar-excel")
async def exportar_excel_modificacion(peticion: Request) -> Response:
    """Exporta los materiales consolidados a un archivo .xlsx descargable."""
    datos = await peticion.json()
    detalle = desde_dict(DetalleJustificacionModificacion, {"items": datos.get("items") or []})
    if detalle is None or not detalle.items:
        raise HTTPException(
            status_code=400,
            detail="No hay materiales para exportar a Excel.",
        )
    contenido = generar_excel_items_modificacion(detalle.items)
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Materiales_modificacion.xlsx"'},
    )


@aplicacion.post("/api/analisis/{clave}/modificacion/sugerir-tope")
async def sugerir_ajuste_tope_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
    """Calcula una propuesta de ajuste de cantidades para encuadrar la adición dentro del tope del 50 %."""
    guardado = _buscar(clave)
    datos = await peticion.json()
    detalle = desde_dict(DetalleJustificacionModificacion, datos.get("detalle") or {})
    if detalle is None:
        raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
    diag_inicial = analizar_viabilidad_modificacion(
        guardado.expediente,
        guardado.informe,
        detalle,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    tope = diag_inicial.tope_50_valor
    if tope is None:
        raise HTTPException(
            status_code=400,
            detail="No se conoce el valor inicial del contrato para calcular el tope del 50 %.",
        )
    disponible = max(tope - diag_inicial.adiciones_previas, tope * 0)
    ajustados, total = sugerir_ajuste_tope_50(detalle.items, disponible)
    detalle_aj = replace(detalle, items=ajustados)
    diag_final = analizar_viabilidad_modificacion(
        guardado.expediente,
        guardado.informe,
        detalle_aj,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    return {
        "items": a_dict(ajustados),
        "valor_ajustado": str(total),
        "diagnostico": a_dict(diag_final),
    }


@aplicacion.post("/api/analisis/{clave}/modificacion/aplicar")
async def aplicar_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
    """Construye la Sección 7 y actualiza el informe coherentemente, re-evaluando todas las reglas."""
    guardado = _buscar(clave)
    datos = await peticion.json()
    detalle = desde_dict(DetalleJustificacionModificacion, datos.get("detalle") or {})
    if detalle is None:
        raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
    modo_obligaciones = str(datos.get("modo_obligaciones") or "conservar").strip()
    fecha_corte = a_fecha(datos.get("fecha_corte")) or date.today()

    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, guardado.informe
    )
    detalle_completo = completar_detalle_minimo(
        expediente_enriquecido, guardado.informe, detalle
    )
    ahora = _ahora_utc()
    diagnostico_previo = analizar_viabilidad_modificacion(
        expediente_enriquecido,
        guardado.informe,
        detalle_completo,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    advertencias = _advertencias_de_la_modificacion(
        guardado,
        expediente_enriquecido,
        guardado.informe,
        detalle_completo,
        diagnostico_previo,
        ahora,
    )
    actualizado, cambios, diagnostico = aplicar_modificacion_a_informe(
        expediente_enriquecido,
        guardado.informe,
        detalle_completo,
        fecha_corte,
        modo_obligaciones=modo_obligaciones,
        advertencias=advertencias,
    )
    contexto = _contexto_guardado(
        guardado, expediente_enriquecido, actualizado, fecha_analisis=fecha_corte
    )
    hallazgos = evaluar(contexto)

    guardado.informe = actualizado
    guardado.hallazgos = hallazgos
    guardado.metadatos["estado"] = "informe_guardado"
    # La modificación formalizada pasa a la memoria del expediente: el tope del 50 % se mide
    # sobre la adición acumulada y, sin este registro, la siguiente no contaría esta.
    guardado.expediente = acumular_modificacion_en_expediente(
        guardado.expediente, detalle_completo, diagnostico
    )
    guardado.bitacora = registrar(
        guardado.bitacora,
        AccionBitacora.MODIFICACION_APLICADA,
        ahora,
        resumen=(
            f"{CATALOGO_MODIFICACIONES[detalle_completo.tipo].nombre} aplicada al informe "
            f"con {len(detalle_completo.items)} ítems."
        ),
        tipo=detalle_completo.tipo,
        estado_tramite=detalle_completo.estado_tramite,
        valor_modificacion=diagnostico.valor_modificacion,
        items=detalle_completo.items,
        advertencias=advertencias,
        cambios=cambios,
    )
    # El alcance que hay que recibir cambió: la lista de verificación física se pone al día en
    # el mismo movimiento, para que la adición no quede esperando un «Sincronizar» manual.
    if not guardado.verificacion_entrega.cerrada:
        with _CANDADO_ENTREGAS:
            guardado.verificacion_entrega = _sincronizar_entrega_de(guardado)
    aviso = _persistir(guardado)
    tramite = preparar_tramite(
        expediente_enriquecido,
        actualizado,
        detalle_completo,
        fecha_corte,
        diagnostico,
        advertencias,
    )

    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "informe": a_dict(actualizado),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(actualizado.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, actualizado, hallazgos),
        "cambios": a_dict(cambios),
        "diagnostico": a_dict(diagnostico),
        "tramite": a_dict(tramite),
        **_respuesta_bitacora(guardado),
    }


@aplicacion.post("/api/analisis/{clave}/modificacion/tramite")
async def preparar_tramite_modificacion(clave: str, peticion: Request) -> dict[str, Any]:
    """Redacta el correo a la Subdirección y los pasos del trámite sin modificar el informe.

    Recibe el detalle que está en pantalla, así que el borrador corresponde a lo que el
    supervisor está editando y no solo a lo último guardado. Sin detalle en el cuerpo, usa el
    de la Sección 7 que ya tiene el informe.
    """
    guardado = _buscar(clave)
    datos = await peticion.json() if await peticion.body() else {}
    crudo = datos.get("detalle")
    detalle = (
        desde_dict(DetalleJustificacionModificacion, crudo)
        if crudo
        else guardado.informe.detalle_modificacion
    )
    if detalle is None:
        raise HTTPException(status_code=400, detail="El detalle de modificación no es interpretable.")
    fecha_corte = a_fecha(datos.get("fecha_corte")) or date.today()
    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, guardado.informe
    )
    detalle_completo = completar_detalle_minimo(
        expediente_enriquecido, guardado.informe, detalle
    )
    diagnostico = analizar_viabilidad_modificacion(
        expediente_enriquecido,
        guardado.informe,
        detalle_completo,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    tramite = preparar_tramite(
        expediente_enriquecido,
        guardado.informe,
        detalle_completo,
        fecha_corte,
        diagnostico,
        guardado.bitacora.advertencias,
    )
    return {
        "analisis": guardado.identificador,
        "diagnostico": a_dict(diagnostico),
        "tramite": a_dict(tramite),
    }


@aplicacion.post("/api/analisis/{clave}/modificacion/soportes")
async def agregar_soportes_modificacion(
    clave: str, archivos: list[UploadFile]
) -> dict[str, Any]:
    """Registra facturas y soportes de la modificación y deja sus advertencias en la bitácora.

    Los archivos se guardan en la carpeta «modificacion» del expediente, aparte de los
    documentos del contrato, porque son soportes del trámite y no entran a la clasificación
    ni al reanálisis.
    """
    guardado = _buscar(clave)
    if not archivos:
        raise HTTPException(
            status_code=400,
            detail="Adjunta al menos una factura o soporte de la modificación.",
        )

    ahora = _ahora_utc()
    fuentes: list[FuenteModificacion] = []
    rutas: list[str] = []
    rechazados: list[str] = []
    raiz = expedientes.ruta(_carpeta_del_analisis(guardado))
    for archivo in archivos:
        nombre = archivo.filename or "soporte"
        contenido = await archivo.read()
        if not contenido:
            rechazados.append(f"{nombre}: el archivo está vacío.")
            continue
        fuente = _guardar_soporte_modificacion(
            guardado, nombre, contenido, TipoFuenteModificacion.SOPORTE, ahora
        )
        if not fuente.ruta_relativa:
            rechazados.append(
                f"{nombre}: formato no admitido. Usa .pdf, .xml, .xlsx, .csv, .txt, .png o .jpg."
            )
            continue
        fuentes.append(fuente)
        rutas.append(os.path.join(raiz, fuente.ruta_relativa))

    if not fuentes:
        raise HTTPException(
            status_code=400,
            detail=" ".join(rechazados) or "No se recibió ningún soporte legible.",
        )

    clasificados = clasificar_documentos(tuple(rutas))
    facturas_nuevas: list[FacturaExpediente] = []
    fuentes_finales: list[FuenteModificacion] = []
    for fuente, clasificado in zip(fuentes, clasificados):
        fuente_clasificada, factura = _clasificar_soporte_modificacion(
            fuente, clasificado
        )
        fuentes_finales.append(fuente_clasificada)
        if factura is not None:
            facturas_nuevas.append(factura)

    guardado.expediente = replace(
        guardado.expediente,
        facturas=_fusionar_facturas(guardado.expediente.facturas, facturas_nuevas),
    )
    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, guardado.informe
    )
    detalle = guardado.informe.detalle_modificacion
    diagnostico = analizar_viabilidad_modificacion(
        expediente_enriquecido,
        guardado.informe,
        detalle,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    advertencias = _advertencias_de_la_modificacion(
        guardado,
        expediente_enriquecido,
        guardado.informe,
        detalle,
        diagnostico,
        ahora,
    )
    hallazgos = evaluar(
        _contexto_guardado(guardado, expediente_enriquecido, guardado.informe)
    )
    guardado.hallazgos = hallazgos
    guardado.bitacora = registrar(
        guardado.bitacora,
        AccionBitacora.SOPORTE_AGREGADO,
        ahora,
        resumen=(
            f"Se registraron {len(fuentes_finales)} "
            + ("soporte" if len(fuentes_finales) == 1 else "soportes")
            + f" y {len(facturas_nuevas)} "
            + ("factura" if len(facturas_nuevas) == 1 else "facturas")
            + " de la modificación."
        ),
        tipo=detalle.tipo,
        estado_tramite=detalle.estado_tramite,
        advertencias=advertencias,
        fuentes=tuple(fuentes_finales),
        facturas=tuple(facturas_nuevas),
    )
    aviso = _persistir(guardado)

    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "rechazados": rechazados,
        "facturas": a_dict(guardado.expediente.facturas),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "diagnostico": a_dict(diagnostico),
        **_respuesta_bitacora(guardado),
    }


@aplicacion.post("/api/analisis/{clave}/modificacion/advertencias/{codigo}")
async def marcar_advertencia_modificacion(
    clave: str, codigo: str, peticion: Request
) -> dict[str, Any]:
    """Deja constancia de lo que el supervisor hizo con una advertencia de la Sección 7."""
    guardado = _buscar(clave)
    datos = await peticion.json()
    crudo = str(datos.get("estado") or "").strip()
    try:
        estado = EstadoAdvertencia(crudo)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="El estado de la advertencia debe ser vigente, atendida o aceptada.",
        ) from None
    nota = str(datos.get("nota") or "")
    if buscar_advertencia(guardado.bitacora, codigo) is None:
        raise HTTPException(
            status_code=404,
            detail=f"La bitácora de esta modificación no tiene la advertencia {codigo}.",
        )
    if estado is EstadoAdvertencia.ACEPTADA and not nota.strip():
        raise HTTPException(
            status_code=400,
            detail=(
                "Para aceptar una advertencia escribe la constancia motivada: el informe la "
                "cita tal como quede aquí."
            ),
        )

    guardado.bitacora = marcar_advertencia(
        guardado.bitacora, codigo, estado, nota, _ahora_utc()
    )
    aviso = _persistir(guardado)
    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        **_respuesta_bitacora(guardado),
    }


@aplicacion.get("/api/analisis/{clave}/modificacion/bitacora")
def obtener_bitacora_modificacion(clave: str) -> dict[str, Any]:
    """Memoria de la Sección 7 con el resultado de comprobar su cadena de huellas."""
    guardado = _buscar(clave)
    return {
        "analisis": guardado.identificador,
        **_respuesta_bitacora(guardado),
    }


@aplicacion.get("/api/analisis/{clave}/modificacion/archivos/{nombre}")
async def descargar_archivo_modificacion(
    clave: str, nombre: str, descargar: bool = False
) -> FileResponse:
    """Entrega o descarga un soporte, cotización o factura registrada en la modificación.

    Declarado ``async`` por lo mismo que ``descargar_archivo_expediente``: enviar un archivo
    del disco no debe esperar detrás de las extracciones que ocupan el grupo de hilos.
    """
    guardado = _buscar(clave)
    ruta = _resolver_archivo_modificacion(guardado, nombre)
    return FileResponse(
        ruta,
        media_type=_media_type_archivo(ruta),
        filename=os.path.basename(ruta),
        content_disposition_type="attachment" if descargar else "inline",
        headers=_CABECERAS_ARCHIVO_ORIGINAL,
    )


@aplicacion.get("/api/analisis/{clave}/modificacion/archivos/{nombre}/pagina/{pagina}.png")
def renderizar_archivo_modificacion(clave: str, nombre: str, pagina: int) -> Response:
    """Renderiza como imagen PNG una página de un PDF o imagen de la modificación."""
    guardado = _buscar(clave)
    ruta = _resolver_archivo_modificacion(guardado, nombre)
    try:
        contenido = renderizar_pagina_imagen(ruta, pagina=pagina)
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return Response(
        content=contenido,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


@aplicacion.get("/api/analisis/{clave}/modificacion/archivos/{nombre}/vista-previa")
def vista_previa_archivo_modificacion(
    clave: str, nombre: str, tipo: str = ""
) -> dict[str, Any]:
    """Entrega texto extraído, tablas y metadatos de cualquier soporte de la modificación."""
    guardado = _buscar(clave)
    ruta = _resolver_archivo_modificacion(guardado, nombre)
    ext = os.path.splitext(ruta)[1].lower()
    tipo_resuelto, codigo_formato = _tipo_para_vista_previa(
        ruta, tipo, clasificar_sin_tipo=ext not in {".csv", ".tsv", ".txt", ".xls"}
    )
    try:
        with _PERMISOS_LECTURA_PESADA:
            return generar_vista_previa(
                ruta,
                tipo_documento=tipo_resuelto,
                codigo_formato=codigo_formato,
            )
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@aplicacion.get("/api/analisis/{clave}/modificacion/soportes.zip")
def descargar_paquete_soportes_modificacion(clave: str) -> Response:
    """Empaqueta en un .zip todos los archivos cargados para la modificación contractual."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        raise HTTPException(
            status_code=404,
            detail="Todavía no hay archivos o soportes guardados en esta modificación.",
        )

    rutas: list[str] = list(expedientes.fuentes_modificacion(carpeta))
    vistas = {os.path.abspath(r) for r in rutas}
    for fuente in guardado.bitacora.fuentes:
        if fuente.tipo is TipoFuenteModificacion.DOCUMENTO or not fuente.ruta_relativa:
            continue
        resuelta = expedientes.resolver_fuente_modificacion(carpeta, fuente.ruta_relativa)
        if resuelta and os.path.abspath(resuelta) not in vistas:
            vistas.add(os.path.abspath(resuelta))
            rutas.append(resuelta)

    if not rutas:
        raise HTTPException(
            status_code=404,
            detail="Todavía no hay archivos o soportes guardados en esta modificación.",
        )

    buffer = io.BytesIO()
    nombres_zip: set[str] = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as paquete:
        for ruta in rutas:
            base = os.path.basename(ruta)
            nombre_zip = base
            contador = 2
            while nombre_zip.lower() in nombres_zip:
                raiz, ext = os.path.splitext(base)
                nombre_zip = f"{raiz}_{contador}{ext}"
                contador += 1
            nombres_zip.add(nombre_zip.lower())
            paquete.write(ruta, arcname=nombre_zip)

    proceso = nombre_carpeta_proyecto(
        guardado.expediente.numero_proceso or guardado.identificador
    )
    nombre_descarga = f"Soportes_modificacion_{proceso or guardado.identificador}.zip"
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nombre_descarga}"'},
    )


def _aplicar_retiro_soportes_modificacion(
    guardado: AnalisisGuardado,
    nombres_eliminados: tuple[str, ...],
    resumen_asiento: str,
    *,
    limpiar_todas_modificacion: bool = False,
    reiniciar_detalle: bool = False,
) -> dict[str, Any]:
    """Actualiza expediente, bitácora y hallazgos tras eliminar soportes de modificación."""
    ahora = _ahora_utc()
    if reiniciar_detalle:
        guardado.informe = replace(
            guardado.informe,
            detalle_modificacion=DetalleJustificacionModificacion(),
        )

    facturas_restantes = retirar_facturas_de_soporte(
        guardado.expediente.facturas, nombres_eliminados
    )
    guardado.expediente = replace(guardado.expediente, facturas=facturas_restantes)

    if limpiar_todas_modificacion:
        fuentes_restantes = tuple(
            f
            for f in guardado.bitacora.fuentes
            if f.tipo is TipoFuenteModificacion.DOCUMENTO
        )
    else:
        fuentes_restantes = retirar_fuentes_por_archivo(
            guardado.bitacora.fuentes, nombres_eliminados
        )

    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        guardado.expediente, guardado.informe
    )
    detalle = guardado.informe.detalle_modificacion
    diagnostico = analizar_viabilidad_modificacion(
        expediente_enriquecido,
        guardado.informe,
        detalle,
        CONFIGURACION.umbrales().tope_adiciones_porcentaje,
    )
    advertencias = _advertencias_de_la_modificacion(
        guardado,
        expediente_enriquecido,
        guardado.informe,
        detalle,
        diagnostico,
        ahora,
    )
    hallazgos = evaluar(
        _contexto_guardado(guardado, expediente_enriquecido, guardado.informe)
    )
    guardado.hallazgos = hallazgos
    guardado.bitacora = registrar(
        guardado.bitacora,
        AccionBitacora.SOPORTE_ELIMINADO,
        ahora,
        resumen=resumen_asiento,
        tipo=detalle.tipo,
        estado_tramite=detalle.estado_tramite,
        advertencias=advertencias,
        fuentes_vigentes=fuentes_restantes,
    )
    aviso = _persistir(guardado)

    carpeta = _carpeta_del_analisis(guardado)
    docs_mod = (
        [{"nombre": os.path.basename(ruta)} for ruta in expedientes.fuentes_modificacion(carpeta)]
        if carpeta and expedientes.existe(carpeta)
        else []
    )
    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "facturas": a_dict(guardado.expediente.facturas),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "diagnostico": a_dict(diagnostico),
        "detalle_modificacion": a_dict(guardado.informe.detalle_modificacion),
        "documentos_modificacion": docs_mod,
        **_respuesta_bitacora(guardado),
    }


@aplicacion.delete("/api/analisis/{clave}/modificacion/archivos/{nombre}")
def eliminar_archivo_modificacion(clave: str, nombre: str) -> dict[str, Any]:
    """Elimina un soporte puntual de la modificación y deja constancia en la bitácora."""
    guardado = _buscar(clave)
    carpeta = _carpeta_del_analisis(guardado)
    eliminado_disco = ""
    if carpeta and expedientes.existe(carpeta):
        eliminado_disco = expedientes.eliminar_fuente_modificacion(carpeta, nombre)

    fuentes_previas = guardado.bitacora.fuentes
    objetivos = tuple(n for n in (eliminado_disco, nombre) if n)
    fuentes_despues = retirar_fuentes_por_archivo(fuentes_previas, objetivos)
    hubo_en_bitacora = len(fuentes_despues) < len(fuentes_previas)

    if not eliminado_disco and not hubo_en_bitacora:
        raise HTTPException(
            status_code=404,
            detail="No se encontró ese archivo en la modificación.",
        )

    archivo_reportado = eliminado_disco or nombre
    respuesta = _aplicar_retiro_soportes_modificacion(
        guardado,
        objetivos,
        f"Se eliminó el soporte «{archivo_reportado}» de la modificación.",
    )
    return {
        **respuesta,
        "eliminado": True,
        "archivo": archivo_reportado,
    }


@aplicacion.delete("/api/analisis/{clave}/modificacion/soportes")
def limpiar_soportes_modificacion(
    clave: str, reiniciar_detalle: bool = False
) -> dict[str, Any]:
    """Elimina todos los soportes de modificación y opcionalmente reinicia el trámite."""
    guardado = _buscar(clave)
    carpeta = _carpeta_del_analisis(guardado)
    eliminados_disco: tuple[str, ...] = ()
    if carpeta and expedientes.existe(carpeta):
        eliminados_disco = expedientes.limpiar_fuentes_modificacion(carpeta)

    nombres_bitacora = tuple(
        os.path.basename(f.ruta_relativa or f.nombre)
        for f in guardado.bitacora.fuentes
        if f.tipo is not TipoFuenteModificacion.DOCUMENTO and (f.ruta_relativa or f.nombre)
    )
    todos_objetivos = tuple(dict.fromkeys((*eliminados_disco, *nombres_bitacora)))
    resumen_accion = (
        "Se limpiaron los soportes y se reinició el borrador de la modificación."
        if reiniciar_detalle
        else f"Se eliminaron {len(todos_objetivos)} soportes de la modificación."
    )
    respuesta = _aplicar_retiro_soportes_modificacion(
        guardado,
        todos_objetivos,
        resumen_accion,
        limpiar_todas_modificacion=True,
        reiniciar_detalle=reiniciar_detalle,
    )
    return {
        **respuesta,
        "eliminados": list(todos_objetivos),
        "reiniciado": reiniciar_detalle,
    }


@aplicacion.post("/api/analisis/{clave}/borrador-completo")
def regenerar_borrador_completo(clave: str) -> dict[str, Any]:
    """Completa en modo borrador guiado las celdas aún vacías con doble resaltado visual."""
    guardado = _buscar(clave)
    expediente_base, informe_base, _ = _sincronizar_polizas_si_faltantes(
        guardado, guardado.informe
    )
    guardado.expediente = expediente_base
    expediente_enriquecido = _expediente_enriquecido_desde_informe(
        expediente_base, informe_base
    )
    enriquecido = informe_base
    enriquecido.obligaciones = enriquecer_obligaciones(
        expediente_enriquecido, enriquecido.obligaciones
    )
    informe = completar_borrador(
        expediente_enriquecido,
        enriquecido,
        date.today(),
        regenerar_borradores=True,
    )
    contexto = _contexto_guardado(guardado, expediente_enriquecido, informe)
    hallazgos = evaluar(contexto)
    guardado.expediente = expediente_enriquecido
    guardado.informe = informe
    guardado.hallazgos = hallazgos
    guardado.metadatos["estado"] = "informe_guardado"
    repositorio, aviso = _repositorio()
    try:
        repositorio.guardar(guardado)
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    except RepositorioNoDisponible as error:
        _MEMORIA.guardar(guardado)
        aviso = str(error)

    return {
        "analisis": guardado.identificador,
        "aviso_persistencia": aviso,
        "informe": a_dict(informe),
        "hallazgos": a_dict(hallazgos),
        "conteo_severidad": resumen(hallazgos),
        "conteo_perspectiva": resumen_por_perspectiva(hallazgos),
        "pendientes": list(informe.pendientes()),
        "cobertura": _cobertura(expediente_enriquecido, informe, hallazgos),
    }


@aplicacion.post("/api/analisis/{clave}/informe.docx")
def descargar_informe(clave: str) -> FileResponse:
    """Genera el informe de supervisión en Word y lo entrega para descarga."""
    guardado = _buscar(clave)
    expediente_base, informe_sincronizado, poliza_actualizada = _sincronizar_polizas_si_faltantes(
        guardado, guardado.informe
    )
    if poliza_actualizada:
        expediente_enriquecido = _expediente_enriquecido_desde_informe(
            expediente_base, informe_sincronizado
        )
        obligaciones_act = enriquecer_obligaciones(
            expediente_enriquecido, informe_sincronizado.obligaciones
        )
        informe_final = replace(informe_sincronizado, obligaciones=obligaciones_act)
        guardado.expediente = expediente_enriquecido
        guardado.informe = informe_final
        guardado.hallazgos = evaluar(
            _contexto_guardado(guardado, expediente_enriquecido, informe_final)
        )
        _persistir(guardado)
    nombre = f"Informe de supervision {guardado.numero_proceso or clave}.docx".replace("/", "-")
    carpeta = guardado.metadatos.get("carpeta") or clave
    destino = expedientes.ruta_salida(carpeta, nombre)
    resultado = generar_informe(
        guardado.informe,
        destino,
        ruta_plantilla=CONFIGURACION.ruta_plantilla,
        advertencias=guardado.bitacora.advertencias,
    )
    repositorio, _ = _repositorio()
    _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    return FileResponse(
        resultado.ruta,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=nombre,
        headers={"X-Campos-Pendientes": str(len(resultado.campos_pendientes))},
    )


@aplicacion.post("/api/analisis/{clave}/analisis.docx")
def descargar_anexo(clave: str) -> FileResponse:
    """Genera el anexo con los hallazgos del análisis y lo entrega para descarga."""
    guardado = _buscar(clave)
    nombre = f"Anexo de analisis {guardado.numero_proceso or clave}.docx".replace("/", "-")
    carpeta = guardado.metadatos.get("carpeta") or clave
    destino = expedientes.ruta_salida(carpeta, nombre)
    ruta = generar_anexo(
        guardado.expediente,
        guardado.hallazgos,
        destino,
        sintesis=guardado.sintesis,
        fuentes_sin_respuesta=_fuentes_guardadas(guardado),
        consultas=_consultas_guardadas(guardado),
        bitacora=guardado.bitacora,
        tramite=preparar_tramite(
            _expediente_enriquecido_desde_informe(guardado.expediente, guardado.informe),
            guardado.informe,
            guardado.informe.detalle_modificacion,
            date.today(),
            advertencias=guardado.bitacora.advertencias,
        ),
    )
    repositorio, _ = _repositorio()
    _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    return FileResponse(
        ruta,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=nombre,
    )


def _eliminar_analisis_individual(clave: str, repositorio: Any) -> bool:
    """Elimina la carpeta en disco (si no está bloqueada) y luego el registro del análisis."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    if carpeta and expedientes.existe(carpeta):
        try:
            expedientes.eliminar(carpeta)
        except OSError as error:
            raise HTTPException(
                status_code=409,
                detail=(
                    "No se pudo eliminar la carpeta del contrato porque algún archivo está "
                    "abierto en otro programa. Ciérralo e intenta de nuevo."
                ),
            ) from error
    return repositorio.eliminar(clave) or _MEMORIA.eliminar(clave)


@aplicacion.post("/api/analisis/eliminar-lote")
def eliminar_analisis_en_lote(cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
    """Elimina varios contratos guardados en una sola petición y sincroniza el respaldo una vez."""
    datos = cuerpo or {}
    claves_crudas = datos.get("claves")
    if not isinstance(claves_crudas, list) or not claves_crudas:
        raise HTTPException(
            status_code=400,
            detail="Debes indicar al menos un contrato para eliminar.",
        )
    claves: list[str] = []
    vistas: set[str] = set()
    for valor in claves_crudas:
        clave = str(valor or "").strip()
        if clave and clave not in vistas:
            vistas.add(clave)
            claves.append(clave)
    if not claves:
        raise HTTPException(
            status_code=400,
            detail="Debes indicar al menos un identificador válido para eliminar.",
        )
    if len(claves) > 200:
        raise HTTPException(
            status_code=400,
            detail="Solo se pueden eliminar hasta 200 contratos por lote.",
        )

    repositorio, _ = _repositorio()
    eliminados: list[str] = []
    no_encontrados: list[str] = []
    errores: list[dict[str, str]] = []
    for clave in claves:
        try:
            if _eliminar_analisis_individual(clave, repositorio):
                eliminados.append(clave)
            else:
                no_encontrados.append(clave)
        except HTTPException as error:
            if error.status_code == 404:
                no_encontrados.append(clave)
            else:
                errores.append({"clave": clave, "detalle": str(error.detail)})

    if eliminados:
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)

    return {
        "eliminados": eliminados,
        "total_eliminados": len(eliminados),
        "no_encontrados": no_encontrados,
        "errores": errores,
    }


@aplicacion.post("/api/almacen/limpiar-huerfanas")
def limpiar_carpetas_huerfanas() -> dict[str, Any]:
    """Elimina del almacén las carpetas residuales que no pertenecen a ningún contrato guardado."""
    repositorio, _ = _repositorio()
    try:
        filas = repositorio.listar(limite=0)
    except RepositorioNoDisponible:
        filas = ()
    conocidas = _carpetas_conocidas_repositorio(repositorio, filas)
    huerfanas = expedientes.carpetas_huerfanas(conocidas)

    eliminadas: list[str] = []
    bytes_liberados = 0
    errores: list[dict[str, str]] = []
    for item in huerfanas:
        nombre = str(item["carpeta"])
        try:
            if expedientes.eliminar(nombre):
                eliminadas.append(nombre)
                bytes_liberados += int(item["bytes"])
        except OSError as error:
            errores.append({"carpeta": nombre, "detalle": str(error)})

    if eliminadas:
        _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)

    return {
        "eliminadas": eliminadas,
        "total_eliminadas": len(eliminadas),
        "bytes_liberados": bytes_liberados,
        "errores": errores,
    }


@aplicacion.delete("/api/analisis/{clave}")
def eliminar_analisis(clave: str) -> JSONResponse:
    """Borra un análisis del histórico y los documentos cargados."""
    repositorio, _ = _repositorio()
    borrado = _eliminar_analisis_individual(clave, repositorio)
    _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    return JSONResponse({"eliminado": borrado})


# --------------------------------------------------------------------------------------
# Copias de seguridad y restauración
# --------------------------------------------------------------------------------------


@aplicacion.get("/api/respaldos")
def estado_respaldos() -> dict[str, Any]:
    """Devuelve el estado de la copia de seguridad automática y sus instantáneas."""
    return respaldos.estado()


@aplicacion.post("/api/respaldos/crear")
def crear_respaldo_ahora() -> dict[str, Any]:
    """Sincroniza de inmediato la copia viva y genera una nueva instantánea ``.zip``."""
    repositorio, _ = _repositorio()
    return respaldos.sincronizar(
        repositorio,
        expedientes,
        ruta_plantilla=CONFIGURACION.ruta_plantilla,
        ruta_ipc=CONFIGURACION.ruta_ipc,
        crear_instantanea_zip=True,
    )


@aplicacion.get("/api/respaldos/exportar")
def exportar_respaldo_proyecto() -> Response:
    """Descarga un paquete ``.zip`` completo con la base SQLite, archivos, plantilla y SHA-256."""
    repositorio, _ = _repositorio()
    datos = respaldos.exportar_zip_proyecto(
        repositorio,
        expedientes,
        ruta_plantilla=CONFIGURACION.ruta_plantilla,
        ruta_ipc=CONFIGURACION.ruta_ipc,
    )
    sello = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    nombre = f"respaldo_supervision_cgao_{sello}.zip"
    return Response(
        content=datos,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@aplicacion.get("/api/analisis/{clave}/respaldo.zip")
def exportar_respaldo_contrato(clave: str) -> Response:
    """Descarga un paquete ``.zip`` autocontenido de un contrato puntual."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    ruta_carpeta = expedientes.ruta(carpeta) if carpeta else ""
    datos = respaldos.exportar_zip_contrato(guardado, ruta_carpeta)
    base_nombre = (guardado.numero_proceso or clave).replace("/", "-")
    nombre = f"respaldo_{base_nombre}.zip"
    return Response(
        content=datos,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@aplicacion.post("/api/respaldos/restaurar")
async def restaurar_desde_respaldo(archivo: UploadFile) -> dict[str, Any]:
    """Restaura un proyecto completo o un contrato puntual desde un paquete ``.zip``."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo de respaldo está vacío.")
    repositorio, _ = _repositorio()
    try:
        resultado = respaldos.restaurar_zip(contenido, repositorio, expedientes)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _sincronizar_respaldos(repositorio, crear_instantanea_zip=False)
    return {"restaurado": True, **resultado}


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
        {"uid": usuario.identificador, "rol": usuario.rol}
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


@aplicacion.get("/api/auth/estado")
def estado_autenticacion(peticion: Request) -> dict[str, Any]:
    usuario = _USUARIO_ACTUAL.get()
    google_habilitado = bool(CONFIGURACION.google_client_id and CONFIGURACION.google_client_secret)
    dev_auth_activo = CONFIGURACION.dev_auth and _es_peticion_loopback(peticion)
    return {
        "auth_obligatoria": CONFIGURACION.auth_obligatoria,
        "google_configurado": bool(CONFIGURACION.google_client_id),
        "google_habilitado": google_habilitado,
        "registro_local_habilitado": True,
        "dev_auth_habilitado": dev_auth_activo,
        "perfiles_dev": (
            [
                {"clave": p["clave"], "etiqueta": p["etiqueta"], "rol": p["rol"]}
                for p in PERFILES_DEV_LOCAL
            ]
            if dev_auth_activo
            else []
        ),
        "version_politica": CONFIGURACION.version_politica_datos,
        "autenticado": usuario is not None,
        "usuario": _serializar_usuario(usuario) if usuario is not None else None,
    }


@aplicacion.post("/api/auth/dev/ingresar")
async def ingresar_perfil_dev_local(peticion: Request) -> JSONResponse:
    """Emite sesión real para perfiles locales de prueba bajo candado estricto."""
    if not CONFIGURACION.dev_auth or not _es_peticion_loopback(peticion):
        raise HTTPException(status_code=404, detail="No encontrado.")
    cuerpo = await peticion.json()
    if not isinstance(cuerpo, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    clave_perfil = str(cuerpo.get("perfil") or "").strip().lower()
    perfil = next((p for p in PERFILES_DEV_LOCAL if p["clave"] == clave_perfil), None)
    if perfil is None:
        raise HTTPException(status_code=400, detail="Perfil de desarrollo no reconocido.")

    rol: RolUsuario = "coordinacion" if perfil["rol"] == "coordinacion" else "supervisor"
    ahora = datetime.now(timezone.utc)
    repositorio, _ = _repositorio()
    try:
        usuario = repositorio.registrar_o_actualizar_usuario(
            google_sub=f"dev:{perfil['clave']}",
            correo=perfil["correo"],
            nombre=perfil["nombre"],
            rol_predeterminado=rol,
        )
        if usuario.acepto_datos_en is None:
            usuario = (
                repositorio.registrar_aceptacion_datos(
                    usuario.identificador,
                    CONFIGURACION.version_politica_datos,
                    ahora,
                )
                or usuario
            )
    except RepositorioNoDisponible:
        usuario = _MEMORIA.registrar_o_actualizar_usuario(
            google_sub=f"dev:{perfil['clave']}",
            correo=perfil["correo"],
            nombre=perfil["nombre"],
            rol_predeterminado=rol,
        )
        if usuario.acepto_datos_en is None:
            usuario = (
                _MEMORIA.registrar_aceptacion_datos(
                    usuario.identificador,
                    CONFIGURACION.version_politica_datos,
                    ahora,
                )
                or usuario
            )

    _registrar_evento_auditoria(
        usuario_id=usuario.identificador,
        accion="inicio_sesion_dev",
        recurso_tipo="usuario",
        recurso_id=usuario.identificador,
        propietario_id=usuario.identificador,
        detalle=f"Inicio de sesión en modo desarrollo local ({perfil['clave']}, rol {usuario.rol}).",
    )
    respuesta = JSONResponse({"autenticado": True, "usuario": _serializar_usuario(usuario)})
    _emitir_cookie_sesion(respuesta, usuario)
    return respuesta


@aplicacion.post("/api/auth/registro")
async def registrar_usuario_local(peticion: Request) -> JSONResponse:
    cuerpo = await peticion.json()
    if not isinstance(cuerpo, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    nombre = str(cuerpo.get("nombre") or "").strip()
    if len(nombre) < 3:
        raise HTTPException(
            status_code=400,
            detail="Ingrese su nombre completo (mínimo 3 caracteres).",
        )
    correo = _validar_correo_basico(str(cuerpo.get("correo") or ""))
    clave = str(cuerpo.get("clave") or "")
    error_clave = validar_politica_contrasena(clave)
    if error_clave:
        raise HTTPException(status_code=400, detail=error_clave)
    if cuerpo.get("acepta_politica") is not True:
        raise HTTPException(
            status_code=400,
            detail="Debe aceptar la política de tratamiento de datos personales (Ley 1581 de 2012).",
        )

    clave_hash = cifrar_contrasena(clave)
    rol_asignado: RolUsuario = (
        "coordinacion"
        if correo in CONFIGURACION.correos_coordinacion
        else "supervisor"
    )
    ahora = datetime.now(timezone.utc)
    repositorio, _ = _repositorio()
    try:
        usuario = repositorio.crear_usuario_local(
            correo=correo,
            nombre=nombre,
            clave_hash=clave_hash,
            rol=rol_asignado,
            acepto_datos_en=ahora,
            version_politica=CONFIGURACION.version_politica_datos,
        )
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except RepositorioNoDisponible:
        try:
            usuario = _MEMORIA.crear_usuario_local(
                correo=correo,
                nombre=nombre,
                clave_hash=clave_hash,
                rol=rol_asignado,
                acepto_datos_en=ahora,
                version_politica=CONFIGURACION.version_politica_datos,
            )
        except ValueError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

    _registrar_evento_auditoria(
        usuario_id=usuario.identificador,
        accion="registro_local",
        recurso_tipo="usuario",
        recurso_id=usuario.identificador,
        propietario_id=usuario.identificador,
        detalle=f"Creación de cuenta local ({usuario.rol}) con aceptación Ley 1581.",
    )
    respuesta = JSONResponse(
        {"autenticado": True, "usuario": _serializar_usuario(usuario)},
        status_code=201,
    )
    _emitir_cookie_sesion(respuesta, usuario)
    return respuesta


@aplicacion.post("/api/auth/ingresar")
async def ingresar_usuario_local(peticion: Request) -> JSONResponse:
    cuerpo = await peticion.json()
    if not isinstance(cuerpo, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    correo = _validar_correo_basico(str(cuerpo.get("correo") or ""))
    clave = str(cuerpo.get("clave") or "")
    if not clave:
        raise HTTPException(status_code=400, detail="Ingrese su contraseña.")

    repositorio, _ = _repositorio()
    try:
        usuario = repositorio.obtener_usuario_por_correo(correo)
        clave_hash = (
            repositorio.obtener_clave_hash_usuario(usuario.identificador)
            if usuario is not None
            else ""
        )
    except RepositorioNoDisponible:
        usuario = _MEMORIA.obtener_usuario_por_correo(correo)
        clave_hash = (
            _MEMORIA.obtener_clave_hash_usuario(usuario.identificador)
            if usuario is not None
            else ""
        )

    if usuario is None or not clave_hash or not verificar_contrasena(clave, clave_hash):
        raise HTTPException(
            status_code=401,
            detail="Correo o contraseña incorrectos.",
        )

    ahora = datetime.now(timezone.utc)
    try:
        actualizado = repositorio.registrar_ultimo_acceso(usuario.identificador, ahora) or usuario
        if (
            actualizado.correo.lower() in CONFIGURACION.correos_coordinacion
            and actualizado.rol != "coordinacion"
        ):
            actualizado = (
                repositorio.actualizar_rol_usuario(actualizado.identificador, "coordinacion")
                or actualizado
            )
    except RepositorioNoDisponible:
        actualizado = _MEMORIA.registrar_ultimo_acceso(usuario.identificador, ahora) or usuario
        if (
            actualizado.correo.lower() in CONFIGURACION.correos_coordinacion
            and actualizado.rol != "coordinacion"
        ):
            actualizado = (
                _MEMORIA.actualizar_rol_usuario(actualizado.identificador, "coordinacion")
                or actualizado
            )

    _registrar_evento_auditoria(
        usuario_id=actualizado.identificador,
        accion="inicio_sesion_local",
        recurso_tipo="usuario",
        recurso_id=actualizado.identificador,
        propietario_id=actualizado.identificador,
        detalle=f"Inicio de sesión local ({actualizado.rol}).",
    )
    respuesta = JSONResponse({"autenticado": True, "usuario": _serializar_usuario(actualizado)})
    _emitir_cookie_sesion(respuesta, actualizado)
    return respuesta


@aplicacion.get("/api/auth/google/iniciar")
def iniciar_google_oauth(peticion: Request) -> RedirectResponse:
    verificador, desafio = generar_pkce()
    estado = uuid.uuid4().hex
    try:
        url = _PROVEEDOR_OAUTH.construir_url_autorizacion(
            state=estado,
            code_challenge=desafio,
            redirect_uri=_url_callback_google(peticion),
        )
    except ErrorAutenticacion as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    carga_estado = _GESTOR_SESIONES.firmar(
        {"estado": estado, "verificador": verificador},
        ttl_segundos=600,
    )
    respuesta = RedirectResponse(url=url, status_code=302)
    respuesta.set_cookie(
        key=COOKIE_OAUTH_ESTADO,
        value=carga_estado,
        httponly=True,
        samesite="lax",
        secure=CONFIGURACION.cookie_segura,
        max_age=600,
        path="/",
    )
    return respuesta


@aplicacion.get("/api/auth/google/callback", name="callback_google")
def callback_google(
    peticion: Request,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    if error:
        codigo_error = "google_cancelado" if error == "access_denied" else "google_error"
        respuesta_err = RedirectResponse(
            url=f"/?auth_error={quote(codigo_error)}",
            status_code=302,
        )
        respuesta_err.delete_cookie(COOKIE_OAUTH_ESTADO, path="/")
        return respuesta_err
    cookie_estado = peticion.cookies.get(COOKIE_OAUTH_ESTADO, "")
    datos_estado = _GESTOR_SESIONES.verificar(cookie_estado)
    if not datos_estado or not state or datos_estado.get("estado") != state:
        raise HTTPException(status_code=400, detail="Estado OAuth inválido o vencido.")
    verificador = str(datos_estado.get("verificador") or "")
    if not code or not verificador:
        raise HTTPException(status_code=400, detail="Falta el código de autorización de Google.")

    try:
        identidad = _PROVEEDOR_OAUTH.intercambiar_codigo(
            code=code,
            code_verifier=verificador,
            redirect_uri=_url_callback_google(peticion),
        )
    except ErrorAutenticacion as err:
        raise HTTPException(status_code=401, detail=str(err)) from err

    rol_asignado: RolUsuario = (
        "coordinacion"
        if identidad.correo.lower() in CONFIGURACION.correos_coordinacion
        else "supervisor"
    )
    repositorio, _ = _repositorio()
    try:
        previo = repositorio.obtener_usuario_por_correo(identidad.correo)
    except RepositorioNoDisponible:
        previo = _MEMORIA.obtener_usuario_por_correo(identidad.correo)
    fue_vinculacion = previo is not None and previo.google_sub.startswith("local:")

    try:
        try:
            usuario = repositorio.registrar_o_actualizar_usuario(
                google_sub=identidad.sub,
                correo=identidad.correo,
                nombre=identidad.nombre,
                rol_predeterminado=rol_asignado,
            )
        except RepositorioNoDisponible:
            usuario = _MEMORIA.registrar_o_actualizar_usuario(
                google_sub=identidad.sub,
                correo=identidad.correo,
                nombre=identidad.nombre,
                rol_predeterminado=rol_asignado,
            )
    except ValueError:
        respuesta_conflicto = RedirectResponse(
            url="/?auth_error=cuenta_conflicto",
            status_code=302,
        )
        respuesta_conflicto.delete_cookie(COOKIE_OAUTH_ESTADO, path="/")
        return respuesta_conflicto

    if fue_vinculacion:
        _registrar_evento_auditoria(
            usuario_id=usuario.identificador,
            accion="vincular_google",
            recurso_tipo="usuario",
            recurso_id=usuario.identificador,
            propietario_id=usuario.identificador,
            detalle="Vinculación automática de cuenta local con Google por correo verificado.",
        )

    _registrar_evento_auditoria(
        usuario_id=usuario.identificador,
        accion="inicio_sesion",
        recurso_tipo="usuario",
        recurso_id=usuario.identificador,
        propietario_id=usuario.identificador,
        detalle=f"Inicio de sesión con Google ({usuario.rol}).",
    )

    respuesta = RedirectResponse(url="/", status_code=302)
    respuesta.delete_cookie(COOKIE_OAUTH_ESTADO, path="/")
    _emitir_cookie_sesion(respuesta, usuario)
    return respuesta


@aplicacion.post("/api/auth/aceptar-politica")
def aceptar_politica_datos() -> dict[str, Any]:
    usuario = _USUARIO_ACTUAL.get()
    if usuario is None:
        raise HTTPException(status_code=401, detail="Debe iniciar sesión para aceptar la política.")
    ahora = datetime.now(timezone.utc)
    repositorio, _ = _repositorio()
    try:
        actualizado = repositorio.registrar_aceptacion_datos(
            usuario.identificador, CONFIGURACION.version_politica_datos, ahora
        )
    except RepositorioNoDisponible:
        actualizado = _MEMORIA.registrar_aceptacion_datos(
            usuario.identificador, CONFIGURACION.version_politica_datos, ahora
        )
    if actualizado is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    _registrar_evento_auditoria(
        usuario_id=usuario.identificador,
        accion="aceptar_politica_datos",
        recurso_tipo="politica_ley_1581",
        recurso_id=CONFIGURACION.version_politica_datos,
        propietario_id=usuario.identificador,
        detalle="Aceptación expresa de tratamiento de datos personales (Ley 1581 de 2012).",
    )
    return {"aceptado": True, "usuario": _serializar_usuario(actualizado)}


@aplicacion.post("/api/auth/cerrar")
def cerrar_sesion() -> JSONResponse:
    respuesta = JSONResponse({"cerrado": True})
    respuesta.delete_cookie(COOKIE_SESION, path="/")
    respuesta.delete_cookie(COOKIE_OAUTH_ESTADO, path="/")
    return respuesta


@aplicacion.get("/api/auditoria")
def consultar_auditoria(limite: int = 100) -> dict[str, Any]:
    _exigir_coordinacion()
    repositorio, _ = _repositorio()
    limite_seguro = max(1, min(int(limite), 500))
    try:
        eventos = repositorio.listar_auditoria(limite=limite_seguro)
    except RepositorioNoDisponible:
        eventos = _MEMORIA.listar_auditoria(limite=limite_seguro)
    return {"eventos": [a_dict(e) for e in eventos]}


@aplicacion.get("/api/usuarios")
def listar_usuarios_sistema(limite: int = 200) -> dict[str, Any]:
    _exigir_coordinacion()
    repositorio, _ = _repositorio()
    limite_seguro = max(1, min(int(limite), 500))
    try:
        usuarios = repositorio.listar_usuarios(limite=limite_seguro)
    except RepositorioNoDisponible:
        usuarios = _MEMORIA.listar_usuarios(limite=limite_seguro)
    return {"usuarios": [_serializar_usuario(u) for u in usuarios]}


@aplicacion.post("/api/usuarios")
async def crear_usuario_coordinacion(peticion: Request) -> JSONResponse:
    actor = _exigir_coordinacion()
    cuerpo = await peticion.json()
    if not isinstance(cuerpo, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    nombre = str(cuerpo.get("nombre") or "").strip()
    if len(nombre) < 3:
        raise HTTPException(
            status_code=400,
            detail="Ingrese el nombre completo del usuario (mínimo 3 caracteres).",
        )
    correo = _validar_correo_basico(str(cuerpo.get("correo") or ""))
    clave = str(cuerpo.get("clave") or "")
    error_clave = validar_politica_contrasena(clave)
    if error_clave:
        raise HTTPException(status_code=400, detail=error_clave)
    rol_raw = str(cuerpo.get("rol") or "supervisor").strip().lower()
    if rol_raw not in {"supervisor", "coordinacion"}:
        raise HTTPException(status_code=400, detail="Rol no válido. Use supervisor o coordinacion.")
    rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"

    clave_hash = cifrar_contrasena(clave)
    repositorio, _ = _repositorio()
    try:
        nuevo = repositorio.crear_usuario_local(
            correo=correo,
            nombre=nombre,
            clave_hash=clave_hash,
            rol=rol,
            acepto_datos_en=None,
            version_politica="",
        )
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except RepositorioNoDisponible:
        try:
            nuevo = _MEMORIA.crear_usuario_local(
                correo=correo,
                nombre=nombre,
                clave_hash=clave_hash,
                rol=rol,
                acepto_datos_en=None,
                version_politica="",
            )
        except ValueError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err

    _registrar_evento_auditoria(
        usuario_id=actor.identificador if actor is not None else "local",
        accion="crear_usuario",
        recurso_tipo="usuario",
        recurso_id=nuevo.identificador,
        propietario_id=nuevo.identificador,
        detalle=f"Usuario local creado por coordinación ({nuevo.correo}, rol {nuevo.rol}).",
    )
    return JSONResponse({"usuario": _serializar_usuario(nuevo)}, status_code=201)


@aplicacion.patch("/api/usuarios/{usuario_id}/rol")
async def actualizar_rol_usuario_coordinacion(
    usuario_id: str, peticion: Request
) -> dict[str, Any]:
    actor = _exigir_coordinacion()
    cuerpo = await peticion.json()
    if not isinstance(cuerpo, dict):
        raise HTTPException(status_code=400, detail="Solicitud inválida.")
    rol_raw = str(cuerpo.get("rol") or "").strip().lower()
    if rol_raw not in {"supervisor", "coordinacion"}:
        raise HTTPException(status_code=400, detail="Rol no válido. Use supervisor o coordinacion.")
    rol: RolUsuario = "coordinacion" if rol_raw == "coordinacion" else "supervisor"
    repositorio, _ = _repositorio()
    try:
        actualizado = repositorio.actualizar_rol_usuario(usuario_id, rol)
    except RepositorioNoDisponible:
        actualizado = _MEMORIA.actualizar_rol_usuario(usuario_id, rol)
    if actualizado is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    _registrar_evento_auditoria(
        usuario_id=actor.identificador if actor is not None else "local",
        accion="cambiar_rol_usuario",
        recurso_tipo="usuario",
        recurso_id=actualizado.identificador,
        propietario_id=actualizado.identificador,
        detalle=f"Cambio de rol a {actualizado.rol} para {actualizado.correo}.",
    )
    return {"usuario": _serializar_usuario(actualizado)}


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


_CANDADO_ENTREGAS = threading.RLock()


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


@aplicacion.get("/api/analisis/{clave}/entrega")
def obtener_entrega(clave: str, peticion: Request) -> dict[str, Any]:
    """Devuelve la lista de verificación de entrega del contrato."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        guardado, aviso = _asegurar_entrega_al_dia(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/sincronizar")
def sincronizar_entrega(clave: str, peticion: Request) -> dict[str, Any]:
    """Sincroniza los ítems del contrato y adiciones preservando chulos y evidencias."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        guardado.verificacion_entrega = _sincronizar_entrega_de(guardado)
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/elementos")
async def crear_elemento_entrega(clave: str, peticion: Request) -> dict[str, Any]:
    """Agrega un elemento manual a la lista de verificación."""
    datos = await peticion.json()
    descripcion = str(datos.get("descripcion") or "")
    unidad = str(datos.get("unidad") or "")
    cantidad_raw = datos.get("cantidad_contratada")
    cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(1)
    if cantidad is None:
        raise HTTPException(status_code=400, detail="La cantidad contratada no es válida.")
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        if guardado.verificacion_entrega.cerrada:
            raise HTTPException(
                status_code=409,
                detail="La verificación de entrega ya está cerrada y no admite nuevos elementos.",
            )
        ahora = datetime.now(timezone.utc)
        try:
            guardado.verificacion_entrega = agregar_elemento_manual(
                guardado.verificacion_entrega,
                identificador=f"m-{uuid.uuid4().hex[:8]}",
                descripcion=descripcion,
                unidad=unidad,
                cantidad_contratada=cantidad,
                ahora=ahora,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.put("/api/analisis/{clave}/entrega/elementos/{elemento_id}")
async def actualizar_elemento_entrega(
    clave: str, elemento_id: str, peticion: Request
) -> dict[str, Any]:
    """Edita la descripción, unidad o cantidad de un elemento agregado manualmente."""
    datos = await peticion.json()
    descripcion = str(datos.get("descripcion") or "")
    unidad = str(datos.get("unidad") or "")
    cantidad_raw = datos.get("cantidad_contratada")
    cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(1)
    if cantidad is None:
        raise HTTPException(status_code=400, detail="La cantidad contratada no es válida.")
    if "clasificacion_bien" in datos:
        clasif = str(datos.get("clasificacion_bien") or "consumo").strip().lower()
        if clasif not in ("consumo", "devolutivo"):
            raise HTTPException(
                status_code=400,
                detail="La clasificación del bien debe ser 'consumo' o 'devolutivo'.",
            )
    else:
        clasif = None
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        if guardado.verificacion_entrega.cerrada:
            raise HTTPException(
                status_code=409,
                detail="La verificación de entrega ya está cerrada.",
            )
        ahora = datetime.now(timezone.utc)
        if clasif is not None and not descripcion.strip():
            from dataclasses import replace as dc_replace

            actuales = list(guardado.verificacion_entrega.elementos)
            encontrado = False
            for idx, elem in enumerate(actuales):
                if elem.identificador == elemento_id:
                    actuales[idx] = dc_replace(elem, clasificacion_bien=clasif)
                    encontrado = True
                    break
            if not encontrado:
                raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
            guardado.verificacion_entrega = dc_replace(
                guardado.verificacion_entrega, elementos=tuple(actuales), actualizado_en=ahora
            )
        else:
            try:
                guardado.verificacion_entrega = editar_elemento_manual(
                    guardado.verificacion_entrega,
                    elemento_id,
                    descripcion=descripcion,
                    unidad=unidad,
                    cantidad_contratada=cantidad,
                    ahora=ahora,
                )
            except KeyError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            if clasif is not None:
                from dataclasses import replace as dc_replace

                guardado.verificacion_entrega = dc_replace(
                    guardado.verificacion_entrega,
                    elementos=tuple(
                        dc_replace(e, clasificacion_bien=clasif) if e.identificador == elemento_id else e
                        for e in guardado.verificacion_entrega.elementos
                    ),
                )
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.delete("/api/analisis/{clave}/entrega/elementos/{elemento_id}")
def borrar_elemento_entrega(
    clave: str, elemento_id: str, peticion: Request
) -> dict[str, Any]:
    """Elimina un elemento manual y sus archivos de evidencia en disco."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        if guardado.verificacion_entrega.cerrada:
            raise HTTPException(
                status_code=409,
                detail="La verificación de entrega ya está cerrada.",
            )
        ahora = datetime.now(timezone.utc)
        try:
            nueva, retirado = eliminar_elemento_manual(
                guardado.verificacion_entrega, elemento_id, ahora=ahora
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        carpeta = guardado.metadatos.get("carpeta", "")
        if carpeta and expedientes.existe(carpeta):
            for ev in retirado.evidencias:
                eliminar_archivo_evidencia(expedientes, carpeta, ev.archivo)
        guardado.verificacion_entrega = nueva
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


def _aplicar_verificacion_datos(
    guardado: AnalisisGuardado,
    elemento_id: str,
    datos: dict[str, Any],
    *,
    verificador: str,
    via_publica: bool,
) -> None:
    estado_bruto = datos.get("estado")
    estado_obj: EstadoElementoEntrega | None = None
    if estado_bruto not in (None, ""):
        try:
            estado_obj = EstadoElementoEntrega(str(estado_bruto).strip().lower())
        except ValueError as error:
            raise HTTPException(status_code=400, detail="El estado indicado no es válido.") from error

    cantidad_raw = datos.get("cantidad_recibida")
    cantidad_recibida: Decimal | None = None
    if cantidad_raw not in (None, ""):
        cantidad_recibida = a_decimal(cantidad_raw)
        if cantidad_recibida is None:
            raise HTTPException(status_code=400, detail="La cantidad recibida no es válida.")

    observacion = datos.get("observacion")
    obs_texto = str(observacion) if observacion is not None else None
    ahora = datetime.now(timezone.utc)
    try:
        guardado.verificacion_entrega = registrar_verificacion_elemento(
            guardado.verificacion_entrega,
            elemento_id,
            estado=estado_obj,
            cantidad_recibida=cantidad_recibida,
            observacion=obs_texto,
            verificador=verificador,
            ahora=ahora,
            via_publica=via_publica,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409 if "cerrada" in str(error) else 400, detail=str(error)) from error


@aplicacion.patch("/api/analisis/{clave}/entrega/elementos/{elemento_id}/verificar")
async def verificar_elemento_supervisor(
    clave: str, elemento_id: str, peticion: Request
) -> dict[str, Any]:
    """Registra el chulo, cantidad recibida o nota de un elemento como supervisor."""
    datos = await peticion.json()
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        verificador = str(datos.get("verificado_por") or "").strip() or _nombre_supervisor_defecto(
            guardado
        )
        _aplicar_verificacion_datos(
            guardado, elemento_id, datos, verificador=verificador, via_publica=False
        )
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/elementos/{elemento_id}/evidencias")
async def subir_evidencias_supervisor(
    clave: str,
    elemento_id: str,
    peticion: Request,
    archivos: list[UploadFile] = File(...),
    nota: str = Form(""),
    subido_por: str = Form(""),
    recibida_id: str = Form(""),
    asociar_recibida: str = Form("1"),
) -> dict[str, Any]:
    """Adjunta una o varias fotos o soportes PDF a un elemento."""
    if not archivos:
        raise HTTPException(status_code=400, detail="Selecciona al menos una foto o archivo.")
    leidos: list[tuple[str, bytes, str]] = []
    for archivo in archivos:
        leidos.append(
            (archivo.filename or "evidencia.jpg", await archivo.read(), archivo.content_type or "")
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        if guardado.verificacion_entrega.cerrada:
            raise HTTPException(
                status_code=409,
                detail="La verificación de entrega ya está cerrada y no admite más evidencias.",
            )
        if not any(e.identificador == elemento_id for e in guardado.verificacion_entrega.elementos):
            raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
        carpeta = _carpeta_del_analisis(guardado)
        ahora = datetime.now(timezone.utc)
        autor = subido_por.strip() or _nombre_supervisor_defecto(guardado)

        rec_objetivo = recibida_id.strip()
        if not rec_objetivo:
            activa = recibida_en_curso(guardado.verificacion_entrega)
            if activa is not None:
                rec_objetivo = activa.identificador
            elif asociar_recibida.strip().lower() not in {"0", "false", "no"}:
                try:
                    guardado.verificacion_entrega, activa = asegurar_recibida_en_curso(
                        guardado.verificacion_entrega,
                        recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
                        recibido_por=autor,
                        via_publica=False,
                        recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                        ahora=ahora,
                    )
                    rec_objetivo = activa.identificador
                except ValueError as error:
                    raise HTTPException(status_code=409, detail=str(error)) from error

        for nombre, contenido, mime in leidos:
            try:
                evidencia = guardar_archivo_evidencia(
                    expedientes,
                    carpeta,
                    elemento_id=elemento_id,
                    nombre_original=nombre,
                    contenido=contenido,
                    tipo_mime=mime,
                    ahora=ahora,
                    verificador=autor,
                    via_publica=False,
                    nota=nota,
                    recibida_id=rec_objetivo,
                )
                guardado.verificacion_entrega = agregar_evidencia_elemento(
                    guardado.verificacion_entrega, elemento_id, evidencia, ahora=ahora
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.delete(
    "/api/analisis/{clave}/entrega/elementos/{elemento_id}/evidencias/{evidencia_id}"
)
def borrar_evidencia_supervisor(
    clave: str, elemento_id: str, evidencia_id: str, peticion: Request
) -> dict[str, Any]:
    """Elimina una evidencia de un elemento (solo disponible para el supervisor)."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        ahora = datetime.now(timezone.utc)
        try:
            nueva, eliminada = eliminar_evidencia_elemento(
                guardado.verificacion_entrega, elemento_id, evidencia_id, ahora=ahora
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        carpeta = guardado.metadatos.get("carpeta", "")
        if carpeta and expedientes.existe(carpeta):
            eliminar_archivo_evidencia(expedientes, carpeta, eliminada.archivo)
        guardado.verificacion_entrega = nueva
        aviso = _persistir(guardado)
        _registrar_evento_auditoria(
            usuario_id=_usuario_actual_id(),
            accion="eliminar_evidencia_entrega",
            recurso_tipo="entrega",
            recurso_id=guardado.identificador,
            propietario_id=guardado.usuario_id,
            detalle=f"Evidencia {eliminada.archivo} eliminada del elemento {elemento_id}.",
        )
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.get("/api/analisis/{clave}/entrega/evidencias/{archivo}")
async def obtener_archivo_evidencia_supervisor(
    clave: str, archivo: str, descargar: bool = False
) -> FileResponse:
    """Entrega una foto o soporte de entrega del contrato al supervisor."""
    guardado = _buscar(clave)
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
    try:
        ruta = ruta_archivo_evidencia(expedientes, carpeta, archivo)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not os.path.isfile(ruta):
        raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
    return FileResponse(
        ruta,
        media_type=_media_type_archivo(ruta),
        filename=os.path.basename(ruta),
        content_disposition_type="attachment" if descargar else "inline",
        headers=_CABECERAS_ARCHIVO_ORIGINAL,
    )


@aplicacion.post("/api/analisis/{clave}/entrega/enlace")
async def gestionar_enlace_entrega(clave: str, peticion: Request) -> dict[str, Any]:
    """Activa, desactiva o regenera el enlace público y permite cerrar o reabrir la recepción."""
    datos = await peticion.json()
    activo = datos.get("activo")
    regenerar = bool(datos.get("regenerar"))
    cerrada = datos.get("cerrada")

    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        actual = guardado.verificacion_entrega
        token = actual.token_publico
        if regenerar or (activo is True and not token):
            token = secrets.token_urlsafe(24)
        ahora = datetime.now(timezone.utc)
        responsable = _nombre_supervisor_defecto(guardado)
        try:
            guardado.verificacion_entrega = configurar_enlace_publico(
                actual,
                activo=bool(activo) if activo is not None else None,
                token=token,
                cerrada=bool(cerrada) if cerrada is not None else None,
                responsable=responsable,
                ahora=ahora,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        aviso = _persistir(guardado)
        _registrar_evento_auditoria(
            usuario_id=_usuario_actual_id(),
            accion="configurar_enlace_entrega",
            recurso_tipo="entrega",
            recurso_id=guardado.identificador,
            propietario_id=guardado.usuario_id,
            detalle=(
                f"activo={guardado.verificacion_entrega.enlace_publico_activo}, "
                f"cerrada={guardado.verificacion_entrega.cerrada}, regenerar={regenerar}"
            ),
        )
        return _serializar_entrega_privada(guardado, peticion, aviso)


def _aplicar_partida_recibida(
    guardado: AnalisisGuardado,
    datos: dict[str, Any],
    *,
    verificador: str,
    via_publica: bool,
) -> None:
    elemento_id = str(datos.get("elemento_id") or "").strip()
    if not elemento_id:
        raise HTTPException(status_code=400, detail="Debes indicar el elemento a recibir.")
    cantidad_raw = datos.get("cantidad")
    cantidad = a_decimal(cantidad_raw) if cantidad_raw not in (None, "") else Decimal(0)
    if cantidad is None:
        raise HTTPException(status_code=400, detail="La cantidad ingresada no es válida.")
    observacion = datos.get("observacion")
    obs_texto = str(observacion) if observacion is not None else None
    permitir_excedente = bool(datos.get("permitir_excedente"))
    ahora = datetime.now(timezone.utc)
    try:
        guardado.verificacion_entrega = registrar_partida_recibida(
            guardado.verificacion_entrega,
            elemento_id,
            cantidad=cantidad,
            observacion=obs_texto,
            verificador=verificador,
            via_publica=via_publica,
            permitir_excedente=permitir_excedente,
            recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
            recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
            ahora=ahora,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        mensaje = str(error)
        codigo = 409 if ("cerrada" in mensaje or "supera lo contratado" in mensaje) else 400
        raise HTTPException(status_code=codigo, detail=mensaje) from error


def _aplicar_finalizacion_recibida(
    guardado: AnalisisGuardado,
    datos: dict[str, Any],
    *,
    verificador_defecto: str,
) -> None:
    actual = recibida_en_curso(guardado.verificacion_entrega)
    if actual is None:
        raise HTTPException(status_code=400, detail="No hay una recibida en curso para finalizar.")

    carpeta = _carpeta_del_analisis(guardado)
    firma_recibe_archivo: str | None = None
    firma_entrega_archivo: str | None = None
    firma_recibe_url = str(datos.get("firma_recibe_data_url") or "").strip()
    firma_entrega_url = str(datos.get("firma_entrega_data_url") or "").strip()

    try:
        if firma_recibe_url:
            firma_recibe_archivo = guardar_firma_data_url(
                expedientes,
                carpeta,
                recibida_id=actual.identificador,
                rol="recibe",
                data_url=firma_recibe_url,
            )
        if firma_entrega_url:
            firma_entrega_archivo = guardar_firma_data_url(
                expedientes,
                carpeta,
                recibida_id=actual.identificador,
                rol="entrega",
                data_url=firma_entrega_url,
            )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    recibido_por = datos.get("recibido_por")
    entregado_por = datos.get("entregado_por")
    numero_remision = datos.get("numero_remision")
    observacion = datos.get("observacion")
    recibe_final = (
        str(recibido_por)
        if recibido_por not in (None, "")
        else (actual.recibido_por or verificador_defecto)
    )
    ahora = datetime.now(timezone.utc)
    try:
        guardado.verificacion_entrega = finalizar_recibida(
            guardado.verificacion_entrega,
            actual.identificador,
            recibido_por=recibe_final,
            entregado_por=str(entregado_por) if entregado_por is not None else None,
            numero_remision=str(numero_remision) if numero_remision is not None else None,
            observacion=str(observacion) if observacion is not None else None,
            firma_recibe_archivo=firma_recibe_archivo,
            firma_entrega_archivo=firma_entrega_archivo,
            ahora=ahora,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        mensaje = str(error)
        raise HTTPException(status_code=409 if "cerrada" in mensaje else 400, detail=mensaje) from error


@aplicacion.get("/api/analisis/{clave}/entrega/qr.svg")
def obtener_qr_entrega(clave: str, peticion: Request) -> Response:
    """Devuelve el código QR en SVG del enlace público de verificación."""
    guardado = _buscar(clave)
    token = guardado.verificacion_entrega.token_publico.strip()
    if not guardado.verificacion_entrega.enlace_publico_activo or not token:
        raise HTTPException(
            status_code=404,
            detail="Activa primero el enlace público para generar el código QR.",
        )
    url_publica = f"{_base_url_publica(peticion)}/verificar/{token}"
    svg = generar_qr_svg(url_publica)
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


@aplicacion.post("/api/analisis/{clave}/entrega/recibidas")
async def asegurar_o_actualizar_recibida_supervisor(
    clave: str, peticion: Request
) -> dict[str, Any]:
    """Abre la recibida en curso o actualiza su cabecera desde la vista del supervisor."""
    datos = await peticion.json()
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        ahora = datetime.now(timezone.utc)
        recibido_por = str(datos.get("recibido_por") or "").strip() or _nombre_supervisor_defecto(
            guardado
        )
        try:
            guardado.verificacion_entrega, _ = asegurar_recibida_en_curso(
                guardado.verificacion_entrega,
                recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
                recibido_por=recibido_por,
                entregado_por=str(datos.get("entregado_por") or ""),
                numero_remision=str(datos.get("numero_remision") or ""),
                observacion=str(datos.get("observacion") or ""),
                via_publica=False,
                recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                ahora=ahora,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.patch("/api/analisis/{clave}/entrega/recibidas/partida")
async def registrar_partida_supervisor(clave: str, peticion: Request) -> dict[str, Any]:
    """Registra la cantidad recibida de un elemento dentro de la recibida en curso."""
    datos = await peticion.json()
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        verificador = str(datos.get("verificado_por") or "").strip() or _nombre_supervisor_defecto(
            guardado
        )
        _aplicar_partida_recibida(guardado, datos, verificador=verificador, via_publica=False)
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/recibidas/finalizar")
async def finalizar_recibida_supervisor(clave: str, peticion: Request) -> dict[str, Any]:
    """Sella la recibida en curso con firmas opcionales y habilita la siguiente visita."""
    datos = await peticion.json()
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        _aplicar_finalizacion_recibida(
            guardado, datos, verificador_defecto=_nombre_supervisor_defecto(guardado)
        )
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/recibidas/{recibida_id}/reabrir")
def reabrir_recibida_supervisor(
    clave: str, recibida_id: str, peticion: Request
) -> dict[str, Any]:
    """Reabre una recibida finalizada para corregir cantidades o fotos."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        ahora = datetime.now(timezone.utc)
        try:
            guardado.verificacion_entrega = reabrir_recibida(
                guardado.verificacion_entrega, recibida_id, ahora=ahora
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.post("/api/analisis/{clave}/entrega/recibidas/{recibida_id}/anular")
async def anular_recibida_supervisor(
    clave: str, recibida_id: str, peticion: Request
) -> dict[str, Any]:
    """Anula una recibida y recalcula el acumulado de los elementos."""
    cuerpo = await peticion.body()
    datos = json.loads(cuerpo) if cuerpo else {}
    motivo = str(datos.get("motivo") or "")
    with _CANDADO_ENTREGAS:
        guardado = _buscar(clave)
        ahora = datetime.now(timezone.utc)
        try:
            guardado.verificacion_entrega = anular_recibida(
                guardado.verificacion_entrega,
                recibida_id,
                motivo=motivo,
                responsable=_nombre_supervisor_defecto(guardado),
                ahora=ahora,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        aviso = _persistir(guardado)
        return _serializar_entrega_privada(guardado, peticion, aviso)


@aplicacion.get("/api/analisis/{clave}/entrega/evidencias.zip")
def descargar_zip_entrega(clave: str) -> Response:
    """Descarga un paquete ZIP con el manifiesto y todas las evidencias de entrega."""
    guardado = _buscar(clave)
    carpeta = _carpeta_del_analisis(guardado)
    contenido = generar_zip_evidencias(guardado, expedientes, carpeta)
    nombre_base = nombre_seguro(guardado.numero_proceso or guardado.identificador)
    return Response(
        content=contenido,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="evidencias_{nombre_base}.zip"'},
    )


@aplicacion.get("/api/analisis/{clave}/entrega/acta.docx")
def descargar_acta_entrega_docx(
    clave: str, recibida_id: str = "", incluir_fotos: bool = True
) -> Response:
    """Genera y descarga el acta de entrega en Word (acumulada o por recibida)."""
    guardado = _buscar(clave)
    carpeta = _carpeta_del_analisis(guardado)
    try:
        contenido = generar_acta_entrega_docx(
            guardado,
            expedientes,
            carpeta,
            recibida_id=recibida_id.strip() or None,
            incluir_fotos=incluir_fotos,
            generado_en=_ahora_utc(),
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    nombre_base = nombre_seguro(guardado.numero_proceso or guardado.identificador)
    sufijo = f"_{nombre_seguro(recibida_id)}" if recibida_id.strip() else ""
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="acta_entrega_{nombre_base}{sufijo}.docx"'
        },
    )


@aplicacion.get("/api/analisis/{clave}/entrega/reporte", response_class=HTMLResponse)
def ver_reporte_entrega_supervisor(
    clave: str,
    recibida_id: str = "",
    incluir_fotos: bool = True,
    columnas: str = "esencial",
) -> HTMLResponse:
    """Entrega la vista imprimible (HTML / PDF) del reporte acumulado o de una recibida."""
    with _CANDADO_ENTREGAS:
        guardado, _ = _asegurar_entrega_al_dia(_buscar(clave))
    try:
        pagina = generar_reporte_html_entrega(
            guardado,
            recibida_id=recibida_id.strip() or None,
            url_base_evidencias=f"/api/analisis/{quote(guardado.identificador)}/entrega/evidencias",
            url_base_reporte=f"/api/analisis/{quote(guardado.identificador)}/entrega/reporte",
            url_retorno="/#/entrega",
            incluir_fotos=incluir_fotos,
            columnas=columnas,
            generado_en=_ahora_utc(),
            huella_recursos=version_de_recursos(),
            commit=CONFIGURACION.commit or "desconocida",
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return HTMLResponse(pagina, headers={"Cache-Control": "no-cache"})


@aplicacion.get("/verificar/{token}", response_class=HTMLResponse)
def pagina_verificacion_publica(token: str) -> HTMLResponse:
    """Entrega la vista minimalista y móvil-primera para verificar entregas mediante enlace público."""
    # El escape del token lo hace el autoescape de Jinja, que también cubre las comillas.
    return _pagina("verificar_entrega.html", token_entrega=token)


@aplicacion.get("/verificar/{token}/reporte", response_class=HTMLResponse)
def ver_reporte_entrega_publico(
    token: str,
    recibida_id: str = "",
    incluir_fotos: bool = True,
    columnas: str = "esencial",
) -> HTMLResponse:
    """Entrega la vista imprimible del reporte de lo recibido desde el enlace público."""
    with _CANDADO_ENTREGAS:
        guardado, _ = _asegurar_entrega_al_dia(_buscar_por_token_entrega(token))
    limpio = token.strip()
    try:
        pagina = generar_reporte_html_entrega(
            guardado,
            recibida_id=recibida_id.strip() or None,
            url_base_evidencias=f"/api/publico/entregas/{quote(limpio)}/evidencias",
            url_base_reporte=f"/verificar/{quote(limpio)}/reporte",
            url_retorno=f"/verificar/{quote(limpio)}",
            incluir_fotos=incluir_fotos,
            columnas=columnas,
            generado_en=_ahora_utc(),
            huella_recursos=version_de_recursos(),
            commit=CONFIGURACION.commit or "desconocida",
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return HTMLResponse(pagina, headers={"Cache-Control": "no-cache"})


@aplicacion.get("/api/publico/entregas/{token}")
def obtener_entrega_publica(token: str) -> dict[str, Any]:
    """Entrega el estado de verificación del contrato asociado al token público."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        guardado, _ = _asegurar_entrega_al_dia(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.post("/api/publico/entregas/{token}/recibidas")
async def asegurar_o_actualizar_recibida_publica(
    token: str, peticion: Request
) -> dict[str, Any]:
    """Abre o actualiza la recibida en curso desde el celular en sitio."""
    datos = await peticion.json()
    recibido_por = colapsar_espacios(str(datos.get("recibido_por") or ""))
    if not recibido_por:
        raise HTTPException(
            status_code=400,
            detail="Escribe tu nombre antes de iniciar o actualizar la recibida.",
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        ahora = datetime.now(timezone.utc)
        try:
            guardado.verificacion_entrega, _ = asegurar_recibida_en_curso(
                guardado.verificacion_entrega,
                recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
                recibido_por=recibido_por,
                entregado_por=str(datos.get("entregado_por") or ""),
                numero_remision=str(datos.get("numero_remision") or ""),
                observacion=str(datos.get("observacion") or ""),
                via_publica=True,
                recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                ahora=ahora,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.patch("/api/publico/entregas/{token}/recibidas/partida")
async def registrar_partida_publica(token: str, peticion: Request) -> dict[str, Any]:
    """Registra una cantidad parcial o total en la recibida en curso desde el enlace público."""
    datos = await peticion.json()
    verificador = colapsar_espacios(str(datos.get("verificado_por") or ""))
    if not verificador:
        raise HTTPException(
            status_code=400,
            detail="Escribe tu nombre antes de registrar la entrega.",
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        _aplicar_partida_recibida(guardado, datos, verificador=verificador, via_publica=True)
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.post("/api/publico/entregas/{token}/recibidas/finalizar")
async def finalizar_recibida_publica(token: str, peticion: Request) -> dict[str, Any]:
    """Sella la recibida en curso desde el celular en sitio, incluyendo firmas táctiles."""
    datos = await peticion.json()
    recibido_por = colapsar_espacios(str(datos.get("recibido_por") or ""))
    if not recibido_por:
        raise HTTPException(
            status_code=400,
            detail="Escribe el nombre de quien recibe antes de finalizar.",
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        _aplicar_finalizacion_recibida(guardado, datos, verificador_defecto=recibido_por)
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.patch("/api/publico/entregas/{token}/elementos/{elemento_id}/verificar")
async def verificar_elemento_publico(
    token: str, elemento_id: str, peticion: Request
) -> dict[str, Any]:
    """Permite a cualquier persona con el enlace público chulear o anotar un elemento."""
    datos = await peticion.json()
    verificador = colapsar_espacios(str(datos.get("verificado_por") or ""))
    if not verificador:
        raise HTTPException(
            status_code=400,
            detail="Escribe tu nombre antes de registrar la verificación.",
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        _aplicar_verificacion_datos(
            guardado, elemento_id, datos, verificador=verificador, via_publica=True
        )
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.post("/api/publico/entregas/{token}/elementos/{elemento_id}/evidencias")
async def subir_evidencia_publica(
    token: str,
    elemento_id: str,
    archivos: list[UploadFile] = File(...),
    nota: str = Form(""),
    subido_por: str = Form(""),
) -> dict[str, Any]:
    """Permite adjuntar una o varias fotos o soportes PDF desde el enlace público."""
    autor = colapsar_espacios(subido_por)
    if not autor:
        raise HTTPException(
            status_code=400,
            detail="Escribe tu nombre antes de subir una evidencia.",
        )
    if not archivos:
        raise HTTPException(status_code=400, detail="Selecciona al menos una foto o archivo.")
    leidos: list[tuple[str, bytes, str]] = []
    for archivo in archivos:
        leidos.append(
            (archivo.filename or "evidencia.jpg", await archivo.read(), archivo.content_type or "")
        )
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        if guardado.verificacion_entrega.cerrada:
            raise HTTPException(
                status_code=409,
                detail="La verificación de entrega ya fue cerrada por el supervisor.",
            )
        if not any(e.identificador == elemento_id for e in guardado.verificacion_entrega.elementos):
            raise HTTPException(status_code=404, detail="No existe el elemento indicado.")
        carpeta = _carpeta_del_analisis(guardado)
        ahora = datetime.now(timezone.utc)
        try:
            guardado.verificacion_entrega, activa = asegurar_recibida_en_curso(
                guardado.verificacion_entrega,
                recibida_id=f"rec-{uuid.uuid4().hex[:8]}",
                recibido_por=autor,
                via_publica=True,
                recibida_legado_id=f"rec-{uuid.uuid4().hex[:8]}",
                ahora=ahora,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

        for nombre, contenido, mime in leidos:
            try:
                evidencia = guardar_archivo_evidencia(
                    expedientes,
                    carpeta,
                    elemento_id=elemento_id,
                    nombre_original=nombre,
                    contenido=contenido,
                    tipo_mime=mime,
                    ahora=ahora,
                    verificador=autor,
                    via_publica=True,
                    nota=nota,
                    recibida_id=activa.identificador,
                )
                guardado.verificacion_entrega = agregar_evidencia_elemento(
                    guardado.verificacion_entrega, elemento_id, evidencia, ahora=ahora
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.delete("/api/publico/entregas/{token}/elementos/{elemento_id}/evidencias/{evidencia_id}")
def borrar_evidencia_publica(
    token: str, elemento_id: str, evidencia_id: str
) -> dict[str, Any]:
    """Permite borrar fotos borrosas únicamente mientras la recibida siga en curso."""
    with _CANDADO_ENTREGAS:
        guardado = _buscar_por_token_entrega(token)
        activa = recibida_en_curso(guardado.verificacion_entrega)
        if activa is None:
            raise HTTPException(
                status_code=409,
                detail="Solo se pueden eliminar fotos de una recibida que aún está en curso.",
            )
        ahora = datetime.now(timezone.utc)
        try:
            nueva, eliminada = eliminar_evidencia_elemento(
                guardado.verificacion_entrega,
                elemento_id,
                evidencia_id,
                solo_recibida_id=activa.identificador,
                ahora=ahora,
            )
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        carpeta = guardado.metadatos.get("carpeta", "")
        if carpeta and expedientes.existe(carpeta):
            eliminar_archivo_evidencia(expedientes, carpeta, eliminada.archivo)
        guardado.verificacion_entrega = nueva
        _persistir(guardado)
        return _serializar_entrega_publica(guardado)


@aplicacion.get("/api/publico/entregas/{token}/evidencias/{archivo}")
async def obtener_archivo_evidencia_publica(
    token: str, archivo: str, descargar: bool = False
) -> FileResponse:
    """Sirve una foto, firma o soporte de entrega únicamente si pertenece al contrato del token."""
    guardado = _buscar_por_token_entrega(token)
    permitidos = {
        ev.archivo
        for elem in guardado.verificacion_entrega.elementos
        for ev in elem.evidencias
    }
    for rec in guardado.verificacion_entrega.recibidas:
        if rec.firma_recibe_archivo:
            permitidos.add(rec.firma_recibe_archivo)
        if rec.firma_entrega_archivo:
            permitidos.add(rec.firma_entrega_archivo)
    if archivo not in permitidos:
        raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
    carpeta = guardado.metadatos.get("carpeta", "")
    if not carpeta or not expedientes.existe(carpeta):
        raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
    try:
        ruta = ruta_archivo_evidencia(expedientes, carpeta, archivo)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not os.path.isfile(ruta):
        raise HTTPException(status_code=404, detail="Archivo de evidencia no encontrado.")
    return FileResponse(
        ruta,
        media_type=_media_type_archivo(ruta),
        filename=os.path.basename(ruta),
        content_disposition_type="attachment" if descargar else "inline",
        headers=_CABECERAS_ARCHIVO_ORIGINAL,
    )


from app.servicios.rutas_pagos import crear_router_pagos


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
    crear_router_pagos(
        buscar=_buscar,
        persistir=_persistir,
        nombre_seguro=nombre_seguro,
        obtener_perfil=_obtener_perfil_supervisor_actual,
        guardar_perfil=_guardar_perfil_supervisor_actual,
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
