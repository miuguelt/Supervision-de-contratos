/* Módulo informe.js — extraído de aplicacion.js sin dependencias externas. */

import { abrirModalApp, cerrarModalApp, confirmarAccion } from "./navegacion.js";
import { cargarEntrega } from "./entrega.js";
import { cargarPagos } from "./pago.js";

import { pintarPlanAccion } from "./analizar.js";
import { cargarSalud, fuenteDeCampo, pintarFuentes } from "./api.js";
import { actualizarDashboardDetalle, actualizarIndicesInforme, actualizarPanelResumen, actualizarResumenMenu, actualizarRevisionPrevia, cargarHistorico } from "./dashboard.js";
import { CAMPOS_LARGOS, CLASIFICACIONES, ROTULOS_GENERALES, crearEnlaceDescarga, descargar, elemento, estado, fechaYHora, formatearBytes, formatearPesos, mostrarAviso, nombreArchivoDeFuente, pedir, plural, texto, urlArchivoExpediente, urlArchivoModificacion } from "./estado.js";
import { pintarHallazgos, verificarResolucionHallazgoActivo } from "./hallazgos.js";
import { abrirVisor, asegurarDocumentoVisual, copiarAlPortapapeles } from "./visor.js";

let temporizadorAutoguardado = null;

let autoguardandoInforme = false;

let versionEdicionInforme = 0;

export function cancelarAutoguardado() {
  if (temporizadorAutoguardado !== null) {
    clearTimeout(temporizadorAutoguardado);
    temporizadorAutoguardado = null;
  }
}

function programarAutoguardado() {
  cancelarAutoguardado();
  if (!estado.analisis || !estado.informe) return;
  const claveObjetivo = estado.analisis;
  temporizadorAutoguardado = setTimeout(() => {
    temporizadorAutoguardado = null;
    autoguardarInforme(claveObjetivo);
  }, 1500);
}

async function autoguardarInforme(claveObjetivo) {
  if (
    autoguardandoInforme ||
    !estado.cambiosSinGuardar ||
    !estado.analisis ||
    !estado.informe ||
    estado.analisis !== claveObjetivo
  ) {
    return;
  }
  autoguardandoInforme = true;
  const versionInicio = versionEdicionInforme;
  try {
    const datos = await pedir(`/api/analisis/${encodeURIComponent(claveObjetivo)}/informe`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        informe: estado.informe,
        version_esperada: estado.versionContrato || undefined,
      }),
    });
    if (estado.analisis !== claveObjetivo) return;
    if (datos.version) estado.versionContrato = Number(datos.version) || estado.versionContrato;
    estado.hallazgos = datos.hallazgos || [];
    const conteo = datos.conteo_efectivo || datos.conteo_severidad || {};
    texto(elemento("conteo-alta"), conteo.alta || 0);
    texto(elemento("conteo-media"), conteo.media || 0);
    texto(elemento("conteo-informativa"), conteo.informativa || 0);
    estado.cobertura = datos.cobertura || estado.cobertura;
    pintarHallazgos();
    pintarPlanAccion(estado.cobertura);
    verificarResolucionHallazgoActivo(estado.hallazgos);
    if (versionEdicionInforme === versionInicio) {
      marcarCambiosSinGuardar(false);
      mostrarAviso("aviso-informe", "Cambios guardados automáticamente.");
    }
    cargarHistorico();
  } catch (_) {
    /* si falla el autoguardado silencioso, se conserva el aviso de cambios sin guardar */
  } finally {
    autoguardandoInforme = false;
    if (estado.cambiosSinGuardar && estado.analisis === claveObjetivo) {
      programarAutoguardado();
    }
  }
}

export function marcarCambiosSinGuardar(hayCambios = true) {
  estado.cambiosSinGuardar = Boolean(hayCambios);
  if (estado.cambiosSinGuardar) {
    versionEdicionInforme += 1;
    programarAutoguardado();
  } else {
    cancelarAutoguardado();
  }
  const insignia = elemento("estado-cambios-informe");
  if (insignia) {
    insignia.textContent = estado.cambiosSinGuardar
      ? "Cambios sin guardar"
      : "Cambios guardados";
    insignia.classList.toggle("tarjeta__insignia--alerta", estado.cambiosSinGuardar);
  }
  actualizarIndicesInforme();
  actualizarPanelResumen();
  actualizarRevisionPrevia();
  const tieneAnalisis = Boolean(estado.analisis);
  const hallazgosVacio = elemento("hallazgos-vacio");
  if (hallazgosVacio) hallazgosVacio.hidden = tieneAnalisis;
  const informeVacio = elemento("informe-vacio");
  if (informeVacio) informeVacio.hidden = tieneAnalisis;
  actualizarDashboardDetalle();
}

const MESES_ES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
];

const UNIDADES_DIA = [
  "cero",
  "uno",
  "dos",
  "tres",
  "cuatro",
  "cinco",
  "seis",
  "siete",
  "ocho",
  "nueve",
  "diez",
  "once",
  "doce",
  "trece",
  "catorce",
  "quince",
  "dieciséis",
  "diecisiete",
  "dieciocho",
  "diecinueve",
  "veinte",
  "veintiuno",
  "veintidós",
  "veintitrés",
  "veinticuatro",
  "veinticinco",
  "veintiséis",
  "veintisiete",
  "veintiocho",
  "veintinueve",
  "treinta",
  "treinta y uno",
];

const RE_PERIODO_OFICIAL =
  /^Desde el (\d{2})\/(\d{2})\/(\d{4}) al (\d{2})\/(\d{2})\/(\d{4})$/i;

const RE_OBLIGACION_EVENTUAL =
  /\b(?:FUERZA MAYOR|CASO FORTUITO|RECLAMACIONES? DE TERCEROS?|CONTRA TODO RECLAMO|MANTENDRA INDEMNE|PRESIONES?|AMENAZAS?|PETICIONES O AMENAZAS|FUERA DE LA LEY|LLAMADOS? DE EMERGENCIA|ATENCION DE EMERGENCIAS?|EN CASO DE EMERGENCIA|IRREGULARIDAD(?:ES)?)\b/;

function parsearFechaIso(valor) {
  const coincidencia = /^(\d{4})-(\d{2})-(\d{2})$/.exec((valor || "").trim());
  if (!coincidencia) return null;
  const anio = Number(coincidencia[1]);
  const mes = Number(coincidencia[2]);
  const dia = Number(coincidencia[3]);
  const comprobacion = new Date(Date.UTC(anio, mes - 1, dia));
  if (
    comprobacion.getUTCFullYear() !== anio ||
    comprobacion.getUTCMonth() + 1 !== mes ||
    comprobacion.getUTCDate() !== dia
  ) {
    return null;
  }
  return { anio, mes, dia };
}

export function formatearFechaCorta(fecha) {
  return (
    String(fecha.dia).padStart(2, "0") +
    "/" +
    String(fecha.mes).padStart(2, "0") +
    "/" +
    String(fecha.anio)
  );
}

function constanciaFirmaDesdeFecha(fecha) {
  const diaTexto = UNIDADES_DIA[fecha.dia] || String(fecha.dia);
  const plural = fecha.dia === 1 ? "día" : "días";
  const mesTexto = MESES_ES[fecha.mes - 1];
  return `Para constancia se firma a los ${diaTexto} (${fecha.dia}) ${plural} del mes de ${mesTexto} de ${fecha.anio}.`;
}

function esObligacionEventual(textoObligacion) {
  const normalizado = (textoObligacion || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase();
  return RE_OBLIGACION_EVENTUAL.test(normalizado);
}

function pintarApoyoPeriodo() {
  const desdeInput = elemento("periodo-desde");
  const hastaInput = elemento("periodo-hasta");
  if (!desdeInput || !hastaInput) return;
  const valorPeriodo = ((estado.informe && estado.informe.periodo_informe) || {}).valor || "";
  const coincidencia = RE_PERIODO_OFICIAL.exec(valorPeriodo.trim());
  if (coincidencia) {
    desdeInput.value = `${coincidencia[3]}-${coincidencia[2]}-${coincidencia[1]}`;
    hastaInput.value = `${coincidencia[6]}-${coincidencia[5]}-${coincidencia[4]}`;
  } else {
    desdeInput.value = "";
    hastaInput.value = "";
  }
  mostrarAviso("aviso-periodo", "");
}

export function aplicarPeriodoYConstancia() {
  if (!estado.informe) return;
  const desdeInput = elemento("periodo-desde");
  const hastaInput = elemento("periodo-hasta");
  const desde = parsearFechaIso(desdeInput && desdeInput.value);
  const hasta = parsearFechaIso(hastaInput && hastaInput.value);
  if (!desde || !hasta) {
    mostrarAviso(
      "aviso-periodo",
      "Selecciona las fechas Desde y Hasta para aplicar el periodo.",
      true
    );
    return;
  }
  const ordenDesde = desde.anio * 10000 + desde.mes * 100 + desde.dia;
  const ordenHasta = hasta.anio * 10000 + hasta.mes * 100 + hasta.dia;
  if (ordenDesde > ordenHasta) {
    mostrarAviso(
      "aviso-periodo",
      "La fecha Desde no puede ser posterior a la fecha Hasta.",
      true
    );
    return;
  }

  const periodoTexto = `Desde el ${formatearFechaCorta(desde)} al ${formatearFechaCorta(hasta)}`;
  const previo = estado.informe.periodo_informe || { valor: "", origen: null };
  estado.informe.periodo_informe = {
    valor: periodoTexto,
    origen: previo.origen || null,
    resaltado: "ninguno",
  };

  const campoPeriodo = document.querySelector('#campos-generales [data-clave="periodo_informe"]');
  if (campoPeriodo) {
    campoPeriodo.classList.remove("campo--pendiente");
    const entradaPeriodo = campoPeriodo.querySelector("input, textarea");
    if (entradaPeriodo) entradaPeriodo.value = periodoTexto;
  }

  let propusoConstancia = false;
  if (
    !(estado.informe.constancia_firma || "").trim() ||
    estado.informe.resaltado_constancia === "por_confirmar"
  ) {
    const propuesta = constanciaFirmaDesdeFecha(hasta);
    estado.informe.constancia_firma = propuesta;
    estado.informe.resaltado_constancia = "ninguno";
      const nodoConstancia = elemento("constancia");
    if (nodoConstancia) {
      nodoConstancia.value = propuesta;
      nodoConstancia.classList.remove("campo--pendiente");
      const campoConstancia = nodoConstancia.closest(".campo");
      if (campoConstancia) campoConstancia.classList.remove("campo--pendiente");
    }
    propusoConstancia = true;
  }

  pintarPendientes();
  mostrarAviso(
    "aviso-periodo",
    propusoConstancia
      ? "Periodo del informe y constancia de firma aplicados."
      : "Periodo del informe aplicado. Se conservó la constancia de firma existente."
  );
}

export function marcarObligacionesEventuales() {
  if (!estado.informe) return;
  estado.informe.obligaciones = estado.informe.obligaciones || [];
  let diligenciadas = 0;
  for (const obligacion of estado.informe.obligaciones) {
    const actividadVacia = !(obligacion.actividad || "").trim();
    const evidenciaVacia = !(obligacion.evidencia || "").trim();
    const esBorrador = obligacion.resaltado === "por_confirmar";
    if (((actividadVacia && evidenciaVacia) || esBorrador) && esObligacionEventual(obligacion.texto)) {
      obligacion.actividad = "No se ha presentado en el periodo.";
      obligacion.evidencia = "N/A — sin novedades reportadas por el supervisor.";
      obligacion.resaltado = "ninguno";
      diligenciadas += 1;
    }
  }
  if (!diligenciadas) {
    mostrarAviso("aviso-eventuales", "No había filas eventuales vacías por diligenciar.");
    return;
  }
  pintarObligaciones();
  mostrarAviso(
    "aviso-eventuales",
    diligenciadas === 1
      ? "Se diligenció 1 obligación eventual sin novedad."
      : `Se diligenciaron ${diligenciadas} obligaciones eventuales sin novedad.`
  );
}

export function pintarInforme(pendientes) {
  if (!estado.informe) return;
  pintarTrazabilidadInforme();
  pintarCamposGenerales();
  pintarApoyoPeriodo();
  pintarClasificacion();
  pintarGarantias();
  pintarObligaciones();
  pintarSiga();
  mostrarAviso("aviso-eventuales", "");
  pintarAvance();
  pintarSeguridadSocial();
  pintarModificacion();
  pintarCierre();
  pintarPendientes(pendientes);
}

export function documentoEnExpedientePorNombre(nombre) {
  if (!nombre) return null;
  return (
    (estado.documentos || []).find((d) => d.nombre === nombre) ||
    (estado.documentosVisuales || []).find((d) => d.nombre === nombre) ||
    null
  );
}

function documentoVisualPorNombre(nombre) {
  return documentoEnExpedientePorNombre(nombre);
}

export function crearEnlaceOrigen(origen, claseBase = "campo__origen") {
  if (!origen || !origen.documento) return null;
  // Un dato que vino de una web pública no se cita como si saliera de un PDF: se dice la
  // fuente, el conjunto y cuándo se consultó, y se deja el enlace para comprobarlo.
  if (origen.tipo === "fuente_web") {
    return crearEnlaceOrigenWeb(origen, claseBase);
  }
  const etiqueta = origen.pagina
    ? `Tomado de ${origen.documento}, página ${origen.pagina}`
    : `Tomado de ${origen.documento}`;
  const doc = documentoEnExpedientePorNombre(origen.documento);
  if (doc) {
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = `${claseBase} campo__origen-enlace`;
    boton.textContent = `${etiqueta} · Ver archivo`;
    boton.addEventListener("click", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      abrirVisor(origen.documento, origen.pagina || 1);
    });
    return boton;
  }
  const span = document.createElement("span");
  span.className = claseBase;
  span.textContent = etiqueta;
  return span;
}

function crearEnlaceOrigenWeb(origen, claseBase) {
  const partes = [`Consultado en ${origen.documento}`];
  if (origen.dataset) partes.push(origen.dataset);
  if (origen.consultado_en) partes.push(`el ${fechaYHora(origen.consultado_en)}`);
  const etiqueta = partes.join(" · ");
  if (origen.url) {
    const enlace = document.createElement("a");
    enlace.className = `${claseBase} campo__origen-enlace`;
    enlace.href = origen.url;
    enlace.target = "_blank";
    enlace.rel = "noopener noreferrer";
    enlace.textContent = `${etiqueta} · Abrir la consulta`;
    return enlace;
  }
  const span = document.createElement("span");
  span.className = claseBase;
  span.textContent = etiqueta;
  return span;
}

function pintarTrazabilidadInforme() {
  const cuerpo = elemento("trazabilidad-cuerpo");
  const meta = elemento("meta-trazabilidad");
  if (!cuerpo || !estado.informe) return;
  cuerpo.innerHTML = "";

  const docs = (estado.expedienteDatos && estado.expedienteDatos.documentos) || [];
  const nombresPorTipos = (...tipos) => {
    const vistos = new Set();
    const lista = [];
    for (const doc of docs) {
      if (tipos.includes(doc.tipo) && doc.nombre && !vistos.has(doc.nombre)) {
        vistos.add(doc.nombre);
        lista.push({ documento: doc.nombre, pagina: null });
      }
    }
    return lista;
  };
  const origenesDeCampos = (claves) => {
    const vistos = new Set();
    const lista = [];
    for (const clave of claves) {
      const campo = estado.informe[clave];
      if (campo && campo.origen && campo.origen.documento && !vistos.has(campo.origen.documento)) {
        vistos.add(campo.origen.documento);
        lista.push(campo.origen);
      }
    }
    return lista;
  };
  const origenesObligaciones = () => {
    const porArchivo = new Map();
    for (const ob of estado.informe.obligaciones || []) {
      if (ob.incluida === false || !ob.origen || !ob.origen.documento) continue;
      const actual = porArchivo.get(ob.origen.documento) || {
        documento: ob.origen.documento,
        minPag: ob.origen.pagina || null,
        maxPag: ob.origen.pagina || null,
      };
      if (ob.origen.pagina) {
        actual.minPag = actual.minPag ? Math.min(actual.minPag, ob.origen.pagina) : ob.origen.pagina;
        actual.maxPag = actual.maxPag ? Math.max(actual.maxPag, ob.origen.pagina) : ob.origen.pagina;
      }
      porArchivo.set(ob.origen.documento, actual);
    }
    return Array.from(porArchivo.values()).map((item) => ({
      documento: item.documento,
      pagina: item.minPag,
      rango:
        item.minPag && item.maxPag && item.minPag !== item.maxPag
          ? `págs. ${item.minPag}–${item.maxPag}`
          : item.minPag
          ? `pág. ${item.minPag}`
          : "",
    }));
  };

  const totalObInforme = (estado.informe.obligaciones || []).length;
  const incluidasObInforme = (estado.informe.obligaciones || []).filter(
    (ob) => ob.incluida !== false
  ).length;
  const etiquetaOb =
    incluidasObInforme === totalObInforme
      ? `Obligaciones exigibles del contrato (${incluidasObInforme})`
      : `Obligaciones exigibles del contrato (${incluidasObInforme} de ${totalObInforme} incluidas)`;

  const filas = [
    {
      seccion: "Contrato, fechas, contratista y valores",
      origenes: origenesDeCampos([
        "numero_contrato",
        "fecha_suscripcion",
        "fecha_inicio",
        "fecha_terminacion",
        "contratista",
        "documento_contratista",
        "valor_inicial",
      ]),
      sinFuente: "Sin contrato ni carta de aceptación cargados — campos en amarillo por diligenciar.",
    },
    {
      seccion: "Objeto, lugar de ejecución, plazo y forma de pago",
      origenes: origenesDeCampos(["objeto", "lugar_ejecucion", "plazo_inicial", "forma_pago"]),
      sinFuente: "Sin estudios previos ni contrato cargados — campos en amarillo por diligenciar.",
    },
    {
      seccion: "Garantías contractuales",
      origenes: nombresPorTipos("poliza", "aprobacion_garantia", "contrato"),
      sinFuente: "Sin póliza ni aprobación cargadas — verifica en el Ítem 2 del SECOP II.",
    },
    {
      seccion: etiquetaOb,
      origenes: origenesObligaciones(),
      sinFuente: "Sin estudios previos ni clausulado con obligaciones detectadas.",
    },
    {
      seccion: "Evidencias de ejecución cruzadas",
      origenes: nombresPorTipos(
        "acta_recibo",
        "informe_contratista",
        "soporte_sst_ambiental",
        "certificacion_bancaria",
        "registro_presupuestal"
      ),
      sinFuente: "Sin actas ni informes del periodo — las filas sin soporte quedan en amarillo por diligenciar.",
    },
    {
      seccion: "Avance financiero y seguridad social",
      origenes: nombresPorTipos("factura", "planilla_seguridad_social"),
      sinFuente: "Sin facturas electrónicas ni planillas PILA cargadas — quedan en «POR DILIGENCIAR».",
    },
    {
      seccion: "Supervisor y firmas",
      origenes: nombresPorTipos("designacion_supervisor", "contrato"),
      sinFuente: "Sin acta de designación de supervisor — diligenciar manualmente en el cierre.",
    },
  ];

  const archivosUnicos = new Set();
  for (const item of filas) {
    const tr = cuerpo.insertRow();
    const tdSeccion = tr.insertCell();
    tdSeccion.textContent = item.seccion;

    const tdFuente = tr.insertCell();
    const tdAccion = tr.insertCell();
    tdAccion.className = "trazabilidad__acciones";

    if (!item.origenes.length) {
      tdFuente.textContent = item.sinFuente;
      tdAccion.textContent = "—";
      continue;
    }

    tdFuente.textContent = item.origenes
      .map((o) => {
        archivosUnicos.add(o.documento);
        if (o.rango) return `${o.documento} (${o.rango})`;
        if (o.pagina) return `${o.documento} (pág. ${o.pagina})`;
        return o.documento;
      })
      .join(" · ");

    let botones = 0;
    for (const origen of item.origenes) {
      const doc = documentoEnExpedientePorNombre(origen.documento);
      if (!doc) continue;
      const boton = document.createElement("button");
      boton.type = "button";
      boton.className = "boton boton--compacto";
      const pag = origen.pagina || 1;
      boton.textContent = item.origenes.length === 1 ? "Ver archivo" : `Ver ${origen.documento}`;
      boton.addEventListener("click", () => abrirVisor(origen.documento, pag));
      tdAccion.append(boton);
      botones += 1;
    }
    if (!botones) {
      tdAccion.textContent = "Archivo en expediente";
    }
  }

  if (meta) {
    const total = archivosUnicos.size;
    meta.textContent =
      total === 1 ? "1 archivo verificado" : `${total} archivos verificados`;
  }
}

