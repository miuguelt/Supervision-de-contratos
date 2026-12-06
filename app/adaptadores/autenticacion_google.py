"""Adaptador de autenticación con Google OAuth 2.0 (PKCE) y gestor de sesiones."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.puertos.autenticacion import (
    ErrorAutenticacion,
    IdentidadGoogle,
)


def generar_pkce() -> tuple[str, str]:
    """Genera un par (code_verifier, code_challenge S256) conforme a RFC 7636."""
    verificador = secrets.token_urlsafe(48)
    resumen = hashlib.sha256(verificador.encode("ascii")).digest()
    desafio = base64.urlsafe_b64encode(resumen).rstrip(b"=").decode("ascii")
    return verificador, desafio


@dataclass
class GestorSesiones:
    """Firma y verifica cargas útiles en cookies HTTP usando HMAC-SHA256."""

    secreto: str
    ttl_segundos: int = 28800  # 8 horas

    def __post_init__(self) -> None:
        if not self.secreto:
            raise ValueError("El secreto de sesión no puede estar vacío.")

    def firmar(self, carga: dict[str, object], ttl_segundos: int | None = None) -> str:
        ahora = int(time.time())
        expira = ahora + (self.ttl_segundos if ttl_segundos is None else ttl_segundos)
        datos = {**carga, "iat": ahora, "exp": expira}
        bruto = json.dumps(datos, separators=(",", ":"), sort_keys=True).encode("utf-8")
        cuerpo = base64.urlsafe_b64encode(bruto).rstrip(b"=").decode("ascii")
        firma = self._firmar_texto(cuerpo)
        return f"{cuerpo}.{firma}"

    def verificar(self, token: str) -> dict[str, object] | None:
        if not token or "." not in token:
            return None
        cuerpo, firma_recibida = token.rsplit(".", 1)
        firma_esperada = self._firmar_texto(cuerpo)
        if not hmac.compare_digest(firma_recibida, firma_esperada):
            return None
        try:
            relleno = "=" * (-len(cuerpo) % 4)
            datos = json.loads(base64.urlsafe_b64decode(cuerpo + relleno).decode("utf-8"))
        except Exception:
            return None
        if not isinstance(datos, dict):
            return None
        exp = datos.get("exp")
        if not isinstance(exp, int) or exp < int(time.time()):
            return None
        return datos

    def _firmar_texto(self, texto: str) -> str:
        mac = hmac.new(
            self.secreto.encode("utf-8"),
            texto.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")


@dataclass
class AdaptadorGoogleOAuth:
    """Cliente OAuth 2.0 / OIDC para iniciar sesión con Google."""

    client_id: str
    client_secret: str
    tiempo_espera: float = 10.0

    URL_AUTORIZACION = "https://accounts.google.com/o/oauth2/v2/auth"
    URL_TOKEN = "https://oauth2.googleapis.com/token"
    URL_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"

    def construir_url_autorizacion(
        self,
        *,
        state: str,
        code_challenge: str,
        redirect_uri: str,
    ) -> str:
        if not self.client_id:
            raise ErrorAutenticacion("Falta configurar SUPERVISION_GOOGLE_CLIENT_ID.")
        parametros = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{self.URL_AUTORIZACION}?{urlencode(parametros)}"

    def intercambiar_codigo(
        self,
        *,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> IdentidadGoogle:
        if not self.client_id or not self.client_secret:
            raise ErrorAutenticacion(
                "Faltan las credenciales de Google OAuth en la configuración."
            )
        try:
            with httpx.Client(timeout=self.tiempo_espera) as cliente:
                resp_token = cliente.post(
                    self.URL_TOKEN,
                    data={
                        "code": code,
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                        "code_verifier": code_verifier,
                    },
                )
                if resp_token.status_code != 200:
                    raise ErrorAutenticacion(
                        f"Google rechazó el intercambio del código ({resp_token.status_code})."
                    )
                tokens = resp_token.json()
                access_token = str(tokens.get("access_token") or "")
                if not access_token:
                    raise ErrorAutenticacion("Google no devolvió un token de acceso válido.")

                resp_info = cliente.get(
                    self.URL_USERINFO,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if resp_info.status_code != 200:
                    raise ErrorAutenticacion(
                        f"No se pudo consultar el perfil en Google ({resp_info.status_code})."
                    )
                perfil = resp_info.json()
        except httpx.HTTPError as error:
            raise ErrorAutenticacion("No fue posible comunicarse con Google OAuth.") from error

        sub = str(perfil.get("sub") or "").strip()
        correo = str(perfil.get("email") or "").strip().lower()
        nombre = str(perfil.get("name") or correo).strip()
        verificado = bool(perfil.get("email_verified"))
        if not sub or not correo:
            raise ErrorAutenticacion("El perfil de Google no contiene identificador ni correo.")
        if not verificado:
            raise ErrorAutenticacion("La cuenta de Google debe tener el correo verificado.")
        return IdentidadGoogle(
            sub=sub,
            correo=correo,
            nombre=nombre,
            correo_verificado=verificado,
        )
