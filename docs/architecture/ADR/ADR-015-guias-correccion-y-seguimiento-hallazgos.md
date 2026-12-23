# ADR-015. Guías de corrección, navegación directa y seguimiento de hallazgos

- **Estado:** aceptada
- **Fecha:** 2026-12-23
- **Ámbito:** `_projects/Supervision de contratos`
- **Complementa:** ADR-001, ADR-003, ADR-004, ADR-014

## Contexto

Los hallazgos del análisis ya citaban norma, severidad y evidencia, pero el texto de
`recomendacion` era breve y la interfaz adivinaba a dónde navegar mediante expresiones
regulares en `hallazgos.js` (además con el prefijo errado `FN-` en lugar de `FI-`). Como
resultado, muchas reglas enviaban a «Aspectos generales» o «Avance financiero» aunque se
corrigieran en Garantías, Modificaciones, Seguridad social, Cargar documentos o SECOP II.
Tampoco existía guía paso a paso de corrección ni forma de dejar constancia cuando el
supervisor atiende o justifica un hallazgo con nota motivada.

## Decisión

1. **Fuente única en el dominio puro.** Se crean `app/dominio/guias_hallazgos.py` (tipos,
   clave estable y gestión de estados) y `app/dominio/guias_hallazgos_catalogo.py` (guías
   de las 52 reglas: `LG-01`..`LG-22`, `IN-01`..`IN-11`, `PR-01`..`PR-12`, `FI-01`..`FI-07`).
   La misma definición alimenta la API, la interfaz web, el plan de acción, el semáforo
   jurídico y el anexo Word. Una prueba Tier 1 verifica que toda regla de `CATALOGO` tenga
   su guía y que no existan entradas huérfanas.
2. **Navegación directa con acciones secundarias.** Cada guía declara su tipo de corrección
   (`en_app`, `subir_soporte` o `tramite_externo`), un destino principal exacto (vista,
   subpestaña opcional del informe y selector CSS de enfoque), acciones secundarias cuando
   aplica y enlaces oficiales para trámites externos (por ejemplo, verificación de
   inhabilidades `LG-08` y consultas en SECOP II `PR-10`).
3. **Explicación accionable.** Cada guía incluye dónde se corrige, qué documento o dato se
   necesita, pasos numerados y cómo verificar que el hallazgo desaparezca o quede
   respaldado. La tarjeta web lo presenta con bloque desplegable; el anexo Word lo incluye
   de forma estructurada.
4. **Seguimiento auditable sin alterar el modelo `Hallazgo`.** La identidad estable de cada
   hallazgo se calcula con SHA-256 a partir de `(regla, descripción normalizada)`. La gestión
   (`pendiente`, `atendido`, `justificado`) con fecha y nota se guarda en
   `AnalisisGuardado.metadatos["gestion_hallazgos"]`, manteniendo compatibilidad con SQLite,
   PostgreSQL, memoria y respaldos anteriores sin migración de esquema ni cambios a la
   prueba dorada de `GCCON-F-031`.
5. **Efecto sobre bloqueos y firma.** Un hallazgo `justificado` exige nota motivada; tanto
   `atendido` como `justificado` siguen visibles y auditables en la interfaz y en el anexo
   Word, pero dejan de contarse como urgentes pendientes y no bloquean `listo_para_firmar`.
6. **Flujo guiado en la interfaz.** Se incorpora una franja contextual al saltar desde un
   hallazgo hacia la vista destino, con regreso a Hallazgos, salto al siguiente pendiente y
   acceso directo al visor documental en la página citada. Al autoguardar el informe se
   actualizan en vivo los hallazgos y se avisa cuando el hallazgo activo se resuelve.
7. **Historial inmutable y filtros multirregla.** Cada cambio de estado sobre un hallazgo
   agrega un asiento *append-only* encadenado por SHA-256 en
   `metadatos["historial_gestion_hallazgos"]` (`app/dominio/historial_hallazgos.py`),
   verificado en la API y en el anexo Word. El mismo módulo publica las plantillas de nota
   rápida usadas por la interfaz, y el semáforo jurídico filtra por todas sus reglas
   relacionadas en conjunto.

## Consecuencias

- El informe `GCCON-F-031` y su prueba dorada no cambian.
- No se introducen dependencias externas ni migraciones destructivas de base de datos.
- La interfaz elimina el enrutamiento por expresiones regulares y queda acoplada al contrato
  tipado del dominio.
