/* Módulo prefactura_vista.js — Plantillas HTML de la sección Validar prefactura (PDF). */

import { escaparHtml } from "./pago_formatos.js";

export const ETIQUETA_VEREDICTO = {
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

export function formatearMoneda(valor) {
  if (valor === null || valor === undefined || valor === "") return "—";
  const num = Number(valor);
  if (!Number.isFinite(num)) return "—";
  return num.toLocaleString("es-CO", {
    style: "currency",
    currency: "COP",
    maximumFractionDigits: 0,
  });
}

export function renderizarFormularioEdicion(validacion, edicionAbierta, datosEdicion) {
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

export function renderizarDetalleValidacion(validacion, clave, edicionAbierta, datosEdicion) {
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
        <button type="button" class="boton boton--principal boton--compacto" data-pf-accion="aplicar-a-pago" data-pf-id="${escaparHtml(validacion.identificador)}">Usar esta prefactura en el pago</button>
        <button type="button" class="boton boton--compacto" data-pf-accion="editar">Revisar / corregir lectura</button>
        <button type="button" class="boton boton--compacto" data-pf-accion="copiar-observaciones">Copiar observaciones</button>
        <a class="boton boton--compacto" href="/api/analisis/${encodeURIComponent(clave)}/prefacturas/${encodeURIComponent(validacion.identificador)}/comparativo.xlsx">Descargar comparativo (.xlsx)</a>
        <button type="button" class="boton boton--compacto" data-pf-accion="eliminar" data-pf-id="${escaparHtml(validacion.identificador)}">Eliminar</button>
      </div>
      ${listaHallazgos}
      ${renderizarFormularioEdicion(validacion, edicionAbierta, datosEdicion)}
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
