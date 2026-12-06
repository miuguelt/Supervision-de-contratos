# ADR-009: Higiene pública del repositorio y estrategia de volúmenes bajo Ley 1581 de 2012

- **Estado:** Aceptada
- **Fecha:** 2026-12-06
- **Contexto:** El repositorio se publica de forma pública en GitHub y se despliega en VPS mediante Coolify. Anteriormente quedaron rastreados expedientes reales en `doc/`, datos de una persona natural en `ejemplos/informe_completo.json` y rastros locales de agentes IA.

## Decisión

### 1. Clasificación de activos («Público por defecto = solo código y configuración sin datos»)
1. **Público en Git:** código fuente (`app/`), pruebas automatizadas (`tests/` con datos sintéticos), documentación técnica (`docs/`), scripts de despliegue (`Dockerfile`, `docker-compose.yml`, `.env.example`) y plantillas institucionales vacías explícitamente autorizadas en `.devbrain/public-assets.allowlist` (`plantillas/GCCON-F-031-informe-supervision.docx`).
2. **Solo en variables de entorno (`.env` / secretos de Coolify):** credenciales, `DATABASE_URL`, `SUPERVISION_SESION_SECRETO`, `SUPERVISION_DATA_ROOT`, `SUPERVISION_IA_CLAVE`, tokens Socrata y parámetros de instancia.
3. **Excluidos de Git y de la imagen Docker:** expedientes reales (`doc/`, `almacen/`, `expedientes/`, `uploads/`, `storage/`), bases locales (`*.db`, `*.sqlite*`), respaldos (`respaldos/`), documentos ofimáticos/binarios no autorizados, `ejemplos/` (en imagen Docker) y rastros de agentes IA.
4. **Compuerta automática:** `Test-DevBrainRepoHygiene.ps1` y `Invoke-DevBrainGitGate.ps1` bloquean cualquier intento futuro de rastrear carpetas operativas, extensiones documentales/binarias, nombres con señales de PII o archivos > 1 MB que no figuren en `.devbrain/public-assets.allowlist`.

### 2. Topología de volúmenes en VPS/Coolify (4 dominios)
El servicio `supervision` corre con sistema de archivos raíz en solo lectura (`read_only: true`), capacidades Linux eliminadas (`cap_drop: [ALL]`), `no-new-privileges:true`, usuario no privilegiado `appuser` (`UID/GID 10001`) y `tmpfs` en `/tmp` (`noexec,nosuid`) para que ningún temporal de OCR/PDF persista en capas del contenedor.

Los datos persistentes se montan desde el host mediante `${SUPERVISION_DATA_ROOT}` (sobre partición o volumen cifrado en reposo en el VPS) en cuatro dominios independientes:

| Dominio | Montaje | Contenido | Política Ley 1581 / Seguridad |
|---|---|---|---|
| `almacen` | `${SUPERVISION_DATA_ROOT}/almacen:/app/almacen` | Expedientes PDF/DOCX cargados (contienen PII) | Permisos host `0700`, `10001:10001`, sin exposición HTTP directa; descarga autenticada |
| `respaldos` | `${SUPERVISION_DATA_ROOT}/respaldos:/app/respaldos` | Copias calientes e instantáneas `.zip` | Permisos `0700`; respaldo externo cifrado (regla 3-2-1) y rotación acotada |
| `datos` | `${SUPERVISION_DATA_ROOT}/datos:/app/datos` | Caché reconstruible de vistas previas e `ipc_dane.csv` | Sin PII; reconstruible ante pérdida |
| `logs` | `${SUPERVISION_DATA_ROOT}/logs:/app/logs` | Trazas técnicas operativas | Sin PII (prohibido registrar cédulas, nombres o payloads de expedientes); rotación `json-file` (`10m` × `5`) |

### 3. Aprovisionamiento previo en el servidor VPS
Antes del primer despliegue en Coolify:
```bash
mkdir -p /srv/datos/supervision/{almacen,respaldos,datos,logs}
chown -R 10001:10001 /srv/datos/supervision
chmod 700 /srv/datos/supervision /srv/datos/supervision/almacen /srv/datos/supervision/respaldos
chmod 750 /srv/datos/supervision/datos /srv/datos/supervision/logs
```

### 4. Cumplimiento Ley 1581 de 2012 (Colombia)
- **Minimización y finalidad:** los datos personales viven exclusivamente en PostgreSQL (red privada `coolify`) y en `${SUPERVISION_DATA_ROOT}/almacen`; nunca en el repositorio ni en la imagen.
- **Temporalidad y supresión:** los archivos temporales de extracción/OCR residen únicamente en `/tmp` (`tmpfs` en RAM, volátil al reiniciar) y el borrado de un expediente elimina su carpeta de `almacen/` y su registro en base de datos.
- **Trazabilidad:** `SUPERVISION_VERSION_POLITICA_DATOS` y `SUPERVISION_AUTH_OBLIGATORIA=true` en producción exigen aceptación y autenticación antes de consultar expedientes.

## Consecuencias
- Clonar el repositorio ya no expone expedientes reales ni datos de terceros; las pruebas que dependen de `doc/` se omiten de forma explícita con `skipif` cuando la carpeta local no existe.
- Todo cambio futuro en activos públicos binarios requiere una entrada justificada en `.devbrain/public-assets.allowlist`.
