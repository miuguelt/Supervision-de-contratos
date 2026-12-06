/* Módulo visor.js — extraído de aplicacion.js sin dependencias externas. */

import { fuenteDeCampo, rotuloLegible } from "./api.js";
import { ROTULOS_GENERALES, descargar, elemento, estado, mostrarAviso, nombreArchivoDeFuente, pedir, texto, urlArchivoExpediente, urlArchivoModificacion } from "./estado.js";
import { crearHallazgo } from "./hallazgos.js";
import { documentoEnExpedientePorNombre } from "./informe.js";
import { alternarSeccion } from "./navegacion.js";

export function asegurarDocumentoVisual(documento) {
  const ya = estado.documentosVisuales.find((d) => d.nombre === documento.nombre);
  if (ya) return;
  estado.documentosVisuales.push({
    nombre: documento.nombre,
    tipo: documento.tipo,
    paginas: documento.paginas || 1,
    paginas_sin_texto: documento.paginas_sin_texto || [],
  });
}

export function pintarAvisoImagenes() {
  const contenedor = elemento("aviso-imagenes-informe");
  if (!contenedor) return;
  contenedor.innerHTML = "";
  const conImagen = (estado.documentosVisuales || []).filter(
    (doc) => (doc.paginas_sin_texto || []).length > 0
  );
  if (!conImagen.length || !estado.carpeta) {
    contenedor.hidden = true;
    return;
  }

  const titulo = document.createElement("p");
  titulo.className = "prosa";
  titulo.innerHTML = "";
  const fuerte = document.createElement("strong");
  fuerte.textContent = "Documentos con páginas en imagen: ";
  titulo.append(
    fuerte,
    document.createTextNode(
      "las siguientes páginas no tienen texto legible. Ábrelas en la ventana emergente para verificarlas o copiar el texto reconocido:"
    )
  );
  contenedor.append(titulo);

  const botones = document.createElement("div");
  botones.className = "acciones";
  for (const doc of conImagen) {
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = "boton";
    const resumenPags = doc.paginas_sin_texto.slice(0, 5).join(", ");
    const sufijo = doc.paginas_sin_texto.length > 5 ? "…" : "";
    boton.textContent = `Ver ${doc.nombre} (págs. ${resumenPags}${sufijo})`;
    boton.addEventListener("click", () => abrirVisor(doc.nombre, doc.paginas_sin_texto[0] || 1));
    botones.append(boton);
  }
  contenedor.append(botones);
  contenedor.hidden = false;
}

const ENLACES_ANTECEDENTES_OFICIALES = [
  {
    nombre: "Contraloría General (Boletín de Responsables Fiscales)",
    url: "https://www.contraloria.gov.co/control-fiscal/responsabilidad-fiscal/certificado-de-antecedentes-fiscales",
  },
  {
    nombre: "Procuraduría General (SIRI — Antecedentes disciplinarios)",
    url: "https://www.procuraduria.gov.co/Pages/Generacion-de-antecedentes.aspx",
  },
  {
    nombre: "Policía Nacional (Antecedentes judiciales y RNMC)",
    url: "https://antecedentes.policia.gov.co:7005/WebJudicial/",
  },
  {
    nombre: "MinTIC / REDAM (Registro de Deudores Alimentarios Morosos)",
    url: "https://redam.gov.co/",
  },
];

const ETIQUETAS_NIVEL_RIESGO = {
  critico: "Riesgo crítico",
  alto: "Riesgo alto",
  preventivo: "Preventivo",
  controlado: "Controlado",
};

const ETIQUETAS_METADATOS_DIAN = [
  ["numero_factura", "Número de factura"],
  ["fecha_emision", "Fecha de emisión"],
  ["emisor", "Emisor"],
  ["nit_emisor", "NIT emisor"],
  ["adquirente", "Adquirente"],
  ["nit_adquirente", "NIT adquirente"],
  ["valor_subtotal", "Subtotal"],
  ["valor_impuestos", "Impuestos"],
  ["valor_total", "Valor total"],
  ["moneda", "Moneda"],
  ["referencia_orden", "Orden / contrato"],
  ["cufe", "CUFE"],
];

function documentosDisponiblesVisor() {
  const mapa = new Map();
  for (const doc of estado.documentos || []) {
    mapa.set(`expediente::${doc.nombre}`, { ...doc, origen: "expediente" });
  }
  for (const doc of estado.documentosVisuales || []) {
    const clave = `expediente::${doc.nombre}`;
    if (!mapa.has(clave)) {
      mapa.set(clave, { ...doc, origen: "expediente" });
    }
  }
  if (estado.analisis && estado.bitacora && Array.isArray(estado.bitacora.fuentes)) {
    for (const fuente of estado.bitacora.fuentes) {
      if (!fuente || fuente.tipo === "documento" || !fuente.ruta_relativa) continue;
      const nombre = nombreArchivoDeFuente(fuente);
      if (!nombre) continue;
      const clave = `modificacion::${nombre}`;
      if (!mapa.has(clave)) {
        mapa.set(clave, {
          nombre,
          origen: "modificacion",
          analisisId: estado.analisis,
          tipo:
            fuente.tipo === "factura"
              ? "factura"
              : fuente.tipo === "cotizacion"
                ? "cotizacion"
                : "desconocido",
          paginas: 1,
          paginas_sin_texto: [],
          visualizable: /\.(pdf|png|jpe?g)$/i.test(nombre),
        });
      }
    }
  }
  return Array.from(mapa.values());
}

export async function copiarAlPortapapeles(contenido, mensajeExito = "Texto copiado al portapapeles.") {
  const limpio = String(contenido || "");
  if (!limpio.trim()) {
    mostrarAviso("visor-estado-copia", "No hay contenido disponible para copiar en este bloque.", true);
    return false;
  }
  let copiado = false;
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(limpio);
      copiado = true;
    } catch (_) {
      copiado = false;
    }
  }
  if (!copiado) {
    try {
      const area = document.createElement("textarea");
      area.value = limpio;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      const dialogoAbierto = elemento("visor-documentos");
      const anfitrion = dialogoAbierto && dialogoAbierto.open ? dialogoAbierto : document.body;
      anfitrion.append(area);
      area.select();
      copiado = Boolean(document.execCommand && document.execCommand("copy"));
      area.remove();
    } catch (_) {
      copiado = false;
    }
  }
  mostrarAviso(
    "visor-estado-copia",
    copiado
      ? mensajeExito
      : "El navegador bloqueó la copia automática; selecciona el texto y presiona Ctrl+C.",
    !copiado
  );
  return copiado;
}

