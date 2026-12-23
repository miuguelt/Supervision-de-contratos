# ADR-012. Completitud de los formatos de pago

- **Estado:** aceptada
- **Fecha:** 2026-12-23
- **Ámbito:** `_projects/Supervision de contratos`
- **Complementa:** ADR-011

## Contexto

Los formatos `GIL-F-010`, `GRF-F-087` y `GRF-F-089` se descargaban con casillas vacías o con
datos equivocados. La simulación con el expediente de muestra encontró cuatro causas:

1. El lector del CDP tomaba el código PCI como rubro y perdía las líneas siguientes.
2. La lista de pendientes omitía casillas y aceptaba una nota de almacén sin datos.
3. Los faltantes estaban repartidos en seis pasos y se pedían más de una vez.
4. En los Excel impresos, el objeto y el rubro salían cortados. El número del acta quedaba
   escrito con letra blanca.

## Decisión

1. **Una sola lista de datos.** `DATOS_FORMATOS_PAGO` declara cada dato, las casillas que llena y
   dónde encontrarlo. `app/dominio/completitud_pago.py` calcula con ella el avance, los
   pendientes y los campos compartidos. La pantalla no mantiene una lista propia.
2. **Tres estados por dato.** `falta`, `por_confirmar` y `revisar`. Un valor propuesto se
   distingue de uno confirmado, y editarlo o confirmarlo lo da por listo.
3. **Proponer sin certificar.** Sin entrega registrada se proponen las cantidades contratadas. El
   acta las muestra como `POR CONFIRMAR (n)` hasta que el supervisor las confirme.
4. **Llenar solo lo vacío.** Buscar de nuevo en el expediente nunca reemplaza lo que la persona
   escribió.
5. **Avisar sin bloquear.** La descarga con faltantes los enumera y permite bajar el borrador. Las
   casillas obligatorias vacías dicen `POR DILIGENCIAR`, salvo las que alimentan fórmulas.
6. **El registro presupuestal manda.** De él salen el rubro, la dependencia, el recurso y el
   ordenador del gasto. Si ese nombre difiere del predeterminado, queda por confirmar.
7. **Lo escrito debe leerse impreso.** El parcheo agrega estilos copiados de los originales para
   repartir el texto en varias líneas y sube el alto de la fila. No modifica los estilos de la
   plantilla ni reduce ninguna fila. En `GIL-F-010` se combina `C18:J18` para el rubro.

## Consecuencias

- El supervisor escribe cada dato una vez y descarga los formatos juntos en un `.zip`.
- El número de factura, las notas de almacén, el uso presupuestal y las fichas se siguen pidiendo
  cuando no están en los documentos ni en un pago anterior.
- Los contratos analizados antes de esta decisión no tienen las líneas del registro
  presupuestal. Hay que volver a analizarlos; los pagos y la entrega se conservan.
- El alto de las filas se calcula por cantidad de letras, así que puede sobrar algo de espacio.
- El informe `GCCON-F-031` y su prueba dorada no cambian.
