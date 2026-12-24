"""Cargar otra vez un documento lo reconoce, y cargar otra vez un contrato lo continúa."""

from __future__ import annotations

import io
import os
import shutil
import threading
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.servicios import ingesta
from app.servicios.carga_documentos import mensaje_de_carga
from app.servicios.ingesta import ArchivoRelacionado, Expedientes, ResultadoCarga
from tests.tier2.test_regresion_auditoria import _contrato, _guardar, _leer, servidor  # noqa: F401
from tests.tier2.test_seguridad_y_usuarios import _iniciar_sesion, entorno_seguro  # noqa: F401

pytestmark = pytest.mark.tier2

PROCESO = "MC-RS-CGAO-500-2026"


def _xml(texto: str) -> bytes:
    return f"<nota>{texto}</nota>".encode()


def _carta(proceso: str) -> bytes:
    """Carta de aceptación mínima: el lector toma de ella el número del proceso."""
    from docx import Document

    documento = Document()
    documento.add_paragraph("CARTA DE ACEPTACIÓN DE OFERTA")
    documento.add_paragraph(f"Proceso No. {proceso}")
    salida = io.BytesIO()
    documento.save(salida)
    return salida.getvalue()


def _oficio(texto: str) -> bytes:
    from docx import Document

    documento = Document()
    documento.add_paragraph(texto)
    salida = io.BytesIO()
    documento.save(salida)
    return salida.getvalue()


def _zip(**archivos: bytes) -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as paquete:
        for nombre, contenido in archivos.items():
            paquete.writestr(nombre.replace("__", "/") + ".xml", contenido)
    return salida.getvalue()


def _partes(archivos: dict[str, bytes]):
    return [("archivos", (n, c, "application/octet-stream")) for n, c in archivos.items()]


def _cargar(cliente, archivos: dict[str, bytes], ruta: str = "/api/expedientes", estado: int = 200):
    respuesta = cliente.post(ruta, files=_partes(archivos))
    assert respuesta.status_code == estado, respuesta.text
    return respuesta.json()


def _claves(cliente) -> set[str]:
    return {f["identificador"] for f in cliente.get("/api/analisis").json()["analisis"]}


def _nombres(main, carpeta: str) -> list[str]:
    return [os.path.basename(r) for r in main.expedientes.archivos(carpeta)]


@pytest.fixture()
def cliente(servidor):  # noqa: F811
    return TestClient(servidor.aplicacion)


def _sin_lecturas(main, monkeypatch) -> None:
    def fallar(*_args, **_kwargs):
        raise AssertionError("No debía leer documentos: ya estaban todos.")

    monkeypatch.setattr(main, "clasificar_documentos", fallar)


# ------------------------------------------------------------------ archivos repetidos


def test_agregar_un_documento_repetido_solo_avisa(cliente, servidor, monkeypatch) -> None:  # noqa: F811
    carga = _cargar(cliente, {"a.xml": _xml("a")})
    _sin_lecturas(servidor, monkeypatch)

    repetido = _cargar(cliente, {"a.xml": _xml("a")}, f"/api/expedientes/{carga['expediente']}/documentos")

    assert repetido["agregados"] == 0
    assert repetido["ya_cargados"] == [{"nombre": "a.xml", "existente": "a.xml"}]
    assert repetido["mensaje"] == "«a.xml» ya está cargado en este contrato."
    assert [d["nombre"] for d in repetido["documentos"]] == ["a.xml"]
    assert _nombres(servidor, carga["expediente"]) == ["a.xml"]


def test_una_mezcla_guarda_lo_nuevo_y_nombra_lo_repetido(cliente, servidor) -> None:  # noqa: F811
    carga = _cargar(cliente, {"a.xml": _xml("a")})
    datos = _cargar(
        cliente,
        {"copia.xml": _xml("a"), "b.xml": _xml("b"), "a.xml": _xml("otra"), "nota.txt": b"x"},
        f"/api/expedientes/{carga['expediente']}/documentos",
    )
    assert datos["agregados"] == 2
    assert datos["ya_cargados"] == [{"nombre": "copia.xml", "existente": "a.xml"}]
    assert datos["rechazados"] == ["nota.txt"]
    assert "se guardó como «a (2).xml»" in datos["mensaje"]
    assert sorted(_nombres(servidor, carga["expediente"])) == ["a (2).xml", "a.xml", "b.xml"]


