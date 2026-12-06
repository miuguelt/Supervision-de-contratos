# ADR-002. Persistencia SQLite local, respaldos verificados y empaquetado Docker

- **Estado:** aceptada
- **Fecha:** 2026-11-28
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

En el diseño inicial (`ADR-001`), la aplicación intentaba conectarse a PostgreSQL local
(`127.0.0.1:5434`) y, si faltaban credenciales o el servicio no respondía, operaba sobre
`RepositorioMemoria` en RAM. Esto provocaba dos pérdidas prácticas al reiniciar el servidor:

1. Todo el histórico de análisis e informes editados en memoria desaparecía al apagar la
   aplicación, dejando huérfanas las carpetas de archivos en `almacen/`.
2. Los expedientes recién cargados antes de ejecutar el análisis solo vivían en la sesión del
   navegador y no quedaban registrados en el histórico hasta analizarlos.
3. No existía una copia de seguridad autocontenida que permitiera reconstruir los contratos o
   el proyecto completo tras una falla o migración de entorno.

## Decisión

### SQLite como motor predeterminado de persistencia

Se adopta `RepositorioSqlite` (`app/adaptadores/repositorio_sqlite.py`, archivo
`datos/supervision.db` con modo WAL) como motor predeterminado tanto en ejecución nativa como
en contenedores. Se conserva `RepositorioPostgres` como opción explícita cuando se configure
`SUPERVISION_MOTOR_BD=postgres`, usando SQLite como respaldo persistente (nunca RAM volátil)
si PostgreSQL no responde.

### Registro inmediato y organización ordenada de expedientes

- Al cargar documentos (`POST /api/expedientes` o `POST /api/expedientes/ejemplo`), los
  archivos fuente se almacenan en `almacen/<carpeta>/fuentes/` (separados de `salidas/`) y se
  registra de inmediato un borrador con estado `cargado` en SQLite.
- Al identificar el número de proceso en el análisis, la carpeta se organiza automáticamente
  como `almacen/<numero_proceso>__<id>/` conservando compatibilidad de acceso por su sufijo.
- Al iniciar el servidor, se auto-importan las carpetas previas existentes en `almacen/` que
  aún no figuren en SQLite y, si falta la base de datos pero existe una instantánea previa en
  `respaldos/actual/supervision.db`, se autorrecupera al arrancar.

### Copias de seguridad automáticas con verificación SHA-256

`ServicioRespaldos` (`app/servicios/respaldos.py`) mantiene en `respaldos/actual/` una
instantánea viva sincronizada tras cada carga, análisis, edición o borrado (copia caliente de
SQLite vía `sqlite3.Connection.backup`, expedientes completos, plantilla institucional
`GCCON-F-031` y `manifiesto.json` con huellas SHA-256), además de instantáneas `.zip` rotadas
en `respaldos/instantaneas/` y exportación/restauración verificada por SHA-256 desde la API y
la interfaz web.

### Empaquetado reproducible para despliegue en contenedores

Se incorporan `Dockerfile` (multi-stage con `uv` y usuario no privilegiado `appuser`),
`docker-compose.yml` (con volúmenes nombrados `supervision_almacen`, `supervision_datos`,
`supervision_respaldos` y `supervision_logs`, `HEALTHCHECK` nativo en Python y sin secretos
embebidos) y `.dockerignore`. En desarrollo local Windows el código sigue corriendo
nativamente con validación estática de los manifiestos Docker.

## Consecuencias

- Ningún archivo cargado ni contrato seguido se pierde al reiniciar la aplicación o el
  contenedor.
- Cada contrato y el proyecto completo pueden exportarse y reconstruirse con verificación de
  integridad SHA-256.
- El núcleo de dominio (`app/dominio/`) permanece 100 % puro sin dependencias de E/S.
