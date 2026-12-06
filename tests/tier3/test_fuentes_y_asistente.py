"""Tier 3 — adaptadores de red y de credenciales.

El cliente HTTP se sustituye por un transporte de ``httpx`` que responde lo que la prueba
decida. Así se verifica lo que importa de un adaptador de infraestructura: que interprete
bien una respuesta buena y que, ante cualquier otra, declare la fuente no disponible en lugar
de devolver un precio inventado.
"""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from app.adaptadores import fuentes_precio
from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.adaptadores.asistente_ia import (
    AsistenteAnthropic,
    AsistenteDeepSeek,
    AsistenteInactivo,
    crear_asistente,
    leer_credencial,
)
from app.adaptadores.fuentes_precio import (
    FuenteIpcArchivo,
    FuenteSecopDatosAbiertos,
    FuenteTiendaVirtual,
    _comilla_soql,
    palabras_clave,
)
from app.dominio.modelos import Certeza, Perspectiva, Severidad
from app.puertos.ia import AsistenteAnalisis, AsistenteNoDisponible, SolicitudAnalisis
from app.puertos.precios import (
    ALCANCE_ITEM,
    ALCANCE_PROCESO,
    ConsultaPrecio,
    FuenteIndices,
    FuenteNoDisponible,
    FuentePrecios,
)

pytestmark = pytest.mark.tier3

CONSULTA = ConsultaPrecio(
    descripcion="Balón de voleibol profesional tamaño oficial", unspsc="49161504"
)
SOLICITUD = SolicitudAnalisis(
    objeto="Compra de materiales de formación del área de deportes",
    modalidad="minima_cuantia",
    resumen_expediente="Presupuesto oficial: $12.139.050",
)


def transporte(
    respuesta: httpx.Response | Exception,
    peticiones: list[httpx.Request] | None = None,
):
    """Transporte de pruebas que siempre devuelve la misma respuesta o excepción."""

    def manejar(peticion: httpx.Request) -> httpx.Response:
        if peticiones is not None:
            peticiones.append(peticion)
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    return httpx.MockTransport(manejar)


@pytest.fixture
def cliente_falso(monkeypatch):
    """Permite fijar la respuesta HTTP que verán los adaptadores.

    La fuente de precios del SECOP consulta por el cliente compartido de datos abiertos, así
    que a ese se le interpone el transporte simulado. La Tienda Virtual y el asistente siguen
    llamando directamente, y para esos se sustituye la llamada.
    """

    def configurar(respuesta: httpx.Response | Exception) -> list[httpx.Request]:
        peticiones: list[httpx.Request] = []
        compartido = transporte(respuesta, peticiones)
        original = fuentes_precio.ClienteDatosAbiertos

        def construir(**opciones):
            opciones.setdefault("transporte", compartido)
            opciones.setdefault("ttl_cache", 0.0)
            opciones.setdefault("pausa_minima", 0.0)
            opciones.setdefault("reintentos", 0)
            return original(**opciones)

        def get(url, **argumentos):
            peticion = httpx.Request("GET", url, params=argumentos.get("params"))
            peticiones.append(peticion)
            with httpx.Client(transport=transporte(respuesta)) as cliente:
                return cliente.send(peticion)

        def post(url, **argumentos):
            peticion = httpx.Request("POST", url, json=argumentos.get("json"))
            peticiones.append(peticion)
            with httpx.Client(transport=transporte(respuesta)) as cliente:
                return cliente.send(peticion)

        monkeypatch.setattr(fuentes_precio, "ClienteDatosAbiertos", construir)
        monkeypatch.setattr(fuentes_precio.httpx, "get", get)
        monkeypatch.setattr("app.adaptadores.asistente_ia.httpx.post", post)
        return peticiones

    return configurar


# --------------------------------------------------------------------------------------
# Contratos de los puertos
# --------------------------------------------------------------------------------------


def test_las_fuentes_cumplen_su_puerto_y_declaran_su_alcance() -> None:
    secop = FuenteSecopDatosAbiertos()
    tienda = FuenteTiendaVirtual()
    assert isinstance(secop, FuentePrecios)
    assert isinstance(tienda, FuentePrecios)
    assert secop.alcance == ALCANCE_PROCESO
    assert tienda.alcance == ALCANCE_ITEM
    assert isinstance(FuenteIpcArchivo(), FuenteIndices)


def test_los_asistentes_cumplen_su_puerto() -> None:
    for asistente in (AsistenteAnthropic(), AsistenteDeepSeek(), AsistenteInactivo()):
        assert isinstance(asistente, AsistenteAnalisis)


