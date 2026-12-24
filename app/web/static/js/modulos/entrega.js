/* Módulo entrega.js — gestión de recibidas parciales, cámara en vivo, galería, QR, firma táctil y reportes. */

import { conVersionEsperada, mensajeErrorHttp, pedirConVersion, sincronizarVersionContrato } from "./api.js";
import { actualizarPanelResumen, actualizarResumenMenu } from "./dashboard.js";
import { elemento, estado, mostrarAviso, texto } from "./estado.js";
import { confirmarAccion } from "./navegacion.js";
import {
  abrirModalCamara,
  abrirModalFinalizarRecibida,
  abrirVisorFotos,
  prepararArchivosParaSubida,
} from "./entrega_captura.js";
import { construirTituloYDescripcion, dividirDescripcion, normalizarTexto } from "./texto.js";

function claveContratoEntrega() {
  return estado.analisis || estado.borradorId || "";
}

function formatearFechaEntrega(iso) {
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
    return String(iso);
  }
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

function recibidaEnCursoSupervisor() {
  const recibidas = estado.entrega?.verificacion?.recibidas || [];
  return recibidas.find((r) => r.estado === "en_curso") || null;
}

function mapaPartidasEnCursoSupervisor() {
  const mapa = new Map();
  const activa = recibidaEnCursoSupervisor();
  if (!activa) return mapa;
  for (const p of activa.partidas || []) {
    mapa.set(p.elemento_id, p);
  }
  return mapa;
}

function construirListaFotosVisorSupervisor(clave, elem, cerrada) {
  const fotos = [];
  for (const ev of elem.evidencias || []) {
    if (!(ev.tipo_mime || "").startsWith("image/")) continue;
    const urlEv = `/api/analisis/${encodeURIComponent(clave)}/entrega/evidencias/${encodeURIComponent(ev.archivo)}`;
    fotos.push({
      url: urlEv,
      urlDescarga: `${urlEv}?descargar=true`,
      nombreArchivo: ev.nombre_original || ev.archivo,
      titulo: `${elem.numero}. ${elem.descripcion}`,
      meta: `${ev.subido_por || "Supervisor"} · ${formatearFechaEntrega(ev.subido_en)}`,
      puedeEliminar: !cerrada,
      elementoId: elem.identificador,
      evidenciaId: ev.identificador,
    });
  }
  return fotos;
}

export async function cargarEntrega({ silencioso = false } = {}) {
  const clave = claveContratoEntrega();
  if (!clave) {
    estado.entrega = null;
    pintarEntrega();
    return;
  }
  estado.cargandoEntrega = true;
  try {
    const datos = await pedirConVersion(`/api/analisis/${encodeURIComponent(clave)}/entrega`);
    estado.entrega = datos;
    pintarEntrega();
    pintarBannerAdicionEntrega();
    const pendientes = [
      ...(datos.avisos_adiciones || []),
      datos.aviso_persistencia || "",
    ].filter(Boolean);
    if (pendientes.length) {
      mostrarAviso("aviso-entrega", pendientes.join(" "), true);
    }
  } catch (error) {
    if (!silencioso) mostrarAviso("aviso-entrega", error.message, true);
  } finally {
    estado.cargandoEntrega = false;
  }
}

function pintarBannerAdicionEntrega() {
  const vista = elemento("vista-entrega");
  if (!vista) return;
  let banner = elemento("entrega-banner-adicion");
  const modPrevia =
    estado.informe &&
    estado.informe.detalle_modificacion &&
    estado.informe.detalle_modificacion.activa &&
    estado.informe.detalle_modificacion.estado_tramite !== "formalizada";
  if (!modPrevia) {
    if (banner) banner.hidden = true;
    return;
  }
  if (!banner) {
    banner = document.createElement("div");
    banner.id = "entrega-banner-adicion";
    banner.className = "pago-aviso-adicion-entrega region-prosa";
    banner.style.marginBottom = "0.9rem";
    const textoWrap = document.createElement("div");
    textoWrap.className = "pago-aviso-adicion__texto";
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Tienes una adición pendiente de aceptar. Acéptala aquí para que los nuevos ítems y cantidades se sumen a la entrega.";
    textoWrap.append(p);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "boton boton--aceptar boton--compacto";
    btn.textContent = "Aceptar adición ahora";
    btn.addEventListener("click", () => {
      if (typeof window.abrirModalAceptarAdicion === "function") {
        window.abrirModalAceptarAdicion();
      }
    });
    banner.append(textoWrap, btn);
    const cabecera = vista.querySelector(".vista__cabecera");
    if (cabecera && cabecera.parentNode) {
      cabecera.parentNode.insertBefore(banner, cabecera.nextSibling);
    } else {
      vista.prepend(banner);
    }
  }
  banner.hidden = false;
}

