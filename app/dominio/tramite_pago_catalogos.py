"""Catálogos oficiales y guías inmersas para el trámite de pagos CGAO 2026.

Los valores provienen directamente de las hojas de datos de ``GIL-F-010`` (v08),
``GRF-F-087`` (v03), ``GRF-F-089`` (v04) y los dos instructivos institucionales de 2026.
"""

from __future__ import annotations

from dataclasses import dataclass

# --------------------------------------------------------------------------------------
# Valores institucionales predeterminados del CGAO 2026 (siempre editables)
# --------------------------------------------------------------------------------------

DATOS_CGAO_PREDETERMINADOS: dict[str, str] = {
    "codigo_regional": "68",
    "nombre_regional": "SANTANDER",
    "codigo_centro": "954610",
    "nombre_centro": "Centro De Gestion Agroempresarial Del Oriente-Santander",
    "clave_pci_grf087": "SANTANDER Centro De Gestion Agroempresarial Del Oriente-Santander",
    "pci": "36-02-00-068-954610",
    "nit_sena": "899999034-1",
    "direccion_sena": "Calle 57 N° 8 - 69, Bogotá D.C.",
    "correo_siif": "siifnacion.facturaelectronica@minhacienda.gov.co",
    "url_siif": "https://validador.siifnacion.gov.co/auth/login",
    "ordenador_gasto": "Javier González Franco",
    "cargo_ordenador": "Subdirector de Centro (E)",
    "para_obligacion": "Grupo de Recursos Financieros",
    "correo_almacen": "lreyeso@sena.edu.co",
    "responsable_almacen": "Luis Javier Reyes",
}

# Catálogo exacto de la hoja DATOS!B39:B49 del formato GIL-F-010 v08.
TIPOS_ADQUISICION_GIL010: tuple[str, ...] = (
    "ARRENDAMIETO",
    "COMODATO",
    "CONTRATO",
    "CONVENIO",
    "DONACIÓN",
    "ORDEN DE COMPRA",
    "OTRO",
    "PEDIDO",
    "PRODUCCION DE CENTROS",
    "REPOSICIÓN",
    "TRANSFERENCIA",
)

# Catálogo exacto de la hoja DATOS!B52:B53 del formato GIL-F-010 v08.
TIPOS_ENTREGA_GIL010: tuple[str, ...] = (
    "SUMINISTRO",
    "UNICA ENTREGA",
)

# Catálogo exacto de la hoja LISTADO PCI's!J2:K5 del formato GRF-F-087 v03.
TIPOS_MOVIMIENTO_GRF087: dict[int, str] = {
    102: "Nota de entrada elementos de consumo",
    202: "Nota de entrada elementos devolutivos",
    204: "Nota de entrada bienes en administración",
    208: "Nota de entrada elementos reintegrados",
}

MESES_ABREVIADOS: tuple[str, ...] = (
    "ENE",
    "FEB",
    "MAR",
    "ABR",
    "MAY",
    "JUN",
    "JUL",
    "AGO",
    "SEP",
    "OCT",
    "NOV",
    "DIC",
)

# --------------------------------------------------------------------------------------
# Guías estructuradas de los instructivos 2026
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PasoGuiaSiif:
    """Paso del instructivo de registro como supervisor en SIIF Nación."""

    numero: int
    titulo: str
    resumen: str
    detalles: tuple[str, ...]


@dataclass(frozen=True)
class GuiaHitoPago:
    """Ayuda contextual inmersa para cada uno de los seis hitos del trámite de pago."""

    codigo: str
    numero: int
    titulo: str
    objetivo: str
    acciones: tuple[str, ...]
    errores_frecuentes: tuple[str, ...]
    que_hacer_si_rechaza: str
    referencia_formato: str = ""
    rol_proveedor: tuple[str, ...] = ()
    rol_supervisor: tuple[str, ...] = ()
    ruta_plataforma: str = ""
    nota_plan_b: str = ""


