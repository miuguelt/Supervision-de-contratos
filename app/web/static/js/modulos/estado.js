/* Módulo estado.js — extraído de aplicacion.js sin dependencias externas. */

export const estado = {
  expediente: "",
  carpeta: "",
  analisis: "",
  borradorId: "",
  versionContrato: 1,
  informe: null,
  expedienteDatos: null,
  hallazgos: [],
  documentos: [],
  bitacora: { asientos: [], advertencias: [], fuentes: [] },
  integridad: null,
  documentosVisuales: [],
  visor: {
    nombre: "",
    origen: "expediente",
    analisisId: "",
    pagina: 1,
    totalPaginas: 1,
    paginasSinTexto: [],
    zoom: 1,
    pestana: "vista",
    vistaPrevia: null,
    cargandoVista: false,
    errorVista: "",
    busqueda: "",
    coincidencias: [],
    indiceCoincidencia: -1,
    ultimoEnfoque: null,
    cacheVistas: new Map(),
    portalesPoliza: null,
  },
  vistaDocumentosTabla: false,
  filtroDocumentos: "",
  filtroEtapaDocumentos: "",
  filtroHallazgosTexto: "",
  filtroHallazgosCerteza: "",
  filtroHallazgosTipoCorreccion: "",
  filtroHallazgosDestino: "",
  filtroHallazgosGestion: "",
  filtroHallazgosReglas: [],
  plantillasNotaHallazgo: [],
  integridadHistorialHallazgos: null,
  agruparHallazgosPorRegla: true,
  hallazgoActivo: null,
  hallazgoActivoResuelto: false,
  filtroObligacionesTexto: "",
  entrega: null,
  filtroEntrega: "todos",
  cargandoEntrega: false,
  catalogo: null,
  fuentes: [],
  cobertura: null,
  contratos: [],
  totalContratos: 0,
  tamanoTotalBytes: 0,
  carpetasHuerfanas: [],
  filtroContratos: "",
  filtroEstadoContratos: "todos",
  ordenContratos: "recientes",
  contratoParaAgregar: "",
  // Clave del contrato que se está abriendo. Vive aquí y no en el botón porque
  // ``pintarContratos`` reconstruye la tabla entera y borraría cualquier marca en el DOM.
  abriendoContrato: "",
  // Mientras la segunda fase construye el inventario, el tipo que se muestra es provisional y
  // la tabla se va a repintar: no se deja corregir para que nadie pierda su elección.
  inventarioPendiente: false,
  subindiceInformePlegado: false,
  bloqueInformeActivo: "",
  contratosExpandidos: new Set(),
  contratosSeleccionados: new Set(),
  eliminandoContratos: new Set(),
  eliminandoLote: false,
  cambiosSinGuardar: false,
  usuario: null,
};

const ETAPAS_DOCUMENTOS = [
  {
    clave: "precontractual",
    titulo: "Precontractual y cotizaciones",
    descripcion: "Cotizaciones, estudio de mercado, estudios previos, CDP e invitación.",
    tipos: new Set([
      "comite_estructurador",
      "solicitud_contratacion",
      "estudios_previos",
      "solicitud_estudio_mercado",
      "constancia_publicacion",
      "cotizacion",
      "estudio_mercado",
      "analisis_sector",
      "matriz_riesgos",
      "invitacion_publica",
      "certificado_paa",
      "certificado_inexistencia",
      "cdp",
      "informe_evaluacion",
      "comite_evaluador",
    ]),
  },
  {
    clave: "contrato",
    titulo: "Contrato, SECOP y garantías",
    descripcion: "Contrato o carta de aceptación, RP, exportación SECOP II, pólizas y aprobación.",
    tipos: new Set([
      "exportacion_secop",
      "contrato",
      "carta_aceptacion",
      "registro_presupuestal",
      "certificado_repositorio",
      "poliza",
      "aprobacion_garantia",
      "designacion_supervisor",
      "acta_inicio",
    ]),
  },
  {
    clave: "ejecucion",
    titulo: "Ejecución: facturas, planillas y actas",
    descripcion: "Facturas originales, planillas PILA, informes de actividades, actas y antecedentes.",
    tipos: new Set([
      "factura",
      "planilla_seguridad_social",
      "acta_recibo",
      "informe_contratista",
      "antecedentes",
      "certificacion_bancaria",
      "soporte_sst_ambiental",
      "modificacion_contrato",
      "acta_liquidacion",
    ]),
  },
  {
    clave: "otros",
    titulo: "Otros o sin clasificar",
    descripcion: "Archivos adicionales pendientes de confirmar su tipo documental.",
    tipos: new Set(["desconocido"]),
  },
];

