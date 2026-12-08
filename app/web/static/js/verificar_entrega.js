/*
  Vista pública móvil-primera para verificar entregas parciales o totales mediante enlace compartido.
*/

"use strict";

import {
  abrirModalCamara,
  abrirModalFinalizarRecibida,
  abrirVisorFotos,
  prepararArchivosParaSubida,
} from "./modulos/entrega_captura.js";
import { construirTituloYDescripcion } from "./modulos/texto.js";

const CLAVE_VERIFICADOR = "cgao_entrega_verificador";

const pubEstado = {
  token: "",
  datos: null,
  filtro: "todos",
  filtroFotos: "todas",
  busqueda: "",
  vista: "elementos",
  abiertoParcialId: "",
  toastTimer: null,
};

function pubEl(id) {
  return document.getElementById(id);
}

function crearIconoCamara() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "18");
  svg.setAttribute("height", "18");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path1 = document.createElementNS(ns, "path");
  path1.setAttribute("d", "M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z");
  const circle = document.createElementNS(ns, "circle");
  circle.setAttribute("cx", "12");
  circle.setAttribute("cy", "13");
  circle.setAttribute("r", "4");
  svg.append(path1, circle);
  return svg;
}

function pubAviso(texto, esError = false) {
  const nodo = pubEl("pub-aviso-general");
  if (nodo) {
    nodo.textContent = texto || "";
    nodo.classList.toggle("aviso--error", Boolean(esError));
    nodo.hidden = !texto;
  }
  const toast = pubEl("pub-toast");
  if (toast) {
    if (pubEstado.toastTimer) {
      clearTimeout(pubEstado.toastTimer);
      pubEstado.toastTimer = null;
    }
    if (!texto) {
      toast.hidden = true;
      toast.textContent = "";
      return;
    }
    toast.textContent = texto;
    toast.classList.toggle("entrega-toast--error", Boolean(esError));
    toast.hidden = false;
    pubEstado.toastTimer = setTimeout(() => {
      toast.hidden = true;
    }, esError ? 4500 : 2800);
  }
}

function actualizarResumenIdentificacion(forzarEditar = false) {
  const campo = pubEl("pub-verificador-nombre");
  const resumen = pubEl("pub-ident-resumen");
  const formulario = pubEl("pub-ident-formulario");
  const textoEl = pubEl("pub-ident-nombre-texto");
  const valor = campo ? campo.value.trim() : "";

  if (!forzarEditar && valor) {
    if (textoEl) textoEl.textContent = valor;
    if (resumen) resumen.hidden = false;
    if (formulario) formulario.hidden = true;
  } else {
    if (resumen) resumen.hidden = true;
    if (formulario) formulario.hidden = false;
  }
}

function obtenerNombreVerificador() {
  const campo = pubEl("pub-verificador-nombre");
  const valor = campo ? campo.value.trim() : "";
  if (!valor) {
    actualizarResumenIdentificacion(true);
    pubAviso("Escribe tu nombre antes de marcar elementos o tomar fotos.", true);
    if (campo) campo.focus();
    return "";
  }
  try {
    localStorage.setItem(CLAVE_VERIFICADOR, valor);
  } catch (_err) {
    // Modo privado sin almacenamiento local.
  }
  actualizarResumenIdentificacion(false);
  return valor;
}

function formatearFechaCorta(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("es-CO", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch (_err) {
    return iso;
  }
}

function recibidaEnCursoPublica() {
  const recibidas = pubEstado.datos?.verificacion?.recibidas || [];
  return recibidas.find((r) => r.estado === "en_curso") || null;
}

function mapaPartidasEnCurso() {
  const mapa = new Map();
  const activa = recibidaEnCursoPublica();
  if (!activa) return mapa;
  for (const p of activa.partidas || []) {
    mapa.set(p.elemento_id, p);
  }
  return mapa;
}

function construirListaFotosVisor(elemento, activa, cerrada) {
  const fotos = [];
  for (const ev of elemento.evidencias || []) {
    if (!(ev.tipo_mime || "").startsWith("image/")) continue;
    const urlEv = `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/evidencias/${encodeURIComponent(ev.archivo)}`;
    fotos.push({
      url: urlEv,
      urlDescarga: `${urlEv}?descargar=true`,
      nombreArchivo: ev.nombre_original || ev.archivo,
      titulo: `${elemento.numero}. ${elemento.descripcion}`,
      meta: `Subido por ${ev.subido_por || "Sin nombre"} el ${formatearFechaCorta(ev.subido_en)}`,
      puedeEliminar: Boolean(!cerrada && activa && ev.recibida_id === activa.identificador),
      elementoId: elemento.identificador,
      evidenciaId: ev.identificador,
    });
  }
  return fotos;
}

async function enviarPartidaPublica(elementoId, { cantidad, observacion, permitirExcedente = false }) {
  const verificador = obtenerNombreVerificador();
  if (!verificador) return;
  pubAviso("Guardando registro en la recibida actual…");
  const carga = {
    elemento_id: elementoId,
    cantidad: String(cantidad),
    verificado_por: verificador,
    permitir_excedente: permitirExcedente,
  };
  if (observacion !== undefined) {
    carga.observacion = observacion;
  }
  try {
    const resp = await fetch(
      `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/recibidas/partida`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(carga),
      }
    );
    const datos = await resp.json();
    if (!resp.ok) {
      if (resp.status === 409 && String(datos.detail || "").includes("supera lo contratado")) {
        const confirmar = window.confirm(
          `${datos.detail}\n\n¿Deseas registrar de todas formas esa cantidad?`
        );
        if (confirmar) {
          return enviarPartidaPublica(elementoId, {
            cantidad,
            observacion,
            permitirExcedente: true,
          });
        }
      }
      throw new Error(datos.detail || "No se pudo guardar el registro.");
    }
    pubEstado.datos = datos;
    pubEstado.abiertoParcialId = "";
    pubAviso("Registro guardado en la recibida actual.");
    pintarEntregaPublica({ preservarScroll: true });
  } catch (error) {
    pubAviso(error.message, true);
  }
}

