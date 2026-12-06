# ADR-005. Inventario de documentos en disco y apertura del contrato en dos fases

- **Estado:** aceptada
- **Fecha:** 2026-12-01
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

Abrir un contrato desde «Mis contratos guardados» tardaba más de un minuto y la pantalla no
daba ninguna señal de estar trabajando: el botón seguía habilitado, no había reloj ni giro y el
único mensaje llegaba cuando ya había terminado, además en la sección de abajo y no donde el
supervisor estaba mirando. Quien hacía clic no sabía si su clic había llegado.

La causa no era la red ni la base de datos. `GET /api/analisis/{clave}` llamaba a
`_documentos_guardados`, que reclasificaba el expediente completo en cada apertura:
`clasificar_documentos` lee y parsea cada archivo con `pypdf`, lo vuelve a leer con `pdfplumber`
cuando el tipo detectado necesita tablas, y en los PDF con páginas sin capa de texto lanza
reconocimiento óptico con `Windows.Media.Ocr` a través de PowerShell, con un tope de 60 segundos
por lote. Todo eso para pintar una tabla de nombre, tipo y número de páginas, que no necesita el
texto de ningún documento.

`leer_documento` ya guardaba sus lecturas en memoria, pero con tope de 300 entradas y desalojo
por orden de llegada, y esa memoria se pierde al reiniciar el servidor. De ahí que el primer
clic de cada jornada costara lo mismo que la primera vez.

Medición sobre `almacen/48bc6d00ed1e`, un expediente real de 51 PDF y 21 MB:

| Operación | Tiempo |
|---|---|
| `clasificar_documentos` en frío | 71,25 s |
| `clasificar_documentos` con la memoria de lecturas caliente | 0,06 s |
| SHA-256 de los 51 archivos | 0,017 s |

La caché por contenido funcionaba; lo que faltaba era que sobreviviera al reinicio y que la
apertura del contrato no dependiera de ella.

## Resultado medido

Sobre el contrato real `MC-RS-CGAO-032-2026__591f529ed9b1`, de 33 archivos, con la aplicación
completa atendiendo por HTTP y el precalentamiento apagado para medir el frío de verdad:

| Petición | Antes | Ahora |
|---|---|---|
| Abrir el contrato, sin inventario | ~91 s | **0,047 s** |
| Abrir el contrato, con inventario | ~91 s | **0,039 s** |
| Segunda fase, construyendo el inventario | — | 91,4 s |
| Segunda fase, con el inventario escrito | — | **0,036 s** |

El clic que tardaba un minuto y medio responde en 47 milisegundos. La lectura de los documentos
sigue costando lo que cuesta la primera vez, pero ocurre aparte, con su propio testigo a la
vista, y no se vuelve a pagar: ni en la siguiente apertura ni después de reiniciar el servidor.

## Decisión

### El resumen de documentos se guarda en el expediente

`app/servicios/inventario_documentos.py` guarda el resumen que la interfaz necesita —nombre,
tipo, páginas, páginas sin texto, código de formato y error de lectura— en
`almacen/<carpeta>/salidas/inventario-documentos.json`, junto con la firma de los archivos que
lo produjeron: `[[nombre_relativo, bytes, mtime_ns], ...]` en el orden de
`Expedientes.archivos`. Mientras la firma cuadre, el resumen se vuelve a servir sin abrir un
solo archivo.

Se eligió `salidas/` porque ya está excluida de la clasificación (`_CARPETAS_SIN_FUENTES`) y
`.json` no figura en `EXTENSIONES_ADMITIDAS`: el inventario no puede volver al expediente como
si fuera un documento más. La restauración de respaldos acepta esa ruta, y como los archivos
restaurados estrenan marca de tiempo, la firma deja de cuadrar y el inventario se reconstruye;
el error siempre cae del lado seguro.

El nombre se guarda relativo para que sobreviva a `organizar_carpeta`, que renombra la carpeta
entera cuando el expediente estrena número de proceso.

### Invalidación de todo el expediente, no de cada archivo

Si cambia un archivo, se agrega uno o se quita uno, el inventario completo se reconstruye. La
alternativa —mezclar entradas guardadas con entradas recién clasificadas— añadiría superficie de
error justo en el dato que el supervisor confirma después, el `tipo`, y los sitios que escriben
necesitan de todas formas los documentos leídos de verdad para analizarlos. Comprobar la firma
cuesta un `os.stat` por archivo: 17 ms para los 51 del expediente medido.

### Dónde se escribe y dónde no

Escriben el inventario los sitios donde la clasificación es automática y cubre el expediente
completo: cargar documentos, agregar documentos a un expediente o a un contrato, cargar el
ejemplo y eliminar un archivo. Si el expediente queda sin archivos, el inventario se borra.

