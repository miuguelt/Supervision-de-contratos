# ADR-006. Vista previa en caché y descarga que no pide turno

- **Estado:** aceptada
- **Fecha:** 2026-12-04
- **Ámbito:** `_projects/Supervision de contratos`
- **Antecedente:** [ADR-005](ADR-005-inventario-de-documentos-en-disco.md)

## Contexto

Abrir la vista previa de un documento tardaba varios segundos y, mientras eso ocurría,
descargar un PDF ya cargado —que solo tiene que enviar un archivo del disco— también se
arrastraba. El supervisor hacía clic en «Descargar» tres veces seguidas porque no pasaba nada;
está en `logs/servidor.log`.

Medición sobre `almacen/MC-RS-CGAO-032-2026__591f529ed9b1/fuentes/CO1_PCCNTR_10147763.pdf`, un
contrato de 6 páginas **con capa de texto**, es decir el caso barato, sin reconocimiento óptico:

| Etapa | Tiempo |
|---|---|
| `leer_documento(con_tablas=False)` — solo `pypdf` | 0,9 – 1,0 s |
| `leer_documento(con_tablas=True)` — `pypdf` más `pdfplumber` | 3,7 – 3,9 s |
| La vista previa completa, por HTTP | 4,5 – 7,1 s |

Ese costo se pagaba **en cada apertura**, incluso del mismo documento, porque la única caché era
un diccionario en memoria de 300 entradas que se vacía al reiniciar. Y `start.py` arrancaba
uvicorn con `--reload --reload-dir app`: cualquier guardado en `app/` reiniciaba el servidor y
volvía a dejar todo en frío a media jornada.

Encima, parte del trabajo se hacía dos veces en la misma petición. El endpoint llamaba a
`clasificar_documentos`, que **lee el contenido del archivo**, aunque la pantalla ya enviaba el
tipo en el parámetro `tipo`; después `generar_vista_previa` llamaba a
`leer_documento(con_tablas=True)`. Como la clave de la memoria de lecturas incluye `con_tablas` y
`alta_precision`, las dos lecturas coincidían solo por casualidad:

| Documento y tipo que envía la pantalla | Antes | Ahora |
|---|---|---|
| Como `acta_inicio`, un tipo que no pide tablas | 4,93 s | **3,45 s** |
| `10. CDP_8526.pdf` como `poliza`, con alta precisión en la clasificación | 0,36 s | **0,15 s** |
| Como `contrato` o `cotizacion`, tipos que sí piden tablas | 3,88 s | 3,88 s |

En la última fila no había nada que ahorrar: la clasificación ya leía con tablas y la vista previa
reutilizaba esa lectura. En las otras dos, el mismo archivo se abría y se parseaba dos veces
seguidas para acabar en lo mismo.

La descarga esperaba por tres motivos distintos: era un endpoint síncrono y se atendía en el
grupo de hilos, el mismo que estaba ocupado extrayendo texto y tablas con código Python puro;
varios endpoints declarados `async` llamaban `_sincronizar_respaldos` de forma bloqueante, lo
que congela el bucle de eventos y con él **todas** las respuestas; y la respuesta no llevaba
`Cache-Control`, así que mostrar el documento en el visor y luego descargarlo lo bajaba dos
veces.

## Resultado medido

Mismo archivo y misma máquina, con la aplicación atendiendo por HTTP, el precalentamiento
apagado y los expedientes en una carpeta aparte. Los tiempos de la descarga saturada se tomaron
en la misma corrida, con doce extracciones en frío en curso y un endpoint síncrono idéntico al
anterior registrado al lado del nuevo, para comparar lo mismo bajo la misma carga:

| Petición | Antes | Ahora |
|---|---|---|
| Abrir la vista previa de un documento, la primera vez | 4,5 – 7,1 s | 4,5 – 7,1 s |
| Abrir **otra vez** el mismo documento | 4,5 – 7,1 s | **0,003 s** |
| Abrirlo con la memoria de lecturas vacía, como tras reiniciar | 4,5 – 7,1 s | **0,004 s** |
| Descargar un PDF con el servidor libre | — | **0,003 s** |
| Descargar un PDF con doce extracciones en curso | 0,60 – 0,73 s | **0,15 – 0,21 s** |

