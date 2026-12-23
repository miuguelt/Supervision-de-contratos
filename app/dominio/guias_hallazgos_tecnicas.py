"""Guías de corrección para reglas de ingeniería (`IN`), precios (`PR`) y financieras (`FI`)."""

from __future__ import annotations

from app.dominio.guias_hallazgos import (
    DestinoHallazgo,
    EnlaceOficial,
    GuiaCorreccionHallazgo,
    TipoCorreccion,
)

_DEST_CARGAR = DestinoHallazgo("Cargar soporte en 1. Cargar", "vista-cargar", selector="#boton-agregar-documentos")
_DEST_SECOP = DestinoHallazgo("Contrastar en 2. Analizar (SECOP II)", "vista-analizar", selector="#boton-contrastar-secop")
_DEST_PLAN = DestinoHallazgo("Ver plan de acción", "vista-analizar", selector="#plan-accion")
_DEST_ASPECTOS = DestinoHallazgo("Ir a Aspectos generales", "vista-informe", bloque="bloque-aspectos", selector="#campos-generales")
_DEST_PLAZO = DestinoHallazgo("Revisar plazo en Aspectos generales", "vista-informe", bloque="bloque-aspectos", selector='[data-clave="plazo_inicial"] input')
_DEST_GARANTIAS = DestinoHallazgo("Ir a Garantías", "vista-informe", bloque="bloque-garantias", selector="#garantias")
_DEST_OBLIGACIONES = DestinoHallazgo("Ir a Obligaciones y ejecución", "vista-informe", bloque="bloque-ejecucion", selector="#obligaciones")
_DEST_AVANCE = DestinoHallazgo("Ir a Avance financiero", "vista-informe", bloque="bloque-avance", selector="#avance")
_DEST_SEGURIDAD = DestinoHallazgo("Ir a Seguridad social", "vista-informe", bloque="bloque-seguridad", selector="#seguridad")
_DEST_MODIFICACION = DestinoHallazgo("Ir a Sección 7 · Modificación", "vista-informe", bloque="bloque-modificacion", selector="#modificacion")
_DEST_ENTREGA = DestinoHallazgo("Ir a 5. Entrega de bienes", "vista-entrega")
_DEST_PAGO = DestinoHallazgo("Ir a 6. Pago", "vista-pago")

_ENLACE_DATOS = EnlaceOficial("Datos abiertos SECOP II", "https://www.datos.gov.co")
_ENLACE_SECOP = EnlaceOficial("SECOP II (Colombia Compra Eficiente)", "https://www.colombiacompra.gov.co/secop-ii")
_ENLACE_UNSPSC = EnlaceOficial("Clasificador de bienes UNSPSC", "https://www.colombiacompra.gov.co/clasificador-de-bienes-y-servicios")

