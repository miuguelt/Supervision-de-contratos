"""Lector multimodal opcional para carátulas de pólizas en imagen.

Complementa el OCR local cuando una carátula escaneada conserva campos vacíos o valores
con descuadre aritmético. Es estrictamente opcional: si no hay credencial configurada,
la aplicación trabaja 100 % offline con RapidOCR y el flujo asistido en portal web.
"""

from __future__ import annotations

import base64
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from app.adaptadores.asistente_ia import leer_credencial
from app.puertos.ia import AsistenteNoDisponible

INSTRUCCION_CARATULA_POLIZA = """Eres un especialista en extracción documental de pólizas de cumplimiento estatales en Colombia.

Analiza con extrema precisión las imágenes adjuntas de la carátula de la póliza y extrae ÚNICAMENTE los datos claramente legibles.

Reglas estrictas:
- NUNCA inventes, supongas ni completes valores que no aparezcan visibles. Si un campo no es legible o no aparece, déjalo como cadena vacía "" o null.
- Presta especial atención para no confundir 0 con O, 0 con 8, ni 1 con I o l en números de póliza, certificado, anexo, código de seguridad y montos en pesos colombianos.
- Formatea todas las fechas como YYYY-MM-DD (o null si no aparece).
- Formatea los montos monetarios con punto decimal estándar y sin separador de miles (por ejemplo "1031819.30"), o null si no es legible.

Responde ÚNICAMENTE con un objeto JSON válido con exactamente esta estructura:
{
  "aseguradora": "",
  "numero_poliza": "",
  "anexo": "",
  "certificado": "",
  "codigo_seguridad": "",
  "fecha_expedicion": null,
  "fecha_aprobacion": null,
  "total_asegurado": null,
  "url_qr": "",
  "amparos": [
    {"nombre": "", "desde": null, "hasta": null, "valor": null}
  ]
}"""


def _primera_credencial(*pares: tuple[str, str]) -> str:
    """Busca la primera credencial disponible en variables de entorno o Windows."""
    for variable, objetivo in pares:
        if variable:
            directa = os.environ.get(variable, "").strip()
            if directa:
                return directa
        if objetivo:
            guardada = leer_credencial(variable, objetivo)
            if guardada:
                return guardada
    return ""


def _extraer_json_caratula(texto: str, origen: str) -> dict[str, Any]:
    """Interpreta la respuesta JSON del modelo multimodal o lanza ``AsistenteNoDisponible``."""
    bloque = re.search(r"\{.*\}", texto or "", re.DOTALL)
    if bloque is None:
        raise AsistenteNoDisponible(f"{origen}: la respuesta de visión no trae JSON.")
    try:
        datos = json.loads(bloque.group(0))
    except json.JSONDecodeError as error:
        raise AsistenteNoDisponible(
            f"{origen}: JSON ilegible en lectura multimodal ({error})."
        ) from error
    if not isinstance(datos, dict):
        raise AsistenteNoDisponible(f"{origen}: la respuesta de visión no es un objeto JSON.")
    return datos


@dataclass
class LectorPolizaVisionGemini:
    """Lector multimodal sobre la API REST de Google Gemini."""

    modelo: str = "gemini-2.5-flash"
    tiempo_espera: float = 45.0
    nombre: str = "Gemini Visión"
    url_base: str = "https://generativelanguage.googleapis.com/v1beta/models"

    def _credencial(self) -> str:
        return _primera_credencial(
            ("SUPERVISION_VISION_CLAVE", "DevBrain/Supervision/Gemini"),
            ("GEMINI_API_KEY", ""),
        )

    @property
    def disponible(self) -> bool:
        return bool(self._credencial())

    def leer_caratula(
        self, imagenes_png: Sequence[bytes], nombre_archivo: str = ""
    ) -> dict[str, Any]:
        if not imagenes_png:
            raise AsistenteNoDisponible(f"{self.nombre}: no hay imágenes de carátula para leer.")
        clave = self._credencial()
        if not clave:
            raise AsistenteNoDisponible(
                "No hay credencial de visión Gemini. Configure SUPERVISION_VISION_CLAVE, "
                "GEMINI_API_KEY o la credencial «DevBrain/Supervision/Gemini»."
            )
        partes: list[dict[str, Any]] = [
            {
                "text": (
                    f"{INSTRUCCION_CARATULA_POLIZA}\n\n"
                    f"Archivo analizado: {nombre_archivo or 'poliza.pdf'}"
                )
            }
        ]
        for img in imagenes_png[:3]:
            partes.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.b64encode(img).decode("ascii"),
                    }
                }
            )
        cuerpo = {
            "contents": [{"parts": partes}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            },
        }
        url = f"{self.url_base.rstrip('/')}/{self.modelo}:generateContent"
        try:
            respuesta = httpx.post(
                url,
                json=cuerpo,
                headers={"x-goog-api-key": clave},
                timeout=self.tiempo_espera,
            )
            respuesta.raise_for_status()
            payload = respuesta.json()
            candidatos = payload.get("candidates") or []
            partes_resp = (
                candidatos[0].get("content", {}).get("parts", []) if candidatos else []
            )
            texto = "".join(str(p.get("text", "")) for p in partes_resp if isinstance(p, dict))
        except AsistenteNoDisponible:
            raise
        except Exception as error:
            raise AsistenteNoDisponible(f"{self.nombre}: {error}") from error
        return _extraer_json_caratula(texto, self.nombre)


