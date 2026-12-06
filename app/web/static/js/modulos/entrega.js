/* Módulo entrega.js — gestión de recibidas parciales, cámara en vivo, QR, firma táctil y reportes. */

import { actualizarPanelResumen, actualizarResumenMenu } from "./dashboard.js";
import { elemento, estado, mostrarAviso, pedir, texto } from "./estado.js";
import { abrirModalApp, confirmarAccion } from "./navegacion.js";
import {
  abrirModalCamara,
  abrirModalFinalizarRecibida,
  prepararArchivosParaSubida,
} from "./entrega_captura.js";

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

export async function cargarEntrega({ silencioso = false } = {}) {
  const clave = claveContratoEntrega();
  if (!clave) {
    estado.entrega = null;
    pintarEntrega();
    return;
  }
  estado.cargandoEntrega = true;
  try {
    const datos = await pedir(`/api/analisis/${encodeURIComponent(clave)}/entrega`);
    estado.entrega = datos;
    pintarEntrega();
  } catch (error) {
    if (!silencioso) mostrarAviso("aviso-entrega", error.message, true);
  } finally {
    estado.cargandoEntrega = false;
  }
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
        body: JSON.stringify(carga),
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
      throw new Error(datos.detail || "No se pudo actualizar la recibida.");
    }
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Registro actualizado en la recibida en curso.");
    pintarEntrega();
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
    throw new Error(datos.detail || "No se pudo guardar la evidencia.");
  }
  estado.entrega = datos;
  mostrarAviso("aviso-entrega", "Evidencia agregada al elemento.");
  pintarEntrega();
}

async function eliminarEvidenciaSupervisor(elementoId, evidenciaId) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  const confirmar = await confirmarAccion({
    titulo: "Eliminar evidencia",
    mensaje: "¿Seguro que deseas eliminar esta foto o soporte del elemento?",
    textoConfirmar: "Eliminar evidencia",
  });
  if (!confirmar) return;
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elementoId)}/evidencias/${encodeURIComponent(evidenciaId)}`,
      { method: "DELETE" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Evidencia eliminada.");
    pintarEntrega();
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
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
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos/${encodeURIComponent(elem.identificador)}`,
      { method: "DELETE" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", "Elemento retirado de la lista.");
    pintarEntrega();
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

async function reabrirRecibidaUI(recibida) {
  const clave = claveContratoEntrega();
  if (!clave) return;
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/${encodeURIComponent(recibida.identificador)}/reabrir`,
      { method: "POST" }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", `Recibida #${recibida.numero} reabierta para edición.`);
    pintarEntrega();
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
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/${encodeURIComponent(recibida.identificador)}/anular`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ motivo: "Anulada por el supervisor" }),
      }
    );
    estado.entrega = datos;
    mostrarAviso("aviso-entrega", `Recibida #${recibida.numero} anulada.`);
    pintarEntrega();
  } catch (error) {
    mostrarAviso("aviso-entrega", error.message, true);
  }
}

