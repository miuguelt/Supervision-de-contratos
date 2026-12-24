# ADR-016. Contratos compartidos, PostgreSQL principal y caché por SHA-256

- **Estado:** aceptada
- **Fecha:** 2026-12-24
- **Ámbito:** `_projects/Supervision de contratos`
- **Complementa:** ADR-002, ADR-005, ADR-010 y ADR-013

## Contexto

Con `ADR-013`, cada usuario ya reutilizaba su propio contrato al repetir documentos o el
número del proceso, pero la búsqueda estaba aislada por `usuario_id`. Cuando un segundo
supervisor subía el mismo contrato, el sistema abría un registro paralelo, volvía a transferir
y copiar todos los archivos, repetía el reconocimiento óptico tras un reinicio y dejaba sin
arrastrar el trabajo previo (informe, hallazgos, pagos, entregas y bitácora).

Además, el candado `CANDADO_ANALISIS` solo protegía un proceso en memoria, el inventario de
documentos (`ADR-005`) vivía por carpeta y la caché de lectura de `leer_documento` vivía solo
en RAM.

## Decisión

1. **PostgreSQL como motor principal.** `SUPERVISION_MOTOR_BD` toma `postgres` por defecto.
   SQLite (`datos/supervision.db`) permanece como respaldo opcional de contingencia cuando
   PostgreSQL no está disponible y `SUPERVISION_BD_ESTRICTA=false`, y para pruebas aisladas.
   No se crea una segunda base de datos: se amplía el esquema existente.
2. **Un solo contrato colaborativo por `numero_proceso`.** En PostgreSQL, el índice único pasa
   de `(usuario_id, numero_proceso)` a `(numero_proceso)` sobre registros activos
   (`WHERE numero_proceso <> '' AND archivado_en IS NULL`).
3. **Verificación escalonada por prueba documental (Ley 1581).**
   - **Vínculo automático (prueba fuerte):** cuando un segundo usuario aporta el mismo
     `numero_proceso` y al menos 2 documentos coincidentes por `SHA-256` (o el único documento
     si el contrato solo tiene 1), o al menos el 50 % de los archivos del contrato coinciden por
     `SHA-256` sin contradecir otro `numero_proceso` conocido.
   - **Solicitud de acceso (coincidencia débil):** cuando solo coincide el `numero_proceso` o
     un único documento en un contrato de varios archivos. No se revela el contenido del
     contrato y se registra una solicitud pendiente para el propietario y coordinación en una
     bandeja interna de la aplicación.
4. **Permisos del colaborador.** Un colaborador vinculado tiene edición completa (leer, agregar
   documentos, editar informe, hallazgos, pagos, entregas y modificaciones). Solo el propietario
   o coordinación pueden eliminar el contrato, retirar colaboradores o aprobar/rechazar
   solicitudes. Cada acción conserva autoría en auditoría y bitácora.
5. **Preflight por `SHA-256`, índice de huellas y caché persistente.**
   - `POST /api/expedientes/preflight` recibe solo `[nombre, tamano_bytes, sha256]` calculados
     en el navegador (`crypto.subtle.digest`) para reconocer contratos existentes sin subir
     archivos repetidos.
   - `documentos_indice` indexa cada archivo cargado por `sha256` y `analisis_id`, eliminando el
     recorrido en disco para detectar coincidencias.
   - `cache_lectura_documento` persiste el resultado de lectura y clasificación por
     `(sha256, version_extractor)` para reutilizarlo entre contratos y tras reinicios.
6. **Concurrencia optimista y bloqueo transaccional.** `analisis.version` detecta ediciones
   simultáneas y devuelve `409 Conflict` con aviso de recarga. En PostgreSQL, cada mutación
   adquiere `pg_advisory_xact_lock` sobre el identificador del contrato.
7. **Fusión automática al migrar duplicados previos.** La migración idempotente agrupa los
   contratos activos por `proceso_comparable(numero_proceso)`, conserva el más completo o
   reciente como principal, une colaboradores, índices de documentos y archivos faltantes, y
   archiva el duplicado (`archivado_en`, `fusionado_en_id`) con asiento en
   `registro_auditoria`.

## Consecuencias

- Un segundo supervisor reutiliza al instante todo el expediente y el trabajo previo cuando
  acredita posesión fuerte del proceso.
- El navegador evita transferir PDF ya cargados y la caché persistente reduce la re-lectura en
  frío de minutos a milisegundos.
- La protección contra acceso indebido a contratos ajenos se apoya en la prueba documental
  `SHA-256` y la bandeja interna de aprobación.
- Si cambia la lógica de extracción o clasificación, hay que incrementar
  `VERSION_CACHE_LECTURA` para invalidar entradas previas.
