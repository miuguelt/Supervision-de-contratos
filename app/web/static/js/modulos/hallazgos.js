/* Módulo hallazgos.js — navegación directa, guías paso a paso y seguimiento de hallazgos. */

import { contarSeveridad, pintarPlanAccion } from "./analizar.js";
import { elemento, estado, fechaYHora, mostrarAviso, pedir, texto } from "./estado.js";
import { crearEnlaceOrigen, documentoEnExpedientePorNombre, normalizarTextoSimple } from "./informe.js";
import { irABloqueInforme, mostrarVista, resaltarNodoTemporal } from "./navegacion.js";
import { abrirVisor } from "./visor.js";

function primeraEvidenciaDocumental(hallazgo) {
  for (const ev of (hallazgo && hallazgo.evidencias) || []) {
    const origen = (ev && ev.origen) || {};
    if (origen.tipo === "fuente_web" || !origen.documento) continue;
    if (documentoEnExpedientePorNombre(origen.documento)) {
      return { documento: origen.documento, pagina: origen.pagina || 1 };
    }
  }
  return null;
}

export function abrirSoporteHallazgoActivo() {
  const soporte = primeraEvidenciaDocumental(estado.hallazgoActivo);
  if (!soporte) return;
  abrirVisor(soporte.documento, soporte.pagina);
}

const GUIA_FALLBACK = {
  tipo: "en_app",
  tipo_legible: "En esta aplicación",
  donde: "4. Informe GCCON-F-031",
  destino: {
    etiqueta: "Ir al informe GCCON-F-031",
    vista: "vista-informe",
    bloque: "bloque-aspectos",
    selector: "#campos-generales",
  },
  que_necesitas: "Documento o campo citado en la evidencia del hallazgo.",
  pasos: [
    "Lee la descripción y abre el documento citado en la evidencia.",
    "Corrige el dato correspondiente o carga el soporte faltante.",
    "Vuelve a analizar o deja una nota motivada si requiere aclaración.",
  ],
  como_verificar: "El hallazgo desaparece al reevaluar o queda marcado como atendido o justificado.",
  acciones_secundarias: [],
  enlaces_oficiales: [],
};

function guiaDe(hallazgo) {
  return hallazgo && hallazgo.guia ? hallazgo.guia : GUIA_FALLBACK;
}

function gestionDe(hallazgo) {
  return (
    (hallazgo && hallazgo.gestion) || {
      estado: "pendiente",
      estado_legible: "Pendiente",
      nota: "",
      actualizado_en: "",
      actualizado_por: "",
      resuelto: false,
    }
  );
}

