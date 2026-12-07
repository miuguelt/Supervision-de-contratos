"""Tier 3 — Pruebas del adaptador Google OAuth 2.0 (PKCE) y gestor de sesiones."""

from __future__ import annotations

import json
import time

import httpx
import pytest

from app.adaptadores.autenticacion_google import (
    AdaptadorGoogleOAuth,
    GestorSesiones,
    generar_pkce,
)
from app.puertos.autenticacion import ErrorAutenticacion

pytestmark = pytest.mark.tier3


def test_pkce_genera_par_valido() -> None:
    verificador, desafio = generar_pkce()
    assert len(verificador) >= 43
    assert len(desafio) >= 43
    assert verificador != desafio


def test_gestor_sesiones_firma_verifica_y_rechaza_manipulacion() -> None:
    gestor = GestorSesiones(secreto="secreto-de-prueba-estable", ttl_segundos=300)
    token = gestor.firmar({"uid": "usuario-1", "rol": "supervisor"})
    carga = gestor.verificar(token)
    assert carga is not None
    assert carga["uid"] == "usuario-1"
    assert carga["rol"] == "supervisor"

    # Firma manipulada
    cuerpo, firma = token.rsplit(".", 1)
    alterado = f"{cuerpo}.{'A' if firma[0] != 'A' else 'B'}{firma[1:]}"
    assert gestor.verificar(alterado) is None
    assert gestor.verificar("sin-punto") is None

    # Token vencido
    vencido = gestor.firmar({"uid": "usuario-1"}, ttl_segundos=-1)
    assert gestor.verificar(vencido) is None


def test_adaptador_google_construye_url_con_pkce() -> None:
    adaptador = AdaptadorGoogleOAuth(
        client_id="cid-123",
        client_secret="csec-456",
    )
    url = adaptador.construir_url_autorizacion(
        state="st-1",
        code_challenge="ch-1",
        redirect_uri="http://127.0.0.1:8065/api/auth/google/callback",
    )
    assert "accounts.google.com/o/oauth2/v2/auth" in url
    assert "client_id=cid-123" in url
    assert "state=st-1" in url
    assert "code_challenge=ch-1" in url
    assert "code_challenge_method=S256" in url
    assert "scope=openid+email" in url
    assert "profile" not in url


def test_adaptador_google_intercambia_codigo_solo_con_correo_sin_nombre(monkeypatch) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if str(request.url) == AdaptadorGoogleOAuth.URL_TOKEN:
            return httpx.Response(200, json={"access_token": "tok-abc"})
        return httpx.Response(
            200,
            json={
                "sub": "sub-sin-nombre",
                "email": "Admin.SoloCorreo@gmail.com",
                "email_verified": True,
            },
        )

    transporte = httpx.MockTransport(responder)
    cliente_real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda *a, **kw: cliente_real(*a, **{**kw, "transport": transporte})
    )

    adaptador = AdaptadorGoogleOAuth(client_id="cid", client_secret="sec")
    identidad = adaptador.intercambiar_codigo(
        code="cod-1",
        code_verifier="ver-1",
        redirect_uri="http://127.0.0.1:8065/api/auth/google/callback",
    )
    assert identidad.sub == "sub-sin-nombre"
    assert identidad.correo == "admin.solocorreo@gmail.com"
    assert identidad.nombre == "admin.solocorreo@gmail.com"


def test_adaptador_google_intercambia_codigo_y_valida_correo(monkeypatch) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if str(request.url) == AdaptadorGoogleOAuth.URL_TOKEN:
            return httpx.Response(200, json={"access_token": "tok-abc"})
        if str(request.url) == AdaptadorGoogleOAuth.URL_USERINFO:
            return httpx.Response(
                200,
                json={
                    "sub": "sub-999",
                    "email": "Supervisor.CGAO@gmail.com",
                    "name": "Supervisor Prueba",
                    "email_verified": True,
                },
            )
        return httpx.Response(404)

    transporte = httpx.MockTransport(responder)
    cliente_real = httpx.Client

    def _crear_cliente(*args, **kwargs):
        kwargs["transport"] = transporte
        return cliente_real(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _crear_cliente)

    adaptador = AdaptadorGoogleOAuth(client_id="cid", client_secret="sec")
    identidad = adaptador.intercambiar_codigo(
        code="cod-1",
        code_verifier="ver-1",
        redirect_uri="http://127.0.0.1:8065/api/auth/google/callback",
    )
    assert identidad.sub == "sub-999"
    assert identidad.correo == "supervisor.cgao@gmail.com"
    assert identidad.correo_verificado is True


def test_adaptador_google_rechaza_correo_no_verificado(monkeypatch) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if str(request.url) == AdaptadorGoogleOAuth.URL_TOKEN:
            return httpx.Response(200, json={"access_token": "tok-abc"})
        return httpx.Response(
            200,
            json={
                "sub": "sub-999",
                "email": "sin.verificar@gmail.com",
                "email_verified": False,
            },
        )

    transporte = httpx.MockTransport(responder)
    cliente_real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda *a, **kw: cliente_real(*a, **{**kw, "transport": transporte})
    )

    adaptador = AdaptadorGoogleOAuth(client_id="cid", client_secret="sec")
    with pytest.raises(ErrorAutenticacion, match="verificado"):
        adaptador.intercambiar_codigo(
            code="cod-1",
            code_verifier="ver-1",
            redirect_uri="http://127.0.0.1:8065/api/auth/google/callback",
        )
