# ADR-007. Trámite de la modificación: correo a Subdirección y pasos legales

- **Estado:** aceptada
- **Fecha:** 2026-12-04
- **Ámbito:** `_projects/Supervision de contratos`
- **Antecedente:** [ADR-004](ADR-004-bitacora-verificable-de-la-seccion-7.md)

## Contexto

La aplicación construía la Sección 7, diagnosticaba la viabilidad de la modificación y
llevaba su bitácora, pero se detenía en el documento. El supervisor quedaba con el informe
listo y sin dos cosas que el trámite exige y que vivían en su memoria:

1. **La comunicación.** La modificación la autoriza el ordenador del gasto. Sin la solicitud
   escrita a la Subdirección del Centro no hay autorización, y el expediente no conserva qué
   se pidió ni con qué fundamento.
2. **La secuencia.** Entre la solicitud y el otrosí perfeccionado hay actuaciones con
   oportunidad propia y responsable distinto: la solicitud del contratista antes del
   vencimiento del plazo, el certificado de disponibilidad presupuestal previo al
   compromiso, la suscripción antes de que el plazo venza, el certificado modificatorio de
   garantías y la publicación en el SECOP II dentro de los tres días hábiles siguientes. Una
   sola de ellas por fuera de tiempo deja la modificación sin respaldo.

El informe GCCON-F-031 no tiene una celda para nada de esto, igual que no la tiene para la
bitácora (ADR-004, decisión 1).

## Decisión

Se agrega `app/dominio/tramite_modificacion.py`, dominio puro, que redacta el correo a la
Subdirección y deriva los pasos de cada parte.

1. **El trámite se deriva, no se plantilla.** El correo y los pasos salen del tipo de
   modificación, de las cifras del `DiagnosticoModificacion` y de los datos del expediente.
   Una plantilla fija con huecos obligaría al supervisor a escribir de nuevo lo que la
   aplicación ya calculó —el valor en letras, el porcentaje acumulado frente al tope, el
   saldo del certificado de disponibilidad, la nueva fecha de terminación— y permitiría
   remitir cifras que no corresponden al diagnóstico vigente.
2. **Lo que decide el tipo vive en el catálogo que ya existe.** `asunto_correo`,
   `peticion_correo` y `anexos_exigidos` se agregaron a `DefinicionTipoModificacion`, al lado
   de `normas_base`, `verbo_autorizacion` y `cambios_esperados`. Son campos con valor
   predeterminado vacío, así que ninguna construcción anterior se rompe, y `GET /api/catalogo`
   —que la pantalla ya consume— los expone sin lógica nueva en el navegador.
3. **Tres estados por paso, no dos.** `PasoTramite.cumplido` es `True` cuando el expediente
   lo acredita, `False` cuando el requisito hoy no se cumple y `None` cuando la aplicación no
   lo puede comprobar. Un sistema de dos estados tendría que elegir entre mentir —marcar como
   cumplido lo que nadie verificó— o alarmar —marcar como incumplido lo que probablemente
   esté bien—. Es la misma regla que ya rige los hallazgos con `Certeza.SIN_VERIFICAR`: nunca
   se rellena lo que no se pudo verificar.
4. **La advertencia alta frena el correo, no el trámite.** Con una advertencia de severidad
   alta vigente, el correo sale encabezado por `advertencia_previa` diciendo que no se remita
   hasta atenderla o aceptarla con constancia motivada. Es coherente con la certificación: una
   alta sin resolver impide autorizar el otrosí, y una aceptada con nota sí permite autorizar.
5. **El correo no entra al Word del informe.** El trámite es gestión del expediente, no
   contenido del formato del sistema de calidad. Entra al anexo de análisis —que se construye
   sin plantilla, precisamente porque es un documento de trabajo del supervisor— con el
   parámetro opcional `tramite` de `generar_anexo`. Con el valor vacío el anexo sale idéntico
   y la prueba dorada del GCCON-F-031 no se toca.
6. **La pantalla pide el borrador con lo que tiene en pantalla.**
   `POST /api/analisis/{clave}/modificacion/tramite` recibe el detalle que el supervisor está
   editando y devuelve el trámite sin tocar el informe ni la bitácora. Un `GET` sobre lo
   guardado habría mostrado el correo de la versión anterior mientras el supervisor cambia el
   tipo o las cantidades. Sin detalle en el cuerpo, el endpoint usa la Sección 7 ya guardada,
   que es lo que necesita la pantalla al reabrir un contrato.

## Consecuencias

- El expediente conserva la solicitud: el anexo imprime el correo remitido y la lista de
  pasos con su estado al momento del análisis.
- `app/dominio/tramite_modificacion.py` queda bajo la compuerta Tier 1 al 100 % de funciones
  y ramas, sin mocks, como el resto del dominio.
- Los textos del trámite entran a la compuerta de redacción es-CO como un corpus propio
  (`tests/test_redaccion.py`), porque son prosa que lee una persona y concentran palabras
  donde la tilde se cae sola: adición, prórroga, días, póliza, ejecución.
- Agregar un tipo de modificación obliga a escribir su asunto, su petición y sus anexos: sin
  ellos el correo sale incompleto. Es deliberado, y la prueba del catálogo lo exige.
- El correo se arma con la marca «POR DILIGENCIAR» cuando faltan el número del contrato, el
  contratista o el supervisor, en lugar de salir con huecos silenciosos.
