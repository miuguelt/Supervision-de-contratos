"""Guías de corrección para las reglas legales (`LG-01` a `LG-22`)."""

from __future__ import annotations

from app.dominio.guias_hallazgos import (
    DestinoHallazgo,
    EnlaceOficial,
    GuiaCorreccionHallazgo,
    TipoCorreccion,
)

_DEST_CARGAR = DestinoHallazgo(
    etiqueta="Cargar soporte en 1. Cargar",
    vista="vista-cargar",
    selector="#boton-agregar-documentos",
)
_DEST_CHECKLIST = DestinoHallazgo(
    etiqueta="Revisar documentos esenciales",
    vista="vista-cargar",
    selector="#checklist-documentos-sena",
)
_DEST_SECOP = DestinoHallazgo(
    etiqueta="Contrastar en 2. Analizar (SECOP II)",
    vista="vista-analizar",
    selector="#boton-contrastar-secop",
)
_DEST_PLAN = DestinoHallazgo(
    etiqueta="Ver plan de acción",
    vista="vista-analizar",
    selector="#plan-accion",
)
_DEST_ASPECTOS = DestinoHallazgo(
    etiqueta="Ir a Aspectos generales",
    vista="vista-informe",
    bloque="bloque-aspectos",
    selector="#campos-generales",
)
_DEST_FECHAS = DestinoHallazgo(
    etiqueta="Revisar fechas en Aspectos generales",
    vista="vista-informe",
    bloque="bloque-aspectos",
    selector='[data-clave="fecha_inicio"] input',
)
_DEST_VALOR = DestinoHallazgo(
    etiqueta="Revisar valores en Aspectos generales",
    vista="vista-informe",
    bloque="bloque-aspectos",
    selector='[data-clave="valor_inicial"] input',
)
_DEST_CLASIFICACION = DestinoHallazgo(
    etiqueta="Ir a Clasificación de la información",
    vista="vista-informe",
    bloque="bloque-clasificacion",
    selector="#opciones-clasificacion",
)
_DEST_GARANTIAS = DestinoHallazgo(
    etiqueta="Ir a Garantías",
    vista="vista-informe",
    bloque="bloque-garantias",
    selector="#garantias",
)
_DEST_OBLIGACIONES = DestinoHallazgo(
    etiqueta="Ir a Obligaciones y ejecución",
    vista="vista-informe",
    bloque="bloque-ejecucion",
    selector="#obligaciones",
)
_DEST_SEGURIDAD = DestinoHallazgo(
    etiqueta="Ir a Seguridad social y antecedentes",
    vista="vista-informe",
    bloque="bloque-seguridad",
    selector="#seguridad",
)
_DEST_MODIFICACION = DestinoHallazgo(
    etiqueta="Ir a Sección 7 · Modificación",
    vista="vista-informe",
    bloque="bloque-modificacion",
    selector="#modificacion",
)
_DEST_CIERRE = DestinoHallazgo(
    etiqueta="Ir a Cierre y constancia",
    vista="vista-informe",
    bloque="bloque-cierre",
    selector="#constancia",
)
_DEST_TRAZABILIDAD = DestinoHallazgo(
    etiqueta="Ver trazabilidad documental",
    vista="vista-informe",
    bloque="bloque-trazabilidad",
    selector="#trazabilidad",
)
_DEST_PAGO = DestinoHallazgo(
    etiqueta="Ir a 6. Pago",
    vista="vista-pago",
)
_DEST_AUTORIZACION = DestinoHallazgo(
    etiqueta="Ir a 7. Autorización de pago",
    vista="vista-autorizacion-pago",
)

_ENLACE_SECOP = EnlaceOficial("SECOP II (Colombia Compra Eficiente)", "https://www.colombiacompra.gov.co/secop-ii")
_ENLACE_DATOS = EnlaceOficial("Datos abiertos SECOP II", "https://www.datos.gov.co")
_ENLACE_PROCURADURIA = EnlaceOficial("Procuraduría General (SIRI)", "https://www.procuraduria.gov.co")
_ENLACE_CONTRALORIA = EnlaceOficial("Contraloría General (SIBOR)", "https://www.contraloria.gov.co")
_ENLACE_POLICIA = EnlaceOficial("Policía Nacional (antecedentes y RNMC)", "https://www.policia.gov.co")
_ENLACE_REDAM = EnlaceOficial("REDAM (deudores alimentarios)", "https://redam.gov.co")
_ENLACE_DIAN = EnlaceOficial("DIAN (factura electrónica)", "https://www.dian.gov.co")