**No lo escriben** `analizar` ni la vista previa, porque ambos reciben los tipos que eligió el
supervisor. Un tipo confirmado por él no significa lo mismo que uno detectado por el
clasificador, y guardarlo como si fuera automático lo llevaría a reconfirmar después una
elección vieja. Tampoco los soportes del trámite modificatorio, que viven en `modificacion/` y
nunca entran al inventario del expediente. `escribir_inventario` rechaza por su cuenta todo
resumen que no describa el expediente completo con las claves exactas, así que la regla está
sostenida por el código y no solo por la disciplina de quien lo llame.

### La apertura del contrato ocurre en dos fases

`GET /api/analisis/{clave}` dejó de clasificar. Sirve el inventario cuando la firma cuadra y,
cuando no, entrega lo que ya está persistido en el contrato y lo declara con
`inventario_pendiente`. El nuevo `GET /api/analisis/{clave}/documentos` es el único camino de
lectura que clasifica: construye el inventario, lo deja escrito y de ahí en adelante responde en
milisegundos.

En la primera fase, `visualizable` se deriva de la extensión del archivo, que no cuesta nada, en
lugar del `False` fijo que tenía antes: así el visor queda usable de inmediato. `paginas_sin_texto`
llega en la segunda fase, que es la única que sabe qué páginas van en imagen.

Al probar contra el almacén real apareció un caso que la primera fase dejaba en blanco: hay
contratos guardados cuyo `expediente.documentos` quedó vacío en la base aunque su carpeta tenga
archivos. Para esos se nombran los archivos que están en la carpeta, que es un hecho que se
comprueba con un `listdir` sin abrir nada; el tipo queda en `desconocido` —no se adivina— hasta
que la segunda fase lo determine. Mientras tanto el selector de tipo queda deshabilitado, porque
la tabla se va a repintar y una elección hecha en ese rato se perdería sin aviso.

### El testigo de carga reutiliza lo que ya existía

`abrirAnalisis` pasa por `conProgreso`, el mismo ayudante que usan los otros diez flujos largos
de la aplicación: pone `aria-busy` en el documento, el giro del aviso y el conteo de segundos
reales transcurridos, sin inventar porcentajes ni pasos. La fila marca `fila-contrato--abriendo`,
el botón dice «Abriendo…» y queda deshabilitado, y una guarda de reentrada evita que dos clics
lancen dos peticiones.

El estado vive en `estado.abriendoContrato` y no en el nodo del botón, porque `pintarContratos`
reconstruye la tabla entera y borraría cualquier marca escrita en el DOM.

### Precalentamiento de los contratos recientes

`precalentar_ejemplo`, que ya leía el expediente de ejemplo en un hilo aparte al arrancar,
construye después —en el mismo hilo, nunca dos trabajos pesados a la vez— el inventario de los
contratos abiertos más recientemente, saltando los que ya lo tienen al día.
`SUPERVISION_PRECALENTAR_CONTRATOS` controla cuántos, con 3 por omisión y 0 para apagarlo.

Contrapartida aceptada: la primera vez que un contrato se precalienta se paga su lectura y su
reconocimiento óptico en los primeros minutos tras arrancar, y eso desaloja parte de la memoria
de lecturas. A cambio, el primer clic de la jornada no espera. Como la apertura ya no lee ningún
archivo, ese desalojo no la afecta; solo encarece un reanálisis inmediato.

## Consecuencias

- Abrir un contrato responde de inmediato siempre, incluso sin inventario, porque la primera
  fase no lee archivos.
- La segunda fase paga la lectura una sola vez por estado de la carpeta, y el resultado
  sobrevive al reinicio del servidor.
- El manifiesto de respaldos cuenta un archivo más por expediente, que se ve en «N archivos
  verificados». El temporal de la escritura atómica termina en `.tmp` y el manifiesto ya lo
  salta.
- **Al cambiar el clasificador o la forma del resumen hay que subir `VERSION_INVENTARIO` a
  mano.** Si no, un expediente seguiría servido con las reglas anteriores. Es el riesgo central
  de esta decisión y el que no se nota: queda escrito en el docstring del módulo y vigilado por
  `tests/tier2/test_inventario_documentos.py::test_subir_la_version_invalida`.
- La firma por tamaño y marca de tiempo no distingue un reemplazo del mismo tamaño dentro de la
  misma marca. Todas las escrituras de la aplicación pasan por `Expedientes`, así que el caso
  práctico es remoto. Si alguna vez hace falta cerrarlo, hashear los 51 archivos cuesta 17 ms:
  es cambiar `firma_de_archivos` y subir la versión.
- `conProgreso` sigue sin contar anidamientos: pone y quita `aria-busy` sin contador, así que dos
  operaciones solapadas lo dejarían mal. La guarda de reentrada cubre el solapamiento de
  `abrirAnalisis` consigo misma. Agregar el contador cambiaría los diez flujos que ya lo usan y
  se deja fuera a propósito.

## Alternativa descartada

**Persistir en disco la caché de `leer_documento`**, con el texto y las tablas de cada
documento. Resolvería también el reanálisis en frío, pero guarda el contenido completo de los
expedientes en una segunda copia, con su costo de espacio y su propia pregunta de invalidación, y
no es lo que hacía lento el clic que se reportó. Si alguna vez se necesita, merece su propio ADR.