export function ejecutarDestinoHallazgo(destino, hallazgo = null) {
  const objetivo = destino || guiaDe(hallazgo).destino;
  if (!objetivo || !objetivo.vista) return;

  if (hallazgo) {
    estado.hallazgoActivo = hallazgo;
    estado.hallazgoActivoResuelto = false;
  }

  if (objetivo.vista === "vista-informe") {
    irABloqueInforme(objetivo.bloque || "bloque-aspectos", objetivo.selector || "");
  } else {
    mostrarVista(objetivo.vista);
    if (objetivo.selector) {
      const nodo = document.querySelector(`#${objetivo.vista} ${objetivo.selector}`) || document.querySelector(objetivo.selector);
      if (nodo) {
        if (typeof nodo.scrollIntoView === "function") {
          nodo.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        if (typeof nodo.focus === "function") nodo.focus({ preventScroll: true });
        resaltarNodoTemporal(nodo);
      }
    }
  }
  pintarFranjaHallazgoActivo();
}

export function filtrarHallazgosPorReglas(reglas) {
  const lista = Array.from(new Set((reglas || []).map((r) => String(r || "").trim().toUpperCase()).filter(Boolean)));
  const busq = elemento("filtro-texto-hallazgos");
  if (busq) busq.value = "";
  estado.filtroHallazgosTexto = "";
  estado.filtroHallazgosReglas = lista;
  const selPersp = elemento("filtro-perspectiva");
  const selSev = elemento("filtro-severidad");
  const selTipo = elemento("filtro-tipo-correccion");
  const selDest = elemento("filtro-destino-hallazgos");
  const selGest = elemento("filtro-gestion-hallazgos");
  if (selPersp) selPersp.value = "";
  if (selSev) selSev.value = "";
  if (selTipo) selTipo.value = "";
  if (selDest) selDest.value = "";
  if (selGest) selGest.value = "";
  estado.filtroHallazgosCerteza = "";
  estado.filtroHallazgosTipoCorreccion = "";
  estado.filtroHallazgosDestino = "";
  estado.filtroHallazgosGestion = "";
  pintarHallazgos();
  mostrarVista("vista-hallazgos");
  pintarFranjaHallazgoActivo();
}

export function filtrarHallazgosPorRegla(textoRegla) {
  filtrarHallazgosPorReglas([textoRegla]);
}

export function pintarFranjaHallazgoActivo() {
  const franja = elemento("franja-hallazgo-activo");
  if (!franja) return;
  const vistaActiva = document.querySelector("main .vista--activa")?.id || "";
  const activo = estado.hallazgoActivo;
  if (!activo || vistaActiva === "vista-hallazgos" || vistaActiva === "vista-dashboard") {
    franja.hidden = true;
    return;
  }
  const guia = guiaDe(activo);
  const regla = elemento("franja-hallazgo-regla");
  const titulo = elemento("franja-hallazgo-titulo");
  const badge = elemento("franja-hallazgo-estado");
  const pasos = elemento("franja-hallazgo-pasos");
  if (regla) regla.textContent = activo.regla || "";
  if (titulo) titulo.textContent = activo.titulo || "";
  franja.classList.toggle("franja-hallazgo--resuelto", Boolean(estado.hallazgoActivoResuelto));
  if (badge) {
    badge.textContent = estado.hallazgoActivoResuelto ? "Resuelto" : "En corrección";
  }
  if (pasos) {
    pasos.textContent = estado.hallazgoActivoResuelto
      ? "Este hallazgo ya no figura como pendiente tras guardar los cambios. Puedes volver a Hallazgos o pasar al siguiente pendiente."
      : `Dónde: ${guia.donde}. Pasos: ${(guia.pasos || []).slice(0, 2).join(" ")}`;
  }
  const btnSoporte = elemento("franja-hallazgo-soporte");
  if (btnSoporte) {
    const soporte = primeraEvidenciaDocumental(activo);
    btnSoporte.hidden = !soporte;
    if (soporte) {
      btnSoporte.textContent = soporte.pagina > 1 ? `Ver soporte (pág. ${soporte.pagina})` : "Ver soporte";
    }
  }
  franja.hidden = false;
}

export function verificarResolucionHallazgoActivo(nuevosHallazgos) {
  const activo = estado.hallazgoActivo;
  if (!activo || !activo.clave_estable) return;
  const siguePendiente = (nuevosHallazgos || []).some(
    (h) => h.clave_estable === activo.clave_estable && !gestionDe(h).resuelto
  );
  estado.hallazgoActivoResuelto = !siguePendiente;
  pintarFranjaHallazgoActivo();
}

export function irASiguienteHallazgoPendiente() {
  const todos = estado.hallazgos || [];
  const actualClave = estado.hallazgoActivo && estado.hallazgoActivo.clave_estable;
  const pendientes = todos.filter((h) => !gestionDe(h).resuelto);
  if (!pendientes.length) {
    estado.hallazgoActivo = null;
    estado.hallazgoActivoResuelto = false;
    pintarFranjaHallazgoActivo();
    mostrarVista("vista-hallazgos");
    return;
  }
  const idxActual = pendientes.findIndex((h) => h.clave_estable === actualClave);
  const siguiente = pendientes[(idxActual + 1) % pendientes.length];
  ejecutarDestinoHallazgo(guiaDe(siguiente).destino, siguiente);
}

export function cerrarFranjaHallazgoActivo() {
  estado.hallazgoActivo = null;
  estado.hallazgoActivoResuelto = false;
  pintarFranjaHallazgoActivo();
}

export async function guardarGestionHallazgo(hallazgo, estadoNuevo, nota = "") {
  if (!estado.analisis || !hallazgo.clave_estable) return false;
  const limpia = String(nota || "").trim();
  if (estadoNuevo === "justificado" && limpia.length < 10) {
    mostrarAviso(
      "aviso-fuentes",
      "Para justificar un hallazgo escribe una nota motivada de al menos 10 caracteres.",
      true
    );
    const avisoFuentes = elemento("aviso-fuentes");
    if (avisoFuentes) avisoFuentes.hidden = false;
    return false;
  }
  try {
    const datos = await pedir(
      `/api/analisis/${encodeURIComponent(estado.analisis)}/hallazgos/${encodeURIComponent(hallazgo.clave_estable)}/gestion`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ estado: estadoNuevo, nota: limpia }),
      }
    );
    estado.hallazgos = datos.hallazgos || [];
    estado.cobertura = datos.cobertura || estado.cobertura;
    if (Array.isArray(datos.plantillas_nota)) {
      estado.plantillasNotaHallazgo = datos.plantillas_nota;
    }
    if (datos.integridad_historial) {
      estado.integridadHistorialHallazgos = datos.integridad_historial;
    }
    const efectivo = datos.conteo_efectivo || datos.conteo_severidad || {};
    if (elemento("conteo-alta")) texto(elemento("conteo-alta"), efectivo.alta || 0);
    if (elemento("conteo-media")) texto(elemento("conteo-media"), efectivo.media || 0);
    if (elemento("conteo-informativa")) texto(elemento("conteo-informativa"), efectivo.informativa || 0);
    pintarPlanAccion(estado.cobertura);
    pintarHallazgos();
    verificarResolucionHallazgoActivo(estado.hallazgos);
    return true;
  } catch (error) {
    const avisoFuentes = elemento("aviso-fuentes");
    if (avisoFuentes) {
      avisoFuentes.hidden = false;
      mostrarAviso("aviso-fuentes", error.message, true);
    }
    return false;
  }
}

