# Análisis de contratos y generación del informe de supervisión — CGAO

Aplicación web local para el Centro de Gestión Agroempresarial del Oriente (SENA, Vélez,
Santander). Recibe los documentos de un expediente contractual del SECOP II, los analiza
desde cuatro perspectivas —legal, ingeniería, precios y financiera— y genera el informe de
supervisión en el formato institucional **GCCON-F-031**, idéntico al que hoy se diligencia a
mano.

## Qué hace

1. **Carga.** Recibe PDF, Word, Excel, XML (facturas electrónicas UBL 2.1 de la DIAN) e
   imágenes (PNG, JPG y JPEG). Antes de transferir archivos repetidos, la verificación previa
   por huella SHA-256 (`POST /api/expedientes/preflight`) reconoce contratos ya guardados y
   aprovecha el índice `documentos_indice` para evitar duplicados. Guarda los documentos en
   una carpeta propia del expediente y detecta el tipo de cada archivo por su código de
   formato (`GCCON-F-0xx`), por su nombre y por su contenido. La detección se puede corregir
   en pantalla.
2. **Extrae.** Saca del expediente el número del proceso, el objeto, la modalidad, el
   presupuesto, el valor adjudicado, el adjudicatario, el plazo, el lugar, los códigos
   UNSPSC, el cronograma, las garantías exigidas, el certificado de disponibilidad
   presupuestal, los proponentes, las obligaciones de los estudios previos y la tabla
   completa del estudio de mercado. Cada dato recuerda de qué documento y de qué página salió.
   Para la etapa de ejecución y cierre (`app/servicios/extraccion_ejecucion.py`), lee pólizas
   y aprobaciones de garantía, facturas en PDF y XML UBL 2.1 de la DIAN, planillas PILA,
   certificados de antecedentes, actas de inicio y recibo, informes del contratista,
   certificaciones bancarias, notas de entrada, soportes SST/ambientales y modificaciones
   contractuales. En páginas escaneadas e imágenes aplica reconocimiento óptico local
   (`rapidocr-onnxruntime` con respaldo en `Windows.Media.Ocr` y memoria persistente en
   `datos/cache/ocr/`), lee códigos QR con `zxing-cpp` y ofrece lectura multimodal opcional
   de carátulas de pólizas (`app/adaptadores/lector_poliza_ia.py`, desactivada de forma
   predeterminada). En la mínima cuantía, donde no hay minuta, el contrato se arma con la
   carta de aceptación de la oferta (GCCON-F-083) —contratista, documento con dígito de
   verificación, objeto aceptado, supervisor designado y clasificación de la información—, con
   el certificado del repositorio de datos —número del contrato, fecha de suscripción y valor—
   y con el registro presupuestal del compromiso que descarga el SIIF Nación.
3. **Analiza.** Corre 52 reglas deterministas con su fundamento normativo y, si hay un
   asistente configurado, agrega los riesgos que el catálogo no calcula. Contrasta los
   precios contra los datos abiertos del SECOP II, la Tienda Virtual del Estado y el IPC del
   DANE; la fuente que no responde se informa y el hallazgo queda como «sin verificar».
4. **Modifica.** Arma la Sección 7 para los seis tipos de modificación del SENA, consolida
   las solicitudes de materiales de varias áreas y lleva una bitácora del trámite: guarda cada
   archivo cargado con su huella SHA-256, conserva las advertencias entre sesiones —el tope del
   50 %, el saldo del certificado de disponibilidad, los precios que no coinciden con la oferta
   adjudicada, la facturación por encima del valor vigente— y deja que el supervisor las marque
   como atendidas o las acepte con una constancia motivada que el informe cita. Cada movimiento
   queda encadenado por huella, así que la bitácora se puede comprobar. Al final del panel
   redacta el correo con el que el supervisor le pide a la Subdirección del Centro que
   autorice la modificación —con el asunto, las cifras en letras y números, el fundamento
   normativo y los anexos que exige cada tipo— y la lista de pasos del contratista, del
   supervisor y de la Subdirección para que el otrosí quede en firme: solicitud antes del
   vencimiento, certificado de disponibilidad previo, certificado modificatorio de garantías
   y publicación en el SECOP II dentro de los tres días hábiles. Cada paso dice en qué norma
   se funda y si el expediente lo acredita, lo incumple o no se puede comprobar.
