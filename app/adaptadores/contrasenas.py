"""Gestión segura de contraseñas para cuentas locales.

Usa ``hashlib.scrypt`` (biblioteca estándar de Python) con sal aleatoria por
usuario y comparación en tiempo constante mediante ``hmac.compare_digest``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

_LONGITUD_MINIMA = 8
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64


def validar_politica_contrasena(clave: str) -> str | None:
    """Valida requisitos mínimos de fortaleza. Devuelve mensaje de error o ``None``."""
    if not clave or len(clave) < _LONGITUD_MINIMA:
        return f"La contraseña debe tener al menos {_LONGITUD_MINIMA} caracteres."
    if not re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", clave):
        return "La contraseña debe incluir al menos una letra."
    if not re.search(r"\d", clave):
        return "La contraseña debe incluir al menos un número."
    return None


def cifrar_contrasena(clave: str) -> str:
    """Genera un resumen seguro con sal aleatoria usando scrypt."""
    error = validar_politica_contrasena(clave)
    if error:
        raise ValueError(error)
    sal = secrets.token_bytes(16)
    resumen = hashlib.scrypt(
        clave.encode("utf-8"),
        salt=sal,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${sal.hex()}${resumen.hex()}"


def verificar_contrasena(clave: str, hash_almacenado: str) -> bool:
    """Verifica una contraseña en tiempo constante contra un hash ``scrypt``."""
    if not clave or not hash_almacenado:
        return False
    partes = hash_almacenado.split("$")
    if len(partes) != 3 or partes[0] != "scrypt":
        return False
    try:
        sal = bytes.fromhex(partes[1])
        esperado = bytes.fromhex(partes[2])
    except ValueError:
        return False
    if not sal or not esperado:
        return False
    calculado = hashlib.scrypt(
        clave.encode("utf-8"),
        salt=sal,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(esperado),
    )
    return hmac.compare_digest(calculado, esperado)
