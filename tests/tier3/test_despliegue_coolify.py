"""Verificación estática de los artefactos de despliegue remoto en Coolify."""

from __future__ import annotations

import os
import re

import yaml

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_docker_compose_despliega_solo_la_aplicacion_en_red_coolify() -> None:
    ruta = os.path.join(RAIZ, "docker-compose.yml")
    with open(ruta, encoding="utf-8") as archivo:
        contenido = archivo.read()
    datos = yaml.safe_load(contenido)

    servicios = datos["services"]
    assert list(servicios.keys()) == ["supervision"]

    servicio = servicios["supervision"]
    assert "depends_on" not in servicio
    assert "ports" not in servicio
    assert servicio["expose"] == ["8065"]
    assert servicio["networks"] == ["coolify"]

    redes = datos["networks"]
    assert redes == {"coolify": {"external": True}}

    assert servicio["read_only"] is True
    assert servicio["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in servicio["security_opt"]
    assert any(t.startswith("/tmp:") for t in servicio["tmpfs"])
    assert servicio["logging"]["driver"] == "json-file"
    assert servicio["logging"]["options"]["max-size"] == "10m"

    entorno = servicio["environment"]
    assert entorno["TZ"] == "America/Bogota"
    assert entorno["TMPDIR"] == "/tmp"
    assert entorno["SUPERVISION_MOTOR_BD"] == "postgres"
    assert entorno["SUPERVISION_BD_ESTRICTA"] == "true"

    montajes = servicio["volumes"]
    volumenes_declarados = datos["volumes"]
    for dominio in ("almacen", "respaldos", "datos", "logs"):
        nombre_volumen = f"supervision_{dominio}"
        assert f"{nombre_volumen}:/app/{dominio}" in montajes
        assert nombre_volumen in volumenes_declarados

    # Coolify rechaza interpolación de variables (${...}) en el origen de volumes.
    assert "${" not in "\n".join(montajes)

    # El sello del código viaja al build y a la ejecución. Con ":-" y no ":?" para que la
    # ausencia del dato no impida desplegar: /salud dirá "desconocido" en lugar de mentir.
    assert servicio["build"]["args"]["SUPERVISION_COMMIT"].startswith("${SOURCE_COMMIT")
    assert "SUPERVISION_COMMIT" in entorno

    # Variables externas exigidas: DATABASE_URL y SUPERVISION_SESION_SECRETO.
    variables_exigidas = sorted(set(re.findall(r"\$\{([A-Z0-9_]+):\?", contenido)))
    assert variables_exigidas == [
        "DATABASE_URL",
        "SUPERVISION_SESION_SECRETO",
    ]


def test_dockerfile_cumple_estandar_zona_horaria_y_usuario_no_privilegiado() -> None:
    ruta = os.path.join(RAIZ, "Dockerfile")
    with open(ruta, encoding="utf-8") as archivo:
        contenido = archivo.read()

    assert "tzdata" in contenido
    assert "TZ=America/Bogota" in contenido
    assert "USER appuser" in contenido
    assert "HEALTHCHECK" in contenido
    assert "--proxy-headers" in contenido
    assert "app.adaptadores.inicializar_bd" in contenido
    assert contenido.index("app.adaptadores.inicializar_bd") < contenido.index("uvicorn")
    assert "ejemplos/" not in contenido
    assert "doc/" not in contenido

    # Los ARG son por etapa: si queda en el builder, el commit sale vacío y nadie se entera.
    assert "ARG SUPERVISION_COMMIT" in contenido
    assert "SUPERVISION_COMMIT=${SUPERVISION_COMMIT}" in contenido
    assert "org.opencontainers.image.revision" in contenido
    assert contenido.index("FROM python:3.12-slim AS runtime") < contenido.index(
        "ARG SUPERVISION_COMMIT"
    )