async function guardarCabeceraRecibidaPublica() {
  const verificador = obtenerNombreVerificador();
  if (!verificador) return;
  pubAviso("Guardando datos de la recibida…");
  try {
    const resp = await fetch(
      `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/recibidas`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recibido_por: verificador,
          entregado_por: pubEl("pub-recibida-entregado-por")?.value.trim() || "",
          numero_remision: pubEl("pub-recibida-remision")?.value.trim() || "",
          observacion: pubEl("pub-recibida-obs")?.value.trim() || "",
        }),
      }
    );
    const datos = await resp.json();
    if (!resp.ok) {
      throw new Error(datos.detail || "No se pudieron guardar los datos de la recibida.");
    }
    pubEstado.datos = datos;
    pubAviso("Datos de la recibida guardados.");
    pintarEntregaPublica({ preservarScroll: true });
  } catch (error) {
    pubAviso(error.message, true);
  }
}

async function subirEvidenciasPublicas(elementoId, archivos) {
  const verificador = obtenerNombreVerificador();
  if (!verificador || !archivos || !archivos.length) return;
  pubAviso(`Subiendo ${archivos.length} evidencia(s)…`);
  const preparados = await prepararArchivosParaSubida(archivos);
  const formulario = new FormData();
  formulario.append("subido_por", verificador);
  for (const archivo of preparados) {
    formulario.append("archivos", archivo);
  }
  const resp = await fetch(
    `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/elementos/${encodeURIComponent(elementoId)}/evidencias`,
    {
      method: "POST",
      body: formulario,
    }
  );
  const datos = await resp.json();
  if (!resp.ok) {
    throw new Error(datos.detail || "No se pudo subir la evidencia.");
  }
  pubEstado.datos = datos;
  pubAviso("Evidencia guardada en la recibida actual.");
  pintarEntregaPublica({ preservarScroll: true });
}

async function eliminarEvidenciaPublica(elementoId, evidenciaId) {
  pubAviso("Eliminando foto de la recibida actual…");
  try {
    const resp = await fetch(
      `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/elementos/${encodeURIComponent(elementoId)}/evidencias/${encodeURIComponent(evidenciaId)}`,
      { method: "DELETE" }
    );
    const datos = await resp.json();
    if (!resp.ok) {
      throw new Error(datos.detail || "No se pudo eliminar la foto.");
    }
    pubEstado.datos = datos;
    pubAviso("Foto eliminada.");
    pintarEntregaPublica({ preservarScroll: true });
    return true;
  } catch (error) {
    pubAviso(error.message, true);
    return false;
  }
}

async function finalizarRecibidaPublicaFlow(carga) {
  const resp = await fetch(
    `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/recibidas/finalizar`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(carga),
    }
  );
  const datos = await resp.json();
  if (!resp.ok) {
    throw new Error(datos.detail || "No se pudo finalizar la recibida.");
  }
  const finalizadas = (datos.verificacion?.recibidas || []).filter(
    (r) => r.estado === "finalizada"
  );
  const ultima = finalizadas[finalizadas.length - 1];
  pubEstado.datos = datos;
  pubEstado.vista = "recibidas";
  pubAviso(
    ultima
      ? `Recibida #${ultima.numero} finalizada. Ya puedes ver o imprimir su reporte.`
      : "Recibida finalizada."
  );
  pintarEntregaPublica();
  if (ultima && datos.url_reporte) {
    window.open(
      `${datos.url_reporte}?recibida_id=${encodeURIComponent(ultima.identificador)}`,
      "_blank",
      "noopener"
    );
  }
}

