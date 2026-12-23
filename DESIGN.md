# Sistema de diseño — Supervisión de contratos CGAO

## Dirección visual: Brisa nórdica (descanso visual)

Interfaz sobria, luminosa y de alta legibilidad para sesiones prolongadas de lectura jurídica y financiera.

### Paleta de colores (tokens canónicos)

- **Fondo general:** `#f4f7f9` (`--fondo`)
- **Superficie de tarjetas y barra lateral:** `#ffffff` (`--superficie`)
- **Superficie alterna y encabezados secundarios:** `#eef3f6` (`--superficie-alterna`)
- **Bordes sutiles:** `#d3dee5` (`--borde`)
- **Texto principal:** `#1f2a33` (`--tinta`)
- **Texto secundario:** `#4d5d6b` (`--tinta-suave`)
- **Acento institucional frío:** `#1f6f8b` (`--acento`) y `#15536a` (`--acento-fuerte`)
- **Semántica de hallazgos y estado:**
  - Alta / alerta crítica: `#9b2c2c` sobre `#fdecec`
  - Media / advertencia: `#8a5a12` sobre `#fdf4e3`
  - Informativa / cumplida: `#2f6b4f` sobre `#ecf6f0`
  - Borrador sugerido: `#fff8d6` (amarillo suave) y aviso SIGA heredado en turquesa

## Arquitectura de disposición

- **Escritorio (`>= 68.75rem`, `1100 px`):** marco de aplicación con **barra lateral izquierda fija y colapsable** (`14.5rem` expandida, `4.25rem` colapsada) organizada en un flujo único **`1–6`** (`Cargar`, `Analizar`, `Hallazgos`, `Informe`, `Entrega`, `Pago`), grupo `Documentos y consultas` y utilidades al pie (`Sistema`, `Respaldos`, `Guía y ejemplos`). La **cabecera superior** concentra únicamente la píldora del contrato activo, un buscador desplegable (`Buscar…`, `Ctrl+K`), el menú desplegable de cuenta y `+ Nuevo`.
- **Portátil estrecho, tableta y móvil (`< 68.75rem`):** la barra lateral se convierte automáticamente en cajón deslizable con botón «Menú», velo de fondo y restauración de foco.
- **Dashboard (`#/dashboard`) apilado a ancho completo:** arriba el resumen compacto del contrato activo (progreso, 6 etapas en cuadrícula `3×2` y una sola acción principal; el detalle de las 10 secciones del informe permanece plegado por defecto), y abajo la lista de `Contratos guardados` sin scroll vertical interno, con filtros en una sola fila, `Eliminar seleccionados` visible solo con selección, acciones por fila (`Abrir` + menú `⋯`) y avisos flotantes (`#aviso-contratos` tipo toast).
- **Vistas internas (`1`–`6`):** copiloto contextual de una sola línea, un solo título visible por vista y, en el **Informe mensual (`GCCON-F-031`)**, un **índice lateral fijo** (`14.5rem` en `>= 62rem`, desplegable en pantallas estrechas) que agrupa las 10 secciones en tres bloques (`General y pólizas`, `Ejecución y finanzas`, `Modificación y cierre`) con contador `n/10 al día`.

## Regla de ancho, composición y legibilidad (Regla 7.4)

La política vive en `app/web/static/css/modulos/base.css` y sus valores en
`app/web/static/css/modulos/tokens.css`. Es una sola regla para toda la aplicación.

### Qué es prosa y qué no

- **Un encabezado es una etiqueta corta.** `h1`–`h6` nombran una sección; nunca contienen un
  párrafo. El límite práctico son 20 palabras, y la prueba Tier 4
  `test_ningun_encabezado_es_un_parrafo` lo hace cumplir en todas las vistas.
- **Todo texto narrativo lleva la clase `.prosa`.** Esa clase es el contrato: es lo que
  recibe justificación, separación silábica, interlineado y ritmo de párrafo.
- Cuando los datos traen una descripción extensa en un solo campo,
  `app/web/static/js/modulos/texto.js` la separa con `dividirDescripcion()` en un título
  breve para el encabezado y un detalle que se pinta como `<p class="prosa">`.

### Composición

- Toda prosa (`.prosa`, `p`, `li`, `dd`, `legend`, `caption`) ocupa el `100 %` del ancho
  interno disponible de su región (`inline-size: 100%`, `max-inline-size: 100%`,
  `min-inline-size: 0`). La medida acotada (`--prosa-medida`) es opcional y se pide con
  `.prosa--medida`.
- La justificación (`text-align: justify; text-align-last: start`) y la separación silábica
  (`hyphens: auto`, habilitada por `lang="es-CO"`) se aplican en **cualquier ancho de
  región**, desde 320 px. No hay umbral: la prosa de una tarjeta en celular se compone igual
  que la de un informe en escritorio.