export function etapaDeDocumento(tipo) {
  const limpio = String(tipo || "desconocido");
  return ETAPAS_DOCUMENTOS.find((etapa) => etapa.tipos.has(limpio)) || ETAPAS_DOCUMENTOS[3];
}

export function agruparDocumentosPorEtapa(documentos) {
  const grupos = ETAPAS_DOCUMENTOS.map((etapa) => ({ ...etapa, documentos: [] }));
  const porClave = new Map(grupos.map((g) => [g.clave, g]));
  for (const doc of documentos || []) {
    const etapa = etapaDeDocumento(doc.tipo);
    porClave.get(etapa.clave).documentos.push(doc);
  }
  return grupos.filter((g) => g.documentos.length > 0);
}

export function urlArchivoExpediente(carpeta, nombre, { descargar = false } = {}) {
  const base = `/api/expedientes/${encodeURIComponent(carpeta)}/archivos/${encodeURIComponent(nombre)}`;
  return descargar ? `${base}?descargar=1` : base;
}

export function urlArchivoModificacion(analisisId, nombre, { descargar = false } = {}) {
  const base = `/api/analisis/${encodeURIComponent(analisisId)}/modificacion/archivos/${encodeURIComponent(nombre)}`;
  return descargar ? `${base}?descargar=1` : base;
}

export function nombreArchivoDeFuente(fuente) {
  const relativa = String((fuente && fuente.ruta_relativa) || "").replace(/\\/g, "/");
  if (relativa) {
    const partes = relativa.split("/");
    return partes[partes.length - 1] || fuente.nombre || "";
  }
  return (fuente && fuente.nombre) || "";
}

export function crearEnlaceDescarga(url, nombreArchivo, textoEnlace = "Descargar") {
  const enlace = document.createElement("a");
  enlace.className = "boton boton--compacto";
  enlace.href = url;
  enlace.textContent = textoEnlace;
  enlace.setAttribute("download", nombreArchivo || "");
  return enlace;
}

const CLAVE_CONTRATO_ACTIVO = "cgao_contrato_activo";

export function recordarContratoActivo(clave) {
  try {
    if (clave) {
      window.localStorage.setItem(CLAVE_CONTRATO_ACTIVO, String(clave));
    } else {
      window.localStorage.removeItem(CLAVE_CONTRATO_ACTIVO);
    }
  } catch (_) {
    /* almacenamiento local no disponible */
  }
}

export function leerContratoActivo() {
  try {
    return window.localStorage.getItem(CLAVE_CONTRATO_ACTIVO) || "";
  } catch (_) {
    return "";
  }
}

export const CLASIFICACIONES = [
  ["no_marcada", "Sin marcar"],
  ["publica", "Pública"],
  ["publica_clasificada", "Pública clasificada"],
  ["publica_reservada", "Pública reservada"],
];

export const ROTULOS_GENERALES = [
  ["contratante", "Contratante"],
  ["numero_contrato", "Contrato número"],
  ["fecha_suscripcion", "Fecha de suscripción"],
  ["objeto", "Objeto"],
  ["contratista", "Contratista"],
  ["documento_contratista", "Cédula o NIT"],
  ["lugar_ejecucion", "Lugar de ejecución"],
  ["fecha_inicio", "Fecha de inicio"],
  ["plazo_inicial", "Plazo inicial"],
  ["valor_inicial", "Valor inicial"],
  ["prorroga", "Prórroga número"],
  ["fecha_terminacion", "Fecha de terminación"],
  ["adicion", "Adición número"],
  ["valor_actual", "Valor actual"],
  ["forma_pago", "Forma de pago"],
  ["numero_informe", "Informe de supervisión número"],
  ["periodo_informe", "Periodo del informe"],
];

export const CAMPOS_LARGOS = new Set(["objeto", "forma_pago"]);

export const elemento = (id) => document.getElementById(id);

export function texto(nodo, valor) {
  nodo.textContent = valor;
}

export async function pedir(url, opciones = {}) {
  const respuesta = await fetch(url, opciones);
  if (!respuesta.ok) {
    if (respuesta.status === 401 && !url.startsWith("/api/auth/")) {
      window.dispatchEvent(new CustomEvent("supervision:requiere-auth"));
    }
    let detalle = `Error ${respuesta.status}`;
    try {
      const cuerpo = await respuesta.json();
      detalle = cuerpo.detail || detalle;
    } catch (_) {
      /* la respuesta no trae JSON */
    }
    throw new Error(detalle);
  }
  return respuesta.json();
}