function crearMiniaturaEvidencia({ ev, elem, activa, cerrada, fotosVisor, esPublica = true }) {
  const urlEv = `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/evidencias/${encodeURIComponent(ev.archivo)}`;
  const itemGal = document.createElement("div");
  itemGal.className = "entrega-miniatura";
  const esDeRecibidaActual = Boolean(activa && ev.recibida_id === activa.identificador);

  if ((ev.tipo_mime || "").startsWith("image/")) {
    const btnImg = document.createElement("button");
    btnImg.type = "button";
    btnImg.className = "entrega-miniatura__btn";
    btnImg.setAttribute("aria-label", `Ver foto de ${elem.descripcion}`);
    const img = document.createElement("img");
    img.src = urlEv;
    img.alt = ev.nombre_original || `Evidencia fotográfica de ${elem.descripcion}`;
    img.decoding = "async";
    img.addEventListener("error", () => {
      itemGal.classList.add("entrega-miniatura--error");
    });
    btnImg.append(img);
    if (esDeRecibidaActual) {
      const marca = document.createElement("span");
      marca.className = "entrega-miniatura__etiqueta";
      marca.textContent = "Hoy";
      btnImg.append(marca);
    }
    btnImg.addEventListener("click", () => {
      const idx = Math.max(
        0,
        fotosVisor.findIndex((f) => f.evidenciaId === ev.identificador)
      );
      abrirVisorFotos({
        modalId: "pub-modal-foto",
        fotos: fotosVisor,
        indiceInicial: idx,
        onEliminar: (fotoVisor) =>
          eliminarEvidenciaPublica(fotoVisor.elementoId, fotoVisor.evidenciaId),
      });
    });
    itemGal.append(btnImg);
  } else {
    const enlacePdf = document.createElement("a");
    enlacePdf.href = urlEv;
    enlacePdf.target = "_blank";
    enlacePdf.rel = "noopener";
    enlacePdf.className = "boton boton--compacto";
    enlacePdf.textContent = ev.nombre_original || "Ver soporte PDF";
    itemGal.append(enlacePdf);
  }

  if (esPublica && !cerrada && esDeRecibidaActual) {
    const btnDel = document.createElement("button");
    btnDel.type = "button";
    btnDel.className = "entrega-miniatura__borrar";
    btnDel.setAttribute("aria-label", `Eliminar foto ${ev.nombre_original || ev.archivo}`);
    btnDel.textContent = "×";
    btnDel.addEventListener("click", () => eliminarEvidenciaPublica(elem.identificador, ev.identificador));
    itemGal.append(btnDel);
  }
  return itemGal;
}

function pintarGaleriaPublica() {
  const cont = pubEl("pub-fotos-lista");
  const conteoEl = pubEl("pub-fotos-conteo");
  if (!cont) return;
  cont.replaceChildren();

  const verif = pubEstado.datos?.verificacion || {};
  const cerrada = Boolean(verif.cerrada);
  const activa = recibidaEnCursoPublica();
  const soloEnCurso = pubEstado.filtroFotos === "en_curso";

  let totalMostradas = 0;
  const grupos = [];

  for (const elem of verif.elementos || []) {
    const evs = (elem.evidencias || []).filter((ev) => {
      if (!soloEnCurso) return true;
      return Boolean(activa && ev.recibida_id === activa.identificador);
    });
    if (evs.length) {
      totalMostradas += evs.length;
      grupos.push({ elem, evs });
    }
  }

  if (conteoEl) conteoEl.textContent = String(totalMostradas);

  if (!grupos.length) {
    const vacio = document.createElement("div");
    vacio.className = "entrega-estado-vacio";
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = soloEnCurso
      ? "Aún no has tomado fotos en esta recibida."
      : "Todavía no hay fotos registradas en este contrato. Ve a «Elementos» y toca «Tomar fotos».";
    vacio.append(p);
    cont.append(vacio);
    return;
  }

  for (const { elem, evs } of grupos) {
    const grupo = document.createElement("article");
    grupo.className = "entrega-galeria-grupo";

    const cabeza = document.createElement("div");
    cabeza.className = "tarjeta__cabeza";
    const h3 = document.createElement("h3");
    h3.textContent = `${elem.numero}. ${elem.descripcion}`;
    cabeza.append(h3);

    if (!cerrada) {
      const btnMasFotos = document.createElement("button");
      btnMasFotos.type = "button";
      btnMasFotos.className = "boton boton--compacto";
      btnMasFotos.textContent = "+ Fotos";
      btnMasFotos.addEventListener("click", () => {
        const verificador = obtenerNombreVerificador();
        if (!verificador) return;
        abrirModalCamara({
          titulo: `${elem.numero}. ${elem.descripcion}`,
          fotosExistentes: (elem.evidencias || []).length,
          onSubirFotos: (archivos) => subirEvidenciasPublicas(elem.identificador, archivos),
        });
      });
      cabeza.append(btnMasFotos);
    }

    const rejilla = document.createElement("div");
    rejilla.className = "entrega-galeria entrega-galeria--amplia";
    const fotosVisor = construirListaFotosVisor(
      { ...elem, evidencias: evs },
      activa,
      cerrada
    );
    for (const ev of evs) {
      rejilla.append(
        crearMiniaturaEvidencia({ ev, elem, activa, cerrada, fotosVisor })
      );
    }

    grupo.append(cabeza, rejilla);
    cont.append(grupo);
  }
}