function pintarCamposGenerales() {
  const tituloFormato = elemento("titulo-informe-texto");
  if (tituloFormato) {
    tituloFormato.value = estado.informe.titulo || "";
    tituloFormato.oninput = () => {
      estado.informe.titulo = tituloFormato.value;
    };
  }
  const contenedor = elemento("campos-generales");
  contenedor.innerHTML = "";
  for (const [clave, rotulo] of ROTULOS_GENERALES) {
    const campo = estado.informe[clave] || { valor: "", origen: null, resaltado: "ninguno" };
    const pendiente = !campo.valor || campo.resaltado === "por_confirmar";
    const etiqueta = document.createElement("label");
    etiqueta.className = "campo" + (pendiente ? " campo--pendiente" : "");
    etiqueta.dataset.clave = clave;

    const titulo = document.createElement("span");
    titulo.textContent = rotulo;

    const entrada = CAMPOS_LARGOS.has(clave)
      ? document.createElement("textarea")
      : document.createElement("input");
    if (entrada.tagName === "TEXTAREA") entrada.rows = 3;
    entrada.value = campo.valor || "";
    entrada.addEventListener("input", () => {
      estado.informe[clave] = {
        valor: entrada.value,
        origen: campo.origen || null,
        resaltado: "ninguno",
      };
      etiqueta.classList.toggle("campo--pendiente", !entrada.value.trim());
    });

    etiqueta.append(titulo, entrada);

    const fuente = fuenteDeCampo(clave);
    if (pendiente && fuente) {
      const ayuda = document.createElement("span");
      ayuda.className = "campo__fuente";
      ayuda.textContent = "Lo encuentra en: " + fuente.nombre + ". " + fuente.donde;
      etiqueta.append(ayuda);
    }

    const nodoOrigen = crearEnlaceOrigen(campo.origen, "campo__origen");
    if (nodoOrigen) {
      etiqueta.append(nodoOrigen);
    }
    contenedor.append(etiqueta);
  }
}

function pintarClasificacion() {
  const contenedor = elemento("opciones-clasificacion");
  contenedor.innerHTML = "";
  for (const [valor, rotulo] of CLASIFICACIONES) {
    const opcion = document.createElement("label");
    opcion.className = "opcion";
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "clasificacion";
    radio.value = valor;
    radio.checked = estado.informe.clasificacion === valor;
    radio.addEventListener("change", () => {
      estado.informe.clasificacion = valor;
    });
    const texto = document.createElement("span");
    texto.textContent = rotulo;
    opcion.append(radio, texto);
    contenedor.append(opcion);
  }
}

function campoSimple(rotulo, valor, alCambiar, tipo = "text") {
  const etiqueta = document.createElement("label");
  etiqueta.className = "campo";
  const titulo = document.createElement("span");
  titulo.textContent = rotulo;
  const entrada = document.createElement("input");
  entrada.type = tipo;
  entrada.value = valor || "";
  entrada.addEventListener("input", () => alCambiar(entrada.value));
  etiqueta.append(titulo, entrada);
  return etiqueta;
}

function pintarResumenExigidas(contenedor) {
  const exigidas =
    (estado.expedienteDatos && estado.expedienteDatos.garantias_exigidas) || [];
  if (!exigidas.length) return;
  const base = Number(
    (estado.expedienteDatos && estado.expedienteDatos.valor_adjudicado) || 0
  );
  const caja = document.createElement("div");
  caja.className = "garantias-exigidas";
  const titulo = document.createElement("strong");
  titulo.textContent = "Amparos exigidos por el proceso (referencia para contraste):";
  const lista = document.createElement("ul");
  lista.className = "garantias-exigidas__lista";
  for (const ex of exigidas) {
    const li = document.createElement("li");
    const partes = [ex.amparo];
    if (ex.porcentaje) {
      let textoPct = `${ex.porcentaje}%`;
      if (base > 0) {
        const esperado = Math.round((base * Number(ex.porcentaje)) / 100);
        textoPct += ` (${formatearPesos(esperado)})`;
      }
      partes.push(textoPct);
    }
    if (ex.desde || ex.hasta) {
      partes.push(`vigencia ${ex.desde || "—"} a ${ex.hasta || "—"}`);
    }
    li.textContent = partes.join(" · ");
    lista.append(li);
  }
  caja.append(titulo, lista);
  contenedor.append(caja);
}

const ETIQUETAS_ORIGEN_GARANTIA = {
  ocr_local: "Carátula OCR local",
  ia_vision: "Carátula IA (revisar)",
  texto_pdf: "Texto del PDF",
  contrato_secop: "Contrato SECOP II",
  secop_abierto: "SECOP II (datos.gov.co)",
  portal_web: "Portal de aseguradora",
};

function _etiquetaEstadoGarantia(estadoWeb) {
  if (estadoWeb === "verificada_portal") return "Verificada en portal web";
  if (estadoWeb === "verificada_secop") return "Verificada en SECOP II";
  if (estadoWeb === "rechazada_secop") return "Rechazada en SECOP II";
  return "Sin verificar en portal";
}

function _codigoSeguridadTruncado(codigo) {
  const limpio = String(codigo || "").trim();
  return limpio.length >= 20 && limpio.length <= 23 && !limpio.endsWith("=");
}

function garantiaRequiereRelectura(garantia) {
  const numero = String(garantia?.numero_poliza || "").trim();
  const origen = String(garantia?.origen_extraccion || "").trim();
  if (!numero && (origen === "" || origen === "contrato_secop")) {
    return true;
  }
  if (origen === "ocr_local") {
    const amparos = garantia?.amparos || [];
    const faltaAmparo =
      !amparos.length ||
      amparos.some((a) => !a?.desde || !a?.hasta || a?.valor === null || a?.valor === "");
    return faltaAmparo || _codigoSeguridadTruncado(garantia?.codigo_seguridad);
  }
  return false;
}

function aplicarRespuestaGarantiaActualizada(datos, mensajeExito) {
  estado.expedienteDatos = datos.expediente;
  estado.informe = datos.informe;
  estado.hallazgos = datos.hallazgos || [];
  estado.cobertura = datos.cobertura || null;
  pintarHallazgos();
  pintarGarantias();
  pintarObligaciones();
  pintarFuentes();
  pintarPlanAccion(estado.cobertura);
  actualizarResumenMenu();
  actualizarPanelResumen();
  actualizarRevisionPrevia();
  mostrarAviso("aviso-informe", mensajeExito);
}