export const BLOQUES_INFORME_IDS = [
  "bloque-aspectos",
  "bloque-clasificacion",
  "bloque-garantias",
  "bloque-ejecucion",
  "bloque-siga",
  "bloque-avance",
  "bloque-seguridad",
  "bloque-modificacion",
  "bloque-cierre",
  "bloque-trazabilidad",
];

export function formatearBytes(bytes) {
  const valor = Number(bytes) || 0;
  if (valor <= 0) return "0 B";
  if (valor < 1024) return `${valor} B`;
  if (valor < 1024 * 1024) {
    return `${(valor / 1024).toLocaleString("es-CO", { maximumFractionDigits: 1 })} KB`;
  }
  if (valor < 1024 * 1024 * 1024) {
    return `${(valor / (1024 * 1024)).toLocaleString("es-CO", { maximumFractionDigits: 1 })} MB`;
  }
  return `${(valor / (1024 * 1024 * 1024)).toLocaleString("es-CO", { maximumFractionDigits: 2 })} GB`;
}

export function formatearPesos(valor) {
  const numero = Number(valor);
  if (!Number.isFinite(numero)) return String(valor);
  return "$" + numero.toLocaleString("es-CO", { maximumFractionDigits: 0 });
}

let operacionesProgresoActivas = 0;

export async function conProgreso(idAviso, mensaje, operacion) {
  const inicio = Date.now();
  const nodo = elemento(idAviso);
  operacionesProgresoActivas += 1;
  nodo.classList.add("aviso--trabajando");
  document.body.setAttribute("aria-busy", "true");
  const pintar = () => {
    const segundos = Math.round((Date.now() - inicio) / 1000);
    nodo.textContent = mensaje + " (" + segundos + " s)";
  };
  pintar();
  const reloj = setInterval(pintar, 1000);
  try {
    return await operacion();
  } finally {
    clearInterval(reloj);
    nodo.classList.remove("aviso--trabajando");
    operacionesProgresoActivas = Math.max(0, operacionesProgresoActivas - 1);
    if (operacionesProgresoActivas === 0) {
      document.body.removeAttribute("aria-busy");
    }
  }
}

const temporizadoresAviso = new Map();

export function mostrarAviso(id, mensaje, esError = false) {
  const nodo = elemento(id);
  if (!nodo) return;
  if (temporizadoresAviso.has(id)) {
    clearTimeout(temporizadoresAviso.get(id));
    temporizadoresAviso.delete(id);
  }
  nodo.textContent = mensaje;
  nodo.classList.toggle("aviso--error", Boolean(esError));
  if (
    id === "aviso-contratos" &&
    mensaje &&
    !esError &&
    !nodo.classList.contains("aviso--trabajando")
  ) {
    const t = setTimeout(() => {
      temporizadoresAviso.delete(id);
      if (!nodo.classList.contains("aviso--trabajando")) {
        nodo.textContent = "";
      }
    }, 5000);
    temporizadoresAviso.set(id, t);
  }
}

export function conPunto(texto) {
  // El mensaje de una fuente puede venir ya terminado en punto; no se le agrega otro.
  const limpio = texto.trim();
  return /[.!?]$/.test(limpio) ? limpio : `${limpio}.`;
}

export function fechaYHora(iso) {
  if (!iso) return "";
  const fecha = new Date(iso);
  if (Number.isNaN(fecha.getTime())) return "";
  const dia = String(fecha.getDate()).padStart(2, "0");
  const mes = String(fecha.getMonth() + 1).padStart(2, "0");
  const hora = String(fecha.getHours()).padStart(2, "0");
  const minuto = String(fecha.getMinutes()).padStart(2, "0");
  return `${dia}/${mes}/${fecha.getFullYear()} a las ${hora}:${minuto}`;
}

export function soloFecha(iso) {
  if (!iso) return "";
  const fecha = new Date(iso);
  if (Number.isNaN(fecha.getTime())) return "";
  const dia = String(fecha.getDate()).padStart(2, "0");
  const mes = String(fecha.getMonth() + 1).padStart(2, "0");
  return `${dia}/${mes}/${fecha.getFullYear()}`;
}

export function plural(cantidad, singular) {
  return cantidad === 1 ? `${cantidad} ${singular}` : `${cantidad} ${singular}s`;
}

export function descargar(blob, nombre) {
  const enlace = document.createElement("a");
  enlace.href = URL.createObjectURL(blob);
  enlace.download = nombre;
  document.body.append(enlace);
  enlace.click();
  enlace.remove();
  // Liberar el enlace en el mismo instante puede cancelar la descarga en algunos navegadores.
  setTimeout(() => URL.revokeObjectURL(enlace.href), 60000);
}
