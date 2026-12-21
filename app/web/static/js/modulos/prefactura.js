/* Módulo prefactura.js — Validación de prefacturas PDF en Paso 6 (Trámite de pago). */

import { elemento, estado, mostrarAviso } from "./estado.js";
import { escaparHtml } from "./pago_formatos.js";

const ETIQUETA_VEREDICTO = {
  conforme: "Conforme",
  con_observaciones: "Con observaciones",
  no_conforme: "No conforme",
};

const ETIQUETA_ESTADO_ITEM = {
  conforme: "Conforme",
  precio_distinto: "Precio distinto",
  cantidad_excedida: "Cantidad excedida",
  excede_recibido: "Excede lo recibido",
  error_aritmetico: "Error aritmético",
  no_encontrado: "No encontrado",
  sin_verificar: "Sin verificar",
};

let validacionActivaId = "";
let edicionAbierta = false;
let datosEdicion = null;

function formatearMoneda(valor) {
  if (valor === null || valor === undefined || valor === "") return "—";
  const num = Number(valor);
  if (!Number.isFinite(num)) return "—";
  return num.toLocaleString("es-CO", {
    style: "currency",
    currency: "COP",
    maximumFractionDigits: 0,
  });
}

function obtenerValidacionActiva(lista) {
  if (!Array.isArray(lista) || !lista.length) return null;
  return lista.find((v) => v.identificador === validacionActivaId) || lista[0];
}

function renderizarFormularioEdicion(validacion) {
  if (!edicionAbierta) return "";
  const d = datosEdicion || validacion.datos || {};
  const items = Array.isArray(d.items) ? d.items : [];
  const filas = items
    .map(
      (it, idx) => `
      <tr class="pago-fila-dinamica">
        <td><input type="number" data-pf-item-idx="${idx}" data-pf-item-campo="numero" value="${escaparHtml(it.numero ?? idx + 1)}" aria-label="Número de ítem ${idx + 1}"></td>
        <td><input type="text" data-pf-item-idx="${idx}" data-pf-item-campo="descripcion" value="${escaparHtml(it.descripcion || "")}" aria-label="Descripción de ítem ${idx + 1}"></td>
        <td><input type="text" data-pf-item-idx="${idx}" data-pf-item-campo="unidad" value="${escaparHtml(it.unidad || "")}" aria-label="Unidad de ítem ${idx + 1}"></td>
        <td><input type="number" step="any" data-pf-item-idx="${idx}" data-pf-item-campo="cantidad" value="${escaparHtml(it.cantidad ?? "")}" aria-label="Cantidad de ítem ${idx + 1}"></td>
        <td><input type="number" step="any" data-pf-item-idx="${idx}" data-pf-item-campo="precio_unitario" value="${escaparHtml(it.precio_unitario ?? "")}" aria-label="Precio unitario de ítem ${idx + 1}"></td>
        <td><input type="number" step="any" data-pf-item-idx="${idx}" data-pf-item-campo="total_linea" value="${escaparHtml(it.total_linea ?? "")}" aria-label="Total de línea de ítem ${idx + 1}"></td>
        <td><button type="button" class="boton boton--compacto" data-pf-eliminar-item="${idx}">Quitar</button></td>
      </tr>`
    )
    .join("");

  return `
    <div class="prefactura-edicion">
      <h4>Revisar o corregir la lectura del PDF</h4>
      <p class="prosa">Ajusta los datos que el lector no pudo confirmar y pulsa «Guardar y revalidar» para volver a ejecutar las comprobaciones contra el contrato.</p>
      <div class="pago-meta-grid">
        <label class="campo">
          <span>Número de prefactura</span>
          <input type="text" data-pf-campo="numero_prefactura" value="${escaparHtml(d.numero_prefactura || "")}">
        </label>
        <label class="campo">
          <span>Fecha</span>
          <input type="date" data-pf-campo="fecha" value="${escaparHtml(d.fecha || "")}">
        </label>
        <label class="campo">
          <span>NIT emisor</span>
          <input type="text" data-pf-campo="nit_emisor" value="${escaparHtml(d.nit_emisor || "")}">
        </label>
        <label class="campo">
          <span>NIT adquirente (SENA)</span>
          <input type="text" data-pf-campo="nit_adquirente" value="${escaparHtml(d.nit_adquirente || "")}">
        </label>
        <label class="campo">
          <span>Referencia del contrato</span>
          <input type="text" data-pf-campo="referencia_contrato" value="${escaparHtml(d.referencia_contrato || "")}">
        </label>
        <label class="campo">
          <span>Subtotal</span>
          <input type="number" step="any" data-pf-campo="subtotal" value="${escaparHtml(d.subtotal ?? "")}">
        </label>
        <label class="campo">
          <span>IVA</span>
          <input type="number" step="any" data-pf-campo="iva" value="${escaparHtml(d.iva ?? "")}">
        </label>
        <label class="campo">
          <span>Total a pagar</span>
          <input type="number" step="any" data-pf-campo="total" value="${escaparHtml(d.total ?? "")}">
        </label>
      </div>
      <div class="tabla-envoltorio">
        <table class="tabla-datos">
          <thead>
            <tr>
              <th>Ítem</th>
              <th>Descripción</th>
              <th>Unidad</th>
              <th>Cantidad</th>
              <th>Precio unitario</th>
              <th>Total línea</th>
              <th>Acción</th>
            </tr>
          </thead>
          <tbody>${filas || `<tr><td colspan="7">Sin ítems cargados. Usa «Agregar ítem».</td></tr>`}</tbody>
        </table>
      </div>
      <div class="acciones">
        <button type="button" class="boton boton--compacto" data-pf-accion="agregar-item">+ Agregar ítem</button>
        <button type="button" class="boton boton--principal boton--compacto" data-pf-accion="revalidar">Guardar y revalidar</button>
        <button type="button" class="boton boton--compacto" data-pf-accion="cancelar-edicion">Cancelar</button>
      </div>
    </div>`;
}

