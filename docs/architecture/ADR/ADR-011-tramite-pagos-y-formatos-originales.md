# ADR-011. Trámite de pago guiado y generación fiel de formatos SENA

- **Estado:** aceptada
- **Fecha:** 2026-12-21
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

El Centro de Gestión Agroempresarial del Oriente (CGAO · SENA) incorpora tres formatos
oficiales y dos instructivos para el trámite de pagos de bienes y servicios 2026:

1. `GIL-F-010` (v08, `.xlsx`): Acta de recibo a satisfacción de bienes.
2. `GRF-F-087` (v03, `.xlsx`): Relación de notas de entrada de almacén para pago de contratos.
3. `GRF-F-089` (v04, `.docx`): Comunicación interna para registro de obligaciones.
4. *Instructivo Registro como Supervisor en SIIF Nación* (PDF).
5. *Instructivo Trámite de Pagos Bienes y Servicios 2026* (PDF).

Al inspeccionar los libros Excel con `openpyxl` se comprobó que `openpyxl.save()` elimina
formas DrawingML (`xl/drawings/*`) y extensiones de validación de datos (`<extLst>`).
Reconstruir los formatos desde cero rompería la identidad visual y las fórmulas del SENA.

## Decisión

1. **Parcheo OOXML quirúrgico para `.xlsx`.** Las plantillas `GIL-F-010` y `GRF-F-087` se
   copian bit a bit a `plantillas/`. Un adaptador dedicado (`app/adaptadores/documento_xlsx.py`)
   reescribe únicamente el XML de la hoja destino preservando estilos, combinaciones, dibujos,
   imágenes, `printerSettings`, `<extLst>`, hojas auxiliares (`Instrucciones`, `DATOS`,
   `LISTADO PCI's`) y todas las celdas con fórmula (`VLOOKUP`, `SUM`, `=+I57+I58`), activando
   `fullCalcOnLoad="1"` en `xl/workbook.xml`.
2. **Plantilla derivada para `GRF-F-089`.** Se genera
   `plantillas/GRF-F-089-comunicacion-registro-obligacion.docx` mediante
   `herramientas/derivar_plantilla_grf089.py` conservando el encabezado institucional, pie
   `GRF-F-089 V04`, cuadros de clasificación y estructura de la Tabla 1.
3. **Dominio puro para el trámite de pago.** `app/dominio/tramite_pago.py` concentra los
   modelos inmutables, catálogos oficiales, guías contextuales de los 6 hitos, evaluación del
   plazo de 3 días en SIIF Nación, validaciones de vigencias (RUT ≤ 180 días, parafiscales y
   certificación bancaria ≤ 30 días), nomenclatura `FV_`/`GF_`/`GC_` y generación de correos,
   sin entrada ni salida ni reloj del sistema.
4. **Múltiples pagos por contrato con adaptación bienes/servicios/mixto.** Un contrato conserva
   el historial de sus trámites (`Pago 1`, `Pago 2`…) en `AnalisisGuardado.gestion_pagos`.
   La naturaleza del contrato se infiere de forma editable para marcar como «No aplica» el
   almacén (`GIL-F-010` y `GRF-F-087`) en contratos de solo servicios, sin bloquear su uso.
5. **Cero valores inventados.** Los datos institucionales del CGAO 2026 se ofrecen como
   valores predeterminados editables. Todo campo sin respaldo del expediente o del usuario se
   reporta como pendiente y nunca se reemplaza por un dato supuesto.
6. **Instructivos PDF en ruta controlada.** Los dos PDF originales se sirven desde
   `GET /api/instructivos/{slug}` aceptando exclusivamente los dos identificadores permitidos.
7. **Integración sin doble digitación entre expediente, Paso 5, Paso 4 y Paso 6.**
   - **Perfil reutilizable del supervisor:** cada usuario puede guardar sus datos (nombre,
     identificación, cargo, correo y contacto) en la tabla `perfiles_supervisor`; se precargan
     en cada trámite nuevo y siguen siendo editables por pago.
   - **Precarga verificable desde documentos de ejecución:** la extracción de facturas desglosa
     `subtotal` e `iva` cuando el XML DIAN o el PDF los reportan; la certificación bancaria
     aporta banco, tipo de cuenta y número de cuenta; y el RUT, las planillas PILA y la
     certificación bancaria alimentan las fechas de vigencia del paquete `GF_`. Cuando el
     expediente tiene varias facturas, el supervisor elige cuál aplicar al trámite.
   - **Vínculo con recibidas de Paso 5 y clasificación consumo/devolutivos:** cada elemento de
     entrega declara si es de consumo o devolutivo y cada pago puede vincularse a una o varias
     recibidas (o a la entrega global) para precargar las cantidades del `GIL-F-010`.
   - **Saldo acumulado y sincronización automática con Paso 4:** se calcula el valor vigente
     del contrato menos la suma de los pagos registrados (alertando si se excede) y cada
     creación, actualización o eliminación en Paso 6 sincroniza automáticamente la tabla
     `avance_financiero` del informe `GCCON-F-031` sin alterar el informe cuando no hay
     trámites registrados.

## Consecuencias

- Los tres formatos descargados son idénticos a los originales del sistema de calidad del SENA
  y mantienen sus fórmulas listas para recalcular al abrirse.
- El Paso 6 («Trámite de pago») acompaña al supervisor desde la facturación electrónica hasta
  el correo de solicitud al Subdirector, sin afectar el generador ni la prueba dorada de
  `GCCON-F-031`.