GUIAS_LEGALES: dict[str, GuiaCorreccionHallazgo] = {
    "LG-01": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos y 4. Informe · Aspectos generales",
        destino=_DEST_VALOR,
        que_necesitas="Estudios previos, CDP e invitación pública que acrediten el presupuesto oficial y la modalidad.",
        pasos=(
            "Verifica el valor del presupuesto oficial y la modalidad registrada en Aspectos generales.",
            "Contrasta que el monto corresponda a la menor cuantía de la vigencia o justifique la modalidad elegida.",
            "Si el documento que fija la cuantía no está cargado, súbelo en 1. Cargar.",
            "Si la modalidad está bien sustentada, deja constancia con nota en este hallazgo.",
        ),
        como_verificar="Vuelve a analizar el expediente o revisa que LG-01 ya no aparezca ni quede pendiente.",
        acciones_secundarias=(_DEST_CARGAR, _DEST_SECOP),
    ),
    "LG-02": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (expediente del contrato)",
        destino=_DEST_CARGAR,
        que_necesitas="Los documentos obligatorios faltantes de la etapa precontractual o contractual en PDF.",
        pasos=(
            "Revisa en el plan de acción qué documentos faltan y quién los expide.",
            "Descarga cada soporte del SECOP II o solicítalo al área responsable.",
            "Sube los archivos en 1. Cargar usando «Agregar más documentos» y verifica su tipo detectado.",
        ),
        como_verificar="Al terminar la carga y reanalizar, el documento aparece en la lista esencial y LG-02 desaparece.",
        acciones_secundarias=(_DEST_CHECKLIST, _DEST_PLAN),
        enlaces_oficiales=(_ENLACE_SECOP,),
    ),
    "LG-03": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (informe de evaluación y constancias)",
        destino=_DEST_CARGAR,
        que_necesitas="Informe de evaluación, acta de cierre o constancia de publicidad con el número de oferentes.",
        pasos=(
            "Confirma en el SECOP II cuántas ofertas fueron presentadas y evaluadas.",
            "Carga el informe de evaluación completo y la exportación del proceso si aún no están en el expediente.",
            "Si solo hubo un oferente válido, deja constancia motivada de la pluralidad garantizada.",
        ),
        como_verificar="Reanaliza el expediente y comprueba que LG-03 pase a resuelto o justificado.",
        acciones_secundarias=(_DEST_SECOP,),
        enlaces_oficiales=(_ENLACE_SECOP,),
    ),
    "LG-04": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos y 4. Informe · Aspectos generales",
        destino=_DEST_FECHAS,
        que_necesitas="Cronograma oficial del proceso, invitación pública y exportación del SECOP II.",
        pasos=(
            "Compara las fechas de estudios previos, invitación, cierre y adjudicación citadas en la evidencia.",
            "Si hay una fecha mal transcrita en el informe, corrígela en Aspectos generales.",
            "Si el documento cargado corresponde a una versión preliminar, carga la versión definitiva firmada.",
        ),
        como_verificar="Guarda el informe y reanaliza para confirmar que el orden cronológico sea coherente.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "LG-05": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (CDP y RP vigentes)",
        destino=_DEST_CARGAR,
        que_necesitas="Certificado de Disponibilidad Presupuestal (CDP) y Registro Presupuestal (RP) expedidos antes del inicio.",
        pasos=(
            "Revisa la evidencia para confirmar si falta el CDP, falta el RP o el valor no alcanza.",
            "Solicita el PDF oficial al Grupo de Recursos Financieros o descárgalo de SECOP II.",
            "Carga el archivo en 1. Cargar y verifica que se clasifique como CDP o Registro presupuestal.",
        ),
        como_verificar="Reanaliza el expediente y confirma que el respaldo presupuestal cubra el valor adjudicado.",
        acciones_secundarias=(_DEST_VALOR, _DEST_AUTORIZACION),
    ),
    "LG-06": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Garantías (y 1. Cargar si falta la póliza)",
        destino=_DEST_GARANTIAS,
        que_necesitas="Carátula de la póliza expedida por la aseguradora y constancia de aprobación en SECOP II.",
        pasos=(
            "Abre Garantías y compara cada amparo exigido (porcentaje, valor asegurado y vigencia).",
            "Si la póliza no está cargada o cambió por modificación, súbela en 1. Cargar.",
            "Usa «Releer carátula» o corrige a mano número de póliza, aseguradora y vigencias.",
            "Verifica en el portal de la aseguradora o en SECOP II que la garantía esté aprobada.",
        ),
        como_verificar="Guarda el informe y verifica que todos los amparos queden completos y vigentes.",
        acciones_secundarias=(_DEST_CARGAR, _DEST_SECOP),
        enlaces_oficiales=(_ENLACE_SECOP,),
    ),
    "LG-07": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="4. Informe · Seguridad social y 6. Pago",
        destino=_DEST_SEGURIDAD,
        que_necesitas="Factura electrónica, planilla PILA pagada, recibo a satisfacción y los 4 antecedentes más REDAM.",
        pasos=(
            "Identifica en la evidencia qué soporte de pago falta o está vencido.",
            "Sube el archivo faltante en 1. Cargar o desde 7. Autorización de pago.",
            "Registra el periodo de la planilla PILA y las fechas de consulta de antecedentes en Seguridad social.",
        ),
        como_verificar="Guarda el informe y comprueba que el semáforo de Autorización de pago deje de bloquear.",
        acciones_secundarias=(_DEST_PAGO, _DEST_AUTORIZACION, _DEST_CARGAR),
    ),
    "LG-08": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="Portales oficiales de antecedentes y 4. Informe · Seguridad social",
        destino=_DEST_SEGURIDAD,
        que_necesitas="Número de cédula o NIT del contratista y del representante legal para consulta manual.",
        pasos=(
            "Consulta los portales oficiales: Procuraduría (SIRI), Contraloría (SIBOR), Policía Nacional (antecedentes y RNMC) y REDAM.",
            "Descarga cada certificado en PDF con fecha vigente (menor a 30 días).",
            "Carga los PDF en 1. Cargar y registra la fecha de verificación en Seguridad social.",
            "Marca este hallazgo como «Atendido» una vez confirmes que no hay inhabilidades.",
        ),
        como_verificar="Los certificados quedan cargados y la fecha de verificación se refleja en Seguridad social.",
        acciones_secundarias=(_DEST_CARGAR, _DEST_AUTORIZACION),
        enlaces_oficiales=(_ENLACE_PROCURADURIA, _ENLACE_CONTRALORIA, _ENLACE_POLICIA, _ENLACE_REDAM),
    ),
    "LG-09": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos y 6. Pago",
        destino=_DEST_CARGAR,
        que_necesitas="Archivo XML/PDF de la factura electrónica validada por la DIAN (o documento equivalente).",
        pasos=(
            "Solicita al contratista la factura electrónica original con CUFE y validación DIAN.",
            "Sube el XML o PDF original en 1. Cargar; evita subir solo pantallazos.",
            "Confirma que el valor, NIT y número de contrato coincidan en 6. Pago.",
        ),
        como_verificar="Reanaliza el expediente y valida que la factura aparezca en el avance financiero sin alerta.",
        acciones_secundarias=(_DEST_PAGO, _DEST_AUTORIZACION),
        enlaces_oficiales=(_ENLACE_DIAN,),
    ),
    "LG-10": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="Portal SECOP II y 2. Analizar · Contraste público",
        destino=_DEST_SECOP,
        que_necesitas="Identificador del contrato o proceso en SECOP II (por ejemplo, CO1.PCCNTR...).",
        pasos=(
            "Verifica en el portal SECOP II que los documentos del expediente estén publicados dentro del plazo legal.",
            "Pulsa «Contrastar análisis con SECOP II» en 2. Analizar para actualizar los datos públicos.",
            "Si el documento aún no se publica, gestiona su cargue con el área de contratación.",
        ),
        como_verificar="Al contrastar con SECOP II, la fecha de publicación y el estado aparecen confirmados.",
        acciones_secundarias=(_DEST_CARGAR,),
        enlaces_oficiales=(_ENLACE_SECOP, _ENLACE_DATOS),
    ),
    "LG-11": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Aspectos generales y trazabilidad documental",
        destino=_DEST_ASPECTOS,
        que_necesitas="Contrato firmado o carta de aceptación vigente para cotejar los datos contradictorios.",
        pasos=(
            "Lee la evidencia para identificar qué dos documentos reportan valores, fechas o nombres distintos.",
            "Abre ambos archivos en el visor documental y determina cuál es el documento definitivo.",
            "Corrige el campo en Aspectos generales o retira/reemplaza el borrador antiguo en 1. Cargar.",
        ),
        como_verificar="Guarda el informe y confirma que la contradicción desaparezca al reevaluar.",
        acciones_secundarias=(_DEST_TRAZABILIDAD, _DEST_CARGAR),
    ),
    "LG-12": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Aspectos generales (fechas contractuales)",
        destino=_DEST_FECHAS,
        que_necesitas="Contrato, acta de inicio y otrosí (si existe) con las fechas exactas.",
        pasos=(
            "Compara fecha de suscripción, fecha de inicio y fecha de terminación.",
            "Corrige el campo errado en Aspectos generales respetando el formato de fecha.",
            "Si existe prórroga o suspensión, regístrala en Sección 7 · Modificación.",
        ),
        como_verificar="Al autoguardar el informe, las fechas quedan en orden y LG-12 se cierra.",
        acciones_secundarias=(_DEST_MODIFICACION, _DEST_CARGAR),
    ),
    "LG-13": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe GCCON-F-031",
        destino=_DEST_ASPECTOS,
        que_necesitas="Datos básicos del periodo de supervisión: periodo, obligaciones, garantías y avance.",
        pasos=(
            "Revisa los campos resaltados en amarillo en Aspectos generales y aplica el periodo del informe.",
            "Completa Clasificación de la información, Garantías y Obligaciones con evidencia real.",
            "Cuando corresponda a etapa de pago, diligencia Avance financiero y Seguridad social.",
        ),
        como_verificar="A medida que diligencies las secciones del informe, LG-13 desaparece automáticamente.",
        acciones_secundarias=(_DEST_CLASIFICACION, _DEST_OBLIGACIONES, _DEST_GARANTIAS),
    ),
    "LG-14": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (Modificación contractual)",
        destino=_DEST_MODIFICACION,
        que_necesitas="Justificación técnica y jurídica de la modificación proyectada o formalizada.",
        pasos=(
            "Abre Sección 7 · Modificación y revisa el tipo de trámite y el estado (solicitud previa o formalizada).",
            "Completa el sustento jurídico, el alcance y la necesidad no prevista inicialmente.",
            "Adjunta los soportes de respaldo en la bitácora de la Sección 7.",
        ),
        como_verificar="Guarda el informe y verifica que el diagnóstico de la Sección 7 quede sin alerta alta.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "LG-15": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 y Garantías",
        destino=_DEST_MODIFICACION,
        que_necesitas="CDP de la adición (si aplica), concepto del supervisor y certificado modificatorio de pólizas.",
        pasos=(
            "Revisa en Sección 7 qué requisito previo o ajuste de garantía falta antes del otrosí.",
            "Carga el certificado modificatorio o CDP adicional en los soportes de la modificación.",
            "Actualiza las nuevas vigencias o valores asegurados en la pestaña Garantías.",
        ),
        como_verificar="Guarda el informe y confirma que tanto Sección 7 como Garantías reflejen la modificación.",
        acciones_secundarias=(_DEST_GARANTIAS, _DEST_CARGAR),
    ),
    "LG-16": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos y 4. Informe · Aspectos generales",
        destino=_DEST_CARGAR,
        que_necesitas="Contrato perfeccionado, Registro Presupuestal (RP) y aprobación de garantía previos al inicio.",
        pasos=(
            "Confirma las fechas de firma del contrato, expedición del RP y aprobación de la póliza.",
            "Sube el RP o la aprobación faltante en 1. Cargar.",
            "Si el inicio ocurrió antes de cumplir requisitos, documenta la aclaración con nota motivada.",
        ),
        como_verificar="Reanaliza el expediente y comprueba que LG-16 desaparezca o quede documentado.",
        acciones_secundarias=(_DEST_FECHAS, _DEST_GARANTIAS),
    ),
    "LG-17": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Cierre y constancia",
        destino=_DEST_CIERRE,
        que_necesitas="Acta de recibo final, balance financiero con saldos a liberar y proyecto de acta de liquidación.",
        pasos=(
            "Verifica la fecha de terminación y el estado de los pagos pendientes del contrato.",
            "Si el contrato ya venció, diligencia el cierre y la constancia final en el informe.",
            "Carga el acta de liquidación o deja trazabilidad de la liberación de saldos del RP.",
        ),
        como_verificar="Confirma que el cierre y el acta de liquidación queden registrados sin alertas vencidas.",
        acciones_secundarias=(_DEST_CARGAR, _DEST_FECHAS),
    ),
    "LG-18": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="4. Informe · Obligaciones y requerimiento formal al contratista",
        destino=_DEST_OBLIGACIONES,
        que_necesitas="Evidencia del retardo o incumplimiento y copia del requerimiento escrito previo.",
        pasos=(
            "Documenta en Obligaciones el hecho concreto, la fecha pactada y el soporte faltante.",
            "Requiere formalmente por escrito al contratista y conserva la constancia de envío.",
            "Si persiste el incumplimiento, remite informe al ordenador del gasto para trámite del artículo 86.",
        ),
        como_verificar="Adjunta el requerimiento en 1. Cargar o deja constancia motivada en el hallazgo.",
        acciones_secundarias=(_DEST_CARGAR, _DEST_CIERRE),
    ),
    "LG-19": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (Modificación contractual)",
        destino=_DEST_MODIFICACION,
        que_necesitas="CDP de la vigencia actual o autorización de vigencias futuras si el plazo cruza de año.",
        pasos=(
            "Revisa si la fecha final del contrato o de la prórroga supera el 31 de diciembre.",
            "Carga el soporte presupuestal correspondiente o ajusta el plazo proyectado en Sección 7.",
            "Si aplica reserva presupuestal o vigencia futura aprobada, registra la justificación.",
        ),
        como_verificar="Guarda el informe y verifica el cambio en el diagnóstico de anualidad presupuestal.",
        acciones_secundarias=(_DEST_FECHAS, _DEST_CARGAR),
    ),
    "LG-20": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Clasificación de la información y obligaciones SST",
        destino=_DEST_CLASIFICACION,
        que_necesitas="Clasificación Ley 1712 de 2014, matriz de riesgos y soportes SST del periodo.",
        pasos=(
            "Selecciona la clasificación de la información que corresponda en el bloque Clasificación.",
            "Verifica que la matriz de riesgos y los soportes SST estén cargados en el expediente.",
            "Actualiza las observaciones de vigilancia SST en Obligaciones si aplica.",
        ),
        como_verificar="Guarda el informe y comprueba que no queden campos de transparencia o SST sin marcar.",
        acciones_secundarias=(_DEST_OBLIGACIONES, _DEST_CARGAR),
    ),
    "LG-21": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (soportes de la modalidad)",
        destino=_DEST_CARGAR,
        que_necesitas="Certificados y requisitos especiales propios de la modalidad de contratación.",
        pasos=(
            "Revisa en la evidencia qué control especial falta (por ejemplo, PAA, inexistencia de personal o idoneidad).",
            "Consigue el documento oficial con el área estructuradora o en el SECOP II.",
            "Sube el archivo en 1. Cargar y verifica que quede bien clasificado.",
        ),
        como_verificar="Reanaliza el expediente y confirma que LG-21 ya no se active.",
        acciones_secundarias=(_DEST_ASPECTOS, _DEST_CHECKLIST),
    ),
    "LG-22": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Cierre y trazabilidad documental",
        destino=_DEST_CIERRE,
        que_necesitas="Certificación bancaria vigente, tratamiento de datos (Ley 1581) y expediente completo para archivo.",
        pasos=(
            "Verifica que los datos personales en el informe sean los estrictamente necesarios y estén clasificados.",
            "Confirma que la certificación bancaria y el destino de giro coincidan con el contratista.",
            "Asegura el cierre archivístico con todos los soportes cargados en el expediente.",
        ),
        como_verificar="Revisa que Clasificación, Cierre y 7. Autorización de pago coincidan sin inconsistencias.",
        acciones_secundarias=(_DEST_CLASIFICACION, _DEST_AUTORIZACION, _DEST_TRAZABILIDAD),
    ),
}
