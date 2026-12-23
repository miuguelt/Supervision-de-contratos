/* Panel «Completa lo que falta» del Paso 6: cada dato una sola vez, con los formatos que llena. */

import { escaparHtml, OPCIONES_CLASIFICACION } from "./pago_formatos.js";

const ESTADOS = {
  falta: { texto: "Falta", clase: "critico" },
  por_confirmar: { texto: "Por confirmar", clase: "alerta" },
  revisar: { texto: "Revisar", clase: "alerta" },
};

const FORMATO_DE_GRUPO = {
  acta_recibo: "gil-f-010",
  relacion_almacen: "grf-f-087",
  comunicacion_obligacion: "grf-f-089",
};

function opcionesDe(clave, catalogos) {
  if (clave === "clasificacion") return OPCIONES_CLASIFICACION;
  const listas = {
    tipo_cuenta: ["ahorros", "corriente"],
    tipo_adquisicion: catalogos.tipos_adquisicion || [],
    tipo_entrega: catalogos.tipos_entrega || [],
  };
  return [{ value: "", label: "Elige una opción" }].concat(
    (listas[clave] || []).map((valor) => ({ value: valor, label: valor }))
  );
}

export function leerDestino(tramite, destino) {
  const [grupo, campo] = destino.split(".");
  return tramite[grupo] ? tramite[grupo][campo] : undefined;
}

function valorActual(tramite, dato) {
  const valores = dato.destinos.map((destino) => leerDestino(tramite, destino));
  return valores.find((v) => v !== null && v !== undefined && v !== "" && v !== "no_marcada") ?? "";
}

function renderizarControl(dato, tramite, catalogos, id) {
  const valor = valorActual(tramite, dato);
  const attrs = `id="${id}" data-dato="${escaparHtml(dato.clave)}" data-dato-destinos="${escaparHtml(dato.destinos.join(" "))}" aria-describedby="${id}-ayuda"`;
  if (dato.tipo === "opcion") {
    const elegido = valor || (dato.clave === "clasificacion" ? "no_marcada" : "");
    const opciones = opcionesDe(dato.clave, catalogos)
      .map((o) => `<option value="${escaparHtml(o.value)}" ${o.value === elegido ? "selected" : ""}>${escaparHtml(o.label)}</option>`)
      .join("");
    return `<select ${attrs}>${opciones}</select>`;
  }
  if (dato.tipo === "parrafo") return `<textarea rows="2" ${attrs}>${escaparHtml(valor)}</textarea>`;
  const tipos = {
    fecha: 'type="date"',
    moneda: 'type="number" step="any" min="0" inputmode="decimal"',
    entero: 'type="number" step="1" min="0" inputmode="numeric"',
  };
  const tipo = dato.clave === "supervisor_correo" ? 'type="email"' : tipos[dato.tipo] || 'type="text"';
  return `<input ${tipo} ${attrs} value="${escaparHtml(valor)}">`;
}

function renderizarDato(dato, indice, tramite, catalogos) {
  const id = `pago-dato-${indice}`;
  const estado = ESTADOS[dato.estado];
  const editable = dato.estado !== "revisar" && !["notas", "filas_rp"].includes(dato.tipo);
  const titulo = editable
    ? `<label class="pago-dato__etiqueta" for="${id}">${escaparHtml(dato.etiqueta)}</label>`
    : `<strong class="pago-dato__etiqueta">${escaparHtml(dato.etiqueta)}</strong>`;
  let acciones = "";
  if (dato.sugerencias.length) {
    const sugerido = dato.clave === "pago_sin_adicion" && Number.isFinite(Number(dato.sugerencias[0][1]))
      ? new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP", maximumFractionDigits: 0 }).format(Number(dato.sugerencias[0][1]))
      : dato.sugerencias[0][1];
    acciones = `<button type="button" class="boton boton--compacto" data-dato-sugerencia="${escaparHtml(dato.clave)}">Usar ${escaparHtml(sugerido)}</button>`;
  } else if (!editable) {
    const codigo = FORMATO_DE_GRUPO[dato.destinos[0].split(".")[0]];
    acciones = `<button type="button" class="boton boton--compacto" data-dato-ir="${codigo}">Abrir ${codigo.toUpperCase()}</button>`;
  } else if (dato.estado === "por_confirmar" || (dato.clave !== "clasificacion" && valorActual(tramite, dato) !== "")) {
    acciones = `<button type="button" class="boton boton--compacto" data-dato-confirmar="${id}" aria-label="Confirmar ${escaparHtml(dato.etiqueta)}">Confirmar</button>`;
  }
  const ayuda = [dato.mensaje, dato.donde].filter(Boolean).map(escaparHtml).join(" ");
  const formatos = dato.formatos.map((f) => `<span class="pago-dato__formato">${escaparHtml(f)}</span>`).join("");
  return `
    <li class="pago-dato pago-dato--${dato.estado}">
      <div class="pago-dato__cabeza">
        ${titulo}
        <span class="pago-estado-badge pago-estado-badge--${estado.clase}">${estado.texto}</span>
      </div>
      ${editable ? `<div class="campo pago-dato__control">${renderizarControl(dato, tramite, catalogos, id)}</div>` : ""}
      <p class="prosa prosa--izquierda pago-dato__ayuda" id="${id}-ayuda">${ayuda}</p>
      <div class="pago-dato__pie"><span class="pago-dato__formatos">${formatos}</span>${acciones}</div>
    </li>`;
}

