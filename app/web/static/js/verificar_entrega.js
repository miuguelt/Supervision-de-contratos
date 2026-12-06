/*
  Vista pública móvil-primera para verificar entregas parciales o totales mediante enlace compartido.
*/

"use strict";

import {
  abrirModalCamara,
  abrirModalFinalizarRecibida,
  prepararArchivosParaSubida,
} from "./modulos/entrega_captura.js";

const CLAVE_VERIFICADOR = "cgao_entrega_verificador";

const pubEstado = {
  token: "",
  datos: null,
  filtro: "todos",
  busqueda: "",
  vista: "elementos",
  abiertoParcialId: "",
  toastTimer: null,
};

function pubEl(id) {
  return document.getElementById(id);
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
    }, 4200);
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

function abrirModalFotoPublica(url, titulo, meta) {
  const modal = pubEl("pub-modal-foto");
  const img = pubEl("pub-modal-foto-imagen");
  const t = pubEl("pub-modal-foto-titulo");
  const m = pubEl("pub-modal-foto-meta");
  if (!modal || !img) return;
  if (t) t.textContent = titulo || "Foto de entrega";
  if (m) m.textContent = meta || "";
  img.src = url;
  img.hidden = false;
  modal.hidden = false;
  if (typeof modal.showModal === "function" && !modal.open) {
    modal.showModal();
  }
}