function normalizarParaBusqueda(textoCrudo) {
  return String(textoCrudo || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function construirTextoResaltado(contenedor, textoOriginal, termino) {
  contenedor.replaceChildren();
  const textoPlano = String(textoOriginal || "");
  const objetivo = normalizarParaBusqueda(termino).trim();
  if (!objetivo || !textoPlano) {
    contenedor.textContent = textoPlano || "Esta página no contiene texto legible extraído.";
    return;
  }
  // Construye un índice carácter a carácter para mapear coincidencias sin tildes al texto original.
  const chars = Array.from(textoPlano);
  const mapaIndices = [];
  let normalizado = "";
  let offsetOriginal = 0;
  for (const ch of chars) {
    const base = ch.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    for (let i = 0; i < base.length; i += 1) {
      normalizado += base[i];
      mapaIndices.push({ inicio: offsetOriginal, fin: offsetOriginal + ch.length });
    }
    offsetOriginal += ch.length;
  }
  let cursor = 0;
  let pos = normalizado.indexOf(objetivo);
  if (pos === -1) {
    contenedor.textContent = textoPlano;
    return;
  }
  while (pos !== -1) {
    const inicioOrig = mapaIndices[pos].inicio;
    const finOrig = mapaIndices[pos + objetivo.length - 1].fin;
    if (inicioOrig > cursor) {
      contenedor.append(document.createTextNode(textoPlano.slice(cursor, inicioOrig)));
    }
    const marca = document.createElement("mark");
    marca.className = "visor-coincidencia";
    marca.textContent = textoPlano.slice(inicioOrig, finOrig);
    contenedor.append(marca);
    cursor = finOrig;
    pos = normalizado.indexOf(objetivo, pos + objetivo.length);
  }
  if (cursor < textoPlano.length) {
    contenedor.append(document.createTextNode(textoPlano.slice(cursor)));
  }
}

function tablaATsv(filas) {
  return (filas || [])
    .map((fila) => (fila || []).map((celda) => String(celda ?? "").replace(/\t|\r?\n/g, " ")).join("\t"))
    .join("\n");
}

export function textoDePaginaVista(vista, numeroPagina) {
  if (!vista || !Array.isArray(vista.paginas) || !vista.paginas.length) return "";
  const pag = vista.paginas.find((p) => p.numero === numeroPagina) || vista.paginas[0];
  if (!pag) return "";
  const partes = [];
  if (pag.texto && pag.texto.trim()) {
    partes.push(pag.texto.trim());
  }
  if (Array.isArray(pag.tablas) && pag.tablas.length && !pag.texto.trim()) {
    for (const tabla of pag.tablas) {
      partes.push(tablaATsv(tabla.filas));
    }
  }
  if (vista.modo === "xml_dian" && vista.xml_fuente && !partes.length) {
    partes.push(vista.xml_fuente);
  }
  return partes.join("\n\n");
}

export function textoCompletoVista(vista) {
  if (!vista) return "";
  if (vista.modo === "xml_dian" && vista.xml_fuente) {
    const resumen = textoDePaginaVista(vista, 1);
    return resumen ? `${resumen}\n\n--- XML ---\n${vista.xml_fuente}` : vista.xml_fuente;
  }
  const bloques = [];
  for (const pag of vista.paginas || []) {
    const contenido = textoDePaginaVista(vista, pag.numero);
    if (!contenido) continue;
    const encabezado = pag.titulo ? `=== ${pag.titulo} ===` : `=== Página ${pag.numero} ===`;
    bloques.push(`${encabezado}\n${contenido}`);
  }
  return bloques.join("\n\n");
}

export function abrirVisorDesdeContrato(filaContrato, nombreDocumento, opciones = {}) {
  if (!filaContrato || !filaContrato.carpeta) return Promise.resolve();
  const origen = opciones.origen || "expediente";
  if (
    origen === "expediente" &&
    filaContrato.identificador === estado.analisis &&
    estado.carpeta === filaContrato.carpeta
  ) {
    return abrirVisor(nombreDocumento, 1, "vista", { origen });
  }
  if (origen === "modificacion") {
    estado.carpeta = filaContrato.carpeta;
    return abrirVisor(nombreDocumento, 1, "vista", {
      origen: "modificacion",
      analisisId: filaContrato.identificador,
    });
  }
  estado.carpeta = filaContrato.carpeta;
  estado.documentos = (filaContrato.documentos || []).map((d) => ({
    nombre: d.nombre,
    tipo: d.tipo,
    paginas: d.paginas || 1,
    paginas_sin_texto: [],
    visualizable: /\.(pdf|png|jpe?g)$/i.test(d.nombre || ""),
    previsualizable: true,
    codigo_formato: d.codigo_formato || "",
    error: null,
  }));
  estado.documentosVisuales = estado.documentos.filter((d) => d.visualizable);
  return abrirVisor(nombreDocumento, 1, "vista", { origen });
}

export function abrirVisor(nombre = "", pagina = 1, pestana = "vista", opciones = {}) {
  const carpeta = estado.carpeta || estado.expediente;
  const origenSolicitado = opciones.origen || "expediente";
  const analisisObjetivo = opciones.analisisId || estado.analisis || "";
  if (!carpeta && origenSolicitado !== "modificacion") return Promise.resolve();
  if (carpeta) estado.carpeta = carpeta;

  const disponibles = documentosDisponiblesVisor();
  const doc =
    disponibles.find(
      (d) =>
        d.nombre === nombre &&
        (!opciones.origen || (d.origen || "expediente") === origenSolicitado)
    ) ||
    (origenSolicitado === "modificacion" && nombre
      ? {
          nombre,
          origen: "modificacion",
          analisisId: analisisObjetivo,
          tipo: "desconocido",
          paginas: 1,
          paginas_sin_texto: [],
          visualizable: /\.(pdf|png|jpe?g)$/i.test(nombre),
        }
      : disponibles[0] ||
        (nombre
          ? {
              nombre,
              origen: origenSolicitado,
              analisisId: analisisObjetivo,
              tipo: "desconocido",
              paginas: 1,
              paginas_sin_texto: [],
            }
          : null));

  if (!doc) {
    // Aun sin documentos cargados, permite abrir pestañas globales (faltantes/sanciones).
    estado.visor.nombre = "";
    estado.visor.origen = "expediente";
    estado.visor.analisisId = "";
    estado.visor.pagina = 1;
    estado.visor.totalPaginas = 1;
    estado.visor.paginasSinTexto = [];
    estado.visor.vistaPrevia = null;
  } else {
    estado.visor.nombre = doc.nombre;
    estado.visor.origen = doc.origen || origenSolicitado || "expediente";
    estado.visor.analisisId = doc.analisisId || analisisObjetivo || "";
    estado.visor.pagina = Math.max(1, Number(pagina) || 1);
    estado.visor.totalPaginas = Math.max(1, Number(doc.paginas) || 1);
    estado.visor.paginasSinTexto = doc.paginas_sin_texto || [];
    estado.visor.vistaPrevia = null;
  }

  estado.visor.zoom = 1;
  estado.visor.busqueda = "";
  estado.visor.coincidencias = [];
  estado.visor.indiceCoincidencia = -1;
  const inputBusqueda = elemento("visor-buscar-texto");
  if (inputBusqueda) inputBusqueda.value = "";
  mostrarAviso("visor-estado-copia", "");

  const selector = elemento("visor-documento");
  selector.innerHTML = "";
  if (!disponibles.length && !doc) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Sin documentos cargados";
    selector.append(opt);
  } else {
    const listaSelector = [...disponibles];
    if (
      doc &&
      !listaSelector.some(
        (item) =>
          item.nombre === doc.nombre &&
          (item.origen || "expediente") === (doc.origen || "expediente")
      )
    ) {
      listaSelector.push(doc);
    }
    for (const item of listaSelector) {
      const origenItem = item.origen || "expediente";
      const opcion = document.createElement("option");
      opcion.value =
        origenItem === "modificacion" ? `modificacion::${item.nombre}` : item.nombre;
      const pags = item.paginas || 1;
      const esImagen = (item.paginas_sin_texto || []).length;
      const extra = esImagen ? ` — ${esImagen} pág. en imagen` : "";
      const marcaMod = origenItem === "modificacion" ? " [Modificación]" : "";
      opcion.textContent = `${item.nombre}${marcaMod} (${pags} pág./hojas${extra})`;
      if (
        doc &&
        item.nombre === doc.nombre &&
        origenItem === (doc.origen || "expediente")
      ) {
        opcion.selected = true;
      }
      selector.append(opcion);
    }
  }

  const dialogo = elemento("visor-documentos");
  estado.visor.ultimoEnfoque = document.activeElement;
  dialogo.hidden = false;
  if (!dialogo.open && typeof dialogo.showModal === "function") {
    try {
      dialogo.showModal();
    } catch (_) {
      dialogo.setAttribute("open", "");
    }
  }
  cambiarPestanaVisor(pestana);
  if (!doc) {
    actualizarVisor();
    return Promise.resolve();
  }
  // Devuelve la promesa de la carga para que quien abra el visor desde un botón sepa cuándo
  // devolverlo a su estado normal. Los demás llamadores la ignoran sin cambiar de conducta.
  return cargarVistaPreviaDocumento(doc);
}

export function cerrarVisor() {
  const dialogo = elemento("visor-documentos");
  if (!dialogo) return;
  if (dialogo.open && typeof dialogo.close === "function") {
    dialogo.close();
  } else {
    dialogo.removeAttribute("open");
  }
  dialogo.hidden = true;
  if (estado.visor.ultimoEnfoque && document.contains(estado.visor.ultimoEnfoque)) {
    try {
      estado.visor.ultimoEnfoque.focus({ preventScroll: true });
    } catch (_) {
      /* el control ya no acepta foco */
    }
  }
  estado.visor.ultimoEnfoque = null;
}

export function cambiarPestanaVisor(pestana) {
  const validas = new Set(["vista", "verificar", "origen", "faltantes", "sanciones"]);
  const destino = validas.has(pestana) ? pestana : "vista";
  estado.visor.pestana = destino;

  for (const boton of document.querySelectorAll(".visor-tab[data-visor-tab]")) {
    const activa = boton.dataset.visorTab === destino;
    boton.classList.toggle("visor-tab--activa", activa);
    boton.setAttribute("aria-selected", String(activa));
  }
  for (const id of ["vista", "verificar", "origen", "faltantes", "sanciones"]) {
    const panel = elemento(`visor-panel-${id}`);
    if (panel) panel.hidden = id !== destino;
  }

  if (destino === "verificar") pintarPestanaVerificar();
  else if (destino === "origen") pintarPestanaOrigen();
  else if (destino === "faltantes") pintarPestanaFaltantes();
  else if (destino === "sanciones") pintarPestanaSanciones();
}

async function cargarVistaPreviaDocumento(doc) {
  const origen = doc.origen || estado.visor.origen || "expediente";
  const carpeta = estado.carpeta || estado.expediente;
  const analisisId = doc.analisisId || estado.visor.analisisId || estado.analisis;
  if (!doc || !doc.nombre) return;
  if (origen === "modificacion" && !analisisId) return;
  if (origen !== "modificacion" && !carpeta) return;
  const tipo = doc.tipo || "";
  const claveBase = origen === "modificacion" ? `mod::${analisisId}` : carpeta;
  const claveCache = `${claveBase}::${doc.nombre}::${tipo}`;
  const enCache = estado.visor.cacheVistas.get(claveCache);
  if (enCache) {
    estado.visor.vistaPrevia = enCache;
    estado.visor.totalPaginas = Math.max(1, enCache.total_paginas || doc.paginas || 1);
    estado.visor.paginasSinTexto = enCache.paginas_sin_texto || [];
    estado.visor.pagina = Math.max(1, Math.min(estado.visor.pagina, estado.visor.totalPaginas));
    estado.visor.cargandoVista = false;
    estado.visor.errorVista = "";
    actualizarVisor();
    return;
  }

  estado.visor.cargandoVista = true;
  estado.visor.errorVista = "";
  actualizarVisor();

  try {
    const query = tipo ? `?tipo=${encodeURIComponent(tipo)}` : "";
    const base =
      origen === "modificacion"
        ? urlArchivoModificacion(analisisId, doc.nombre)
        : urlArchivoExpediente(carpeta, doc.nombre);
    const url = `${base}/vista-previa${query}`;
    const datos = await pedir(url);
    estado.visor.cacheVistas.set(claveCache, datos);
    if (estado.visor.nombre !== doc.nombre) return;
    estado.visor.vistaPrevia = datos;
    estado.visor.totalPaginas = Math.max(1, datos.total_paginas || doc.paginas || 1);
    estado.visor.paginasSinTexto = datos.paginas_sin_texto || [];
    estado.visor.pagina = Math.max(1, Math.min(estado.visor.pagina, estado.visor.totalPaginas));
    estado.visor.errorVista = "";
  } catch (error) {
    if (estado.visor.nombre !== doc.nombre) return;
    estado.visor.errorVista = error.message || "No se pudo cargar la vista previa.";
  } finally {
    if (estado.visor.nombre === doc.nombre) {
      estado.visor.cargandoVista = false;
      actualizarVisor();
      if (estado.visor.pestana === "verificar") pintarPestanaVerificar();
      else if (estado.visor.pestana === "origen") pintarPestanaOrigen();
    }
  }
}

export function actualizarZoomImagen() {
  const img = elemento("visor-imagen");
  const valor = elemento("visor-zoom-valor");
  const porcentaje = Math.round((estado.visor.zoom || 1) * 100);
  if (valor) valor.textContent = `${porcentaje} %`;
  if (img) {
    img.style.width = `${porcentaje}%`;
  }
}

function pintarFichaMetadatos(vista) {
  const contenedor = elemento("visor-ficha-metadatos");
  if (!contenedor) return;
  contenedor.replaceChildren();
  const metadatos = (vista && vista.metadatos) || {};
  const pares = ETIQUETAS_METADATOS_DIAN.filter(([clave]) => Boolean(metadatos[clave]));
  if (!pares.length) {
    contenedor.hidden = true;
    return;
  }

  const titulo = document.createElement("h3");
  titulo.textContent = "Datos estructurados extraídos (DIAN UBL 2.1)";
  contenedor.append(titulo);

  const grid = document.createElement("div");
  grid.className = "visor-metadatos-grid";
  for (const [clave, rotulo] of pares) {
    const tarjeta = document.createElement("div");
    tarjeta.className = "visor-metadato";
    const spanRot = document.createElement("span");
    spanRot.className = "visor-metadato__rotulo";
    spanRot.textContent = rotulo;
    const spanVal = document.createElement("span");
    spanVal.className =
      clave === "cufe"
        ? "visor-metadato__valor visor-metadato__valor--tecnico"
        : "visor-metadato__valor";
    spanVal.textContent = metadatos[clave];
    const btnCopiar = document.createElement("button");
    btnCopiar.type = "button";
    btnCopiar.className = "boton boton--compacto";
    btnCopiar.textContent = `Copiar ${rotulo.toLowerCase()}`;
    btnCopiar.addEventListener("click", () =>
      copiarAlPortapapeles(metadatos[clave], `${rotulo} copiado al portapapeles.`)
    );
    tarjeta.append(spanRot, spanVal, btnCopiar);
    grid.append(tarjeta);
  }
  contenedor.append(grid);
  contenedor.hidden = false;
}

function pintarTablasPagina(pag, vista) {
  const contenedor = elemento("visor-tablas-pagina");
  if (!contenedor) return;
  contenedor.replaceChildren();
  const tablas = (pag && pag.tablas) || [];
  if (!tablas.length && !(vista && vista.modo === "xml_dian" && vista.xml_fuente)) {
    contenedor.hidden = true;
    return;
  }

  tablas.forEach((tabla, indice) => {
    const filas = tabla.filas || [];
    if (!filas.length) return;
    const bloque = document.createElement("div");
    bloque.className = "visor-tabla-bloque";
    const cabeza = document.createElement("div");
    cabeza.className = "visor-tabla-bloque__cabeza";
    const titulo = document.createElement("strong");
    titulo.textContent =
      tablas.length > 1 ? `Tabla ${indice + 1} (${tabla.total_filas || filas.length} filas)` : `Tabla detectada (${tabla.total_filas || filas.length} filas)`;
    const btnCopiar = document.createElement("button");
    btnCopiar.type = "button";
    btnCopiar.className = "boton boton--compacto";
    btnCopiar.textContent = "Copiar tabla (Excel/TSV)";
    btnCopiar.addEventListener("click", () =>
      copiarAlPortapapeles(tablaATsv(filas), "Tabla copiada en formato compatible con Excel.")
    );
    cabeza.append(titulo, btnCopiar);
    bloque.append(cabeza);

    const envoltura = document.createElement("div");
    envoltura.className = "tabla-contenedor";
    const tablaHtml = document.createElement("table");
    tablaHtml.className = "tabla";
    const thead = document.createElement("thead");
    const trHead = thead.insertRow();
    for (const celda of filas[0]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = celda || "—";
      trHead.append(th);
    }
    tablaHtml.append(thead);
    if (filas.length > 1) {
      const tbody = document.createElement("tbody");
      for (const fila of filas.slice(1)) {
        const tr = tbody.insertRow();
        for (let c = 0; c < filas[0].length; c += 1) {
          const td = tr.insertCell();
          td.textContent = fila[c] ?? "";
        }
      }
      tablaHtml.append(tbody);
    }
    envoltura.append(tablaHtml);
    bloque.append(envoltura);

    if (tabla.truncada) {
      const nota = document.createElement("p");
      nota.className = "nota-fuente";
      nota.textContent = `Se muestran las primeras ${filas.length} filas de ${tabla.total_filas}. Abre el archivo original si necesitas toda la hoja.`;
      bloque.append(nota);
    }
    contenedor.append(bloque);
  });

  if (vista && vista.modo === "xml_dian" && vista.xml_fuente) {
    const detalleXml = document.createElement("details");
    detalleXml.className = "bloque-colapsable bloque-colapsable--suave";
    const resumenXml = document.createElement("summary");
    resumenXml.className = "bloque-colapsable__resumen";
    resumenXml.textContent = "Ver contenido XML fuente";
    const contenidoXml = document.createElement("div");
    contenidoXml.className = "bloque-colapsable__contenido";
    const btnXml = document.createElement("button");
    btnXml.type = "button";
    btnXml.className = "boton boton--compacto";
    btnXml.textContent = "Copiar XML";
    btnXml.addEventListener("click", () =>
      copiarAlPortapapeles(vista.xml_fuente, "Código XML copiado al portapapeles.")
    );
    const pre = document.createElement("pre");
    pre.className = "visor-texto-pagina visor-texto-pagina--codigo";
    pre.textContent = vista.xml_fuente;
    contenidoXml.append(btnXml, pre);
    detalleXml.append(resumenXml, contenidoXml);
    contenedor.append(detalleXml);
  }

  contenedor.hidden = false;
}

export function actualizarVisor() {
  const { nombre, origen, analisisId, pagina, totalPaginas, paginasSinTexto, vistaPrevia, cargandoVista, errorVista, busqueda } =
    estado.visor;
  const esModificacion = origen === "modificacion" && (analisisId || estado.analisis);
  if (!nombre || (!esModificacion && !estado.carpeta)) {
    texto(elemento("visor-indicador"), "Sin documento seleccionado");
    elemento("visor-anterior").disabled = true;
    elemento("visor-siguiente").disabled = true;
    elemento("visor-columna-imagen").hidden = true;
    elemento("visor-texto-pagina").textContent = "Selecciona un documento del expediente para previsualizarlo.";
    elemento("visor-tablas-pagina").hidden = true;
    elemento("visor-ficha-metadatos").hidden = true;
    const btnDesc = elemento("visor-descargar");
    if (btnDesc) btnDesc.hidden = true;
    return;
  }

  const pagActualVista =
    vistaPrevia && Array.isArray(vistaPrevia.paginas)
      ? vistaPrevia.paginas.find((p) => p.numero === pagina) || vistaPrevia.paginas[0]
      : null;

  const esHoja = vistaPrevia && vistaPrevia.modo === "hojas_calculo";
  const prefijo = esHoja ? "Hoja" : "Página";
  const tituloHoja =
    esHoja && pagActualVista && pagActualVista.titulo
      ? ` — ${pagActualVista.titulo}`
      : "";
  texto(elemento("visor-indicador"), `${prefijo} ${pagina} de ${totalPaginas}${tituloHoja}`);
  elemento("visor-anterior").disabled = pagina <= 1;
  elemento("visor-siguiente").disabled = pagina >= totalPaginas;

  const base = esModificacion
    ? urlArchivoModificacion(analisisId || estado.analisis, nombre)
    : urlArchivoExpediente(estado.carpeta, nombre);
  elemento("visor-original").href = base;
  const btnDescargar = elemento("visor-descargar");
  if (btnDescargar) {
    btnDescargar.hidden = false;
    btnDescargar.href = `${base}?descargar=1`;
    btnDescargar.setAttribute("download", nombre);
  }

  const docMeta = documentoEnExpedientePorNombre(nombre);
  const visualizable = vistaPrevia
    ? Boolean(vistaPrevia.visualizable)
    : Boolean((docMeta && docMeta.visualizable) || /\.(pdf|png|jpe?g)$/i.test(nombre));

  const chips = elemento("visor-chips");
  chips.innerHTML = "";
  if (esHoja && vistaPrevia && (vistaPrevia.paginas || []).length > 1) {
    const etiqueta = document.createElement("span");
    etiqueta.className = "nota-fuente";
    etiqueta.textContent = "Hojas del libro: ";
    chips.append(etiqueta);
    for (const hoja of vistaPrevia.paginas) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "boton boton--compacto" + (hoja.numero === pagina ? " boton--principal" : "");
      chip.textContent = hoja.titulo || `Hoja ${hoja.numero}`;
      chip.addEventListener("click", () => {
        estado.visor.pagina = hoja.numero;
        actualizarVisor();
      });
      chips.append(chip);
    }
    chips.hidden = false;
  } else if (paginasSinTexto.length) {
    const etiqueta = document.createElement("span");
    etiqueta.className = "nota-fuente";
    etiqueta.textContent = "Páginas en imagen: ";
    chips.append(etiqueta);
    for (const num of paginasSinTexto) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "boton boton--compacto" + (num === pagina ? " boton--principal" : "");
      chip.textContent = `Pág. ${num}`;
      chip.addEventListener("click", () => {
        estado.visor.pagina = num;
        actualizarVisor();
      });
      chips.append(chip);
    }
    chips.hidden = false;
  } else {
    chips.hidden = true;
  }

  const colImagen = elemento("visor-columna-imagen");
  const contVista = elemento("visor-contenido-vista");
  const zoomControles = elemento("visor-zoom-controles");
  const img = elemento("visor-imagen");

  if (visualizable) {
    colImagen.hidden = false;
    if (zoomControles) zoomControles.hidden = false;
    contVista.classList.add("visor-contenido-vista--dual");
    actualizarZoomImagen();
    mostrarAviso("visor-estado", `Cargando página ${pagina}…`);
    img.onload = () => mostrarAviso("visor-estado", "");
    img.onerror = () => mostrarAviso("visor-estado", "No se pudo renderizar esa página.", true);
    img.alt = `${nombre} — página ${pagina}`;
    img.src = `${base}/pagina/${pagina}.png`;
  } else {
    colImagen.hidden = true;
    if (zoomControles) zoomControles.hidden = true;
    contVista.classList.remove("visor-contenido-vista--dual");
    img.removeAttribute("src");
    if (cargandoVista) {
      mostrarAviso("visor-estado", "Extrayendo contenido y tablas del documento…");
    } else if (errorVista) {
      mostrarAviso("visor-estado", errorVista, true);
    } else if (vistaPrevia && vistaPrevia.error) {
      mostrarAviso("visor-estado", vistaPrevia.error, true);
    } else {
      mostrarAviso("visor-estado", "");
    }
  }

  const textoBloque = elemento("visor-texto-pagina");
  const textoTitulo = elemento("visor-texto-titulo");
  const textoMeta = elemento("visor-texto-meta");
  if (cargandoVista && !vistaPrevia) {
    texto(textoTitulo, "Contenido extraído");
    texto(textoMeta, "Cargando…");
    textoBloque.textContent = "Leyendo texto y tablas del documento…";
    elemento("visor-tablas-pagina").hidden = true;
    elemento("visor-ficha-metadatos").hidden = true;
  } else if (errorVista && !vistaPrevia) {
    texto(textoTitulo, "Contenido extraído");
    texto(textoMeta, "Sin lectura");
    textoBloque.textContent = errorVista;
    elemento("visor-tablas-pagina").hidden = true;
    elemento("visor-ficha-metadatos").hidden = true;
  } else if (vistaPrevia) {
    texto(
      textoTitulo,
      vistaPrevia.modo === "hojas_calculo"
        ? `Contenido de ${pagActualVista?.titulo || "la hoja"}`
        : vistaPrevia.modo === "xml_dian"
          ? "Resumen legible de la factura DIAN"
          : "Texto extraído para lectura y copia"
    );
    const notasMeta = [];
    if (pagActualVista && pagActualVista.ocr_aplicado) {
      notasMeta.push("Texto obtenido por reconocimiento óptico (OCR)");
    } else if (pagActualVista && pagActualVista.es_imagen) {
      notasMeta.push("Página escaneada en imagen");
    }
    if (vistaPrevia.tipo) {
      notasMeta.push(`Tipo: ${vistaPrevia.tipo.replace(/_/g, " ")}`);
    }
    texto(textoMeta, notasMeta.join(" · "));
    const textoContenido =
      (pagActualVista && pagActualVista.texto) ||
      (vistaPrevia.error ? `Aviso: ${vistaPrevia.error}` : "");
    construirTextoResaltado(textoBloque, textoContenido, busqueda);
    pintarFichaMetadatos(vistaPrevia);
    pintarTablasPagina(pagActualVista, vistaPrevia);
  }
}