function coincideConFiltros(hallazgo, filtros) {
  if (filtros.perspectiva && hallazgo.perspectiva !== filtros.perspectiva) return false;
  if (filtros.severidad && hallazgo.severidad !== filtros.severidad) return false;
  if (filtros.certeza && hallazgo.certeza !== filtros.certeza) return false;
  const guia = guiaDe(hallazgo);
  if (filtros.tipoCorreccion && guia.tipo !== filtros.tipoCorreccion) return false;
  if (filtros.destino && (guia.destino?.vista || "") !== filtros.destino) return false;
  const gestion = gestionDe(hallazgo);
  if (filtros.gestion && gestion.estado !== filtros.gestion) return false;
  if (Array.isArray(filtros.reglas) && filtros.reglas.length && !filtros.reglas.includes(String(hallazgo.regla || "").toUpperCase())) return false;
  if (filtros.textoBusqueda) {
    const terminos = filtros.textoBusqueda.split(/\s+/).filter(Boolean);
    const evidenciasTxt = (hallazgo.evidencias || [])
      .map((ev) => `${(ev.origen && ev.origen.documento) || ""} ${ev.texto || ""}`)
      .join(" ");
    const acumulado = normalizarTextoSimple(
      `${hallazgo.regla} ${hallazgo.titulo} ${hallazgo.perspectiva} ${hallazgo.descripcion || ""} ${hallazgo.recomendacion || ""} ${hallazgo.fundamento || ""} ${guia.donde || ""} ${evidenciasTxt}`
    );
    if (!terminos.every((t) => acumulado.includes(t))) return false;
  }
  return true;
}

