/* Módulo hallazgos.js — extraído de aplicacion.js sin dependencias externas. */

import { contarSeveridad } from "./analizar.js";
import { elemento, estado } from "./estado.js";
import { crearEnlaceOrigen, normalizarTextoSimple } from "./informe.js";

export function pintarHallazgos() {
  const lista = elemento("hallazgos");
  lista.innerHTML = "";
  const perspectiva = elemento("filtro-perspectiva").value;
  const severidad = elemento("filtro-severidad").value;
  const textoBusqueda = normalizarTextoSimple(
    estado.filtroHallazgosTexto || elemento("filtro-texto-hallazgos")?.value || ""
  );
  const certezaFiltro = estado.filtroHallazgosCerteza || "";

  const todos = estado.hallazgos || [];
  const conteos = contarSeveridad(todos);
  const totalSinVerificar = todos.filter((h) => h.certeza === "sin_verificar").length;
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
    const activa = !certezaFiltro && btn.dataset.rapidoSeveridad === severidad;
    btn.classList.toggle("pildora-filtro--activa", activa);
    btn.setAttribute("aria-pressed", String(activa));
  }
  const btnSinVerificar = elemento("boton-filtro-sin-verificar");
  if (btnSinVerificar) {
    const activa = certezaFiltro === "sin_verificar";
    btnSinVerificar.classList.toggle("pildora-filtro--activa", activa);
    btnSinVerificar.setAttribute("aria-pressed", String(activa));
  }

  const visibles = todos.filter((hallazgo) => {
    if (perspectiva && hallazgo.perspectiva !== perspectiva) return false;
    if (severidad && hallazgo.severidad !== severidad) return false;
    if (certezaFiltro && hallazgo.certeza !== certezaFiltro) return false;
    if (textoBusqueda) {
      const evidenciasTxt = (hallazgo.evidencias || [])
        .map((ev) => `${(ev.origen && ev.origen.documento) || ""} ${ev.texto || ""}`)
        .join(" ");
      const acumulado = normalizarTextoSimple(
        `${hallazgo.regla} ${hallazgo.titulo} ${hallazgo.perspectiva} ${hallazgo.descripcion || ""} ${hallazgo.recomendacion || ""} ${hallazgo.fundamento || ""} ${evidenciasTxt}`
      );
      if (!acumulado.includes(textoBusqueda)) return false;
    }
    return true;
  });

  const resumenFiltro = elemento("resumen-filtro-hallazgos");
  if (resumenFiltro) {
    resumenFiltro.textContent = todos.length
      ? `Mostrando ${visibles.length} de ${todos.length} hallazgos`
      : "Sin hallazgos";
  }

  if (!visibles.length) {
    const vacio = document.createElement("li");
    vacio.className = "hallazgo";
    vacio.textContent = "Ningún hallazgo con esos filtros.";
    lista.append(vacio);
    return;
  }

  for (const hallazgo of visibles) {
    lista.append(crearHallazgo(hallazgo));
  }
}

export function crearHallazgo(hallazgo) {
  const item = document.createElement("li");
  item.className = `hallazgo hallazgo--${hallazgo.severidad}`;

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

  cabeza.append(regla, titulo, etiqueta);

  const descripcion = document.createElement("p");
  descripcion.className = "hallazgo__descripcion prosa";
  descripcion.textContent = hallazgo.descripcion;

  item.append(cabeza, descripcion);

  if (hallazgo.recomendacion) {
    const recomendacion = document.createElement("p");
    recomendacion.className = "hallazgo__recomendacion prosa";
    recomendacion.innerHTML = "";
    const fuerte = document.createElement("strong");
    fuerte.textContent = "Qué hacer: ";
    recomendacion.append(fuerte, document.createTextNode(hallazgo.recomendacion));
    item.append(recomendacion);
  }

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

  return item;
}