La primera apertura sigue costando lo que cuesta abrir el PDF: eso no se puede evitar sin tocar
el visor (ver las alternativas descartadas). Lo que ya no ocurre es pagarlo de nuevo en cada
clic ni después de reiniciar.

El contenido que llega a la pantalla es idéntico: texto, tablas, páginas en imagen, metadatos y
avisos. Se comprobó comparando el diccionario completo de la vista previa antes y después, en
frío, en caliente y servido desde el disco con la memoria vacía.

## Decisión

### La vista previa se guarda en disco, indexada por el contenido del archivo

`app/servicios/cache_vista_previa.py` guarda el resultado de `generar_vista_previa` en
`datos/cache/vistas-previas/<2 dígitos>/<sha256>.json`, con `VERSION_CACHE_VISTA` a mano y
escritura atómica por `.tmp` más `os.replace`.

La clave es la huella SHA-256 del contenido, no la ruta. No hay invalidación que calcular: si
cambia un byte, la huella cambia y la entrada vieja deja de buscarse. Y el mismo PDF cargado en
dos carpetas del almacén —cosa habitual aquí: tres expedientes comparten los mismos archivos—
comparte una sola entrada.

**Vive fuera del expediente**, y no en `almacen/<carpeta>/salidas/` como el inventario del
ADR-005. El texto y las tablas de un expediente pesan bastante más que su inventario, y todo lo
que está bajo `almacen/` entra en `respaldos/actual/` y en cada instantánea `.zip`, que ya ronda
los 250 MB. Un respaldo no debe engordar por cargar una caché reconstruible.

Se guarda solo lo que depende del archivo. El tipo documental, su código de formato, el nombre y
el tamaño los fija quien pide la vista previa, porque el supervisor puede cambiar el tipo de un
documento sin tocar el archivo; `_con_datos_de_quien_pide` los sobrescribe al servir. Si eso se
guardara, un tipo confirmado quedaría congelado en la caché, que es exactamente el error que el
ADR-005 evitó en el inventario.

Esto no es la alternativa que el ADR-005 descartó. Allí se descartó persistir toda la caché de
`leer_documento`, con el texto y las tablas de cada documento del expediente, se abriera o no.
Aquí se guarda el JSON que la pantalla ya pidió, por documento abierto, fuera del respaldo y con
tope de 16 MB por entrada.

### El código de formato sale del documento que ya se leyó

`generar_vista_previa` deriva el código con `codigo_formato`, que solo busca el rótulo del SENA
en el texto ya extraído. Así `_tipo_para_vista_previa` puede respetar el tipo que envía la
pantalla sin volver a abrir el archivo, y `clasificar_documentos` queda para cuando el tipo
llega vacío, que es el único caso en que de verdad hay que averiguarlo.

### Una lectura con tablas sirve para la siguiente sin tablas

En `leer_documento`, cuando falla la clave sin tablas se busca la que sí las tiene: trae el
mismo texto y los mismos metadatos. Se devuelve una copia con `tablas = ()`, porque quien pidió
`con_tablas=False` no debe recibirlas —hay una prueba que lo exige—. Al revés no vale: de una
lectura sin tablas no se pueden inventar.

La huella del archivo (`huella_contenido`) se calcula entera cada vez, leyendo por bloques.
Recordarla por ruta, tamaño y fecha parecía gratis y se intentó, pero Windows actualiza la fecha
de modificación con granularidad de milisegundos: un archivo reemplazado por otro del mismo
tamaño dentro del mismo tick devolvía la huella anterior, y con ella el texto del documento
viejo. Lo encontró una prueba, no la aplicación en uso. Hashear un PDF de dos megabytes cuesta
un par de milisegundos; equivocarse de documento no tiene precio.

### El respaldo sale de la petición

`_RespaldoEnSegundoPlano` recibe la marca y un hilo único la atiende. Las marcas que llegan
mientras trabaja se juntan en **una** pasada más: el respaldo refleja el estado final, que es lo
que importa, y no se encola una pasada por clic. La garantía es la de antes —toda mutación
persistente termina respaldada—; lo que cambia es quién espera. Al apagar, el `shutdown` espera
la pasada pendiente, y `SUPERVISION_RESPALDO_SINCRONO=1` devuelve el comportamiento anterior.