export function ejecutarBusquedaVisor() {
  const input = elemento("visor-buscar-texto");
  const termino = (input && input.value ? input.value : "").trim();
  estado.visor.busqueda = termino;
  estado.visor.coincidencias = [];
  estado.visor.indiceCoincidencia = -1;

  if (!termino) {
    mostrarAviso("visor-buscar-estado", "Escribe una palabra o número para buscar.", true);
    elemento("visor-coincidencia-anterior").hidden = true;
    elemento("visor-coincidencia-siguiente").hidden = true;
    actualizarVisor();
    return;
  }

  const vista = estado.visor.vistaPrevia;
  if (!vista || !Array.isArray(vista.paginas) || !vista.paginas.length) {
    mostrarAviso("visor-buscar-estado", "Espera a que termine de cargar el texto del documento.", true);
    return;
  }

  const objetivo = normalizarParaBusqueda(termino);
  const encontradas = [];
  for (const pag of vista.paginas) {
    const textoPag = normalizarParaBusqueda(textoDePaginaVista(vista, pag.numero));
    if (!textoPag) continue;
    let pos = textoPag.indexOf(objetivo);
    let conteoPag = 0;
    while (pos !== -1) {
      conteoPag += 1;
      pos = textoPag.indexOf(objetivo, pos + objetivo.length);
    }
    if (conteoPag > 0) {
      encontradas.push({ pagina: pag.numero, titulo: pag.titulo, conteo: conteoPag });
    }
  }

  estado.visor.coincidencias = encontradas;
  if (!encontradas.length) {
    mostrarAviso("visor-buscar-estado", `No se encontraron coincidencias para «${termino}».`, true);
    elemento("visor-coincidencia-anterior").hidden = true;
    elemento("visor-coincidencia-siguiente").hidden = true;
    actualizarVisor();
    return;
  }

  const totalMatches = encontradas.reduce((acc, item) => acc + item.conteo, 0);
  estado.visor.indiceCoincidencia = 0;
  estado.visor.pagina = encontradas[0].pagina;
  mostrarAviso(
    "visor-buscar-estado",
    `${totalMatches} coincidencia(s) en ${encontradas.length} página(s)/hoja(s).`
  );
  elemento("visor-coincidencia-anterior").hidden = encontradas.length <= 1;
  elemento("visor-coincidencia-siguiente").hidden = encontradas.length <= 1;
  actualizarVisor();
}