- `text-wrap: pretty` en la prosa evita líneas viudas; `text-wrap: balance` reparte los
  encabezados de varias líneas.
- Excepciones declaradas: `.prosa--izquierda` y `.prosa--compacta` nunca se justifican.
  Cualquier otra excepción se agrega a la lista de elementos no narrativos de `base.css`.
- Envoltura natural (`white-space: normal; word-break: normal`) y cero truncamiento de texto
  natural. Un detalle muy largo se pliega con `line-clamp` y un botón «Ver más» accesible,
  nunca se recorta con puntos suspensivos sin salida.
- Tablas amplias contenidas en `.tabla-contenedor` con desplazamiento horizontal propio.

### Regiones contenedoras

Una consulta `@container` sin contenedor ancestro es **siempre falsa**. La justificación ya
no depende de una de ellas, pero los componentes sí ajustan su composición al ancho real de
la región, así que toda región que contenga prosa debe declarar `container-type: inline-size`,
bien por su componente, bien con la utilidad `.region-prosa`. La prueba Tier 4
`test_toda_prosa_vive_en_una_region_contenedora` convierte esa falla invisible en una falla
visible.

### Apilar antes que comprimir

En un contenedor estrecho las regiones se apilan antes de comprimir las palabras. La tarjeta
de elemento de entrega (`.entrega-tarjeta`, que es su propio contenedor de consulta) lo
resuelve en `app/web/static/css/modulos/entrega.css` con `@container (max-inline-size: 30rem)`:
la región de texto pasa a `flex-basis: 100%`, las insignias de estado suben a su propio
renglón con `order: -1`, el botón de recibido baja con `order: 1` y la banda de cifras
(`.entrega-metricas-grid`) baja a dos columnas, con la cifra que trae desglose ocupando la
fila completa. Sin esa regla, en un celular de 390 px la insignia se quedaba con cerca de un
tercio del ancho de la tarjeta y la descripción se leía en una columna de ~246 px.

### Decisión registrada: justificación sin umbral

La sección 7.4 canónica prescribe justificar solo cuando la región de lectura alcanza las
`30rem`. Este proyecto justifica en todo ancho por decisión explícita del usuario del
**2026-12-08**, tomada al revisar la vista celular del enlace público de entrega. El token
`--prosa-umbral-justificado` se retiró de `tokens.css` por quedar sin uso, y las pruebas
Tier 4 `test_la_prosa_ocupa_el_ancho_de_su_region` y
`test_la_descripcion_de_cada_elemento_es_prosa_y_no_encabezado` exigen ahora `justify` en los
seis anchos de referencia. El estándar del workspace DevBrain no se modificó.

## Reporte imprimible de entrega

El reporte de entrega (`app/web/static/css/modulos/reporte_entrega.css`) se sirve
autocontenido: se imprime, se guarda como PDF y se abre desde el enlace público sin red. Por
eso su CSS se incrusta en el render en lugar de enlazarse, no entra al barril `estilos.css` y
declara su propio `:root`.

- **Los ocho colores del reporte son los canónicos de esta paleta.** No quedan divergencias.
- **El ámbar `--pendiente-fondo: #fff8d6` se neutraliza a blanco dentro de `@media print`.**
  En pantalla significa «pendiente», como en el resto de la aplicación; impreso, una celda
  ámbar en cada fila pendiente lee como resaltador y gasta tóner en un acta que se imprime
  completa.
- **Los fondos decorativos se imprimen en blanco, no se fuerzan con `print-color-adjust`.**
  El acta sale igual esté o no marcado «Gráficos de fondo» en el diálogo de impresión. El
  estado de cada elemento lo portan el color del texto, el borde `currentColor` de la
  insignia y la marca `●` / `◐` / `○` de `.insignia__marca`, nunca el relleno.
- **El papel usa `@page { size: auto; margin: 14mm 12mm 16mm }`.** Lo que descuadraba el acta
  entre equipos eran los márgenes; fijar `size: A4` inhabilita el selector de papel de Chrome
  y rompería un flujo institucional en carta.
- La envoltura de tablas anchas se llama `.tabla-contenedor`, igual que en el resto de la
  aplicación, y la prosa del acta sigue la misma política: justificada en todo ancho.

Los ocho colores están ratcheteados por
`tests/tier3/test_reporte_entrega_estilos.py::test_los_tokens_del_reporte_siguen_siendo_los_mismos_de_antes`.

## Contratos de estabilidad (Pruebas Tier 4)

- Todos los identificadores y atributos `data-vista-destino`, `data-bloque-tab` y `aria-*` cubiertos por las pruebas Playwright Tier 4 permanecen estables ante mejoras visuales.
