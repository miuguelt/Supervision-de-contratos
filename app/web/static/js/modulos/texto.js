/*
  Composición de texto compartida — Regla 7.4 de ancho, composición y legibilidad.

  Un encabezado es una etiqueta corta; la descripción extensa es prosa y vive en un
  párrafo con la clase «prosa», que es la que recibe justificación, separación
  silábica y el interlineado del sistema. Este módulo separa ambas piezas a partir
  de la descripción única que entregan los datos del contrato.
*/

"use strict";

/** Longitud máxima recomendada para un encabezado, en caracteres. */
export const LIMITE_TITULO = 70;

/** Longitud desde la cual la descripción se pliega tras «Ver más». */
export const UMBRAL_PLEGADO = 280;

/**
 * Normaliza los espacios y separa las frases que quedaron pegadas tras un punto.
 *
 * Solo se separa cuando el signo va entre una letra minúscula y una mayúscula, que es
 * el caso de dos frases pegadas. Así quedan intactos los decimales («1,5 kg»), los
 * separadores de miles («1.000») y las siglas con puntos («S.A.S.»).
 *
 * @param {string} texto Texto crudo proveniente del contrato.
 * @returns {string} Texto con espaciado uniforme.
 */
export function normalizarTexto(texto) {
  return String(texto ?? "")
    .replace(/\s+/g, " ")
    .replace(/([a-záéíóúñü])([.;:])(?=[A-ZÁÉÍÓÚÑÜ])/g, "$1$2 ")
    .trim();
}

/**
 * Divide una descripción larga en un título breve y el detalle restante.
 *
 * El título toma la primera frase cuando es suficientemente corta; si no, recorta
 * en el último límite de palabra antes de {@link LIMITE_TITULO} y añade puntos
 * suspensivos. El detalle conserva el texto completo original, de modo que nunca
 * se pierde información aunque el título esté recortado.
 *
 * @param {string} texto Descripción completa del elemento.
 * @returns {{titulo: string, detalle: string}} Título breve y detalle en prosa.
 */
export function dividirDescripcion(texto) {
  const limpio = normalizarTexto(texto);
  if (!limpio) return { titulo: "", detalle: "" };

  if (limpio.length <= LIMITE_TITULO) {
    return { titulo: limpio, detalle: "" };
  }

  const fin = limpio.search(/[.!?](?=\s)/);
  if (fin > 0 && fin + 1 <= LIMITE_TITULO + 25) {
    const titulo = limpio.slice(0, fin + 1).trim();
    const detalle = limpio.slice(fin + 1).trim();
    return detalle ? { titulo, detalle } : { titulo, detalle: "" };
  }

  const recorte = limpio.slice(0, LIMITE_TITULO);
  const corte = recorte.lastIndexOf(" ");
  const titulo = (corte > 20 ? recorte.slice(0, corte) : recorte).trim();
  return { titulo: `${titulo}…`, detalle: limpio };
}

/**
 * Construye el encabezado y el párrafo de descripción de un elemento del contrato.
 *
 * El párrafo solo se crea cuando hay detalle que mostrar. Cuando el detalle es
 * extenso se pliega con un botón accesible, para que la tarjeta siga siendo
 * legible en pantallas pequeñas.
 *
 * @param {{numero: (number|string), descripcion: string}} elem Elemento del contrato.
 * @param {{nivel?: string, claseDescripcion?: string}} [opciones] Ajustes de salida.
 * @returns {{encabezado: HTMLElement, descripcion: (HTMLElement|null)}} Nodos listos para insertar.
 */
export function construirTituloYDescripcion(elem, opciones = {}) {
  const nivel = opciones.nivel || "h3";
  const claseDescripcion = opciones.claseDescripcion || "entrega-tarjeta__descripcion";
  const completo = normalizarTexto(elem?.descripcion);
  const { titulo, detalle } = dividirDescripcion(completo);

  const encabezado = document.createElement(nivel);
  encabezado.textContent = `${elem?.numero ?? ""}. ${titulo}`.trim();
  if (detalle) encabezado.title = completo;

  if (!detalle) return { encabezado, descripcion: null };

  const envoltura = document.createElement("div");
  envoltura.className = "elemento-descripcion";

  const parrafo = document.createElement("p");
  parrafo.className = `prosa ${claseDescripcion}`.trim();
  parrafo.textContent = detalle;
  envoltura.append(parrafo);

  if (detalle.length > UMBRAL_PLEGADO) {
    parrafo.classList.add("elemento-descripcion__texto--plegado");
    const alternar = document.createElement("button");
    alternar.type = "button";
    alternar.className = "elemento-descripcion__alternar";
    alternar.textContent = "Ver más";
    alternar.setAttribute("aria-expanded", "false");
    alternar.addEventListener("click", () => {
      const plegado = parrafo.classList.toggle("elemento-descripcion__texto--plegado");
      alternar.textContent = plegado ? "Ver más" : "Ver menos";
      alternar.setAttribute("aria-expanded", String(!plegado));
    });
    envoltura.append(alternar);
  }

  return { encabezado, descripcion: envoltura };
}
