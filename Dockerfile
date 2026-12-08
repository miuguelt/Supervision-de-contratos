# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:0.5-python3.12-bookworm-slim AS builder
WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY requirements.txt ./
RUN uv venv /app/.venv \
    && uv pip install --python /app/.venv/bin/python --no-cache -r requirements.txt

FROM python:3.12-slim AS runtime
# Sello del código desplegado: Coolify lo pasa como argumento de construcción.
ARG SUPERVISION_COMMIT=""
LABEL org.opencontainers.image.revision="${SUPERVISION_COMMIT}"
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata libarchive-tools \
    && ln -snf /usr/share/zoneinfo/America/Bogota /etc/localtime \
    && echo "America/Bogota" > /etc/timezone \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --shell /usr/sbin/nologin --create-home appuser \
    && mkdir -p /app/almacen /app/datos /app/respaldos /app/logs \
    && chown -R appuser:appgroup /app

COPY --from=builder --chown=appuser:appgroup /app/.venv /app/.venv
COPY --chown=appuser:appgroup app/ ./app/
COPY --chown=appuser:appgroup plantillas/ ./plantillas/

ENV SUPERVISION_COMMIT=${SUPERVISION_COMMIT} \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/tmp \
    TZ=America/Bogota \
    SUPERVISION_HOST=0.0.0.0 \
    SUPERVISION_PUERTO=8065 \
    SUPERVISION_MOTOR_BD=sqlite \
    SUPERVISION_SQLITE_RUTA=/app/datos/supervision.db \
    SUPERVISION_ALMACEN=/app/almacen \
    SUPERVISION_RESPALDOS=/app/respaldos

USER appuser
EXPOSE 8065

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8065/salud', timeout=3)"]

CMD ["sh", "-c", "python -m app.adaptadores.inicializar_bd && exec uvicorn app.main:aplicacion --host 0.0.0.0 --port 8065 --proxy-headers --forwarded-allow-ips '*'"]