GUIAS_INGENIERIA: dict[str, GuiaCorreccionHallazgo] = {
    "IN-01": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (estudios previos / ficha técnica)",
        destino=_DEST_CARGAR,
        que_necesitas="Ficha técnica o anexo de especificaciones con criterios medibles y verificables.",
        pasos=(
            "Revisa en la evidencia el ítem cuya especificación usa términos vagos o no verificables.",
            "Ajusta o solicita la aclaración técnica en el documento de estudios previos o anexo.",
            "Si ya se ejecuta el contrato, verifica la entrega con criterios objetivos en 5. Entrega.",
        ),
        como_verificar="Reanaliza el documento corregido o documenta la justificación técnica en el hallazgo.",
        acciones_secundarias=(_DEST_ENTREGA,),
    ),
    "IN-02": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="Estudios previos y 1. Cargar documentos",
        destino=_DEST_CARGAR,
        que_necesitas="Especificación técnica neutra o justificación de marca equivalente según la Ley 80.",
        pasos=(
            "Identifica la marca, sello o referencia comercial señalada en la evidencia.",
            "Solicita al área estructuradora reemplazarla por parámetros técnicos o agregar «o equivalente».",
            "Carga la versión ajustada o deja la justificación técnica firmada en este hallazgo.",
        ),
        como_verificar="Al reanalizar la ficha técnica sin marcas restrictivas, IN-02 deja de activarse.",
        acciones_secundarias=(_DEST_ASPECTOS,),
    ),
    "IN-03": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (estudio de mercado / anexo de ítems)",
        destino=_DEST_CARGAR,
        que_necesitas="Tabla de ítems con unidades de medida estándar y consistentes.",
        pasos=(
            "Ubica en la evidencia la fila con unidad ambigua o distinta entre cotizaciones.",
            "Unifica la unidad (unidad, metro, kilogramo, paquete con contenido exacto) en el Excel o PDF.",
            "Vuelve a cargar el archivo corregido en 1. Cargar.",
        ),
        como_verificar="Reanaliza el expediente y valida que IN-03 desaparezca para ese ítem.",
        acciones_secundarias=(_DEST_ENTREGA,),
    ),
    "IN-04": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (especificaciones técnicas)",
        destino=_DEST_CARGAR,
        que_necesitas="Dimensiones, capacidad, gramaje o cantidad medible para cada ítem.",
        pasos=(
            "Revisa el ítem señalado que carece de magnitud verificable.",
            "Completa las medidas o tolerancias técnicas en la ficha o estudio de mercado.",
            "Si ya existe entrega, registra la medición real en 5. Entrega.",
        ),
        como_verificar="Reanaliza el expediente actualizado y comprueba que la magnitud quede reconocida.",
        acciones_secundarias=(_DEST_ENTREGA,),
    ),
    "IN-05": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="Estudios previos y consulta oficial del código UNSPSC",
        destino=_DEST_CARGAR,
        que_necesitas="Código UNSPSC a 8 dígitos acorde al bien o servicio contratado.",
        pasos=(
            "Consulta el clasificador oficial UNSPSC para confirmar la clase y producto exactos.",
            "Corrige el código en el estudio previo o en la invitación pública si presenta error.",
            "Carga la versión vigente o deja constancia del código válido en este hallazgo.",
        ),
        como_verificar="Al reanalizar con el código correcto, IN-05 desaparece.",
        enlaces_oficiales=(_ENLACE_UNSPSC,),
    ),
    "IN-06": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Obligaciones y ejecución",
        destino=_DEST_OBLIGACIONES,
        que_necesitas="Actividad realizada en el periodo y soporte verificable por cada obligación.",
        pasos=(
            "Abre Obligaciones y filtra las filas que aún están vacías o en amarillo.",
            "Describe la actividad ejecutada y referencia el archivo o página que la respalda.",
            "Usa «Marcar eventuales sin novedad» solo en las obligaciones que no aplicaron en el periodo.",
        ),
        como_verificar="Al guardar el informe, las obligaciones quedan con actividad y evidencia y IN-06 se cierra.",
        acciones_secundarias=(_DEST_ENTREGA, _DEST_CARGAR),
    ),
    "IN-07": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Obligaciones y ejecución",
        destino=_DEST_OBLIGACIONES,
        que_necesitas="Clausulado de estudios previos o contrato con la lista completa de obligaciones.",
        pasos=(
            "Compara la obligación citada en la evidencia con las filas registradas en el informe.",
            "Incluye la obligación faltante o verifica si fue marcada como excluida por error.",
            "Asocia su actividad y evidencia para mantener trazabilidad completa.",
        ),
        como_verificar="Guarda el informe y comprueba que el conteo de obligaciones incluidas coincida.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "IN-08": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Aspectos generales (plazo inicial)",
        destino=_DEST_PLAZO,
        que_necesitas="Cronograma de entrega y justificación técnica del plazo frente al volumen del objeto.",
        pasos=(
            "Verifica el plazo inicial en Aspectos generales y compáralo con la cantidad de bienes o actividades.",
            "Si el plazo requiere ajuste antes de contratar, corrígelo en los estudios previos.",
            "Si el contrato ya está en ejecución y necesita más tiempo, evalúa una prórroga en Sección 7.",
        ),
        como_verificar="Confirma el plazo definitivo o deja una nota técnica motivada en este hallazgo.",
        acciones_secundarias=(_DEST_MODIFICACION,),
    ),
    "IN-09": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Obligaciones (SST y ambiente)",
        destino=_DEST_OBLIGACIONES,
        que_necesitas="Evidencia de cumplimiento en seguridad, salud en el trabajo y manejo ambiental.",
        pasos=(
            "Ubica las filas de SST y ambiente dentro de la pestaña Obligaciones.",
            "Describe la verificación realizada y carga el soporte correspondiente en 1. Cargar.",
            "Si el objeto no genera impacto ambiental o riesgo SST, deja constancia explicativa.",
        ),
        como_verificar="Guarda el informe y verifica que las obligaciones SST y ambiente dejen de figurar pendientes.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "IN-10": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (ítems de la modificación)",
        destino=_DEST_MODIFICACION,
        que_necesitas="Lista de ítems a adicionar, compensar o reducir con sus unidades y valores.",
        pasos=(
            "Abre Sección 7 · Modificación y revisa la tabla de ítems importados.",
            "Corrige descripciones, unidades o cantidades que no coincidan con el contrato original.",
            "Vuelve a aplicar la modificación para recalcular el diagnóstico técnico.",
        ),
        como_verificar="Guarda el informe y confirma que los ítems de la Sección 7 sean coherentes.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "IN-11": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (plazo frente a la adición)",
        destino=_DEST_MODIFICACION,
        que_necesitas="Cronograma de entrega de los ítems adicionados.",
        pasos=(
            "Compara los días restantes de ejecución con el volumen de la adición solicitada.",
            "Si no alcanza el tiempo, cambia el trámite a «Adición y prórroga» en Sección 7.",
            "Sustenta por escrito la viabilidad del plazo con el área técnica.",
        ),
        como_verificar="Guarda el informe y comprueba que el diagnóstico de plazo de la Sección 7 no alerte.",
        acciones_secundarias=(_DEST_PLAZO,),
    ),
}