export function limpiarBusquedaVisor() {
  const input = elemento("visor-buscar-texto");
  if (input) input.value = "";
  estado.visor.busqueda = "";
  estado.visor.coincidencias = [];
  estado.visor.indiceCoincidencia = -1;
  mostrarAviso("visor-buscar-estado", "");
  elemento("visor-coincidencia-anterior").hidden = true;
  elemento("visor-coincidencia-siguiente").hidden = true;
  actualizarVisor();
}

export function moverCoincidenciaVisor(delta) {
  const lista = estado.visor.coincidencias || [];
  if (!lista.length) return;
  const total = lista.length;
  estado.visor.indiceCoincidencia =
    (estado.visor.indiceCoincidencia + delta + total) % total;
  const actual = lista[estado.visor.indiceCoincidencia];
  estado.visor.pagina = actual.pagina;
  mostrarAviso(
    "visor-buscar-estado",
    `Coincidencia en ${actual.titulo || `página ${actual.pagina}`} (${estado.visor.indiceCoincidencia + 1} de ${total}).`
  );
  actualizarVisor();
}

function irACampoInforme(clave, bloqueId = "bloque-aspectos") {
  cerrarVisor();
  const seccion = elemento("seccion-informe");
  if (seccion && !seccion.hidden) {
    alternarSeccion("seccion-informe", true);
    const bloque = elemento(bloqueId);
    if (bloque) bloque.open = true;
    const campo = document.querySelector(`#campos-generales [data-clave="${clave}"] input, #campos-generales [data-clave="${clave}"] textarea`) || elemento(clave);
    if (campo) {
      campo.scrollIntoView({ behavior: "smooth", block: "center" });
      campo.focus({ preventScroll: true });
    }
  }
}