function cerrarModalFotoPublica() {
  const modal = pubEl("pub-modal-foto");
  if (!modal) return;
  if (typeof modal.close === "function" && modal.open) {
    modal.close();
  }
  modal.hidden = true;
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
    pintarEntregaPublica();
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
    pintarEntregaPublica();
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
  pintarEntregaPublica();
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
    pintarEntregaPublica();
  } catch (error) {
    pubAviso(error.message, true);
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

function pintarEntregaPublica() {
  const datos = pubEstado.datos;
  if (!datos) return;
  const verif = datos.verificacion || {};
  const resumen = datos.resumen || {};
  const cerrada = Boolean(verif.cerrada);
  const activa = recibidaEnCursoPublica();
  const partidasActivas = mapaPartidasEnCurso();

  const meta = pubEl("pub-contrato-meta");
  if (meta) {
    const partes = [datos.contrato || datos.numero_proceso || "Contrato", datos.contratista, datos.objeto].filter(Boolean);
    meta.textContent = partes.join(" · ");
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

  const tabRec = pubEl("pub-tab-recibidas");
  if (tabRec) {
    tabRec.textContent = `Recibidas (${(verif.recibidas || []).length})`;
  }
  const tabElem = pubEl("pub-tab-elementos");
  const panelElem = pubEl("pub-panel-elementos");
  const panelRec = pubEl("pub-panel-recibidas");
  if (panelElem) panelElem.hidden = pubEstado.vista !== "elementos";
  if (panelRec) panelRec.hidden = pubEstado.vista !== "recibidas";
  if (tabElem) tabElem.classList.toggle("boton--principal", pubEstado.vista === "elementos");
  if (tabRec) tabRec.classList.toggle("boton--principal", pubEstado.vista === "recibidas");

  // Barra inferior fija para cerrar la recibida en curso
  const barraFija = pubEl("pub-barra-fija");
  const barraTitulo = pubEl("pub-barra-fija-titulo");
  const barraDetalle = pubEl("pub-barra-fija-detalle");
  const btnFinalizar = pubEl("pub-btn-finalizar-recibida");
  if (barraFija) {
    barraFija.hidden = cerrada;
    if (activa) {
      const fotosEnCurso = (verif.elementos || []).reduce(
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
      if (barraDetalle) barraDetalle.textContent = "Toca ✓ Todo, ± Parcial o Cámara en cualquier ítem";
      if (btnFinalizar) btnFinalizar.disabled = true;
    }
  }

  pintarRecibidasPublicas();

  const lista = pubEl("pub-lista");
  if (!lista) return;
  lista.replaceChildren();

  const termino = pubEstado.busqueda.trim().toLowerCase();
  const elementos = (verif.elementos || []).filter((elem) => {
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
    return;
  }

  for (const elem of elementos) {
    const contratado = Number(elem.cantidad_contratada || 0);
    const acumulado = Number(elem.cantidad_recibida || 0);
    const pendiente = Math.max(0, contratado - acumulado);
    const partidaActual = partidasActivas.get(elem.identificador);
    const cantEnCurso = partidaActual ? Number(partidaActual.cantidad || 0) : 0;
    const totalFotos = (elem.evidencias || []).length;

    const tarjeta = document.createElement("article");
    tarjeta.className = `tarjeta entrega-tarjeta entrega-tarjeta--${elem.estado}`;

    const cabecera = document.createElement("div");
    cabecera.className = "entrega-tarjeta__cabecera";

    const info = document.createElement("div");
    info.className = "entrega-tarjeta__info";
    const titulo = document.createElement("h3");
    titulo.textContent = `${elem.numero}. ${elem.descripcion}`;

    const metaTxt = document.createElement("p");
    metaTxt.className = "entrega-tarjeta__meta";
    metaTxt.textContent = `Contratado: ${elem.cantidad_contratada} ${elem.unidad || "UND"} · Acumulado: ${acumulado} · Pendiente: ${pendiente}`;
    if (cantEnCurso > 0) {
      metaTxt.textContent += ` · En esta recibida: +${cantEnCurso}`;
    }
    info.append(titulo, metaTxt);

    const estadoBadge = document.createElement("span");
    estadoBadge.className = `tarjeta__insignia entrega-badge--${elem.estado}`;
    estadoBadge.textContent =
      elem.estado === "recibido" ? "Recibido" : elem.estado === "parcial" ? "Parcial" : "Pendiente";

    cabecera.append(info, estadoBadge);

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
    btnParcial.textContent = cantEnCurso > 0 ? `± Parcial (${cantEnCurso})` : "± Parcial";
    btnParcial.addEventListener("click", () => {
      pubEstado.abiertoParcialId =
        pubEstado.abiertoParcialId === elem.identificador ? "" : elem.identificador;
      pintarEntregaPublica();
    });

    const btnFoto = document.createElement("button");
    btnFoto.type = "button";
    btnFoto.className = "boton boton--principal entrega-btn-tactil";
    btnFoto.disabled = cerrada;
    btnFoto.textContent = totalFotos > 0 ? `Fotos (${totalFotos})` : "Tomar fotos";
    btnFoto.addEventListener("click", () => {
      const verificador = obtenerNombreVerificador();
      if (!verificador) return;
      abrirModalCamara({
        titulo: `${elem.numero}. ${elem.descripcion}`,
        onSubirFotos: (archivos) => subirEvidenciasPublicas(elem.identificador, archivos),
      });
    });

    // Respaldo de input file directo en tarjeta para accesibilidad y compatibilidad directa
    const inputRapido = document.createElement("input");
    inputRapido.type = "file";
    inputRapido.accept = "image/*";
    inputRapido.setAttribute("capture", "environment");
    inputRapido.className = "entrega-input-camara-nativa";
    inputRapido.hidden = true;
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
    for (const ev of elem.evidencias || []) {
      const urlEv = `/api/publico/entregas/${encodeURIComponent(pubEstado.token)}/evidencias/${encodeURIComponent(ev.archivo)}`;
      const itemGal = document.createElement("div");
      itemGal.className = "entrega-miniatura";
      if ((ev.tipo_mime || "").startsWith("image/")) {
        const btnImg = document.createElement("button");
        btnImg.type = "button";
        btnImg.className = "entrega-miniatura__btn";
        const img = document.createElement("img");
        img.src = urlEv;
        img.alt = ev.nombre_original || "Evidencia fotográfica";
        img.loading = "lazy";
        btnImg.append(img);
        btnImg.addEventListener("click", () => {
          abrirModalFotoPublica(
            urlEv,
            `${elem.numero}. ${elem.descripcion}`,
            `Subido por ${ev.subido_por || "Sin nombre"} el ${formatearFechaCorta(ev.subido_en)}`
          );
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
      if (!cerrada && activa && ev.recibida_id === activa.identificador) {
        const btnDel = document.createElement("button");
        btnDel.type = "button";
        btnDel.className = "entrega-miniatura__borrar";
        btnDel.setAttribute("aria-label", `Eliminar foto ${ev.nombre_original || ev.archivo}`);
        btnDel.textContent = "×";
        btnDel.addEventListener("click", () => eliminarEvidenciaPublica(elem.identificador, ev.identificador));
        itemGal.append(btnDel);
      }
      galeria.append(itemGal);
    }
    if ((elem.evidencias || []).length) {
      evidenciasBox.append(galeria);
    }

    tarjeta.append(cabecera, accionesRapidas, panelParcial);
    if (evidenciasBox.childElementCount) {
      tarjeta.append(evidenciasBox);
    }
    lista.append(tarjeta);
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
    actualizarResumenIdentificacion(false);
  }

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

  const btnCerrar = pubEl("pub-cerrar-modal-foto");
  if (btnCerrar) btnCerrar.addEventListener("click", cerrarModalFotoPublica);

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