GUIAS_PRECIOS: dict[str, GuiaCorreccionHallazgo] = {
    "PR-01": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (estudio de mercado y cotizaciones)",
        destino=_DEST_CARGAR,
        que_necesitas="Cotización o tabla del estudio de mercado donde sea claro el valor unitario y total.",
        pasos=(
            "Abre el documento citado en la evidencia y verifica si la columna leída es unitaria o total.",
            "Si hay confusión de formato, carga un anexo aclaratorio en Excel o PDF legible.",
            "Si el valor real es correcto, deja constancia en la nota de justificación del hallazgo.",
        ),
        como_verificar="Reanaliza el expediente y valida que el cálculo por ítem coincida con la cotización.",
    ),
    "PR-02": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (cotizaciones del estudio de mercado)",
        destino=_DEST_CARGAR,
        que_necesitas="Confirmación de que todas las cotizaciones describen el mismo bien, unidad e IVA.",
        pasos=(
            "Compara las cotizaciones del ítem señalado para detectar diferencias de presentación o marca.",
            "Solicita aclaración o una nueva cotización comparable a los proveedores.",
            "Carga los soportes actualizados en 1. Cargar y reanaliza el estudio.",
        ),
        como_verificar="La dispersión baja al rango aceptable o queda justificada en el estudio de mercado.",
    ),
    "PR-03": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (cotización atípica)",
        destino=_DEST_CARGAR,
        que_necesitas="Verificación escrita de la cotización que se aleja de la mediana del mercado.",
        pasos=(
            "Revisa la cotización extrema citada en la evidencia (posible error de unidad, IVA o cero de más).",
            "Si fue un error del proveedor, solicita corrección o exclúyela justificadamente en el estudio.",
            "Registra la explicación en la nota del hallazgo si la diferencia obedece a especificaciones.",
        ),
        como_verificar="Reanaliza el expediente con el estudio depurado y confirma el cierre de PR-03.",
    ),
    "PR-04": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (hoja de cálculo del estudio de mercado)",
        destino=_DEST_CARGAR,
        que_necesitas="Estudio de mercado recalculado con fórmulas auditadas.",
        pasos=(
            "Abre el estudio de mercado citado y recalcula a mano el promedio del ítem.",
            "Corrige la fórmula o el valor digitado en el archivo fuente.",
            "Sube la versión corregida en 1. Cargar para regenerar el contraste.",
        ),
        como_verificar="Al reanalizar, el promedio declarado coincide con el promedio real y PR-04 desaparece.",
    ),
    "PR-05": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="2. Analizar · Plan de acción y soporte de adjudicación",
        destino=_DEST_PLAN,
        que_necesitas="Justificación económica escrita o verificación de IVA/transporte incluido en el precio adjudicado.",
        pasos=(
            "Compara el ítem adjudicado frente al valor estimado en el estudio de mercado.",
            "Comprueba si el sobrecosto aparente proviene de IVA, flete o cambio de unidad.",
            "Si existe sobrecosto real, solicita aclaración al comité evaluador antes de continuar.",
        ),
        como_verificar="Documenta la aclaración con nota motivada o carga la corrección económica.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "PR-06": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos y 4. Informe · Aspectos generales",
        destino=_DEST_AVANCE,
        que_necesitas="Tabla consolidada del estudio de mercado, presupuesto oficial y valor adjudicado.",
        pasos=(
            "Suma los subtotales e impuestos del estudio de mercado y compáralos con el CDP y el contrato.",
            "Identifica si falta algún ítem, redondeo o valor de IVA en el documento base.",
            "Carga la versión corregida o documenta la diferencia exacta en la nota del hallazgo.",
        ),
        como_verificar="Reanaliza el expediente y valida el cuadre entre estudio, presupuesto y adjudicación.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
    "PR-07": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (cotizaciones actualizadas)",
        destino=_DEST_CARGAR,
        que_necesitas="Cotizaciones con fecha reciente (menor a 6 meses) o justificación de vigencia.",
        pasos=(
            "Revisa la fecha de emisión de la cotización señalada en la evidencia.",
            "Solicita actualización de precios si superó los 6 meses antes de contratar.",
            "Carga la cotización actualizada en 1. Cargar.",
        ),
        como_verificar="Reanaliza y confirma que todas las cotizaciones estén vigentes.",
    ),
    "PR-08": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="2. Analizar · Contraste con fuentes externas",
        destino=_DEST_SECOP,
        que_necesitas="Soporte de consulta de precios de referencia o aclaración de comparabilidad.",
        pasos=(
            "Compara el valor reportado contra el proceso de referencia citado en la evidencia.",
            "Verifica si la diferencia se explica por cantidad, región, vigencia o especificación técnica.",
            "Deja la conclusión registrada en la nota del hallazgo o solicita ajuste en el estudio.",
        ),
        como_verificar="Pulsa «Contrastar análisis con SECOP II» y confirma la trazabilidad de la referencia.",
        enlaces_oficiales=(_ENLACE_DATOS,),
    ),
    "PR-09": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.SUBIR_SOPORTE,
        donde="1. Cargar documentos (mínimo 3 cotizaciones por ítem)",
        destino=_DEST_CARGAR,
        que_necesitas="Al menos tres cotizaciones comparables o constancia de las invitaciones sin respuesta.",
        pasos=(
            "Identifica en la evidencia los ítems con menos de tres cotizaciones.",
            "Carga las cotizaciones adicionales o el soporte de solicitudes enviadas a proveedores.",
            "Si el mercado tiene pocos oferentes, justifica el hecho con nota motivada.",
        ),
        como_verificar="Al reanalizar, cada ítem cuenta con mínimo tres cotizaciones o con justificación.",
    ),
    "PR-10": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="2. Analizar · Fuentes públicas externas",
        destino=_DEST_SECOP,
        que_necesitas="Conexión activa a datos.gov.co o verificación manual en el portal SECOP II.",
        pasos=(
            "Pulsa «Contrastar análisis con SECOP II» para reintentar la consulta pública.",
            "Si la fuente sigue sin responder o está rezagada, consulta manualmente en datos.gov.co o SECOP II.",
            "Registra la evidencia de tu consulta manual y marca este hallazgo como atendido.",
        ),
        como_verificar="El aviso de fuentes confirma la respuesta o queda registrada tu comprobación manual.",
        enlaces_oficiales=(_ENLACE_DATOS, _ENLACE_SECOP),
    ),
    "PR-11": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.TRAMITE_EXTERNO,
        donde="2. Analizar · Datos abiertos SECOP II",
        destino=_DEST_SECOP,
        que_necesitas="Comparación frente a procesos similares del mismo objeto y región.",
        pasos=(
            "Revisa la desviación del presupuesto frente a los procesos comparables listados.",
            "Verifica si difieren los alcances, plazos o cantidades antes de concluir sobreprecio.",
            "Documenta la conclusión técnica en el estudio de sector o en la nota del hallazgo.",
        ),
        como_verificar="Comprueba que el análisis quede respaldado con fuente pública y nota motivada.",
        enlaces_oficiales=(_ENLACE_DATOS,),
    ),
    "PR-12": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (precios unitarios de la modificación)",
        destino=_DEST_MODIFICACION,
        que_necesitas="Tabla de precios unitarios pactados en el contrato original y en la solicitud de adición.",
        pasos=(
            "Abre Sección 7 · Modificación y ubica los ítems cuyo precio unitario varió.",
            "Corrige el valor unitario para mantener exactamente el precio del contrato original.",
            "Si se requiere un ítem nuevo o reajuste legal, susténtalo con estudio de mercado adicional.",
        ),
        como_verificar="Guarda el informe y comprueba que el diagnóstico de precios unitarios de Sección 7 quede limpio.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
}