def test_los_repetidos_dentro_de_un_zip_se_reconocen(cliente, servidor) -> None:  # noqa: F811
    carga = _cargar(cliente, {"a.xml": _xml("a")})
    paquete = _zip(uno__a=_xml("a"), dos__b=_xml("b"), tres__c=_xml("b"))
    datos = _cargar(cliente, {"p.zip": paquete}, f"/api/expedientes/{carga['expediente']}/documentos")
    assert datos["agregados"] == 1
    assert len(datos["ya_cargados"]) == 2
    assert _nombres(servidor, carga["expediente"]) == ["a.xml", "b.xml"]


def test_un_zip_danado_no_deja_archivos_sueltos(cliente, servidor) -> None:  # noqa: F811
    carga = _cargar(cliente, {"a.xml": _xml("a")})
    malo = io.BytesIO()
    with zipfile.ZipFile(malo, "w") as paquete:
        paquete.writestr("bueno.xml", _xml("bueno"))
        paquete.writestr("../escape.xml", _xml("malo"))
    archivos = {"b.xml": _xml("b"), "p.zip": malo.getvalue()}
    for ruta in (f"/api/expedientes/{carga['expediente']}/documentos", f"/api/analisis/{carga['analisis']}/documentos"):
        _cargar(cliente, archivos, ruta, 400)
    assert _nombres(servidor, carga["expediente"]) == ["a.xml"]
    _cargar(cliente, archivos, estado=400)
    assert len(_claves(cliente)) == 1


def test_un_disco_que_falla_a_mitad_retira_lo_copiado(tmp_path, monkeypatch) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    original, copias = shutil.copyfile, []

    def copiar(origen, destino):
        if copias:
            raise OSError("disco lleno")
        copias.append(destino)
        return original(origen, destino)

    monkeypatch.setattr(shutil, "copyfile", copiar)
    with pytest.raises(OSError, match="disco lleno"):
        expedientes.agregar_archivos(identificador, [("a.xml", _xml("a")), ("b.xml", _xml("b"))])
    assert expedientes.archivos(identificador) == ()


def test_una_carpeta_en_uso_conserva_su_nombre(tmp_path, monkeypatch) -> None:
    """El respaldo puede estar leyendo un archivo justo cuando el análisis renombra la carpeta."""
    monkeypatch.setattr(ingesta, "PAUSA_RENOMBRAR_SEG", 0)
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    original, fallos = os.replace, [PermissionError()] * ingesta.INTENTOS_RENOMBRAR

    def renombrar(origen, destino):
        if fallos:
            raise fallos.pop()
        original(origen, destino)

    monkeypatch.setattr(os, "replace", renombrar)
    assert expedientes.organizar_carpeta(identificador, PROCESO) == identificador
    fallos.append(PermissionError())
    assert expedientes.organizar_carpeta(identificador, PROCESO) == f"{PROCESO}__{identificador}"


