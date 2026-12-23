# Producto — Supervisión de contratos CGAO (SENA)

## Propósito

Aplicación web de uso local y en red controlada para apoyar a los supervisores del Centro de Gestión Agroempresarial del Oriente (CGAO · SENA) en el análisis de expedientes contractuales del SECOP II, la verificación documental por reglas normativas colombianas y la generación del informe oficial de supervisión **GCCON-F-031** y su anexo de análisis.

## Usuarios principales

1. **Supervisor contractual:** carga expedientes (PDF, Excel, Word, imágenes o ejemplos), ejecuta el análisis normativo, revisa hallazgos por severidad, diligencia los 10 bloques del informe GCCON-F-031 y descarga los documentos oficiales.
2. **Verificador de recepción en campo:** usa la vista **Paso 5 (Entrega)** y la ruta pública de verificación para marcar elementos recibidos y adjuntar evidencia fotográfica desde computador, tableta o celular.

## Flujo principal de trabajo

1. **Dashboard (Centro de control):** listado maestro de contratos guardados con búsqueda, filtros y borrado por lote, más panel de avance por etapas y por los 10 bloques del informe.
2. **Paso 1 de 6 — Cargar:** ingesta de documentos del expediente y clasificación automática por etapa.
3. **Paso 2 de 6 — Analizar:** ejecución de reglas de verificación, cruce de precios y consulta de fuentes externas (SECOP Abierto).
4. **Paso 3 de 6 — Hallazgos:** priorización por severidad (`alta`, `media`, `informativa`), evidencia con documento y página, certeza y plan de acción.
5. **Paso 4 de 6 — Informe GCCON-F-031:** edición guiada por subpestañas de los 10 bloques, código de colores del borrador (sin resaltado, amarillo y turquesa), revisión previa, Sección 7 (bitácora de modificaciones) y exportación en Word.
6. **Paso 5 de 6 — Entrega:** verificación física de elementos contratados (consumo o devolutivos), evidencias fotográficas y enlace público de recepción.
7. **Paso 6 de 6 — Trámite de pago:** guía de los 6 hitos del instructivo 2026, precarga verificable desde expediente/entrega/perfil del supervisor, panel «Completa lo que falta» que pide cada dato una sola vez y lo lleva a todos los formatos, control de saldo acumulado, sincronización automática con el avance financiero del GCCON-F-031 y generación fiel de `GIL-F-010`, `GRF-F-087` y `GRF-F-089`.

## Principios irrenunciables

- El resultado apoya la decisión del supervisor; nunca inventa datos ni reemplaza la firma humana.
- Español de Colombia (`es-CO`) claro, completo y sin anglicismos innecesarios.
- Cero dependencias de compilación en cliente: HTML, CSS y módulos ES nativos servidos por FastAPI.
