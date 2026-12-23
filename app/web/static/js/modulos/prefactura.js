/* Módulo prefactura.js — Estado y acciones de validación de prefacturas PDF en Paso 6. */

import { elemento, estado, mostrarAviso } from "./estado.js";
import { escaparHtml } from "./pago_formatos.js";
import { ETIQUETA_VEREDICTO, renderizarDetalleValidacion } from "./prefactura_vista.js";

let validacionActivaId = "";
let edicionAbierta = false;
let datosEdicion = null;

function obtenerValidacionActiva(lista) {
  if (!Array.isArray(lista) || !lista.length) return null;
  return lista.find((v) => v.identificador === validacionActivaId) || lista[0];
}

export function renderizarSeccionPrefactura(datosPagos, clave) {
  const validaciones = (datosPagos && datosPagos.validaciones_prefactura) || [];
  const tramites = (datosPagos && datosPagos.tramites) || [];
  const recibidas = (datosPagos && datosPagos.recibidas_entrega) || [];
  const activa = obtenerValidacionActiva(validaciones);
  if (activa && validacionActivaId !== activa.identificador) {
    validacionActivaId = activa.identificador;
    edicionAbierta = false;
    datosEdicion = null;
  }

  const opcionesPago = tramites
    .map(
      (t) =>
        `<option value="${escaparHtml(t.tramite.identificador)}">Pago ${t.tramite.numero_pago} (${escaparHtml(t.tramite.mes_cobro)} ${t.tramite.anio_cobro})</option>`
    )
    .join("");
  const opcionesRecibida = recibidas
    .map(
      (r) =>
        `<option value="${escaparHtml(r.identificador)}">Recibida ${r.numero}${r.numero_remision ? " · Rem. " + escaparHtml(r.numero_remision) : ""}</option>`
    )
    .join("");

  const historialHtml = validaciones.length
    ? `<div class="prefactura-historial" role="tablist" aria-label="Historial de prefacturas validadas">
        ${validaciones
          .map(
            (v) => `
          <button type="button" class="pago-pestana ${activa && v.identificador === activa.identificador ? "pago-pestana--activa" : ""}" data-pf-seleccionar="${escaparHtml(v.identificador)}">
            ${escaparHtml((v.datos && (v.datos.numero_prefactura || v.datos.archivo)) || v.identificador)} · ${escaparHtml(ETIQUETA_VEREDICTO[v.veredicto] || v.veredicto)}
          </button>`
          )
          .join("")}
      </div>`
    : "";

  return `
    <section class="tarjeta prefactura-tarjeta" id="seccion-prefactura" aria-labelledby="titulo-prefactura">
      <div class="tarjeta__cabeza">
        <h2 id="titulo-prefactura">Validar prefactura (PDF)</h2>
      </div>
      <p class="prosa">
        Carga la prefactura del contratista en PDF para contrastar las partes, la referencia del
        contrato, cada ítem (cantidad y precio unitario), la aritmética, el saldo financiero
        disponible y, de forma opcional, las cantidades recibidas en el Paso 5.
      </p>
      <div class="prefactura-carga">
        <label class="campo">
          <span>Archivo PDF de la prefactura</span>
          <input type="file" id="prefactura-archivo-pdf" accept=".pdf">
        </label>
        <label class="campo">
          <span>Vincular a trámite de pago (opcional)</span>
          <select id="prefactura-select-pago">
            <option value="">Sin vincular</option>
            ${opcionesPago}
          </select>
        </label>
        <label class="campo">
          <span>Cruzar contra recibida Paso 5 (opcional)</span>
          <select id="prefactura-select-recibida">
            <option value="">Sin cruzar con entrega</option>
            ${opcionesRecibida}
          </select>
        </label>
        <button type="button" class="boton boton--principal" data-pf-accion="validar">Validar prefactura</button>
      </div>
      ${historialHtml}
      ${renderizarDetalleValidacion(activa, clave, edicionAbierta, datosEdicion)}
    </section>`;
}