export function renderizarPanelFaltantes(resumen, catalogos) {
  const { faltantes, datos_listos: listos, datos_totales: totales } = resumen.completitud;
  const completo = !faltantes.length;
  const datos = faltantes.map((d, i) => renderizarDato(d, i, resumen.tramite, catalogos)).join("");
  return `
    <section class="tarjeta pago-faltantes region-prosa" id="pago-faltantes" aria-labelledby="pago-faltantes-titulo">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3 id="pago-faltantes-titulo" tabindex="-1">${completo ? "Los formatos están completos" : "Completa lo que falta"}</h3>
          <span class="tarjeta__insignia">${listos} de ${totales} datos listos</span>
        </div>
      </div>
      <progress class="pago-faltantes__avance" max="${totales}" value="${listos}" aria-label="Datos listos">${listos} de ${totales}</progress>
      <p class="prosa">${
        completo
          ? "Descárgalos, revísalos y fírmalos."
          : "Escribe cada dato una sola vez: llega a todos los formatos que lo usan."
      }</p>
      ${completo ? "" : `<ul class="pago-faltantes__lista">${datos}</ul>`}
      <div class="acciones">
        ${completo ? "" : '<button type="button" class="boton boton--principal" data-accion-pago="guardar">Guardar datos</button>'}
        ${completo ? "" : '<button type="button" class="boton" data-accion-pago="completar">Buscar de nuevo en el expediente</button>'}
        <button type="button" class="boton ${completo ? "boton--principal" : ""}" data-accion-pago="descargar-todos">Descargar todos los formatos (.zip)</button>
      </div>
    </section>`;
}

/** Señala en los formularios los campos que el panel tiene pendientes. */
export function marcarCamposPendientes(contenedor, faltantes) {
  for (const dato of faltantes) {
    for (const destino of dato.destinos) {
      const [grupo, campo] = destino.split(".");
      for (const control of contenedor.querySelectorAll(`[data-formato="${grupo}"][data-campo="${campo}"]`)) {
        const etiqueta = control.closest("label");
        if (!etiqueta || etiqueta.querySelector(".campo__estado")) continue;
        etiqueta.classList.add(`campo--${dato.estado === "falta" ? "falta" : "por-confirmar"}`);
        const marca = document.createElement("small");
        marca.className = "campo__estado";
        marca.textContent = ESTADOS[dato.estado].texto;
        etiqueta.append(marca);
      }
    }
  }
}

/** Nota nueva con el valor que falta por cubrir y el código de la clase de bien pendiente. */
export function proponerNota(tramite, regionalCentro) {
  const { acta_recibo: acta, relacion_almacen: relacion, comunicacion_obligacion: com } = tramite;
  const notas = relacion.notas;
  const cubierto = notas.reduce((suma, nota) => suma + (Number(nota.valor) || 0), 0);
  const porCubrir = Math.max(0, (Number(com.valor_antes_iva) || 0) - cubierto);
  const consumoCubierto = !Number(acta.cantidad_consumo) || notas.some((n) => Number(n.codigo_movimiento) === 102);
  const esDevolutivo = Number(acta.cantidad_devolutivos) > 0 && consumoCubierto;
  return {
    item: notas.length + 1,
    regional_centro: regionalCentro,
    codigo_movimiento: esDevolutivo ? 202 : 102,
    numero_nota: "",
    fecha: null,
    valor: String(porCubrir),
  };
}