def test_las_palabras_clave_descartan_lo_que_no_sirve_para_buscar() -> None:
    claves = palabras_clave("Balón de voleibol profesional tamaño oficial para la entidad", maximo=3)
    assert claves == ("balon", "voleibol", "profesional")
    assert palabras_clave("de la y en") == ()


# --------------------------------------------------------------------------------------
# SECOP II
# --------------------------------------------------------------------------------------


def test_el_secop_interpreta_una_respuesta_buena(cliente_falso) -> None:
    filas = [
        {
            "referencia_del_proceso": "MC-001-2026",
            "nombre_del_procedimiento": "Compra de implementos deportivos",
            "precio_base": "15000000",
            "fecha_de_publicacion_del": "2026-03-14T00:00:00.000",
        },
        {"nombre_del_procedimiento": "Sin precio", "precio_base": "0"},
        {"nombre_del_procedimiento": "Sin campo de precio"},
    ]
    peticiones = cliente_falso(httpx.Response(200, json=filas))

    referencias = FuenteSecopDatosAbiertos().buscar(CONSULTA)

    assert len(referencias) == 1
    assert referencias[0].valor == Decimal("15000000")
    assert referencias[0].fecha is not None and referencias[0].fecha.year == 2026
    assert "codigo_principal_de_categoria" in str(peticiones[0].url)


def test_el_secop_envia_el_token_cuando_esta_configurado(cliente_falso) -> None:
    peticiones = cliente_falso(httpx.Response(200, json=[]))
    fuente = FuenteSecopDatosAbiertos(token="abc123")
    assert fuente.buscar(CONSULTA) == ()
    assert peticiones[0].headers["X-App-Token"] == "abc123"


def test_el_secop_sin_unspsc_ni_palabras_consulta_igual(cliente_falso) -> None:
    peticiones = cliente_falso(httpx.Response(200, json=[]))
    FuenteSecopDatosAbiertos().buscar(ConsultaPrecio(descripcion="de la"))
    # La URL llega codificada: los espacios como «+» y el «$» como «%24».
    assert "precio_base+IS+NOT+NULL" in str(peticiones[0].url)
    assert "codigo_principal_de_categoria" not in str(peticiones[0].url)


def test_el_secop_con_error_del_servidor_se_declara_no_disponible(cliente_falso) -> None:
    cliente_falso(httpx.Response(500, text="error"))
    with pytest.raises(FuenteNoDisponible):
        FuenteSecopDatosAbiertos().buscar(CONSULTA)


def test_el_secop_sin_red_se_declara_no_disponible(cliente_falso) -> None:
    cliente_falso(httpx.ConnectError("sin red"))
    with pytest.raises(FuenteNoDisponible):
        FuenteSecopDatosAbiertos().buscar(CONSULTA)


def test_el_secop_con_respuesta_inesperada_se_declara_no_disponible(cliente_falso) -> None:
    cliente_falso(httpx.Response(200, json={"mensaje": "otra cosa"}))
    with pytest.raises(FuenteNoDisponible, match="no se pudo interpretar"):
        FuenteSecopDatosAbiertos().buscar(CONSULTA)


# --------------------------------------------------------------------------------------
# Tienda Virtual
# --------------------------------------------------------------------------------------


def test_la_tienda_virtual_interpreta_un_catalogo(cliente_falso) -> None:
    catalogo = {
        "articulos": [
            {"nombre": "Balón de voleibol", "precio": "430.000", "unidad": "UND", "enlace": "https://x"},
            {"nombre": "Sin precio", "precio": "0"},
            "fila que no es un objeto",
        ]
    }
    cliente_falso(httpx.Response(200, json=catalogo))

    referencias = FuenteTiendaVirtual().buscar(CONSULTA)

    assert len(referencias) == 1
    assert referencias[0].valor == Decimal("430000")
    assert referencias[0].unidad == "UND"


def test_la_tienda_virtual_sin_resultados_se_declara_no_disponible(cliente_falso) -> None:
    cliente_falso(httpx.Response(200, json={"articulos": []}))
    with pytest.raises(FuenteNoDisponible, match="sin resultados"):
        FuenteTiendaVirtual().buscar(CONSULTA)


def test_la_tienda_virtual_con_respuesta_que_no_es_catalogo(cliente_falso) -> None:
    cliente_falso(httpx.Response(200, json={"error": "no autorizado"}))
    with pytest.raises(FuenteNoDisponible, match="catálogo"):
        FuenteTiendaVirtual().buscar(CONSULTA)


def test_la_tienda_virtual_sin_terminos_buscables_no_consulta() -> None:
    with pytest.raises(FuenteNoDisponible, match="términos buscables"):
        FuenteTiendaVirtual().buscar(ConsultaPrecio(descripcion="de la"))


