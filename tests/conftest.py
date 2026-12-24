"""Fixtures compartidas por las pruebas.

El expediente de muestra se lee una sola vez por sesión de pruebas, porque reconstruir las
tablas de dieciocho PDF cuesta varios segundos y todas las pruebas de servicios lo necesitan
igual.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from decimal import Decimal

import pytest


def _moderar_la_carga(entorno, plataforma: str) -> None:
    """Evita que una corrida de pruebas acapare el equipo.

    Las bibliotecas numéricas abren un hilo por núcleo en cada proceso. Con diez trabajadores
    de xdist eran cientos de hilos para veintidós núcleos: un push de dos archivos esperó
    trece minutos. Con xdist cada trabajador usa un hilo, porque el paralelismo ya lo ponen
    los procesos. En Windows, además, las pruebas ceden el turno a los demás programas.

    Windows 11 le suma a la prioridad reducida el ahorro de energía, que triplicaba la
    duración de las pruebas y vencía el plazo del push. Por eso se desactiva aparte: ceder el
    turno no exige correr más lento cuando el equipo está libre.

    Debe ocurrir antes de importar la aplicación: esas bibliotecas leen el límite al cargarse.
    """
    if entorno.get("PYTEST_XDIST_WORKER"):
        for variable in (
            "OMP_NUM_THREADS",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "OPENCV_FOR_THREADS_NUM",
        ):
            entorno.setdefault(variable, "1")
    if plataforma == "win32":
        import ctypes

        prioridad_reducida = 0x00004000
        nucleo = ctypes.WinDLL("kernel32")
        nucleo.GetCurrentProcess.restype = ctypes.c_void_p
        nucleo.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        proceso = nucleo.GetCurrentProcess()
        nucleo.SetPriorityClass(proceso, prioridad_reducida)

        # PROCESS_POWER_THROTTLING_STATE: versión, controles que se fijan y su estado. Controlar
        # la velocidad de ejecución con estado cero apaga el ahorro. Un Windows que no lo admita
        # responde falso y las pruebas siguen igual.
        limite_de_energia = 4
        sin_ahorro = (ctypes.c_ulong * 3)(1, 1, 0)
        nucleo.SetProcessInformation.argtypes = (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_ulong,
        )
        nucleo.SetProcessInformation(
            proceso, limite_de_energia, sin_ahorro, ctypes.sizeof(sin_ahorro)
        )


_moderar_la_carga(os.environ, sys.platform)

from app.adaptadores.clasificador import clasificar, requiere_tablas
from app.adaptadores.extractores import leer_documento
from app.adaptadores.serializacion import desde_dict
from app.dominio.modelos import (
    Amparo,
    AporteSeguridadSocial,
    Campo,
    CertificadoDisponibilidad,
    Cotizacion,
    DocumentoExpediente,
    Expediente,
    Garantia,
    GarantiaExigida,
    InformeSupervision,
    ItemPrecio,
    ModalidadSeleccion,
    Obligacion,
    Origen,
    Proponente,
    RegistroFinanciero,
    TipoDocumento,
)
from app.servicios.extraccion_campos import DocumentoClasificado, construir_expediente
from app.servicios.ingesta import TIPOS_ALTA_PRECISION_OCR, rutas_admitidas

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")
FIXTURES = os.path.join(RAIZ, "tests", "fixtures")


RUTA_BD_REAL = os.path.join(RAIZ, "datos", "supervision.db")
RUTA_ALMACEN_REAL = os.path.join(RAIZ, "almacen")
RUTA_RESPALDO_REAL = os.path.join(RAIZ, "respaldos", "actual", "supervision.db")


# Dependencias que `requirements.txt` declara y que el código importa de verdad. Si alguna
# falta, varias pruebas de extracción fallan con un mensaje que no dice por qué: el motor
# óptico no está, el número de la póliza se lee de otra manera y la comparación revienta.
# Pasó una vez, con un intérprete de Windows que no era el del proyecto, y costó un rato
# entender que no había ningún defecto en el código. Ahora la corrida lo dice en su primera
# línea, y solo cuando hace falta.
DEPENDENCIAS_DECLARADAS: tuple[tuple[str, str], ...] = (
    ("rapidocr_onnxruntime", "rapidocr-onnxruntime"),
    ("cv2", "opencv-python"),
    ("zxingcpp", "zxing-cpp"),
)


def _dependencias_ausentes() -> tuple[str, ...]:
    """Paquetes declarados que este intérprete no tiene instalados."""
    import importlib.util

    faltan: list[str] = []
    for modulo, paquete in DEPENDENCIAS_DECLARADAS:
        try:
            if importlib.util.find_spec(modulo) is None:
                faltan.append(paquete)
        except (ImportError, ValueError):
            faltan.append(paquete)
    return tuple(faltan)


def _apartar_el_almacen_del_equipo() -> None:
    """Apunta la base, el almacén y los respaldos a carpetas temporales de la sesión.

    Varias pruebas de servicios recargan ``app.main`` con las variables de entorno puestas
    en una carpeta temporal y, al terminar, restauran las variables y lo vuelven a recargar.
    Esa última recarga dejaba el módulo apuntando a la base del equipo, y lo que ocurriera
    después —una prueba posterior, un hilo que todavía no había terminado— escribía ahí. La
    guarda ``la_base_del_equipo_no_se_toca`` lo detectaba, pero cuando el daño ya estaba
    hecho.

    Fijarlas antes de recoger las pruebas quita el problema de raíz: restaurar «lo que
    había» ya no es la base del equipo, sino una carpeta temporal. Se hace en
    ``pytest_configure`` y no en una fixture para que ningún módulo de prueba pueda leer el
    entorno antes.
    """
    import tempfile

    base = tempfile.mkdtemp(prefix="supervision-pruebas-")
    os.environ["SUPERVISION_MOTOR_BD"] = "sqlite"
    os.environ["SUPERVISION_SQLITE_RUTA"] = os.path.join(base, "datos", "supervision.db")
    os.environ["SUPERVISION_ALMACEN"] = os.path.join(base, "almacen")
    os.environ["SUPERVISION_RESPALDOS"] = os.path.join(base, "respaldos")
    os.environ["SUPERVISION_CACHE_OCR"] = os.path.join(base, "memoria-ocr")
    os.environ["SUPERVISION_PRUEBAS_BASE"] = base


def _apagar_la_lectura_del_ejemplo() -> None:
    """Evita que cada cliente de prueba lea en segundo plano los PDF de ``doc/``.

    Ese hilo de arranque llevaba pruebas de un segundo a más de un minuto y agotaba el plazo
    de la compuerta del push. Las pruebas que verifican el hilo lo encienden ellas mismas.
    """
    os.environ["SUPERVISION_PRECALENTAR_EJEMPLO"] = "0"


def pytest_configure(config) -> None:
    """Aparta el almacén del equipo y avisa de las dependencias que faltan.

    El aviso se escribe en el informe del terminal y no en el encabezado, porque la
    configuración del proyecto corre con ``-q`` y el encabezado no se imprime. Cuando no
    falta nada no escribe nada: el aviso solo aparece si hace falta.
    """
    _apartar_el_almacen_del_equipo()
    _apagar_la_lectura_del_ejemplo()

    faltan = _dependencias_ausentes()
    if not faltan:
        return
    lineas = [
        "",
        f"AVISO: este intérprete ({sys.executable}) no tiene instaladas",
        f"{', '.join(faltan)}, que requirements.txt declara. Las pruebas de extracción de",
        "pólizas y de reconocimiento óptico van a fallar por eso, no por un defecto del",
        "código. Instálelas con",
        "  python -m pip install -r requirements-dev.txt",
        "con este mismo intérprete, o corra las pruebas con el del entorno del proyecto.",
        "",
    ]
    informe = config.pluginmanager.get_plugin("terminalreporter")
    for linea in lineas:
        if informe is not None:
            informe.write_line(linea)
        else:  # pragma: no cover - solo si se corre sin informe de terminal
            print(linea, file=sys.stderr)


_FIXTURES_LENTAS = frozenset(
    {
        "analisis_del_ejemplo",
        "contrato_con_modificacion",
        "documentos_muestra",
        "expediente_muestra",
    }
)
_PRUEBAS_OCR_LENTAS = frozenset(
    {
        "test_leer_poliza_real_cum_velez_con_ocr",
        "test_expediente_real_extrae_poliza_fusionada_con_validacion_aritmetica",
        "test_leer_poliza_respalda_vigencia_general_y_expediente_real_con_pasada2",
        "test_clasificar_documentos_reintenta_alta_precision_en_pdf_escaneado_desconocido",
        "test_api_carga_zip_agrega_documentos_y_consulta_secop",
        "test_eliminar_el_analisis_borra_tambien_los_documentos",
        "test_si_la_base_cae_al_analizar_se_guarda_en_memoria",
        "test_si_la_base_cae_al_guardar_el_informe_se_conserva_en_memoria",
        "test_un_analisis_sin_carpeta_registrada_se_elimina_igual",
        "test_cargar_ejemplo_reutiliza_borrador_intacto_sin_duplicar",
        "test_flujo_completo_modificacion_ejemplo_real_y_word",
        "test_la_adicion_que_el_rp_real_ya_incluye_no_queda_sin_respaldo",
        "test_la_modificacion_formalizada_queda_contando_para_la_siguiente",
        "test_volver_a_analizar_el_expediente_no_borra_la_memoria",
        "test_extraer_excel_exportar_y_aplicar_solo_con_materiales",
        "test_descargar_informe_y_anexo_no_contamina_reanalisis",
        "test_guardar_informe_enriquece_obligaciones_y_respeta_edicion_manual",
        "test_borrador_completo_endpoint_y_precarga_automatica",
        "test_agregar_documentos_a_contrato_guardado_y_eliminar_archivo",
        "test_api_releer_caratula_e_importar_verificacion",
        "test_api_borrador_completo_y_docx_releen_poliza_pendiente",
        "test_servicio_analisis_activa_respaldo_vision_cuando_ocr_deja_por_confirmar",
        "test_persistencia_entre_reinicios_y_respaldos_api",
        "test_el_precalentamiento_salta_las_carpetas_que_ya_no_estan",
    }
)


def pytest_collection_modifyitems(items) -> None:
    """Marca como ``slow`` las pruebas que ejecutan OCR o leen el expediente completo."""
    marca_slow = pytest.mark.slow
    for item in items:
        if (
            item.name in _PRUEBAS_OCR_LENTAS
            or _FIXTURES_LENTAS.intersection(getattr(item, "fixturenames", ()))
        ):
            item.add_marker(marca_slow)


def pytest_unconfigure(config) -> None:
    """Borra la carpeta temporal de la sesión, si quedó algo escrito en ella."""
    import shutil

    base = os.environ.pop("SUPERVISION_PRUEBAS_BASE", "")
    if base and os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)


def exigir_expediente_de_muestra() -> None:
    """Omite la prueba si falta ``doc/``, que tiene contratos reales y no se versiona.

    Sin esta comprobación, en integración continua la interfaz espera tres minutos por un
    expediente que nunca llega y el fallo parece un defecto de la página.
    """
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")


def _huella(ruta: str) -> tuple[float, int] | None:
    """Tamaño y fecha de un archivo, o ``None`` si no existe."""
    if not os.path.isfile(ruta):
        return None
    estado = os.stat(ruta)
    return (estado.st_mtime, estado.st_size)


@pytest.fixture(autouse=True)
def la_cache_de_vistas_previas_es_temporal(tmp_path_factory, monkeypatch):
    """Aparta la caché de vistas previas del equipo durante toda la suite.

    ``generar_vista_previa`` guarda su resultado en ``datos/cache/vistas-previas``. Una prueba
    que no lo aparte ensuciaría la caché del equipo y, peor, podría recibir la vista guardada
    por otra prueba en vez de la que acaba de construir.
    """
    monkeypatch.setenv(
        "SUPERVISION_CACHE_VISTAS",
        str(tmp_path_factory.mktemp("cache-vistas-previas")),
    )


@pytest.fixture(autouse=True)
def la_base_del_equipo_no_se_toca():
    """Falla si una prueba escribe en la base, el almacén o el respaldo reales del equipo.

    Una prueba que levanta la API y olvida apuntar ``SUPERVISION_SQLITE_RUTA`` a una carpeta
    temporal abre ``datos/supervision.db``: el expediente de prueba se mezcla con los
    contratos del equipo y una restauración de respaldo los reemplaza por completo. Ya pasó,
    así que la suite lo vigila en lugar de confiar en que cada fixture se acuerde.
    """
    antes = _huella(RUTA_BD_REAL)
    respaldo_antes = _huella(RUTA_RESPALDO_REAL)
    carpetas_antes = (
        set(os.listdir(RUTA_ALMACEN_REAL)) if os.path.isdir(RUTA_ALMACEN_REAL) else set()
    )
    yield
    assert _huella(RUTA_BD_REAL) == antes, (
        "La prueba modificó la base local del equipo "
        f"({RUTA_BD_REAL}). Apunte SUPERVISION_SQLITE_RUTA, SUPERVISION_RESPALDOS y "
        "SUPERVISION_ALMACEN a una carpeta temporal antes de recargar app.main."
    )
    assert _huella(RUTA_RESPALDO_REAL) == respaldo_antes, (
        "La prueba sobrescribió el respaldo activo del equipo "
        f"({RUTA_RESPALDO_REAL}), que es desde donde la aplicación restaura sola cuando "
        "falta la base. Apunte SUPERVISION_RESPALDOS a una carpeta temporal."
    )
    carpetas_despues = (
        set(os.listdir(RUTA_ALMACEN_REAL)) if os.path.isdir(RUTA_ALMACEN_REAL) else set()
    )
    assert carpetas_despues == carpetas_antes, (
        "La prueba creó o borró carpetas en el almacén real del equipo "
        f"({RUTA_ALMACEN_REAL}): "
        f"{sorted(carpetas_despues ^ carpetas_antes)}"
    )


@pytest.fixture(scope="session")
def documentos_muestra() -> tuple[DocumentoClasificado, ...]:
    """Documentos del expediente de muestra, leídos y clasificados."""
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    clasificados: list[DocumentoClasificado] = []
    for ruta in rutas_admitidas(CARPETA_MUESTRA):
        if not ruta.lower().endswith(".pdf"):
            continue
        documento = leer_documento(ruta, con_tablas=False)
        tipo, codigo = clasificar(documento)
        requiere_alta = tipo in TIPOS_ALTA_PRECISION_OCR
        if requiere_tablas(tipo) or requiere_alta:
            documento = leer_documento(
                ruta,
                con_tablas=requiere_tablas(tipo),
                alta_precision=requiere_alta,
            )
        clasificados.append(DocumentoClasificado(documento, tipo, codigo))
    if not clasificados:
        pytest.skip("La carpeta doc no tiene PDF.")
    return tuple(clasificados)


@pytest.fixture(scope="session")
def expediente_muestra(documentos_muestra) -> tuple[Expediente, dict]:
    """Expediente armado a partir del expediente de muestra."""
    return construir_expediente(documentos_muestra)


@pytest.fixture(scope="session")
def textos_muestra(documentos_muestra) -> dict[str, tuple[str, ...]]:
    return {c.documento.nombre: c.documento.paginas for c in documentos_muestra}


@pytest.fixture(scope="session")
def informe_referencia() -> str:
    """Volcado dorado del informe de supervisión real."""
    ruta = os.path.join(FIXTURES, "informe_referencia.txt")
    if not os.path.exists(ruta):
        pytest.skip("Falta el volcado de referencia; ejecute herramientas/extraer_referencia.py")
    with open(ruta, encoding="utf-8") as archivo:
        return archivo.read()


@pytest.fixture(scope="session")
def informe_ejemplo() -> InformeSupervision:
    """Informe real del contrato de mantenimiento, leído del archivo de campos."""
    ruta = os.path.join(RAIZ, "ejemplos", "informe_completo.json")
    if not os.path.exists(ruta):
        pytest.skip("Faltan los campos de referencia; ejecute herramientas/extraer_referencia.py")
    with open(ruta, encoding="utf-8") as archivo:
        return desde_dict(InformeSupervision, json.load(archivo))


# --------------------------------------------------------------------------------------
# Expedientes construidos a mano, para las reglas
# --------------------------------------------------------------------------------------


@pytest.fixture
def expediente_minimo() -> Expediente:
    """Expediente con lo justo para que una regla tenga algo que mirar."""
    return Expediente(
        numero_proceso="MC-RS-CGAO-032-2026",
        objeto="Contratar la compra de materiales de formación del área de deportes.",
        modalidad=ModalidadSeleccion.MINIMA_CUANTIA,
        tipo_contrato="Compraventa",
        presupuesto_oficial=Decimal("12139050"),
        valor_adjudicado=Decimal("10318193"),
        adjudicatario="GRAN COMERCIALIZADORA DE SANTANDER SAS",
        nit_adjudicatario="901498034-6",
        plazo_dias=30,
        lugar_ejecucion="Vélez, Santander",
        unspsc=("49161504",),
        documentos=(
            DocumentoExpediente("estudios.pdf", TipoDocumento.ESTUDIOS_PREVIOS, 42),
            DocumentoExpediente("mercado.pdf", TipoDocumento.ESTUDIO_MERCADO, 6),
            DocumentoExpediente("constancia.pdf", TipoDocumento.CONSTANCIA_PUBLICACION, 37),
        ),
        cdp=CertificadoDisponibilidad(
            numero="8526",
            valor_total=Decimal("17000000"),
            saldo=Decimal("17000000"),
            rubro="C-3603-1300-20-20305C-3603025-02",
            estado="Generado",
        ),
        garantias_exigidas=(
            GarantiaExigida("Cumplimiento del contrato", Decimal("10")),
        ),
        proponentes=(Proponente(nombre="GRAN COMERCIALIZADORA DE SANTANDER SAS", resultado="CUMPLE"),),
        ofertas_recibidas=4,
    )


@pytest.fixture
def item_con_promedio_errado() -> ItemPrecio:
    """Ítem 2 del expediente real: el promedio declarado es la cotización menor."""
    return ItemPrecio(
        numero=2,
        descripcion="Set de elementos de protección para béisbol, casco de bateo 56 cm.",
        unidad="UND",
        cantidad=Decimal(1),
        cotizaciones=(
            Cotizacion("Grupo Empresarial GyG", Decimal("1150000")),
            Cotizacion("ComRed SAS", Decimal("1950000")),
        ),
        promedio_declarado=Decimal("1150000"),
        origen=Origen("mercado.pdf", 1),
    )


@pytest.fixture
def informe_diligenciado() -> InformeSupervision:
    """Informe con pólizas, pagos y actividades, como el de un contrato en ejecución."""
    return InformeSupervision(
        numero_contrato=Campo("CO1.PCCNTR.7891056 de 2026"),
        fecha_suscripcion=Campo("19/06/2026"),
        fecha_inicio=Campo("19/06/2026"),
        fecha_terminacion=Campo("18/12/2026"),
        valor_inicial=Campo("$112.090.000"),
        valor_actual=Campo("$112.090.000"),
        periodo_informe=Campo("Desde el 19/06/2026 al 29/07/2026"),
        garantias=(
            Garantia(
                titulo="GARANTÍA ÚNICA DE CUMPLIMIENTO",
                aseguradora="SEGUROS DEL ESTADO",
                numero_poliza="18-44-101114888",
                fecha_expedicion=date(2026, 6, 19),
                fecha_aprobacion=date(2026, 6, 19),
                amparos=(
                    Amparo("Cumplimiento del contrato", date(2026, 6, 19), date(2027, 6, 18), Decimal("11209000")),
                ),
            ),
        ),
        obligaciones=(
            Obligacion(1, "Proveer el servicio", actividad="Se prestó el servicio", evidencia="Acta 12 del 30/07/2026"),
        ),
        avance_financiero=(
            RegistroFinanciero(
                fecha=date(2026, 7, 30),
                numero_factura="2210",
                valor_facturado=Decimal("57762500"),
                valor_ejecutado=Decimal("57762500"),
                saldo=Decimal("54327500"),
                porcentaje=Decimal("51.53"),
            ),
        ),
        seguridad_social=(
            AporteSeguridadSocial(periodo="Mes de Junio", planilla="8642267119 del 23/07/2026"),
        ),
        antecedentes_verificados=(
            "Certificación de antecedentes fiscales — verificado el 29/07/2026 (sin novedad)",
            "Certificación de antecedentes penales — verificado el 29/07/2026 (sin novedad)",
            "Certificación de antecedentes disciplinarios — verificado el 29/07/2026 (sin novedad)",
            "Certificación de registro nacional de medidas correctivas — verificado el 29/07/2026 (sin novedad)",
        ),
        obligaciones_siga=("1. Presentar informe detallado.",),
    )