5. **Genera.** Llena la plantilla real del SENA y entrega el `.docx`. Lo que falte sale
   marcado como «POR DILIGENCIAR» y resaltado, nunca en blanco. Las advertencias vigentes de
   severidad alta y media y las aceptadas con nota se escriben en la Sección 7, y en una
   solicitud previa una advertencia alta sin resolver impide que la certificación autorice el
   otrosí. El anexo de análisis cierra con el correo remitido y los pasos del trámite, de modo
   que el expediente conserve qué se pidió y qué quedaba pendiente.

## Instalación

Requiere Python 3.12 o superior sobre Windows nativo. El entorno virtual que el proyecto
trae en `.venv` corre hoy sobre Python 3.11.15, de modo que la exigencia declarada en
`pyproject.toml` y el entorno real no coinciden; el código funciona en ambas versiones.

El equipo tiene más de un intérprete y `python` no siempre resuelve al del proyecto. Instale
y corra las pruebas **con el mismo intérprete**, porque un entorno al que le falten
`rapidocr-onnxruntime`, `opencv-python` o `zxing-cpp` deja caer seis pruebas de extracción de
pólizas sin que haya ningún defecto en el código. Si el entorno está incompleto, `pytest` lo
avisa en la primera línea de la corrida.

Si el entorno no existe todavía:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\Activate.ps1
```

```powershell
python -m pip install -r requirements-dev.txt
```

```powershell
Copy-Item .env.example .env
```

Conforme a **ADR-016**, el motor de base de datos predeterminado es **PostgreSQL**
(`SUPERVISION_MOTOR_BD=postgres`, pensado para `127.0.0.1:5434` en el equipo local o el
contenedor gestionado en VPS/Coolify). Para conectarse a PostgreSQL, defina en `.env` la
cadena `DATABASE_URL` (que tiene prioridad) o las variables `SUPERVISION_PG_HOST`,
`SUPERVISION_PG_PUERTO`, `SUPERVISION_PG_BASE`, `SUPERVISION_PG_USUARIO` y
`SUPERVISION_PG_CLAVE`. Si PostgreSQL no responde o falta la contraseña y
`SUPERVISION_BD_ESTRICTA` permanece en `false`, la aplicación utiliza **SQLite local**
(`datos/supervision.db`) como respaldo de contingencia. Tenga en cuenta que `.env.example`
incluye `SUPERVISION_MOTOR_BD=sqlite` para facilitar pruebas locales sin credenciales; ajuste
ese valor a `postgres` y complete su clave real cuando desee operar contra PostgreSQL 5434.
No guarde contraseñas en el código ni en archivos versionados.

En cualquiera de los dos motores, los documentos de cada contrato se organizan en
`almacen/<proceso>__<id>/` (separando `fuentes/` y `salidas/`) y se mantiene una copia de
seguridad automática verificada por SHA-256 en `respaldos/`.

## Copias de seguridad y contenedores Docker

- **Copia de seguridad automática (`respaldos/`):** Tras cada carga, análisis, edición o
  eliminación se actualiza `respaldos/actual/` (copia caliente de SQLite, documentos fuente,
  salidas, plantilla `GCCON-F-031` y `manifiesto.json` con SHA-256). Además se rotan
  instantáneas `.zip` en `respaldos/instantaneas/`, con una distancia mínima de 15 minutos
  entre dos automáticas, porque cada una recomprime el proyecto completo
  (`SUPERVISION_INTERVALO_INSTANTANEAS`, en segundos; con `0` se toma una por análisis). La
  que pides con «Crear instantánea» se toma siempre. Desde «Mis contratos guardados» puedes
  descargar un respaldo completo o por contrato y restaurarlo.
- **Empaquetado remoto (`Dockerfile` y `docker-compose.yml`):** Se incluyen artefactos
  multi-stage con `uv`, usuario no privilegiado, zona horaria `America/Bogota` y volúmenes
  nombrados persistentes (`supervision_almacen`, `supervision_datos`, `supervision_respaldos`
  y `supervision_logs`) para despliegue en VPS/Coolify. El `docker-compose.yml` despliega
  únicamente el contenedor de la aplicación conectado a la red externa `coolify` y solicita
  solo las variables estrictamente necesarias (`DATABASE_URL` hacia el contenedor de
  PostgreSQL existente y `SUPERVISION_SESION_SECRETO`).

## Uso

```powershell
python -m uvicorn app.main:aplicacion --host 127.0.0.1 --port 8065
```

Abra `http://127.0.0.1:8065`. El botón **Usar el expediente de ejemplo** carga los documentos
de la carpeta `doc/` y permite comprobar la instalación de extremo a extremo.

