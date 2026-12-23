# ADR-014. Módulo Paso 7: Autorización de pago

- **Estado:** aceptada
- **Fecha:** 2026-12-23
- **Ámbito:** `_projects/Supervision de contratos`
- **Complementa:** ADR-011, ADR-012, ADR-013

## Contexto

El Paso 6 («Trámite de pago») genera los tres formatos editables (`GIL-F-010`, `GRF-F-087` y
`GRF-F-089`) y permite unir manualmente archivos PDF en `FV_`, `GF_` y `GC_`. Sin embargo, al
momento de solicitar la autorización formal ante la Subdirección y el Grupo de Recursos
Financieros, el supervisor todavía tenía que revisar archivo por archivo qué soportes ya
estaban en el expediente, volver a cargarlos para armar los tres PDF unificados, redactar los
dos bloques del correo y revisar a mano inconsistencias entre documentos (cédula distinta en
antecedentes, RP distinto, años errados o notas que no suman el valor facturado).

## Decisión

1. **Paso 7 separado («Autorización de pago»).** Reutiliza todo lo guardado en Pasos 1–6 sin
   duplicar datos. Permite seleccionar cualquier trámite (`Pago 1`, `Pago 2`…) o iniciar el
   Pago 1 directamente desde Paso 7.
2. **Solo pedir lo que falta.** `app/dominio/autorizacion_pago.py` mapea cada página PDF del
   repositorio del contrato a los roles exactos de `FV_`, `GF_` y `GC_` (soportando tanto PDF
   sueltos como paquetes combinados) y adapta la lista según si el contrato es de bienes,
   mixto o servicios. En la interfaz se muestran primero únicamente los documentos faltantes.
3. **Prioridad al PDF firmado sin bloquear borradores.** Para `GIL-F-010`, `GRF-F-087` y
   `GCCON-F-031` se usa siempre el PDF firmado cuando existe en el repositorio. Si falta, se
   ofrece subirlo en el mismo espacio o descargar el borrador editable, y se marca el paquete
   `.zip` como `BORRADOR` con el resumen de pendientes y alertas.
4. **Carga integrada al repositorio y enriquecimiento no destructivo.** Todo archivo nuevo
   pasa por `Expedientes.agregar_archivos` (deduplicación por huella SHA-256, ADR-013) y
   ejecuta extracción únicamente para llenar campos vacíos en expediente, informe (Paso 4) y
   pagos (Paso 6), sin sobrescribir datos confirmados por el supervisor (ADR-012).
5. **Nuevos tipos documentales y extracción específica.** Se incorporan `NOTA_ENTRADA_ALMACEN`
   (Mov. 102, 202, 204 y 208) para autocompletar las filas de `GRF-F-087`, y
   `CERTIFICACION_SEGURIDAD_SOCIAL` separada de la planilla PILA. El lector del RP ahora
   captura también cédula de ciudadanía para personas naturales.
6. **Revisión cruzada previa y correos editables.** Se alertan (sin bloquear) diferencias de
   RP, NIT/cédula en formatos y antecedentes, novedades en antecedentes, cuadre de notas de
   entrada, cuenta bancaria frente al RP, vigencias y años inusuales. Los correos de
   Subdirección y Recursos Financieros se configuran de forma editable dentro de
   `GestionPagosContrato.configuracion_autorizacion`, sin correos personales fijos en el código.

## Consecuencias

- El paquete `.zip` entrega `FV_...pdf`, `GF_...pdf`, `GC_...pdf`, `GRF-F-089` (`.docx`),
  el correo de solicitud y autorización (`.docx` y `.txt`) y `LEAME_Estado_Paquete.txt`.
- El informe `GCCON-F-031` y su prueba dorada no cambian.
- Las configuraciones nuevas viven dentro de `gestion_pagos` (JSON/JSONB), conservando
  compatibilidad con respaldos anteriores sin migraciones de esquema.
