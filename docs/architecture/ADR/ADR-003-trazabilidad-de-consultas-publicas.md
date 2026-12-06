# ADR-003. Sello de trazabilidad de las consultas a fuentes públicas

- **Estado:** aceptada
- **Fecha:** 2026-12-01
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

`ADR-001` decidió que ninguna fuente caída se reemplaza por un valor supuesto y dejó escrito
que la ausencia de hallazgos de precio nunca debe leerse como que los precios se verificaron.
El código respetaba esa decisión a medias, y la revisión del comportamiento real encontró
siete huecos concretos:

1. **Una consulta exitosa no dejaba rastro.** `DatosPublicosSecop` guardaba unos treinta
   campos y, como único registro de que hubo red, `consultado: bool`. Al releer un análisis
   guardado no había forma de saber si los datos públicos eran de hoy o de hace un mes.
2. **Un dato de la web se citaba como si fuera de un PDF.** `enriquecer_con_secop` llenaba
   los campos vacíos del expediente sin crear ningún `Origen`, y `precargar_informe` les
   asignaba después el primer documento local del tipo que correspondiera. El informe
   atribuía a un PDF un valor que había salido de `datos.gov.co`.
3. **«No lo consulté» y «no me respondió» eran indistinguibles.** Tres rutas devolvían cadena
   vacía sin dejar constancia: SECOP sin identificador, IPC sin cotización fechada y el
   asistente caído.
4. **Una respuesta vacía mentía.** Un 200 con cero filas devolvía `consultado=False`, y la
   interfaz escondía el panel como si nunca se hubiera consultado.
5. **Al guardar, la constancia se contradecía.** Las re-evaluaciones de `main.py`
   reconstruían el contexto sin `referencias`, sin `ipc` y sin las fuentes caídas: PR-10
   desaparecía de los hallazgos persistidos mientras los metadatos seguían diciendo que una
   fuente no había respondido.
6. **Sin caché, sin reintentos y sin conexión reutilizada.** Medido contra el portal, las
   ocho consultas de un análisis tardaban unos 34 s abriendo conexión cada vez y unos 7 s
   reutilizándola. Con el tiempo de espera en 12 s, esa diferencia convertía en «fuente no
   disponible» consultas que el portal sí estaba respondiendo.
7. **Ninguna prueba tocaba la red.** El marcador `red` estaba declarado y no lo usaba ni una
   prueba, así que un cambio de esquema en `datos.gov.co` habría pasado inadvertido.

## Decisión

**Toda consulta a una fuente pública queda registrada con su fuente, conjunto, enlace,
momento y fecha de corte; una fuente rezagada, caída o sin registro degrada el dato a sin
verificar, y nunca se escribe como confirmado.**

### El registro es un objeto del dominio, no un texto

`ConsultaExterna` (`app/dominio/modelos.py`) existe una por petición, haya traído dato o no:
la que no trajo nada es justamente la que hay que constar. Lleva fuente, conjunto, URL,
criterio, momento, estado, código HTTP, motivo, filas, fecha de corte del conjunto, intentos
y si se sirvió de la caché. Su `rotulo()` produce una línea apta para un documento; el texto
crudo del error vive en `detalle` y no se imprime, porque un mensaje de la librería de red no
es redacción para una pieza que se archiva.

`EstadoConsulta` distingue cinco resultados: `CONFIRMADO`, `REZAGADO`, `SIN_COINCIDENCIA`,
`SIN_RESPUESTA` y `NO_CONSULTADO`. `SIN_COINCIDENCIA` es el que más importa: la fuente
respondió bien y no trajo registro, lo que **no prueba** que el hecho no exista.

### `Certeza` no se amplía

`Certeza` conserva sus dos valores. Responde si el hallazgo está respaldado; de qué fuente,
cuándo y con qué frescura lo responde `ConsultaExterna`. Añadir un tercer valor habría
obligado a revisar el predeterminado de cada regla y el 100 % de ramas de Tier 1 sin que el
informe ganara nada que el registro no diga mejor. `certeza_de()` traduce: solo `CONFIRMADO`
respalda una afirmación.

### `Origen` se extiende en lugar de crear un tipo hermano

`Origen` gana `tipo`, `url`, `dataset` y `consultado_en`, todos con predeterminado, y sigue
siendo `frozen`. Así `Campo.origen` y `Evidencia.origen` —que ya viajan al anexo y a la
interfaz— pueden citar una fuente web sin tocar `Evidencia`, `Campo`, el anexo ni la
serialización. `enriquecer_con_secop` deja en `extras["origenes_secop"]` los campos que
completó, comparando su valor antes y después, y `precargar_informe` los prefiere sobre el
documento local.

La cita web no nombra un conjunto concreto: varios campos se completan indistintamente desde
el conjunto de contratos o el de procesos, y citar uno de los dos sería afirmar algo que no
se puede sostener. El detalle por conjunto queda en `DatosPublicosSecop.consultas`, que es lo
que el anexo enumera.

### El resaltado del informe no se toca desde el dominio