Al abrir un contrato desde **Mis contratos guardados**, la tarjeta responde de inmediato con el
informe y los hallazgos; si el expediente todavía no tiene su inventario de documentos, se
construye aparte y la pantalla lo dice mientras tanto, con el tiempo transcurrido a la vista.
Ese inventario queda guardado en `almacen/<carpeta>/salidas/`, así que la espera se paga una sola
vez por contrato y no vuelve tras reiniciar el servidor.

Lo mismo ocurre con la vista previa de cada documento y con el reconocimiento óptico:
extraer el texto y reconstruir las tablas de un PDF cuesta segundos, así que el resultado
queda guardado en `datos/cache/vistas-previas/` y en la tabla persistente
`cache_lectura_documento` (indexada por `sha256` y `version_extractor`), mientras que el texto
reconocido de cada imagen escaneada se conserva en `datos/cache/ocr/` (`memoria_ocr.py`).
El mismo documento se abre al instante la segunda vez, incluso después de reiniciar el
servidor o en otro contrato que aporte el mismo archivo. Las carpetas de `datos/cache/` son
reconstruibles: se pueden borrar en cualquier momento y la aplicación las rehace sola.

## Contratos compartidos y migración de duplicados

Según **ADR-016**, cada proceso contractual mantiene un único contrato activo por
`numero_proceso`:

- **Verificación previa por SHA-256 (`POST /api/expedientes/preflight`).** El navegador envía
  únicamente `[nombre, tamano_bytes, sha256]` para identificar contratos ya cargados sin
  transferir de nuevo archivos repetidos. Cada archivo guardado queda indexado en
  `documentos_indice`.
- **Acceso escalonado y solicitudes internas.** Cuando un segundo usuario aporta el mismo
  número de proceso con al menos dos documentos coincidentes por SHA-256 (o el único archivo
  si el contrato solo tiene uno), o al menos el 50 % de los archivos sin contradecir otro
  proceso conocido, se vincula automáticamente como colaborador. Si la coincidencia es débil,
  no se muestra el contenido y se registra una solicitud pendiente en la bandeja interna
  (`GET /api/solicitudes-acceso` y `POST /api/solicitudes-acceso/{solicitud_id}/resolver`).
- **Permisos de colaboración.** Un colaborador vinculado puede leer y editar el contrato
  (documentos, informe, hallazgos, pagos, entregas y modificaciones). Solo el propietario o
  la coordinación pueden eliminar el contrato, retirar colaboradores
  (`GET /api/analisis/{clave}/colaboradores` y
  `DELETE /api/analisis/{clave}/colaboradores/{colaborador_id}`) o resolver solicitudes.
- **Concurrencia.** El campo `analisis.version` permite detectar ediciones simultáneas y
  responder `HTTP 409` con aviso de recarga. En PostgreSQL, cada mutación adquiere además
  `pg_advisory_xact_lock` sobre el identificador del contrato.
- **Fusión idempotente de duplicados previos.** Para consolidar contratos repetidos que ya
  existieran antes de ADR-016 y poblar `documentos_indice`, cree primero una copia de
  seguridad de su base y ejecute:

```powershell
.venv\Scripts\python.exe -m herramientas.migrar_duplicados
```

Para ejecutarla de manera explícita sobre SQLite local:

```powershell
$env:SUPERVISION_MOTOR_BD = "sqlite"
.venv\Scripts\python.exe -m herramientas.migrar_duplicados
```