function elementosDeDocumentoEnInforme(nombreDoc) {
  const hallados = [];
  if (!nombreDoc || !estado.informe) return hallados;

  for (const [clave, rotulo] of ROTULOS_GENERALES) {
    const campo = estado.informe[clave];
    if (campo && campo.origen && campo.origen.documento === nombreDoc) {
      hallados.push({
        seccion: "Aspectos generales",
        rotulo,
        valor: campo.valor || "—",
        pagina: campo.origen.pagina || 1,
        claveCampo: clave,
        bloqueId: "bloque-aspectos",
      });
    }
  }
  for (const ob of estado.informe.obligaciones || []) {
    if (ob.origen && ob.origen.documento === nombreDoc) {
      hallados.push({
        seccion: "Obligación contractual",
        rotulo: `Obligación ${ob.numero}`,
        valor: ob.texto || "—",
        pagina: ob.origen.pagina || 1,
        claveCampo: "bloque-ejecucion",
        bloqueId: "bloque-ejecucion",
      });
    }
  }
  return hallados;
}

function pintarPestanaVerificar() {
  const contenedor = elemento("visor-verificar-contenido");
  if (!contenedor) return;
  contenedor.replaceChildren();

  const nombre = estado.visor.nombre;
  const vista = estado.visor.vistaPrevia;
  const docMeta = documentoEnExpedientePorNombre(nombre);
  const tipoDoc = (vista && vista.tipo) || (docMeta && docMeta.tipo) || "";

  // 1. Datos vinculados al documento actual
  const tarjetaDatos = document.createElement("section");
  tarjetaDatos.className = "visor-tarjeta visor-tarjeta--blanca";
  const h3Datos = document.createElement("h3");
  h3Datos.textContent = nombre
    ? `Datos del informe respaldados por «${nombre}»`
    : "Verificación del expediente";
  tarjetaDatos.append(h3Datos);

  const vinculados = elementosDeDocumentoEnInforme(nombre);
  if (!vinculados.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = estado.informe
      ? "Este documento no aparece citado directamente en campos generales u obligaciones del borrador; revisa si corresponde a un soporte de ejecución (póliza, factura, planilla PILA o antecedentes) o verifica sus valores en la pestaña «Vista previa y copia»."
      : "Carga y analiza el expediente para cruzar automáticamente los datos de este documento con los campos del informe GCCON-F-031.";
    tarjetaDatos.append(p);
  } else {
    const contTabla = document.createElement("div");
    contTabla.className = "tabla-contenedor";
    const tabla = document.createElement("table");
    tabla.className = "tabla";
    tabla.innerHTML =
      "<thead><tr><th scope='col'>Campo o sección</th><th scope='col'>Valor en el informe</th><th scope='col'>Página</th><th scope='col'>Acciones</th></tr></thead>";
    const tbody = document.createElement("tbody");
    for (const item of vinculados.slice(0, 40)) {
      const tr = tbody.insertRow();
      tr.insertCell().textContent = `${item.seccion} · ${item.rotulo}`;
      tr.insertCell().textContent = item.valor;
      tr.insertCell().textContent = item.pagina ? `Pág. ${item.pagina}` : "—";
      const tdAcc = tr.insertCell();
      tdAcc.className = "trazabilidad__acciones";

      const btnVerPag = document.createElement("button");
      btnVerPag.type = "button";
      btnVerPag.className = "boton boton--compacto";
      btnVerPag.textContent = `Ver pág. ${item.pagina}`;
      btnVerPag.addEventListener("click", () => {
        estado.visor.pagina = item.pagina || 1;
        cambiarPestanaVisor("vista");
        actualizarVisor();
      });

      const btnCopiar = document.createElement("button");
      btnCopiar.type = "button";
      btnCopiar.className = "boton boton--compacto";
      btnCopiar.textContent = "Copiar valor";
      btnCopiar.addEventListener("click", () =>
        copiarAlPortapapeles(item.valor, `Valor de «${item.rotulo}» copiado.`)
      );

      const btnIr = document.createElement("button");
      btnIr.type = "button";
      btnIr.className = "boton boton--compacto";
      btnIr.textContent = "Ir al informe";
      btnIr.addEventListener("click", () => irACampoInforme(item.claveCampo, item.bloqueId));

      tdAcc.append(btnVerPag, btnCopiar, btnIr);
    }
    tabla.append(tbody);
    contTabla.append(tabla);
    tarjetaDatos.append(contTabla);
  }
  contenedor.append(tarjetaDatos);

  // 2. Hallazgos vinculados a este documento
  const hallazgosDoc = (estado.hallazgos || []).filter((h) =>
    (h.evidencias || []).some((ev) => ev.origen && ev.origen.documento === nombre)
  );
  const tarjetaHallazgos = document.createElement("section");
  tarjetaHallazgos.className = "visor-tarjeta";
  const h3Hall = document.createElement("h3");
  h3Hall.textContent = `Hallazgos que citan este documento (${hallazgosDoc.length})`;
  tarjetaHallazgos.append(h3Hall);
  if (!hallazgosDoc.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = "No hay hallazgos del análisis que citen directamente este archivo.";
    tarjetaHallazgos.append(p);
  } else {
    const ul = document.createElement("ul");
    ul.className = "hallazgos";
    for (const h of hallazgosDoc) {
      ul.append(crearHallazgo(h));
    }
    tarjetaHallazgos.append(ul);
  }
  contenedor.append(tarjetaHallazgos);

  // 3. Verificación externa asistida según tipo de documento
  const tarjetaExterna = document.createElement("section");
  tarjetaExterna.className = "visor-tarjeta visor-tarjeta--blanca";
  const h3Ext = document.createElement("h3");
  h3Ext.textContent = "Verificación en portales oficiales";
  tarjetaExterna.append(h3Ext);

  if (tipoDoc === "poliza" || tipoDoc === "aprobacion_garantia") {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Contrasta el número de póliza, anexo, certificado y código de seguridad directamente en el portal oficial de la aseguradora (también disponible en la sección Garantías del informe).";
    tarjetaExterna.append(p);
    const zonaPortales = document.createElement("div");
    zonaPortales.className = "acciones";
    tarjetaExterna.append(zonaPortales);
    const cargarPortales = async () => {
      if (!estado.visor.portalesPoliza) {
        try {
          const resp = await pedir("/api/garantias/portales");
          estado.visor.portalesPoliza = resp.portales || [];
        } catch (_) {
          estado.visor.portalesPoliza = [];
        }
      }
      zonaPortales.replaceChildren();
      for (const portal of estado.visor.portalesPoliza) {
        const a = document.createElement("a");
        a.href = portal.url_consulta;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.className = "boton boton--compacto";
        a.textContent = `Portal ${portal.aseguradora}`;
        zonaPortales.append(a);
      }
    };
    cargarPortales();
  } else if (tipoDoc === "factura") {
    const cufe = (vista && vista.metadatos && vista.metadatos.cufe) || "";
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = cufe
      ? `CUFE detectado: ${cufe}. Valida su existencia y estado ante la DIAN antes de autorizar el pago.`
      : "Verifica el CUFE y la validación previa de la factura electrónica en el portal de la DIAN.";
    const acc = document.createElement("div");
    acc.className = "acciones";
    if (cufe) {
      const btnCufe = document.createElement("button");
      btnCufe.type = "button";
      btnCufe.className = "boton boton--compacto";
      btnCufe.textContent = "Copiar CUFE";
      btnCufe.addEventListener("click", () =>
        copiarAlPortapapeles(cufe, "CUFE copiado para consulta en la DIAN.")
      );
      acc.append(btnCufe);
    }
    const linkDian = document.createElement("a");
    linkDian.href = "https://catalogo-vpfe.dian.gov.co/User/SearchDocument";
    linkDian.target = "_blank";
    linkDian.rel = "noopener noreferrer";
    linkDian.className = "boton boton--compacto";
    linkDian.textContent = "Consultar factura en DIAN";
    acc.append(linkDian);
    tarjetaExterna.append(p, acc);
  } else if (tipoDoc === "antecedentes") {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Verifica la vigencia de los cuatro certificados obligatorios y el registro REDAM por cédula o NIT del contratista:";
    const acc = document.createElement("div");
    acc.className = "acciones";
    for (const portal of ENLACES_ANTECEDENTES_OFICIALES) {
      const a = document.createElement("a");
      a.href = portal.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.className = "boton boton--compacto";
      a.textContent = portal.nombre;
      acc.append(a);
    }
    tarjetaExterna.append(p, acc);
  } else {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Usa «Vista previa y copia» para contrastar cifras, fechas y firmas contra el documento original, o consulta el proceso en Datos Abiertos del SECOP II desde el paso 2.";
    tarjetaExterna.append(p);
  }
  contenedor.append(tarjetaExterna);
}