def test_dos_envios_simultaneos_guardan_uno(cliente, servidor) -> None:  # noqa: F811
    carga = _cargar(cliente, {"a.xml": _xml("a")})
    respuestas: list[dict] = []

    def enviar(ruta: str, archivos: dict[str, bytes]) -> None:
        respuestas.append(_cargar(cliente, archivos, ruta))

    def en_paralelo(ruta: str, archivos: dict[str, bytes]) -> None:
        hilos = [threading.Thread(target=enviar, args=(ruta, archivos)) for _ in range(3)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join(60)

    en_paralelo(f"/api/expedientes/{carga['expediente']}/documentos", {"b.xml": _xml("b")})
    assert sorted(r["agregados"] for r in respuestas) == [0, 0, 1]
    assert _nombres(servidor, carga["expediente"]) == ["a.xml", "b.xml"]

    respuestas.clear()
    en_paralelo("/api/expedientes", {"nuevo.xml": _xml("nuevo")})
    assert len({r["analisis"] for r in respuestas}) == 1
    assert len(_claves(cliente)) == 2


def test_repetir_en_un_contrato_guardado_no_analiza_ni_escribe_bitacora(
    cliente, servidor, monkeypatch  # noqa: F811
) -> None:
    clave = _guardar(servidor, _contrato(PROCESO))
    ruta = f"/api/analisis/{clave}/documentos?reanalizar=false"
    nuevo = _cargar(cliente, {"a.xml": _xml("a"), "p.zip": _zip(b=_xml("b"))}, ruta)
    assert nuevo["agregados"] == 2
    asientos = _leer(servidor, clave).bitacora.asientos
    # La bitácora nombra los documentos guardados, no el paquete en que llegaron.
    assert {f.nombre for f in asientos[-1].fuentes} == {"a.xml", "b.xml"}

    _sin_lecturas(servidor, monkeypatch)
    repetido = _cargar(cliente, {"a.xml": _xml("a")}, f"/api/analisis/{clave}/documentos")
    assert repetido["agregados"] == 0
    assert "ya está cargado" in repetido["mensaje"]
    assert _leer(servidor, clave).bitacora.asientos == asientos

    _cargar(cliente, {"x.txt": b"x"}, ruta, 400)
    _cargar(cliente, {"vacio.xml": b""}, ruta, 400)


# ------------------------------------------------------------------ contratos repetidos


def test_cargar_otra_vez_los_mismos_archivos_abre_el_contrato_guardado(
    cliente, servidor, monkeypatch  # noqa: F811
) -> None:
    archivos = {"a.xml": _xml("a"), "b.xml": _xml("b")}
    primera = _cargar(cliente, archivos)
    assert primera["reutilizado"] is False
    _sin_lecturas(servidor, monkeypatch)
    segunda = _cargar(cliente, archivos)
    assert segunda["reutilizado"] is True
    assert segunda["analisis"] == primera["analisis"]
    assert segunda["agregados"] == 0
    assert _claves(cliente) == {primera["analisis"]}


def test_un_proceso_guardado_recibe_los_documentos_nuevos(cliente, servidor) -> None:  # noqa: F811
    clave = _guardar(servidor, _contrato(PROCESO))
    datos = _cargar(cliente, {"Carta de aceptación.docx": _carta(PROCESO)})
    assert datos["reutilizado"] is True
    assert datos["analisis"] == clave
    assert _claves(cliente) == {clave}
    assert _leer(servidor, clave).metadatos["carpeta"] == datos["expediente"]
    # Lo ya registrado del contrato sigue en su sitio.
    assert _leer(servidor, clave).expediente.numero_contrato == "CO1.PCCNTR.1234"


def test_un_documento_sin_tipo_reconocido_sigue_al_proceso_que_cita(cliente, servidor) -> None:  # noqa: F811
    clave = _guardar(servidor, _contrato(PROCESO))
    datos = _cargar(cliente, {"Escaneo 7.docx": _oficio(f"Respuesta del proceso {PROCESO}")})
    assert datos["analisis"] == clave
    # Si cita dos procesos no se adivina de cuál es.
    ambiguo = _cargar(cliente, {"Escaneo 8.docx": _oficio(f"{PROCESO} y MC-RS-CGAO-501-2026")})
    assert ambiguo["reutilizado"] is False
    assert _claves(cliente) == {clave, ambiguo["analisis"]}


def test_un_documento_comun_no_mezcla_dos_procesos(cliente) -> None:
    rut = _xml("rut del contratista")
    uno = _cargar(cliente, {"rut.xml": rut, "Carta de aceptación.docx": _carta(PROCESO)})
    cliente.post(f"/api/expedientes/{uno['expediente']}/analizar", json={})
    otro = _cargar(
        cliente, {"rut.xml": rut, "Carta de aceptación.docx": _carta("MC-RS-CGAO-501-2026")}
    )
    assert otro["reutilizado"] is False
    assert otro["analisis"] != uno["analisis"]


def test_el_contrato_de_otra_persona_no_se_toca(entorno_seguro) -> None:  # noqa: F811
    main = entorno_seguro
    with TestClient(main.aplicacion) as a, TestClient(main.aplicacion) as b:
        _iniciar_sesion(a, "code_sup_a")
        _iniciar_sesion(b, "code_sup_b")
        # Coincidencia débil (1 de 3 archivos): no revela ni toca el contrato de A, crea solicitud.
        de_a = _cargar(a, {"a.xml": _xml("a"), "b.xml": _xml("b"), "c.xml": _xml("c")})
        de_b = _cargar(b, {"a.xml": _xml("a")})
        assert de_b["reutilizado"] is False
        assert de_b["solicitud_creada"] is True
        assert de_b["analisis"] == ""
        assert b.get(f"/api/analisis/{de_a['analisis']}").status_code == 403


def test_al_analizar_un_borrador_se_integra_a_su_contrato(cliente, servidor) -> None:  # noqa: F811
    borrador = _cargar(cliente, {"Carta de aceptación.docx": _carta(PROCESO), "b.xml": _xml("b")})
    clave = _guardar(servidor, _contrato(PROCESO))

    datos = cliente.post(
        f"/api/expedientes/{borrador['expediente']}/analizar",
        json={"analisis_id": borrador["analisis"], "tipos": {"b.xml": "factura"}},
    ).json()

    assert datos["analisis"] == clave
    assert "sin crear otro" in datos["mensaje"]
    assert {d["nombre"]: d["tipo"] for d in datos["documentos"]}["b.xml"] == "factura"
    assert _claves(cliente) == {clave}
    assert not servidor.expedientes.existe(borrador["expediente"])
    assert _nombres(servidor, datos["carpeta"]) == ["b.xml", "Carta de aceptación.docx"]


def test_un_borrador_con_trabajo_propio_no_se_integra(cliente, servidor) -> None:  # noqa: F811
    integrar = servidor._integrar_borrador_en_su_contrato
    borrador = _cargar(cliente, {"a.xml": _xml("a")})
    clave, carpeta = borrador["analisis"], borrador["expediente"]
    assert integrar(clave, carpeta, "", {}) is None, "sin número no se sabe de qué contrato es"
    assert integrar(clave, carpeta, PROCESO, {}) is None, "nadie más tiene ese proceso"

    otro = _guardar(servidor, _contrato(PROCESO))
    # Un documento agregado sin analizar deja un asiento: ya es trabajo de la persona.
    _cargar(cliente, {"b.xml": _xml("b")}, f"/api/analisis/{clave}/documentos?reanalizar=false")
    assert integrar(clave, carpeta, PROCESO, {}) is None
    assert _claves(cliente) == {clave, otro}
    assert _nombres(servidor, carpeta) == ["a.xml", "b.xml"]


def test_si_no_se_puede_retirar_el_borrador_no_se_pierde_nada(
    cliente, servidor, monkeypatch  # noqa: F811
) -> None:
    borrador = _cargar(cliente, {"Carta de aceptación.docx": _carta(PROCESO)})
    clave = _guardar(servidor, _contrato(PROCESO))

    def en_uso(_carpeta):
        raise OSError("abierto en otro programa")

    monkeypatch.setattr(servidor.expedientes, "eliminar", en_uso)
    datos = cliente.post(f"/api/expedientes/{borrador['expediente']}/analizar", json={}).json()
    assert datos["analisis"] == clave
    assert _claves(cliente) == {clave, borrador["analisis"]}


def test_el_ejemplo_ya_analizado_no_se_duplica(cliente, servidor, tmp_path, monkeypatch) -> None:  # noqa: F811
    (tmp_path / "doc").mkdir()
    (tmp_path / "doc" / "Carta de aceptación.docx").write_bytes(_carta(PROCESO))
    raiz = os.path.abspath(servidor.expedientes.raiz)
    monkeypatch.setattr(servidor.expedientes, "raiz", raiz)
    monkeypatch.chdir(tmp_path)
    primero = cliente.post("/api/expedientes/ejemplo").json()
    analizado = cliente.post(f"/api/expedientes/{primero['expediente']}/analizar", json={})
    assert analizado.status_code == 200, analizado.text
    segundo = cliente.post("/api/expedientes/ejemplo").json()
    assert segundo["reutilizado"] is True
    assert segundo["analisis"] == primero["analisis"]
    assert _claves(cliente) == {primero["analisis"]}


# ------------------------------------------------------------------ mensajes


def test_el_mensaje_resume_las_listas_largas() -> None:
    repetidos = tuple(ArchivoRelacionado(f"{n}.pdf", f"{n}.pdf") for n in range(7))
    texto = mensaje_de_carga(
        ResultadoCarga(guardados=("x", "y"), ya_cargados=repetidos, rechazados=("a.txt", "b.txt"))
    )
    assert texto.startswith("Se agregaron 2 documentos. Ya están cargados en este contrato: «0.pdf»")
    assert "«4.pdf» y 2 más." in texto
    assert "No se cargaron «a.txt» y «b.txt»" in texto
    assert "como «orig.pdf»" in mensaje_de_carga(
        ResultadoCarga(ya_cargados=(ArchivoRelacionado("copia.pdf", "orig.pdf"),))
    )