function renderizarDetalleValidacion(validacion, clave) {
  if (!validacion) {
    return `<p class="prosa">Aún no hay prefacturas validadas para este contrato. Adjunta un archivo PDF para compararlo con los ítems, precios y saldo vigente.</p>`;
  }
  const etiquetaVeredicto = ETIQUETA_VEREDICTO[validacion.veredicto] || validacion.veredicto;
  const hallazgos = validacion.hallazgos || [];
  const comparaciones = validacion.comparaciones || [];
  const listaHallazgos = hallazgos.length
    ? `<ul class="prefactura-hallazgos">
        ${hallazgos
          .map(
            (h) => `
          <li class="prefactura-hallazgo prefactura-hallazgo--${escaparHtml(h.severidad)}">
            <strong>${escaparHtml(h.titulo)}</strong>
            ${h.certeza === "sin_verificar" ? `<span class="prefactura-chip">Sin verificar</span>` : ""}
            <p class="prosa">${escaparHtml(h.detalle)}</p>
          </li>`
          )
          .join("")}
      </ul>`
    : `<p class="prosa prefactura-ok">No se encontraron novedades: los datos, precios y cantidades coinciden con el contrato vigente.</p>`;

  const filasComp = comparaciones.length
    ? comparaciones
        .map(
          (c) => `
        <tr class="prefactura-fila prefactura-fila--${escaparHtml(c.estado)}">
          <td>${escaparHtml(c.numero_prefactura)}</td>
          <td>${escaparHtml(c.descripcion_prefactura)}</td>
          <td>${c.numero_contrato !== null && c.numero_contrato !== undefined ? escaparHtml(c.numero_contrato) : "—"}</td>
          <td><span class="prefactura-estado prefactura-estado--${escaparHtml(c.estado)}">${escaparHtml(ETIQUETA_ESTADO_ITEM[c.estado] || c.estado)}</span></td>
          <td>${escaparHtml(c.cantidad_prefactura ?? "—")}</td>
          <td>${escaparHtml(c.cantidad_contrato ?? "—")}</td>
          <td>${escaparHtml(c.cantidad_recibida ?? "—")}</td>
          <td>${formatearMoneda(c.precio_prefactura)}</td>
          <td>${formatearMoneda(c.precio_contrato)}</td>
          <td>${formatearMoneda(c.total_prefactura)}</td>
          <td>${formatearMoneda(c.total_calculado)}</td>
          <td>${escaparHtml(c.detalle || "")}</td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="12">No hay ítems para comparar.</td></tr>`;

  return `
    <div class="prefactura-resumen">
      <div class="prefactura-resumen__cabecera">
        <span class="prefactura-veredicto prefactura-veredicto--${escaparHtml(validacion.veredicto)}">${escaparHtml(etiquetaVeredicto)}</span>
        <span class="prefactura-meta">Prefactura: <strong>${escaparHtml((validacion.datos && (validacion.datos.numero_prefactura || validacion.datos.archivo)) || "Sin número")}</strong></span>
        <span class="prefactura-meta">Total prefactura: <strong>${formatearMoneda(validacion.total_prefactura)}</strong></span>
        <span class="prefactura-meta">Total ítems: <strong>${formatearMoneda(validacion.total_calculado_items)}</strong></span>
        <span class="prefactura-meta">Saldo disponible: <strong>${formatearMoneda(validacion.saldo_disponible)}</strong></span>
      </div>
      <div class="acciones">
        <button type="button" class="boton boton--compacto" data-pf-accion="editar">Revisar / corregir lectura</button>
        <button type="button" class="boton boton--compacto" data-pf-accion="copiar-observaciones">Copiar observaciones para contratista</button>
        <a class="boton boton--compacto" href="/api/analisis/${encodeURIComponent(clave)}/prefacturas/${encodeURIComponent(validacion.identificador)}/comparativo.xlsx">Descargar comparativo (.xlsx)</a>
        <button type="button" class="boton boton--compacto" data-pf-accion="eliminar" data-pf-id="${escaparHtml(validacion.identificador)}">Eliminar</button>
      </div>
      ${listaHallazgos}
      ${renderizarFormularioEdicion(validacion)}
      <div class="tabla-envoltorio">
        <table class="tabla-datos prefactura-tabla">
          <thead>
            <tr>
              <th>Ítem</th>
              <th>Descripción prefactura</th>
              <th>Ítem contrato</th>
              <th>Estado</th>
              <th>Cant. pref.</th>
              <th>Cant. contrato</th>
              <th>Cant. recibida</th>
              <th>Precio unit. pref.</th>
              <th>Precio unit. contrato</th>
              <th>Total pref.</th>
              <th>Total calc.</th>
              <th>Detalle</th>
            </tr>
          </thead>
          <tbody>${filasComp}</tbody>
        </table>
      </div>
      <textarea id="prefactura-observaciones-texto" hidden>${escaparHtml(validacion.observaciones_contratista || "")}</textarea>
    </div>`;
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
      ${renderizarDetalleValidacion(activa, clave)}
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
        campo === "numero"
          ? Number(target.value)
          : target.value === ""
            ? null
            : target.value;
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