export async function verificarRelecturaAutomaticaPoliza(clave) {
  if (!clave || (estado.analisis !== clave && estado.borradorId !== clave)) return;
  if (estado.releyendoPolizaClave === clave) return;
  const tienePoliza = (estado.documentos || []).some(
    (doc) => doc.tipo === "poliza" || doc.tipo === "aprobacion_garantia"
  );
  const garantias = estado.informe?.garantias || [];
  const indicePendiente = garantias.findIndex(garantiaRequiereRelectura);
  if (!tienePoliza || indicePendiente < 0) return;

  estado.releyendoPolizaClave = clave;
  mostrarAviso(
    "aviso-informe",
    "Actualizando datos de la carátula de póliza desde el expediente..."
  );
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/garantias/${indicePendiente}/releer-caratula`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          garantia: garantias[indicePendiente],
          informe: estado.informe,
          usar_ia: false,
        }),
      }
    );
    if (estado.analisis !== clave && estado.borradorId !== clave) return;
    aplicarRespuestaGarantiaActualizada(
      datos,
      "Carátula de póliza actualizada automáticamente con los datos del expediente."
    );
  } catch (error) {
    if (estado.analisis === clave || estado.borradorId === clave) {
      mostrarAviso("aviso-informe", error.message, true);
    }
  } finally {
    if (estado.releyendoPolizaClave === clave) {
      estado.releyendoPolizaClave = "";
    }
  }
}

export function pintarGarantias() {
  const contenedor = elemento("garantias");
  contenedor.innerHTML = "";
  pintarResumenExigidas(contenedor);
  estado.informe.garantias = estado.informe.garantias || [];
  estado.informe.garantias.forEach((garantia, indice) => {
    const bloque = document.createElement("div");
    bloque.className = "garantia";

    const cabeceraEstado = document.createElement("div");
    cabeceraEstado.className = "garantia__estado";
    const insigniaEstado = document.createElement("span");
    insigniaEstado.className = "tarjeta__insignia";
    insigniaEstado.textContent = _etiquetaEstadoGarantia(garantia.estado_verificacion_web);
    cabeceraEstado.append(insigniaEstado);
    const etiquetaOrigen = ETIQUETAS_ORIGEN_GARANTIA[garantia.origen_extraccion];
    if (etiquetaOrigen) {
      const insigniaOrigen = document.createElement("span");
      insigniaOrigen.className = "tarjeta__insignia";
      insigniaOrigen.textContent = `Origen: ${etiquetaOrigen}`;
      cabeceraEstado.append(insigniaOrigen);
    }
    if (garantia.fuente_verificacion) {
      const fuenteTxt = document.createElement("span");
      fuenteTxt.className = "ayuda";
      fuenteTxt.textContent = `Fuente: ${garantia.fuente_verificacion}`;
      cabeceraEstado.append(fuenteTxt);
    }
    bloque.append(cabeceraEstado);

    if (
      !garantia.fecha_aprobacion &&
      ((garantia.estado_secop_contrato && /aprob/i.test(garantia.estado_secop_contrato)) ||
        garantia.id_garantia_secop ||
        garantia.fecha_entrega_secop)
    ) {
      const avisoSecopCto = document.createElement("p");
      avisoSecopCto.className = "ayuda garantia__nota";
      const idSecop = garantia.id_garantia_secop ? ` (${garantia.id_garantia_secop})` : "";
      const entrega = garantia.fecha_entrega_secop
        ? `, entregada el ${garantia.fecha_entrega_secop}`
        : "";
      const estadoSecop = garantia.estado_secop_contrato || "Aprobada";
      avisoSecopCto.textContent = `SECOP II reporta la garantía${idSecop} en estado «${estadoSecop}»${entrega}. Sube una captura o PDF del modal «Detalle» en «Verificar en web de aseguradora» para completar la fecha exacta de aprobación.`;
      bloque.append(avisoSecopCto);
    }

    const campos = document.createElement("div");
    campos.className = "campos";
    campos.append(
      campoSimple("Título de la garantía", garantia.titulo, (v) => (garantia.titulo = v)),
      campoSimple("Aseguradora", garantia.aseguradora, (v) => (garantia.aseguradora = v)),
      campoSimple("Número de póliza", garantia.numero_poliza, (v) => (garantia.numero_poliza = v)),
      campoSimple("Certificado", garantia.certificado, (v) => (garantia.certificado = v)),
      campoSimple("Anexo", garantia.anexo || "", (v) => (garantia.anexo = v)),
      campoSimple("Código de seguridad", garantia.codigo_seguridad || "", (v) => (garantia.codigo_seguridad = v)),
      campoSimple("Fecha de expedición", garantia.fecha_expedicion, (v) => (garantia.fecha_expedicion = v), "date"),
      campoSimple("Fecha de aprobación", garantia.fecha_aprobacion, (v) => (garantia.fecha_aprobacion = v), "date")
    );
    bloque.append(campos);

    const tabla = document.createElement("table");
    tabla.className = "tabla tabla--edicion";
    tabla.innerHTML =
      "<thead><tr><th scope='col'>Amparo</th><th scope='col'>Desde</th>" +
      "<th scope='col'>Hasta</th><th scope='col'>Valor</th><th scope='col'>Acción</th></tr></thead>";
    const cuerpo = document.createElement("tbody");
    garantia.amparos = garantia.amparos || [];
    garantia.amparos.forEach((amparo, idxAmparo) => {
      const fila = cuerpo.insertRow();
      fila.append(celdaEntrada(amparo.nombre, (v) => (amparo.nombre = v)));
      fila.append(celdaEntrada(amparo.desde, (v) => (amparo.desde = v), "date"));
      fila.append(celdaEntrada(amparo.hasta, (v) => (amparo.hasta = v), "date"));
      const celdaValor = celdaEntrada(amparo.valor, (v) => {
        amparo.valor = v;
        amparo.resaltado_valor = "ninguno";
        celdaValor.classList.remove("campo--pendiente");
      });
      if (amparo.resaltado_valor === "por_confirmar") {
        celdaValor.classList.add("campo--pendiente");
      }
      fila.append(celdaValor);
      const celdaQuitar = document.createElement("td");
      const btnQuitarAmparo = document.createElement("button");
      btnQuitarAmparo.type = "button";
      btnQuitarAmparo.className = "enlace-accion";
      btnQuitarAmparo.textContent = "Quitar";
      btnQuitarAmparo.addEventListener("click", () => {
        garantia.amparos.splice(idxAmparo, 1);
        pintarGarantias();
      });
      celdaQuitar.append(btnQuitarAmparo);
      fila.append(celdaQuitar);
    });
    tabla.append(cuerpo);

    const envoltura = document.createElement("div");
    envoltura.className = "tabla-contenedor";
    envoltura.append(tabla);
    bloque.append(envoltura);

    if (garantia.nota_validacion) {
      const notaVal = document.createElement("p");
      notaVal.className = "ayuda garantia__nota";
      notaVal.textContent = garantia.nota_validacion;
      bloque.append(notaVal);
    }

    const panelVerificacion = document.createElement("div");
    panelVerificacion.className = "verificacion-poliza";
    panelVerificacion.hidden = true;

    const detallePortal = document.createElement("div");
    const areaResultado = document.createElement("textarea");
    areaResultado.className = "verificacion-poliza__texto";
    areaResultado.rows = 4;
    areaResultado.placeholder =
      "Pega aquí el resultado devuelto por el portal web de la aseguradora (póliza, certificado, fecha de expedición, amparos y valores)...";
    const avisoPanel = document.createElement("p");
    avisoPanel.className = "aviso";
    avisoPanel.setAttribute("role", "status");
    avisoPanel.setAttribute("aria-live", "polite");

    const accionesPanel = document.createElement("div");
    accionesPanel.className = "acciones";
    const botonAplicar = document.createElement("button");
    botonAplicar.type = "button";
    botonAplicar.className = "boton";
    botonAplicar.textContent = "Aplicar datos verificados";
    botonAplicar.setAttribute("data-aplicar-verificacion", String(indice));
    const botonReiniciar = document.createElement("button");
    botonReiniciar.type = "button";
    botonReiniciar.className = "boton";
    botonReiniciar.textContent = "Limpiar";
    botonReiniciar.setAttribute("data-reiniciar-verificacion", String(indice));

    botonReiniciar.addEventListener("click", () => {
      areaResultado.value = "";
      avisoPanel.textContent = "";
      avisoPanel.className = "aviso";
    });

    botonAplicar.addEventListener("click", async () => {
      const textoPortal = areaResultado.value.trim();
      if (!textoPortal) {
        avisoPanel.textContent =
          "Pega el resultado devuelto por el portal de la aseguradora para verificar la póliza.";
        avisoPanel.className = "aviso aviso--error";
        return;
      }
      if (!estado.analisis) {
        avisoPanel.textContent = "Analiza primero el expediente para aplicar la verificación.";
        avisoPanel.className = "aviso aviso--error";
        return;
      }
      botonAplicar.disabled = true;
      try {
        const datos = await pedir(
          `/api/analisis/${estado.analisis}/garantias/${indice}/aplicar-verificacion`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              garantia,
              texto_portal: textoPortal,
            }),
          }
        );
        estado.expedienteDatos = datos.expediente;
        estado.informe = datos.informe;
        estado.hallazgos = datos.hallazgos || [];
        estado.cobertura = datos.cobertura || null;
        pintarHallazgos();
        pintarGarantias();
        pintarObligaciones();
        pintarFuentes();
        pintarPlanAccion(estado.cobertura);
        actualizarResumenMenu();
        actualizarPanelResumen();
        actualizarRevisionPrevia();
        mostrarAviso(
          "aviso-informe",
          "Póliza verificada en portal y aplicada al informe."
        );
      } catch (error) {
        avisoPanel.textContent = error.message;
        avisoPanel.className = "aviso aviso--error";
      } finally {
        botonAplicar.disabled = false;
      }
    });

    accionesPanel.append(botonAplicar, botonReiniciar);

    const filaArchivo = document.createElement("div");
    filaArchivo.className = "verificacion-poliza__archivo";
    const entradaArchivo = document.createElement("input");
    entradaArchivo.type = "file";
    entradaArchivo.accept = ".pdf,.png,.jpg,.jpeg";
    entradaArchivo.setAttribute("aria-label", "Archivo PDF o captura descargada del portal");
    const botonImportarArchivo = document.createElement("button");
    botonImportarArchivo.type = "button";
    botonImportarArchivo.className = "boton";
    botonImportarArchivo.textContent = "Importar PDF o captura del portal";
    botonImportarArchivo.setAttribute("data-importar-verificacion", String(indice));
    botonImportarArchivo.addEventListener("click", async () => {
      const archivo = entradaArchivo.files && entradaArchivo.files[0];
      if (!archivo) {
        avisoPanel.textContent = "Selecciona el PDF o imagen descargada del portal de la aseguradora.";
        avisoPanel.className = "aviso aviso--error";
        return;
      }
      if (!estado.analisis) {
        avisoPanel.textContent = "Analiza primero el expediente para importar la verificación.";
        avisoPanel.className = "aviso aviso--error";
        return;
      }
      const formulario = new FormData();
      formulario.append("archivo", archivo);
      botonImportarArchivo.disabled = true;
      avisoPanel.textContent = "Leyendo soporte descargado del portal...";
      avisoPanel.className = "aviso";
      try {
        const datos = await pedir(
          `/api/analisis/${estado.analisis}/garantias/${indice}/importar-verificacion`,
          { method: "POST", body: formulario }
        );
        estado.expedienteDatos = datos.expediente;
        estado.informe = datos.informe;
        estado.hallazgos = datos.hallazgos || [];
        estado.cobertura = datos.cobertura || null;
        pintarHallazgos();
        pintarGarantias();
        pintarObligaciones();
        pintarFuentes();
        pintarPlanAccion(estado.cobertura);
        actualizarResumenMenu();
        actualizarPanelResumen();
        actualizarRevisionPrevia();
        mostrarAviso(
          "aviso-informe",
          "Soporte del portal leído y aplicado al informe."
        );
      } catch (error) {
        avisoPanel.textContent = error.message;
        avisoPanel.className = "aviso aviso--error";
      } finally {
        botonImportarArchivo.disabled = false;
      }
    });
    filaArchivo.append(entradaArchivo, botonImportarArchivo);

    panelVerificacion.append(detallePortal, areaResultado, accionesPanel, filaArchivo, avisoPanel);

    const acciones = document.createElement("div");
    acciones.className = "acciones";
    const agregarAmparo = document.createElement("button");
    agregarAmparo.type = "button";
    agregarAmparo.className = "boton";
    agregarAmparo.textContent = "Agregar amparo";
    agregarAmparo.addEventListener("click", () => {
      garantia.amparos.push({ nombre: "", desde: null, hasta: null, valor: null });
      pintarGarantias();
    });

    const botonVerificarWeb = document.createElement("button");
    botonVerificarWeb.type = "button";
    botonVerificarWeb.className = "boton";
    botonVerificarWeb.textContent = "Verificar en web de aseguradora";
    botonVerificarWeb.setAttribute("data-verificar-poliza", String(indice));
    botonVerificarWeb.addEventListener("click", async () => {
      panelVerificacion.hidden = !panelVerificacion.hidden;
      if (panelVerificacion.hidden || !estado.analisis) return;
      detallePortal.innerHTML = "";
      avisoPanel.textContent = "Preparando ficha de consulta...";
      avisoPanel.className = "aviso";
      try {
        const datos = await pedir(
          `/api/analisis/${estado.analisis}/garantias/${indice}/preparar-verificacion`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ garantia, informe: estado.informe }),
          }
        );
        renderizarFichaVerificacion(detallePortal, datos.ficha, avisoPanel);
        avisoPanel.textContent = "";
      } catch (error) {
        avisoPanel.textContent = error.message;
        avisoPanel.className = "aviso aviso--error";
      }
    });

    const botonReleer = document.createElement("button");
    botonReleer.type = "button";
    botonReleer.className = "boton";
    botonReleer.textContent = "Releer póliza";
    botonReleer.setAttribute("data-releer-poliza", String(indice));
    botonReleer.addEventListener("click", async () => {
      if (!estado.analisis) {
        mostrarAviso("aviso-informe", "Analiza primero el expediente para releer la póliza.", true);
        return;
      }
      botonReleer.disabled = true;
      mostrarAviso("aviso-informe", "Releyendo carátula de póliza desde el expediente...");
      try {
        const datos = await pedir(
          `/api/analisis/${estado.analisis}/garantias/${indice}/releer-caratula`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ garantia, informe: estado.informe, usar_ia: false }),
          }
        );
        aplicarRespuestaGarantiaActualizada(datos, "Carátula de póliza releída y actualizada.");
      } catch (error) {
        mostrarAviso("aviso-informe", error.message, true);
      } finally {
        botonReleer.disabled = false;
      }
    });

    const quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "boton";
    quitar.textContent = "Quitar póliza";
    quitar.addEventListener("click", () => {
      estado.informe.garantias.splice(indice, 1);
      pintarGarantias();
    });
    acciones.append(agregarAmparo, quitar, botonReleer, botonVerificarWeb);
    bloque.append(acciones, panelVerificacion);

    contenedor.append(bloque);
  });
  const botonesGarantia = document.createElement("div");
  botonesGarantia.className = "acciones";
  const polizasVisuales = (estado.documentosVisuales || []).filter(
    (d) => d.tipo === "poliza" || d.tipo === "aprobacion_garantia"
  );
  for (const poliza of polizasVisuales) {
    const verPoliza = document.createElement("button");
    verPoliza.type = "button";
    verPoliza.className = "boton";
    const pagInicial = (poliza.paginas_sin_texto && poliza.paginas_sin_texto[0]) || 1;
    verPoliza.textContent = `Ver ${poliza.nombre} (pág. ${pagInicial})`;
    verPoliza.addEventListener("click", () => abrirVisor(poliza.nombre, pagInicial));
    botonesGarantia.append(verPoliza);
  }
  if (botonesGarantia.childNodes.length) {
    contenedor.append(botonesGarantia);
  }
}

function renderizarFichaVerificacion(contenedor, ficha, avisoPanel) {
  contenedor.innerHTML = "";
  const guia = document.createElement("p");
  guia.className = "prosa";
  guia.textContent = ficha.instrucciones || "";
  contenedor.append(guia);

  if (ficha.url_consulta || ficha.url_qr) {
    const enlacesPortal = document.createElement("div");
    enlacesPortal.className = "acciones";
    if (ficha.url_consulta) {
      const enlace = document.createElement("a");
      enlace.href = ficha.url_consulta;
      enlace.target = "_blank";
      enlace.rel = "noopener noreferrer";
      enlace.className = "boton";
      enlace.textContent = `Abrir portal oficial (${ficha.aseguradora || "Aseguradora"})`;
      enlacesPortal.append(enlace);
    }
    if (ficha.url_qr) {
      const enlaceQr = document.createElement("a");
      enlaceQr.href = ficha.url_qr;
      enlaceQr.target = "_blank";
      enlaceQr.rel = "noopener noreferrer";
      enlaceQr.className = "boton";
      enlaceQr.textContent = "Abrir enlace del código QR";
      enlacesPortal.append(enlaceQr);
    }
    contenedor.append(enlacesPortal);
  }

  const fichas = document.createElement("div");
  fichas.className = "verificacion-poliza__fichas";
  const campos = ficha.campos_consulta || {};
  const pares = [
    ["Póliza", campos.numero_poliza],
    ["Anexo", campos.anexo],
    ["Certificado", campos.certificado],
    ["Código de seguridad", campos.codigo_seguridad],
    ["NIT tomador", campos.nit_tomador],
  ];
  for (const [rotulo, valor] of pares) {
    if (!valor) continue;
    const btnCopiar = document.createElement("button");
    btnCopiar.type = "button";
    btnCopiar.className = "boton";
    btnCopiar.textContent = `Copiar ${rotulo}: ${valor}`;
    btnCopiar.addEventListener("click", async () => {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(valor).catch(() => {});
      }
      avisoPanel.textContent = `${rotulo} copiado para consultar en el portal.`;
      avisoPanel.className = "aviso";
    });
    fichas.append(btnCopiar);
  }
  for (const variante of ficha.variantes_codigo_seguridad || []) {
    if (variante === campos.codigo_seguridad) continue;
    const btnVar = document.createElement("button");
    btnVar.type = "button";
    btnVar.className = "boton";
    btnVar.textContent = `Variante 0/O: ${variante}`;
    btnVar.addEventListener("click", async () => {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(variante).catch(() => {});
      }
      avisoPanel.textContent = "Variante de código copiada.";
      avisoPanel.className = "aviso";
    });
    fichas.append(btnVar);
  }
  if (fichas.childNodes.length) {
    contenedor.append(fichas);
  }

  const contraste = ficha.contraste_secop || {};
  const rotulosContraste = [
    ["id_garantia_secop", "ID de garantía en SECOP II"],
    ["fecha_entrega_secop", "Fecha de entrega en SECOP II"],
    ["estado_secop_garantias", "Garantías en SECOP II"],
    ["corte_secop_garantias", "Último corte público de garantías"],
    ["proveedor_nombre", "Proveedor registrado"],
    ["proveedor_activo", "Estado del registro"],
    ["proveedor_direccion", "Dirección registrada"],
    ["proveedor_telefono", "Teléfono registrado"],
    ["proveedor_ubicacion", "Ubicación registrada"],
  ];
  const lineas = rotulosContraste.filter(([clave]) => contraste[clave]);
  if (lineas.length) {
    const bloqueContraste = document.createElement("div");
    bloqueContraste.className = "contraste-secop";
    const tituloContraste = document.createElement("p");
    tituloContraste.className = "datos-proceso__rotulo";
    tituloContraste.textContent = "Contraste con SECOP II (datos.gov.co)";
    bloqueContraste.append(tituloContraste);
    for (const [clave, rotulo] of lineas) {
      const linea = document.createElement("p");
      linea.className = "prosa";
      linea.textContent = `${rotulo}: ${contraste[clave]}`;
      bloqueContraste.append(linea);
    }
    contenedor.append(bloqueContraste);
  }

  for (const advertencia of ficha.advertencias || []) {
    const nota = document.createElement("p");
    nota.className = "ayuda";
    nota.textContent = advertencia;
    contenedor.append(nota);
  }
}

function celdaEntrada(valor, alCambiar, tipo = "text") {
  const celda = document.createElement("td");
  const entrada = document.createElement("input");
  entrada.type = tipo;
  entrada.value = valor === null || valor === undefined ? "" : valor;
  entrada.addEventListener("input", () => alCambiar(entrada.value));
  celda.append(entrada);
  return celda;
}

function celdaTextoLargo(valor, alCambiar) {
  const celda = document.createElement("td");
  const area = document.createElement("textarea");
  area.rows = 3;
  area.value = valor || "";
  area.addEventListener("input", () => alCambiar(area.value));
  celda.append(area);
  return celda;
}

const NOMBRES_GRUPO_OBLIGACION = {
  general: "General",
  especifica: "Específica",
  seguridad_salud: "Seguridad y salud (SST)",
  ambiental: "Ambiental",
  siga: "SIGA",
};

export function normalizarTextoSimple(valor) {
  return (valor || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .replace(/\s+/g, " ")
    .trim();
}

function pintarResumenObligaciones() {
  const contenedor = elemento("resumen-obligaciones");
  if (!contenedor || !estado.informe) return;
  contenedor.innerHTML = "";
  const listaInforme = estado.informe.obligaciones || [];
  const listaExpediente =
    (estado.expedienteDatos && estado.expedienteDatos.obligaciones) || [];

  if (!listaInforme.length && !listaExpediente.length) {
    contenedor.hidden = true;
    return;
  }

  const incluidas = listaInforme.filter((o) => o.incluida !== false).length;
  const excluidasManual = listaInforme.length - incluidas;
  const clavesInforme = new Set(listaInforme.map((o) => normalizarTextoSimple(o.texto).slice(0, 80)));
  const omitidasAuto = listaExpediente.filter(
    (o) => !clavesInforme.has(normalizarTextoSimple(o.texto).slice(0, 80))
  );

  const porDocumento = new Map();
  for (const ob of listaInforme) {
    if (!ob.origen || !ob.origen.documento) continue;
    const actual = porDocumento.get(ob.origen.documento) || {
      documento: ob.origen.documento,
      paginas: new Set(),
      cuenta: 0,
    };
    actual.cuenta += 1;
    if (ob.origen.pagina) actual.paginas.add(ob.origen.pagina);
    porDocumento.set(ob.origen.documento, actual);
  }

  const resumen = document.createElement("p");
  resumen.className = "prosa";
  const fuentesTexto = Array.from(porDocumento.values())
    .map((f) => {
      const pags = Array.from(f.paginas).sort((a, b) => a - b);
      const rango =
        pags.length > 1
          ? `págs. ${pags[0]}–${pags[pags.length - 1]}`
          : pags.length === 1
          ? `pág. ${pags[0]}`
          : "sin página";
      return `${f.documento} (${rango})`;
    })
    .join(" · ");

  resumen.textContent =
    `Se incluyen ${incluidas} de ${listaInforme.length} obligaciones en el informe Word` +
    (excluidasManual ? ` (${excluidasManual} desmarcadas manualmente)` : "") +
    (fuentesTexto ? `. Fuente principal: ${fuentesTexto}.` : ".");
  contenedor.append(resumen);

  if (omitidasAuto.length) {
    const detalle = document.createElement("details");
    detalle.className = "obligaciones-excluidas";
    const sumario = document.createElement("summary");
    sumario.textContent =
      omitidasAuto.length === 1
        ? "1 cláusula del documento no se cargó por decir expresamente que no aplica (ver detalle)"
        : `${omitidasAuto.length} cláusulas del documento no se cargaron por decir expresamente que no aplican (ver detalle)`;
    detalle.append(sumario);

    const lista = document.createElement("ul");
    for (const ob of omitidasAuto) {
      const item = document.createElement("li");
      const textoItem = document.createElement("span");
      textoItem.textContent = ob.texto + " ";
      item.append(textoItem);
      const enlace = crearEnlaceOrigen(ob.origen, "celda-obligacion__origen");
      if (enlace) item.append(enlace);
      lista.append(item);
    }
    detalle.append(lista);
    contenedor.append(detalle);
  }

  contenedor.hidden = false;
}

function obligacionCoincideConFiltros(ob, filtro, textoBusqueda) {
  if (filtro === "excluidas" && ob.incluida !== false) return false;
  if (filtro && filtro !== "excluidas" && (ob.grupo || "general") !== filtro) return false;
  if (textoBusqueda) {
    const grupoNombre = NOMBRES_GRUPO_OBLIGACION[ob.grupo || "general"] || "General";
    const docNombre = (ob.origen && ob.origen.documento) || "";
    const acumulado = normalizarTextoSimple(
      `${ob.texto || ""} ${ob.actividad || ""} ${ob.evidencia || ""} ${grupoNombre} ${docNombre}`
    );
    if (!acumulado.includes(textoBusqueda)) return false;
  }
  return true;
}

export function pintarObligaciones() {
  const cuerpo = elemento("obligaciones");
  cuerpo.innerHTML = "";
  estado.informe.obligaciones = estado.informe.obligaciones || [];
  pintarResumenObligaciones();

  const filtro = (elemento("filtro-grupo-obligaciones")?.value || "").trim();
  const textoBusqueda = normalizarTextoSimple(
    estado.filtroObligacionesTexto || elemento("filtro-texto-obligaciones")?.value || ""
  );
  const visibles = estado.informe.obligaciones.filter((ob) =>
    obligacionCoincideConFiltros(ob, filtro, textoBusqueda)
  );

  const resumenOb = elemento("resumen-filtro-obligaciones");
  if (resumenOb) {
    const totalOb = estado.informe.obligaciones.length;
    resumenOb.textContent = totalOb
      ? `Mostrando ${visibles.length} de ${totalOb} obligaciones`
      : "";
  }

  for (const obligacion of visibles) {
    const incluida = obligacion.incluida !== false;
    const fila = cuerpo.insertRow();
    if (!incluida) {
      fila.classList.add("fila--excluida");
    } else if (obligacion.resaltado === "por_confirmar") {
      fila.classList.add("fila--por-confirmar");
    } else if (obligacion.resaltado === "eliminar_ejemplo") {
      fila.classList.add("fila--eliminar-ejemplo");
    }

    const celdaIncluir = fila.insertCell();
    celdaIncluir.className = "celda-incluir";
    const etiquetaCheck = document.createElement("label");
    etiquetaCheck.className = "opcion-incluir";
    const casilla = document.createElement("input");
    casilla.type = "checkbox";
    casilla.checked = incluida;
    casilla.setAttribute(
      "aria-label",
      `Incluir obligación ${obligacion.numero || ""} en el informe Word`
    );
    casilla.addEventListener("change", () => {
      obligacion.incluida = casilla.checked;
      obligacion.motivo_exclusion = casilla.checked
        ? ""
        : "Excluida por el supervisor antes de generar el informe.";
      pintarObligaciones();
      pintarTrazabilidadInforme();
      actualizarResumenMenu();
    });
    const textoCheck = document.createElement("span");
    textoCheck.textContent = incluida ? "Sí" : "No";
    etiquetaCheck.append(casilla, textoCheck);
    celdaIncluir.append(etiquetaCheck);

    const celdaTexto = fila.insertCell();
    celdaTexto.className = "celda-obligacion";
    const cabeceraOb = document.createElement("div");
    cabeceraOb.className = "celda-obligacion__meta";
    const insigniaGrupo = document.createElement("span");
    insigniaGrupo.className = "etiqueta-grupo-obligacion";
    insigniaGrupo.textContent =
      NOMBRES_GRUPO_OBLIGACION[obligacion.grupo || "general"] || "General";
    cabeceraOb.append(insigniaGrupo);
    if (!incluida) {
      const insigniaExcluida = document.createElement("span");
      insigniaExcluida.className = "etiqueta-excluida";
      insigniaExcluida.textContent = "Excluida del informe Word";
      cabeceraOb.append(insigniaExcluida);
    } else if (obligacion.resaltado === "por_confirmar") {
      const botonConfirmar = document.createElement("button");
      botonConfirmar.type = "button";
      botonConfirmar.className = "boton boton--compacto boton--confirmar-fila";
      botonConfirmar.textContent = "Confirmar texto";
      botonConfirmar.addEventListener("click", () => {
        obligacion.resaltado = "ninguno";
        marcarCambiosSinGuardar(true);
        pintarObligaciones();
      });
      cabeceraOb.append(botonConfirmar);
    }
    celdaTexto.append(cabeceraOb);

    const parrafoObligacion = document.createElement("div");
    if (obligacion.origen) {
      parrafoObligacion.textContent = obligacion.texto;
      celdaTexto.append(parrafoObligacion);
      const origenObligacion = crearEnlaceOrigen(obligacion.origen, "celda-obligacion__origen");
      if (origenObligacion) {
        celdaTexto.append(origenObligacion);
      }
    } else {
      const areaTextoOb = document.createElement("textarea");
      areaTextoOb.rows = 2;
      areaTextoOb.placeholder = "Describe la obligación del contrato…";
      areaTextoOb.value = obligacion.texto || "";
      areaTextoOb.addEventListener("input", () => {
        obligacion.texto = areaTextoOb.value;
      });
      celdaTexto.append(areaTextoOb);
      const notaManual = document.createElement("span");
      notaManual.className = "celda-obligacion__origen";
      notaManual.textContent = "Agregada manualmente por el supervisor (sin cita en PDF)";
      celdaTexto.append(notaManual);
    }

    const limpiarResaltado = () => {
      obligacion.resaltado = "ninguno";
      fila.classList.remove("fila--por-confirmar", "fila--eliminar-ejemplo");
    };
    fila.append(
      celdaTextoLargo(obligacion.actividad, (v) => {
        obligacion.actividad = v;
        limpiarResaltado();
      })
    );
    fila.append(
      celdaTextoLargo(obligacion.evidencia, (v) => {
        obligacion.evidencia = v;
        limpiarResaltado();
      })
    );
  }
  if (!visibles.length) {
    const fila = cuerpo.insertRow();
    const celda = fila.insertCell();
    celda.colSpan = 4;
    celda.textContent = estado.informe.obligaciones.length
      ? "Ninguna obligación coincide con ese filtro."
      : "No se encontraron obligaciones en los estudios previos. Revisa la clasificación de ese documento.";
  }
  actualizarResumenMenu();
}

export async function aplicarBorradorCompleto() {
  if (!estado.analisis) return;
  const boton = elemento("boton-borrador-completo");
  boton.disabled = true;
  mostrarAviso("aviso-eventuales", "Completando borrador guiado…");
  try {
    const datos = await pedir(`/api/analisis/${estado.analisis}/borrador-completo`, {
      method: "POST",
    });
    if (datos.informe) {
      estado.informe = datos.informe;
    }
    estado.hallazgos = datos.hallazgos || estado.hallazgos;
    estado.cobertura = datos.cobertura || estado.cobertura;
    pintarInforme();
    pintarHallazgos();
    pintarFuentes();
    pintarPlanAccion(estado.cobertura);
    pintarPendientes(datos.pendientes);
    mostrarAviso(
      "aviso-eventuales",
      "Borrador completo actualizado. Revisa en amarillo los campos por confirmar o pendientes de soporte, y en turquesa el aviso SIGA si aplica."
    );
  } catch (error) {
    mostrarAviso("aviso-eventuales", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

export function confirmarObligacionesVisibles() {
  if (!estado.informe) return;
  const filtro = (elemento("filtro-grupo-obligaciones")?.value || "").trim();
  const textoBusqueda = normalizarTextoSimple(
    estado.filtroObligacionesTexto || elemento("filtro-texto-obligaciones")?.value || ""
  );
  let confirmadas = 0;
  for (const ob of estado.informe.obligaciones || []) {
    if (ob.incluida === false) continue;
    if (!obligacionCoincideConFiltros(ob, filtro, textoBusqueda)) continue;
    if (ob.resaltado === "por_confirmar") {
      ob.resaltado = "ninguno";
      confirmadas += 1;
    }
  }
  if (!confirmadas) {
    mostrarAviso("aviso-eventuales", "No había borradores amarillos pendientes en esta vista.");
    return;
  }
  marcarCambiosSinGuardar(true);
  pintarObligaciones();
  mostrarAviso(
    "aviso-eventuales",
    confirmadas === 1
      ? "Se confirmó 1 borrador de obligación."
      : `Se confirmaron ${confirmadas} borradores de obligaciones.`
  );
}

export function parsearMontoLocal(valor) {
  if (valor === null || valor === undefined || valor === "") return null;
  const limpio = String(valor)
    .replace(/\$/g, "")
    .replace(/COP/gi, "")
    .replace(/\s+/g, "")
    .trim();
  if (!limpio) return null;
  let normalizado = limpio;
  if (normalizado.includes(".") && normalizado.includes(",")) {
    normalizado = normalizado.replace(/\./g, "").replace(",", ".");
  } else if (/^\d{1,3}(?:\.\d{3})+$/.test(normalizado)) {
    normalizado = normalizado.replace(/\./g, "");
  } else {
    normalizado = normalizado.replace(",", ".");
  }
  const numero = Number(normalizado);
  return Number.isFinite(numero) ? numero : null;
}

export function recalcularAvanceLocal() {
  if (!estado.informe) return;
  const valorContrato =
    parsearMontoLocal(estado.informe.valor_actual && estado.informe.valor_actual.valor) ??
    parsearMontoLocal(estado.informe.valor_inicial && estado.informe.valor_inicial.valor);
  let acumulado = 0;
  for (const registro of estado.informe.avance_financiero || []) {
    const facturado = parsearMontoLocal(registro.valor_facturado);
    if (facturado === null) continue;
    acumulado += facturado;
    registro.valor_ejecutado = String(Math.round(acumulado * 100) / 100);
    if (valorContrato !== null && valorContrato > 0) {
      const saldoActual = Math.round((valorContrato - acumulado) * 100) / 100;
      const pct = Math.round((acumulado / valorContrato) * 10000) / 100;
      registro.saldo = String(saldoActual);
      registro.porcentaje = pct.toFixed(2);
    }
  }
  pintarAvance();
}

export function pintarAvance() {
  const cuerpo = elemento("avance");
  cuerpo.innerHTML = "";
  estado.informe.avance_financiero = estado.informe.avance_financiero || [];
  estado.informe.avance_financiero.forEach((registro, indice) => {
    const fila = cuerpo.insertRow();
    fila.append(celdaEntrada(registro.fecha, (v) => (registro.fecha = v), "date"));
    fila.append(celdaEntrada(registro.numero_factura, (v) => (registro.numero_factura = v)));
    const celdaFacturado = celdaEntrada(registro.valor_facturado, (v) => {
      registro.valor_facturado = v;
    });
    const entradaFacturado = celdaFacturado.querySelector("input");
    if (entradaFacturado) {
      entradaFacturado.addEventListener("change", () => recalcularAvanceLocal());
    }
    fila.append(celdaFacturado);
    fila.append(celdaEntrada(registro.valor_ejecutado, (v) => (registro.valor_ejecutado = v)));
    fila.append(celdaEntrada(registro.saldo, (v) => (registro.saldo = v)));
    fila.append(celdaEntrada(registro.porcentaje, (v) => (registro.porcentaje = v)));
    const celdaAccion = fila.insertCell();
    const botonQuitar = document.createElement("button");
    botonQuitar.type = "button";
    botonQuitar.className = "boton boton--compacto";
    botonQuitar.textContent = "Quitar";
    botonQuitar.addEventListener("click", () => {
      estado.informe.avance_financiero.splice(indice, 1);
      marcarCambiosSinGuardar(true);
      recalcularAvanceLocal();
      actualizarResumenMenu();
    });
    celdaAccion.append(botonQuitar);
  });
}

export function pintarSeguridadSocial() {
  const contenedor = elemento("seguridad-social");
  contenedor.innerHTML = "";
  estado.informe.seguridad_social = estado.informe.seguridad_social || [];
  estado.informe.seguridad_social.forEach((aporte, indice) => {
    const campos = document.createElement("div");
    campos.className = "campos";
    campos.append(
      campoSimple("Conceptos", aporte.conceptos, (v) => (aporte.conceptos = v)),
      campoSimple("Periodo reportado", aporte.periodo, (v) => (aporte.periodo = v)),
      campoSimple("Planilla", aporte.planilla, (v) => (aporte.planilla = v)),
      campoSimple("Fecha de pago", aporte.fecha_pago, (v) => (aporte.fecha_pago = v || null), "date")
    );
    const quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "boton";
    quitar.textContent = "Quitar periodo";
    quitar.addEventListener("click", () => {
      estado.informe.seguridad_social.splice(indice, 1);
      marcarCambiosSinGuardar(true);
      pintarSeguridadSocial();
      actualizarResumenMenu();
    });
    campos.append(quitar);
    contenedor.append(campos);
  });
}

function pintarSiga() {
  const contenedor = elemento("campo-siga");
  const nodo = elemento("obligaciones-siga");
  if (!contenedor || !nodo) return;
  const lineas = estado.informe.obligaciones_siga || [];
  const resaltados = estado.informe.resaltado_siga || [];
  nodo.value = lineas.join("\n");
  contenedor.classList.toggle(
    "campo--eliminar-ejemplo",
    resaltados.includes("eliminar_ejemplo")
  );
  nodo.oninput = () => {
    const editadas = nodo.value
      .split(/\r?\n/)
      .map((linea) => linea.trim())
      .filter(Boolean);
    estado.informe.obligaciones_siga = editadas;
    estado.informe.resaltado_siga = editadas.map(() => "ninguno");
    contenedor.classList.remove("campo--eliminar-ejemplo");
  };
}

function pintarCierre() {
  const asignaciones = [
    ["multas", "multas_y_sanciones", null],
    ["justificacion", "justificacion_modificacion", null],
    ["certificacion", "certificacion", null],
    ["observaciones", "observaciones", "resaltado_observaciones"],
    ["constancia", "constancia_firma", "resaltado_constancia"],
    ["elaboro", "elaboro", null],
  ];
  for (const [id, clave, claveResaltado] of asignaciones) {
    const nodo = elemento(id);
    const contenedor = nodo.closest(".campo");
    nodo.value = estado.informe[clave] || "";
    if (contenedor && claveResaltado) {
      contenedor.classList.toggle(
        "campo--pendiente",
        estado.informe[claveResaltado] === "por_confirmar"
      );
    }
    nodo.oninput = () => {
      estado.informe[clave] = nodo.value;
      if (claveResaltado) {
        estado.informe[claveResaltado] = "ninguno";
        if (contenedor) contenedor.classList.remove("campo--pendiente");
      }
    };
  }
  const nodoAntecedentes = elemento("antecedentes-verificados");
  if (nodoAntecedentes) {
    nodoAntecedentes.value = (estado.informe.antecedentes_verificados || []).join("\n");
    nodoAntecedentes.oninput = () => {
      estado.informe.antecedentes_verificados = nodoAntecedentes.value
        .split(/\r?\n/)
        .map((linea) => linea.trim())
        .filter(Boolean);
    };
  }
  estado.informe.firmas = estado.informe.firmas || [];
  const supervisor = elemento("firma-supervisor");
  const apoyo = elemento("firma-apoyo");
  supervisor.value = (estado.informe.firmas[0] || {}).nombre || "";
  apoyo.value = (estado.informe.firmas[1] || {}).nombre || "";
  supervisor.oninput = () => {
    estado.informe.firmas[0] = {
      nombre: supervisor.value,
      rol: "Supervisor(a) del contrato",
    };
  };
  apoyo.oninput = () => {
    estado.informe.firmas[1] = {
      nombre: apoyo.value || "N/A",
      rol: "Apoyo a la supervisión",
    };
  };
}

function indiceFocoObligaciones() {
  const activo = document.activeElement;
  const cuerpo = elemento("obligaciones");
  if (!activo || !cuerpo || !cuerpo.contains(activo)) return null;
  const fila = activo.closest("tr");
  if (!fila) return null;
  const filas = Array.from(cuerpo.rows);
  const indiceFila = filas.indexOf(fila);
  const campos = Array.from(fila.querySelectorAll("textarea, input"));
  const indiceCampo = campos.indexOf(activo);
  if (indiceFila < 0 || indiceCampo < 0) return null;
  return { indiceFila, indiceCampo };
}

function restaurarFocoObligaciones(posicion) {
  if (!posicion) return;
  const cuerpo = elemento("obligaciones");
  const fila = cuerpo && cuerpo.rows[posicion.indiceFila];
  if (!fila) return;
  const campos = fila.querySelectorAll("textarea, input");
  const destino = campos[posicion.indiceCampo];
  if (destino) destino.focus({ preventScroll: true });
}

function sincronizarInformeGuardado(datos) {
  if (!datos || !datos.informe) return;
  const focoPrevio = indiceFocoObligaciones();
  guardarBitacora(datos);
  estado.informe = datos.informe;
  pintarCamposGenerales();
  pintarObligaciones();
  if (document.activeElement !== elemento("obligaciones-siga")) {
    pintarSiga();
  }
  pintarAvance();
  pintarModificacion();
  pintarCierre();
  restaurarFocoObligaciones(focoPrevio);
}

function pintarPendientes(pendientes) {
  const lista = elemento("pendientes");
  lista.innerHTML = "";
  const faltantes =
    pendientes ||
    ROTULOS_GENERALES.filter(([clave]) => {
      const campo = estado.informe[clave] || {};
      return !campo.valor || campo.resaltado === "por_confirmar";
    }).map(([, rotulo]) => rotulo);
  texto(elemento("conteo-pendientes"), faltantes.length);
  actualizarResumenMenu();
  if (!faltantes.length) {
    lista.hidden = true;
    return;
  }
  const titulo = document.createElement("li");
  titulo.textContent = "Campos sin diligenciar que saldrán marcados en el informe:";
  lista.append(titulo);
  for (const rotulo of faltantes) {
    const item = document.createElement("li");
    item.textContent = rotulo;
    lista.append(item);
  }
  lista.hidden = false;
}

export async function guardarInforme() {
  if (!estado.analisis) return;
  cancelarAutoguardado();
  const boton = elemento("boton-guardar");
  const teniaFoco = document.activeElement === boton;
  boton.disabled = true;
  mostrarAviso("aviso-informe", "Guardando y volviendo a aplicar las reglas…");
  try {
    const datos = await pedir(`/api/analisis/${estado.analisis}/informe`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        informe: estado.informe,
        version_esperada: estado.versionContrato || undefined,
      }),
    });
    if (datos.version) estado.versionContrato = Number(datos.version) || estado.versionContrato;
    sincronizarInformeGuardado(datos);
    estado.hallazgos = datos.hallazgos || [];
    const conteo = datos.conteo_efectivo || datos.conteo_severidad || {};
    texto(elemento("conteo-alta"), conteo.alta || 0);
    texto(elemento("conteo-media"), conteo.media || 0);
    texto(elemento("conteo-informativa"), conteo.informativa || 0);
    estado.cobertura = datos.cobertura || estado.cobertura;
    verificarResolucionHallazgoActivo(estado.hallazgos);
    pintarFuentes();
    pintarPlanAccion(estado.cobertura);
    pintarHallazgos();
    pintarPendientes(datos.pendientes);
    marcarCambiosSinGuardar(false);
    mostrarAviso("aviso-informe", "Informe guardado y reglas aplicadas de nuevo.");
    cargarHistorico();
  } catch (error) {
    mostrarAviso("aviso-informe", error.message, true);
  } finally {
    boton.disabled = false;
    if (teniaFoco && document.activeElement === document.body) {
      boton.focus({ preventScroll: true });
    }
  }
}

function nombreArchivoDescarga(prefijo) {
  const identificador = (
    (estado.expedienteDatos && estado.expedienteDatos.numero_proceso) ||
    (estado.informe && estado.informe.numero_contrato && estado.informe.numero_contrato.valor) ||
    ""
  )
    .trim()
    .replace(/[/\\:*?"<>|]+/g, "-");
  return identificador ? `${prefijo} ${identificador}.docx` : `${prefijo}.docx`;
}

export async function generarInforme(tipo = "final") {
  if (!estado.analisis) return;
  const esAdicion = tipo === "adicion";
  const boton = elemento(esAdicion ? "boton-generar-adicion" : "boton-generar");
  const otroBoton = elemento(esAdicion ? "boton-generar" : "boton-generar-adicion");
  const teniaFoco = document.activeElement === boton;
  if (boton) boton.disabled = true;
  if (otroBoton) otroBoton.disabled = true;
  const etiqueta = esAdicion ? "informe de adición" : "informe final / de pago";
  mostrarAviso("aviso-informe", `Guardando los cambios y generando el ${etiqueta}…`);
  try {
    const datos = await pedir(`/api/analisis/${estado.analisis}/informe`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        informe: estado.informe,
        version_esperada: estado.versionContrato || undefined,
      }),
    });
    if (datos.version) estado.versionContrato = Number(datos.version) || estado.versionContrato;
    sincronizarInformeGuardado(datos);
    marcarCambiosSinGuardar(false);
    if (datos && datos.pendientes) {
      pintarPendientes(datos.pendientes);
    }
    const respuesta = await fetch(
      `/api/analisis/${estado.analisis}/informe.docx?tipo=${encodeURIComponent(tipo)}`,
      { method: "POST" }
    );
    if (!respuesta.ok) throw new Error(`No se pudo generar el ${etiqueta} (${respuesta.status}).`);
    const prefijo = esAdicion ? "Informe de adicion GCCON-F-031" : "Informe final GCCON-F-031";
    descargar(await respuesta.blob(), nombreArchivoDescarga(prefijo));
    mostrarAviso("aviso-informe", `Se descargó el ${etiqueta}. Revísalo antes de firmarlo.`);
  } catch (error) {
    mostrarAviso("aviso-informe", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
    if (otroBoton) otroBoton.disabled = false;
    if (teniaFoco && boton && document.activeElement === document.body) {
      boton.focus({ preventScroll: true });
    }
  }
}

export async function descargarAnexo() {
  if (!estado.analisis) return;
  const boton = elemento("boton-anexo");
  boton.disabled = true;
  mostrarAviso("aviso-informe", "Generando el anexo con los hallazgos…");
  try {
    const respuesta = await fetch(`/api/analisis/${estado.analisis}/analisis.docx`, {
      method: "POST",
    });
    if (!respuesta.ok) throw new Error(`No se pudo generar el anexo (${respuesta.status}).`);
    descargar(await respuesta.blob(), nombreArchivoDescarga("Anexo de analisis"));
    mostrarAviso("aviso-informe", "Anexo generado.");
  } catch (error) {
    mostrarAviso("aviso-informe", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

export async function descargarItemsExcel() {
  if (!estado.analisis) {
    mostrarAviso("aviso-informe", "Abre un contrato analizado antes de descargar los ítems.", true);
    return;
  }
  const boton = elemento("informe-btn-items-xlsx");
  if (boton) boton.disabled = true;
  mostrarAviso("aviso-informe", "Generando el reporte en Excel de ítems del contrato…");
  try {
    const respuesta = await fetch(`/api/analisis/${encodeURIComponent(estado.analisis)}/items.xlsx`);
    if (!respuesta.ok) throw new Error(`No se pudo generar el reporte de ítems (${respuesta.status}).`);
    descargar(await respuesta.blob(), `${nombreArchivoDescarga("Items del contrato").replace(/\.docx$/i, "")}.xlsx`);
    mostrarAviso("aviso-informe", "Reporte Excel de ítems descargado.");
  } catch (error) {
    mostrarAviso("aviso-informe", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

export function asegurarDetalleModificacion() {
  if (!estado.informe) return null;
  if (!estado.informe.detalle_modificacion) {
    estado.informe.detalle_modificacion = {
      activa: false,
      tipo: "adicion_valor",
      estado_tramite: "solicitud_previa",
      area_solicitante: "",
      dependencia_cargo: "",
      necesidad_tecnica: "",
      fundamento_sectorial: "",
      acuerdo_contratista: true,
      conserva_condiciones: true,
      no_altera_objeto: true,
      dias_adicionales: 0,
      nueva_fecha_terminacion: null,
      fecha_suspension: null,
      fecha_reinicio: null,
      valor_modificacion: null,
      clausula_anterior: "",
      clausula_nueva: "",
      cesionario_nombre: "",
      cesionario_documento: "",
      fuente_presupuestal: "",
      items: [],
      notas_adicionales: "",
    };
  }
  return estado.informe.detalle_modificacion;
}

function definicionModificacionActual(tipo) {
  const lista = (estado.catalogo && estado.catalogo.modificaciones) || [];
  return lista.find((m) => m.tipo === tipo) || null;
}

function formatearPesosLocal(numero) {
  if (numero === null || numero === undefined || Number.isNaN(Number(numero))) return "—";
  const valor = Number(numero);
  const signo = valor < 0 ? "-" : "";
  const entero = Math.round(Math.abs(valor));
  return `${signo}$${entero.toLocaleString("es-CO")}`;
}

function pintarGuiaModificacion(tipo) {
  const caja = elemento("modificacion-guia");
  if (!caja) return;
  const def = definicionModificacionActual(tipo);
  if (!def) {
    caja.innerHTML = "";
    return;
  }
  caja.innerHTML = "";
  const titulo = document.createElement("strong");
  titulo.textContent = `${def.nombre}: `;
  const desc = document.createElement("span");
  desc.textContent = def.resumen;
  const lista = document.createElement("ul");
  for (const cambio of def.cambios_esperados || []) {
    const li = document.createElement("li");
    li.textContent = cambio;
    lista.append(li);
  }
  caja.append(titulo, desc, lista);
}

function pintarSelectorItemsContrato() {
  const selector = elemento("modificacion-item-contrato");
  if (!selector) return;
  selector.innerHTML = "";
  const items = (estado.expedienteDatos && estado.expedienteDatos.items) || [];
  if (!items.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Sin ítems extraídos del estudio de mercado";
    selector.append(opt);
    return;
  }
  for (const item of items) {
    const opt = document.createElement("option");
    opt.value = String(item.numero);
    const vu = item.precio_unitario_adjudicado || "";
    const sufijo = vu ? ` (${formatearPesosLocal(vu)})` : "";
    opt.textContent = `${item.numero}. ${(item.descripcion || "").slice(0, 75)}${sufijo}`;
    selector.append(opt);
  }
}

export function pintarTablaItemsModificacion() {
  const cuerpo = elemento("modificacion-items-cuerpo");
  const det = asegurarDetalleModificacion();
  if (!cuerpo || !det) return;
  cuerpo.innerHTML = "";
  det.items = det.items || [];
  det.items.forEach((item, indice) => {
    const fila = cuerpo.insertRow();
    fila.append(
      celdaEntrada(item.numero, (v) => {
        item.numero = Number(v) || 0;
        pintarDiagnosticoModificacionLocal();
      }, "number")
    );
    fila.append(
      celdaEntrada(item.descripcion, (v) => {
        item.descripcion = v;
      })
    );
    fila.append(
      celdaEntrada(item.unidad, (v) => {
        item.unidad = v;
      })
    );
    const tdIni = fila.insertCell();
    tdIni.textContent = item.cantidad_inicial ? String(item.cantidad_inicial) : "0";
    fila.append(
      celdaEntrada(item.cantidad_modificada, (v) => {
        item.cantidad_modificada = v || "0";
        pintarTablaItemsModificacion();
        pintarDiagnosticoModificacionLocal();
      }, "number")
    );
    fila.append(
      celdaEntrada(item.valor_unitario ?? "", (v) => {
        item.valor_unitario = v === "" ? null : v;
        pintarTablaItemsModificacion();
        pintarDiagnosticoModificacionLocal();
      })
    );
    const cantNum = parsearMontoLocal(item.cantidad_modificada) ?? 0;
    const vuNum = parsearMontoLocal(item.valor_unitario);
    const subNum = vuNum !== null ? cantNum * vuNum : parsearMontoLocal(item.subtotal_declarado) ?? 0;
    const tdSub = fila.insertCell();
    tdSub.textContent = formatearPesosLocal(subNum);
    const tdNota = fila.insertCell();
    tdNota.textContent = [item.origen_solicitud, item.observacion].filter(Boolean).join(" · ") || "—";
    const tdAcc = fila.insertCell();
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "boton boton--compacto";
    btn.textContent = "Quitar";
    btn.addEventListener("click", () => {
      det.items.splice(indice, 1);
      marcarCambiosSinGuardar(true);
      pintarTablaItemsModificacion();
      pintarDiagnosticoModificacionLocal();
    });
    tdAcc.append(btn);
  });
}

const NOMBRE_ACCION_BITACORA = {
  items_cargados: "Materiales cargados",
  soporte_agregado: "Soporte de la modificación",
  soporte_eliminado: "Soporte eliminado",
  documento_agregado: "Documento del expediente",
  modificacion_aplicada: "Modificación aplicada al informe",
  advertencia_resuelta: "Advertencia revisada",
};

const NOMBRE_PAPEL_FUENTE = {
  solicitud: "Solicitud de materiales",
  factura: "Factura",
  cotizacion: "Cotización",
  soporte: "Soporte",
  documento: "Documento del expediente",
};

const NOMBRE_SEVERIDAD_ADVERTENCIA = {
  alta: "Alta",
  media: "Media",
  informativa: "Informativa",
};

const NOMBRE_ESTADO_ADVERTENCIA = {
  vigente: "Sin resolver",
  atendida: "Atendida",
  aceptada: "Aceptada con constancia",
};

const NOMBRE_CATEGORIA_ADVERTENCIA = {
  parseo: "Lectura de archivos",
  tope_legal: "Tope legal",
  presupuesto: "Respaldo presupuestal",
  precio: "Precios",
  redondeo: "Aritmética de la solicitud",
  duplicidad: "Duplicidad entre áreas",
  facturacion: "Facturación",
  plazo: "Plazo",
  garantia: "Garantías",
};

export function guardarBitacora(datos) {
  if (!datos) return;
  if (datos.bitacora) {
    estado.bitacora = {
      asientos: datos.bitacora.asientos || [],
      advertencias: datos.bitacora.advertencias || [],
      fuentes: datos.bitacora.fuentes || [],
    };
  }
  if (datos.integridad) {
    estado.integridad = datos.integridad;
  }
}

function formatearInstante(iso) {
  if (!iso) return "—";
  const fecha = new Date(iso);
  if (Number.isNaN(fecha.getTime())) return String(iso);
  return fecha.toLocaleString("es-CO", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function celdaHuella(fila, valor) {
  const celda = fila.insertCell();
  if (!valor) {
    celda.textContent = "—";
    return celda;
  }
  const codigo = document.createElement("code");
  codigo.className = "huella";
  codigo.textContent = valor;
  celda.append(codigo);
  return celda;
}

function pintarReferenciaOriginalModificacion() {
  const contenedor = elemento("modificacion-referencia-contenido");
  const insignia = elemento("insignia-mod-referencia");
  if (!contenedor) return;
  contenedor.replaceChildren();

  const carpeta = estado.carpeta || estado.expediente;
  const docs = estado.documentos || [];
  const tiposCotizacion = new Set(["cotizacion", "estudio_mercado", "analisis_sector"]);
  const tiposFactura = new Set(["factura", "acta_recibo"]);

  const cotizaciones = docs.filter((d) => tiposCotizacion.has(d.tipo));
  const facturasDocs = docs.filter((d) => tiposFactura.has(d.tipo));
  const facturasDatos = (estado.expedienteDatos && estado.expedienteDatos.facturas) || [];
  const modsPrevias = (estado.expedienteDatos && estado.expedienteDatos.modificaciones) || [];

  const totalOrig = cotizaciones.length + facturasDocs.length;
  if (insignia) {
    insignia.textContent = totalOrig
      ? `${cotizaciones.length} cotiz./mercado · ${facturasDocs.length} facturas/actas`
      : "Sin soportes originales";
  }

  const crearSubtarjeta = (titulo, descripcion, listaDocs, vacioTexto, extraHtml = null) => {
    const bloque = document.createElement("article");
    bloque.className = "mod-subtarjeta";
    const h = document.createElement("h5");
    h.textContent = titulo;
    const p = document.createElement("p");
    p.className = "ayuda";
    p.textContent = descripcion;
    bloque.append(h, p);

    if (!listaDocs.length && !extraHtml) {
      const vacio = document.createElement("p");
      vacio.className = "nota-fuente";
      vacio.textContent = vacioTexto;
      bloque.append(vacio);
      return bloque;
    }

    if (listaDocs.length) {
      const ul = document.createElement("ul");
      ul.className = "mod-ref-lista";
      for (const doc of listaDocs) {
        const li = document.createElement("li");
        li.className = "mod-ref-item";
        const info = document.createElement("div");
        info.className = "mod-ref-item__info";
        const nom = document.createElement("strong");
        nom.textContent = doc.nombre;
        const tipo = document.createElement("span");
        tipo.className = "doc-chip__tipo";
        tipo.textContent = (doc.tipo || "").replace(/_/g, " ");
        info.append(nom, tipo);
        li.append(info);

        if (carpeta) {
          const acc = document.createElement("div");
          acc.className = "contrato-acciones";
          const btnVer = document.createElement("button");
          btnVer.type = "button";
          btnVer.className = "boton boton--compacto";
          btnVer.textContent = "Vista previa";
          btnVer.addEventListener("click", () => {
            estado.carpeta = carpeta;
            asegurarDocumentoVisual(doc);
            abrirVisor(doc.nombre, 1);
          });
          acc.append(
            btnVer,
            crearEnlaceDescarga(
              urlArchivoExpediente(carpeta, doc.nombre, { descargar: true }),
              doc.nombre
            )
          );
          li.append(acc);
        }
        ul.append(li);
      }
      bloque.append(ul);
    }
    if (extraHtml) bloque.append(extraHtml);
    return bloque;
  };

  let resumenExtraFacturas = null;
  if (facturasDatos.length && !facturasDocs.length) {
    const ulF = document.createElement("ul");
    ulF.className = "mod-ref-lista";
    for (const fac of facturasDatos) {
      const li = document.createElement("li");
      li.className = "mod-ref-item";
      const info = document.createElement("span");
      info.textContent = `Factura ${fac.numero || "s/n"} · ${formatearPesosLocal(fac.valor)}${fac.fecha ? ` (${fac.fecha})` : ""}`;
      li.append(info);
      ulF.append(li);
    }
    resumenExtraFacturas = ulF;
  }

  contenedor.append(
    crearSubtarjeta(
      "Cotizaciones y estudio de mercado originales",
      "Soportes previos del proceso con los precios unitarios iniciales.",
      cotizaciones,
      "No hay archivos clasificados como cotización o estudio de mercado en este expediente."
    ),
    crearSubtarjeta(
      "Facturas y actas originales",
      "Facturas previas a la modificación y actas de recibo registradas.",
      facturasDocs,
      "Todavía no hay facturas originales cargadas en el expediente.",
      resumenExtraFacturas
    )
  );

  if (modsPrevias.length) {
    const cardPrev = document.createElement("article");
    cardPrev.className = "mod-subtarjeta mod-subtarjeta--completa";
    const h = document.createElement("h5");
    h.textContent = `Adiciones o modificaciones previas formalizadas (${modsPrevias.length})`;
    const ul = document.createElement("ul");
    ul.className = "mod-ref-lista";
    for (const m of modsPrevias) {
      const li = document.createElement("li");
      li.className = "mod-ref-item";
      const partes = [m.tipo || "Modificación"];
      if (m.valor) partes.push(formatearPesosLocal(m.valor));
      if (m.dias_adicionales) partes.push(`${m.dias_adicionales} días`);
      if (m.fecha) partes.push(m.fecha);
      li.textContent = partes.join(" · ");
      ul.append(li);
    }
    cardPrev.append(h, ul);
    contenedor.append(cardPrev);
  }
}

function pintarFuentesModificacion() {
  const cuerpo = elemento("modificacion-fuentes-cuerpo");
  const botonZip = elemento("boton-mod-descargar-zip");
  const botonLimpiar = elemento("boton-mod-limpiar-soportes");
  if (!cuerpo) return;
  cuerpo.replaceChildren();
  const fuentes = estado.bitacora.fuentes || [];
  const hayDescargables = Boolean(
    estado.analisis &&
      fuentes.some((f) => f && f.tipo !== "documento" && f.ruta_relativa)
  );
  const haySoportesMod = Boolean(
    estado.analisis &&
      (fuentes.some((f) => f && f.tipo !== "documento") ||
        (estado.informe &&
          estado.informe.detalle_modificacion &&
          estado.informe.detalle_modificacion.activa))
  );
  if (botonZip) {
    botonZip.hidden = !hayDescargables;
    if (hayDescargables) {
      botonZip.href = `/api/analisis/${encodeURIComponent(estado.analisis)}/modificacion/soportes.zip`;
      botonZip.setAttribute("download", "");
    }
  }
  if (botonLimpiar) {
    botonLimpiar.hidden = !haySoportesMod;
  }
  if (!fuentes.length) {
    const vacio = document.createElement("p");
    vacio.className = "ayuda";
    vacio.textContent =
      "Todavía no hay archivos registrados en esta modificación.";
    cuerpo.append(vacio);
    return;
  }

  for (const fuente of fuentes) {
    const tarjeta = document.createElement("article");
    const tipoPapel = fuente.tipo || "soporte";
    tarjeta.className = `mod-fuente-tarjeta mod-fuente-tarjeta--${tipoPapel}`;

    const cabeza = document.createElement("div");
    cabeza.className = "mod-fuente-tarjeta__cabeza";
    const titulo = document.createElement("strong");
    titulo.className = "mod-fuente-tarjeta__nombre";
    titulo.textContent = fuente.hoja
      ? `${fuente.nombre} · hoja ${fuente.hoja}`
      : fuente.nombre;
    const insignia = document.createElement("span");
    insignia.className = `mod-fuente-tarjeta__papel mod-fuente-tarjeta__papel--${tipoPapel}`;
    insignia.textContent =
      NOMBRE_PAPEL_FUENTE[tipoPapel] || tipoPapel || "Archivo";
    cabeza.append(titulo, insignia);

    const meta = document.createElement("p");
    meta.className = "mod-fuente-tarjeta__meta";
    const partes = [formatearInstante(fuente.cargada)];
    if (Number(fuente.items_aportados) > 0) {
      partes.push(
        `${fuente.items_aportados} ${fuente.items_aportados === 1 ? "ítem" : "ítems"}`
      );
    }
    if (Number(fuente.bytes) > 0) {
      partes.push(formatearBytes(fuente.bytes));
    }
    meta.textContent = partes.join(" · ");

    tarjeta.append(cabeza, meta);

    if (fuente.sha256) {
      const bloqueHuella = document.createElement("p");
      bloqueHuella.className = "mod-fuente-tarjeta__huella";
      const rot = document.createElement("span");
      rot.textContent = "SHA-256: ";
      const codigo = document.createElement("code");
      codigo.className = "huella";
      codigo.textContent = fuente.sha256;
      bloqueHuella.append(rot, codigo);
      tarjeta.append(bloqueHuella);
    }

    const archivoDescarga = nombreArchivoDeFuente(fuente);
    const esDocExpediente = tipoPapel === "documento";
    const carpeta = estado.carpeta || estado.expediente;
    const puedeDescargar =
      archivoDescarga &&
      ((!esDocExpediente && estado.analisis && fuente.ruta_relativa) ||
        (esDocExpediente && carpeta));
    if (puedeDescargar) {
      const acciones = document.createElement("div");
      acciones.className = "contrato-acciones";
      const btnVer = document.createElement("button");
      btnVer.type = "button";
      btnVer.className = "boton boton--compacto";
      btnVer.textContent = "Vista previa";
      btnVer.addEventListener("click", () => {
        if (esDocExpediente) {
          estado.carpeta = carpeta;
          abrirVisor(archivoDescarga, 1, "vista", { origen: "expediente" });
        } else {
          abrirVisor(archivoDescarga, 1, "vista", {
            origen: "modificacion",
            analisisId: estado.analisis,
          });
        }
      });
      const urlDesc = esDocExpediente
        ? urlArchivoExpediente(carpeta, archivoDescarga, { descargar: true })
        : urlArchivoModificacion(estado.analisis, archivoDescarga, { descargar: true });
      acciones.append(btnVer, crearEnlaceDescarga(urlDesc, archivoDescarga));
      if (!esDocExpediente && estado.analisis && fuente.ruta_relativa) {
        const btnEliminar = document.createElement("button");
        btnEliminar.type = "button";
        btnEliminar.className = "boton boton--compacto boton--peligro";
        btnEliminar.textContent = "Eliminar";
        btnEliminar.addEventListener("click", () =>
          eliminarSoporteModificacion(archivoDescarga)
        );
        acciones.append(btnEliminar);
      }
      tarjeta.append(acciones);
    }

    cuerpo.append(tarjeta);
  }
}

function pintarAdvertenciasModificacion() {
  const caja = elemento("modificacion-advertencias");
  if (!caja) return;
  caja.replaceChildren();
  const advertencias = estado.bitacora.advertencias || [];
  if (!advertencias.length) {
    const vacio = document.createElement("p");
    vacio.className = "ayuda";
    vacio.textContent =
      "El análisis no dejó advertencias pendientes en esta modificación.";
    caja.append(vacio);
    return;
  }

  for (const advertencia of advertencias) {
    const bloque = document.createElement("article");
    bloque.className = `advertencia advertencia--${advertencia.severidad}`;
    bloque.dataset.codigo = advertencia.codigo;

    const titulo = document.createElement("p");
    titulo.className = "advertencia__titulo";
    const etiqueta = document.createElement("strong");
    etiqueta.textContent = `${
      NOMBRE_SEVERIDAD_ADVERTENCIA[advertencia.severidad] || advertencia.severidad
    } · ${
      NOMBRE_CATEGORIA_ADVERTENCIA[advertencia.categoria] || advertencia.categoria
    } · ${
      NOMBRE_ESTADO_ADVERTENCIA[advertencia.estado] || advertencia.estado
    }`;
    titulo.append(etiqueta);
    bloque.append(titulo);

    const mensaje = document.createElement("p");
    mensaje.className = "prosa";
    mensaje.textContent = advertencia.mensaje;
    bloque.append(mensaje);

    const pie = [];
    if (advertencia.recomendacion) pie.push(advertencia.recomendacion);
    if (advertencia.fuente) pie.push(`Origen: ${advertencia.fuente}.`);
    if (pie.length) {
      const ayuda = document.createElement("p");
      ayuda.className = "ayuda";
      ayuda.textContent = pie.join(" ");
      bloque.append(ayuda);
    }

    const campos = document.createElement("div");
    campos.className = "campos";

    const idEstado = `adv-estado-${advertencia.codigo}`;
    const etiquetaEstado = document.createElement("label");
    etiquetaEstado.className = "campo";
    etiquetaEstado.setAttribute("for", idEstado);
    const textoEstado = document.createElement("span");
    textoEstado.textContent = "Estado";
    const selector = document.createElement("select");
    selector.id = idEstado;
    for (const [valor, rotulo] of Object.entries(NOMBRE_ESTADO_ADVERTENCIA)) {
      const opcion = document.createElement("option");
      opcion.value = valor;
      opcion.textContent = rotulo;
      selector.append(opcion);
    }
    selector.value = advertencia.estado;
    etiquetaEstado.append(textoEstado, selector);

    const idNota = `adv-nota-${advertencia.codigo}`;
    const etiquetaNota = document.createElement("label");
    etiquetaNota.className = "campo campo--largo";
    etiquetaNota.setAttribute("for", idNota);
    const textoNota = document.createElement("span");
    textoNota.textContent = "Constancia del supervisor";
    const nota = document.createElement("textarea");
    nota.id = idNota;
    nota.rows = 2;
    nota.placeholder =
      "Obligatoria para aceptar la advertencia: el informe la cita tal como quede aquí.";
    nota.value = advertencia.nota_supervisor || "";
    etiquetaNota.append(textoNota, nota);

    campos.append(etiquetaEstado, etiquetaNota);
    bloque.append(campos);

    const acciones = document.createElement("div");
    acciones.className = "acciones";
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = "boton boton--compacto";
    boton.textContent = "Guardar constancia";
    boton.addEventListener("click", () => {
      guardarEstadoAdvertencia(advertencia.codigo, selector.value, nota.value);
    });
    acciones.append(boton);
    bloque.append(acciones);

    caja.append(bloque);
  }
}

function pintarBitacoraModificacion() {
  const cuerpo = elemento("modificacion-bitacora-cuerpo");
  const meta = elemento("meta-mod-bitacora");
  const asientos = estado.bitacora.asientos || [];
  if (meta) {
    meta.textContent = asientos.length
      ? `${asientos.length} ${asientos.length === 1 ? "asiento" : "asientos"}`
      : "Sin asientos";
  }
  if (!cuerpo) return;
  cuerpo.replaceChildren();
  if (!asientos.length) {
    const fila = cuerpo.insertRow();
    const celda = fila.insertCell();
    celda.colSpan = 5;
    celda.textContent = "La bitácora no tiene movimientos todavía.";
    return;
  }
  for (const asiento of asientos) {
    const fila = cuerpo.insertRow();
    fila.insertCell().textContent = String(asiento.secuencia);
    fila.insertCell().textContent = formatearInstante(asiento.registrado);
    fila.insertCell().textContent =
      NOMBRE_ACCION_BITACORA[asiento.accion] || asiento.accion;
    const partes = [];
    if (asiento.resumen) partes.push(asiento.resumen);
    if ((asiento.items || []).length) partes.push(`${asiento.items.length} ítems`);
    if ((asiento.fuentes || []).length)
      partes.push(`${asiento.fuentes.length} archivos`);
    if ((asiento.advertencias || []).length)
      partes.push(`${asiento.advertencias.length} advertencias`);
    fila.insertCell().textContent = partes.join(" · ") || "—";
    celdaHuella(fila, asiento.huella);
  }
  const integridad = estado.integridad;
  if (integridad && integridad.resumen) {
    mostrarAviso(
      "aviso-mod-bitacora",
      integridad.resumen,
      (integridad.problemas || []).length > 0
    );
  }
}

async function guardarEstadoAdvertencia(codigo, estadoNuevo, nota) {
  if (!estado.analisis) return;
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(estado.analisis)}/modificacion/advertencias/${encodeURIComponent(codigo)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ estado: estadoNuevo, nota }),
      }
    );
    guardarBitacora(datos);
    pintarAdvertenciasModificacion();
    pintarBitacoraModificacion();
    pintarDiagnosticoModificacionLocal();
    mostrarAviso(
      "aviso-mod-advertencias",
      "Se guardó la constancia. Vuelve a aplicar la modificación para llevarla al informe."
    );
  } catch (error) {
    mostrarAviso("aviso-mod-advertencias", error.message, true);
  }
}

export async function subirSoportesModificacion(archivos) {
  const lista = Array.from(archivos || []);
  if (!lista.length) return;
  if (!estado.analisis) {
    mostrarAviso(
      "aviso-mod-soportes",
      "Analiza o abre un contrato antes de cargar sus soportes.",
      true
    );
    return;
  }
  const cuerpo = new FormData();
  for (const archivo of lista) {
    cuerpo.append("archivos", archivo);
  }
  mostrarAviso("aviso-mod-soportes", "Registrando los soportes de la modificación…");
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(estado.analisis)}/modificacion/soportes`,
      { method: "POST", body: cuerpo }
    );
    guardarBitacora(datos);
    estado.hallazgos = datos.hallazgos || estado.hallazgos;
    if (estado.expedienteDatos && datos.facturas) {
      estado.expedienteDatos.facturas = datos.facturas;
    }
    const conteo = datos.conteo_severidad || {};
    texto(elemento("conteo-alta"), conteo.alta || 0);
    texto(elemento("conteo-media"), conteo.media || 0);
    texto(elemento("conteo-informativa"), conteo.informativa || 0);
    pintarHallazgos();
    pintarFuentesModificacion();
    pintarAdvertenciasModificacion();
    pintarBitacoraModificacion();
    pintarDiagnosticoModificacionLocal();
    const rechazados = (datos.rechazados || []).join(" ");
    mostrarAviso(
      "aviso-mod-soportes",
      `Se registraron ${lista.length - (datos.rechazados || []).length} de ${lista.length} archivos. ${rechazados}`.trim(),
      Boolean(rechazados)
    );
  } catch (error) {
    mostrarAviso("aviso-mod-soportes", error.message, true);
  }
}