def test_la_tienda_virtual_caida_se_declara_no_disponible(cliente_falso) -> None:
    cliente_falso(httpx.ReadTimeout("tiempo agotado"))
    with pytest.raises(FuenteNoDisponible):
        FuenteTiendaVirtual().buscar(CONSULTA)


# --------------------------------------------------------------------------------------
# Índice de precios al consumidor
# --------------------------------------------------------------------------------------


def test_el_ipc_lee_la_serie_del_archivo(tmp_path) -> None:
    ruta = tmp_path / "ipc.csv"
    ruta.write_text(
        "periodo,indice\n2026-01,100.00\n2026-02,100.85\nmal,99\n2026-03,\n",
        encoding="utf-8",
    )

    serie = FuenteIpcArchivo(ruta=str(ruta)).serie("2026-01", "2026-02")

    assert serie == {"2026-01": Decimal("100.00"), "2026-02": Decimal("100.85")}


def test_el_ipc_sin_archivo_dice_que_falta_descargarlo(tmp_path) -> None:
    fuente = FuenteIpcArchivo(ruta=str(tmp_path / "no_existe.csv"))
    with pytest.raises(FuenteNoDisponible, match="Descargue la serie del DANE"):
        fuente.serie("2026-01", "2026-11")


def test_el_ipc_sin_cobertura_del_periodo_lo_dice(tmp_path) -> None:
    ruta = tmp_path / "ipc.csv"
    ruta.write_text("periodo,indice\n2020-01,100\n", encoding="utf-8")
    with pytest.raises(FuenteNoDisponible, match="no cubre el periodo"):
        FuenteIpcArchivo(ruta=str(ruta)).serie("2026-01", "2026-11")


def test_el_ipc_con_archivo_ilegible_lo_dice(tmp_path) -> None:
    ruta = tmp_path / "ipc.csv"
    ruta.mkdir()  # una carpeta con el nombre del archivo
    with pytest.raises(FuenteNoDisponible):
        FuenteIpcArchivo(ruta=str(ruta)).serie("2026-01", "2026-11")


# --------------------------------------------------------------------------------------
# Asistente
# --------------------------------------------------------------------------------------


def test_sin_proveedor_el_asistente_declara_que_no_esta(monkeypatch) -> None:
    asistente = crear_asistente("ninguno")
    assert isinstance(asistente, AsistenteInactivo)
    assert asistente.disponible is False
    with pytest.raises(AsistenteNoDisponible, match="solo-reglas"):
        asistente.analizar(SOLICITUD)
    with pytest.raises(AsistenteNoDisponible, match="solo-reglas"):
        asistente.sintetizar(SOLICITUD)


def test_se_elige_el_proveedor_configurado() -> None:
    assert isinstance(crear_asistente("anthropic"), AsistenteAnthropic)
    assert isinstance(crear_asistente("deepseek"), AsistenteDeepSeek)
    assert crear_asistente("anthropic", "claude-sonnet-5-5").modelo == "claude-sonnet-5-5"
    assert crear_asistente("DeepSeek").modelo == "deepseek-chat"


