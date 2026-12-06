"""Asistente de análisis por interfaz de programación.

Complementa el catálogo de reglas con la lectura de riesgos que no están catalogados. Todo
hallazgo que venga del asistente sale marcado con certeza ``SIN_VERIFICAR`` y con el prefijo
``IA`` en su identificador, porque no es reproducible: el supervisor debe confirmarlo antes
de llevarlo al informe.

La credencial se lee de una variable de entorno o del Administrador de credenciales de
Windows. Nunca se escribe en el código, en los registros ni en la respuesta de la interfaz.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field

import httpx

from app.dominio.modelos import Certeza, Hallazgo, Perspectiva, Severidad
from app.puertos.ia import AsistenteNoDisponible, SolicitudAnalisis

INSTRUCCION = """Eres un analista de contratación pública colombiana que apoya al supervisor
de contratos del Centro de Gestión Agroempresarial del Oriente del SENA.

Recibes el resumen de un expediente contractual y la lista de hallazgos que un motor de
reglas deterministas ya detectó. Tu tarea es señalar riesgos adicionales que ese motor no
puede calcular, desde cuatro perspectivas: legal, ingeniería, precios y financiera.

Reglas de tu respuesta:
- No repitas un hallazgo que ya esté en la lista recibida.
- No afirmes cifras que no estén en el resumen. Si algo no se puede verificar, dilo.
- Cita la norma colombiana solo cuando estés seguro de su número y año.
- Escribe en español de Colombia, en oraciones completas, sin adornos.