GUIA_REGISTRO_SIIF: tuple[PasoGuiaSiif, ...] = (
    PasoGuiaSiif(
        numero=1,
        titulo="Registrarse en el Validador SIIF Nación",
        resumen="Cree su cuenta con correo institucional antes de aprobar la primera factura.",
        detalles=(
            "Ingrese a https://validador.siifnacion.gov.co/auth/login y pulse Registrarse.",
            "Diligencie tipo y número de documento, nombres, apellidos y correo institucional.",
            "Instale Microsoft Authenticator en su celular para el segundo factor.",
        ),
    ),
    PasoGuiaSiif(
        numero=2,
        titulo="Cambiar contraseña y vincular Authenticator",
        resumen="Use la contraseña inicial enviada al correo y escanee el código QR.",
        detalles=(
            "Entre por «Usuario externo» con su correo y la clave temporal recibida.",
            "Defina una nueva contraseña que cumpla todos los requisitos de seguridad.",
            "Abra Microsoft Authenticator, escanee el código QR y pulse Continuar.",
        ),
    ),
    PasoGuiaSiif(
        numero=3,
        titulo="Ingresar y elegir la posición del CGAO",
        resumen="En cada ingreso necesitará su código dinámico de Microsoft Authenticator.",
        detalles=(
            "Ingrese nuevamente por «Usuarios externos» con su correo y clave nueva.",
            "Digite el código temporal generado por Microsoft Authenticator.",
            "Seleccione la posición 36-02-00-068-954610 y pulse Aceptar.",
        ),
    ),
)