function pintarPestanaOrigen() {
  const contenedor = elemento("visor-origen-contenido");
  if (!contenedor) return;
  contenedor.replaceChildren();

  const nombre = estado.visor.nombre;
  const vista = estado.visor.vistaPrevia;
  const docMeta = documentoEnExpedientePorNombre(nombre);
  const tipo = (vista && vista.tipo) || (docMeta && docMeta.tipo) || "";
  const fuente =
    (vista && vista.fuente) || (estado.fuentes || []).find((f) => f.tipo === tipo) || null;

  const ficha = document.createElement("section");
  ficha.className = "visor-tarjeta";
  const h3Ficha = document.createElement("h3");
  h3Ficha.textContent = nombre ? `Procedencia de «${nombre}»` : "Procedencia de documentos";
  ficha.append(h3Ficha);

  if (fuente) {
    const lista = document.createElement("ul");
    lista.className = "plan-lista";
    const items = [
      ["Etapa contractual", fuente.etapa_legible || fuente.etapa],
      ["Categoría en el catálogo", fuente.nombre],
      ["Quién lo expide", fuente.expide],
      ["Dónde conseguirlo", fuente.donde],
      [
        "Qué alimenta en el informe",
        (fuente.campos || []).length
          ? fuente.campos.map(rotuloLegible).join("; ")
          : "Verificación técnica, legal o de precios del análisis",
      ],
    ];
    for (const [rot, val] of items) {
      const li = document.createElement("li");
      const strong = document.createElement("strong");
      strong.textContent = `${rot}: `;
      li.append(strong, document.createTextNode(val));
      lista.append(li);
    }
    ficha.append(lista);
  } else {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Este archivo no tiene una categoría del catálogo asociada todavía; puedes reasignar su tipo en la tabla de «1. Cargar los documentos».";
    ficha.append(p);
  }
  contenedor.append(ficha);

  // Matriz de origen de todos los campos del informe
  const matriz = document.createElement("section");
  matriz.className = "visor-tarjeta visor-tarjeta--blanca";
  const h3Matriz = document.createElement("h3");
  h3Matriz.textContent = "¿De dónde sale cada dato del informe?";
  matriz.append(h3Matriz);

  if (!estado.informe) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = "Analiza el expediente para ver la trazabilidad completa de campo, documento y página.";
    matriz.append(p);
    contenedor.append(matriz);
    return;
  }

  const contTabla = document.createElement("div");
  contTabla.className = "tabla-contenedor";
  const tabla = document.createElement("table");
  tabla.className = "tabla";
  tabla.innerHTML =
    "<thead><tr><th scope='col'>Dato del informe</th><th scope='col'>Valor actual</th><th scope='col'>Documento y página fuente</th><th scope='col'>Acciones</th></tr></thead>";
  const tbody = document.createElement("tbody");

  for (const [clave, rotulo] of ROTULOS_GENERALES) {
    const campo = estado.informe[clave] || {};
    const origen = campo.origen || null;
    const fuenteCampo = fuenteDeCampo(clave);
    const tr = tbody.insertRow();
    tr.insertCell().textContent = rotulo;
    tr.insertCell().textContent = campo.valor || "POR DILIGENCIAR";
    const tdOrigen = tr.insertCell();
    if (origen && origen.documento) {
      tdOrigen.textContent = origen.pagina
        ? `${origen.documento} (pág. ${origen.pagina})`
        : origen.documento;
    } else if (fuenteCampo) {
      tdOrigen.textContent = `Pendiente · fuente esperada: ${fuenteCampo.nombre}`;
    } else {
      tdOrigen.textContent = "Diligenciamiento del supervisor";
    }
    const tdAcc = tr.insertCell();
    tdAcc.className = "trazabilidad__acciones";
    if (origen && origen.documento && documentoEnExpedientePorNombre(origen.documento)) {
      const btnVer = document.createElement("button");
      btnVer.type = "button";
      btnVer.className = "boton boton--compacto";
      btnVer.textContent = origen.pagina ? `Abrir pág. ${origen.pagina}` : "Abrir fuente";
      btnVer.addEventListener("click", () => {
        abrirVisor(origen.documento, origen.pagina || 1, "vista");
      });
      tdAcc.append(btnVer);
    }
    if (campo.valor) {
      const btnCop = document.createElement("button");
      btnCop.type = "button";
      btnCop.className = "boton boton--compacto";
      btnCop.textContent = "Copiar";
      btnCop.addEventListener("click", () =>
        copiarAlPortapapeles(campo.valor, `Dato de «${rotulo}» copiado.`)
      );
      tdAcc.append(btnCop);
    }
  }
  tabla.append(tbody);
  contTabla.append(tabla);
  matriz.append(contTabla);
  contenedor.append(matriz);
}

