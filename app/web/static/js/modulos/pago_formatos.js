/* Formularios de los formatos originales (GIL-F-010, GRF-F-087, GRF-F-089) y ensamblador PDF. */

export function escaparHtml(valor) {
  return String(valor ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function campoTexto(grupo, nombre, etiqueta, valor, opciones = {}) {
  const tipo = opciones.tipo || "text";
  const claseAncho = opciones.ancho ? "campo campo--ancho" : "campo";
  const attrs = opciones.attrs || "";
  if (tipo === "textarea") {
    return `
      <label class="${claseAncho}">
        <span>${escaparHtml(etiqueta)}</span>
        <textarea rows="2" data-formato="${grupo}" data-campo="${nombre}" ${attrs}>${escaparHtml(valor)}</textarea>
      </label>`;
  }
  return `
    <label class="${claseAncho}">
      <span>${escaparHtml(etiqueta)}</span>
      <input type="${tipo}" data-formato="${grupo}" data-campo="${nombre}" value="${escaparHtml(valor)}" ${attrs}>
    </label>`;
}

function campoSelect(grupo, nombre, etiqueta, valor, items) {
  const opts = items
    .map((item) => {
      const val = typeof item === "object" ? item.value : item;
      const lbl = typeof item === "object" ? item.label : item;
      const sel = String(val) === String(valor) ? "selected" : "";
      return `<option value="${escaparHtml(val)}" ${sel}>${escaparHtml(lbl)}</option>`;
    })
    .join("");
  return `
    <label class="campo">
      <span>${escaparHtml(etiqueta)}</span>
      <select data-formato="${grupo}" data-campo="${nombre}">${opts}</select>
    </label>`;
}

export const OPCIONES_CLASIFICACION = [
  { value: "no_marcada", label: "Sin marcar" },
  { value: "publica", label: "Pública" },
  { value: "publica_clasificada", label: "Pública clasificada" },
  { value: "publica_reservada", label: "Pública reservada" },
];

export function renderizarPendientes(lista, nombreFormato) {
  if (!lista || !lista.length) {
    return `<p class="prosa pago-estado-badge pago-estado-badge--ok">Todos los campos obligatorios de ${escaparHtml(nombreFormato)} están listos.</p>`;
  }
  const items = lista.map((p) => `<li>${escaparHtml(p)}</li>`).join("");
  return `
    <div class="pago-pendientes region-prosa">
      <strong>Pendientes antes de radicar ${escaparHtml(nombreFormato)} (${lista.length}):</strong>
      <ul>${items}</ul>
    </div>`;
}

export function renderizarFormularioGil010(acta, catalogos, pendientes, clave, pagoId, noAplica) {
  const urlDescarga = `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/formato/gil-f-010`;
  const avisoServicios = noAplica
    ? `<p class="prosa pago-estado-badge pago-estado-badge--alerta">Contrato de servicios: el ingreso a almacén aparece como no aplica, pero puedes generar el acta si la necesitas.</p>`
    : "";
  return `
    <div id="bloque-gil-f-010" class="region-prosa">
      ${avisoServicios}
      <div class="pago-form-grid">
        ${campoTexto("acta_recibo", "acta_numero", "Acta N°", acta.acta_numero)}
        ${campoTexto("acta_recibo", "fecha", "Fecha del acta", acta.fecha, { tipo: "date" })}
        ${campoTexto("acta_recibo", "ciudad_municipio", "Ciudad / municipio", acta.ciudad_municipio)}
        ${campoTexto("acta_recibo", "codigo_regional", "Cód. regional", acta.codigo_regional)}
        ${campoTexto("acta_recibo", "centro_costo", "Centro de costo", acta.centro_costo)}
        ${campoTexto("acta_recibo", "codigo_centro_costo", "Cód. centro de costo", acta.codigo_centro_costo)}
        ${campoSelect("acta_recibo", "tipo_adquisicion", "Tipo de adquisición", acta.tipo_adquisicion, catalogos.tipos_adquisicion || [])}
        ${campoSelect("acta_recibo", "tipo_entrega", "Tipo de entrega", acta.tipo_entrega, catalogos.tipos_entrega || [])}
        ${campoTexto("acta_recibo", "numero_acto_administrativo", "N° acto administrativo", acta.numero_acto_administrativo)}
        ${campoTexto("acta_recibo", "fecha_acto_administrativo", "Fecha acto administrativo", acta.fecha_acto_administrativo, { tipo: "date" })}
        ${campoTexto("acta_recibo", "rubro_presupuestal", "Rubro presupuestal", acta.rubro_presupuestal)}
        ${campoTexto("acta_recibo", "proveedor", "Proveedor contratista", acta.proveedor)}
        ${campoTexto("acta_recibo", "nit_cedula", "NIT / cédula", acta.nit_cedula)}
        ${campoTexto("acta_recibo", "valor_total", "Valor total ($)", acta.valor_total, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("acta_recibo", "fecha_vencimiento", "Fecha de vencimiento", acta.fecha_vencimiento, { tipo: "date" })}
        ${campoTexto("acta_recibo", "cantidad_devolutivos", "Cantidad bienes devolutivos", acta.cantidad_devolutivos, { tipo: "number", attrs: 'step="1"' })}
        ${campoTexto("acta_recibo", "cantidad_consumo", "Cantidad bienes de consumo", acta.cantidad_consumo, { tipo: "number", attrs: 'step="1"' })}
        ${campoSelect("acta_recibo", "clasificacion", "Clasificación de la información", acta.clasificacion, OPCIONES_CLASIFICACION)}
        ${campoTexto("acta_recibo", "objeto", "Objeto del contrato", acta.objeto, { tipo: "textarea", ancho: true })}
        ${campoTexto("acta_recibo", "observaciones_fichas", "Observaciones (programas y números de fichas)", acta.observaciones_fichas, { tipo: "textarea", ancho: true })}
        ${campoTexto("acta_recibo", "supervisor_nombre", "Nombre completo del supervisor", acta.supervisor_nombre)}
        ${campoTexto("acta_recibo", "supervisor_identificacion", "Identificación del supervisor", acta.supervisor_identificacion)}
        ${campoTexto("acta_recibo", "supervisor_correo", "Correo institucional del supervisor", acta.supervisor_correo, { tipo: "email" })}
        ${campoTexto("acta_recibo", "supervisor_cargo", "Cargo del supervisor", acta.supervisor_cargo)}
        ${campoTexto("acta_recibo", "supervisor_contacto", "N° de contacto del supervisor", acta.supervisor_contacto)}
      </div>
      ${renderizarPendientes(pendientes, "GIL-F-010")}
      <div class="acciones" style="margin-top:0.75rem;">
        <button type="button" class="boton boton--principal" data-accion-pago="guardar">Guardar cambios</button>
        <a class="boton" href="${urlDescarga}" data-descarga-formato="gil-f-010">Descargar GIL-F-010 (.xlsx original)</a>
      </div>
    </div>`;
}

export function renderizarFormularioGrf087(rel, catalogos, pendientes, clave, pagoId) {
  const urlDescarga = `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/formato/grf-f-087`;
  const movimientos = Object.entries(catalogos.tipos_movimiento || {}).map(([k, v]) => ({
    value: k,
    label: `${k} — ${v}`,
  }));
  const filasHtml = (rel.notas || [])
    .map(
      (n, idx) => `
      <tr class="pago-fila-dinamica">
        <td>${idx + 1}</td>
        <td><input type="text" data-nota-idx="${idx}" data-nota-campo="regional_centro" value="${escaparHtml(n.regional_centro)}"></td>
        <td><select data-nota-idx="${idx}" data-nota-campo="codigo_movimiento">${movimientos
          .map(
            (m) => `<option value="${escaparHtml(m.value)}" ${String(m.value) === String(n.codigo_movimiento) ? "selected" : ""}>${escaparHtml(m.label)}</option>`
          )
          .join("")}</select></td>
        <td><input type="text" data-nota-idx="${idx}" data-nota-campo="numero_nota" value="${escaparHtml(n.numero_nota)}" placeholder="Ej. 4512"></td>
        <td><input type="date" data-nota-idx="${idx}" data-nota-campo="fecha" value="${escaparHtml(n.fecha || "")}"></td>
        <td><input type="number" step="any" data-nota-idx="${idx}" data-nota-campo="valor" value="${escaparHtml(n.valor)}"></td>
        <td><button type="button" class="boton boton--compacto" data-eliminar-nota="${idx}" aria-label="Quitar nota ${idx + 1}">Quitar</button></td>
      </tr>`
    )
    .join("");

  return `
    <div id="bloque-grf-f-087" class="region-prosa">
      <div class="pago-form-grid">
        ${campoTexto("relacion_almacen", "fecha_diligenciamiento", "Fecha diligenciamiento", rel.fecha_diligenciamiento, { tipo: "date" })}
        ${campoTexto("relacion_almacen", "numero_contrato", "Contrato / orden de compra", rel.numero_contrato)}
        ${campoTexto("relacion_almacen", "fecha_suscripcion", "Fecha suscripción", rel.fecha_suscripcion, { tipo: "date" })}
        ${campoTexto("relacion_almacen", "regional_centro_ejecucion", "Regional / centro (clave PCI)", rel.regional_centro_ejecucion)}
        ${campoTexto("relacion_almacen", "contratista", "Contratista", rel.contratista)}
        ${campoTexto("relacion_almacen", "nit_cedula", "NIT o cédula", rel.nit_cedula)}
        ${campoTexto("relacion_almacen", "numero_factura", "No. factura", rel.numero_factura)}
        ${campoTexto("relacion_almacen", "fecha_factura", "Fecha factura", rel.fecha_factura, { tipo: "date" })}
        ${campoTexto("relacion_almacen", "ordenador_gasto", "Ordenador del gasto", rel.ordenador_gasto)}
        ${campoTexto("relacion_almacen", "cargo_ordenador", "Cargo ordenador", rel.cargo_ordenador)}
        ${campoTexto("relacion_almacen", "iva", "IVA ($)", rel.iva, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("relacion_almacen", "supervisor_nombre", "Supervisor", rel.supervisor_nombre)}
        ${campoTexto("relacion_almacen", "supervisor_cargo", "Cargo supervisor", rel.supervisor_cargo)}
        ${campoTexto("relacion_almacen", "supervisor_cedula", "Cédula supervisor", rel.supervisor_cedula)}
        ${campoTexto("relacion_almacen", "supervisor_correo", "Correo supervisor", rel.supervisor_correo, { tipo: "email" })}
        ${campoSelect("relacion_almacen", "clasificacion", "Clasificación de la información", rel.clasificacion, OPCIONES_CLASIFICACION)}
        ${campoTexto("relacion_almacen", "objeto", "Objeto contractual", rel.objeto, { tipo: "textarea", ancho: true })}
        ${campoTexto("relacion_almacen", "observaciones", "Observaciones", rel.observaciones, { tipo: "textarea", ancho: true })}
      </div>
      <div class="tabla-contenedor" style="margin-top:0.75rem;">
        <table class="tabla">
          <caption>Notas de entrada de almacén (las fórmulas PCI y totales se conservan en el Excel original)</caption>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Regional / centro</th>
              <th scope="col">Tipo movimiento</th>
              <th scope="col">No. nota</th>
              <th scope="col">Fecha</th>
              <th scope="col">Valor ($)</th>
              <th scope="col">Acción</th>
            </tr>
          </thead>
          <tbody>
            ${filasHtml || '<tr><td colspan="7">Aún no hay notas de entrada registradas.</td></tr>'}
          </tbody>
        </table>
      </div>
      <div class="acciones" style="margin-top:0.65rem;">
        <button type="button" class="boton boton--compacto" data-accion-pago="agregar-nota">+ Agregar nota de entrada</button>
        <button type="button" class="boton boton--principal" data-accion-pago="guardar">Guardar cambios</button>
        <a class="boton" href="${urlDescarga}" data-descarga-formato="grf-f-087">Descargar GRF-F-087 (.xlsx original)</a>
      </div>
      ${renderizarPendientes(pendientes, "GRF-F-087")}
    </div>`;
}

export function renderizarFormularioGrf089(com, pendientes, clave, pagoId, totalPago) {
  const urlDescarga = `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/formato/grf-f-089`;
  const filasHtml = (com.filas_rp || [])
    .map(
      (f, idx) => `
      <tr class="pago-fila-dinamica">
        <td><input type="text" data-rp-idx="${idx}" data-rp-campo="dependencia" value="${escaparHtml(f.dependencia)}"></td>
        <td><input type="text" data-rp-idx="${idx}" data-rp-campo="posicion_gasto" value="${escaparHtml(f.posicion_gasto)}"></td>
        <td><input type="text" data-rp-idx="${idx}" data-rp-campo="fuente" value="${escaparHtml(f.fuente)}"></td>
        <td><input type="text" data-rp-idx="${idx}" data-rp-campo="recurso" value="${escaparHtml(f.recurso)}"></td>
        <td><input type="text" data-rp-idx="${idx}" data-rp-campo="situacion" value="${escaparHtml(f.situacion)}"></td>
        <td><input type="number" step="any" data-rp-idx="${idx}" data-rp-campo="valor_pac" value="${escaparHtml(f.valor_pac)}"></td>
        <td><button type="button" class="boton boton--compacto" data-eliminar-rp="${idx}" aria-label="Quitar fila ${idx + 1}">Quitar</button></td>
      </tr>`
    )
    .join("");

  return `
    <div id="bloque-grf-f-089" class="region-prosa">
      <div class="pago-form-grid">
        ${campoTexto("comunicacion_obligacion", "para", "PARA", com.para)}
        ${campoTexto("comunicacion_obligacion", "ordenador_gasto", "DE (ordenador del gasto)", com.ordenador_gasto)}
        ${campoTexto("comunicacion_obligacion", "cargo_ordenador", "Cargo del ordenador", com.cargo_ordenador)}
        ${campoTexto("comunicacion_obligacion", "numero_contrato", "Número de contrato", com.numero_contrato)}
        ${campoTexto("comunicacion_obligacion", "tipo_documento_contractual", "Tipo documento contractual", com.tipo_documento_contractual)}
        ${campoTexto("comunicacion_obligacion", "numero_factura", "Número de factura", com.numero_factura)}
        ${campoTexto("comunicacion_obligacion", "proveedor", "Proveedor", com.proveedor)}
        ${campoTexto("comunicacion_obligacion", "nit_cedula", "NIT o cédula", com.nit_cedula)}
        ${campoTexto("comunicacion_obligacion", "valor_antes_iva", "Valor antes de IVA ($)", com.valor_antes_iva, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("comunicacion_obligacion", "valor_iva", "Valor del IVA ($)", com.valor_iva, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("comunicacion_obligacion", "valor_notas_credito", "Notas crédito ($)", com.valor_notas_credito, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("comunicacion_obligacion", "valor_notas_debito", "Notas débito ($)", com.valor_notas_debito, { tipo: "number", attrs: 'step="any"' })}
        ${campoTexto("comunicacion_obligacion", "numero_rp", "No. Registro Presupuestal (RP)", com.numero_rp)}
        ${campoTexto("comunicacion_obligacion", "anio_rp", "Año del RP", com.anio_rp)}
        ${campoTexto("comunicacion_obligacion", "uso_presupuestal", "Uso presupuestal", com.uso_presupuestal, { ancho: true })}
        ${campoSelect("comunicacion_obligacion", "tipo_cuenta", "Tipo de cuenta", com.tipo_cuenta, ["ahorros", "corriente"])}
        ${campoTexto("comunicacion_obligacion", "numero_cuenta", "Número de cuenta", com.numero_cuenta)}
        ${campoTexto("comunicacion_obligacion", "banco", "Banco", com.banco)}
        ${campoSelect("comunicacion_obligacion", "clasificacion", "Clasificación de la información", com.clasificacion, OPCIONES_CLASIFICACION)}
        ${campoTexto("comunicacion_obligacion", "concepto_pago", "Concepto del pago", com.concepto_pago, { tipo: "textarea", ancho: true })}
        ${campoTexto("comunicacion_obligacion", "objeto", "Objeto contractual", com.objeto, { tipo: "textarea", ancho: true })}
      </div>
      <p class="prosa" style="margin-top:0.65rem;"><strong>Total calculado del pago:</strong> $${Number(totalPago || 0).toLocaleString("es-CO")}</p>
      <div class="tabla-contenedor" style="margin-top:0.65rem;">
        <table class="tabla">
          <caption>Tabla No. 1 — Distribución del Registro Presupuestal</caption>
          <thead>
            <tr>
              <th scope="col">Dependencia</th>
              <th scope="col">Posición del gasto</th>
              <th scope="col">Fuente</th>
              <th scope="col">Recurso</th>
              <th scope="col">Situación</th>
              <th scope="col">PAC ($)</th>
              <th scope="col">Acción</th>
            </tr>
          </thead>
          <tbody>
            ${filasHtml || '<tr><td colspan="7">Agrega al menos una línea del Registro Presupuestal.</td></tr>'}
          </tbody>
        </table>
      </div>
      <div class="acciones" style="margin-top:0.65rem;">
        <button type="button" class="boton boton--compacto" data-accion-pago="agregar-rp">+ Agregar línea del RP</button>
        <button type="button" class="boton boton--principal" data-accion-pago="guardar">Guardar cambios</button>
        <a class="boton" href="${urlDescarga}" data-descarga-formato="grf-f-089">Descargar GRF-F-089 (.docx original)</a>
      </div>
      ${renderizarPendientes(pendientes, "GRF-F-089")}
    </div>`;
}