GUIAS_HITOS_PAGO: tuple[GuiaHitoPago, ...] = (
    GuiaHitoPago(
        codigo="facturacion_proveedor",
        numero=1,
        titulo="Prefactura y facturación electrónica",
        objetivo="Revisar la prefactura antes de emitir y asegurar los datos exigidos por SIIF Nación.",
        acciones=(
            "Solicite la prefactura para revisión antes de la emisión oficial.",
            "Confirme NIT 899999034-1, dirección Calle 57 N° 8 - 69, Bogotá D.C.",
            "Exija en Notas u observaciones la cadena #$PCI;Contrato;correo_supervisor#$.",
            "Verifique el correo adquiriente siifnacion.facturaelectronica@minhacienda.gov.co.",
        ),
        errores_frecuentes=(
            "Omitir la cadena entre #$ y #$ en el campo de observaciones de la factura.",
            "Enviar un correo con texto en el cuerpo cuando se radica manualmente el ZIP.",
        ),
        que_hacer_si_rechaza=(
            "Si la factura electrónica quedó mal emitida, solicite nota crédito o nota débito "
            "al proveedor antes de aprobarla en SIIF Nación."
        ),
        rol_proveedor=(
            "Enviar la prefactura (PDF) para tu revisión antes de emitir la factura electrónica.",
            "Elaborar la factura mediante operador tecnológico autorizado con NIT 899999034-1 y dirección Calle 57 N° 8 - 69, Bogotá D.C.",
            "Escribir tu correo institucional en «Datos del Emisor → correo» y siifnacion.facturaelectronica@minhacienda.gov.co en «Datos del Adquiriente → correo».",
            "Poner en Notas u observaciones la cadena exacta #$36-02-00-068-954610;NoContrato;correo_supervisor#$.",
            "Generar el contenedor electrónico ZIP (PDF + XML).",
        ),
        rol_supervisor=(
            "Sube y valida aquí la prefactura antes de autorizar la emisión.",
            "Verifica que la cadena #$...#$, el NIT, los precios (con o sin IVA) y las cantidades coincidan.",
            "Si está conforme, pulsa «Usar esta prefactura en el trámite» y dale luz verde al proveedor.",
            "Copia y envía el correo de instrucciones para evitar devoluciones en SIIF.",
        ),
        nota_plan_b=(
            "Si la factura oficial se expidió con error, solicita de inmediato una Nota Crédito (NC) "
            "o Nota Débito (ND) antes de aprobarla en SIIF Nación."
        ),
    ),
    GuiaHitoPago(
        codigo="validacion_siif",
        numero=2,
        titulo="Aprobar factura en SIIF Nación",
        objetivo="Aprobar o rechazar la factura antes de que venza el plazo de tres días.",
        acciones=(
            "Abra el validador SIIF con Microsoft Authenticator en la posición 36-02-00-068-954610.",
            "Siga la ruta REC-RECEPCIÓN – GESTIONAR DOCUMENTOS ELECTRÓNICOS.",
            "Amplíe la fecha de inicio de la consulta y verifique que la factura cumpla.",
            "Registre siempre en «Observación» el motivo de aprobación o rechazo.",
        ),
        errores_frecuentes=(
            "Dejar pasar tres días: la factura queda aceptada tácitamente sin revisión.",
            "No ampliar la fecha de inicio y creer que la factura no llegó al sistema.",
        ),
        que_hacer_si_rechaza=(
            "Rechace en SIIF indicando el motivo exacto y pida corrección mediante nota crédito "
            "o nota débito; si no aparece en SIIF, el proveedor debe enviar el ZIP manual."
        ),
        rol_proveedor=(
            "Cargar la factura electrónica desde su operador tecnológico.",
            "Si no te aparece en SIIF, enviar el ZIP (PDF + XML) a siifnacion.facturaelectronica@minhacienda.gov.co.",
            "En el envío manual usar el asunto 36-02-00-068-954610;NoFactura;correo_supervisor y dejar el cuerpo del correo en blanco.",
        ),
        rol_supervisor=(
            "Ingresa a validador.siifnacion.gov.co con Microsoft Authenticator (opción Usuarios externos).",
            "Escoge la posición 36-02-00-068-954610 y amplía la fecha de inicio de búsqueda.",
            "Revisa la factura y pulsa Aprobar (o Rechazar) antes de cumplir 3 días calendario.",
            "Escribe siempre una observación clara (ej.: «La factura cumple con lo solicitado»).",
        ),
        ruta_plataforma="REC-RECEPCIÓN – GESTIONAR DOCUMENTOS ELECTRÓNICOS · Posición 36-02-00-068-954610",
        nota_plan_b=(
            "Si pasan 3 días sin gestión, SIIF acepta la factura tácitamente. Si no aparece en la "
            "bandeja, pide al proveedor el envío manual del ZIP (PDF + XML) con el cuerpo vacío."
        ),
    ),
    GuiaHitoPago(
        codigo="ingreso_almacen",
        numero=3,
        titulo="Ingreso a almacén (GIL-F-010)",
        objetivo="Formalizar el recibo a satisfacción para que Almacén emita las notas de entrada.",
        acciones=(
            "Diligencie y firme el formato original GIL-F-010 con los bienes recibidos.",
            "Incluya en Observaciones los programas y números de fichas asignados.",
            "Envíe factura, GIL-F-010 firmado, contrato SECOP II y oferta económica a Almacén.",
        ),
        errores_frecuentes=(
            "Olvidar los números de fichas de formación en el campo Observaciones.",
            "No coincidir la sumatoria de actas consecutivas con el valor del contrato.",
        ),
        que_hacer_si_rechaza=(
            "Corrija las cantidades o fichas en el acta GIL-F-010 y reenvíela firmada al correo "
            "institucional de Almacén."
        ),
        referencia_formato="GIL-F-010",
        rol_proveedor=(
            "Entregar físicamente los bienes o elementos conforme a las especificaciones del contrato.",
            "Esperar las notas de entrada que emite Almacén para incluirlas en el paquete GC_ de SECOP II.",
        ),
        rol_supervisor=(
            "Completa y descarga el formato oficial GIL-F-010 (verifica cantidades y valores).",
            "En Observaciones escribe los programas y números de fichas a los que se asignan los bienes.",
            "Firma el acta y envía a lreyeso@sena.edu.co: factura, GIL-F-010 firmado, contrato SECOP II y oferta económica.",
        ),
        nota_plan_b=(
            "Si el contrato es únicamente de servicios, este paso no aplica y puedes marcarlo "
            "como «No aplica» para continuar directo al Paso 4."
        ),
    ),
    GuiaHitoPago(
        codigo="paquetes_secop",
        numero=4,
        titulo="Paquetes SECOP II y GRF-F-087",
        objetivo="Verificar que FV_, GF_ y GC_ cumplan orden, vigencias y nombres exactos.",
        acciones=(
            "Diligencie el formato Excel GRF-F-087 con las notas de entrada de almacén.",
            "Verifique el orden exacto de los documentos dentro de GF_ y GC_.",
            "Confirme vigencias: RUT ≤ 180 días, parafiscales ≤ 30 días, bancaria ≤ 30 días.",
            "Apruebe los tres archivos cargados por el proveedor en SECOP II.",
        ),
        errores_frecuentes=(
            "Cargar los PDF sueltos o con un nombre distinto al patrón oficial.",
            "Adjuntar RUT mayor a 180 días o certificación parafiscal mayor a 30 días.",
        ),
        que_hacer_si_rechaza=(
            "Rechace en SECOP II detallando el documento faltante o vencido para que el "
            "proveedor vuelva a cargar el paquete corregido."
        ),
        referencia_formato="GRF-F-087",
        rol_proveedor=(
            "Subir en SECOP II exactamente 3 PDF unificados: FV_NoFactura_Doc_RP_MES_2026.pdf, GF_Doc_RP_MES_2026.pdf y GC_Doc_RP_MES_2026.pdf.",
            "Mantener el orden oficial en GF_ (RP, RUT ≤ 180 d, seguridad social o parafiscales ≤ 30 d, contador/JCC, bancaria ≤ 30 d, recibo, GRF-F-087, factura).",
            "Avisarte cuando los 3 archivos ya estén cargados en SECOP II.",
        ),
        rol_supervisor=(
            "Diligencia y descarga el Excel GRF-F-087 con las notas de entrada de almacén.",
            "Comprueba abajo la vigencia de RUT, parafiscales y certificación bancaria.",
            "Revisa los 3 paquetes en SECOP II y apruébalos (o recházalos indicando el ajuste).",
            "Si necesitas armar un PDF unificado, usa el ensamblador opcional de cada tarjeta.",
        ),
        nota_plan_b=(
            "Si falta un soporte o está vencido, rechaza el paquete en SECOP II describiendo el "
            "documento exacto que el proveedor debe corregir y volver a subir."
        ),
    ),
    GuiaHitoPago(
        codigo="comunicacion_obligacion",
        numero=5,
        titulo="Comunicación interna (GRF-F-089)",
        objetivo="Preparar la autorización de registro presupuestal, obligación y pago.",
        acciones=(
            "Verifique valor antes de IVA, IVA, notas crédito, notas débito y total a pagar.",
            "Copie dependencia, posición del gasto, fuente, recurso y situación del RP.",
            "Registre el uso presupuestal y los datos bancarios vigentes del contratista.",
        ),
        errores_frecuentes=(
            "Omitir alguna dependencia afectada cuando el RP tiene varias líneas.",
            "No descontar una nota crédito del valor total del pago.",
        ),
        que_hacer_si_rechaza=(
            "Ajuste la tabla del RP o el uso presupuestal contra el Registro Presupuestal de "
            "Compromiso y vuelva a generar el formato GRF-F-089."
        ),
        referencia_formato="GRF-F-089",
        rol_proveedor=(
            "No realiza acciones en este paso; ya cargó los paquetes en SECOP II.",
        ),
        rol_supervisor=(
            "Confirma valor antes de IVA, IVA, notas crédito/débito y total a pagar (si aplicaste la prefactura ya vienen precargados).",
            "Verifica la Tabla No. 1 con dependencia, posición del gasto, fuente, recurso y situación CSF/SSF del RP.",
            "Revisa el uso presupuestal y los datos de cuenta bancaria, y descarga el Word GRF-F-089.",
        ),
    ),
    GuiaHitoPago(
        codigo="solicitud_subdireccion",
        numero=6,
        titulo="Enviar solicitud al Subdirector",
        objetivo="Radicar el correo formal con el asunto estándar y los cuatro soportes.",
        acciones=(
            "Use el asunto exacto CÓDIGO CENTRO_PAGO_BIENES Y SERVICIOS_DDMMMAAAA.",
            "Incluya los nueve datos del pago e indique si es pago parcial o total.",
            "Adjunte los archivos FV_, GF_, GC_ y el documento GRF-F-089.",
        ),
        errores_frecuentes=(
            "Enviar el correo sin indicar si se trata de pago parcial o pago total.",
            "Olvidar adjuntar GRF-F-089 o enviar un paquete con nombre incorrecto.",
        ),
        que_hacer_si_rechaza=(
            "Subsanar la observación de Recursos Financieros o Subdirección y responder en el "
            "mismo hilo adjuntando únicamente la versión corregida."
        ),
        rol_proveedor=(
            "Esperar el trámite de giro por parte de Recursos Financieros.",
        ),
        rol_supervisor=(
            "Copia el asunto estándar (954610_PAGO_BIENES Y SERVICIOS_DDMMMAAAA) y el cuerpo del correo generado abajo.",
            "Verifica que indique si es pago parcial o pago total y los 9 datos del contrato.",
            "Adjunta los 4 archivos obligatorios: FV_, GF_, GC_ y GRF-F-089.",
            "Envía el correo al Subdirector de Centro (Dr. Javier González Franco).",
        ),
    ),
)