function pintarRecibidasPublicas() {
  const cont = pubEl("pub-recibidas-lista");
  if (!cont) return;
  cont.replaceChildren();
  const verif = pubEstado.datos?.verificacion || {};
  const recibidas = verif.recibidas || [];
  const urlBaseReporte = pubEstado.datos?.url_reporte || "";

  if (!recibidas.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = "Aún no se ha registrado ninguna recibida en este contrato.";
    cont.append(p);
    return;
  }

  for (const rec of [...recibidas].reverse()) {
    const tarjeta = document.createElement("article");
    tarjeta.className = "entrega-recibida-card";
    const fotosCount = (verif.elementos || []).reduce(
      (acc, el) =>
        acc + (el.evidencias || []).filter((ev) => ev.recibida_id === rec.identificador).length,
      0
    );
    const fecha = formatearFechaCorta(rec.finalizada_en || rec.iniciada_en);
    const estadoTxt =
      rec.estado === "finalizada" ? "Finalizada" : rec.estado === "anulada" ? "Anulada" : "En curso";

    const cabeza = document.createElement("div");
    cabeza.className = "tarjeta__cabeza";
    const h3 = document.createElement("h3");
    h3.textContent = `Recibida #${rec.numero}`;
    const badge = document.createElement("span");
    badge.className = `tarjeta__insignia ${rec.estado === "anulada" ? "tarjeta__insignia--alerta" : ""}`;
    badge.textContent = estadoTxt;
    cabeza.append(h3, badge);

    const meta = document.createElement("p");
    meta.className = "entrega-tarjeta__meta";
    const partes = [
      fecha || "Sin fecha",
      rec.recibido_por ? `Recibió: ${rec.recibido_por}` : "",
      rec.numero_remision ? `Remisión: ${rec.numero_remision}` : "",
      `${(rec.partidas || []).length} ítem(s) · ${fotosCount} foto(s)`,
    ].filter(Boolean);
    meta.textContent = partes.join(" · ");

    const acciones = document.createElement("div");
    acciones.className = "acciones";
    if (urlBaseReporte && rec.estado !== "anulada") {
      const aRep = document.createElement("a");
      aRep.className = "boton boton--compacto boton--principal";
      aRep.href = `${urlBaseReporte}?recibida_id=${encodeURIComponent(rec.identificador)}`;
      aRep.target = "_blank";
      aRep.rel = "noopener";
      aRep.textContent = "Ver / Imprimir reporte";
      acciones.append(aRep);
    }

    tarjeta.append(cabeza, meta, acciones);
    cont.append(tarjeta);
  }
}