function pintarPestanaFaltantes() {
  const contenedor = elemento("visor-faltantes-contenido");
  if (!contenedor) return;
  contenedor.replaceChildren();

  const cobertura = estado.cobertura;
  const plan = cobertura && cobertura.plan_accion;
  const obligatoriosFaltantes = (plan && plan.documentos_faltantes) || [];
  const complementariosFaltantes = ((cobertura && cobertura.fuentes) || []).filter(
    (f) => !f.presente && !f.obligatorio
  );
  const pendientes = Array.from(elemento("pendientes")?.querySelectorAll("li") || [])
    .slice(1)
    .map((li) => li.textContent.trim())
    .filter(Boolean);
  const sinVerificar = (estado.hallazgos || []).filter(
    (h) => h.certeza === "sin_verificar"
  );

  const resumenBarra = document.createElement("div");
  resumenBarra.className = "visor-tarjeta";
  const h3Res = document.createElement("h3");
  h3Res.textContent = "Resumen de lo que hace falta en el expediente";
  const pRes = document.createElement("p");
  pRes.className = "prosa";
  pRes.textContent = cobertura
    ? `Faltan ${obligatoriosFaltantes.length} documentos obligatorios para el informe, ${pendientes.length} campos generales por confirmar y ${sinVerificar.length} puntos sin verificación automática.`
    : "Analiza el expediente para calcular automáticamente los documentos, campos y verificaciones que hacen falta.";
  const btnCopiarLista = document.createElement("button");
  btnCopiarLista.type = "button";
  btnCopiarLista.className = "boton boton--compacto boton--principal";
  btnCopiarLista.textContent = "Copiar lista de faltantes";
  btnCopiarLista.addEventListener("click", () => {
    const lineas = ["DOCUMENTOS Y SOPORTES FALTANTES:"];
    for (const f of obligatoriosFaltantes) {
      lineas.push(`- ${f.nombre} (Para: ${(f.campos_pendientes || []).map(rotuloLegible).join(", ")}) — Dónde: ${f.donde}`);
    }
    if (pendientes.length) {
      lineas.push("", "CAMPOS DEL INFORME POR DILIGENCIAR:");
      for (const p of pendientes) lineas.push(`- ${p}`);
    }
    if (sinVerificar.length) {
      lineas.push("", "PUNTOS PENDIENTES DE VERIFICACIÓN:");
      for (const h of sinVerificar) lineas.push(`- [${h.regla}] ${h.titulo}: ${h.recomendacion}`);
    }
    copiarAlPortapapeles(lineas.join("\n"), "Lista de faltantes copiada al portapapeles.");
  });
  resumenBarra.append(h3Res, pRes, btnCopiarLista);
  contenedor.append(resumenBarra);

  const tarjetaDocs = document.createElement("section");
  tarjetaDocs.className = "visor-tarjeta visor-tarjeta--blanca";
  const h3Docs = document.createElement("h3");
  h3Docs.textContent = `Documentos obligatorios faltantes (${obligatoriosFaltantes.length})`;
  tarjetaDocs.append(h3Docs);
  if (!obligatoriosFaltantes.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = cobertura
      ? "No faltan documentos obligatorios para diligenciar el informe."
      : "Pendiente de análisis.";
    tarjetaDocs.append(p);
  } else {
    const ol = document.createElement("ol");
    ol.className = "plan-lista";
    for (const f of obligatoriosFaltantes) {
      const li = document.createElement("li");
      const strong = document.createElement("strong");
      strong.textContent = f.nombre;
      const pCompleta = document.createElement("p");
      pCompleta.className = "prosa";
      pCompleta.textContent = `Completa: ${(f.campos_pendientes || []).map(rotuloLegible).join("; ")}.`;
      const pDonde = document.createElement("p");
      pDonde.className = "prosa";
      pDonde.textContent = `Dónde conseguirlo: ${f.donde} (Expide: ${f.expide}).`;
      li.append(strong, pCompleta, pDonde);
      ol.append(li);
    }
    tarjetaDocs.append(ol);
  }
  contenedor.append(tarjetaDocs);

  if (pendientes.length || sinVerificar.length || complementariosFaltantes.length) {
    const tarjetaDetalle = document.createElement("section");
    tarjetaDetalle.className = "visor-tarjeta";
    const h3Det = document.createElement("h3");
    h3Det.textContent = "Campos por diligenciar y verificaciones pendientes";
    tarjetaDetalle.append(h3Det);
    const ul = document.createElement("ul");
    ul.className = "plan-lista";
    for (const campo of pendientes) {
      const li = document.createElement("li");
      li.textContent = `Campo pendiente en el informe: ${campo}`;
      ul.append(li);
    }
    for (const h of sinVerificar) {
      const li = document.createElement("li");
      li.textContent = `Sin verificar (${h.regla}): ${h.titulo} — ${h.recomendacion}`;
      ul.append(li);
    }
    for (const comp of complementariosFaltantes) {
      const li = document.createElement("li");
      li.textContent = `Documento de apoyo sin cargar: ${comp.nombre} (${comp.donde})`;
      ul.append(li);
    }
    tarjetaDetalle.append(ul);
    contenedor.append(tarjetaDetalle);
  }
}