Se descartó marcar `POR_CONFIRMAR` el campo cuya fuente está rezagada: `Campo.diligenciado`
exige `resaltado is NINGUNO`, de modo que ese campo habría pasado a contarse como pendiente
en `pendientes()` y habría arrastrado reglas que nada tienen que ver con la frescura de un
conjunto. El aviso lo decide el generador al imprimir, derivándolo de la consulta.

### Un solo transporte, caché que revalida y cortesía con el portal

`ClienteDatosAbiertos` (`app/adaptadores/cliente_datos_abiertos.py`) concentra las salidas a
`datos.gov.co` con un único `httpx.Client`, tiempo de espera que separa conexión de lectura,
`User-Agent` propio y una pausa mínima de un segundo entre peticiones, que es el
`Crawl-delay` que declara el `robots.txt` del portal.

La caché vive **en memoria del proceso** y, al vencer su vigencia, revalida con
`If-Modified-Since`, que el portal responde con 304 y cero bytes. No se guarda en disco a
propósito: una confirmación es una afirmación sobre el momento en que se hizo, y una caché
que sobreviviera al reinicio permitiría que un informe firmado hoy citara como actual una
consulta de la semana pasada. Se descartó `If-None-Match`: el portal entrega un `ETag` débil
que no honra.

Se reintenta dos veces, solo ante tiempo de espera, falta de conexión, 5xx y 429, respetando
el `Retry-After` que pida el portal. Nunca ante otro 4xx: un 404 es una respuesta, no una
caída.

La frescura sale de la cabecera `X-SODA2-Truth-Last-Modified` de la misma respuesta, así que
fechar el conjunto no cuesta una petición extra. El umbral es de quince días porque el ciclo
de decisión del supervisor es el del pago: un conjunto con más rezago no puede confirmar una
póliza aprobada la semana pasada.

### La excepción lleva el motivo, y la API deja de responder 502 para todo

`FuenteNoDisponible` conserva el mensaje como primer argumento posicional —así `str(error)` y
todo `except` existente siguen igual— y gana `codigo_http`, `motivo` y `consulta` por nombre.
`main.py` traduce el motivo al estado que corresponde.

### Lo que ve el supervisor

El anexo de análisis gana «Fuentes públicas consultadas», con el resultado y la frescura de
cada conjunto, y distingue la fecha del análisis de la del documento generado. En el informe
GCCON-F-031 **no se toca la plantilla**: el rastro se escribe en el contenido que el formato
ya tiene, de modo que cada póliza respaldada por la consulta pública dice contra qué conjunto
y en qué fecha se verificó. La prueba dorada se ejecuta sin modificarse y conserva su huella.

### El esquema del portal se vigila

El adaptador declara en `CAMPOS_REQUERIDOS` los campos que lee de cada conjunto. Las pruebas
de `tests/red/`, marcadas `red` y excluidas de la ejecución normal con
`addopts = -m 'not red'`, comparan esa declaración contra la cabecera `X-SODA2-Fields` del
portal. Un campo nuevo no es deriva; un campo que falta, sí.

## Consecuencias

- Un análisis guardado dice de cuándo son sus datos públicos y contra qué conjunto se
  obtuvieron. Antes no había con qué sostenerlo ante un tercero.
- Una respuesta vacía ya no se puede leer como ausencia confirmada, que es la condición para
  incorporar antecedentes en una etapa siguiente sin producir un falso «sin antecedentes».
- Un análisis repetido del mismo contrato se sirve de la caché y, al vencer, de un 304: el
  portal recibe mucho menos tráfico y el supervisor espera mucho menos.
- Los campos nuevos llevan predeterminado y `desde_dict` salta los ausentes, así que los
  análisis guardados antes de este cambio se releen sin migración y sin registro.
- Queda pendiente, y se planea aparte: incorporar Antecedentes de SIRI (`iaeu-rcn6`),
  Responsabilidad Fiscal (`jr8e-e8tu`) y Multas y Sanciones del SECOP I (`4n4q-k399`) y II
  (`it5q-hg94`) como indicio que nunca afirma ausencia. Dos trampas ya comprobadas que esa
  etapa debe resolver: en SIRI el campo `numero_identificacion` viene relleno con espacios,
  de modo que una igualdad exacta devuelve cero y hace falta `trim()`; y el código de
  proveedor de las sanciones del SECOP II no cruza con el del conjunto de contratos, así que
  el cruce por documento no es directo.

## Alternativas descartadas

- **Añadir una sección al informe GCCON-F-031.** Habría obligado a re-derivar la referencia
  dorada desde un documento real que no la contiene, o sea a dejar de comparar contra el
  informe real.
- **Un tipo hermano de `Origen` para las fuentes web.** Habría obligado a tocar `Evidencia`,
  `Campo`, el anexo, la interfaz y la serialización, a cambio de nada que los campos
  opcionales no resuelvan.
- **Caché en disco o en tabla.** Permitiría citar como actual una confirmación vencida.
- **Consultar de nuevo al guardar el informe.** Cambiaría el momento sellado de una
  verificación que ya se hizo.
