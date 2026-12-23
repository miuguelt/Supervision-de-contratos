/* Módulo documentos_generables.js — Centro unificado de descargas y correos del contrato activo. */

import { elemento, estado, mostrarAviso } from "./estado.js";
import { descargarAnexo, exportarExcelModificacion, generarInforme } from "./informe.js";
import { irABloqueInforme, mostrarVista } from "./navegacion.js";

const ETIQUETAS_FORMATO = {
  docx: "Word",
  xlsx: "Excel",
  pdf: "PDF",
  zip: "ZIP",
  html: "HTML",
  svg: "QR",
  correo: "Correo",
};

const ETIQUETAS_ESTADO = {
  listo: "Listo",
  borrador: "Con pendientes",
  no_disponible: "No disponible",
};

const estadoLocal = {
  contratoId: "",
  pagoId: "",
  catalogo: null,
  cargando: false,
  error: "",
  texto: "",
  formato: "",
  estadoFiltro: "",
};

function normalizar(texto) {
  return String(texto || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function crearNodo(etiqueta, clase, texto) {
  const nodo = document.createElement(etiqueta);
  if (clase) nodo.className = clase;
  if (texto !== undefined) nodo.textContent = texto;
  return nodo;
}

async function copiarCorreo(doc) {
  const partes = [];
  if (doc.correo_asunto) partes.push(`Asunto: ${doc.correo_asunto}`);
  if (doc.correo_cuerpo) partes.push(doc.correo_cuerpo);
  const texto = partes.join("\n\n");
  if (!texto) {
    mostrarAviso("aviso-documentos-generables", "Este borrador de correo no tiene contenido aún.", true);
    return;
  }
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(texto);
    } else {
      const area = document.createElement("textarea");
      area.value = texto;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    mostrarAviso("aviso-documentos-generables", `Correo «${doc.titulo}» copiado al portapapeles.`);
  } catch (_error) {
    mostrarAviso("aviso-documentos-generables", "No se pudo copiar el correo automáticamente.", true);
  }
}

async function ejecutarAccionDocumento(doc) {
  if (doc.estado === "no_disponible") return;
  if (doc.accion === "generar_informe") {
    await generarInforme("final");
    return;
  }
  if (doc.accion === "generar_adicion") {
    await generarInforme("adicion");
    return;
  }
  if (doc.accion === "generar_anexo") {
    await descargarAnexo();
    return;
  }
  if (doc.accion === "exportar_mod_excel") {
    await exportarExcelModificacion();
    return;
  }
  if (doc.accion === "copiar") {
    await copiarCorreo(doc);
    return;
  }
  if (doc.accion === "abrir" && doc.url) {
    window.open(doc.url, "_blank", "noopener");
    return;
  }
  if (doc.accion === "descargar" && doc.url) {
    const enlace = document.createElement("a");
    enlace.href = doc.url;
    enlace.download = "";
    enlace.rel = "noopener";
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
  }
}

function etiquetaAccion(doc) {
  if (doc.accion === "copiar") return "Copiar correo";
  if (doc.accion === "abrir") return "Abrir";
  if (doc.accion === "generar_informe") return "Descargar informe (.docx)";
  if (doc.accion === "generar_adicion") return "Descargar adición (.docx)";
  if (doc.accion === "generar_anexo") return "Descargar anexo (.docx)";
  if (doc.accion === "exportar_mod_excel") return "Descargar Excel";
  return "Descargar";
}

function coincideFiltro(doc) {
  if (estadoLocal.formato && doc.formato !== estadoLocal.formato) return false;
  if (estadoLocal.estadoFiltro && doc.estado !== estadoLocal.estadoFiltro) return false;
  if (!estadoLocal.texto) return true;
  const aguja = normalizar(estadoLocal.texto);
  const pajar = normalizar(
    `${doc.titulo} ${doc.descripcion} ${doc.motivo} ${ETIQUETAS_FORMATO[doc.formato] || doc.formato}`
  );
  return pajar.includes(aguja);
}

function construirTarjetaDocumento(doc) {
  const claseEstado = doc.estado === "no_disponible" ? "no-disponible" : doc.estado;
  const card = crearNodo("article", `doc-card doc-card--${claseEstado}`);
  card.dataset.docCodigo = doc.codigo;
  card.dataset.docEstado = doc.estado;
  card.dataset.docFormato = doc.formato;

  const cuerpo = crearNodo("div");
  const cabeza = crearNodo("div", "doc-card__cabeza");
  cabeza.append(crearNodo("h3", "doc-card__titulo", doc.titulo));

  const etiquetas = crearNodo("div", "doc-card__etiquetas");
  etiquetas.append(
    crearNodo("span", "doc-badge", ETIQUETAS_FORMATO[doc.formato] || doc.formato),
    crearNodo("span", `doc-badge doc-badge--${claseEstado}`, ETIQUETAS_ESTADO[doc.estado] || doc.estado)
  );
  cabeza.append(etiquetas);

  const desc = crearNodo("p", "prosa doc-card__descripcion", doc.descripcion);
  const motivo = crearNodo("p", "prosa doc-card__motivo", doc.motivo);
  cuerpo.append(cabeza, desc, motivo);

  const acciones = crearNodo("div", "doc-card__acciones");
  const btnAccion = crearNodo(
    "button",
    doc.estado === "no_disponible" ? "boton boton--compacto" : "boton boton--compacto boton--principal",
    etiquetaAccion(doc)
  );
  btnAccion.type = "button";
  btnAccion.disabled = doc.estado === "no_disponible";
  btnAccion.dataset.docAccion = doc.codigo;
  btnAccion.addEventListener("click", () => ejecutarAccionDocumento(doc));
  acciones.append(btnAccion);

  if (doc.vista_completar && doc.etiqueta_completar) {
    const btnIr = crearNodo("button", "boton boton--compacto", doc.etiqueta_completar);
    btnIr.type = "button";
    btnIr.dataset.docIr = doc.vista_completar;
    btnIr.addEventListener("click", () => {
      if (doc.bloque_completar) irABloqueInforme(doc.bloque_completar);
      else mostrarVista(doc.vista_completar);
    });
    acciones.append(btnIr);
  }

  card.append(cuerpo, acciones);
  return card;
}

function construirSelectorPago(catalogo, codigoCategoria) {
  if (!catalogo.pagos || catalogo.pagos.length <= 1) return null;
  if (codigoCategoria !== "pago" && codigoCategoria !== "autorizacion") return null;

  const envoltura = crearNodo("label", "docs-selector-pago");
  envoltura.append(crearNodo("span", "", "Trámite:"));
  const select = crearNodo("select");
  select.setAttribute("aria-label", "Seleccionar trámite de pago para sus documentos");
  select.dataset.docsSelectorPago = codigoCategoria;
  for (const pago of catalogo.pagos) {
    const opt = crearNodo("option", "", pago.etiqueta);
    opt.value = pago.identificador;
    opt.selected = pago.identificador === catalogo.pago_seleccionado_id;
    select.append(opt);
  }
  select.addEventListener("change", () => {
    estadoLocal.pagoId = select.value;
    cargarDocumentosGenerables({ pagoId: select.value });
  });
  envoltura.append(select);
  return envoltura;
}

export function pintarDocumentosGenerables() {
  const vacio = elemento("documentos-generables-vacio");
  const contenido = elemento("documentos-generables-contenido");
  const cargando = elemento("documentos-generables-cargando");
  const errorBox = elemento("documentos-generables-error");
  const grupos = elemento("documentos-generables-grupos");
  const sinResultados = elemento("documentos-generables-sin-resultados");
  if (!vacio || !contenido || !grupos) return;

  const hayContrato = Boolean(estado.analisis);
  vacio.hidden = hayContrato;
  if (!hayContrato) {
    contenido.hidden = true;
    if (cargando) cargando.hidden = true;
    if (errorBox) errorBox.hidden = true;
    return;
  }

  if (cargando) cargando.hidden = !estadoLocal.cargando;
  if (errorBox) {
    errorBox.hidden = !estadoLocal.error;
    const msg = elemento("documentos-generables-error-texto");
    if (msg && estadoLocal.error) msg.textContent = estadoLocal.error;
  }

  const catalogo = estadoLocal.catalogo;
  contenido.hidden = !catalogo || estadoLocal.cargando;
  if (!catalogo) return;

  const conteos = [
    ["docs-conteo-total", catalogo.total],
    ["docs-conteo-listos", catalogo.listos],
    ["docs-conteo-borradores", catalogo.borradores],
    ["docs-conteo-no-disponibles", catalogo.no_disponibles],
  ];
  for (const [id, valor] of conteos) {
    const nodo = elemento(id);
    if (nodo) nodo.textContent = String(valor ?? 0);
  }

  grupos.replaceChildren();
  let visibles = 0;

  for (const cat of catalogo.categorias || []) {
    const items = (catalogo.documentos || []).filter(
      (doc) => doc.categoria === cat.codigo && coincideFiltro(doc)
    );
    if (!items.length) continue;
    visibles += items.length;

    const seccion = crearNodo("section", "tarjeta docs-categoria");
    seccion.dataset.docsCategoria = cat.codigo;

    const cabeza = crearNodo("div", "docs-categoria__cabeza");
    const info = crearNodo("div");
    info.append(
      crearNodo("h2", "docs-categoria__titulo", cat.titulo),
      crearNodo("p", "prosa", cat.descripcion)
    );

    const meta = crearNodo("div", "docs-categoria__meta");
    const selector = construirSelectorPago(catalogo, cat.codigo);
    if (selector) meta.append(selector);
    meta.append(crearNodo("span", "tarjeta__insignia", `${items.length} documento${items.length === 1 ? "" : "s"}`));
    cabeza.append(info, meta);

    const grid = crearNodo("div", "docs-lista");
    for (const doc of items) grid.append(construirTarjetaDocumento(doc));

    seccion.append(cabeza, grid);
    grupos.append(seccion);
  }

  if (sinResultados) sinResultados.hidden = visibles > 0;
}

export async function cargarDocumentosGenerables({ pagoId = "", silencioso = false } = {}) {
  const clave = estado.analisis;
  if (!clave) {
    estadoLocal.catalogo = null;
    estadoLocal.contratoId = "";
    pintarDocumentosGenerables();
    return;
  }

  const pagoConsulta = pagoId || (estadoLocal.contratoId === clave ? estadoLocal.pagoId : "");
  estadoLocal.contratoId = clave;
  estadoLocal.cargando = true;
  estadoLocal.error = "";
  pintarDocumentosGenerables();

  const sufijo = pagoConsulta ? `?pago_id=${encodeURIComponent(pagoConsulta)}` : "";
  try {
    const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/documentos-generables${sufijo}`);
    if (!resp.ok) {
      throw new Error(`Error ${resp.status} al consultar la documentación del contrato.`);
    }
    const datos = await resp.json();
    estadoLocal.catalogo = datos;
    estadoLocal.pagoId = datos.pago_seleccionado_id || "";
    if (!silencioso) mostrarAviso("aviso-documentos-generables", "");
  } catch (error) {
    estadoLocal.error = error?.message || "No se pudo cargar la lista de documentos generables.";
    if (!silencioso) mostrarAviso("aviso-documentos-generables", estadoLocal.error, true);
  } finally {
    estadoLocal.cargando = false;
    pintarDocumentosGenerables();
  }
}

export function conectarEventosDocumentosGenerables() {
  const buscar = elemento("docs-filtro-texto");
  const formato = elemento("docs-filtro-formato");
  const est = elemento("docs-filtro-estado");
  const limpiar = elemento("docs-btn-limpiar-filtros");
  const actualizar = elemento("docs-btn-actualizar");
  const reintentar = elemento("docs-btn-reintentar");

  if (buscar) {
    buscar.addEventListener("input", () => {
      estadoLocal.texto = buscar.value || "";
      pintarDocumentosGenerables();
    });
  }
  if (formato) {
    formato.addEventListener("change", () => {
      estadoLocal.formato = formato.value || "";
      pintarDocumentosGenerables();
    });
  }
  if (est) {
    est.addEventListener("change", () => {
      estadoLocal.estadoFiltro = est.value || "";
      pintarDocumentosGenerables();
    });
  }
  if (limpiar) {
    limpiar.addEventListener("click", () => {
      estadoLocal.texto = "";
      estadoLocal.formato = "";
      estadoLocal.estadoFiltro = "";
      if (buscar) buscar.value = "";
      if (formato) formato.value = "";
      if (est) est.value = "";
      pintarDocumentosGenerables();
    });
  }
  if (actualizar) {
    actualizar.addEventListener("click", () => cargarDocumentosGenerables());
  }
  if (reintentar) {
    reintentar.addEventListener("click", () => cargarDocumentosGenerables());
  }
}