function aplicarRespuestaRetiroSoportes(datos) {
  guardarBitacora(datos);
  estado.hallazgos = datos.hallazgos || estado.hallazgos;
  if (estado.expedienteDatos && datos.facturas) {
    estado.expedienteDatos.facturas = datos.facturas;
  }
  if (estado.informe && datos.detalle_modificacion) {
    estado.informe.detalle_modificacion = datos.detalle_modificacion;
  }
  const conteo = datos.conteo_severidad || {};
  texto(elemento("conteo-alta"), conteo.alta || 0);
  texto(elemento("conteo-media"), conteo.media || 0);
  texto(elemento("conteo-informativa"), conteo.informativa || 0);
  pintarHallazgos();
  pintarModificacion();
  pintarFuentesModificacion();
  pintarAdvertenciasModificacion();
  pintarBitacoraModificacion();
  pintarDiagnosticoModificacionLocal();
  cargarHistorico();
  cargarSalud();
}

export async function eliminarSoporteModificacion(nombre, analisisId = estado.analisis) {
  const clave = analisisId || estado.analisis;
  if (!clave || !nombre) return;
  const confirmado = await confirmarAccion({
    titulo: "Eliminar soporte de la modificación",
    mensaje: `¿Seguro que deseas eliminar «${nombre}» de la modificación? Se retirará del disco y de las facturas asociadas, dejando constancia en la bitácora.`,
    textoConfirmar: "Eliminar soporte",
  });
  if (!confirmado) return;
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/modificacion/archivos/${encodeURIComponent(nombre)}`,
      { method: "DELETE" }
    );
    if (clave === estado.analisis) {
      aplicarRespuestaRetiroSoportes(datos);
      mostrarAviso(
        "aviso-mod-soportes",
        `Se eliminó «${nombre}» de la modificación y se actualizó la bitácora.`
      );
    } else {
      cargarHistorico();
      cargarSalud();
      mostrarAviso(
        "aviso-contratos",
        `Se eliminó «${nombre}» de los soportes de modificación del contrato.`
      );
    }
  } catch (error) {
    const destino = clave === estado.analisis ? "aviso-mod-soportes" : "aviso-contratos";
    mostrarAviso(destino, error.message, true);
  }
}

export async function limpiarSoportesModificacion() {
  if (!estado.analisis) return;
  const confirmado = await confirmarAccion({
    titulo: "Limpiar soportes y reiniciar modificación",
    mensaje:
      "¿Deseas eliminar todos los soportes cargados para la modificación y reiniciar el borrador actual para darle otro rumbo al proyecto? El resto del contrato no se verá afectado.",
    textoConfirmar: "Limpiar y reiniciar",
  });
  if (!confirmado) return;
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(estado.analisis)}/modificacion/soportes?reiniciar_detalle=true`,
      { method: "DELETE" }
    );
    aplicarRespuestaRetiroSoportes(datos);
    mostrarAviso(
      "aviso-mod-soportes",
      "Se eliminaron los soportes y se reinició el borrador de la modificación."
    );
  } catch (error) {
    mostrarAviso("aviso-mod-soportes", error.message, true);
  }
}