function pintarPestanaSanciones() {
  const contenedor = elemento("visor-sanciones-contenido");
  if (!contenedor) return;
  contenedor.replaceChildren();

  const plan = estado.cobertura && estado.cobertura.plan_accion;
  const riesgos = (plan && plan.riesgos_sancion) || [];

  const cabecera = document.createElement("section");
  cabecera.className = "visor-tarjeta";
  const h3 = document.createElement("h3");
  h3.textContent = "Recomendaciones para evitar sanciones disciplinarias, fiscales y contractuales";
  const intro = document.createElement("p");
  intro.className = "prosa";
  intro.textContent = riesgos.length
    ? "Cada frente resume la norma colombiana aplicable, por qué aplica a este contrato y qué debes verificar o corregir antes de firmar o autorizar pagos."
    : "Analiza el expediente para cruzar sus hallazgos y documentos con los seis frentes sancionatorios de supervisión.";

  const btnCopiar = document.createElement("button");
  btnCopiar.type = "button";
  btnCopiar.className = "boton boton--compacto boton--principal";
  btnCopiar.textContent = "Copiar guía preventiva";
  btnCopiar.addEventListener("click", () => {
    const lineas = ["RECOMENDACIONES PARA EVITAR SANCIONES:"];
    for (const r of riesgos) {
      lineas.push(
        `[${ETIQUETAS_NIVEL_RIESGO[r.nivel] || r.nivel}] ${r.identificador} — ${r.frente}`,
        `Norma: ${r.norma}`,
        `Diagnóstico: ${r.diagnostico}`,
        `Acción preventiva: ${r.recomendacion_preventiva}`,
        ""
      );
    }
    copiarAlPortapapeles(lineas.join("\n"), "Guía preventiva para evitar sanciones copiada.");
  });
  cabecera.append(h3, intro);
  if (riesgos.length) cabecera.append(btnCopiar);
  contenedor.append(cabecera);

  if (!riesgos.length) return;

  const lista = document.createElement("div");
  lista.className = "visor-riesgos";
  for (const riesgo of riesgos) {
    const tarjeta = document.createElement("article");
    tarjeta.className = `visor-riesgo visor-riesgo--${riesgo.nivel}`;

    const cabeza = document.createElement("div");
    cabeza.className = "visor-riesgo__cabeza";
    const titulo = document.createElement("strong");
    titulo.textContent = `${riesgo.identificador} · ${riesgo.frente}`;
    const insignia = document.createElement("span");
    insignia.className = "visor-riesgo__insignia";
    insignia.textContent = ETIQUETAS_NIVEL_RIESGO[riesgo.nivel] || riesgo.nivel;
    cabeza.append(titulo, insignia);

    const pNorma = document.createElement("p");
    pNorma.className = "plan-lista__nota";
    pNorma.textContent = `Fundamento: ${riesgo.norma}`;

    const pRiesgo = document.createElement("p");
    pRiesgo.className = "prosa";
    pRiesgo.textContent = `Riesgo sancionatorio: ${riesgo.consecuencia_potencial}`;

    const pDiag = document.createElement("p");
    pDiag.className = "prosa";
    pDiag.textContent = `Situación actual: ${riesgo.diagnostico}`;

    const pAccion = document.createElement("p");
    pAccion.className = "prosa semaforo-tarjeta__accion";
    pAccion.textContent = `Cómo evitar sanción: ${riesgo.recomendacion_preventiva}`;

    tarjeta.append(cabeza, pNorma, pRiesgo, pDiag, pAccion);

    if (Array.isArray(riesgo.documentos_relacionados) && riesgo.documentos_relacionados.length) {
      const accDocs = document.createElement("div");
      accDocs.className = "acciones";
      for (const nombreDoc of riesgo.documentos_relacionados) {
        if (!documentoEnExpedientePorNombre(nombreDoc)) continue;
        const btnDoc = document.createElement("button");
        btnDoc.type = "button";
        btnDoc.className = "boton boton--compacto";
        btnDoc.textContent = `Ver ${nombreDoc}`;
        btnDoc.addEventListener("click", () => abrirVisor(nombreDoc, 1, "vista"));
        accDocs.append(btnDoc);
      }
      if (accDocs.childElementCount) tarjeta.append(accDocs);
    }

    lista.append(tarjeta);
  }
  contenedor.append(lista);
}