async function registrarPartidaSupervisor(
  elementoId,
  { cantidad, observacion, permitirExcedente = false }
) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  const carga = {
    elemento_id: elementoId,
    cantidad: String(cantidad),
    permitir_excedente: permitirExcedente,
  };
  if (observacion !== undefined) carga.observacion = observacion;

  try {
    const respuesta = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/partida`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(conVersionEsperada(carga)),
      }
    );
    const datos = await respuesta.json();
    if (!respuesta.ok) {
      if (respuesta.status === 409 && String(datos.detail || "").includes("supera lo contratado")) {
        const confirmar = await confirmarAccion({
          titulo: "Cantidad superior a lo contratado",
          mensaje: `${datos.detail}\n\n¿Deseas registrar esta cantidad excedente?`,
          textoConfirmar: "Registrar excedente",
        });
        if (confirmar) {
          return registrarPartidaSupervisor(elementoId, {
            cantidad,
            observacion,
            permitirExcedente: true,
          });
        }
        return;
      }
      throw new Error(mensajeErrorHttp(respuesta.status, datos.detail || "No se pudo actualizar la recibida."));
    }
    sincronizarVersionContrato(datos);
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Registro actualizado en la recibida en curso.");
    pintarEntrega({ preservarScroll: true });
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

async function subirEvidenciasSupervisor(elementoId, archivos) {
  const clave = claveContratoEntrega();
  if (!clave || !archivos || !archivos.length) return;
  mostrarAviso("aviso-entrega", `Subiendo ${archivos.length} evidencia(s)…`);
  const preparados = await prepararArchivosParaSubida(archivos);
  const formulario = new FormData();
  for (const archivo of preparados) {
    formulario.append("archivos", archivo);
  }
  const respuesta = await fetch(
    `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elementoId)}/evidencias`,
    { method: "POST", body: formulario }
  );
  const datos = await respuesta.json();
  if (!respuesta.ok) {
    throw new Error(mensajeErrorHttp(respuesta.status, datos.detail || "No se pudo guardar la evidencia."));
  }
  sincronizarVersionContrato(datos);
  estado.entrega = datos;
  mostrarAviso("aviso-entrega", "Evidencia agregada al elemento.");
  pintarEntrega({ preservarScroll: true });
}

async function eliminarEvidenciaSupervisor(elementoId, evidenciaId) {
  const clave = claveContratoEntrega();
  if (!clave) return false;
  const confirmar = await confirmarAccion({
    titulo: "Eliminar evidencia",
    mensaje: "¿Seguro que deseas eliminar esta foto o soporte del elemento?",
    textoConfirmar: "Eliminar evidencia",
  });
  if (!confirmar) return false;
  try {
    const datos = await pedirConVersion(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elementoId)}/evidencias/${encodeURIComponent(evidenciaId)}`,
      { method: "DELETE" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Evidencia eliminada.");
    pintarEntrega({ preservarScroll: true });
    return true;
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
    return false;
  }
}