def test_sin_credencial_el_asistente_no_consulta(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.asistente_ia.leer_credencial", lambda *a, **k: "")
    asistente = AsistenteAnthropic()
    assert asistente.disponible is False
    with pytest.raises(AsistenteNoDisponible, match="No hay credencial"):
        asistente.analizar(SOLICITUD)


def test_la_credencial_sale_de_la_variable_de_entorno(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave-de-prueba")
    assert leer_credencial("SUPERVISION_IA_CLAVE") == "clave-de-prueba"


def test_sin_variable_ni_objetivo_no_hay_credencial(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    assert leer_credencial("SUPERVISION_IA_CLAVE") == ""


def test_la_credencial_puede_venir_del_administrador_de_windows(monkeypatch) -> None:
    class Resultado:
        returncode = 0
        stdout = "clave-del-administrador\n"

    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.asistente_ia.os.name", "nt")
    monkeypatch.setattr(
        "app.adaptadores.asistente_ia.subprocess.run", lambda *a, **k: Resultado()
    )
    assert leer_credencial("SUPERVISION_IA_CLAVE", "DevBrain/Supervision/IA") == (
        "clave-del-administrador"
    )


def test_un_administrador_que_falla_no_rompe_la_lectura(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.asistente_ia.os.name", "nt")

    def explotar(*argumentos, **nombrados):
        raise OSError("no hay powershell")

    monkeypatch.setattr("app.adaptadores.asistente_ia.subprocess.run", explotar)
    assert leer_credencial("SUPERVISION_IA_CLAVE", "objetivo") == ""


def test_un_administrador_sin_la_credencial_devuelve_vacio(monkeypatch) -> None:
    class Resultado:
        returncode = 1
        stdout = ""

    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.asistente_ia.os.name", "nt")
    monkeypatch.setattr("app.adaptadores.asistente_ia.subprocess.run", lambda *a, **k: Resultado())
    assert leer_credencial("SUPERVISION_IA_CLAVE", "objetivo") == ""


def test_deepseek_interpreta_la_respuesta_en_json(monkeypatch, cliente_falso) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")
    contenido = json.dumps(
        {
            "hallazgos": [
                {
                    "perspectiva": "legal",
                    "severidad": "media",
                    "titulo": "Riesgo de concentración de proveedores",
                    "descripcion": "El mismo proveedor cotizó y resultó adjudicatario.",
                    "recomendacion": "Documentar la gestión de divulgación.",
                    "fundamento": "Ley 1150 de 2007, artículo 5.",
                },
                {"perspectiva": "inventada", "severidad": "media", "titulo": "x", "descripcion": "y"},
                {"perspectiva": "legal", "severidad": "media", "titulo": "", "descripcion": ""},
                "fila que no es un objeto",
            ],
            "sintesis": "El expediente requiere corregir el promedio del ítem 2.",
        }
    )
    cliente_falso(
        httpx.Response(200, json={"choices": [{"message": {"content": contenido}}]})
    )

    asistente = AsistenteDeepSeek()
    hallazgos = asistente.analizar(SOLICITUD)

    assert len(hallazgos) == 1
    assert hallazgos[0].regla == "IA-01"
    assert hallazgos[0].perspectiva is Perspectiva.LEGAL
    assert hallazgos[0].severidad is Severidad.MEDIA
    assert hallazgos[0].certeza is Certeza.SIN_VERIFICAR
    assert asistente.sintetizar(SOLICITUD).startswith("El expediente requiere")


def test_deepseek_con_respuesta_sin_json_se_declara_no_disponible(monkeypatch, cliente_falso) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")
    cliente_falso(
        httpx.Response(200, json={"choices": [{"message": {"content": "no traigo json"}}]})
    )
    with pytest.raises(AsistenteNoDisponible, match="no trae JSON"):
        AsistenteDeepSeek().analizar(SOLICITUD)


def test_deepseek_con_json_ilegible_se_declara_no_disponible(monkeypatch, cliente_falso) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")
    cliente_falso(
        httpx.Response(200, json={"choices": [{"message": {"content": "{roto: }"}}]})
    )
    with pytest.raises(AsistenteNoDisponible, match="JSON ilegible"):
        AsistenteDeepSeek().analizar(SOLICITUD)


def test_deepseek_con_error_del_servicio_se_declara_no_disponible(monkeypatch, cliente_falso) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")
    cliente_falso(httpx.Response(401, text="sin autorización"))
    with pytest.raises(AsistenteNoDisponible):
        AsistenteDeepSeek().analizar(SOLICITUD)


def test_deepseek_sin_credencial_no_consulta(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.asistente_ia.leer_credencial", lambda *a, **k: "")
    with pytest.raises(AsistenteNoDisponible, match="credencial"):
        AsistenteDeepSeek().analizar(SOLICITUD)
    with pytest.raises(AsistenteNoDisponible):
        AsistenteDeepSeek().sintetizar(SOLICITUD)


def test_anthropic_interpreta_la_respuesta(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")

    class Bloque:
        type = "text"
        text = json.dumps(
            {
                "hallazgos": [
                    {
                        "perspectiva": "precios",
                        "severidad": "alta",
                        "titulo": "Precio del ítem 16 fuera de rango",
                        "descripcion": "Catorce rodilleras por un millón es alto para el mercado.",
                        "recomendacion": "Pedir cotización adicional.",
                    }
                ],
                "sintesis": "Hay un riesgo de precio.",
            }
        )

    class Respuesta:
        content = [Bloque()]

    class Mensajes:
        def create(self, **argumentos):
            return Respuesta()

    class ClienteFalso:
        def __init__(self, **argumentos) -> None:
            self.messages = Mensajes()

    monkeypatch.setitem(
        __import__("sys").modules, "anthropic", type("m", (), {"Anthropic": ClienteFalso})
    )

    asistente = AsistenteAnthropic()
    hallazgos = asistente.analizar(SOLICITUD)

    assert hallazgos[0].perspectiva is Perspectiva.PRECIOS
    assert hallazgos[0].severidad is Severidad.ALTA
    assert asistente.sintetizar(SOLICITUD) == "Hay un riesgo de precio."


def test_anthropic_con_error_del_servicio_se_declara_no_disponible(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")

    class ClienteFalso:
        def __init__(self, **argumentos) -> None:
            raise RuntimeError("servicio caído")

    monkeypatch.setitem(
        __import__("sys").modules, "anthropic", type("m", (), {"Anthropic": ClienteFalso})
    )
    with pytest.raises(AsistenteNoDisponible, match="servicio caído"):
        AsistenteAnthropic().analizar(SOLICITUD)


def test_el_secop_tolera_una_fecha_ilegible(cliente_falso) -> None:
    filas = [
        {"nombre_del_procedimiento": "A", "precio_base": "100", "fecha_de_publicacion_del": "ayer"},
        {"nombre_del_procedimiento": "B", "precio_base": "200", "fecha_de_publicacion_del": 2026},
        {"nombre_del_procedimiento": "C", "precio_base": "300"},
    ]
    cliente_falso(httpx.Response(200, json=filas))

    referencias = FuenteSecopDatosAbiertos().buscar(CONSULTA)

    assert [r.fecha for r in referencias] == [None, None, None]


def test_deepseek_declara_su_disponibilidad_por_la_credencial(monkeypatch) -> None:
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave")
    assert AsistenteDeepSeek().disponible is True
    assert AsistenteAnthropic().disponible is True


# --------------------------------------------------------------------------------------
# Evidencia citable y consulta a prueba de apóstrofos
# --------------------------------------------------------------------------------------


def test_el_enlace_de_una_referencia_apunta_a_la_fila_y_no_al_conjunto_entero(
    cliente_falso,
) -> None:
    cliente_falso(
        httpx.Response(
            200,
            json=[
                {
                    ":id": "row-zgqb_6ee7.2gpf",
                    "referencia_del_proceso": "MC-RS-CGAO-030-2026",
                    "nombre_del_procedimiento": "Compra de material deportivo",
                    "precio_base": "12000000",
                    "fecha_de_publicacion_del": "2026-09-10T00:00:00.000",
                }
            ],
        )
    )

    (referencia,) = FuenteSecopDatosAbiertos().buscar(
        ConsultaPrecio(descripcion="Balón de voleibol", unspsc="49161500")
    )

    assert "row-zgqb_6ee7.2gpf" in referencia.enlace
    assert referencia.enlace.startswith("https://www.datos.gov.co/resource/")
    assert referencia.valor == Decimal("12000000")


def test_una_fila_sin_identificador_cita_el_conjunto_en_lugar_de_inventar_un_enlace(
    cliente_falso,
) -> None:
    cliente_falso(
        httpx.Response(
            200,
            json=[
                {
                    "nombre_del_procedimiento": "Compra de material deportivo",
                    "precio_base": "12000000",
                }
            ],
        )
    )

    (referencia,) = FuenteSecopDatosAbiertos().buscar(
        ConsultaPrecio(descripcion="Balón de voleibol")
    )

    assert referencia.enlace.endswith("/p6dx-8zbt.json")


def test_el_escape_duplica_la_comilla_simple_como_pide_soql() -> None:
    """Hoy la inyección en el ``$where`` está cerrada por el filtro de palabras, no por
    escape. El escape la cierra por diseño, que es lo que debe sostener la etapa siguiente,
    donde se consulta por documentos de identidad y no por palabras de un PDF."""
    assert _comilla_soql("O'Neill") == "O''Neill"
    assert _comilla_soql("balon") == "balon"
    assert _comilla_soql("a'b'c") == "a''b''c"


def test_el_literal_del_where_pasa_por_el_escape(cliente_falso) -> None:
    peticiones = cliente_falso(httpx.Response(200, json=[]))

    FuenteSecopDatosAbiertos().buscar(
        ConsultaPrecio(descripcion="balones de voleibol tamaño oficial", unspsc="49161500")
    )

    donde = peticiones[0].url.params["$where"]
    assert "voleibol" in donde
    assert donde.count("'") % 2 == 0, "las comillas del filtro deben quedar balanceadas"


def test_la_fuente_de_precios_reutiliza_el_cliente_que_le_inyectan() -> None:
    compartido = ClienteDatosAbiertos(
        transporte=transporte(httpx.Response(200, json=[])),
        ttl_cache=0.0,
        pausa_minima=0.0,
        reintentos=0,
    )
    fuente = FuenteSecopDatosAbiertos(cliente=compartido)

    assert fuente.buscar(CONSULTA) == ()
    assert fuente.buscar(CONSULTA) == ()
    assert fuente.cliente is compartido
    compartido.cerrar()