@dataclass
class LectorPolizaVisionAnthropic:
    """Lector multimodal sobre la API de mensajes de Anthropic."""

    modelo: str = "claude-sonnet-4-5"
    tiempo_espera: float = 45.0
    maximo_tokens: int = 2000
    nombre: str = "Anthropic Visión"

    def _credencial(self) -> str:
        return _primera_credencial(
            ("SUPERVISION_VISION_CLAVE", "DevBrain/Supervision/IA"),
            ("SUPERVISION_IA_CLAVE", ""),
        )

    @property
    def disponible(self) -> bool:
        return bool(self._credencial())

    def leer_caratula(
        self, imagenes_png: Sequence[bytes], nombre_archivo: str = ""
    ) -> dict[str, Any]:
        if not imagenes_png:
            raise AsistenteNoDisponible(f"{self.nombre}: no hay imágenes de carátula para leer.")
        clave = self._credencial()
        if not clave:
            raise AsistenteNoDisponible(
                "No hay credencial de visión Anthropic. Configure SUPERVISION_VISION_CLAVE, "
                "SUPERVISION_IA_CLAVE o la credencial «DevBrain/Supervision/IA»."
            )
        bloques: list[dict[str, Any]] = []
        for img in imagenes_png[:3]:
            bloques.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(img).decode("ascii"),
                    },
                }
            )
        bloques.append(
            {
                "type": "text",
                "text": (
                    f"Extrae los campos JSON de la carátula de póliza del archivo "
                    f"«{nombre_archivo or 'poliza.pdf'}»."
                ),
            }
        )
        try:
            import anthropic

            cliente = anthropic.Anthropic(api_key=clave, timeout=self.tiempo_espera)
            respuesta = cliente.messages.create(
                model=self.modelo,
                max_tokens=self.maximo_tokens,
                system=INSTRUCCION_CARATULA_POLIZA,
                messages=[{"role": "user", "content": bloques}],
            )
            texto = "".join(
                bloque.text
                for bloque in respuesta.content
                if getattr(bloque, "type", "") == "text"
            )
        except AsistenteNoDisponible:
            raise
        except Exception as error:
            raise AsistenteNoDisponible(f"{self.nombre}: {error}") from error
        return _extraer_json_caratula(texto, self.nombre)


@dataclass
class LectorPolizaVisionInactivo:
    """Lector nulo cuando la visión multimodal está deshabilitada o sin credencial."""

    nombre: str = "ninguno"

    @property
    def disponible(self) -> bool:
        return False

    def leer_caratula(
        self, imagenes_png: Sequence[bytes], nombre_archivo: str = ""
    ) -> dict[str, Any]:
        raise AsistenteNoDisponible(
            "No hay lector multimodal de pólizas configurado o falta la credencial."
        )


def crear_lector_poliza_vision(
    proveedor: str = "auto", modelo: str = ""
) -> LectorPolizaVisionGemini | LectorPolizaVisionAnthropic | LectorPolizaVisionInactivo:
    """Construye el lector multimodal según el proveedor configurado o disponibilidad."""
    eleccion = (proveedor or "auto").strip().lower()
    if eleccion == "gemini":
        return LectorPolizaVisionGemini(modelo=modelo or "gemini-2.5-flash")
    if eleccion == "anthropic":
        return LectorPolizaVisionAnthropic(modelo=modelo or "claude-sonnet-4-5")
    if eleccion == "ninguno":
        return LectorPolizaVisionInactivo()

    gemini = LectorPolizaVisionGemini(modelo=modelo or "gemini-2.5-flash")
    if gemini.disponible:
        return gemini
    anthropic_lector = LectorPolizaVisionAnthropic(modelo=modelo or "claude-sonnet-4-5")
    if anthropic_lector.disponible:
        return anthropic_lector
    return LectorPolizaVisionInactivo()