function pintarEntregaPublica({ preservarScroll = false } = {}) {
  const datos = pubEstado.datos;
  if (!datos) return;
  const scrollPrevio = preservarScroll ? window.scrollY : null;
  const verif = datos.verificacion || {};
  const resumen = datos.resumen || {};
  const cerrada = Boolean(verif.cerrada);
  const activa = recibidaEnCursoPublica();
  const partidasActivas = mapaPartidasEnCurso();

  const meta = pubEl("pub-contrato-meta");
  if (meta) {
    const partes = [datos.contrato || datos.numero_proceso || "Contrato", datos.contratista].filter(
      Boolean
    );
    meta.textContent = partes.join(" · ");
  }

  const objDetalle = pubEl("pub-objeto-detalle");
  const objTexto = pubEl("pub-objeto-texto");
  if (objDetalle && objTexto) {
    const tieneObj = Boolean(datos.objeto && datos.objeto.trim());
    objDetalle.hidden = !tieneObj;
    objTexto.textContent = datos.objeto || "";
  }

  const btnRepGen = pubEl("pub-btn-reporte-general");
  if (btnRepGen) {
    btnRepGen.hidden = !datos.url_reporte;
    btnRepGen.href = datos.url_reporte || "#";
  }
  const btnRepHist = pubEl("pub-btn-reporte-historial");
  if (btnRepHist) {
    btnRepHist.href = datos.url_reporte || "#";
  }

  const insigniaEstado = pubEl("pub-estado-recepcion");
  if (insigniaEstado) {
    insigniaEstado.textContent = cerrada ? "Recepción cerrada" : "Recepción abierta";
    insigniaEstado.classList.toggle("tarjeta__insignia--alerta", cerrada);
  }

  if (activa) {
    const inpEnt = pubEl("pub-recibida-entregado-por");
    const inpRem = pubEl("pub-recibida-remision");
    const inpObs = pubEl("pub-recibida-obs");
    if (inpEnt && !inpEnt.matches(":focus")) inpEnt.value = activa.entregado_por || "";
    if (inpRem && !inpRem.matches(":focus")) inpRem.value = activa.numero_remision || "";
    if (inpObs && !inpObs.matches(":focus")) inpObs.value = activa.observacion || "";
  }

  const pct = Number(resumen.porcentaje || 0);
  const barra = pubEl("pub-barra");
  if (barra) barra.style.width = `${pct}%`;
  const pctEl = pubEl("pub-porcentaje");
  if (pctEl) pctEl.textContent = `${pct} %`;
  const conteoEl = pubEl("pub-resumen-conteo");
  if (conteoEl) {
    conteoEl.textContent = `${resumen.recibidos || 0} de ${resumen.total || 0} recibidos`;
  }

  const totalEvidencias = Number(resumen.total_evidencias || 0);
  const mRec = pubEl("pub-metrica-recibidos");
  const mParc = pubEl("pub-metrica-parciales");
  const mPend = pubEl("pub-metrica-pendientes");
  const mFotos = pubEl("pub-metrica-fotos");
  if (mRec) mRec.textContent = String(resumen.recibidos || 0);
  if (mParc) mParc.textContent = String(resumen.parciales || 0);
  if (mPend) mPend.textContent = String(resumen.pendientes || 0);
  if (mFotos) mFotos.textContent = String(totalEvidencias);

  const tabElem = pubEl("pub-tab-elementos");
  const tabFotos = pubEl("pub-tab-fotos");
  const tabRec = pubEl("pub-tab-recibidas");
  if (tabFotos) {
    tabFotos.textContent = `Fotos (${totalEvidencias})`;
  }
  if (tabRec) {
    tabRec.textContent = `Recibidas (${(verif.recibidas || []).length})`;
  }
  const panelElem = pubEl("pub-panel-elementos");
  const panelFotos = pubEl("pub-panel-fotos");
  const panelRec = pubEl("pub-panel-recibidas");
  if (panelElem) panelElem.hidden = pubEstado.vista !== "elementos";
  if (panelFotos) panelFotos.hidden = pubEstado.vista !== "fotos";
  if (panelRec) panelRec.hidden = pubEstado.vista !== "recibidas";

  for (const [tab, vistaClave] of [
    [tabElem, "elementos"],
    [tabFotos, "fotos"],
    [tabRec, "recibidas"],
  ]) {
    if (!tab) continue;
    const activaTab = pubEstado.vista === vistaClave;
    tab.classList.toggle("boton--principal", activaTab);
    tab.setAttribute("aria-selected", String(activaTab));
  }

  const todosElems = verif.elementos || [];
  const conteosFiltros = {
    todos: todosElems.length,
    pendientes: todosElems.filter((e) => e.estado !== "recibido").length,
    en_curso: todosElems.filter((e) => partidasActivas.has(e.identificador)).length,
    recibidos: todosElems.filter((e) => e.estado === "recibido").length,
  };
  const nombresFiltros = {
    todos: "Todos",
    pendientes: "Por recibir",
    en_curso: "En esta recibida",
    recibidos: "Recibidos",
  };
  for (const btnFiltro of document.querySelectorAll("[data-pub-filtro]")) {
    const claveFiltro = btnFiltro.dataset.pubFiltro || "todos";
    if (nombresFiltros[claveFiltro]) {
      btnFiltro.textContent = `${nombresFiltros[claveFiltro]} (${conteosFiltros[claveFiltro] || 0})`;
    }
  }

  // Barra inferior fija para cerrar la recibida en curso
  const barraFija = pubEl("pub-barra-fija");
  const barraTitulo = pubEl("pub-barra-fija-titulo");
  const barraDetalle = pubEl("pub-barra-fija-detalle");
  const btnFinalizar = pubEl("pub-btn-finalizar-recibida");
  if (barraFija) {
    barraFija.hidden = cerrada;
    if (activa) {
      const fotosEnCurso = todosElems.reduce(
        (acc, e) =>
          acc + (e.evidencias || []).filter((ev) => ev.recibida_id === activa.identificador).length,
        0
      );
      const partidasCount = (activa.partidas || []).length;
      if (barraTitulo) barraTitulo.textContent = `Recibida #${activa.numero} en curso`;
      if (barraDetalle) {
        barraDetalle.textContent = `${partidasCount} ítem(s) · ${fotosEnCurso} foto(s)`;
      }
      if (btnFinalizar) btnFinalizar.disabled = partidasCount === 0 && fotosEnCurso === 0;
    } else {
      const siguienteNum = ((verif.recibidas || []).length || 0) + 1;
      if (barraTitulo) barraTitulo.textContent = `Lista para Recibida #${siguienteNum}`;
      if (barraDetalle) barraDetalle.textContent = "Marca un ítem o toma fotos para iniciar";
      if (btnFinalizar) btnFinalizar.disabled = true;
    }
  }

  pintarGaleriaPublica();
  pintarRecibidasPublicas();

  const lista = pubEl("pub-lista");
  if (!lista) return;
  lista.replaceChildren();

  const termino = pubEstado.busqueda.trim().toLowerCase();
  const elementos = todosElems.filter((elem) => {
    if (pubEstado.filtro === "pendientes" && elem.estado === "recibido") return false;
    if (pubEstado.filtro === "recibidos" && elem.estado !== "recibido") return false;
    if (pubEstado.filtro === "en_curso" && !partidasActivas.has(elem.identificador)) return false;
    if (termino) {
      const texto = `${elem.numero} ${elem.descripcion}`.toLowerCase();
      if (!texto.includes(termino)) return false;
    }
    return true;
  });

  if (!elementos.length) {
    const vacio = document.createElement("article");
    vacio.className = "tarjeta";
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent = "No hay elementos para mostrar con el filtro actual.";
    vacio.append(p);
    lista.append(vacio);
  } else {
    for (const elem of elementos) {
      const contratado = Number(elem.cantidad_contratada || 0);
      const acumulado = Number(elem.cantidad_recibida || 0);
      const pendiente = Math.max(0, contratado - acumulado);
      const partidaActual = partidasActivas.get(elem.identificador);
      const cantEnCurso = partidaActual ? Number(partidaActual.cantidad || 0) : 0;
      const totalFotos = (elem.evidencias || []).length;
      const base = Number(elem.cantidad_base || 0);
      const adicionado = Number(elem.cantidad_adicionada || 0);
      const tieneAdicion = adicionado > 0;

      const tarjeta = document.createElement("article");
      tarjeta.className = `tarjeta entrega-tarjeta entrega-tarjeta--${elem.estado}`;

      const cabecera = document.createElement("div");
      cabecera.className = "entrega-tarjeta__cabecera";

      const info = document.createElement("div");
      info.className = "entrega-tarjeta__info region-prosa";
      const { encabezado, descripcion } = construirTituloYDescripcion(elem);
      info.append(encabezado);
      if (descripcion) info.append(descripcion);

      const estadoBadge = document.createElement("span");
      estadoBadge.className = `tarjeta__insignia entrega-badge--${elem.estado}`;
      estadoBadge.textContent =
        elem.estado === "recibido" ? "Recibido" : elem.estado === "parcial" ? "Parcial" : "Pendiente";

      cabecera.append(info, estadoBadge);

      if (tieneAdicion) {
        const badgeAdicion = document.createElement("span");
        badgeAdicion.className = "tarjeta__insignia entrega-badge--adicion";
        badgeAdicion.textContent =
          elem.origen_item === "adicion" ? "Ítem de adición" : "Con adición";
        cabecera.append(badgeAdicion);
      }

      // Banda clara de cifras en campo
      const metricas = document.createElement("div");
      metricas.className = "entrega-metricas-grid";

      const crearMetrica = (rotulo, valor, claseExtra = "", desglose = "") => {
        const box = document.createElement("div");
        box.className = `entrega-metrica ${claseExtra}`.trim();
        const span = document.createElement("span");
        span.className = "entrega-metrica__rotulo";
        span.textContent = rotulo;
        const strong = document.createElement("strong");
        strong.className = "entrega-metrica__valor";
        strong.textContent = valor;
        box.append(span, strong);
        if (desglose) {
          const pequeno = document.createElement("small");
          pequeno.className = "entrega-metrica__desglose";
          pequeno.textContent = desglose;
          box.append(pequeno);
        }
        return box;
      };

      metricas.append(
        crearMetrica(
          tieneAdicion ? "Total a entregar" : "Contratado",
          `${elem.cantidad_contratada} ${elem.unidad || "UND"}`,
          tieneAdicion ? "entrega-metrica--adicion" : "",
          tieneAdicion ? `Contrato inicial ${base} + adición ${adicionado}` : ""
        ),
        crearMetrica("Acumulado", String(acumulado)),
        crearMetrica("Pendiente", String(pendiente), pendiente > 0 ? "entrega-metrica--pendiente" : "")
      );
      if (cantEnCurso > 0) {
        const boxEnCurso = document.createElement("div");
        boxEnCurso.className = "entrega-metrica entrega-metrica--activa";
        const span = document.createElement("span");
        span.className = "entrega-metrica__rotulo";
        span.textContent = "En esta recibida: ";
        const strong = document.createElement("strong");
        strong.className = "entrega-metrica__valor";
        strong.textContent = `+${cantEnCurso}`;
        boxEnCurso.append(span, strong);
        metricas.append(boxEnCurso);
      }

      const accionesRapidas = document.createElement("div");
      accionesRapidas.className = "entrega-acciones-movil";

      const btnTodo = document.createElement("button");
      btnTodo.type = "button";
      btnTodo.className = `entrega-chulo ${elem.estado === "recibido" ? "entrega-chulo--activo" : ""}`;
      btnTodo.disabled = cerrada;
      btnTodo.setAttribute("aria-pressed", String(elem.estado === "recibido"));
      if (cantEnCurso > 0 && elem.estado === "recibido") {
        btnTodo.textContent = "✓ Recibido";
      } else if (pendiente > 0 && acumulado > 0) {
        btnTodo.textContent = `✓ Todo (+${pendiente})`;
      } else {
        btnTodo.textContent = elem.estado === "recibido" ? "✓ Recibido" : "✓ Marcar recibido";
      }
      btnTodo.addEventListener("click", () => {
        if (cantEnCurso > 0 && elem.estado === "recibido") {
          enviarPartidaPublica(elem.identificador, { cantidad: 0 });
        } else {
          const cantObjetivo = pendiente > 0 ? cantEnCurso + pendiente : contratado;
          enviarPartidaPublica(elem.identificador, { cantidad: cantObjetivo });
        }
      });

      const btnParcial = document.createElement("button");
      btnParcial.type = "button";
      btnParcial.className = "boton entrega-btn-tactil";
      btnParcial.disabled = cerrada;
      btnParcial.setAttribute(
        "aria-expanded",
        String(pubEstado.abiertoParcialId === elem.identificador)
      );
      btnParcial.textContent = cantEnCurso > 0 ? `± Parcial (${cantEnCurso})` : "± Parcial";
      btnParcial.addEventListener("click", () => {
        pubEstado.abiertoParcialId =
          pubEstado.abiertoParcialId === elem.identificador ? "" : elem.identificador;
        pintarEntregaPublica({ preservarScroll: true });
      });

      const btnFoto = document.createElement("button");
      btnFoto.type = "button";
      btnFoto.className = "boton boton--principal entrega-btn-tactil entrega-btn-camara";
      btnFoto.disabled = cerrada;
      const lblFoto = document.createElement("span");
      lblFoto.textContent = totalFotos > 0 ? `Fotos (${totalFotos})` : "Tomar fotos";
      btnFoto.append(crearIconoCamara(), lblFoto);
      btnFoto.addEventListener("click", () => {
        const verificador = obtenerNombreVerificador();
        if (!verificador) return;
        abrirModalCamara({
          titulo: `${elem.numero}. ${elem.descripcion}`,
          fotosExistentes: totalFotos,
          onSubirFotos: (archivos) => subirEvidenciasPublicas(elem.identificador, archivos),
        });
      });

      // Respaldo de input file directo en tarjeta para accesibilidad y compatibilidad directa
      const inputRapido = document.createElement("input");
      inputRapido.type = "file";
      inputRapido.accept = "image/*";
      inputRapido.setAttribute("capture", "environment");
      inputRapido.className = "entrega-input-camara-nativa solo-lector";
      inputRapido.tabIndex = -1;
      inputRapido.setAttribute("aria-hidden", "true");
      inputRapido.addEventListener("change", () => {
        if (inputRapido.files && inputRapido.files.length) {
          subirEvidenciasPublicas(elem.identificador, Array.from(inputRapido.files)).catch((err) =>
            pubAviso(err.message, true)
          );
          inputRapido.value = "";
        }
      });

      accionesRapidas.append(btnTodo, btnParcial, btnFoto, inputRapido);

      // Panel rápido de cantidad parcial
      const panelParcial = document.createElement("div");
      panelParcial.className = "entrega-parcial-panel";
      panelParcial.hidden = pubEstado.abiertoParcialId !== elem.identificador;

      const filaStep = document.createElement("div");
      filaStep.className = "entrega-stepper";

      const btnMenos = document.createElement("button");
      btnMenos.type = "button";
      btnMenos.className = "boton entrega-stepper__btn";
      btnMenos.setAttribute("aria-label", `Restar 1 a ${elem.descripcion}`);
      btnMenos.textContent = "−";

      const inputCant = document.createElement("input");
      inputCant.type = "number";
      inputCant.min = "0";
      inputCant.step = "any";
      inputCant.inputMode = "decimal";
      inputCant.value = cantEnCurso > 0 ? String(cantEnCurso) : pendiente > 0 ? String(pendiente) : "0";
      inputCant.setAttribute("aria-label", `Cantidad recibida hoy para ${elem.descripcion}`);

      const btnMas = document.createElement("button");
      btnMas.type = "button";
      btnMas.className = "boton entrega-stepper__btn";
      btnMas.setAttribute("aria-label", `Sumar 1 a ${elem.descripcion}`);
      btnMas.textContent = "+";

      btnMenos.addEventListener("click", () => {
        const actual = Number(inputCant.value || 0);
        inputCant.value = String(Math.max(0, actual - 1));
      });
      btnMas.addEventListener("click", () => {
        const actual = Number(inputCant.value || 0);
        inputCant.value = String(actual + 1);
      });

      filaStep.append(btnMenos, inputCant, btnMas);

      const atajos = document.createElement("div");
      atajos.className = "entrega-atajos";
      for (const incremento of [1, 5, 10]) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "boton boton--compacto";
        b.textContent = `+${incremento}`;
        b.addEventListener("click", () => {
          inputCant.value = String(Number(inputCant.value || 0) + incremento);
        });
        atajos.append(b);
      }
      const bCero = document.createElement("button");
      bCero.type = "button";
      bCero.className = "boton boton--compacto";
      bCero.textContent = "Dejar en 0";
      bCero.addEventListener("click", () => {
        inputCant.value = "0";
      });
      atajos.append(bCero);

      const inputNota = document.createElement("input");
      inputNota.type = "text";
      inputNota.className = "entrega-nota-parcial";
      inputNota.value = partidaActual?.observacion || elem.observacion || "";
      inputNota.placeholder = "Observación opcional (estado, lote, faltante…)";

      const btnGuardarParcial = document.createElement("button");
      btnGuardarParcial.type = "button";
      btnGuardarParcial.className = "boton boton--principal";
      btnGuardarParcial.textContent = "Guardar cantidad en esta recibida";
      btnGuardarParcial.addEventListener("click", () => {
        enviarPartidaPublica(elem.identificador, {
          cantidad: inputCant.value.trim() || "0",
          observacion: inputNota.value.trim(),
        });
      });

      panelParcial.append(filaStep, atajos, inputNota, btnGuardarParcial);

      const evidenciasBox = document.createElement("div");
      evidenciasBox.className = "entrega-evidencias";
      const galeria = document.createElement("div");
      galeria.className = "entrega-galeria";
      const fotosVisor = construirListaFotosVisor(elem, activa, cerrada);
      for (const ev of elem.evidencias || []) {
        galeria.append(
          crearMiniaturaEvidencia({ ev, elem, activa, cerrada, fotosVisor })
        );
      }
      if ((elem.evidencias || []).length) {
        evidenciasBox.append(galeria);
      }

      tarjeta.append(cabecera, metricas, accionesRapidas, panelParcial);
      if (evidenciasBox.childElementCount) {
        tarjeta.append(evidenciasBox);
      }
      lista.append(tarjeta);
    }
  }

  if (scrollPrevio !== null) {
    window.scrollTo({ top: scrollPrevio, behavior: "auto" });
  }
}