Los endpoints donde el supervisor pide el respaldo de forma explícita —`/api/respaldos/crear` y
`/api/respaldos/exportar`— siguen siendo síncronos: ahí la espera es la respuesta.

### La descarga no pide turno

`descargar_archivo_expediente` y `descargar_archivo_modificacion` pasan a `async def`, aunque no
esperen nada: solo resuelven una ruta y dejan que `FileResponse` envíe por bloques. Siendo
síncronos se atendían en el grupo de hilos ocupado por las extracciones. Además llevan
`Cache-Control: private, max-age=300`, lo mismo que ya tenían las páginas en PNG, porque el
almacén nunca reescribe un archivo cargado.

Un semáforo de dos permisos (`_PERMISOS_LECTURA_PESADA`) acota las extracciones simultáneas. Es
trabajo de procesador que retiene el intérprete: dejarlo crecer hasta los cuarenta hilos del
grupo de FastAPI dejaba sin turno a peticiones que solo tenían que leer un JSON.

### El servidor arranca sin vigilante de archivos

`start.py` ya no añade `--reload`; se activa con `SUPERVISION_RECARGA_AUTOMATICA=1` para
desarrollar. Cada reinicio vaciaba la memoria de lecturas a media jornada.

## Consecuencias

- `datos/cache/vistas-previas/` crece con los documentos que se abren. Es reconstruible: se
  puede borrar en caliente y la aplicación la rehace. No entra en los respaldos, así que
  tampoco hay que restaurarla.
- **Al cambiar los extractores o la forma de la vista previa hay que subir
  `VERSION_CACHE_VISTA` a mano**, igual que `VERSION_INVENTARIO`. Si no, un documento seguiría
  servido con el resultado de las reglas anteriores. Es el riesgo central de esta decisión y el
  que no se nota.
- El respaldo ya no está hecho cuando la respuesta llega al navegador. Nada en la interfaz lo
  daba por hecho —el estado se consulta aparte en `/api/respaldos`—, pero una prueba futura que
  mire `respaldos/actual/` justo después de una mutación necesita `esperar` o el modo síncrono.
- Las instantáneas `.zip` que antes se creaban dentro de la petición de análisis ahora también
  ocurren en el hilo de respaldo. Un análisis responde sin esperar a comprimir 250 MB.
- El hilo del respaldo es demonio y el apagado ordenado lo espera, pero si al proceso lo matan
  de golpe puede perderse la última pasada. Lo que queda en `respaldos/actual/` sigue siendo un
  estado consistente anterior, y la siguiente mutación vuelve a ponerlo al día.

## Alternativas descartadas

**Extraer las tablas solo de la página que se mira.** Es el grueso del primer acceso: leer el
mismo PDF sin tablas cuesta 1,0 s y con ellas 3,8 s. Pero la respuesta de la vista previa entrega
todas las páginas en un solo JSON y partirla obliga a cambiar el visor, que estaba fuera del
alcance acordado para este trabajo. Con la caché en disco ese costo se paga una vez en la vida
del archivo. Si alguna vez se retoma, la primera apertura bajaría a poco más de un segundo.

**Sincronizar en el respaldo solo las carpetas que cambiaron.** Se midió antes de hacerlo: el
recorrido completo son 108 archivos y 40 MB, y comprobarlos cuesta milisegundos. Con el respaldo
fuera de la petición, el ahorro no justifica el riesgo de dejar una carpeta sin copiar.

## Ampliación del 2026-12-23: el reconocimiento óptico tampoco se repite

Cada análisis repetía la segunda lectura de las pólizas escaneadas, cerca de un minuto por
póliza, y cada reinicio volvía a leer todas las páginas. `app/adaptadores/memoria_ocr.py` guarda
en `datos/cache/ocr/` el texto reconocido, con la huella de la imagen, el motor y su versión como
clave.

- Una falla del motor no se recuerda; una página en blanco leída por RapidOCR, sí.
- RapidOCR guarda estado por imagen, así que un candado impide que dos hilos lo usen a la vez.
- Contiene texto de los contratos: no se sube a Git ni entra en los respaldos. Borrar un contrato
  no borra estas entradas; borrar la carpeta es seguro y solo cuesta volver a leer.
- `SUPERVISION_CACHE_OCR` cambia la carpeta; vacía, la apaga.