async function eliminarElementoManualUI(elem) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  const confirmar = await confirmarAccion({
    titulo: "Eliminar elemento manual",
    mensaje: `¿Seguro que deseas retirar «${elem.descripcion}» de la lista de entrega?`,
    textoConfirmar: "Eliminar elemento",
  });
  if (!confirmar) return;
  try {
    const datos = await pedirConVersion(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elem.identificador)}`,
      { method: "DELETE" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Elemento retirado de la lista.");
    pintarEntrega({ preservarScroll: true });
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

async function reabrirRecibidaUI(recibida) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  try {
    const datos = await pedirConVersion(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/${encodeURIComponent(recibida.identificador)}/reabrir`,
      { method: "POST" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", `Recibida #${recibida.numero} reabierta para edición.`);
    pintarEntrega({ preservarScroll: true });
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

async function anularRecibidaUI(recibida) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  const confirmar = await confirmarAccion({
    titulo: `Anular recibida #${recibida.numero}`,
    mensaje:
      "Al anularla se conserva el registro histórico, pero sus cantidades dejan de sumar al acumulado.",
    textoConfirmar: "Anular recibida",
  });
  if (!confirmar) return;
  try {
    const datos = await pedirConVersion(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/${encodeURIComponent(recibida.identificador)}/anular`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(conVersionEsperada({ motivo: "Anulada por el supervisor" })),
      }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", `Recibida #${recibida.numero} anulada.`);
    pintarEntrega({ preservarScroll: true });
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

function crearMiniaturaSupervisor({ clave, ev, elem, activa, cerrada, fotosVisor }) {
  const urlEv = `/api/analisis/${encodeURIComponent(clave)}/entrega/evidencias/${encodeURIComponent(ev.archivo)}`;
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
      marca.textContent = "Actual";
      btnImg.append(marca);
    }
    btnImg.addEventListener("click", () => {
      const idx = Math.max(
        0,
        fotosVisor.findIndex((f) => f.evidenciaId === ev.identificador)
      );
      abrirVisorFotos({
        modalId: "modal-foto-entrega",
        fotos: fotosVisor,
        indiceInicial: idx,
        onEliminar: (fotoVisor) =>
          eliminarEvidenciaSupervisor(fotoVisor.elementoId, fotoVisor.evidenciaId),
      });
    });
    itemGal.append(btnImg);
  } else {
    const aPdf = document.createElement("a");
    aPdf.href = urlEv;
    aPdf.target = "_blank";
    aPdf.rel = "noopener";
    aPdf.className = "boton boton--compacto";
    aPdf.textContent = ev.nombre_original || "PDF";
    itemGal.append(aPdf);
  }

  if (!cerrada) {
    const btnDelEv = document.createElement("button");
    btnDelEv.type = "button";
    btnDelEv.className = "entrega-miniatura__borrar";
    btnDelEv.setAttribute("aria-label", `Eliminar evidencia ${ev.nombre_original || ev.archivo}`);
    btnDelEv.textContent = "×";
    btnDelEv.addEventListener("click", () =>
      eliminarEvidenciaSupervisor(elem.identificador, ev.identificador)
    );
    itemGal.append(btnDelEv);
  }
  return itemGal;
}

function pintarGaleriaConsolidadaSupervisor(clave, verif, activa, cerrada) {
  const cont = elemento("entrega-galeria-consolidada");
  const conteoEl = elemento("entrega-conteo-fotos");
  if (!cont) return;
  cont.replaceChildren();

  let total = 0;
  const grupos = [];
  for (const elem of verif.elementos || []) {
    const evs = elem.evidencias || [];
    if (evs.length) {
      total += evs.length;
      grupos.push({ elem, evs });
    }
  }
  if (conteoEl) conteoEl.textContent = String(total);

  if (!grupos.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Aún no hay fotografías o soportes cargados en este contrato. Usa «Tomar fotos» en cualquier elemento.";
    cont.append(p);
    return;
  }

  for (const { elem, evs } of grupos) {
    const grupo = document.createElement("article");
    grupo.className = "entrega-galeria-grupo";

    const cabeza = document.createElement("div");
    cabeza.className = "tarjeta__cabeza";
    const h3 = document.createElement("h3");
    const completoGaleria = normalizarTexto(elem.descripcion);
    h3.textContent = `${elem.numero}. ${dividirDescripcion(completoGaleria).titulo}`;
    h3.title = completoGaleria;
    cabeza.append(h3);

    if (!cerrada) {
      const btnMas = document.createElement("button");
      btnMas.type = "button";
      btnMas.className = "boton boton--compacto";
      btnMas.textContent = "+ Fotos";
      btnMas.addEventListener("click", () => {
        abrirModalCamara({
          titulo: `${elem.numero}. ${elem.descripcion}`,
          fotosExistentes: evs.length,
          onSubirFotos: (archivos) => subirEvidenciasSupervisor(elem.identificador, archivos),
        });
      });
      cabeza.append(btnMas);
    }

    const galeria = document.createElement("div");
    galeria.className = "entrega-galeria entrega-galeria--amplia";
    const fotosVisor = construirListaFotosVisorSupervisor(clave, elem, cerrada);
    for (const ev of evs) {
      galeria.append(
        crearMiniaturaSupervisor({ clave, ev, elem, activa, cerrada, fotosVisor })
      );
    }

    grupo.append(cabeza, galeria);
    cont.append(grupo);
  }
}

function pintarHistorialRecibidasSupervisor(clave, verif, cerrada) {
  const cont = elemento("entrega-historial-recibidas");
  const conteoEl = elemento("entrega-conteo-recibidas");
  const recibidas = verif.recibidas || [];
  if (conteoEl) conteoEl.textContent = String(recibidas.length);
  if (!cont) return;
  cont.replaceChildren();

  if (!recibidas.length) {
    const p = document.createElement("p");
    p.className = "prosa";
    p.textContent =
      "Aún no hay recibidas registradas. Marca cualquier elemento recibido o sube una foto para iniciar la Recibida #1.";
    cont.append(p);
    return;
  }

  for (const rec of [...recibidas].reverse()) {
    const card = document.createElement("article");
    card.className = "entrega-recibida-card";
    const fotosCount = (verif.elementos || []).reduce(
      (acc, el) =>
        acc + (el.evidencias || []).filter((ev) => ev.recibida_id === rec.identificador).length,
      0
    );
    const fecha = formatearFechaEntrega(rec.finalizada_en || rec.iniciada_en);
    const estadoTxt =
      rec.estado === "finalizada" ? "Finalizada" : rec.estado === "anulada" ? "Anulada" : "En curso";

    const cabeza = document.createElement("div");
    cabeza.className = "tarjeta__cabeza";
    const h3 = document.createElement("h3");
    h3.textContent = `Recibida #${rec.numero}`;
    const insignia = document.createElement("span");
    insignia.className = `tarjeta__insignia ${rec.estado === "anulada" ? "tarjeta__insignia--alerta" : ""}`;
    insignia.textContent = estadoTxt;
    cabeza.append(h3, insignia);

    const meta = document.createElement("p");
    meta.className = "entrega-tarjeta__meta";
    const partes = [
      fecha || "Sin fecha",
      rec.recibido_por ? `Recibió: ${rec.recibido_por}` : "",
      rec.entregado_por ? `Entregó: ${rec.entregado_por}` : "",
      rec.numero_remision ? `Remisión: ${rec.numero_remision}` : "",
      `${(rec.partidas || []).length} ítem(s) · ${fotosCount} foto(s)`,
    ].filter(Boolean);
    meta.textContent = partes.join(" · ");

    const acciones = document.createElement("div");
    acciones.className = "acciones";
    if (rec.estado !== "anulada") {
      const aRep = document.createElement("a");
      aRep.className = "boton boton--compacto boton--principal";
      aRep.href = `/api/analisis/${encodeURIComponent(clave)}/entrega/reporte?recibida_id=${encodeURIComponent(rec.identificador)}`;
      aRep.target = "_blank";
      aRep.rel = "noopener";
      aRep.textContent = "Ver / Imprimir";
      acciones.append(aRep);

      const aWord = document.createElement("a");
      aWord.className = "boton boton--compacto";
      aWord.href = `/api/analisis/${encodeURIComponent(clave)}/entrega/acta.docx?recibida_id=${encodeURIComponent(rec.identificador)}`;
      aWord.textContent = "Acta Word";
      acciones.append(aWord);
    }

    if (!cerrada && rec.estado === "finalizada") {
      const btnReabrir = document.createElement("button");
      btnReabrir.type = "button";
      btnReabrir.className = "boton boton--compacto";
      btnReabrir.textContent = "Reabrir";
      btnReabrir.addEventListener("click", () => reabrirRecibidaUI(rec));
      acciones.append(btnReabrir);
    }
    if (!cerrada && rec.estado !== "anulada") {
      const btnAnular = document.createElement("button");
      btnAnular.type = "button";
      btnAnular.className = "boton boton--compacto boton--peligro";
      btnAnular.textContent = "Anular";
      btnAnular.addEventListener("click", () => anularRecibidaUI(rec));
      acciones.append(btnAnular);
    }

    card.append(cabeza, meta, acciones);
    cont.append(card);
  }
}

export function pintarEntrega({ preservarScroll = false } = {}) {
  const scrollPrevio = preservarScroll ? window.scrollY : null;
  const clave = claveContratoEntrega();
  const vacio = elemento("entrega-vacio");
  const contenido = elemento("entrega-contenido");
  const btnSync = elemento("entrega-btn-sincronizar");
  const btnItemsXlsx = elemento("entrega-btn-items-xlsx");
  const selectGrupoReporte = elemento("entrega-select-grupo-reporte");
  const btnReporte = elemento("entrega-btn-reporte");
  const btnZip = elemento("entrega-btn-zip");
  const btnActa = elemento("entrega-btn-acta");

  if (!clave) {
    if (vacio) vacio.hidden = false;
    if (contenido) contenido.hidden = true;
    if (btnSync) btnSync.disabled = true;
    if (btnItemsXlsx) btnItemsXlsx.disabled = true;
    if (selectGrupoReporte) selectGrupoReporte.disabled = true;
    if (btnReporte) btnReporte.disabled = true;
    if (btnZip) btnZip.disabled = true;
    if (btnActa) btnActa.disabled = true;
    actualizarResumenMenu();
    actualizarPanelResumen();
    return;
  }

  if (vacio) vacio.hidden = true;
  if (contenido) contenido.hidden = false;
  if (btnSync) btnSync.disabled = false;
  if (btnItemsXlsx) btnItemsXlsx.disabled = false;
  if (selectGrupoReporte) selectGrupoReporte.disabled = false;
  if (btnReporte) btnReporte.disabled = false;
  if (btnZip) btnZip.disabled = false;
  if (btnActa) btnActa.disabled = false;

  const datos = estado.entrega || {};
  const verif = datos.verificacion || {};
  const resumen = datos.resumen || {
    total: 0,
    recibidos: 0,
    parciales: 0,
    pendientes: 0,
    total_evidencias: 0,
    porcentaje: 0,
  };
  const cerrada = Boolean(verif.cerrada);
  const activa = recibidaEnCursoSupervisor();
  const partidasActivas = mapaPartidasEnCursoSupervisor();
  const todosElems = verif.elementos || [];

  const insigniaEstado = elemento("entrega-insignia-estado");
  if (insigniaEstado) {
    insigniaEstado.textContent = cerrada ? "Cerrada" : "Abierta";
    insigniaEstado.classList.toggle("tarjeta__insignia--alerta", cerrada);
  }
  const barra = elemento("entrega-barra");
  if (barra) barra.style.width = `${resumen.porcentaje || 0}%`;
  texto(elemento("entrega-porcentaje"), `${resumen.porcentaje || 0} %`);
  texto(
    elemento("entrega-resumen-texto"),
    `${resumen.recibidos || 0} de ${resumen.total || 0} elementos recibidos · ${resumen.parciales || 0} parciales · ${resumen.total_evidencias || 0} evidencias.`
  );
  texto(elemento("entrega-metrica-recibidos"), String(resumen.recibidos || 0));
  texto(elemento("entrega-metrica-parciales"), String(resumen.parciales || 0));
  texto(elemento("entrega-metrica-pendientes"), String(resumen.pendientes || 0));
  texto(elemento("entrega-metrica-fotos"), String(resumen.total_evidencias || 0));
  texto(elemento("entrega-conteo-lista"), String(todosElems.length));

  const conteosFiltros = {
    todos: todosElems.length,
    pendientes: todosElems.filter((e) => e.estado !== "recibido").length,
    en_curso: todosElems.filter((e) => partidasActivas.has(e.identificador)).length,
    recibidos: todosElems.filter((e) => e.estado === "recibido").length,
    con_adicion: todosElems.filter((e) => Number(e.cantidad_adicionada || 0) > 0).length,
  };
  const nombresFiltros = {
    todos: "Todos",
    pendientes: "Por recibir",
    en_curso: "En esta recibida",
    recibidos: "Recibidos",
    con_adicion: "Con adición",
  };
  for (const btnFiltro of document.querySelectorAll("[data-entrega-filtro]")) {
    const claveFiltro = btnFiltro.dataset.entregaFiltro || "todos";
    if (nombresFiltros[claveFiltro]) {
      btnFiltro.textContent = `${nombresFiltros[claveFiltro]} (${conteosFiltros[claveFiltro] || 0})`;
    }
  }

  const recBarra = elemento("entrega-recibida-barra");
  const recBarraTxt = elemento("entrega-recibida-barra-texto");
  const btnFinalizarRec = elemento("entrega-btn-finalizar-recibida");
  if (recBarra) {
    recBarra.hidden = cerrada || !activa;
    if (activa) {
      const fotosEnCurso = todosElems.reduce(
        (acc, e) =>
          acc + (e.evidencias || []).filter((ev) => ev.recibida_id === activa.identificador).length,
        0
      );
      const partidasCount = (activa.partidas || []).length;
      if (recBarraTxt) {
        recBarraTxt.textContent = `Recibida #${activa.numero} en curso · ${partidasCount} ítem(s) · ${fotosEnCurso} foto(s)`;
      }
      if (btnFinalizarRec) btnFinalizarRec.disabled = partidasCount === 0 && fotosEnCurso === 0;
    }
  }

  const btnCerrar = elemento("entrega-btn-cerrar-recepcion");
  if (btnCerrar) {
    btnCerrar.textContent = cerrada ? "Reabrir recepción" : "Cerrar recepción";
  }
  const btnMostrarNuevo = elemento("entrega-btn-mostrar-nuevo");
  if (btnMostrarNuevo) btnMostrarNuevo.disabled = cerrada;

  const enlaceActivo = Boolean(verif.enlace_publico_activo);
  const insigniaEnlace = elemento("entrega-enlace-insignia");
  if (insigniaEnlace) {
    insigniaEnlace.textContent = enlaceActivo ? "Activo" : "Desactivado";
  }
  const cajaEnlace = elemento("entrega-enlace-caja");
  const inputUrl = elemento("entrega-enlace-url");
  const abrirUrl = elemento("entrega-enlace-abrir");
  const qrCaja = elemento("entrega-qr-caja");
  const qrImg = elemento("entrega-qr-img");
  const btnToggleEnlace = elemento("entrega-btn-toggle-enlace");
  const btnRegenerar = elemento("entrega-btn-regenerar-enlace");
  const avisoLocal = elemento("entrega-aviso-local");

  if (cajaEnlace) cajaEnlace.hidden = !enlaceActivo || !datos.url_publica;
  if (inputUrl) inputUrl.value = datos.url_publica || "";
  if (abrirUrl) abrirUrl.href = datos.url_publica || "#";
  if (qrCaja && qrImg) {
    const mostrarQr = Boolean(enlaceActivo && datos.url_qr);
    qrCaja.hidden = !mostrarQr;
    if (mostrarQr) qrImg.src = datos.url_qr;
  }
  if (btnToggleEnlace) {
    btnToggleEnlace.textContent = enlaceActivo ? "Desactivar enlace" : "Activar enlace público";
  }
  if (btnRegenerar) btnRegenerar.hidden = !enlaceActivo;
  if (avisoLocal) {
    const mostrarLocal = Boolean(enlaceActivo && datos.es_local);
    avisoLocal.hidden = !mostrarLocal;
    if (mostrarLocal) {
      avisoLocal.textContent =
        "El servidor está corriendo en modo local (127.0.0.1): el enlace funciona en este equipo o a través de un túnel/publicación en red.";
    }
  }

  pintarHistorialRecibidasSupervisor(clave, verif, cerrada);
  pintarGaleriaConsolidadaSupervisor(clave, verif, activa, cerrada);

  const lista = elemento("entrega-lista");
  if (lista) {
    lista.replaceChildren();
    const termino = (estado.busquedaEntrega || "").trim().toLowerCase();
    const filtrados = todosElems.filter((elem) => {
      if (estado.filtroEntrega === "pendientes" && elem.estado === "recibido") return false;
      if (estado.filtroEntrega === "recibidos" && elem.estado !== "recibido") return false;
      if (estado.filtroEntrega === "en_curso" && !partidasActivas.has(elem.identificador)) {
        return false;
      }
      if (estado.filtroEntrega === "con_adicion" && !(Number(elem.cantidad_adicionada || 0) > 0)) {
        return false;
      }
      if (termino) {
        const txt = `${elem.numero} ${elem.descripcion}`.toLowerCase();
        if (!txt.includes(termino)) return false;
      }
      return true;
    });

    if (!filtrados.length) {
      const vaciaP = document.createElement("p");
      vaciaP.className = "prosa";
      vaciaP.textContent = todosElems.length
        ? "No hay elementos en este filtro o búsqueda."
        : "Este contrato aún no tiene ítems extraídos. Usa «+ Agregar elemento» o «Sincronizar del contrato» después de analizar.";
      lista.append(vaciaP);
    } else {
      for (const elem of filtrados) {
        const contratado = Number(elem.cantidad_contratada || 0);
        const acumulado = Number(elem.cantidad_recibida || 0);
        const pendiente = Math.max(0, contratado - acumulado);
        const base = Number(elem.cantidad_base || 0);
        const adicionado = Number(elem.cantidad_adicionada || 0);
        const tieneAdicion = adicionado > 0;
        const partidaActual = partidasActivas.get(elem.identificador);
        const cantEnCurso = partidaActual ? Number(partidaActual.cantidad || 0) : 0;
        const totalFotos = (elem.evidencias || []).length;

        const tarjeta = document.createElement("article");
        tarjeta.className = `entrega-tarjeta entrega-tarjeta--${elem.estado}`;

        const cabecera = document.createElement("div");
        cabecera.className = "entrega-tarjeta__cabecera";

        const btnCheck = document.createElement("button");
        btnCheck.type = "button";
        btnCheck.className = `entrega-chulo ${elem.estado === "recibido" ? "entrega-chulo--activo" : ""}`;
        btnCheck.disabled = cerrada;
        btnCheck.setAttribute("aria-pressed", String(elem.estado === "recibido"));
        if (cantEnCurso > 0 && elem.estado === "recibido") {
          btnCheck.textContent = "✓ Recibido";
        } else if (pendiente > 0 && acumulado > 0) {
          btnCheck.textContent = `✓ Todo (+${pendiente})`;
        } else {
          btnCheck.textContent =
            elem.estado === "recibido"
              ? "✓ Recibido"
              : elem.estado === "parcial"
                ? "◐ Parcial"
                : "✓ Marcar recibido";
        }
        btnCheck.addEventListener("click", () => {
          if (cantEnCurso > 0 && elem.estado === "recibido") {
            registrarPartidaSupervisor(elem.identificador, { cantidad: 0 });
          } else {
            const objetivo = pendiente > 0 ? cantEnCurso + pendiente : contratado;
            registrarPartidaSupervisor(elem.identificador, { cantidad: objetivo });
          }
        });

        const info = document.createElement("div");
        info.className = "entrega-tarjeta__info region-prosa";
        const { encabezado, descripcion } = construirTituloYDescripcion(elem);
        info.append(encabezado);
        if (descripcion) info.append(descripcion);

        const cabeceraAcciones = document.createElement("div");
        cabeceraAcciones.className = "entrega-tarjeta__estado-grupo";

        const estadoBadge = document.createElement("span");
        estadoBadge.className = `tarjeta__insignia entrega-badge--${elem.estado}`;
        estadoBadge.textContent =
          elem.estado === "recibido" ? "Recibido" : elem.estado === "parcial" ? "Parcial" : "Pendiente";
        cabeceraAcciones.append(estadoBadge);

        if (!cerrada) {
          const selClasif = document.createElement("select");
          selClasif.className = "campo-select-compacto";
          selClasif.setAttribute("aria-label", `Clasificación de bien para ${elem.descripcion || "elemento"}`);
          selClasif.innerHTML = `
            <option value="consumo" ${elem.clasificacion_bien === "devolutivo" ? "" : "selected"}>Consumo</option>
            <option value="devolutivo" ${elem.clasificacion_bien === "devolutivo" ? "selected" : ""}>Devolutivo</option>`;
          selClasif.addEventListener("change", async () => {
            const clave = claveContratoEntrega();
            if (!clave) return;
            try {
              const datos = await pedirConVersion(
                `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elem.identificador)}`,
                {
                  method: "PUT",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(conVersionEsperada({ clasificacion_bien: selClasif.value })),
                }
              );
              estado.entrega = datos;
              mostrarAviso("aviso-entrega", "Clasificación del elemento actualizada.");
              pintarEntrega({ preservarScroll: true });
            } catch (error) {
              mostrarAviso("aviso-entrega", error.message, true);
            }
          });
          cabeceraAcciones.append(selClasif);
        }

        if (tieneAdicion) {
          const badgeAdicion = document.createElement("span");
          badgeAdicion.className = "tarjeta__insignia entrega-badge--adicion";
          badgeAdicion.textContent =
            elem.origen_item === "adicion" ? "Ítem de adición" : "Con adición";
          badgeAdicion.title = (elem.aportes || [])
            .map((a) => `${a.etiqueta}: ${Number(a.cantidad) >= 0 ? "+" : ""}${a.cantidad}`)
            .join(" · ");
          cabeceraAcciones.append(badgeAdicion);
        }

        if (elem.origen_item === "manual" && !cerrada) {
          const btnBorrarElem = document.createElement("button");
          btnBorrarElem.type = "button";
          btnBorrarElem.className = "boton boton--compacto boton--peligro";
          btnBorrarElem.textContent = "Quitar";
          btnBorrarElem.addEventListener("click", () => eliminarElementoManualUI(elem));
          cabeceraAcciones.append(btnBorrarElem);
        }

        cabecera.append(btnCheck, info, cabeceraAcciones);

        // Banda legible de cifras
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
        const origenTexto =
          elem.origen_item === "manual"
            ? "Manual"
            : elem.origen_item === "adicion"
              ? "Adición"
              : tieneAdicion
                ? "Contrato + adición"
                : "Contrato";
        metricas.append(
          crearMetrica(
            tieneAdicion ? "Total a entregar" : "Contratado",
            `${elem.cantidad_contratada} ${elem.unidad || "UND"}`,
            tieneAdicion ? "entrega-metrica--adicion" : "",
            tieneAdicion ? `Contrato inicial ${base} + adición ${adicionado}` : ""
          ),
          crearMetrica("Acumulado", String(acumulado)),
          crearMetrica("Pendiente", String(pendiente), pendiente > 0 ? "entrega-metrica--pendiente" : ""),
          crearMetrica(
            "Origen",
            origenTexto,
            "",
            tieneAdicion
              ? (elem.aportes || [])
                  .map((a) => `${a.etiqueta}: ${Number(a.cantidad) >= 0 ? "+" : ""}${a.cantidad}`)
                  .join(" · ")
              : ""
          )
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

        let trazaEl = null;
        if (elem.verificado_por) {
          const canal = elem.via_publica ? "enlace público" : "supervisor";
          trazaEl = document.createElement("p");
          trazaEl.className = "entrega-tarjeta__traza";
          trazaEl.textContent = `Verificó: ${elem.verificado_por} (${canal}${elem.verificado_en ? `, ${formatearFechaEntrega(elem.verificado_en)}` : ""})`;
        }

        const controles = document.createElement("div");
        controles.className = "entrega-tarjeta__controles";

        const labelCant = document.createElement("label");
        labelCant.className = "campo entrega-campo-cantidad";
        const spanCant = document.createElement("span");
        spanCant.textContent = "En esta recibida";
        const stepperMini = document.createElement("div");
        stepperMini.className = "entrega-stepper-mini";

        const btnMenos = document.createElement("button");
        btnMenos.type = "button";
        btnMenos.className = "boton entrega-stepper-mini__btn";
        btnMenos.disabled = cerrada;
        btnMenos.setAttribute("aria-label", `Restar 1 a ${elem.descripcion}`);
        btnMenos.textContent = "−";

        const inputCant = document.createElement("input");
        inputCant.type = "number";
        inputCant.min = "0";
        inputCant.step = "any";
        inputCant.inputMode = "decimal";
        inputCant.disabled = cerrada;
        inputCant.value = cantEnCurso > 0 ? String(cantEnCurso) : "";
        inputCant.placeholder = String(pendiente > 0 ? pendiente : contratado);

        const btnMas = document.createElement("button");
        btnMas.type = "button";
        btnMas.className = "boton entrega-stepper-mini__btn";
        btnMas.disabled = cerrada;
        btnMas.setAttribute("aria-label", `Sumar 1 a ${elem.descripcion}`);
        btnMas.textContent = "+";

        btnMenos.addEventListener("click", () => {
          const base = Number(inputCant.value || cantEnCurso || 0);
          inputCant.value = String(Math.max(0, base - 1));
        });
        btnMas.addEventListener("click", () => {
          const base = Number(inputCant.value || cantEnCurso || 0);
          inputCant.value = String(base + 1);
        });

        stepperMini.append(btnMenos, inputCant, btnMas);
        labelCant.append(spanCant, stepperMini);

        const labelNota = document.createElement("label");
        labelNota.className = "campo entrega-campo-nota";
        const spanNota = document.createElement("span");
        spanNota.textContent = "Observación";
        const inputNota = document.createElement("input");
        inputNota.type = "text";
        inputNota.disabled = cerrada;
        inputNota.value = partidaActual?.observacion || elem.observacion || "";
        inputNota.placeholder = "Novedad, serie o estado físico";
        labelNota.append(spanNota, inputNota);

        const btnGuardarDet = document.createElement("button");
        btnGuardarDet.type = "button";
        btnGuardarDet.className = "boton entrega-btn-guardar-fila";
        btnGuardarDet.disabled = cerrada;
        btnGuardarDet.textContent = "Guardar";
        btnGuardarDet.addEventListener("click", () => {
          const cant = inputCant.value.trim();
          registrarPartidaSupervisor(elem.identificador, {
            cantidad: cant === "" ? "0" : cant,
            observacion: inputNota.value.trim(),
          });
        });

        controles.append(labelCant, labelNota, btnGuardarDet);

        const evBox = document.createElement("div");
        evBox.className = "entrega-evidencias";
        if (!cerrada) {
          const filaFoto = document.createElement("div");
          filaFoto.className = "acciones";
          const btnCam = document.createElement("button");
          btnCam.type = "button";
          btnCam.className = "boton boton--compacto entrega-boton-foto";
          const lblCam = document.createElement("span");
          lblCam.textContent = totalFotos > 0 ? `Fotos (${totalFotos})` : "Tomar fotos";
          btnCam.append(crearIconoCamara(), lblCam);
          btnCam.addEventListener("click", () => {
            abrirModalCamara({
              titulo: `${elem.numero}. ${elem.descripcion}`,
              fotosExistentes: totalFotos,
              onSubirFotos: (archivos) => subirEvidenciasSupervisor(elem.identificador, archivos),
            });
          });

          const inpFoto = document.createElement("input");
          inpFoto.type = "file";
          inpFoto.accept = "image/*,.pdf";
          inpFoto.setAttribute("capture", "environment");
          inpFoto.multiple = true;
          inpFoto.className = "solo-lector";
          inpFoto.tabIndex = -1;
          inpFoto.setAttribute("aria-hidden", "true");
          inpFoto.addEventListener("change", () => {
            if (inpFoto.files && inpFoto.files.length) {
              subirEvidenciasSupervisor(elem.identificador, Array.from(inpFoto.files)).catch((err) =>
                mostrarAviso("aviso-entrega", err.message, true)
              );
              inpFoto.value = "";
            }
          });
          filaFoto.append(btnCam, inpFoto);
          evBox.append(filaFoto);
        }

        const galeria = document.createElement("div");
        galeria.className = "entrega-galeria";
        const fotosVisor = construirListaFotosVisorSupervisor(clave, elem, cerrada);
        for (const ev of elem.evidencias || []) {
          galeria.append(
            crearMiniaturaSupervisor({ clave, ev, elem, activa, cerrada, fotosVisor })
          );
        }
        if (galeria.childElementCount) {
          evBox.append(galeria);
        }

        tarjeta.append(cabecera, metricas);
        if (trazaEl) tarjeta.append(trazaEl);
        tarjeta.append(controles, evBox);
        lista.append(tarjeta);
      }
    }
  }

  actualizarResumenMenu();
  actualizarPanelResumen();
  if (scrollPrevio !== null) {
    window.scrollTo({ top: scrollPrevio, behavior: "auto" });
  }
}

export function conectarEventosEntrega() {
  for (const btn of document.querySelectorAll("[data-entrega-filtro]")) {
    btn.addEventListener("click", () => {
      estado.filtroEntrega = btn.dataset.entregaFiltro || "todos";
      for (const otro of document.querySelectorAll("[data-entrega-filtro]")) {
        otro.classList.toggle("boton--principal", otro === btn);
      }
      pintarEntrega();
    });
  }

  elemento("entrega-buscar")?.addEventListener("input", (e) => {
    estado.busquedaEntrega = e.target.value || "";
    pintarEntrega();
  });

  const btnSync = elemento("entrega-btn-sincronizar");
  if (btnSync) {
    btnSync.addEventListener("click", async () => {
      const clave = claveContratoEntrega();
      if (!clave) return;
      try {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/sincronizar`,
          { method: "POST" }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", "Lista sincronizada con el contrato.");
        pintarEntrega({ preservarScroll: true });
      } catch (error) {
        mostrarAviso("aviso-entrega", error.message, true);
      }
    });
  }

  const btnReporte = elemento("entrega-btn-reporte");
  if (btnReporte) {
    btnReporte.addEventListener("click", () => {
      const clave = claveContratoEntrega();
      if (clave) {
        const grupo = elemento("entrega-select-grupo-reporte")?.value || "agrupado";
        const qs = grupo && grupo !== "agrupado" ? `?grupo=${encodeURIComponent(grupo)}` : "";
        window.open(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/reporte${qs}`,
          "_blank",
          "noopener"
        );
      }
    });
  }

  const btnZip = elemento("entrega-btn-zip");
  if (btnZip) {
    btnZip.addEventListener("click", () => {
      const clave = claveContratoEntrega();
      if (clave) {
        window.location.href = `/api/analisis/${encodeURIComponent(clave)}/entrega/evidencias.zip`;
      }
    });
  }

  const btnActa = elemento("entrega-btn-acta");
  if (btnActa) {
    btnActa.addEventListener("click", () => {
      const clave = claveContratoEntrega();
      if (clave) {
        const grupo = elemento("entrega-select-grupo-reporte")?.value || "agrupado";
        const qs = grupo && grupo !== "agrupado" ? `?grupo=${encodeURIComponent(grupo)}` : "";
        window.location.href = `/api/analisis/${encodeURIComponent(clave)}/entrega/acta.docx${qs}`;
      }
    });
  }

  const btnItemsXlsx = elemento("entrega-btn-items-xlsx");
  if (btnItemsXlsx) {
    btnItemsXlsx.addEventListener("click", () => {
      const clave = claveContratoEntrega();
      if (clave) {
        window.location.href = `/api/analisis/${encodeURIComponent(clave)}/items.xlsx`;
      }
    });
  }

  elemento("entrega-btn-finalizar-recibida")?.addEventListener("click", () => {
    const clave = claveContratoEntrega();
    const activa = recibidaEnCursoSupervisor();
    if (!clave || !activa) return;
    const verif = estado.entrega?.verificacion || {};
    const fotosCount = (verif.elementos || []).reduce(
      (acc, e) =>
        acc + (e.evidencias || []).filter((ev) => ev.recibida_id === activa.identificador).length,
      0
    );
    abrirModalFinalizarRecibida({
      numeroRecibida: activa.numero,
      resumenRecibida: `Se cerrará la Recibida #${activa.numero} con ${(activa.partidas || []).length} elemento(s) y ${fotosCount} foto(s).`,
      datosIniciales: {
        recibido_por: activa.recibido_por || "Supervisor",
        entregado_por: activa.entregado_por || "",
        numero_remision: activa.numero_remision || "",
        observacion: activa.observacion || "",
      },
      onConfirmar: async (carga) => {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/finalizar`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(conVersionEsperada(carga)),
          }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", `Recibida #${activa.numero} finalizada.`);
        pintarEntrega({ preservarScroll: true });
        window.open(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/reporte?recibida_id=${encodeURIComponent(activa.identificador)}`,
          "_blank",
          "noopener"
        );
      },
    });
  });

  const btnMostrarNuevo = elemento("entrega-btn-mostrar-nuevo");
  const formNuevo = elemento("entrega-form-nuevo");
  const btnCancelarNuevo = elemento("entrega-btn-cancelar-nuevo");
  if (btnMostrarNuevo && formNuevo) {
    btnMostrarNuevo.addEventListener("click", () => {
      formNuevo.hidden = !formNuevo.hidden;
      if (!formNuevo.hidden) elemento("entrega-nuevo-descripcion")?.focus();
    });
  }
  if (btnCancelarNuevo && formNuevo) {
    btnCancelarNuevo.addEventListener("click", () => {
      formNuevo.reset();
      formNuevo.hidden = true;
    });
  }
  if (formNuevo) {
    formNuevo.addEventListener("submit", async (e) => {
      e.preventDefault();
      const clave = claveContratoEntrega();
      if (!clave) return;
      const descripcion = elemento("entrega-nuevo-descripcion")?.value.trim() || "";
      const unidad = elemento("entrega-nuevo-unidad")?.value.trim() || "UND";
      const cantidad = elemento("entrega-nuevo-cantidad")?.value.trim() || "1";
      try {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(
              conVersionEsperada({
                descripcion,
                unidad,
                cantidad_contratada: cantidad,
              })
            ),
          }
        );
        estado.entrega = datos;
        formNuevo.reset();
        const inputUnidad = elemento("entrega-nuevo-unidad");
        if (inputUnidad) inputUnidad.value = "UND";
        const inputCant = elemento("entrega-nuevo-cantidad");
        if (inputCant) inputCant.value = "1";
        formNuevo.hidden = true;
        mostrarAviso("aviso-entrega", "Elemento agregado a la lista de entrega.");
        pintarEntrega({ preservarScroll: true });
      } catch (error) {
        mostrarAviso("aviso-entrega", error.message, true);
      }
    });
  }

  const btnToggleEnlace = elemento("entrega-btn-toggle-enlace");
  if (btnToggleEnlace) {
    btnToggleEnlace.addEventListener("click", async () => {
      const clave = claveContratoEntrega();
      if (!clave) return;
      const activoActual = Boolean(
        estado.entrega && estado.entrega.verificacion && estado.entrega.verificacion.enlace_publico_activo
      );
      try {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(conVersionEsperada({ activo: !activoActual })),
          }
        );
        estado.entrega = datos;
        mostrarAviso(
          "aviso-entrega",
          !activoActual ? "Enlace público activado." : "Enlace público desactivado."
        );
        pintarEntrega({ preservarScroll: true });
      } catch (error) {
        mostrarAviso("aviso-entrega", error.message, true);
      }
    });
  }

  const btnRegenerar = elemento("entrega-btn-regenerar-enlace");
  if (btnRegenerar) {
    btnRegenerar.addEventListener("click", async () => {
      const clave = claveContratoEntrega();
      if (!clave) return;
      const ok = await confirmarAccion({
        titulo: "Regenerar enlace público",
        mensaje: "El enlace anterior dejará de funcionar de inmediato. ¿Deseas generar uno nuevo?",
        textoConfirmar: "Regenerar enlace",
      });
      if (!ok) return;
      try {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(conVersionEsperada({ activo: true, regenerar: true })),
          }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", "Se generó un nuevo enlace público.");
        pintarEntrega({ preservarScroll: true });
      } catch (error) {
        mostrarAviso("aviso-entrega", error.message, true);
      }
    });
  }

  const btnCerrar = elemento("entrega-btn-cerrar-recepcion");
  if (btnCerrar) {
    btnCerrar.addEventListener("click", async () => {
      const clave = claveContratoEntrega();
      if (!clave) return;
      const cerradaActual = Boolean(
        estado.entrega && estado.entrega.verificacion && estado.entrega.verificacion.cerrada
      );
      try {
        const datos = await pedirConVersion(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(conVersionEsperada({ cerrada: !cerradaActual })),
          }
        );
        estado.entrega = datos;
        mostrarAviso(
          "aviso-entrega",
          !cerradaActual ? "Recepción cerrada para edición." : "Recepción reabierta."
        );
        pintarEntrega({ preservarScroll: true });
      } catch (error) {
        mostrarAviso("aviso-entrega", error.message, true);
      }
    });
  }

  const btnCopiar = elemento("entrega-btn-copiar-enlace");
  if (btnCopiar) {
    btnCopiar.addEventListener("click", async () => {
      const url = elemento("entrega-enlace-url")?.value || "";
      if (!url) return;
      try {
        await navigator.clipboard.writeText(url);
        mostrarAviso("aviso-entrega", "Enlace copiado al portapapeles.");
      } catch (_err) {
        const input = elemento("entrega-enlace-url");
        if (input) {
          input.select();
          mostrarAviso("aviso-entrega", "Selecciona y copia el enlace mostrado.");
        }
      }
    });
  }
}