export async function manejarAccionPrefactura(ev, { obtenerClave, datosPagos, actualizarLista, repintar }) {
  const target = ev.target;
  const clave = obtenerClave();
  if (!clave) return false;

  if (target.dataset && target.dataset.pfCampo && datosEdicion) {
    datosEdicion[target.dataset.pfCampo] = target.value === "" ? null : target.value;
    return true;
  }
  if (target.dataset && target.dataset.pfItemIdx !== undefined && datosEdicion) {
    const idx = Number(target.dataset.pfItemIdx);
    const campo = target.dataset.pfItemCampo;
    if (datosEdicion.items && datosEdicion.items[idx]) {
      datosEdicion.items[idx][campo] =
        campo === "numero" ? Number(target.value) : target.value === "" ? null : target.value;
      datosEdicion.items[idx].sin_verificar = false;
    }
    return true;
  }

  const btn = target.closest("button");
  if (!btn) return false;

  if (btn.dataset.pfSeleccionar) {
    validacionActivaId = btn.dataset.pfSeleccionar;
    edicionAbierta = false;
    datosEdicion = null;
    repintar();
    return true;
  }
  if (btn.dataset.pfEliminarItem !== undefined && datosEdicion) {
    datosEdicion.items.splice(Number(btn.dataset.pfEliminarItem), 1);
    repintar();
    return true;
  }

  const accion = btn.dataset.pfAccion;
  if (!accion) return false;

  if (accion === "validar") {
    const input = elemento("prefactura-archivo-pdf");
    if (!input || !input.files || !input.files.length) {
      mostrarAviso("aviso-pago", "Selecciona primero el archivo PDF de la prefactura.");
      return true;
    }
    const fd = new FormData();
    fd.append("archivo", input.files[0]);
    const selPago = elemento("prefactura-select-pago");
    const selRecibida = elemento("prefactura-select-recibida");
    if (selPago) fd.append("pago_id", selPago.value || "");
    if (selRecibida) fd.append("recibida_id", selRecibida.value || "");
    btn.disabled = true;
    mostrarAviso("aviso-pago", "Leyendo y validando la prefactura…");
    try {
      const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/prefacturas/validar`, {
        method: "POST",
        body: fd,
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      actualizarLista(data.validaciones_prefactura || []);
      validacionActivaId = data.validacion ? data.validacion.identificador : "";
      edicionAbierta = false;
      datosEdicion = null;
      repintar();
      mostrarAviso("aviso-pago", "Prefactura validada frente al contrato.");
    } catch (error) {
      mostrarAviso("aviso-pago", `No se pudo validar la prefactura: ${error.message}`, true);
    } finally {
      btn.disabled = false;
    }
    return true;
  }

  const lista = (datosPagos && datosPagos.validaciones_prefactura) || [];
  const activa = obtenerValidacionActiva(lista);

  if (accion === "editar" && activa) {
    edicionAbierta = true;
    datosEdicion = JSON.parse(JSON.stringify(activa.datos || { items: [] }));
    if (!Array.isArray(datosEdicion.items)) datosEdicion.items = [];
    repintar();
    return true;
  }
  if (accion === "cancelar-edicion") {
    edicionAbierta = false;
    datosEdicion = null;
    repintar();
    return true;
  }
  if (accion === "agregar-item" && datosEdicion) {
    datosEdicion.items.push({
      numero: datosEdicion.items.length + 1,
      descripcion: "",
      unidad: "UND",
      cantidad: "1",
      precio_unitario: "0",
      total_linea: "0",
      sin_verificar: false,
      nota_extraccion: "",
    });
    repintar();
    return true;
  }
  if (accion === "revalidar" && activa && datosEdicion) {
    const resp = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/prefacturas/${encodeURIComponent(activa.identificador)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          datos: datosEdicion,
          pago_id: activa.pago_id || "",
          recibida_id: activa.recibida_id || "",
        }),
      }
    );
    if (!resp.ok) {
      mostrarAviso("aviso-pago", "No se pudo revalidar la prefactura corregida.", true);
      return true;
    }
    const data = await resp.json();
    actualizarLista(data.validaciones_prefactura || []);
    edicionAbierta = false;
    datosEdicion = null;
    repintar();
    mostrarAviso("aviso-pago", "Prefactura revalidada con los datos corregidos.");
    return true;
  }
  if (accion === "eliminar" && btn.dataset.pfId) {
    const resp = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/prefacturas/${encodeURIComponent(btn.dataset.pfId)}`,
      { method: "DELETE" }
    );
    if (!resp.ok) {
      mostrarAviso("aviso-pago", "No se pudo eliminar la validación de prefactura.", true);
      return true;
    }
    const data = await resp.json();
    actualizarLista(data.validaciones_prefactura || []);
    validacionActivaId = "";
    edicionAbierta = false;
    datosEdicion = null;
    repintar();
    mostrarAviso("aviso-pago", "Validación eliminada del historial.");
    return true;
  }
  if (accion === "aplicar-a-pago" && btn.dataset.pfId) {
    btn.disabled = true;
    try {
      const resp = await fetch(
        `/api/analisis/${encodeURIComponent(clave)}/prefacturas/${encodeURIComponent(btn.dataset.pfId)}/aplicar-a-pago`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pago_id: (datosPagos && datosPagos.tramiteActivoId) || "" }),
        }
      );
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (typeof datosPagos?.onAplicarAPago === "function") {
        await datosPagos.onAplicarAPago(data);
      } else {
        actualizarLista(data.validaciones_prefactura || []);
        repintar();
      }
      mostrarAviso(
        "aviso-pago",
        "Datos de la prefactura cargados en el trámite de pago. Ahora continúa en el Paso 2 (SIIF Nación)."
      );
    } catch (error) {
      mostrarAviso("aviso-pago", `No se pudo pasar la prefactura al pago: ${error.message}`, true);
    } finally {
      btn.disabled = false;
    }
    return true;
  }
  if (accion === "copiar-observaciones") {
    const ta = elemento("prefactura-observaciones-texto");
    const textoObs = ta ? ta.value : "";
    if (!navigator.clipboard || !textoObs) {
      mostrarAviso("aviso-pago", "No hay observaciones disponibles para copiar.");
      return true;
    }
    navigator.clipboard.writeText(textoObs).then(
      () => mostrarAviso("aviso-pago", "Observaciones copiadas para remitir al contratista."),
      () => mostrarAviso("aviso-pago", "No se pudo copiar automáticamente al portapapeles.")
    );
    return true;
  }
  return false;
}

export function resetearEstadoPrefactura() {
  if (!estado.analisis && !estado.borradorId) {
    validacionActivaId = "";
    edicionAbierta = false;
    datosEdicion = null;
  }
}