La herramienta conserva el contrato principal, une colaboradores y huellas en
`documentos_indice`, marca los duplicados con `archivado_en` y `fusionado_en_id` (sin borrar
sus carpetas de `almacen/`) y deja asiento en `registro_auditoria`.

## Configuración

| Variable | Para qué sirve | Valor predeterminado |
|---|---|---|
| `SUPERVISION_PUERTO` | Puerto del servidor local | `8065` |
| `SUPERVISION_MOTOR_BD` | Motor principal (`postgres` o `sqlite`) | `postgres` |
| `SUPERVISION_BD_ESTRICTA` | Con `true`, falla si PostgreSQL no responde en vez de caer a SQLite | `false` |
| `SUPERVISION_SQLITE_RUTA` | Ruta de la base SQLite de contingencia o pruebas locales | `datos/supervision.db` |
| `SUPERVISION_PRECALENTAR_CONTRATOS` | Contratos recientes que dejan listo su inventario de documentos al arrancar, en segundo plano; con `0` ninguno | `3` |
| `SUPERVISION_PRECALENTAR_EJEMPLO` | Lee al arrancar, en segundo plano, el expediente de ejemplo de `doc/`; con `0` se lee cuando alguien lo abre | `true` |
| `SUPERVISION_CACHE_VISTAS` | Carpeta donde se guarda la vista previa ya extraída de cada documento; vacía apaga la caché y cada apertura vuelve a leer el archivo | `datos/cache/vistas-previas` |
| `SUPERVISION_CACHE_OCR` | Carpeta donde se guarda el texto ya reconocido de cada página escaneada; vacía apaga la memoria y cada análisis vuelve a leer las pólizas | `datos/cache/ocr` |
| `SUPERVISION_RESPALDO_SINCRONO` | Con `1`, respalda dentro de la petición que mutó en vez de en segundo plano | sin valor |
| `SUPERVISION_RECARGA_AUTOMATICA` | Con `1`, `start.py` arranca uvicorn con `--reload` para desarrollar | sin valor |
| `DATABASE_URL` | Cadena única de conexión a PostgreSQL (toma prioridad sobre `SUPERVISION_PG_*`) | sin valor |
| `SUPERVISION_PG_HOST` | Servidor PostgreSQL nativo o remoto | `127.0.0.1` |
| `SUPERVISION_PG_PUERTO` | Puerto de PostgreSQL nativo | `5434` |
| `SUPERVISION_PG_BASE` | Nombre de la base de datos en PostgreSQL | `supervision_contratos` |
| `SUPERVISION_PG_USUARIO` | Usuario de la base PostgreSQL | `postgres` |
| `SUPERVISION_PG_CLAVE` | Contraseña de la base PostgreSQL (solo en `.env`, nunca versionada) | sin valor |
| `SUPERVISION_IA_PROVEEDOR` | `anthropic`, `deepseek` o `ninguno` | `ninguno` |
| `SUPERVISION_IA_CLAVE` | Credencial del asistente; si queda vacía se busca en el Administrador de credenciales de Windows | sin valor |
| `SUPERVISION_VISION_PROVEEDOR` | Lector multimodal opcional de carátulas de pólizas (`gemini`, `anthropic`, `auto` o `ninguno`) | `ninguno` |
| `SUPERVISION_VISION_MODELO` | Modelo opcional para la lectura multimodal de carátulas de pólizas | sin valor |
| `SUPERVISION_FUENTES_HABILITADAS` | `secop`, `ipc`, `tienda_virtual` | `secop,ipc` |
| `SUPERVISION_MENOR_CUANTIA` | Menor cuantía de la entidad para la vigencia; habilita la verificación del tope de la mínima cuantía | sin valor |
| `SUPERVISION_CACHE_TTL_SEG` | Vigencia de la caché de datos abiertos; con `0` cada consulta sale a la red | `21600` |
| `SUPERVISION_REINTENTOS` | Intentos adicionales ante espera agotada, falta de conexión, 5xx y 429 | `2` |
| `SUPERVISION_REZAGO_MAXIMO_DIAS` | Rezago del conjunto público a partir del cual el dato deja de confirmar | `15` |

`.env.example` documenta las demás, incluidos los ocho conjuntos de datos abiertos que se
consultan y la ruta de la serie del IPC.