Responde únicamente con un objeto JSON con esta forma:
{"hallazgos": [{"perspectiva": "legal|ingenieria|precios|financiera",
                "severidad": "alta|media|informativa",
                "titulo": "...", "descripcion": "...",
                "recomendacion": "...", "fundamento": "..."}],
 "sintesis": "un párrafo con la conclusión general del expediente"}"""


def leer_credencial(variable: str, objetivo: str = "") -> str:
    """Obtiene una credencial de la variable de entorno o del Administrador de credenciales.

    Devuelve cadena vacía cuando no la encuentra, para que quien llame decida si eso es un
    error. Nunca registra el valor.
    """
    valor = os.environ.get(variable, "").strip()
    if valor:
        return valor
    if not objetivo or os.name != "nt":
        return ""
    orden = (
        "$ErrorActionPreference='Stop';"
        "if (Get-Module -ListAvailable -Name CredentialManager) {"
        f"  (Get-StoredCredential -Target '{objetivo}')"
        "    .GetNetworkCredential().Password }"
    )
    try:
        resultado = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", orden],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return resultado.stdout.strip() if resultado.returncode == 0 else ""


def _hallazgos_desde_json(texto: str, origen: str) -> tuple[tuple[Hallazgo, ...], str]:
    """Interpreta la respuesta del asistente. Lanza si no es el JSON esperado."""
    bloque = re.search(r"\{.*\}", texto, re.DOTALL)
    if bloque is None:
        raise AsistenteNoDisponible(f"{origen}: la respuesta no trae JSON")
    try:
        datos = json.loads(bloque.group(0))
    except json.JSONDecodeError as error:
        raise AsistenteNoDisponible(f"{origen}: JSON ilegible ({error})") from error

    hallazgos: list[Hallazgo] = []
    for indice, crudo in enumerate(datos.get("hallazgos", []), start=1):
        if not isinstance(crudo, dict):
            continue
        try:
            perspectiva = Perspectiva(str(crudo.get("perspectiva", "")).strip().lower())
            severidad = Severidad(str(crudo.get("severidad", "")).strip().lower())
        except ValueError:
            continue
        titulo = str(crudo.get("titulo", "")).strip()
        descripcion = str(crudo.get("descripcion", "")).strip()
        if not titulo or not descripcion:
            continue
        hallazgos.append(
            Hallazgo(
                regla=f"IA-{indice:02d}",
                perspectiva=perspectiva,
                severidad=severidad,
                titulo=titulo,
                descripcion=descripcion,
                recomendacion=str(crudo.get("recomendacion", "")).strip(),
                fundamento=str(crudo.get("fundamento", "")).strip(),
                certeza=Certeza.SIN_VERIFICAR,
            )
        )
    return tuple(hallazgos), str(datos.get("sintesis", "")).strip()


def _texto_solicitud(solicitud: SolicitudAnalisis) -> str:
    previos = "\n".join(f"- {h}" for h in solicitud.hallazgos_previos) or "- (ninguno)"
    return (
        f"Objeto: {solicitud.objeto}\n"
        f"Modalidad: {solicitud.modalidad}\n\n"
        f"Resumen del expediente:\n{solicitud.resumen_expediente}\n\n"
        f"Hallazgos que ya detectó el motor de reglas:\n{previos}\n"
    )


@dataclass
class AsistenteAnthropic:
    """Asistente sobre la interfaz de programación de Anthropic."""

    modelo: str = "claude-opus-5"
    variable_clave: str = "SUPERVISION_IA_CLAVE"
    objetivo_credencial: str = "DevBrain/Supervision/IA"
    tiempo_espera: float = 90.0
    maximo_tokens: int = 4000
    nombre: str = "Anthropic"
    _cache: tuple[tuple[Hallazgo, ...], str] | None = field(default=None, repr=False)

    @property
    def disponible(self) -> bool:
        return bool(leer_credencial(self.variable_clave, self.objetivo_credencial))

    def _responder(self, solicitud: SolicitudAnalisis) -> tuple[tuple[Hallazgo, ...], str]:
        if self._cache is not None:
            return self._cache
        clave = leer_credencial(self.variable_clave, self.objetivo_credencial)
        if not clave:
            raise AsistenteNoDisponible(
                "No hay credencial del asistente. Configure SUPERVISION_IA_CLAVE o guarde la "
                f"credencial «{self.objetivo_credencial}» en el Administrador de credenciales."
            )
        try:
            import anthropic

            cliente = anthropic.Anthropic(api_key=clave, timeout=self.tiempo_espera)
            respuesta = cliente.messages.create(
                model=self.modelo,
                max_tokens=self.maximo_tokens,
                system=INSTRUCCION,
                messages=[{"role": "user", "content": _texto_solicitud(solicitud)}],
            )
            texto = "".join(
                bloque.text for bloque in respuesta.content if getattr(bloque, "type", "") == "text"
            )
        except AsistenteNoDisponible:
            raise
        except Exception as error:
            raise AsistenteNoDisponible(f"{self.nombre}: {error}") from error

        self._cache = _hallazgos_desde_json(texto, self.nombre)
        return self._cache

    def analizar(self, solicitud: SolicitudAnalisis) -> tuple[Hallazgo, ...]:
        return self._responder(solicitud)[0]

    def sintetizar(self, solicitud: SolicitudAnalisis) -> str:
        return self._responder(solicitud)[1]


@dataclass
class AsistenteDeepSeek:
    """Asistente sobre una interfaz compatible con OpenAI, como DeepSeek."""

    modelo: str = "deepseek-chat"
    url: str = "https://api.deepseek.com/chat/completions"
    variable_clave: str = "SUPERVISION_IA_CLAVE"
    objetivo_credencial: str = "DevBrain/OpenCode/DeepSeek"
    tiempo_espera: float = 90.0
    nombre: str = "DeepSeek"
    _cache: tuple[tuple[Hallazgo, ...], str] | None = field(default=None, repr=False)

    @property
    def disponible(self) -> bool:
        return bool(leer_credencial(self.variable_clave, self.objetivo_credencial))

    def _responder(self, solicitud: SolicitudAnalisis) -> tuple[tuple[Hallazgo, ...], str]:
        if self._cache is not None:
            return self._cache
        clave = leer_credencial(self.variable_clave, self.objetivo_credencial)
        if not clave:
            raise AsistenteNoDisponible("No hay credencial configurada para DeepSeek.")
        cuerpo = {
            "model": self.modelo,
            "messages": [
                {"role": "system", "content": INSTRUCCION},
                {"role": "user", "content": _texto_solicitud(solicitud)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        try:
            respuesta = httpx.post(
                self.url,
                json=cuerpo,
                headers={"Authorization": f"Bearer {clave}"},
                timeout=self.tiempo_espera,
            )
            respuesta.raise_for_status()
            texto = respuesta.json()["choices"][0]["message"]["content"]
        except Exception as error:
            raise AsistenteNoDisponible(f"{self.nombre}: {error}") from error

        self._cache = _hallazgos_desde_json(texto, self.nombre)
        return self._cache

    def analizar(self, solicitud: SolicitudAnalisis) -> tuple[Hallazgo, ...]:
        return self._responder(solicitud)[0]

    def sintetizar(self, solicitud: SolicitudAnalisis) -> str:
        return self._responder(solicitud)[1]


@dataclass
class AsistenteInactivo:
    """Asistente que declara que no hay proveedor configurado.

    Permite que el resto del sistema no tenga que preguntar si hay asistente: siempre hay
    uno, y este dice la verdad sobre su indisponibilidad.
    """

    nombre: str = "ninguno"

    @property
    def disponible(self) -> bool:
        return False

    def analizar(self, solicitud: SolicitudAnalisis) -> tuple[Hallazgo, ...]:
        raise AsistenteNoDisponible(
            "El análisis corre en modo solo-reglas: no hay asistente configurado."
        )

    def sintetizar(self, solicitud: SolicitudAnalisis) -> str:
        raise AsistenteNoDisponible(
            "El análisis corre en modo solo-reglas: no hay asistente configurado."
        )


def crear_asistente(proveedor: str, modelo: str = "") -> AsistenteAnthropic | AsistenteDeepSeek | AsistenteInactivo:
    """Construye el asistente según el proveedor configurado."""
    eleccion = (proveedor or "ninguno").strip().lower()
    if eleccion == "anthropic":
        return AsistenteAnthropic(modelo=modelo or "claude-opus-5")
    if eleccion == "deepseek":
        return AsistenteDeepSeek(modelo=modelo or "deepseek-chat")
    return AsistenteInactivo()