# --------------------------------------------------------------------------------------
# Datos de los tres formatos de pago
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DatoFormatoPago:
    """Dato que el supervisor diligencia una vez y que el sistema lleva a cada formato.

    ``destinos`` son los campos del trámite donde se escribe («acta_recibo.proveedor»).
    ``donde`` le dice al supervisor de qué documento lo toma.
    """

    clave: str
    etiqueta: str
    destinos: tuple[str, ...]
    donde: str
    tipo: str = "texto"


FORMATO_POR_GRUPO: dict[str, str] = {
    "acta_recibo": "GIL-F-010",
    "relacion_almacen": "GRF-F-087",
    "comunicacion_obligacion": "GRF-F-089",
}

_CLAUSULADO = "Contrato del SECOP II."
_FORMATO_SENA = "Dato fijo del Centro."
_PERFIL = "Tus datos. Si los guardas en «Mi perfil de supervisor» se llenan solos en otros contratos."
_RP = "Registro presupuestal del compromiso (SIIF Nación)."

DATOS_FORMATOS_PAGO: tuple[DatoFormatoPago, ...] = (
    DatoFormatoPago(
        "numero_contrato",
        "Número del contrato",
        (
            "acta_recibo.numero_acto_administrativo",
            "relacion_almacen.numero_contrato",
            "comunicacion_obligacion.numero_contrato",
        ),
        _CLAUSULADO,
    ),
    DatoFormatoPago(
        "fecha_suscripcion",
        "Fecha de suscripción del contrato",
        ("acta_recibo.fecha_acto_administrativo", "relacion_almacen.fecha_suscripcion"),
        _CLAUSULADO,
        "fecha",
    ),
    DatoFormatoPago(
        "proveedor",
        "Proveedor contratista",
        (
            "acta_recibo.proveedor",
            "relacion_almacen.contratista",
            "comunicacion_obligacion.proveedor",
        ),
        _CLAUSULADO,
    ),
    DatoFormatoPago(
        "nit_cedula",
        "NIT o cédula del proveedor",
        (
            "acta_recibo.nit_cedula",
            "relacion_almacen.nit_cedula",
            "comunicacion_obligacion.nit_cedula",
        ),
        "RUT del proveedor o contrato.",
    ),
    DatoFormatoPago(
        "objeto",
        "Objeto del contrato",
        ("acta_recibo.objeto", "relacion_almacen.objeto", "comunicacion_obligacion.objeto"),
        _CLAUSULADO,
        "parrafo",
    ),
    DatoFormatoPago(
        "fecha_vencimiento",
        "Fecha de vencimiento del contrato",
        ("acta_recibo.fecha_vencimiento",),
        "Contrato o última prórroga.",
        "fecha",
    ),
    DatoFormatoPago(
        "numero_factura",
        "Número de la factura",
        ("relacion_almacen.numero_factura", "comunicacion_obligacion.numero_factura"),
        "Factura electrónica aprobada en SIIF Nación.",
    ),
    DatoFormatoPago(
        "fecha_factura",
        "Fecha de la factura",
        ("relacion_almacen.fecha_factura",),
        "Factura electrónica.",
        "fecha",
    ),
    DatoFormatoPago(
        "valor_antes_iva",
        "Valor del pago antes de IVA",
        ("comunicacion_obligacion.valor_antes_iva",),
        "Subtotal de la factura.",
        "moneda",
    ),
    DatoFormatoPago(
        "valor_iva",
        "Valor del IVA",
        ("comunicacion_obligacion.valor_iva", "relacion_almacen.iva"),
        "Factura. Escribe 0 si no cobra IVA.",
        "moneda",
    ),
    DatoFormatoPago(
        "valor_acta",
        "Valor total de los bienes recibidos",
        ("acta_recibo.valor_total",),
        "Total de la factura de los bienes que recibes con esta acta.",
        "moneda",
    ),
    DatoFormatoPago(
        "cantidad_consumo",
        "Cantidad de bienes de consumo",
        ("acta_recibo.cantidad_consumo",),
        "Paso 5 o remisión del proveedor. Escribe 0 si no recibiste.",
        "entero",
    ),
    DatoFormatoPago(
        "cantidad_devolutivos",
        "Cantidad de bienes devolutivos",
        ("acta_recibo.cantidad_devolutivos",),
        "Paso 5 o remisión del proveedor. Escribe 0 si no recibiste.",
        "entero",
    ),
    DatoFormatoPago(
        "observaciones_fichas",
        "Programas de formación y números de ficha",
        ("acta_recibo.observaciones_fichas",),
        "Solicitud del área o de los instructores que usarán los bienes.",
        "parrafo",
    ),
    DatoFormatoPago(
        "notas",
        "Notas de entrada de almacén",
        ("relacion_almacen.notas",),
        "Las entrega el responsable de almacén cuando ingresa los bienes.",
        "notas",
    ),
    DatoFormatoPago(
        "rubro",
        "Rubro presupuestal",
        ("acta_recibo.rubro_presupuestal",),
        "CDP, columna «Posición catálogo de gasto».",
    ),
    DatoFormatoPago("numero_rp", "Número del registro presupuestal",
                    ("comunicacion_obligacion.numero_rp",), _RP),
    DatoFormatoPago("anio_rp", "Año del registro presupuestal",
                    ("comunicacion_obligacion.anio_rp",), _RP),
    DatoFormatoPago(
        "filas_rp",
        "Tabla No. 1 del registro presupuestal",
        ("comunicacion_obligacion.filas_rp",),
        "Registro presupuestal, sección «Ítem para afectación de gasto». Si ya está en el "
        "expediente y sale vacío, vuelve a analizar el contrato: los pagos se conservan.",
        "filas_rp",
    ),
    DatoFormatoPago(
        "uso_presupuestal",
        "Uso presupuestal",
        ("comunicacion_obligacion.uso_presupuestal",),
        "Lo indica Presupuesto. Ejemplo: A-02-02-01-003-008-09.",
    ),
    DatoFormatoPago("banco", "Banco del proveedor",
                    ("comunicacion_obligacion.banco",), "Certificación bancaria."),
    DatoFormatoPago("tipo_cuenta", "Tipo de cuenta",
                    ("comunicacion_obligacion.tipo_cuenta",), "Certificación bancaria.", "opcion"),
    DatoFormatoPago("numero_cuenta", "Número de cuenta bancaria",
                    ("comunicacion_obligacion.numero_cuenta",), "Certificación bancaria."),
    DatoFormatoPago(
        "ordenador_gasto",
        "Ordenador del gasto",
        ("relacion_almacen.ordenador_gasto", "comunicacion_obligacion.ordenador_gasto"),
        _RP,
    ),
    DatoFormatoPago(
        "cargo_ordenador",
        "Cargo del ordenador del gasto",
        ("relacion_almacen.cargo_ordenador", "comunicacion_obligacion.cargo_ordenador"),
        _RP,
    ),
    DatoFormatoPago("para", "Dependencia destinataria",
                    ("comunicacion_obligacion.para",), _FORMATO_SENA),
    DatoFormatoPago(
        "supervisor_nombre",
        "Nombre del supervisor",
        ("acta_recibo.supervisor_nombre", "relacion_almacen.supervisor_nombre"),
        _PERFIL,
    ),
    DatoFormatoPago(
        "supervisor_identificacion",
        "Cédula del supervisor",
        ("acta_recibo.supervisor_identificacion", "relacion_almacen.supervisor_cedula"),
        _PERFIL,
    ),
    DatoFormatoPago(
        "supervisor_cargo",
        "Cargo del supervisor",
        ("acta_recibo.supervisor_cargo", "relacion_almacen.supervisor_cargo"),
        _PERFIL,
    ),
    DatoFormatoPago(
        "supervisor_correo",
        "Correo institucional del supervisor",
        ("acta_recibo.supervisor_correo", "relacion_almacen.supervisor_correo"),
        _PERFIL,
    ),
    DatoFormatoPago("supervisor_contacto", "Teléfono del supervisor",
                    ("acta_recibo.supervisor_contacto",), _PERFIL),
    DatoFormatoPago("acta_numero", "Número del acta",
                    ("acta_recibo.acta_numero",), "Consecutivo de tus actas de este contrato."),
    DatoFormatoPago("acta_fecha", "Fecha del acta",
                    ("acta_recibo.fecha",), "Día en que recibes los bienes.", "fecha"),
    DatoFormatoPago("ciudad", "Ciudad o municipio",
                    ("acta_recibo.ciudad_municipio",), "Lugar donde recibes los bienes."),
    DatoFormatoPago("codigo_regional", "Código de la regional",
                    ("acta_recibo.codigo_regional",), _FORMATO_SENA),
    DatoFormatoPago("centro_costo", "Centro de costo",
                    ("acta_recibo.centro_costo",), _FORMATO_SENA),
    DatoFormatoPago("codigo_centro_costo", "Código del centro de costo",
                    ("acta_recibo.codigo_centro_costo",), _FORMATO_SENA),
    DatoFormatoPago("tipo_adquisicion", "Tipo de adquisición",
                    ("acta_recibo.tipo_adquisicion",), _CLAUSULADO, "opcion"),
    DatoFormatoPago("tipo_entrega", "Tipo de entrega",
                    ("acta_recibo.tipo_entrega",), "Forma de entrega pactada en el contrato.", "opcion"),
    DatoFormatoPago("fecha_relacion", "Fecha de la relación de entradas",
                    ("relacion_almacen.fecha_diligenciamiento",), "Día en que la diligencias.", "fecha"),
    DatoFormatoPago("regional_centro", "Regional y centro de ejecución",
                    ("relacion_almacen.regional_centro_ejecucion",), _FORMATO_SENA),
    DatoFormatoPago(
        "clasificacion",
        "Clasificación de la información",
        (
            "acta_recibo.clasificacion",
            "relacion_almacen.clasificacion",
            "comunicacion_obligacion.clasificacion",
        ),
        "Ley 1712 de 2014. La mayoría de estos formatos son de información pública.",
        "opcion",
    ),
)

# Grupos de campos que llevan el mismo dato: al escribir uno, la pantalla llena los demás.
CAMPOS_COMPARTIDOS: tuple[tuple[str, ...], ...] = tuple(
    dato.destinos for dato in DATOS_FORMATOS_PAGO if len(dato.destinos) > 1
)

MOTIVOS_POR_CONFIRMAR: dict[str, str] = {
    "valor_antes_iva": "Es el saldo del contrato, porque no hay factura en el expediente.",
    "valor_acta": "Es el saldo del contrato, porque no hay factura en el expediente.",
    "cantidad_consumo": "Es la cantidad contratada o un valor redondeado. Confirma lo que recibiste.",
    "cantidad_devolutivos": "Es la cantidad contratada o un valor redondeado. Confirma lo que recibiste.",
    "ordenador_gasto": (
        "Es quien firma el registro presupuestal y no coincide con el ordenador del gasto habitual del Centro."
    ),
    "observaciones_fichas": "Vienen del pago anterior. Confirma que aplican a esta entrega.",
}
