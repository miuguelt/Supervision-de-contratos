"""Configuración de la aplicación.

Todo sale de variables de entorno, con valores predeterminados que corresponden al runtime
nativo del equipo. Las credenciales nunca tienen valor predeterminado: si no están, la
capacidad que dependa de ellas se declara no disponible.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlparse

from dotenv import load_dotenv

from app.adaptadores.repositorio_postgres import ConfiguracionPostgres
from app.dominio.reglas.base import Umbrales

load_dotenv(override=False)


def _texto(nombre: str, predeterminado: str = "") -> str:
    return os.environ.get(nombre, predeterminado).strip()


def _entero(nombre: str, predeterminado: int) -> int:
    try:
        return int(_texto(nombre) or predeterminado)
    except ValueError:
        return predeterminado


def _booleano(nombre: str, predeterminado: bool = False) -> bool:
    valor = _texto(nombre).lower()
    if not valor:
        return predeterminado
    return valor in {"1", "true", "si", "sí", "yes", "on"}


_SECRETO_EFIMERO = secrets.token_urlsafe(32)


def _correos_administradores() -> tuple[str, ...]:
    """Combina correos de coordinación/administración sin duplicados preservando orden."""
    vistos: dict[str, None] = {}
    for variable in (
        "SUPERVISION_CORREOS_COORDINACION",
        "SUPERVISION_ADMIN_EMAILS",
        "ADMIN_EMAIL",
    ):
        for parte in _texto(variable).split(","):
            limpio = parte.strip().lower()
            if limpio:
                vistos.setdefault(limpio, None)
    return tuple(vistos.keys())


def _decimal(nombre: str) -> Decimal | None:
    bruto = _texto(nombre)
    if not bruto:
        return None
    try:
        return Decimal(bruto.replace(".", "").replace(",", "."))
    except Exception:
        return None


@dataclass
class Configuracion:
    """Parámetros de ejecución de la aplicación."""

    host: str = field(default_factory=lambda: _texto("SUPERVISION_HOST", "127.0.0.1"))
    puerto: int = field(default_factory=lambda: _entero("SUPERVISION_PUERTO", 8065))
    motor_bd: str = field(
        default_factory=lambda: _texto(
            "SUPERVISION_MOTOR_BD",
            "postgres" if _texto("DATABASE_URL") else "sqlite",
        ).lower()
    )
    bd_estricta: bool = field(
        default_factory=lambda: _booleano("SUPERVISION_BD_ESTRICTA", False)
    )
    ruta_sqlite: str = field(
        default_factory=lambda: _texto(
            "SUPERVISION_SQLITE_RUTA", os.path.join("datos", "supervision.db")
        )
    )
    carpeta_almacen: str = field(
        default_factory=lambda: _texto("SUPERVISION_ALMACEN", "almacen")
    )
    carpeta_respaldos: str = field(
        default_factory=lambda: _texto("SUPERVISION_RESPALDOS", "respaldos")
    )
    max_instantaneas_respaldo: int = field(
        default_factory=lambda: max(1, _entero("SUPERVISION_MAX_INSTANTANEAS", 5))
    )
    # Cadencia mínima entre instantáneas .zip automáticas, en segundos. La copia caliente
    # de respaldos/actual/ sigue sincronizándose en cada mutación; lo que se espacia es el
    # paquete comprimido, cuyo costo crece con el peso del proyecto. Con cero, cada
    # análisis vuelve a tomar la suya, como antes.
    intervalo_instantaneas: int = field(
        default_factory=lambda: max(0, _entero("SUPERVISION_INTERVALO_INSTANTANEAS", 900))
    )
    ruta_plantilla: str = field(
        default_factory=lambda: _texto(
            "SUPERVISION_PLANTILLA",
            os.path.join("plantillas", "GCCON-F-031-informe-supervision.docx"),
        )
    )
    proveedor_ia: str = field(
        default_factory=lambda: _texto("SUPERVISION_IA_PROVEEDOR", "ninguno")
    )
    modelo_ia: str = field(default_factory=lambda: _texto("SUPERVISION_IA_MODELO"))
    proveedor_vision: str = field(
        default_factory=lambda: _texto("SUPERVISION_VISION_PROVEEDOR", "ninguno")
    )
    modelo_vision: str = field(default_factory=lambda: _texto("SUPERVISION_VISION_MODELO"))
    dominio_socrata: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_DOMINIO", "www.datos.gov.co")
    )
    dataset_procesos: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_PROCESOS", "p6dx-8zbt")
    )
    dataset_contratos: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_CONTRATOS", "jbjy-vk9h")
    )
    dataset_garantias: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_GARANTIAS", "gjp9-cutm")
    )
    dataset_facturas: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_FACTURAS", "ibyt-yi2f")
    )
    dataset_adiciones: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_ADICIONES", "cb9c-h8sn")
    )
    dataset_modificaciones: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_MODIFICACIONES", "u8cx-r425")
    )
    dataset_proponentes: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_PROPONENTES", "hgi6-6wh3")
    )
    dataset_proveedores: str = field(
        default_factory=lambda: _texto("SUPERVISION_SOCRATA_PROVEEDORES", "qmzu-gj57")
    )
    token_socrata: str = field(default_factory=lambda: _texto("SUPERVISION_SOCRATA_TOKEN"))
    fuentes_habilitadas: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            parte.strip()
            for parte in _texto("SUPERVISION_FUENTES_HABILITADAS", "secop,ipc").split(",")
            if parte.strip()
        )
    )
    tiempo_espera: float = field(
        default_factory=lambda: float(_entero("SUPERVISION_TIEMPO_ESPERA_SEG", 12))
    )
    # Vigencia de la caché de datos abiertos, en segundos. Con ``0`` cada consulta sale a la
    # red. Vencida la vigencia no se descarga de nuevo a ciegas: se revalida por fecha.
    cache_ttl: float = field(
        default_factory=lambda: float(max(0, _entero("SUPERVISION_CACHE_TTL_SEG", 21600)))
    )
    # Intentos adicionales ante tiempo de espera, falta de conexión, 5xx y 429. Nunca ante
    # otro 4xx: un 404 es una respuesta, no una caída.
    reintentos_fuente: int = field(
        default_factory=lambda: max(0, _entero("SUPERVISION_REINTENTOS", 2))
    )
    # Días de rezago del conjunto público a partir de los cuales el dato deja de confirmar.
    rezago_maximo_dias: int = field(
        default_factory=lambda: max(0, _entero("SUPERVISION_REZAGO_MAXIMO_DIAS", 15))
    )
    ruta_ipc: str = field(
        default_factory=lambda: _texto(
            "SUPERVISION_IPC_ARCHIVO", os.path.join("datos", "ipc_dane.csv")
        )
    )
    # Cuántos contratos recientes dejan su inventario de documentos listo al arrancar, en
    # segundo plano. Con ``0`` no se precalienta ninguno y cada contrato construye el suyo la
    # primera vez que se abre.
    precalentar_contratos: int = field(
        default_factory=lambda: max(0, _entero("SUPERVISION_PRECALENTAR_CONTRATOS", 3))
    )
    # Si el arranque lee en segundo plano el expediente de ejemplo de ``doc/``. La suite lo
    # apaga: cada cliente de prueba repetía esa lectura y le quitaba el procesador a las demás.
    precalentar_ejemplo: bool = field(
        default_factory=lambda: _booleano("SUPERVISION_PRECALENTAR_EJEMPLO", True)
    )
    auth_obligatoria: bool = field(
        default_factory=lambda: _booleano("SUPERVISION_AUTH_OBLIGATORIA", False)
    )
    google_client_id: str = field(default_factory=lambda: _texto("SUPERVISION_GOOGLE_CLIENT_ID"))
    google_client_secret: str = field(
        default_factory=lambda: _texto("SUPERVISION_GOOGLE_CLIENT_SECRET")
    )
    google_redirect_uri: str = field(
        default_factory=lambda: _texto("SUPERVISION_GOOGLE_REDIRECT_URI")
    )
    sesion_secreto: str = field(
        default_factory=lambda: _texto("SUPERVISION_SESION_SECRETO") or _SECRETO_EFIMERO
    )
    sesion_ttl_seg: int = field(
        default_factory=lambda: max(300, _entero("SUPERVISION_SESION_TTL_SEG", 28800))
    )
    cookie_segura: bool = field(
        default_factory=lambda: _booleano("SUPERVISION_COOKIE_SEGURA", False)
    )
    correos_coordinacion: tuple[str, ...] = field(
        default_factory=_correos_administradores
    )
    version_politica_datos: str = field(
        default_factory=lambda: _texto("SUPERVISION_VERSION_POLITICA_DATOS", "2026-12")
    )
    url_publica: str = field(default_factory=lambda: _texto("SUPERVISION_URL_PUBLICA"))
    dev_auth: bool = field(
        default_factory=lambda: _booleano("SUPERVISION_DEV_AUTH", False)
    )
    entorno: str = field(
        default_factory=lambda: (
            _texto("SUPERVISION_ENTORNO") or _texto("ENVIRONMENT")
        ).lower()
    )
    # Sello del código desplegado. Sin él no hay forma de distinguir «el navegador guardó una
    # copia vieja» de «el despliegue no tomó», que se ven exactamente igual.
    commit: str = field(
        default_factory=lambda: _texto("SUPERVISION_COMMIT") or _texto("SOURCE_COMMIT")
    )

    @property
    def es_produccion(self) -> bool:
        """Cierto cuando el entorno declara producción o cuando se corre dentro de Coolify."""
        return self.entorno in {"prod", "production", "produccion"} or bool(
            _texto("COOLIFY_APP_ID")
        )

    def __post_init__(self) -> None:
        if self.dev_auth:
            _validar_dev_auth_seguro(self)

    def postgres(self) -> ConfiguracionPostgres:
        url = _texto("DATABASE_URL")
        if url:
            return ConfiguracionPostgres.desde_url(url)
        return ConfiguracionPostgres(
            host=_texto("SUPERVISION_PG_HOST", "127.0.0.1"),
            puerto=_entero("SUPERVISION_PG_PUERTO", 5434),
            base=_texto("SUPERVISION_PG_BASE", "supervision_contratos"),
            usuario=_texto("SUPERVISION_PG_USUARIO", "postgres"),
            clave=_texto("SUPERVISION_PG_CLAVE"),
        )

    def umbrales(self) -> Umbrales:
        return Umbrales(
            menor_cuantia_entidad=_decimal("SUPERVISION_MENOR_CUANTIA"),
            minimo_cotizaciones=_entero("SUPERVISION_MINIMO_COTIZACIONES", 3),
            antiguedad_cotizacion_meses=_entero("SUPERVISION_ANTIGUEDAD_MESES", 6),
        )


def _validar_dev_auth_seguro(cfg: Configuracion) -> None:
    """Impide arrancar la app si SUPERVISION_DEV_AUTH=true coincide con señales de producción."""
    if cfg.cookie_segura:
        raise RuntimeError(
            "SUPERVISION_DEV_AUTH=true es incompatible con SUPERVISION_COOKIE_SEGURA=true."
        )
    if cfg.url_publica:
        url = urlparse(cfg.url_publica)
        host = (url.hostname or "").strip().lower()
        if cfg.url_publica.lower().startswith("https://") or host not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
            raise RuntimeError(
                "SUPERVISION_DEV_AUTH=true requiere ausencia de URL pública externa o solo loopback."
            )
    if _texto("COOLIFY_APP_ID"):
        raise RuntimeError(
            "SUPERVISION_DEV_AUTH=true está prohibido dentro de Coolify."
        )
    if cfg.entorno in {"prod", "production", "produccion"}:
        raise RuntimeError(
            "SUPERVISION_DEV_AUTH=true está prohibido en entornos de producción."
        )
    if os.path.exists("/.dockerenv"):
        raise RuntimeError(
            "SUPERVISION_DEV_AUTH=true está prohibido dentro de contenedores Docker."
        )


def cargar() -> Configuracion:
    """Lee la configuración del entorno."""
    return Configuracion()