export function pintarHallazgos() {
  const lista = elemento("hallazgos");
  if (!lista) return;
  lista.innerHTML = "";
  const filtros = {
    perspectiva: elemento("filtro-perspectiva")?.value || "",
    severidad: elemento("filtro-severidad")?.value || "",
    certeza: estado.filtroHallazgosCerteza || "",
    tipoCorreccion: estado.filtroHallazgosTipoCorreccion || elemento("filtro-tipo-correccion")?.value || "",
    destino: estado.filtroHallazgosDestino || elemento("filtro-destino-hallazgos")?.value || "",
    gestion: estado.filtroHallazgosGestion || elemento("filtro-gestion-hallazgos")?.value || "",
    reglas: estado.filtroHallazgosReglas || [],
    textoBusqueda: normalizarTextoSimple(
      estado.filtroHallazgosTexto || elemento("filtro-texto-hallazgos")?.value || ""
    ),
  };

  const todos = estado.hallazgos || [];
  const pendientes = todos.filter((h) => !gestionDe(h).resuelto);
  const conteos = contarSeveridad(pendientes);
  const totalSinVerificar = pendientes.filter((h) => h.certeza === "sin_verificar").length;
  const asignarConteo = (id, valor) => {
    const nodo = elemento(id);
    if (nodo) nodo.textContent = String(valor);
  };
  asignarConteo("conteo-rapido-todos", todos.length);
  asignarConteo("conteo-rapido-alta", conteos.alta || 0);
  asignarConteo("conteo-rapido-media", conteos.media || 0);
  asignarConteo("conteo-rapido-informativa", conteos.informativa || 0);
  asignarConteo("conteo-rapido-sin-verificar", totalSinVerificar);

  for (const btn of document.querySelectorAll("[data-rapido-severidad]")) {
    const activa = !filtros.certeza && btn.dataset.rapidoSeveridad === filtros.severidad;
    btn.classList.toggle("pildora-filtro--activa", activa);
    btn.setAttribute("aria-pressed", String(activa));
  }
  const btnSinVerificar = elemento("boton-filtro-sin-verificar");
  if (btnSinVerificar) {
    const activa = filtros.certeza === "sin_verificar";
    btnSinVerificar.classList.toggle("pildora-filtro--activa", activa);
    btnSinVerificar.setAttribute("aria-pressed", String(activa));
  }

  const visibles = todos.filter((h) => coincideConFiltros(h, filtros));
  const resueltosVisibles = visibles.filter((h) => gestionDe(h).resuelto).length;
  const resumenFiltro = elemento("resumen-filtro-hallazgos");
  if (resumenFiltro) {
    const filtroReglasTxt = (filtros.reglas || []).length
      ? ` · Reglas: ${filtros.reglas.join(", ")}`
      : "";
    resumenFiltro.textContent = todos.length
      ? `Mostrando ${visibles.length} de ${todos.length} hallazgos` +
        (resueltosVisibles ? ` (${resueltosVisibles} gestionados)` : "") +
        filtroReglasTxt
      : "Sin hallazgos";
  }

  if (!visibles.length) {
    const vacio = document.createElement("li");
    vacio.className = "hallazgo";
    vacio.textContent = "Ningún hallazgo con esos filtros.";
    lista.append(vacio);
    return;
  }

  if (!estado.agruparHallazgosPorRegla) {
    for (const hallazgo of visibles) lista.append(crearHallazgo(hallazgo));
    return;
  }

  const grupos = new Map();
  for (const hallazgo of visibles) {
    const listaGrupo = grupos.get(hallazgo.regla) || [];
    listaGrupo.push(hallazgo);
    grupos.set(hallazgo.regla, listaGrupo);
  }
  for (const casos of grupos.values()) {
    lista.append(crearHallazgo(casos[0]));
    if (casos.length > 1) {
      const filaGrupo = document.createElement("li");
      filaGrupo.className = "hallazgo-grupo-fila";
      const det = document.createElement("details");
      det.className = "hallazgo-grupo";
      const sum = document.createElement("summary");
      sum.className = "hallazgo-grupo__resumen";
      sum.textContent = `Ver ${casos.length - 1} ${casos.length - 1 === 1 ? "caso adicional" : "casos adicionales"} de ${casos[0].regla}`;
      const sublista = document.createElement("ul");
      sublista.className = "hallazgo-grupo__lista";
      for (const extra of casos.slice(1)) sublista.append(crearHallazgo(extra));
      det.append(sum, sublista);
      filaGrupo.append(det);
      lista.append(filaGrupo);
    }
  }
}

