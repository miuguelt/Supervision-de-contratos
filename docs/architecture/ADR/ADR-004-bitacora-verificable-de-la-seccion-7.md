# ADR-004. Bitácora verificable de la modificación contractual (Sección 7)

- **Estado:** aceptada
- **Fecha:** 2026-12-01
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

La Sección 7 del GCCON-F-031 construía la justificación de la modificación y la aplicaba al
informe, pero no recordaba nada del trámite. La revisión del comportamiento real encontró
cuatro pérdidas concretas:

1. **Subir un documento borraba el trabajo.** `agregar_documentos_contrato` reconstruía el
   `AnalisisGuardado` completo a partir del reanálisis y descartaba el informe anterior. Como
   `detalle_modificacion` vive dentro de `InformeSupervision`, cargar una factura con
   `?reanalizar=true` eliminaba los ítems, el área solicitante, la necesidad, el estado del
   trámite y el texto de la Sección 7.
2. **Las advertencias no se guardaban.** Los avisos de lectura por archivo y hoja y las del
   diagnóstico —tope del 50 %, saldo del CDP, precios distintos al adjudicado, diferencias de
   redondeo, ítems repetidos entre áreas— solo viajaban en la respuesta HTTP. Al recargar, la
   interfaz recalculaba una versión aproximada en el navegador y las del servidor
   desaparecían sin que nadie las hubiera atendido.
3. **No había historial ni acumulación.** Existía un único `detalle_modificacion` que se
   sobrescribía, y aplicar una modificación nunca la registraba en
   `expediente.modificaciones`, que es de donde `analizar_viabilidad_modificacion` saca
   `adiciones_previas`: una segunda adición no contaba la primera contra el tope legal.
4. **Nada era comprobable.** Los Excel de solicitud se leían en memoria y se descartaban, así
   que no quedaba constancia de qué archivo había producido qué ítem.

## Decisión

Se agrega una **bitácora de solo-agregar** para la Sección 7, con huella SHA-256 encadenada,
colgada del análisis guardado y no del informe.

1. **La bitácora vive en `AnalisisGuardado`, no en `InformeSupervision`.** El formato
   GCCON-F-031 no tiene un campo para el historial del trámite: es un registro de la gestión,
   no una celda del documento. Meterlo en el informe habría arrastrado la prueba dorada
   (`tests/tier2/test_generador_informe.py`) y habría obligado a decidir qué hace el generador
   de Word con un dato que el formato no pide. El modelo nuevo es
   `BitacoraModificaciones(asientos, advertencias, fuentes)`, con columna propia en SQLite y
   en PostgreSQL —agregada de forma idempotente para las bases que ya existían— y presente en
   el paquete de respaldo.
2. **Los asientos solo crecen.** Marcar una advertencia como atendida o aceptada no corrige el
   asiento donde apareció: escribe uno nuevo. Esa es la propiedad que hace comprobable la
   cadena: si un asiento anterior cambiara, su huella dejaría de corresponder.
3. **El canónico se escribe campo por campo, no por reflexión.** `texto_canonico` enumera los
   campos de forma explícita. Si se hiciera recorriendo la `dataclass`, agregar un campo
   cambiaría en silencio la huella de todos los asientos ya registrados y la comprobación
   empezaría a fallar sin que nada estuviera mal.
4. **El instante llega desde el servicio.** El dominio no llama a `datetime.now()`: recibe el
   `ahora`. Así un asiento es reproducible y su huella se puede verificar en una prueba sin
   congelar el reloj.
5. **El código de la advertencia es su identidad.** `TOPE-50`, `CDP-SALDO`, `PRECIO-ITEM-6`,
   `FACTURA-EXCEDE-VALOR` y los demás se construyen con datos que no cambian de una corrida a
   otra. Por eso `fusionar_advertencias` puede conservar el estado y la nota del supervisor
   cuando la misma advertencia se vuelve a derivar. Una advertencia que ya no se levanta sale
   del conjunto vigente pero queda en su asiento; una que se había marcado como atendida y
   reaparece vuelve a estar vigente, porque el dato que la originaba no se corrigió.
6. **Los avisos de lectura son pegajosos.** Un aviso de parseo es un hecho del pasado: el
   archivo quedó guardado tal como llegó. `advertencias_persistentes` lo mantiene vigente
   hasta que el supervisor lo marque como atendido, porque derivarlo de nuevo es imposible sin
   volver a cargar el archivo.
7. **Las advertencias entran al informe, no solo a la pantalla.** Las vigentes de severidad
   alta y media y las aceptadas con nota se escriben como constancia al cierre de la Sección 7,
   y en solicitud previa las altas vigentes impiden que la certificación autorice el otrosí.
   Una advertencia aceptada con constancia motivada sí permite autorizar, y la certificación
   cita la nota. Los parámetros nuevos de `construir_bloque_justificacion`,
   `aplicar_modificacion_a_informe`, `generar_informe` y `generar_anexo` son opcionales: con
   el valor vacío producen exactamente el texto anterior, y la prueba dorada no se toca.
8. **La modificación formalizada pasa a la memoria del expediente.** Al aplicarla con el
   trámite en `formalizada`, `acumular_modificacion_en_expediente` agrega un
   `ModificacionContrato` —idempotente por tipo, valor, días y fecha— para que la siguiente
   adición cuente contra el tope del 50 % y contra el valor vigente.
9. **Los soportes se guardan aparte.** La carpeta `modificacion/` del expediente recibe los
   Excel de solicitud, el texto pegado y las facturas del trámite. Está excluida de
   `rutas_admitidas` y de `Expedientes.archivos`, porque un Excel de materiales no es un
   documento del contrato y no debe entrar a la clasificación ni al reanálisis.

10. **Reanalizar conserva, agregar un documento vuelve a aplicar.** Los dos caminos
    trasladan la Sección 7 al informe reconstruido, pero solo `POST /documentos` vuelve a
    aplicar la modificación. La asimetría es deliberada: agregar un documento es una
    actualización incremental y el supervisor espera que el informe siga al día, mientras que
    «Analizar el expediente» es empezar de nuevo desde los documentos. Tras un reanálisis, los
    campos de aspectos generales quedan como los extrajo el expediente y basta pulsar «Aplicar
    al informe» para ponerlos acordes al trámite, con su asiento en la bitácora.

## Consecuencias

- Subir una factura ya no borra la Sección 7: el detalle se traslada al informe reconstruido
  y la modificación se vuelve a aplicar, de modo que el documento nuevo entra al diagnóstico y
  puede cambiar la certificación.
- El anexo de análisis imprime los asientos con su huella, las advertencias con la constancia
  del supervisor, los archivos con su SHA-256 y el resultado de comprobar la cadena. Es la
  parte del expediente que un control puede revisar sin confiar en la aplicación.
- La huella depende del contenido canónico. Cambiar el orden o el formato de `texto_canonico`
  invalida las bitácoras ya escritas: si alguna vez hace falta, se agrega una versión nueva al
  canónico en lugar de editar la existente.
- El conjunto de advertencias vigentes es el que se persiste. Un endpoint que registre un
  asiento debe pasar el conjunto completo después de fusionar, no solo las nuevas.
- `app/dominio/bitacora_modificaciones.py` queda bajo la compuerta Tier 1 al 100 % de
  funciones y ramas, sin mocks, como el resto del dominio.
