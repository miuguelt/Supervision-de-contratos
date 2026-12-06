"""Tier 3 — lector multimodal opcional de carátulas de póliza."""

from __future__ import annotations

import json
import sys

import httpx
import pytest

from app.adaptadores.lector_poliza_ia import (
    LectorPolizaVisionAnthropic,
    LectorPolizaVisionGemini,
    LectorPolizaVisionInactivo,
    crear_lector_poliza_vision,
)
from app.puertos.ia import AsistenteNoDisponible, LectorPolizaVision

pytestmark = pytest.mark.tier3


def test_los_lectores_cumplen_el_puerto_y_resuelven_fabrica(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_VISION_CLAVE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.leer_credencial", lambda *a, **k: "")

    for lector in (
        LectorPolizaVisionGemini(),
        LectorPolizaVisionAnthropic(),
        LectorPolizaVisionInactivo(),
    ):
        assert isinstance(lector, LectorPolizaVision)

    inactivo = crear_lector_poliza_vision("ninguno")
    assert isinstance(inactivo, LectorPolizaVisionInactivo)
    assert inactivo.disponible is False
    with pytest.raises(AsistenteNoDisponible):
        inactivo.leer_caratula((b"png",), "poliza.pdf")

    assert isinstance(crear_lector_poliza_vision("auto"), LectorPolizaVisionInactivo)
    assert isinstance(crear_lector_poliza_vision("gemini", "gemini-2.5-pro"), LectorPolizaVisionGemini)
    assert isinstance(crear_lector_poliza_vision("anthropic"), LectorPolizaVisionAnthropic)

    monkeypatch.setenv("GEMINI_API_KEY", "clave-gemini")
    assert isinstance(crear_lector_poliza_vision("auto"), LectorPolizaVisionGemini)

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave-claude")
    assert isinstance(crear_lector_poliza_vision("auto"), LectorPolizaVisionAnthropic)


def test_gemini_vision_interpreta_json_y_degrada_ante_fallas(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_VISION_CLAVE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.leer_credencial", lambda *a, **k: "")

    sin_clave = LectorPolizaVisionGemini()
    assert sin_clave.disponible is False
    with pytest.raises(AsistenteNoDisponible, match="No hay credencial"):
        sin_clave.leer_caratula((b"png",), "poliza.pdf")
    with pytest.raises(AsistenteNoDisponible, match="no hay imágenes"):
        sin_clave.leer_caratula((), "poliza.pdf")

    monkeypatch.setenv("GEMINI_API_KEY", "clave-gemini")
    peticiones: list[httpx.Request] = []
    payload_poliza = {
        "aseguradora": "Compañía Mundial de Seguros S.A.",
        "numero_poliza": "B-100087722",
        "anexo": "0",
        "certificado": "22340752",
        "codigo_seguridad": "L2rE1qZPv01TIQHuUqUnfg==",
        "fecha_expedicion": "2026-11-19",
        "total_asegurado": "3095457.90",
        "amparos": [
            {"nombre": "Cumplimiento", "desde": "2026-11-18", "hasta": "2027-06-18", "valor": "1031819.30"},
            {"nombre": "Calidad de los elementos", "desde": "2026-11-18", "hasta": "2027-06-18", "valor": "2063638.60"},
        ],
    }

    def manejar(req: httpx.Request) -> httpx.Response:
        peticiones.append(req)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": json.dumps(payload_poliza)}]}}
                ]
            },
        )

    def post_falso(url, **kwargs):
        req = httpx.Request("POST", url, json=kwargs.get("json"), headers=kwargs.get("headers"))
        with httpx.Client(transport=httpx.MockTransport(manejar)) as cli:
            return cli.send(req)

    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.httpx.post", post_falso)
    datos = LectorPolizaVisionGemini().leer_caratula((b"png-bytes",), "CUM_100087722.pdf")
    assert datos["numero_poliza"] == "B-100087722"
    assert len(datos["amparos"]) == 2
    assert peticiones[0].headers["x-goog-api-key"] == "clave-gemini"

    # Error HTTP
    def post_error(url, **kwargs):
        req = httpx.Request("POST", url)
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as cli:
            return cli.send(req)

    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.httpx.post", post_error)
    with pytest.raises(AsistenteNoDisponible, match="Gemini Visión"):
        LectorPolizaVisionGemini().leer_caratula((b"png-bytes",), "CUM_100087722.pdf")

    # Respuesta sin JSON
    def post_sin_json(url, **kwargs):
        req = httpx.Request("POST", url)
        resp = httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "sin json"}]}}]})
        with httpx.Client(transport=httpx.MockTransport(lambda r: resp)) as cli:
            return cli.send(req)

    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.httpx.post", post_sin_json)
    with pytest.raises(AsistenteNoDisponible, match="no trae JSON"):
        LectorPolizaVisionGemini().leer_caratula((b"png-bytes",), "CUM_100087722.pdf")


def test_anthropic_vision_interpreta_json_y_degrada_ante_fallas(monkeypatch) -> None:
    monkeypatch.delenv("SUPERVISION_VISION_CLAVE", raising=False)
    monkeypatch.delenv("SUPERVISION_IA_CLAVE", raising=False)
    monkeypatch.setattr("app.adaptadores.lector_poliza_ia.leer_credencial", lambda *a, **k: "")

    with pytest.raises(AsistenteNoDisponible, match="No hay credencial"):
        LectorPolizaVisionAnthropic().leer_caratula((b"png",), "p.pdf")
    with pytest.raises(AsistenteNoDisponible, match="no hay imágenes"):
        LectorPolizaVisionAnthropic().leer_caratula((), "p.pdf")

    monkeypatch.setenv("SUPERVISION_IA_CLAVE", "clave-claude")

    class Bloque:
        type = "text"
        text = json.dumps({"numero_poliza": "B-100087722", "amparos": []})

    class Respuesta:
        content = [Bloque()]

    class Mensajes:
        def create(self, **kwargs):
            return Respuesta()

    class ClienteFalso:
        def __init__(self, **kwargs):
            self.messages = Mensajes()

    monkeypatch.setitem(sys.modules, "anthropic", type("m", (), {"Anthropic": ClienteFalso}))
    datos = LectorPolizaVisionAnthropic().leer_caratula((b"png",), "p.pdf")
    assert datos["numero_poliza"] == "B-100087722"

    class ClienteRoto:
        def __init__(self, **kwargs):
            raise RuntimeError("fallo de red")

    monkeypatch.setitem(sys.modules, "anthropic", type("m", (), {"Anthropic": ClienteRoto}))
    with pytest.raises(AsistenteNoDisponible, match="fallo de red"):
        LectorPolizaVisionAnthropic().leer_caratula((b"png",), "p.pdf")