GUIAS_FINANCIERAS: dict[str, GuiaCorreccionHallazgo] = {
    "FI-01": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Avance financiero",
        destino=_DEST_AVANCE,
        que_necesitas="Facturas del periodo, valores ejecutados y porcentaje acumulado recalculado.",
        pasos=(
            "Abre Avance financiero y compara los valores de cada factura con los subtotales del cuadro.",
            "Corrige errores de digitación o vuelve a calcular la suma acumulada y el saldo.",
            "Verifica que el mismo valor coincida con 6. Pago.",
        ),
        como_verificar="Al autoguardar el informe, el recálculo financiero coincide y FI-01 desaparece.",
        acciones_secundarias=(_DEST_PAGO,),
    ),
    "FI-02": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Avance financiero",
        destino=_DEST_AVANCE,
        que_necesitas="Facturas, valor actual del contrato y otrosí de adición (si aplica).",
        pasos=(
            "Revisa la suma ejecutada frente al valor actual registrado en Aspectos generales.",
            "Si existe una adición aprobada, regístrala en Sección 7 y actualiza el valor actual.",
            "Si no hay adición, detén el trámite de pago y corrige la factura con el contratista.",
        ),
        como_verificar="Guarda el informe y verifica que el saldo del contrato vuelva a ser mayor o igual a cero.",
        acciones_secundarias=(_DEST_MODIFICACION, _DEST_PAGO),
    ),
    "FI-03": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Avance financiero y fechas contractuales",
        destino=_DEST_AVANCE,
        que_necesitas="Factura electrónica con fecha de emisión y constancia de entrega dentro del plazo.",
        pasos=(
            "Compara la fecha de la factura señalada con la fecha de terminación del contrato.",
            "Si hubo prórroga o suspensión, regístrala en Sección 7 para actualizar el plazo vigente.",
            "Si la entrega fue extemporánea, documenta el hecho y evalúa las acciones del artículo 86.",
        ),
        como_verificar="Guarda el informe y comprueba que FI-03 se cierre o quede sustentado con nota.",
        acciones_secundarias=(_DEST_MODIFICACION, _DEST_SEGURIDAD),
    ),
    "FI-04": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 y Aspectos generales",
        destino=_DEST_MODIFICACION,
        que_necesitas="Valor inicial, monto de cada adición formalizada y valor actual total.",
        pasos=(
            "Abre Sección 7 · Modificación y comprueba si la adición está en solicitud previa o formalizada.",
            "Verifica que valor actual = valor inicial + suma de adiciones formalizadas.",
            "Aplica el cambio en Sección 7 para actualizar los campos de Aspectos generales sin discrepancias.",
        ),
        como_verificar="Guarda el informe y verifica que valor inicial + adiciones = valor actual.",
        acciones_secundarias=(_DEST_AVANCE,),
    ),
    "FI-05": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Avance financiero",
        destino=_DEST_AVANCE,
        que_necesitas="Extracto de pagos, facturas cargadas y valor actual del contrato.",
        pasos=(
            "Revisa si alguna factura quedó digitada dos veces o con un cero adicional en Avance financiero.",
            "Compara el total pagado con el valor actual y el saldo por ejecutar.",
            "Corrige la fila errada o tramita la adición correspondiente antes de autorizar pagos.",
        ),
        como_verificar="Al guardar el informe, el saldo deja de ser negativo y FI-05 se cierra.",
        acciones_secundarias=(_DEST_PAGO,),
    ),
    "FI-06": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Garantías y Sección 7",
        destino=_DEST_GARANTIAS,
        que_necesitas="Anexo modificatorio de la póliza que amplíe la vigencia acorde a la prórroga.",
        pasos=(
            "Revisa la nueva fecha de terminación registrada en la prórroga.",
            "Solicita a la aseguradora (vía contratista) el anexo modificatorio de ampliación de vigencia.",
            "Carga el anexo en 1. Cargar y actualiza las fechas en Garantías.",
        ),
        como_verificar="Guarda el informe y verifica que la vigencia de la póliza cubra la prórroga.",
        acciones_secundarias=(_DEST_MODIFICACION, _DEST_CARGAR),
    ),
    "FI-07": GuiaCorreccionHallazgo(
        tipo=TipoCorreccion.EN_APP,
        donde="4. Informe · Sección 7 (tope del 50 % y CDP)",
        destino=_DEST_MODIFICACION,
        que_necesitas="Cálculo del porcentaje acumulado de adiciones y CDP con saldo suficiente.",
        pasos=(
            "Abre Sección 7 · Modificación y revisa el porcentaje acumulado frente al tope legal del 50 %.",
            "Si supera el 50 %, ajusta los ítems o cantidades a adicionar para respetar la Ley 80.",
            "Confirma que el CDP cargado tenga saldo suficiente y coincida con la fuente presupuestal.",
        ),
        como_verificar="Guarda el informe y comprueba que el diagnóstico de Sección 7 respete el tope del 50 %.",
        acciones_secundarias=(_DEST_CARGAR,),
    ),
}