Para indexar cotizaciones con el IPC, descargue la serie del DANE y guárdela en
`datos/ipc_dane.csv` con las columnas `periodo` (formato `aaaa-mm`) e `indice`. Es un archivo
local porque los datos abiertos no publican la serie nacional, solo series municipales
rezagadas. Mientras no exista, la aplicación lo dice en lugar de suponer una inflación.

### Qué queda registrado de cada consulta pública

Cada consulta a `datos.gov.co` deja constancia de su fuente, el conjunto, el enlace, el
momento en que se hizo y la fecha a la que está cortado el conjunto. Se distinguen cinco
resultados, y la diferencia importa:

| Resultado | Qué significa |
|---|---|
| Confirmada | La fuente respondió con registros y el conjunto está al día. |
| Confirmada con datos rezagados | Respondió con registros, pero el conjunto tiene más rezago del admitido: el dato no confirma. |
| Sin registro para lo consultado | Respondió bien y no hay registro. **No prueba que el hecho no exista**, así que el punto queda sin verificar. |
| La fuente no respondió | Error de red o del portal, con su código. |
| No se consultó | No se intentó, y queda dicho por qué: fuente deshabilitada o falta el identificador. |

El anexo de análisis enumera esas consultas en «Fuentes públicas consultadas», con su
resultado y la frescura del conjunto. En el informe GCCON-F-031, cada póliza respaldada por
la consulta pública dice contra qué conjunto y en qué fecha se verificó.

La caché vive en memoria del proceso y, al vencer su vigencia, revalida por fecha en lugar de
descargar de nuevo. No se guarda en disco a propósito: una confirmación es una afirmación
sobre el momento en que se hizo, y una caché que sobreviviera al reinicio permitiría que un
informe firmado hoy citara como actual una consulta de la semana pasada.

## Catálogo de reglas

| Grupo | Reglas | Qué revisan |
|---|---|---|
| Legal (`LG`) | 22 | Modalidad frente a cuantía, integridad del expediente, pluralidad de oferentes, cronograma, respaldo presupuestal, garantías, requisitos de pago, inhabilidades, factura electrónica, publicidad, coherencia documental, fechas del contrato, modificación, liquidación y archivo. |
| Ingeniería (`IN`) | 11 | Especificaciones verificables, marcas que direccionan, unidades de medida, magnitudes, clasificación UNSPSC, trazabilidad obligación–evidencia, plazo frente al objeto, obligaciones de seguridad y salud y coherencia técnica en modificaciones. |
| Precios (`PR`) | 12 | Lectura unitaria o total de la columna, dispersión, cotizaciones atípicas, promedio declarado, precio adjudicado, suma contra el presupuesto, vigencia de cotizaciones, contraste con referencias externas, número de cotizaciones, fuentes sin respuesta e invariabilidad de precios unitarios. |
| Financiera (`FI`) | 7 | Recálculo del avance, sobreejecución, facturas fuera de plazo, adiciones, saldo negativo, prórroga sin ampliar pólizas y tope del 50 % con disponibilidad presupuestal. |

`GET /api/catalogo` devuelve la lista completa con el fundamento normativo de cada regla.

## Qué encontró en el expediente de ejemplo

El expediente `MC-RS-CGAO-032-2026` que viene en `doc/` sirve de banco de pruebas porque
tiene defectos reales:

- El ítem 2 del estudio de mercado declara como promedio $1.150.000, que es la cotización
  menor; el promedio real de sus dos cotizaciones es $1.550.000. La diferencia de $400.000
  entró al presupuesto oficial (`PR-04`).
- El SECOP II registra cuatro ofertas recibidas y el informe consolidado evalúa una (`LG-03`).
- El acta de designación del comité estructurador cita el proceso `MC RS CGAO 027 2026`
  dentro del expediente del 032 (`LG-11`).
- La exportación del proceso cita la «Ley 2022 del 2026»; esa ley es de 2020 (`LG-11`).
- La columna de precio no dice si es unitaria o total: su suma solo reproduce el presupuesto
  leída como total de la fila (`PR-01`).

## Pruebas