function abrirModalFotoEntrega(url, titulo, meta) {
  const img = elemento("modal-foto-imagen");
  const tituloEl = elemento("modal-foto-titulo");
  const metaEl = elemento("modal-foto-meta");
  const descargarEl = elemento("modal-foto-descargar");
  if (tituloEl) tituloEl.textContent = titulo || "Evidencia de entrega";
  if (metaEl) metaEl.textContent = meta || "";
  if (descargarEl) descargarEl.href = `${url}${url.includes("?") ? "&" : "?"}descargar=true`;
  if (img) {
    img.src = url;
    img.hidden = false;
  }
  abrirModalApp("modal-foto-entrega");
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

export function pintarEntrega() {
  const clave = claveContratoEntrega();
  const vacio = elemento("entrega-vacio");
  const contenido = elemento("entrega-contenido");
  const btnSync = elemento("entrega-btn-sincronizar");
  const btnReporte = elemento("entrega-btn-reporte");
  const btnZip = elemento("entrega-btn-zip");
  const btnActa = elemento("entrega-btn-acta");

  if (!clave) {
    if (vacio) vacio.hidden = false;
    if (contenido) contenido.hidden = true;
    if (btnSync) btnSync.disabled = true;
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
  texto(elemento("entrega-conteo-lista"), String((verif.elementos || []).length));

  const recBarra = elemento("entrega-recibida-barra");
  const recBarraTxt = elemento("entrega-recibida-barra-texto");
  const btnFinalizarRec = elemento("entrega-btn-finalizar-recibida");
  if (recBarra) {
    recBarra.hidden = cerrada || !activa;
    if (activa) {
      const fotosEnCurso = (verif.elementos || []).reduce(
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

  const lista = elemento("entrega-lista");
  if (lista) {
    lista.replaceChildren();
    const termino = (estado.busquedaEntrega || "").trim().toLowerCase();
    const filtrados = (verif.elementos || []).filter((elem) => {
      if (estado.filtroEntrega === "pendientes" && elem.estado === "recibido") return false;
      if (estado.filtroEntrega === "recibidos" && elem.estado !== "recibido") return false;
      if (estado.filtroEntrega === "en_curso" && !partidasActivas.has(elem.identificador)) {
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
      vaciaP.textContent = (verif.elementos || []).length
        ? "No hay elementos en este filtro o búsqueda."
        : "Este contrato aún no tiene ítems extraídos. Usa «+ Agregar elemento» o «Sincronizar del contrato» después de analizar.";
      lista.append(vaciaP);
    } else {
      for (const elem of filtrados) {
        const contratado = Number(elem.cantidad_contratada || 0);
        const acumulado = Number(elem.cantidad_recibida || 0);
        const pendiente = Math.max(0, contratado - acumulado);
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
                : "Marcar recibido";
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
        info.className = "entrega-tarjeta__info";
        const h3 = document.createElement("h3");
        h3.textContent = `${elem.numero}. ${elem.descripcion}`;
        const meta = document.createElement("p");
        meta.className = "entrega-tarjeta__meta";
        const partesMeta = [
          `Contratado: ${elem.cantidad_contratada} ${elem.unidad || "UND"}`,
          `Acumulado: ${acumulado}`,
          `Pendiente: ${pendiente}`,
          elem.origen_item === "manual"
            ? "Manual"
            : elem.origen_item === "adicion"
              ? "Adición"
              : "Contrato",
        ];
        if (cantEnCurso > 0) {
          partesMeta.push(`En esta recibida: +${cantEnCurso}`);
        }
        if (elem.verificado_por) {
          const canal = elem.via_publica ? "enlace público" : "supervisor";
          partesMeta.push(
            `Verificó: ${elem.verificado_por} (${canal}${elem.verificado_en ? `, ${formatearFechaEntrega(elem.verificado_en)}` : ""})`
          );
        }
        meta.textContent = partesMeta.join(" · ");
        info.append(h3, meta);

        cabecera.append(btnCheck, info);

        if (elem.origen_item === "manual" && !cerrada) {
          const btnBorrarElem = document.createElement("button");
          btnBorrarElem.type = "button";
          btnBorrarElem.className = "boton boton--compacto boton--peligro";
          btnBorrarElem.textContent = "Quitar";
          btnBorrarElem.addEventListener("click", () => eliminarElementoManualUI(elem));
          cabecera.append(btnBorrarElem);
        }

        const controles = document.createElement("div");
        controles.className = "entrega-tarjeta__controles";

        const labelCant = document.createElement("label");
        labelCant.className = "campo entrega-campo-cantidad";
        labelCant.innerHTML = "<span>En esta recibida</span>";
        const inputCant = document.createElement("input");
        inputCant.type = "number";
        inputCant.min = "0";
        inputCant.step = "any";
        inputCant.disabled = cerrada;
        inputCant.value = cantEnCurso > 0 ? String(cantEnCurso) : "";
        inputCant.placeholder = String(pendiente > 0 ? pendiente : contratado);
        labelCant.append(inputCant);

        const labelNota = document.createElement("label");
        labelNota.className = "campo entrega-campo-nota";
        labelNota.innerHTML = "<span>Observación</span>";
        const inputNota = document.createElement("input");
        inputNota.type = "text";
        inputNota.disabled = cerrada;
        inputNota.value = partidaActual?.observacion || elem.observacion || "";
        inputNota.placeholder = "Novedad, serie o estado físico";
        labelNota.append(inputNota);

        const btnGuardarDet = document.createElement("button");
        btnGuardarDet.type = "button";
        btnGuardarDet.className = "boton boton--compacto";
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
          btnCam.textContent = totalFotos > 0 ? `Tomar fotos (${totalFotos})` : "Tomar fotos";
          btnCam.addEventListener("click", () => {
            abrirModalCamara({
              titulo: `${elem.numero}. ${elem.descripcion}`,
              onSubirFotos: (archivos) => subirEvidenciasSupervisor(elem.identificador, archivos),
            });
          });

          const inpFoto = document.createElement("input");
          inpFoto.type = "file";
          inpFoto.accept = "image/*,.pdf";
          inpFoto.setAttribute("capture", "environment");
          inpFoto.multiple = true;
          inpFoto.hidden = true;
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
        for (const ev of elem.evidencias || []) {
          const urlEv = `/api/analisis/${encodeURIComponent(clave)}/entrega/evidencias/${encodeURIComponent(ev.archivo)}`;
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
              abrirModalFotoEntrega(
                urlEv,
                `${elem.numero}. ${elem.descripcion}`,
                `${ev.subido_por || "Supervisor"} · ${formatearFechaEntrega(ev.subido_en)}`
              );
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
          galeria.append(itemGal);
        }
        evBox.append(galeria);

        tarjeta.append(cabecera, controles, evBox);
        lista.append(tarjeta);
      }
    }
  }

  actualizarResumenMenu();
  actualizarPanelResumen();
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/sincronizar`,
          { method: "POST" }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", "Lista sincronizada con el contrato.");
        pintarEntrega();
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
        window.open(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/reporte`,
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
        window.location.href = `/api/analisis/${encodeURIComponent(clave)}/entrega/acta.docx`;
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/recibidas/finalizar`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(carga),
          }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", `Recibida #${activa.numero} finalizada.`);
        pintarEntrega();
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/elementos`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              descripcion,
              unidad,
              cantidad_contratada: cantidad,
            }),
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
        pintarEntrega();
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ activo: !activoActual }),
          }
        );
        estado.entrega = datos;
        mostrarAviso(
          "aviso-entrega",
          !activoActual ? "Enlace público activado." : "Enlace público desactivado."
        );
        pintarEntrega();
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ activo: true, regenerar: true }),
          }
        );
        estado.entrega = datos;
        mostrarAviso("aviso-entrega", "Se generó un nuevo enlace público.");
        pintarEntrega();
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
        const datos = await pedir(
          `/api/analisis/${encodeURIComponent(clave)}/entrega/enlace`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ cerrada: !cerradaActual }),
          }
        );
        estado.entrega = datos;
        mostrarAviso(
          "aviso-entrega",
          !cerradaActual ? "Recepción cerrada para edición." : "Recepción reabierta."
        );
        pintarEntrega();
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