export function crearHallazgo(hallazgo) {
  const guia = guiaDe(hallazgo);
  const gestion = gestionDe(hallazgo);
  const item = document.createElement("li");
  item.className =
    `hallazgo hallazgo--${hallazgo.severidad}` +
    (gestion.resuelto ? " hallazgo--resuelto" : "");

  const cabeza = document.createElement("div");
  cabeza.className = "hallazgo__cabeza";

  const regla = document.createElement("span");
  regla.className = "hallazgo__regla";
  regla.textContent = hallazgo.regla;

  const titulo = document.createElement("h3");
  titulo.className = "hallazgo__titulo";
  titulo.textContent = hallazgo.titulo;

  const etiqueta = document.createElement("span");
  etiqueta.className = "hallazgo__etiqueta";
  etiqueta.textContent =
    hallazgo.certeza === "sin_verificar"
      ? `${hallazgo.perspectiva} · sin verificar`
      : hallazgo.perspectiva;

  const tipoBadge = document.createElement("span");
  tipoBadge.className = `hallazgo__tipo hallazgo__tipo--${guia.tipo}`;
  tipoBadge.textContent = guia.tipo_legible;

  cabeza.append(regla, titulo, etiqueta, tipoBadge);

  if (gestion.estado !== "pendiente") {
    const estadoBadge = document.createElement("span");
    estadoBadge.className = `hallazgo__estado-gestion hallazgo__estado-gestion--${gestion.estado}`;
    estadoBadge.textContent = gestion.estado_legible;
    cabeza.append(estadoBadge);
  }

  const descripcion = document.createElement("p");
  descripcion.className = "hallazgo__descripcion prosa";
  descripcion.textContent = hallazgo.descripcion;
  item.append(cabeza, descripcion);

  if (hallazgo.recomendacion) {
    const recomendacion = document.createElement("p");
    recomendacion.className = "hallazgo__recomendacion prosa";
    const fuerte = document.createElement("strong");
    fuerte.textContent = "Qué hacer: ";
    recomendacion.append(fuerte, document.createTextNode(hallazgo.recomendacion));
    item.append(recomendacion);
  }

  const donde = document.createElement("p");
  donde.className = "hallazgo__donde prosa";
  const fuerteDonde = document.createElement("strong");
  fuerteDonde.textContent = "Dónde se corrige: ";
  donde.append(fuerteDonde, document.createTextNode(guia.donde));
  item.append(donde);

  const detGuia = document.createElement("details");
  detGuia.className = "hallazgo__guia";
  const sumGuia = document.createElement("summary");
  sumGuia.className = "hallazgo__guia-resumen";
  sumGuia.textContent = "Cómo corregirlo paso a paso";
  const cuerpoGuia = document.createElement("div");
  cuerpoGuia.className = "hallazgo__guia-cuerpo";

  const pNecesita = document.createElement("p");
  pNecesita.className = "prosa";
  const fNec = document.createElement("strong");
  fNec.textContent = "Qué necesitas: ";
  pNecesita.append(fNec, document.createTextNode(guia.que_necesitas));
  cuerpoGuia.append(pNecesita);

  const olPasos = document.createElement("ol");
  olPasos.className = "hallazgo__pasos";
  for (const paso of guia.pasos || []) {
    const li = document.createElement("li");
    li.textContent = paso;
    olPasos.append(li);
  }
  cuerpoGuia.append(olPasos);

  const pVerificar = document.createElement("p");
  pVerificar.className = "prosa";
  const fVer = document.createElement("strong");
  fVer.textContent = "Cómo verificar: ";
  pVerificar.append(fVer, document.createTextNode(guia.como_verificar));
  cuerpoGuia.append(pVerificar);

  if (Array.isArray(guia.enlaces_oficiales) && guia.enlaces_oficiales.length) {
    const enlaces = document.createElement("div");
    enlaces.className = "hallazgo__enlaces";
    for (const info of guia.enlaces_oficiales) {
      const a = document.createElement("a");
      a.className = "boton boton--compacto";
      a.href = info.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = `${info.etiqueta} ↗`;
      enlaces.append(a);
    }
    cuerpoGuia.append(enlaces);
  }
  detGuia.append(sumGuia, cuerpoGuia);
  item.append(detGuia);

  for (const evidencia of hallazgo.evidencias || []) {
    const cita = document.createElement("p");
    cita.className = "hallazgo__evidencia";
    const origen = evidencia.origen || {};
    const ubicacion = origen.pagina
      ? `${origen.documento}, página ${origen.pagina}`
      : origen.documento;
    cita.append(document.createTextNode(`Evidencia: ${ubicacion} — ${evidencia.texto} `));
    const enlace = crearEnlaceOrigen(origen, "campo__origen");
    if (enlace && enlace.tagName === "BUTTON") {
      enlace.textContent = origen.pagina ? `Ver pág. ${origen.pagina}` : "Ver archivo";
      cita.append(enlace);
    }
    item.append(cita);
  }

  if (hallazgo.fundamento) {
    const fundamento = document.createElement("p");
    fundamento.className = "hallazgo__fundamento";
    fundamento.textContent = `Fundamento: ${hallazgo.fundamento}`;
    item.append(fundamento);
  }

  if (gestion.estado !== "pendiente" && (gestion.nota || gestion.actualizado_en)) {
    const pNota = document.createElement("p");
    pNota.className = "hallazgo__nota-guardada prosa";
    const partes = [`${gestion.estado_legible}`];
    if (gestion.actualizado_en) partes.push(fechaYHora(gestion.actualizado_en));
    if (gestion.nota) partes.push(gestion.nota);
    pNota.textContent = `Seguimiento: ${partes.join(" · ")}`;
    item.append(pNota);
  }

  const pie = document.createElement("div");
  pie.className = "hallazgo__acciones";
  const btnPrincipal = document.createElement("button");
  btnPrincipal.type = "button";
  btnPrincipal.className = "boton boton--compacto boton--principal";
  btnPrincipal.textContent = `${guia.destino.etiqueta} →`;
  btnPrincipal.addEventListener("click", () => ejecutarDestinoHallazgo(guia.destino, hallazgo));
  pie.append(btnPrincipal);

  for (const sec of guia.acciones_secundarias || []) {
    const btnSec = document.createElement("button");
    btnSec.type = "button";
    btnSec.className = "boton boton--compacto";
    btnSec.textContent = sec.etiqueta;
    btnSec.addEventListener("click", () => ejecutarDestinoHallazgo(sec, hallazgo));
    pie.append(btnSec);
  }
  const soporteEvidencia = primeraEvidenciaDocumental(hallazgo);
  if (soporteEvidencia) {
    const btnSoporte = document.createElement("button");
    btnSoporte.type = "button";
    btnSoporte.className = "boton boton--compacto";
    btnSoporte.textContent = soporteEvidencia.pagina > 1
      ? `Ver soporte (pág. ${soporteEvidencia.pagina})`
      : "Ver soporte";
    btnSoporte.addEventListener("click", () => abrirVisor(soporteEvidencia.documento, soporteEvidencia.pagina));
    pie.append(btnSoporte);
  }
  item.append(pie);

  if (estado.analisis && hallazgo.clave_estable) {
    const gestionBar = document.createElement("div");
    gestionBar.className = "hallazgo__gestion";
    const inputNota = document.createElement("input");
    inputNota.type = "text";
    inputNota.className = "hallazgo__gestion-nota";
    inputNota.placeholder = "Nota de atención o justificación (obligatoria para justificar, mín. 10 caracteres)…";
    inputNota.value = gestion.nota || "";
    inputNota.setAttribute("aria-label", `Nota de seguimiento para ${hallazgo.regla}`);

    const btnAtendido = document.createElement("button");
    btnAtendido.type = "button";
    btnAtendido.className = "boton boton--compacto";
    btnAtendido.textContent = "Marcar atendido";
    btnAtendido.addEventListener("click", () => guardarGestionHallazgo(hallazgo, "atendido", inputNota.value));

    const btnJustificado = document.createElement("button");
    btnJustificado.type = "button";
    btnJustificado.className = "boton boton--compacto";
    btnJustificado.textContent = "Justificar con nota";
    btnJustificado.addEventListener("click", () => guardarGestionHallazgo(hallazgo, "justificado", inputNota.value));

    gestionBar.append(inputNota, btnAtendido, btnJustificado);
    if (gestion.estado !== "pendiente") {
      const btnReabrir = document.createElement("button");
      btnReabrir.type = "button";
      btnReabrir.className = "boton boton--compacto";
      btnReabrir.textContent = "Reabrir";
      btnReabrir.addEventListener("click", () => guardarGestionHallazgo(hallazgo, "pendiente", ""));
      gestionBar.append(btnReabrir);
    }
    const plantillas = estado.plantillasNotaHallazgo || [];
    if (plantillas.length) {
      const filaPlantillas = document.createElement("div");
      filaPlantillas.className = "hallazgo__plantillas";
      for (const textoPlantilla of plantillas) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "hallazgo__plantilla-btn";
        chip.textContent = textoPlantilla.length > 42 ? `${textoPlantilla.slice(0, 42)}…` : textoPlantilla;
        chip.title = textoPlantilla;
        chip.addEventListener("click", () => {
          inputNota.value = textoPlantilla;
          inputNota.focus({ preventScroll: true });
        });
        filaPlantillas.append(chip);
      }
      gestionBar.append(filaPlantillas);
    }
    item.append(gestionBar);
  }

  const historial = Array.isArray(hallazgo.historial) ? hallazgo.historial : [];
  if (historial.length) {
    const detHist = document.createElement("details");
    detHist.className = "hallazgo__historial";
    const sumHist = document.createElement("summary");
    sumHist.className = "hallazgo__historial-resumen";
    sumHist.textContent = `Historial auditable (${historial.length} ${historial.length === 1 ? "movimiento" : "movimientos"})`;
    const ulHist = document.createElement("ul");
    ulHist.className = "hallazgo__historial-lista";
    for (const asiento of historial) {
      const li = document.createElement("li");
      const fechaTxt = asiento.actualizado_en ? fechaYHora(asiento.actualizado_en) : "";
      const hashCorto = asiento.huella ? String(asiento.huella).slice(0, 10) : "";
      li.textContent = `#${asiento.numero} · ${asiento.estado}` +
        (fechaTxt ? ` · ${fechaTxt}` : "") +
        (asiento.nota ? ` — ${asiento.nota}` : "") +
        (hashCorto ? ` [${hashCorto}]` : "");
      ulHist.append(li);
    }
    detHist.append(sumHist, ulHist);
    item.append(detHist);
  }

  return item;
}