async function iniciarEntregaPublica() {
  const raiz = pubEl("entrega-publica-app");
  pubEstado.token = raiz ? raiz.dataset.token || "" : "";
  const campoNombre = pubEl("pub-verificador-nombre");
  if (campoNombre) {
    try {
      campoNombre.value = localStorage.getItem(CLAVE_VERIFICADOR) || "";
    } catch (_err) {
      campoNombre.value = "";
    }
    campoNombre.addEventListener("blur", () => {
      if (campoNombre.value.trim()) obtenerNombreVerificador();
    });
    campoNombre.addEventListener("keydown", (evento) => {
      if (evento.key === "Enter") {
        evento.preventDefault();
        obtenerNombreVerificador();
      }
    });
    actualizarResumenIdentificacion(false);
  }

  pubEl("pub-btn-confirmar-nombre")?.addEventListener("click", () => {
    obtenerNombreVerificador();
  });

  pubEl("pub-btn-editar-nombre")?.addEventListener("click", () => {
    actualizarResumenIdentificacion(true);
    campoNombre?.focus();
  });

  pubEl("pub-btn-guardar-cabecera")?.addEventListener("click", guardarCabeceraRecibidaPublica);

  pubEl("pub-buscar")?.addEventListener("input", (e) => {
    pubEstado.busqueda = e.target.value || "";
    pintarEntregaPublica();
  });

  for (const btn of document.querySelectorAll("[data-pub-vista]")) {
    btn.addEventListener("click", () => {
      pubEstado.vista = btn.dataset.pubVista || "elementos";
      pintarEntregaPublica();
    });
  }

  for (const btn of document.querySelectorAll("[data-pub-filtro]")) {
    btn.addEventListener("click", () => {
      pubEstado.filtro = btn.dataset.pubFiltro || "todos";
      for (const otro of document.querySelectorAll("[data-pub-filtro]")) {
        otro.classList.toggle("boton--principal", otro === btn);
      }
      pintarEntregaPublica();
    });
  }

  for (const btn of document.querySelectorAll("[data-pub-fotos-filtro]")) {
    btn.addEventListener("click", () => {
      pubEstado.filtroFotos = btn.dataset.pubFotosFiltro || "todas";
      for (const otro of document.querySelectorAll("[data-pub-fotos-filtro]")) {
        otro.classList.toggle("boton--principal", otro === btn);
      }
      pintarGaleriaPublica();
    });
  }

  pubEl("pub-btn-finalizar-recibida")?.addEventListener("click", () => {
    const activa = recibidaEnCursoPublica();
    if (!activa) return;
    const nombre = obtenerNombreVerificador();
    if (!nombre) return;
    const verif = pubEstado.datos?.verificacion || {};
    const fotosCount = (verif.elementos || []).reduce(
      (acc, e) =>
        acc + (e.evidencias || []).filter((ev) => ev.recibida_id === activa.identificador).length,
      0
    );
    abrirModalFinalizarRecibida({
      numeroRecibida: activa.numero,
      resumenRecibida: `Se cerrará la Recibida #${activa.numero} con ${(activa.partidas || []).length} elemento(s) y ${fotosCount} foto(s).`,
      datosIniciales: {
        recibido_por: activa.recibido_por || nombre,
        entregado_por: pubEl("pub-recibida-entregado-por")?.value.trim() || activa.entregado_por || "",
        numero_remision: pubEl("pub-recibida-remision")?.value.trim() || activa.numero_remision || "",
        observacion: pubEl("pub-recibida-obs")?.value.trim() || activa.observacion || "",
      },
      onConfirmar: finalizarRecibidaPublicaFlow,
    });
  });

  try {
    const resp = await fetch(`/api/publico/entregas/${encodeURIComponent(pubEstado.token)}`);
    const datos = await resp.json();
    if (!resp.ok) {
      throw new Error(datos.detail || "Este enlace público no existe o fue desactivado.");
    }
    pubEstado.datos = datos;
    const contenido = pubEl("pub-contenido");
    if (contenido) contenido.hidden = false;
    pintarEntregaPublica();
  } catch (error) {
    const errCaja = pubEl("pub-error-caja");
    const errTxt = pubEl("pub-error-texto");
    if (errTxt) errTxt.textContent = error.message;
    if (errCaja) errCaja.hidden = false;
  }
}

document.addEventListener("DOMContentLoaded", iniciarEntregaPublica);