export async function verificarBitacoraModificacion() {
  if (!estado.analisis) {
    mostrarAviso(
      "aviso-mod-bitacora",
      "Abre un contrato guardado para comprobar su bitácora.",
      true
    );
    return;
  }
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(estado.analisis)}/modificacion/bitacora`
    );
    guardarBitacora(datos);
    pintarFuentesModificacion();
    pintarAdvertenciasModificacion();
    pintarBitacoraModificacion();
  } catch (error) {
    mostrarAviso("aviso-mod-bitacora", error.message, true);
  }
}

export function pintarDiagnosticoModificacionLocal(diagServidor = null) {
  const caja = elemento("modificacion-diagnostico");
  const det = asegurarDetalleModificacion();
  if (!caja || !det) return;
  const meta = elemento("meta-modificacion");
  const esFormalizada = det.estado_tramite === "formalizada";
  if (meta) {
    if (!det.activa) {
      meta.textContent = "Sin modificación";
    } else {
      const def = definicionModificacionActual(det.tipo);
      const sufijoEtapa = esFormalizada ? "Formalizada" : "Solicitud previa";
      meta.textContent = `${def ? def.nombre : det.tipo} · ${sufijoEtapa}`;
    }
  }
  const btnFormalizar = elemento("boton-mod-formalizar");
  if (btnFormalizar) {
    btnFormalizar.hidden = !det.activa || esFormalizada;
  }
  const btnGenerarAdicion = elemento("boton-generar-adicion");
  if (btnGenerarAdicion) {
    btnGenerarAdicion.hidden = !det.activa;
  }
  const bannerSuperior = elemento("modificacion-banner-superior");
  if (bannerSuperior) {
    bannerSuperior.hidden = !det.activa || esFormalizada;
  }
  const btnAceptarArriba = elemento("boton-mod-aceptar-arriba");
  if (btnAceptarArriba && !btnAceptarArriba.dataset.conectado) {
    btnAceptarArriba.dataset.conectado = "1";
    btnAceptarArriba.addEventListener("click", () => abrirModalAceptarAdicion());
  }
  if (!det.activa) {
    caja.innerHTML = "";
    caja.classList.remove("modificacion-diagnostico--alerta");
    return;
  }

  let total = 0;
  const repetidos = [];
  for (const item of det.items || []) {
    const c = parsearMontoLocal(item.cantidad_modificada) ?? 0;
    const vu = parsearMontoLocal(item.valor_unitario);
    total += vu !== null ? c * vu : parsearMontoLocal(item.subtotal_declarado) ?? 0;
    if ((item.origen_solicitud || "").includes("+")) repetidos.push(item.numero);
  }
  if (!(det.items || []).length && det.valor_modificacion !== null && det.valor_modificacion !== "") {
    total = parsearMontoLocal(det.valor_modificacion) ?? 0;
  }

  const valorInicial =
    parsearMontoLocal(estado.informe.valor_inicial && estado.informe.valor_inicial.valor) ??
    parsearMontoLocal(estado.expedienteDatos && estado.expedienteDatos.valor_adjudicado);
  const tope50 = valorInicial ? valorInicial * 0.5 : null;
  const esAdicion = det.tipo === "adicion_valor" || det.tipo === "adicion_y_prorroga";
  const pct = valorInicial && esAdicion ? (total / valorInicial) * 100 : null;
  const exceso = tope50 !== null && esAdicion ? Math.max(0, total - tope50) : 0;

  caja.classList.toggle("modificacion-diagnostico--alerta", exceso > 0 || (diagServidor && diagServidor.cumple_cdp === false));
  caja.innerHTML = "";

  let adicionesPrevias = 0;
  if (diagServidor && diagServidor.adiciones_previas !== undefined) {
    adicionesPrevias = parsearMontoLocal(diagServidor.adiciones_previas) ?? 0;
  } else {
    const nombreTipo = (definicionModificacionActual(det.tipo) || {}).nombre || "";
    const excluirActual = esFormalizada && esAdicion && total > 0;
    let yaExcluida = false;
    for (const m of (estado.expedienteDatos && estado.expedienteDatos.modificaciones) || []) {
      const val = parsearMontoLocal(m.valor) ?? 0;
      if (val <= 0) continue;
      if (excluirActual && !yaExcluida && (!nombreTipo || m.tipo === nombreTipo) && Math.abs(val - total) < 0.01) {
        yaExcluida = true;
        continue;
      }
      adicionesPrevias += val;
    }
  }
  const nuevoValor = valorInicial !== null ? valorInicial + adicionesPrevias + total : null;

  const bannerEtapa = document.createElement("div");
  bannerEtapa.className = `mod-etapa-banner ${esFormalizada ? "mod-etapa-banner--formalizada" : "mod-etapa-banner--previa"}`;
  const textoCaja = document.createElement("div");
  textoCaja.className = "mod-etapa-banner__texto";
  const textoEtapa = document.createElement("p");
  textoEtapa.className = "prosa";
  if (esFormalizada) {
    textoEtapa.textContent =
      "Estado: Formalizada (otrosí suscrito). El valor vigente del contrato ya incluye esta modificación en Entrega (Paso 5) y Trámite de pago (Paso 6).";
    textoCaja.append(textoEtapa);
    bannerEtapa.append(textoCaja);
  } else {
    textoEtapa.textContent =
      "Estado: En solicitud previa. Todavía no suma al valor vigente ni al Paso 6; cuando se suscriba el otrosí, acéptala para incorporarla al contrato.";
    textoCaja.append(textoEtapa);
    const btnRapido = document.createElement("button");
    btnRapido.type = "button";
    btnRapido.className = "boton boton--aceptar boton--compacto";
    btnRapido.textContent = "Aceptar y formalizar ahora";
    btnRapido.addEventListener("click", () => formalizarModificacionEnContrato());
    bannerEtapa.append(textoCaja, btnRapido);
  }
  caja.append(bannerEtapa);

  const rejillaMetricas = document.createElement("div");
  rejillaMetricas.className = "mod-metricas-grid";
  const agregarMetrica = (rotulo, valor, variante = "") => {
    const card = document.createElement("div");
    card.className = "mod-metrica" + (variante ? ` mod-metrica--${variante}` : "");
    const dt = document.createElement("span");
    dt.className = "mod-metrica__rotulo";
    dt.textContent = rotulo;
    const dd = document.createElement("strong");
    dd.className = "mod-metrica__valor";
    dd.textContent = valor;
    card.append(dt, dd);
    rejillaMetricas.append(card);
  };
  agregarMetrica(
    "Valor inicial",
    valorInicial !== null ? formatearPesosLocal(valorInicial) : "Por definir"
  );
  agregarMetrica("Adiciones previas", formatearPesosLocal(adicionesPrevias));
  agregarMetrica("Esta modificación", formatearPesosLocal(total), total > 0 ? "acento" : "");
  if (nuevoValor !== null) {
    agregarMetrica("Nuevo valor proyectado", formatearPesosLocal(nuevoValor));
  }
  if (tope50 !== null && esAdicion) {
    agregarMetrica(
      "Tope legal 50 %",
      formatearPesosLocal(tope50),
      exceso > 0 ? "alerta" : "ok"
    );
  }
  if (diagServidor && diagServidor.saldo_cdp_total !== undefined && diagServidor.saldo_cdp_total !== null) {
    agregarMetrica(
      "Saldo CDP disponible",
      formatearPesosLocal(parsearMontoLocal(diagServidor.saldo_cdp_total) ?? 0),
      diagServidor.cumple_cdp === false ? "alerta" : "ok"
    );
    if (diagServidor.adicion_ya_comprometida) {
      agregarMetrica("Registro presupuestal", "Ya incluye esta adición", "ok");
    }
  }
  caja.append(rejillaMetricas);

  const resumenP = document.createElement("p");
  resumenP.className = "prosa";
  const partes = [`Valor de la modificación: ${formatearPesosLocal(total)}`];
  if (pct !== null) partes.push(`${pct.toFixed(2).replace(".", ",")}% del valor inicial`);
  if (tope50 !== null && esAdicion) partes.push(`Tope legal 50 %: ${formatearPesosLocal(tope50)}`);
  if (exceso > 0) partes.push(`Exceso sobre tope: ${formatearPesosLocal(exceso)}`);
  resumenP.textContent = partes.join(" · ");
  caja.append(resumenP);

  // Sin respuesta del servidor se usan las advertencias guardadas en la bitácora: antes
  // se recalculaba solo el tope y lo demás desaparecía al recargar la página.
  const alertas = diagServidor
    ? diagServidor.advertencias_criticas || []
    : (estado.bitacora.advertencias || [])
        .filter((a) => a.estado === "vigente" && a.severidad !== "informativa")
        .map((a) => a.mensaje);
  const lista = document.createElement("ul");
  if (alertas.length) {
    for (const msg of alertas) {
      const li = document.createElement("li");
      li.textContent = msg;
      lista.append(li);
    }
  } else {
    if (exceso > 0) {
      const li = document.createElement("li");
      li.textContent = `Advertencia crítica: supera el tope del 50 % (Ley 80 de 1993, art. 40) en ${formatearPesosLocal(exceso)}.`;
      lista.append(li);
    }
    if (repetidos.length) {
      const li = document.createElement("li");
      li.textContent = `Ítems repetidos consolidados: ${repetidos.join(", ")}.`;
      lista.append(li);
    }
  }
  if (lista.children.length) caja.append(lista);
}

function pintarCambiosModificacion(cambios) {
  const caja = elemento("modificacion-cambios");
  if (!caja) return;
  if (!cambios || !cambios.length) {
    caja.hidden = true;
    caja.innerHTML = "";
    return;
  }
  caja.hidden = false;
  caja.innerHTML = "";
  const tit = document.createElement("strong");
  tit.textContent = "Cambios aplicados al informe GCCON-F-031:";
  const ul = document.createElement("ul");
  for (const c of cambios) {
    const li = document.createElement("li");
    li.textContent = `${c.seccion} · ${c.campo}: ${c.despues} (${c.motivo})`;
    ul.append(li);
  }
  caja.append(tit, ul);
}

const ETIQUETA_PASO_TRAMITE = [
  { valor: true, etiqueta: "Acreditado", clase: "mod-paso--ok" },
  { valor: false, etiqueta: "Sin cumplir", clase: "mod-paso--alerta" },
  { valor: null, etiqueta: "Sin verificar", clase: "mod-paso--pendiente" },
];

const TITULO_RESPONSABLE_TRAMITE = [
  ["contratista", "Pasos del contratista"],
  ["supervisor", "Pasos del supervisor"],
  ["subdireccion", "Pasos de la Subdirección del Centro"],
];

function etiquetaPasoTramite(cumplido) {
  return (
    ETIQUETA_PASO_TRAMITE.find((e) => e.valor === cumplido) ||
    ETIQUETA_PASO_TRAMITE[ETIQUETA_PASO_TRAMITE.length - 1]
  );
}

function pintarCorreoTramite(caja, correo) {
  for (const [rotulo, valor] of [
    ["Para", correo.destinatario],
    ["Copia", (correo.copias || []).join(", ")],
    ["Asunto", correo.asunto],
  ]) {
    const linea = document.createElement("p");
    linea.className = "mod-correo__cabecera";
    const titulo = document.createElement("strong");
    titulo.textContent = `${rotulo}: `;
    linea.append(titulo, document.createTextNode(valor || "—"));
    caja.append(linea);
  }
  const cuerpo = document.createElement("div");
  cuerpo.className = "mod-correo__cuerpo";
  const saludo = document.createElement("p");
  saludo.textContent = correo.saludo;
  cuerpo.append(saludo);
  for (const parrafo of correo.parrafos || []) {
    const p = document.createElement("p");
    p.textContent = parrafo;
    cuerpo.append(p);
  }
  const tituloAnexos = document.createElement("p");
  tituloAnexos.textContent = "Anexos:";
  cuerpo.append(tituloAnexos);
  const lista = document.createElement("ul");
  for (const anexo of correo.anexos || []) {
    const li = document.createElement("li");
    li.textContent = anexo;
    lista.append(li);
  }
  cuerpo.append(lista);
  const cierre = document.createElement("p");
  cierre.textContent = correo.cierre;
  cuerpo.append(cierre);
  const firma = document.createElement("p");
  firma.className = "mod-correo__firma";
  firma.textContent = (correo.firma || []).join("\n");
  cuerpo.append(firma);
  caja.append(cuerpo);
}

function pintarPasosTramite(caja, tramite) {
  for (const [clave, titulo] of TITULO_RESPONSABLE_TRAMITE) {
    const pasos = (tramite.pasos || []).filter((p) => p.responsable === clave);
    if (!pasos.length) continue;
    const grupo = document.createElement("section");
    grupo.className = "mod-pasos__grupo";
    const encabezado = document.createElement("h5");
    encabezado.textContent = titulo;
    grupo.append(encabezado);
    const lista = document.createElement("ol");
    lista.className = "mod-pasos__lista";
    for (const paso of pasos) {
      const estadoPaso = etiquetaPasoTramite(paso.cumplido);
      const li = document.createElement("li");
      li.className = `mod-paso ${estadoPaso.clase}`;
      const insignia = document.createElement("span");
      insignia.className = "mod-paso__estado";
      insignia.textContent = estadoPaso.etiqueta;
      const accion = document.createElement("p");
      accion.className = "mod-paso__accion";
      accion.textContent = paso.accion;
      const detalle = document.createElement("p");
      detalle.className = "mod-paso__detalle";
      detalle.textContent = `Oportunidad: ${paso.oportunidad} · Fundamento: ${paso.fundamento}`;
      li.append(insignia, accion, detalle);
      lista.append(li);
    }
    grupo.append(lista);
    caja.append(grupo);
  }
}

function pintarTramiteModificacion(tramite) {
  if (tramite !== undefined) estado.tramiteModificacion = tramite || null;
  const datos = estado.tramiteModificacion || null;
  const cajaCorreo = elemento("modificacion-tramite-correo");
  const cajaPasos = elemento("modificacion-tramite-pasos");
  const insignia = elemento("insignia-mod-tramite");
  if (!cajaCorreo || !cajaPasos) return;
  cajaCorreo.innerHTML = "";
  cajaPasos.innerHTML = "";
  mostrarAviso("aviso-mod-tramite-bloqueo", "");
  if (!datos) {
    if (insignia) insignia.textContent = "Sin borrador";
    const vacio = document.createElement("p");
    vacio.className = "ayuda";
    vacio.textContent =
      "Pulsa «Actualizar el borrador» para redactar el correo con los datos que tienes en pantalla.";
    cajaCorreo.append(vacio);
    return;
  }
  const bloquean = datos.advertencias_que_bloquean || [];
  if (insignia) {
    insignia.textContent = bloquean.length
      ? `${bloquean.length} ${
          bloquean.length === 1
            ? "advertencia alta por atender"
            : "advertencias altas por atender"
        }`
      : "Borrador listo para revisar";
  }
  if (datos.correo.advertencia_previa) {
    mostrarAviso("aviso-mod-tramite-bloqueo", datos.correo.advertencia_previa, true);
  }
  pintarCorreoTramite(cajaCorreo, datos.correo);
  pintarPasosTramite(cajaPasos, datos);
}

export async function cargarTramiteModificacion({ silencioso = false } = {}) {
  const det = asegurarDetalleModificacion();
  if (!estado.analisis || !det) return;
  if (!det.activa || !det.tipo || det.tipo === "ninguna") {
    pintarTramiteModificacion(null);
    return;
  }
  if (!silencioso) mostrarAviso("aviso-mod-tramite", "Redactando el correo y los pasos del trámite…");
  try {
    const datos = await pedir(`/api/analisis/${estado.analisis}/modificacion/tramite`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ detalle: det }),
    });
    pintarTramiteModificacion(datos.tramite || null);
    if (!silencioso) mostrarAviso("aviso-mod-tramite", "Borrador actualizado con los datos en pantalla.");
  } catch (error) {
    mostrarAviso("aviso-mod-tramite", error.message, true);
  }
}

export async function copiarCorreoTramite() {
  const datos = estado.tramiteModificacion;
  if (!datos || !datos.correo) {
    mostrarAviso("aviso-mod-tramite", "Primero actualiza el borrador del correo.", true);
    return;
  }
  const copiado = await copiarAlPortapapeles(datos.correo.texto_plano);
  mostrarAviso(
    "aviso-mod-tramite",
    copiado
      ? "Correo copiado al portapapeles."
      : "El navegador bloqueó la copia; selecciona el texto y presiona Ctrl+C.",
    !copiado
  );
}

const GRUPOS_MODIFICACION = {
  adicion_valor: new Set(["items"]),
  prorroga_plazo: new Set(["plazo"]),
  adicion_y_prorroga: new Set(["items", "plazo"]),
  compensacion_reduccion: new Set(["items"]),
  suspension_reinicio: new Set(["plazo", "suspension"]),
  modificacion_administrativa: new Set(["administrativa"]),
};

function actualizarVisibilidadCamposModificacion(tipo) {
  const activos = GRUPOS_MODIFICACION[tipo] || GRUPOS_MODIFICACION.adicion_valor;
  for (const [id, clave] of [
    ["modificacion-grupo-items", "items"],
    ["modificacion-grupo-plazo", "plazo"],
    ["modificacion-grupo-suspension", "suspension"],
    ["modificacion-grupo-administrativa", "administrativa"],
  ]) {
    const nodo = elemento(id);
    if (nodo) nodo.hidden = !activos.has(clave);
  }
}

function pintarModificacion() {
  const det = asegurarDetalleModificacion();
  if (!det) return;
  const chkActiva = elemento("modificacion-activa");
  const cuerpo = elemento("modificacion-cuerpo");
  if (!chkActiva || !cuerpo) return;

  chkActiva.checked = Boolean(det.activa);
  cuerpo.hidden = !det.activa;
  chkActiva.onchange = () => {
    det.activa = chkActiva.checked;
    if (det.activa && (!det.tipo || det.tipo === "ninguna")) det.tipo = "adicion_valor";
    cuerpo.hidden = !det.activa;
    marcarCambiosSinGuardar(true);
    actualizarVisibilidadCamposModificacion(det.tipo);
    pintarGuiaModificacion(det.tipo);
    pintarDiagnosticoModificacionLocal();
    cargarTramiteModificacion({ silencioso: true });
  };

  const tipoSel = elemento("modificacion-tipo");
  if (det.tipo && det.tipo !== "ninguna") tipoSel.value = det.tipo;
  tipoSel.onchange = () => {
    det.tipo = tipoSel.value;
    marcarCambiosSinGuardar(true);
    actualizarVisibilidadCamposModificacion(det.tipo);
    pintarGuiaModificacion(det.tipo);
    pintarDiagnosticoModificacionLocal();
    cargarTramiteModificacion({ silencioso: true });
  };

  const estadoTramite = elemento("modificacion-estado-tramite");
  estadoTramite.value = det.estado_tramite || "solicitud_previa";
  estadoTramite.onchange = () => {
    det.estado_tramite = estadoTramite.value;
    marcarCambiosSinGuardar(true);
    pintarDiagnosticoModificacionLocal();
  };

  const cdpNumero = estado.expedienteDatos && estado.expedienteDatos.cdp && estado.expedienteDatos.cdp.numero;
  if (!det.fuente_presupuestal && cdpNumero) {
    det.fuente_presupuestal = `CDP ${cdpNumero}`;
  }

  const camposTexto = [
    ["modificacion-area", "area_solicitante"],
    ["modificacion-necesidad", "necesidad_tecnica"],
    ["modificacion-fundamento", "fundamento_sectorial"],
    ["modificacion-fuente", "fuente_presupuestal"],
    ["modificacion-valor-directo", "valor_modificacion"],
    ["modificacion-dias", "dias_adicionales"],
    ["modificacion-nueva-fecha", "nueva_fecha_terminacion"],
    ["modificacion-fecha-suspension", "fecha_suspension"],
    ["modificacion-fecha-reinicio", "fecha_reinicio"],
    ["modificacion-clausula-anterior", "clausula_anterior"],
    ["modificacion-clausula-nueva", "clausula_nueva"],
    ["modificacion-cesionario-nombre", "cesionario_nombre"],
    ["modificacion-cesionario-doc", "cesionario_documento"],
    ["modificacion-notas", "notas_adicionales"],
  ];
  for (const [id, clave] of camposTexto) {
    const nodo = elemento(id);
    if (!nodo) continue;
    nodo.value = det[clave] ?? (clave === "dias_adicionales" ? 0 : "");
    nodo.oninput = () => {
      if (clave === "dias_adicionales") {
        det[clave] = Number(nodo.value) || 0;
      } else if (["nueva_fecha_terminacion", "fecha_suspension", "fecha_reinicio", "valor_modificacion"].includes(clave)) {
        det[clave] = nodo.value.trim() ? nodo.value.trim() : null;
      } else {
        det[clave] = nodo.value;
      }
      marcarCambiosSinGuardar(true);
      pintarDiagnosticoModificacionLocal();
    };
  }

  for (const [id, clave] of [
    ["modificacion-acuerdo", "acuerdo_contratista"],
    ["modificacion-conserva", "conserva_condiciones"],
    ["modificacion-no-altera", "no_altera_objeto"],
  ]) {
    const chk = elemento(id);
    if (!chk) continue;
    chk.checked = Boolean(det[clave]);
    chk.onchange = () => {
      det[clave] = chk.checked;
      marcarCambiosSinGuardar(true);
    };
  }

  actualizarVisibilidadCamposModificacion(tipoSel.value);
  pintarGuiaModificacion(tipoSel.value);
  pintarReferenciaOriginalModificacion();
  pintarSelectorItemsContrato();
  pintarTablaItemsModificacion();
  pintarFuentesModificacion();
  pintarAdvertenciasModificacion();
  pintarBitacoraModificacion();
  pintarDiagnosticoModificacionLocal();
  pintarTramiteModificacion(null);
  cargarTramiteModificacion({ silencioso: true });
}

function combinarItemsModificacion(det, nuevos) {
  const mapa = new Map();
  const claveDe = (item) => {
    const n = Number(item.numero) || 0;
    return n > 0 ? `num:${n}` : `desc:${(item.descripcion || "").trim().toLowerCase().slice(0, 80)}`;
  };
  for (const ex of det.items || []) {
    mapa.set(claveDe(ex), { ...ex });
  }
  for (const n of nuevos) {
    const clave = claveDe(n);
    if (mapa.has(clave)) {
      const prev = mapa.get(clave);
      const cantPrev = parsearMontoLocal(prev.cantidad_modificada) ?? 0;
      const cantNueva = parsearMontoLocal(n.cantidad_modificada) ?? 0;
      prev.cantidad_modificada = String(cantPrev + cantNueva);
      prev.origen_solicitud = [prev.origen_solicitud, n.origen_solicitud].filter(Boolean).join(" + ");
    } else {
      mapa.set(clave, n);
    }
  }
  det.items = Array.from(mapa.values()).sort((a, b) => (Number(a.numero) || 0) - (Number(b.numero) || 0));
  det.activa = true;
}

export function pintarResultadosExcelModificacion(archivos, archivosGuardados = []) {
  const panel = elemento("modificacion-excel-resultados");
  if (!panel) return;
  panel.replaceChildren();
  if (!archivos || !archivos.length) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;

  const titulo = document.createElement("strong");
  titulo.textContent = "Resultado por archivo";
  panel.append(titulo);
  const lista = document.createElement("ul");
  lista.className = "excel-resultados__tarjetas";
  let indiceGuardado = 0;
  for (const archivo of archivos) {
    const item = document.createElement("li");
    item.className = "excel-resultados__archivo";

    const cabeza = document.createElement("div");
    cabeza.className = "excel-resultados__cabeza";
    const nombre = document.createElement("span");
    nombre.className = "excel-resultados__nombre";
    nombre.textContent = archivo.nombre || "Archivo seleccionado";
    cabeza.append(nombre);

    const advertencias = archivo.advertencias || [];
    const archivoVacio = advertencias.some((adv) => String(adv).includes("el archivo está vacío"));
    let nombreGuardado = "";
    if (!archivoVacio && indiceGuardado < archivosGuardados.length) {
      nombreGuardado = archivosGuardados[indiceGuardado] || "";
      indiceGuardado += 1;
    }
    if (!nombreGuardado && estado.analisis && Array.isArray(estado.bitacora.fuentes)) {
      const match = [...estado.bitacora.fuentes]
        .reverse()
        .find((f) => f && f.nombre === archivo.nombre && f.ruta_relativa);
      if (match) nombreGuardado = nombreArchivoDeFuente(match);
    }

    if (estado.analisis && nombreGuardado) {
      const acciones = document.createElement("div");
      acciones.className = "contrato-acciones";
      const btnVer = document.createElement("button");
      btnVer.type = "button";
      btnVer.className = "boton boton--compacto";
      btnVer.textContent = "Vista previa";
      btnVer.addEventListener("click", () =>
        abrirVisor(nombreGuardado, 1, "vista", {
          origen: "modificacion",
          analisisId: estado.analisis,
        })
      );
      acciones.append(
        btnVer,
        crearEnlaceDescarga(
          urlArchivoModificacion(estado.analisis, nombreGuardado, { descargar: true }),
          nombreGuardado
        )
      );
      cabeza.append(acciones);
    }
    item.append(cabeza);

    const hojas = archivo.hojas || [];
    const materiales = Number(archivo.materiales) || 0;
    const detalle = document.createElement("span");
    detalle.className = "excel-resultados__detalle";
    detalle.textContent = materiales
      ? `${materiales} ${materiales === 1 ? "material" : "materiales"} · ${hojas.length} ${hojas.length === 1 ? "hoja procesada" : "hojas procesadas"}`
      : "No se encontraron materiales para agregar.";
    item.append(detalle);

    if (hojas.length) {
      const hojasLista = document.createElement("ul");
      for (const hoja of hojas) {
        const filaHoja = document.createElement("li");
        filaHoja.textContent = `${hoja.nombre}: ${hoja.materiales} ${hoja.materiales === 1 ? "material" : "materiales"}`;
        hojasLista.append(filaHoja);
      }
      item.append(hojasLista);
    }

    if (advertencias.length || !materiales) {
      item.classList.add("excel-resultados__archivo--alerta");
      if (advertencias.length) {
        const avisos = document.createElement("ul");
        avisos.className = "excel-resultados__avisos";
        for (const advertencia of advertencias) {
          const aviso = document.createElement("li");
          aviso.textContent = advertencia;
          avisos.append(aviso);
        }
        item.append(avisos);
      }
    }
    lista.append(item);
  }
  panel.append(lista);
}

export async function extraerArchivosExcelModificacion(archivos, avisoId = "aviso-mod-excel") {
  const det = asegurarDetalleModificacion();
  const lista = Array.from(archivos || []);
  if (!det || !lista.length) return;
  const teniaPrevios = (det.items || []).length > 0;
  mostrarAviso(avisoId, "Extrayendo materiales de los archivos…");
  const cuerpo = new FormData();
  cuerpo.append("analisis_id", estado.analisis || "");
  cuerpo.append("tipo", det.tipo || "adicion_valor");
  for (const archivo of lista) {
    cuerpo.append("archivos", archivo);
  }
  try {
    const respuesta = await fetch("/api/modificaciones/extraer-excel", {
      method: "POST",
      body: cuerpo,
    });
    const texto = await respuesta.text();
    let datos = {};
    try {
      datos = texto ? JSON.parse(texto) : {};
    } catch {
      datos = {};
    }
    if (!respuesta.ok) {
      const detalleError =
        respuesta.status === 404 && (!datos.detail || datos.detail === "Not Found")
          ? "El servidor en ejecución no tiene activa la carga de Excel. Reinicia la aplicación e intenta de nuevo."
          : datos.detail || `No se pudieron extraer los archivos (HTTP ${respuesta.status}).`;
      throw new Error(detalleError);
    }
    guardarBitacora(datos);
    pintarResultadosExcelModificacion(
      datos.archivos_procesados || [],
      datos.archivos_guardados || []
    );
    const nuevos = datos.items || [];
    const advertencias = datos.advertencias_parseo || [];
    if (!nuevos.length) {
      pintarFuentesModificacion();
      pintarBitacoraModificacion();
      mostrarAviso(
        avisoId,
        advertencias.join(" ") || "No se encontraron materiales en los archivos.",
        true
      );
      return;
    }
    combinarItemsModificacion(det, nuevos);
    marcarCambiosSinGuardar(true);
    pintarModificacion();
    pintarDiagnosticoModificacionLocal(teniaPrevios ? null : datos.diagnostico);
    const hojas = (datos.hojas_procesadas || []).length;
    const sufijoAdv = advertencias.length ? ` Aviso: ${advertencias.join(" ")}` : "";
    mostrarAviso(
      avisoId,
      `Se extrajeron ${nuevos.length} materiales de ${hojas || lista.length} hoja(s).${sufijoAdv}`
    );
  } catch (error) {
    pintarResultadosExcelModificacion(
      lista.map((archivo) => ({
        nombre: archivo.name,
        hojas: [],
        materiales: 0,
        advertencias: [error.message],
      }))
    );
    mostrarAviso(avisoId, error.message, true);
  }
}

export async function exportarExcelModificacion() {
  const det = asegurarDetalleModificacion();
  if (!det || !(det.items || []).length) {
    mostrarAviso("aviso-modificacion", "Agrega o extrae al menos un material antes de descargar Excel.", true);
    return;
  }
  try {
    const respuesta = await fetch("/api/modificaciones/exportar-excel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: det.items }),
    });
    if (!respuesta.ok) throw new Error(`No se pudo exportar a Excel (${respuesta.status}).`);
    descargar(await respuesta.blob(), "Materiales_modificacion.xlsx");
    mostrarAviso("aviso-modificacion", "Excel consolidado descargado.");
  } catch (error) {
    mostrarAviso("aviso-modificacion", error.message, true);
  }
}

export async function importarSolicitudCsvModificacion() {
  const texto = (elemento("modificacion-csv-texto").value || "").trim();
  const origen = (elemento("modificacion-csv-origen").value || "Solicitud").trim();
  const det = asegurarDetalleModificacion();
  if (!texto || !det) {
    mostrarAviso("aviso-mod-csv", "Pega o carga un archivo Excel/CSV con la solicitud.", true);
    return;
  }
  const teniaPrevios = (det.items || []).length > 0;
  const solicitudes = [{ origen, texto }];
  try {
    const datos = await pedir("/api/modificaciones/parsear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        analisis_id: estado.analisis || "",
        tipo: det.tipo || "adicion_valor",
        solicitudes,
      }),
    });
    guardarBitacora(datos);
    const nuevos = datos.items || [];
    if (!nuevos.length) {
      mostrarAviso("aviso-mod-csv", (datos.advertencias_parseo || ["No se encontraron ítems."]).join(" "), true);
      return;
    }
    combinarItemsModificacion(det, nuevos);
    marcarCambiosSinGuardar(true);
    pintarModificacion();
    pintarDiagnosticoModificacionLocal(teniaPrevios ? null : datos.diagnostico);
    mostrarAviso("aviso-mod-csv", `Se integraron ${nuevos.length} ítems de «${origen}».`);
  } catch (error) {
    mostrarAviso("aviso-mod-csv", error.message, true);
  }
}

export async function sugerirTopeModificacion() {
  const det = asegurarDetalleModificacion();
  if (!estado.analisis || !det || !(det.items || []).length) return;
  try {
    const datos = await pedir(`/api/analisis/${estado.analisis}/modificacion/sugerir-tope`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ detalle: det }),
    });
    det.items = datos.items || [];
    marcarCambiosSinGuardar(true);
    pintarTablaItemsModificacion();
    pintarDiagnosticoModificacionLocal(datos.diagnostico);
    mostrarAviso("aviso-modificacion", `Cantidades ajustadas al tope legal (${formatearPesosLocal(datos.valor_ajustado)}).`);
  } catch (error) {
    mostrarAviso("aviso-modificacion", error.message, true);
  }
}

let modalAdicionConectado = false;

export function abrirModalAceptarAdicion({ valor = "", nombre = "" } = {}) {
  const modal = elemento("modal-aceptar-adicion");
  const det = asegurarDetalleModificacion();
  if (!modal || !det) return;
  const resumen = elemento("modal-aceptar-adicion-resumen");
  const inputNum = elemento("modal-adicion-numero");
  const inputFecha = elemento("modal-adicion-fecha");
  const valorInicial =
    parsearMontoLocal(estado.informe?.valor_inicial?.valor) ??
    parsearMontoLocal(estado.expedienteDatos?.valor_adjudicado) ??
    0;
  let totalMod = parsearMontoLocal(valor) ?? 0;
  if (totalMod <= 0) {
    for (const item of det.items || []) {
      const c = parsearMontoLocal(item.cantidad_modificada) ?? 0;
      const vu = parsearMontoLocal(item.valor_unitario);
      totalMod += vu !== null ? c * vu : parsearMontoLocal(item.subtotal_declarado) ?? 0;
    }
    if (totalMod <= 0 && det.valor_modificacion) {
      totalMod = parsearMontoLocal(det.valor_modificacion) ?? 0;
    }
  }
  const etiqueta = nombre || (definicionModificacionActual(det.tipo) || {}).nombre || "adición";
  const cifras = elemento("modal-aceptar-adicion-cifras");
  const cifraInicial = elemento("modal-adicion-cifra-inicial");
  const cifraAdicion = elemento("modal-adicion-cifra-adicion");
  const cifraVigente = elemento("modal-adicion-cifra-vigente");
  const hayCifras = totalMod > 0 && valorInicial > 0;
  if (cifras) {
    cifras.hidden = !hayCifras;
    if (hayCifras) {
      if (cifraInicial) cifraInicial.textContent = formatearPesosLocal(valorInicial);
      if (cifraAdicion) cifraAdicion.textContent = `+${formatearPesosLocal(totalMod)}`;
      if (cifraVigente) cifraVigente.textContent = formatearPesosLocal(valorInicial + totalMod);
    }
  }
  if (resumen) {
    resumen.textContent = hayCifras
      ? `Vas a aceptar ${etiqueta}. Al confirmar, el valor vigente se actualizará al instante en Entrega y Trámite de pago.`
      : `Al confirmar, ${etiqueta} pasará a estado formalizada y actualizará Entrega y Trámite de pago al instante.`;
  }
  if (inputNum) inputNum.value = det.numero_modificacion || "";
  if (inputFecha) inputFecha.value = det.fecha_suscripcion || "";
  mostrarAviso("aviso-modal-aceptar-adicion", "");

  if (!modalAdicionConectado) {
    modalAdicionConectado = true;
    modal.addEventListener("click", (e) => {
      if (e.target === modal) cerrarModalApp("modal-aceptar-adicion");
    });
    modal.addEventListener("cancel", (e) => {
      e.preventDefault();
      cerrarModalApp("modal-aceptar-adicion");
    });
    elemento("cerrar-modal-aceptar-adicion")?.addEventListener("click", () =>
      cerrarModalApp("modal-aceptar-adicion")
    );
    elemento("cancelar-modal-aceptar-adicion")?.addEventListener("click", () =>
      cerrarModalApp("modal-aceptar-adicion")
    );
    elemento("confirmar-modal-aceptar-adicion")?.addEventListener("click", async () => {
      const btn = elemento("confirmar-modal-aceptar-adicion");
      const detActual = asegurarDetalleModificacion();
      if (!detActual) return;
      const n = (elemento("modal-adicion-numero")?.value || "").trim();
      const f = (elemento("modal-adicion-fecha")?.value || "").trim();
      if (n) detActual.numero_modificacion = n;
      if (f) detActual.fecha_suscripcion = f;
      if (btn) btn.disabled = true;
      mostrarAviso("aviso-modal-aceptar-adicion", "Aceptando y actualizando el contrato…");
      try {
        await formalizarModificacionEnContrato();
        await Promise.allSettled([
          cargarPagos({ silencioso: true }),
          cargarEntrega({ silencioso: true }),
        ]);
        cerrarModalApp("modal-aceptar-adicion");
      } catch (err) {
        mostrarAviso("aviso-modal-aceptar-adicion", err.message, true);
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }
  abrirModalApp("modal-aceptar-adicion");
}

if (typeof window !== "undefined") {
  window.abrirModalAceptarAdicion = abrirModalAceptarAdicion;
}

export async function formalizarModificacionEnContrato() {
  const det = asegurarDetalleModificacion();
  if (!estado.analisis || !det) return;
  det.activa = true;
  det.estado_tramite = "formalizada";
  const chkActiva = elemento("modificacion-activa");
  if (chkActiva) chkActiva.checked = true;
  const selEstado = elemento("modificacion-estado-tramite");
  if (selEstado) selEstado.value = "formalizada";
  await aplicarModificacionAlInforme({
    descargarWord: false,
    mensajeExito:
      "Modificación aceptada y formalizada. El valor vigente ya se actualizó en Entrega (Paso 5) y Trámite de pago (Paso 6).",
  });
}

export async function aplicarModificacionAlInforme({ descargarWord = false, mensajeExito = "" } = {}) {
  const det = asegurarDetalleModificacion();
  if (!estado.analisis || !det) return;
  const btnAplicar = elemento("boton-mod-aplicar");
  const btnGenerar = elemento("boton-mod-generar");
  const btnFormalizar = elemento("boton-mod-formalizar");
  if (btnAplicar) btnAplicar.disabled = true;
  if (btnGenerar) btnGenerar.disabled = true;
  if (btnFormalizar) btnFormalizar.disabled = true;
  mostrarAviso(
    "aviso-modificacion",
    descargarWord
      ? "Generando Sección 7 y descargando el informe en Word…"
      : "Construyendo justificación y aplicando cambios al informe…"
  );
  try {
    const modoObligaciones = elemento("modificacion-modo-obligaciones")?.value || "conservar";
    const datos = await pedir(`/api/analisis/${estado.analisis}/modificacion/aplicar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        detalle: det,
        modo_obligaciones: modoObligaciones,
      }),
    });
    sincronizarInformeGuardado(datos);
    estado.hallazgos = datos.hallazgos || [];
    const conteo = datos.conteo_efectivo || datos.conteo_severidad || {};
    texto(elemento("conteo-alta"), conteo.alta || 0);
    texto(elemento("conteo-media"), conteo.media || 0);
    texto(elemento("conteo-informativa"), conteo.informativa || 0);
    estado.cobertura = datos.cobertura || estado.cobertura;
    verificarResolucionHallazgoActivo(estado.hallazgos);
    pintarFuentes();
    pintarPlanAccion(estado.cobertura);
    pintarHallazgos();
    pintarPendientes(datos.pendientes);
    pintarDiagnosticoModificacionLocal(datos.diagnostico);
    pintarCambiosModificacion(datos.cambios || []);
    pintarTramiteModificacion(datos.tramite || null);
    marcarCambiosSinGuardar(false);
    cargarHistorico();
    if (descargarWord) {
      const resp = await fetch(`/api/analisis/${estado.analisis}/informe.docx?tipo=adicion`, {
        method: "POST",
      });
      if (!resp.ok) throw new Error(`No se pudo generar el informe de adición (${resp.status}).`);
      descargar(await resp.blob(), nombreArchivoDescarga("Informe de adicion GCCON-F-031"));
      mostrarAviso("aviso-modificacion", "Sección 7 aplicada e informe de adición en Word descargado.");
    } else {
      mostrarAviso("aviso-modificacion", mensajeExito || "Modificación aplicada y reglas verificadas.");
    }
  } catch (error) {
    mostrarAviso("aviso-modificacion", error.message, true);
  } finally {
    if (btnAplicar) btnAplicar.disabled = false;
    if (btnGenerar) btnGenerar.disabled = false;
    if (btnFormalizar) {
      btnFormalizar.disabled = false;
      btnFormalizar.hidden = !det.activa || det.estado_tramite === "formalizada";
    }
  }
}