Con el entorno del proyecto activado, para que estén los motores de reconocimiento óptico:

```powershell
python -m pytest
```

```powershell
python -m pytest -m tier1 --cov=app.dominio --cov-report=term-missing
```

Las pruebas de contrato contra los conjuntos reales de `datos.gov.co` salen a internet, así
que no se recogen en una ejecución normal. Se corren a propósito:

```powershell
python -m pytest -m red
```

Comprueban que cada conjunto siga respondiendo y siga publicando los campos que el adaptador
declara en `CAMPOS_REQUERIDOS`. Un campo nuevo en el portal no falla; un campo que falta, sí,
porque a partir de ahí el informe saldría incompleto sin avisar.

- **Tier 1** — dominio puro, con 100 % de funciones y ramas. Sin dobles de prueba.
- **Prueba dorada** — regenera el informe del contrato real y compara el volcado normalizado
  y su huella SHA-256 contra `tests/fixtures/informe_referencia.txt`.
- **Tier 2** — servicios, API y persistencia. Las pruebas de PostgreSQL corren contra
  `127.0.0.1:5434`; si la base no responde se omiten con el motivo a la vista.
- **Tier 3** — adaptadores con dobles tipados sobre los puertos, incluida la degradación
  elegante de cada fuente externa.
- **Tier 4** — interfaz con Playwright: los cuatro estados de cada formulario y la
  verificación de ancho y legibilidad a 320, 390, 768, 1440, 1920 y 2560 px más zoom al
  200 %. La evidencia visual queda en `tests/evidencia/`.

Para las pruebas de interfaz:

```powershell
python -m playwright install chromium
```

## Mantenimiento del formato

Cuando el SENA publique una versión nueva del GCCON-F-031:

```powershell
python herramientas/derivar_plantilla.py
```

```powershell
python herramientas/extraer_referencia.py
```

El primero vuelve a derivar la plantilla neutra desde el informe de referencia; el segundo
actualiza el volcado dorado y los campos de la prueba. La huella nueva se registra en
`tests/tier2/test_generador_informe.py`.

## Lo que esta versión no hace

- No consulta `community.secop.gov.co`: ese portal responde `HTTP 403` al acceso
  automatizado. La información del proceso entra por la exportación en PDF que descarga el
  supervisor y se contrasta con los datos abiertos de `datos.gov.co`.
- No consulta antecedentes en los portales de la Procuraduría, la Contraloría ni la Policía:
  exigen credenciales o resolver un desafío antirrobot. La aplicación entrega la lista de
  verificación y deja la constancia pendiente de diligenciar. Sí existen en datos abiertos
  los conjuntos de antecedentes disciplinarios y de responsabilidad fiscal, y están previstos
  para una etapa siguiente: se incorporarán como indicio, nunca como prueba de ausencia, y sin
  reemplazar el certificado que expide cada entidad.
- La Tienda Virtual del Estado no viene activada: su punto de consulta no es estable. Se deja
  declarada para cuando lo sea.
- No firma ni publica el informe en el SECOP II.
- No reconoce texto sin motor de reconocimiento óptico disponible ni inventa datos en páginas
  ilegibles: cuando el PDF o la imagen no traen capa de texto, la aplicación ejecuta OCR
  local con `rapidocr-onnxruntime` (respaldo en `Windows.Media.Ocr`), guarda el resultado en
  `datos/cache/ocr/` (`memoria_ocr.py`) y decodifica códigos QR con `zxing-cpp`. Además,
  ofrece lectura multimodal opcional de carátulas de pólizas (`lector_poliza_ia.py`) si se
  configura una credencial de visión. Si un campo no se logra leer con certeza, queda vacío
  o marcado sin verificar.
- Aunque sí extrae datos de pólizas, aprobaciones de garantía, facturas (PDF y XML UBL 2.1
  de la DIAN) y planillas PILA mediante `app/servicios/extraccion_ejecucion.py`, no valida
  en línea de forma automática la autenticidad de las pólizas en los portales de las
  aseguradoras ni consulta facturas o planillas directamente en la DIAN o en los operadores
  PILA: prepara la verificación asistida y deja sin verificar lo que el expediente no
  acredite.
