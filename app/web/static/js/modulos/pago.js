/* Módulo pago.js — Paso 6 (Trámite de pago guiado, formatos originales y ensamblador PDF). */

import { conVersionEsperada, mensajeErrorHttp, sincronizarVersionContrato } from "./api.js";
import { elemento, estado, mostrarAviso } from "./estado.js";
import { confirmarAccion, irABloqueInforme, mostrarVista } from "./navegacion.js";
import { marcarCamposPendientes, proponerNota, renderizarPanelFaltantes } from "./pago_faltantes.js";
import {
  escaparHtml,
  renderizarFormularioGil010,
  renderizarFormularioGrf087,
  renderizarFormularioGrf089,
} from "./pago_formatos.js";
import { manejarAccionPrefactura, renderizarSeccionPrefactura } from "./prefactura.js";

const CLAVE_SIIF_LOCAL = "supervision_siif_registrado";
let datosPagos = null;
let pagoActivoId = "";
let hitoActivo = "facturacion_proveedor";
let eventosConectados = false;
let guardadoEnCurso = Promise.resolve(true);
let formatoPorMostrar = "";

function claveContratoActual() {
  if (typeof estado.analisis === "string" && estado.analisis) return estado.analisis;
  return (estado.analisis && estado.analisis.identificador) || estado.borradorId || "";
}

function obtenerResumenActivo() {
  if (!datosPagos || !datosPagos.tramites || !datosPagos.tramites.length) return null;
  return (
    datosPagos.tramites.find((t) => t.tramite.identificador === pagoActivoId) ||
    datosPagos.tramites[0]
  );
}

function copiarTexto(texto, mensajeOk) {
  if (!navigator.clipboard) {
    mostrarAviso("aviso-pago", "Selecciona y copia el texto manualmente.");
    return;
  }
  navigator.clipboard.writeText(texto).then(
    () => mostrarAviso("aviso-pago", mensajeOk || "Texto copiado al portapapeles."),
    () => mostrarAviso("aviso-pago", "No se pudo copiar automáticamente.")
  );
}

function actualizarInsigniaMenu() {
  const enlace = elemento("menu-enlace-pago");
  const insignia = elemento("menu-conteo-pago");
  const hayContrato = Boolean(claveContratoActual());
  if (enlace) enlace.setAttribute("aria-disabled", String(!hayContrato));
  if (!insignia) return;
  const resumen = obtenerResumenActivo();
  if (!resumen) {
    insignia.hidden = true;
    return;
  }
  const hitos = resumen.tramite.hitos || [];
  const listos = hitos.filter((h) => h.estado === "completado" || h.estado === "no_aplica").length;
  insignia.hidden = false;
  insignia.textContent = `${listos}/6`;
}

function renderizarFlujoRoles() {
  const pasos = [
    { codigo: "facturacion_proveedor", rol: "1 · Proveedor", accion: "Envía prefactura y emite factura electrónica exacta." },
    { codigo: "validacion_siif", rol: "2 · Tú en SIIF", accion: "Verificas valor y póliza, luego apruebas o pides ajuste." },
    { codigo: "ingreso_almacen", rol: "3 · Almacén", accion: "Recibe factura, GIL-F-010, contrato y oferta; emite notas." },
    { codigo: "paquetes_secop", rol: "4 · Tú tras Almacén", accion: "Llenas GRF-F-087 y descargas el informe final GCCON-F-031." },
    { codigo: "paquetes_secop", rol: "5 · Proveedor SECOP II", accion: "Sube FV_, GF_ y GC_ con tus soportes y las notas." },
    { codigo: "solicitud_subdireccion", rol: "6 · Tú y Subdirector", accion: "Apruebas en SECOP II, llenas GRF-F-089 y radicas el pago." },
  ];
  const items = pasos
    .map(
      (p) => `
      <li>
        <button type="button" class="pago-flujo-paso ${hitoActivo === p.codigo ? "pago-flujo-paso--activo" : ""}" data-hito-codigo="${escaparHtml(p.codigo)}">
          <span class="pago-flujo-paso__rol">${escaparHtml(p.rol)}</span>
          <span class="pago-flujo-paso__accion">${escaparHtml(p.accion)}</span>
        </button>
      </li>`
    )
    .join("");
  return `
    <section class="tarjeta pago-flujo-roles region-prosa" aria-label="Quién actúa y en qué orden durante el pago">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Quién actúa y en qué orden</h3>
        </div>
      </div>
      <p class="prosa">Haz clic en cualquier etapa para ir directo a ese paso.</p>
      <ol class="pago-flujo-lista">${items}</ol>
    </section>`;
}

function renderizarVerificacionSiif() {
  const rad = (datosPagos && datosPagos.estado_radicacion) || {};
  const notaAdicion = rad.modificacion_activa
    ? "<li><strong>Póliza modificatoria aprobada:</strong> si hubo adición o prórroga, confirma en SECOP II (<em>Conditions</em>) que el anexo modificatorio de la garantía ya esté en estado <em>Approved</em>, no <em>Pending</em>.</li>"
    : "";
  return `
    <div class="pago-aviso-operativo pago-aviso-operativo--alerta region-prosa" role="note">
      <h3>Verifica antes de aprobar en SIIF Nación</h3>
      <p class="prosa">
        No apruebes una factura si su valor total supera el valor vigente del contrato o el saldo del Registro Presupuestal (RP), aunque la diferencia sea de pocos pesos por redondeo.
      </p>
      <ul>
        <li><strong>Si hay diferencia mayor a $1:</strong> pide al proveedor una <strong>Nota Crédito</strong> por el excedente o rechaza la factura en SIIF indicando el motivo para que la expida nuevamente por el valor exacto.</li>
        <li><strong>Descarga el ZIP y el PDF DIAN:</strong> conserva el XML y el PDF de la factura aprobada para validar subtotal, IVA y la observación obligatoria <code>#$PCI;Contrato;correo#$</code>.</li>
        ${notaAdicion}
      </ul>
    </div>`;
}

function renderizarDespuesDeAlmacen(clave) {
  return `
    <div class="pago-aviso-operativo region-prosa" role="note">
      <h3>¿Qué debes hacer cuando Almacén emita las notas de entrada?</h3>
      <p class="prosa">
        No basta con esperar al contratista: él necesita tus soportes para poder armar y cargar <strong>FV_</strong>, <strong>GF_</strong> y <strong>GC_</strong> en SECOP II.
      </p>
      <ol>
        <li>Registra el número, la fecha y el valor de cada nota de entrada en el formato <strong>GRF-F-087</strong> (Paso 4).</li>
        <li>Descarga y firma el <strong>informe final / de pago (GCCON-F-031)</strong> con el valor vigente del contrato y la factura.</li>
        <li>Envíale al contratista las notas de entrada, el <strong>GRF-F-087</strong>, el <strong>GCCON-F-031</strong> y el <strong>GIL-F-010</strong> firmado, y pídele que suba los tres PDF en SECOP II y te avise.</li>
      </ol>
      <div class="acciones" style="margin-top:0.55rem;">
        <button type="button" class="boton boton--compacto" data-hito-codigo="paquetes_secop">Ir al Paso 4 (GRF-F-087 e informe final)</button>
        <button type="button" class="boton boton--compacto" data-accion-pago="descargar-informe-final" data-clave-informe="${escaparHtml(clave)}">Descargar informe final (GCCON-F-031)</button>
      </div>
    </div>`;
}

function renderizarBloqueInformesGc(clave) {
  const rad = (datosPagos && datosPagos.estado_radicacion) || {};
  const hayModificacion = Boolean(rad.modificacion_activa);
  const botonAdicion = hayModificacion
    ? `<button type="button" class="boton" data-accion-pago="descargar-informe-adicion" data-clave-informe="${escaparHtml(clave)}">Descargar informe de adición (GCCON-F-031)</button>`
    : "";
  const textoModificacion = hayModificacion
    ? `<p class="prosa">Este contrato tiene una modificación registrada. El <strong>informe final / de pago</strong> conserva el valor vigente y la garantía actualizada, e incluye solo una constancia histórica breve en la Sección 7 (sin la tabla de solicitud). Usa el <strong>informe de adición</strong> únicamente como soporte de la modificación.</p>`
    : `<p class="prosa">El informe final / de pago (<strong>GCCON-F-031</strong>) se incluye dentro del paquete <strong>GC_</strong>. Entrégalo firmado al proveedor junto con las notas de entrada y el <strong>GRF-F-087</strong>.</p>`;
  return `
    <div class="pago-informes-bloque region-prosa">
      <h3>Informes GCCON-F-031 para el paquete GC_</h3>
      ${textoModificacion}
      <p class="prosa">
        <strong>¿Cuándo sube el proveedor FV_, GF_ y GC_?</strong> Solo después de que Almacén entregue las notas de entrada y tú le compartas esas notas, el <strong>GRF-F-087</strong> y el informe final firmado.
      </p>
      <div class="acciones">
        <button type="button" class="boton boton--principal" data-accion-pago="descargar-informe-final" data-clave-informe="${escaparHtml(clave)}">Descargar informe final / de pago (GCCON-F-031)</button>
        ${botonAdicion}
      </div>
    </div>`;
}

async function descargarInformeContrato(tipo) {
  const clave = claveContratoActual();
  if (!clave) return;
  const esAdicion = tipo === "adicion";
  const etiqueta = esAdicion ? "informe de adición" : "informe final / de pago";
  mostrarAviso("aviso-pago", `Generando el ${etiqueta} (GCCON-F-031)…`);
  try {
    const resp = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/informe.docx?tipo=${encodeURIComponent(tipo)}`,
      { method: "POST" }
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const blob = await resp.blob();
    const disp = resp.headers.get("Content-Disposition") || "";
    const coincUtf8 = disp.match(/filename\*=UTF-8''([^;]+)/i);
    const coinc = disp.match(/filename="([^"]+)"/);
    const nombre = coincUtf8
      ? decodeURIComponent(coincUtf8[1])
      : coinc
        ? coinc[1]
        : `${esAdicion ? "Informe de adicion" : "Informe final"} GCCON-F-031.docx`;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = nombre;
    a.click();
    URL.revokeObjectURL(url);
    mostrarAviso("aviso-pago", `Se descargó el ${etiqueta}. Revísalo antes de firmarlo.`);
  } catch (err) {
    mostrarAviso("aviso-pago", `No se pudo descargar el ${etiqueta}: ${err.message}`, true);
  }
}

export async function cargarPagos({ silencioso = false } = {}) {
  const clave = claveContratoActual();
  if (!clave) {
    datosPagos = null;
    pintarPagos();
    actualizarInsigniaMenu();
    return;
  }
  try {
    // Leer antes de que termine un guardado traería datos anteriores a él.
    await guardadoEnCurso;
    const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/pagos`);
    if (!resp.ok) throw new Error(await leerDetalleErrorPago(resp));
    datosPagos = await resp.json();
    sincronizarVersionContrato(datosPagos);
    if (!pagoActivoId || !datosPagos.tramites.some((t) => t.tramite.identificador === pagoActivoId)) {
      pagoActivoId = datosPagos.tramites.length ? datosPagos.tramites[0].tramite.identificador : "";
    }
    pintarPagos();
    llevarAlFormatoPendiente();
    actualizarInsigniaMenu();
  } catch (err) {
    if (!silencioso) mostrarAviso("aviso-pago", `No se pudo cargar el trámite de pago: ${err.message}`);
  }
}

async function leerDetalleErrorPago(resp, respaldo = "") {
  let detalle = "";
  try {
    const cuerpo = await resp.json();
    detalle = cuerpo && cuerpo.detail ? String(cuerpo.detail) : "";
  } catch (_err) {
    /* respuesta sin JSON */
  }
  return mensajeErrorHttp(resp.status, detalle || respaldo);
}

async function refrescarInformeEnMemoria(clave) {
  try {
    const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}`);
    if (!resp.ok) return;
    const actualizado = await resp.json();
    sincronizarVersionContrato(actualizado);
    if (estado.analisis && estado.analisis.identificador === clave && actualizado && actualizado.informe) {
      estado.analisis.informe = actualizado.informe;
    }
  } catch (_err) {}
}

function formatearMoneda(valor) {
  const num = Number(valor);
  if (!Number.isFinite(num)) return "—";
  return num.toLocaleString("es-CO", {
    style: "currency",
    currency: "COP",
    maximumFractionDigits: 0,
  });
}

async function crearNuevoPago() {
  const clave = claveContratoActual();
  if (!clave) return;
  // El pago nuevo hereda datos del que está abierto: primero se guarda lo que tenga escrito.
  if (obtenerResumenActivo() && !(await guardarPagoActual({ silencioso: true }))) return;
  const naturaleza = datosPagos ? datosPagos.naturaleza_sugerida : "bienes";
  const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/pagos`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(conVersionEsperada({ naturaleza })),
  });
  if (!resp.ok) {
    mostrarAviso("aviso-pago", await leerDetalleErrorPago(resp, "No se pudo crear el trámite de pago."), true);
    return;
  }
  datosPagos = await resp.json();
  sincronizarVersionContrato(datosPagos);
  pagoActivoId = datosPagos.tramite_creado_id || pagoActivoId;
  if (datosPagos.informe_sincronizado) await refrescarInformeEnMemoria(clave);
  pintarPagos();
  actualizarInsigniaMenu();
  mostrarAviso("aviso-pago", "Trámite de pago precargado con los datos del contrato.");
}

/** Guarda en fila, de a uno. Devuelve si el servidor quedó con lo que se ve en pantalla. */
function guardarPagoActual(opciones = {}) {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return Promise.resolve(false);
  const pagoId = resumen.tramite.identificador;
  guardadoEnCurso = guardadoEnCurso.then(() => enviarPago(clave, pagoId, opciones)).catch(() => {
    mostrarAviso("aviso-pago", "No se pudieron guardar los cambios del trámite. Revisa la conexión.", true);
    return false;
  });
  return guardadoEnCurso;
}

function tramiteEnMemoria(pagoId) {
  const resumen = ((datosPagos && datosPagos.tramites) || []).find((t) => t.tramite.identificador === pagoId);
  return resumen ? resumen.tramite : null;
}

async function enviarPago(clave, pagoId, opciones) {
  const tramite = tramiteEnMemoria(pagoId);
  if (!tramite || claveContratoActual() !== clave) return false;
  let enviado;
  let recibidos;
  // Lo escrito mientras viaja un guardado se vuelve a enviar: la respuesta reemplaza los datos
  // en pantalla y, sin esto, borraría esos cambios.
  do {
    enviado = JSON.stringify(tramite);
    const resp = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(conVersionEsperada(tramite)),
      }
    );
    if (!resp.ok) {
      mostrarAviso(
        "aviso-pago",
        await leerDetalleErrorPago(resp, "No se pudieron guardar los cambios del trámite."),
        true
      );
      return false;
    }
    recibidos = await resp.json();
    sincronizarVersionContrato(recibidos);
    if (recibidos.informe_sincronizado) await refrescarInformeEnMemoria(clave);
  } while (JSON.stringify(tramite) !== enviado);
  // Mientras se guardaba pudo abrirse otro contrato o eliminarse este trámite.
  if (claveContratoActual() !== clave || !tramiteEnMemoria(pagoId)) return true;
  datosPagos = recibidos;
  pintarPagos();
  actualizarInsigniaMenu();
  if (!opciones.silencioso) {
    mostrarAviso("aviso-pago", "Cambios guardados y avance financiero sincronizado con el informe.");
  }
  return true;
}

async function eliminarPagoActual() {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return;
  const resp = await fetch(
    `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(resumen.tramite.identificador)}`,
    { method: "DELETE" }
  );
  if (!resp.ok) {
    mostrarAviso("aviso-pago", await leerDetalleErrorPago(resp, "No se pudo eliminar el trámite de pago."), true);
    return;
  }
  datosPagos = await resp.json();
  sincronizarVersionContrato(datosPagos);
  pagoActivoId = datosPagos.tramites.length ? datosPagos.tramites[0].tramite.identificador : "";
  if (datosPagos.informe_sincronizado) await refrescarInformeEnMemoria(clave);
  pintarPagos();
  actualizarInsigniaMenu();
  mostrarAviso("aviso-pago", "Trámite de pago eliminado.");
}

async function guardarPerfilSupervisor() {
  const leer = (campo) => {
    const input = document.querySelector(`[data-perfil-campo="${campo}"]`);
    return input ? input.value.trim() : "";
  };
  const payload = {
    nombre: leer("nombre"),
    identificacion: leer("identificacion"),
    cargo: leer("cargo"),
    correo: leer("correo"),
    contacto: leer("contacto"),
  };
  const resp = await fetch("/api/perfil-supervisor", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    mostrarAviso("aviso-pago", "No se pudo guardar el perfil del supervisor.");
    return;
  }
  const guardado = await resp.json();
  if (datosPagos) datosPagos.perfil_supervisor = guardado;
  pintarPagos();
  if (obtenerResumenActivo() && !(await completarDesdeExpediente())) {
    mostrarAviso("aviso-pago", "El perfil quedó guardado, pero no llegó a este pago. Usa «Buscar de nuevo en el expediente».", true);
    return;
  }
  mostrarAviso("aviso-pago", "Perfil guardado. Llena los campos vacíos de este pago y de los próximos.");
}

/**
 * Vuelve a buscar en el expediente, la entrega, el perfil y el pago anterior lo que esté vacío.
 * Devuelve si pudo hacerlo.
 */
async function completarDesdeExpediente() {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return false;
  const pagoId = resumen.tramite.identificador;
  let tramite;
  let enviado;
  let recibidos;
  // Si se escribe algo mientras responde, se guarda y se busca otra vez para no perderlo.
  do {
    if (!(await guardarPagoActual({ silencioso: true }))) return false;
    tramite = tramiteEnMemoria(pagoId);
    enviado = JSON.stringify(tramite);
    const resp = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/completar`,
      { method: "POST" }
    );
    if (!resp.ok) {
      mostrarAviso(
        "aviso-pago",
        await leerDetalleErrorPago(
          resp,
          "No se pudo buscar de nuevo en el expediente. Tus cambios siguen guardados."
        ),
        true
      );
      return false;
    }
    recibidos = await resp.json();
    sincronizarVersionContrato(recibidos);
    if (claveContratoActual() !== clave || !tramiteEnMemoria(pagoId)) return false;
  } while (JSON.stringify(tramite) !== enviado);
  datosPagos = recibidos;
  await refrescarInformeEnMemoria(clave);
  pintarPagos();
  actualizarInsigniaMenu();
  const nuevos = recibidos.datos_completados;
  mostrarAviso(
    "aviso-pago",
    nuevos > 0
      ? `Se ${nuevos === 1 ? "completó 1 dato" : `completaron ${nuevos} datos`} con el expediente.`
      : "El expediente no trae más datos. Escribe los que faltan o carga el documento que los contiene."
  );
  return true;
}

async function aplicarFuentesPago() {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return;
  const selFact = document.querySelector("[data-fuente-factura]");
  const checksRec = Array.from(document.querySelectorAll("[data-fuente-recibida]:checked"));
  const factura_numero = selFact ? selFact.value : "";
  const recibidas_ids = checksRec.map((c) => c.dataset.fuenteRecibida);
  if (!(await guardarPagoActual({ silencioso: true }))) return;
  const resp = await fetch(
    `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(resumen.tramite.identificador)}/aplicar-fuentes`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(conVersionEsperada({ factura_numero, recibidas_ids })),
    }
  );
  if (!resp.ok) {
    mostrarAviso("aviso-pago", await leerDetalleErrorPago(resp, "No se pudieron aplicar las fuentes seleccionadas."), true);
    return;
  }
  datosPagos = await resp.json();
  sincronizarVersionContrato(datosPagos);
  if (datosPagos.informe_sincronizado) await refrescarInformeEnMemoria(clave);
  pintarPagos();
  actualizarInsigniaMenu();
  mostrarAviso("aviso-pago", "Datos aplicados desde el expediente y las recibidas de entrega.");
}

async function marcarSiifRegistrado(valor) {
  try {
    localStorage.setItem(CLAVE_SIIF_LOCAL, valor ? "1" : "0");
  } catch (_err) {}
  const clave = claveContratoActual();
  if (!clave) return;
  const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/pagos/configuracion`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(conVersionEsperada({ siif_registrado_supervisor: valor })),
  });
  if (resp.ok) {
    datosPagos = await resp.json();
    sincronizarVersionContrato(datosPagos);
    pintarPagos();
  } else {
    mostrarAviso("aviso-pago", await leerDetalleErrorPago(resp, "No se pudo actualizar la configuración de SIIF."), true);
  }
}

const ORDEN_HITOS = [
  "facturacion_proveedor",
  "validacion_siif",
  "ingreso_almacen",
  "paquetes_secop",
  "comunicacion_obligacion",
  "solicitud_subdireccion",
];

function abrirModalAdicionDesdePago(valor, nombre) {
  if (typeof window.abrirModalAceptarAdicion === "function") {
    window.abrirModalAceptarAdicion({ valor, nombre });
    return;
  }
  irABloqueInforme("bloque-modificacion", "#boton-mod-formalizar");
}

const MAPA_FORMATO_A_HITO = {
  "gil-f-010": { hito: "ingreso_almacen", selector: "#bloque-gil-f-010", nombre: "GIL-F-010", clavePendiente: "gil_f_010" },
  "grf-f-087": { hito: "paquetes_secop", selector: "#bloque-grf-f-087", nombre: "GRF-F-087", clavePendiente: "grf_f_087" },
  "grf-f-089": { hito: "comunicacion_obligacion", selector: "#bloque-grf-f-089", nombre: "GRF-F-089", clavePendiente: "grf_f_089" },
};

function sincronizarCampoCompartido(tramite, grupoOrigen, campoOrigen, valorAnterior, valorNuevo) {
  const prevNorm = valorAnterior ?? "";
  const compartidos = ((datosPagos && datosPagos.catalogos) || {}).campos_compartidos || [];
  for (const destinos of compartidos) {
    const grupoPares = destinos.map((destino) => destino.split("."));
    if (!grupoPares.some(([g, c]) => g === grupoOrigen && c === campoOrigen)) continue;
    for (const [g, c] of grupoPares) {
      if (g === grupoOrigen && c === campoOrigen) continue;
      const destino = tramite[g];
      if (!destino) continue;
      const actual = destino[c] ?? "";
      if (actual === "" || actual === prevNorm) {
        destino[c] = valorNuevo;
        reflejarEnPantalla(g, c, valorNuevo);
      }
    }
  }
}

/** Un mismo dato puede verse a la vez en el panel de faltantes y en el formulario del formato. */
function reflejarEnPantalla(grupo, campo, valor, origen = null) {
  const selector = `[data-formato="${grupo}"][data-campo="${campo}"], [data-dato-destinos~="${grupo}.${campo}"]`;
  for (const control of document.querySelectorAll(selector)) {
    if (control !== origen) control.value = valor ?? "";
  }
}

function escribirDestinos(tramite, destinos, valor, origen = null) {
  for (const destino of destinos) {
    const [grupo, campo] = destino.split(".");
    tramite[grupo][campo] = valor;
    reflejarEnPantalla(grupo, campo, valor, origen);
  }
}

/** Valor de un control: vacío es ausencia de dato, no texto en blanco. */
function valorDeControl(el) {
  return el.value === "" ? null : el.value;
}

function aplicarEdicionCampoFormato(tramite, el) {
  if (el.dataset.dato) {
    escribirDestinos(tramite, el.dataset.datoDestinos.split(" "), valorDeControl(el), el);
    return true;
  }
  if (el.dataset.formato && el.dataset.campo) {
    const grupo = tramite[el.dataset.formato];
    if (grupo) {
      const anterior = grupo[el.dataset.campo];
      const nuevo = valorDeControl(el);
      grupo[el.dataset.campo] = nuevo;
      reflejarEnPantalla(el.dataset.formato, el.dataset.campo, nuevo, el);
      sincronizarCampoCompartido(tramite, el.dataset.formato, el.dataset.campo, anterior, nuevo);
      return true;
    }
  } else if (el.dataset.notaIdx !== undefined) {
    const nota = tramite.relacion_almacen.notas[Number(el.dataset.notaIdx)];
    if (nota) {
      nota[el.dataset.notaCampo] =
        el.dataset.notaCampo === "codigo_movimiento" ? Number(el.value) : el.value;
      return true;
    }
  } else if (el.dataset.rpIdx !== undefined) {
    const fila = tramite.comunicacion_obligacion.filas_rp[Number(el.dataset.rpIdx)];
    if (fila) {
      fila[el.dataset.rpCampo] = el.value;
      return true;
    }
  }
  return false;
}

function llevarAlPanelDeFaltantes() {
  const titulo = elemento("pago-faltantes-titulo");
  if (!titulo) return;
  titulo.scrollIntoView({ behavior: "smooth", block: "start" });
  const control = document.querySelector("#pago-faltantes [data-dato]");
  (control || titulo).focus({ preventScroll: true });
}

/** Confirma el valor propuesto que se ve en el control y pasa al siguiente dato. */
async function confirmarDato(controlId) {
  const resumen = obtenerResumenActivo();
  const control = elemento(controlId);
  if (!resumen || !control) return;
  aplicarEdicionCampoFormato(resumen.tramite, control);
  const clave = control.dataset.dato;
  resumen.tramite.campos_por_confirmar = (resumen.tramite.campos_por_confirmar || []).filter((c) => c !== clave);
  if (await guardarPagoActual({ silencioso: true })) {
    mostrarAviso("aviso-pago", "Dato confirmado.");
    const siguiente = document.querySelector("#pago-faltantes [data-dato-confirmar]") || elemento("pago-faltantes-titulo");
    if (siguiente) siguiente.focus({ preventScroll: true });
  }
}

async function usarSugerencia(clave) {
  const resumen = obtenerResumenActivo();
  const dato = resumen && resumen.completitud.faltantes.find((f) => f.clave === clave);
  if (!dato) return;
  for (const [destino, valor] of dato.sugerencias) escribirDestinos(resumen.tramite, [destino], valor);
  if (await guardarPagoActual({ silencioso: true })) mostrarAviso("aviso-pago", "Dato corregido con el soporte.");
}

/** Con datos pendientes avisa cuáles son; el supervisor decide si baja un borrador. */
async function aceptaDescargarBorrador(nombre, pendientes) {
  if (!pendientes.length) return true;
  const visibles = pendientes.slice(0, 8);
  if (pendientes.length > visibles.length) visibles.push(`Y ${pendientes.length - visibles.length} más.`);
  const borrador = await confirmarAccion({
    titulo: `${nombre}: ${pendientes.length} ${pendientes.length === 1 ? "dato pendiente" : "datos pendientes"}`,
    mensaje: "El borrador sale con la marca POR DILIGENCIAR en las casillas vacías. No lo radiques así.",
    detalles: visibles,
    textoConfirmar: "Descargar borrador",
    textoCancelar: "Completar ahora",
    esPeligroso: false,
  });
  if (!borrador) llevarAlPanelDeFaltantes();
  return borrador;
}

function iniciarDescarga(url) {
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = "";
  enlace.rel = "noopener";
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
}

function urlDescargaFormato(clave, pagoId, codigo) {
  return `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/formato/${codigo}`;
}

async function descargarFormatoSincronizado(codigo) {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return;
  const info = MAPA_FORMATO_A_HITO[codigo] || { nombre: codigo.toUpperCase(), clavePendiente: "" };
  if (!(await guardarPagoActual({ silencioso: true }))) {
    mostrarAviso(
      "aviso-pago",
      `No se descargó ${info.nombre}: primero hay que guardar los últimos cambios. Siguen en pantalla; inténtalo de nuevo.`,
      true
    );
    return;
  }
  const resumenActualizado = obtenerResumenActivo() || resumen;
  const pendientes =
    info.clavePendiente && resumenActualizado.pendientes
      ? resumenActualizado.pendientes[info.clavePendiente] || []
      : [];
  if (!(await aceptaDescargarBorrador(info.nombre, pendientes))) return;
  iniciarDescarga(urlDescargaFormato(clave, resumenActualizado.tramite.identificador, codigo));
  const detalle = pendientes.length
    ? ` (${pendientes.length} ${pendientes.length === 1 ? "campo pendiente" : "campos pendientes"} por completar antes de radicar)`
    : " — todos los campos obligatorios están completos";
  mostrarAviso("aviso-pago", `Descarga iniciada: ${info.nombre}${detalle}.`);
}

async function descargarTodosLosFormatos() {
  const clave = claveContratoActual();
  if (!clave || !obtenerResumenActivo()) return;
  if (!(await guardarPagoActual({ silencioso: true }))) {
    mostrarAviso("aviso-pago", "No se descargaron los formatos: primero hay que guardar los últimos cambios. Inténtalo de nuevo.", true);
    return;
  }
  const { tramite, completitud } = obtenerResumenActivo();
  const pendientes = completitud.faltantes.map((f) =>
    f.estado === "falta" ? f.etiqueta : `${f.etiqueta} (${f.estado === "revisar" ? "revisar" : "por confirmar"})`
  );
  if (!(await aceptaDescargarBorrador("Formatos del pago", pendientes))) return;
  iniciarDescarga(`/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(tramite.identificador)}/formatos.zip`);
  mostrarAviso("aviso-pago", `Descarga iniciada${pendientes.length ? ": es un borrador con datos pendientes" : ": los formatos están completos"}.`);
}

export function abrirFormatoPago(codigo) {
  const destino = MAPA_FORMATO_A_HITO[codigo];
  if (!destino) return;
  hitoActivo = destino.hito;
  formatoPorMostrar = destino.selector;
  pintarPagos();
  // Si los pagos aún no llegan, cargarPagos repite el desplazamiento cuando el bloque exista.
  if (document.querySelector(destino.selector)) llevarAlFormatoPendiente();
}

function llevarAlFormatoPendiente() {
  const selector = formatoPorMostrar;
  formatoPorMostrar = "";
  if (!selector) return;
  requestAnimationFrame(() => {
    const bloque = document.querySelector(selector);
    if (bloque) bloque.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}

function renderizarPanelFormatosOficiales(resumen, clave) {
  const { tramite, pendientes = {} } = resumen;
  const esServicios = tramite.naturaleza === "servicios";
  const formatos = [
    {
      codigo: "gil-f-010",
      titulo: "GIL-F-010",
      descripcion: "Acta de recibo a satisfacción de bienes",
      extension: ".xlsx",
      pendientes: (pendientes.gil_f_010 || []).length,
      noAplica: esServicios,
    },
    {
      codigo: "grf-f-087",
      titulo: "GRF-F-087",
      descripcion: "Relación de entradas de almacén para pago",
      extension: ".xlsx",
      pendientes: (pendientes.grf_f_087 || []).length,
      noAplica: esServicios,
    },
    {
      codigo: "grf-f-089",
      titulo: "GRF-F-089",
      descripcion: "Comunicación interna para registro de obligación",
      extension: ".docx",
      pendientes: (pendientes.grf_f_089 || []).length,
      noAplica: false,
    },
  ];
  const tarjetas = formatos
    .map((f) => {
      let claseBadge = "pago-estado-badge--ok";
      let textoBadge = "Listo";
      if (f.noAplica) {
        claseBadge = "pago-estado-badge--alerta";
        textoBadge = "No aplica (servicios)";
      } else if (f.pendientes > 0) {
        claseBadge = "pago-estado-badge--alerta";
        textoBadge = `${f.pendientes} ${f.pendientes === 1 ? "pendiente" : "pendientes"}`;
      }
      const url = urlDescargaFormato(clave, tramite.identificador, f.codigo);
      return `
        <article class="pago-formato-tarjeta">
          <div class="pago-formato-tarjeta__cabeza">
            <strong>${escaparHtml(f.titulo)}</strong>
            <span class="pago-estado-badge ${claseBadge}">${escaparHtml(textoBadge)}</span>
          </div>
          <p class="prosa">${escaparHtml(f.descripcion)} (${escaparHtml(f.extension)})</p>
          <div class="acciones">
            <button type="button" class="boton boton--compacto" data-ir-formato="${escaparHtml(f.codigo)}">Editar</button>
            <a class="boton boton--principal boton--compacto" href="${url}" data-descarga-directa="${escaparHtml(f.codigo)}">Descargar ${escaparHtml(f.extension)}</a>
          </div>
        </article>`;
    })
    .join("");
  return `
    <section class="tarjeta pago-formatos-panel region-prosa" id="pago-formatos-oficiales" aria-label="Formatos oficiales SENA del pago">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Formatos oficiales SENA de este pago</h3>
        </div>
      </div>
      <p class="prosa">Conservan el diseño, las fórmulas y los encabezados institucionales originales.</p>
      <div class="pago-formatos-grid">${tarjetas}</div>
    </section>`;
}

function renderizarSaldoAcumulado(saldo, modPendiente = null) {
  if (!saldo) return "";
  const clase = saldo.excede_valor_vigente ? "pago-saldo--alerta" : "";
  const avisoAdicion = modPendiente
    ? `<div class="pago-aviso-adicion">
        <div class="pago-aviso-adicion__texto">
          <p class="prosa">
            Tienes una <strong>${escaparHtml(modPendiente.nombre || "adición")}</strong> por
            <strong>${formatearMoneda(modPendiente.valor)}</strong> pendiente de aceptar.
            Mientras esté en solicitud previa, este saldo no la incluye.
          </p>
        </div>
        <div class="acciones">
          <button type="button" class="boton boton--compacto boton--aceptar" data-accion-pago="aceptar-adicion-modal">
            Aceptar adición ahora
          </button>
          <button type="button" class="boton boton--compacto" data-accion-pago="ir-formalizar-adicion">
            Ver detalle
          </button>
        </div>
      </div>`
    : "";
  return `
    <section class="tarjeta pago-saldo ${clase}" aria-label="Saldo acumulado del contrato">
      <div class="pago-saldo-grid">
        <div class="pago-saldo-item">
          <span class="pago-saldo-rotulo">Valor vigente</span>
          <strong>${saldo.valor_vigente ? formatearMoneda(saldo.valor_vigente) : "Sin definir"}</strong>
        </div>
        <div class="pago-saldo-item">
          <span class="pago-saldo-rotulo">Total en trámites</span>
          <strong>${formatearMoneda(saldo.total_pagos || 0)}</strong>
        </div>
        <div class="pago-saldo-item">
          <span class="pago-saldo-rotulo">Saldo restante</span>
          <strong>${saldo.saldo_restante !== null && saldo.saldo_restante !== undefined ? formatearMoneda(saldo.saldo_restante) : "—"}</strong>
        </div>
        <div class="pago-saldo-item">
          <span class="pago-saldo-rotulo">Avance</span>
          <strong>${saldo.porcentaje_ejecutado !== null && saldo.porcentaje_ejecutado !== undefined ? `${escaparHtml(saldo.porcentaje_ejecutado)} %` : "—"}</strong>
        </div>
      </div>
      <div class="pago-saldo-mensaje-wrap">
        <p class="prosa pago-saldo-mensaje">${escaparHtml(saldo.mensaje || "")}</p>
      </div>
      ${avisoAdicion}
    </section>`;
}

function renderizarChecklistAntiDevolucion(datos) {
  const rad = (datos && datos.estado_radicacion) || null;
  if (!rad) return "";
  const esServicios = (datos.naturaleza_predeterminada || datos.naturaleza_sugerida) === "servicios";
  const modPend = datos.modificacion_pendiente;
  const activo = obtenerResumenActivo();

  const items = [
    {
      titulo: "Valor vigente y adiciones",
      ok: !modPend,
      detalle: modPend
        ? `Adición de ${formatearMoneda(modPend.valor)} aún en solicitud previa.`
        : rad.modificacion_formalizada
          ? "Adición formalizada e incluida en el valor vigente."
          : "Sin adiciones pendientes de formalizar.",
      accion: modPend ? "ir-formalizar-adicion" : "",
      boton: "Formalizar adición",
    },
    {
      titulo: "Recepción en Paso 5",
      ok: esServicios || rad.recibidas_activas > 0,
      detalle: esServicios
        ? "Contrato de servicios: no requiere recibida de almacén."
        : rad.recibidas_activas > 0
          ? `${rad.recibidas_activas} ${rad.recibidas_activas === 1 ? "recibida registrada" : "recibidas registradas"}.`
          : "Sin recibidas registradas para soportar GIL-F-010.",
      accion: !esServicios && rad.recibidas_activas === 0 ? "ir-entrega" : "",
      boton: "Ir a 5. Entrega",
    },
    {
      titulo: "Pólizas y garantías",
      ok: rad.garantias_registradas > 0 && !(rad.modificacion_activa && rad.garantias_registradas < 2),
      detalle: rad.garantias_registradas === 0
        ? "Sin pólizas registradas; verifica si el contrato exige garantías."
        : rad.modificacion_activa && rad.garantias_registradas < 2
          ? `${rad.garantias_registradas} póliza registrada con modificación activa: confirma en SECOP II que el anexo modificatorio esté aprobado (no Pending).`
          : `${rad.garantias_registradas} ${rad.garantias_registradas === 1 ? "póliza registrada" : "pólizas registradas"} en el informe.`,
      accion: rad.garantias_registradas === 0 || (rad.modificacion_activa && rad.garantias_registradas < 2) ? "ir-garantias" : "",
      boton: "Revisar garantías",
    },
    {
      titulo: "Informe GCCON-F-031",
      ok: rad.pendientes_informe === 0 && rad.hallazgos_altos === 0,
      detalle: rad.pendientes_informe === 0 && rad.hallazgos_altos === 0
        ? "Sin campos pendientes ni hallazgos de severidad alta."
        : `${rad.pendientes_informe} pendientes · ${rad.hallazgos_altos} alertas altas.`,
      accion: rad.pendientes_informe > 0 || rad.hallazgos_altos > 0 ? "ir-informe" : "",
      boton: "Revisar informe",
    },
    ...(activo && activo.tramite && activo.tramite.es_persona_juridica
      ? [{
          titulo: "Parafiscales persona jurídica",
          ok: Boolean(activo.tramite.vigencias && activo.tramite.vigencias.fecha_parafiscales),
          detalle: activo.tramite.vigencias && activo.tramite.vigencias.fecha_parafiscales
            ? `Certificación registrada (${activo.tramite.vigencias.fecha_parafiscales}). Verifica que esté firmada por representante legal o revisor fiscal (no mayor a 30 días).`
            : "Exige certificación de aportes parafiscales (≤ 30 días) firmada por representante legal o revisor fiscal; no solo planilla de persona natural independiente.",
          accion: "",
          boton: "",
        }]
      : []),
  ];
  const okTotal = items.filter((i) => i.ok).length;
  const tarjetas = items
    .map(
      (i) => `
      <div class="pago-checklist-item ${i.ok ? "pago-checklist-item--ok" : "pago-checklist-item--pendiente"}">
        <div class="pago-checklist-item__cabeza">
          <strong>${escaparHtml(i.titulo)}</strong>
          <span class="pago-checklist-item__estado">${i.ok ? "Listo" : "Revisar"}</span>
        </div>
        <div class="pago-checklist-item__texto">
          <p class="prosa">${escaparHtml(i.detalle)}</p>
        </div>
        ${i.accion ? `<button type="button" class="boton boton--compacto" data-accion-pago="${i.accion}">${escaparHtml(i.boton)}</button>` : ""}
      </div>`
    )
    .join("");
  return `
    <section class="tarjeta pago-checklist-radicacion region-prosa" aria-label="Control previo anti-devolución antes de radicar el pago">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Control previo para evitar devoluciones</h3>
          <span class="tarjeta__insignia">${okTotal} de ${items.length} listos</span>
        </div>
      </div>
      <div class="pago-checklist-grid">${tarjetas}</div>
    </section>`;
}

function renderizarPerfilSupervisor(perfil) {
  const p = perfil || {};
  return `
    <details class="pago-guia-contextual pago-perfil-supervisor">
      <summary>Mi perfil de supervisor (precarga automática en pagos nuevos)</summary>
      <div class="pago-form-grid" style="margin-top:0.65rem;">
        <label class="campo"><span>Nombre completo</span><input type="text" data-perfil-campo="nombre" value="${escaparHtml(p.nombre || "")}"></label>
        <label class="campo"><span>Cédula o identificación</span><input type="text" data-perfil-campo="identificacion" value="${escaparHtml(p.identificacion || "")}"></label>
        <label class="campo"><span>Cargo</span><input type="text" data-perfil-campo="cargo" value="${escaparHtml(p.cargo || "")}"></label>
        <label class="campo"><span>Correo institucional</span><input type="email" data-perfil-campo="correo" value="${escaparHtml(p.correo || "")}"></label>
        <label class="campo"><span>Teléfono o extensión</span><input type="text" data-perfil-campo="contacto" value="${escaparHtml(p.contacto || "")}"></label>
      </div>
      <div class="acciones" style="margin-top:0.65rem;">
        <button type="button" class="boton boton--compacto" data-accion-pago="guardar-perfil">Guardar perfil</button>
      </div>
    </details>`;
}

function renderizarFuentesTramite(tramite, facturas, recibidas) {
  if ((!facturas || !facturas.length) && (!recibidas || !recibidas.length)) return "";
  const selFacturas = facturas && facturas.length
    ? `
      <label class="campo">
        <span>Factura del expediente</span>
        <select data-fuente-factura>
          ${facturas.map((f) => {
            const texto = `${f.numero || "Sin número"}${f.fecha ? ` · ${f.fecha}` : ""}${f.valor ? ` · ${formatearMoneda(f.valor)}` : ""}`;
            return `<option value="${escaparHtml(f.numero)}" ${tramite.factura_seleccionada === f.numero ? "selected" : ""}>${escaparHtml(texto)}</option>`;
          }).join("")}
        </select>
      </label>`
    : "";
  const marcados = new Set(tramite.recibidas_ids || []);
  const checksRec = recibidas && recibidas.length
    ? `
      <div class="pago-fuentes-recibidas">
        <span class="pago-saldo-rotulo">Recibidas de Paso 5 (vacío = entrega global)</span>
        <div class="pago-opciones-linea">
          ${recibidas.map((r) => `
            <label class="pago-check">
              <input type="checkbox" data-fuente-recibida="${escaparHtml(r.identificador)}" ${marcados.has(r.identificador) ? "checked" : ""}>
              <span>Recibida #${r.numero}${r.numero_remision ? ` (rem. ${escaparHtml(r.numero_remision)})` : ""}</span>
            </label>`).join("")}
        </div>
      </div>`
    : "";
  return `
    <div class="pago-fuentes-bloque">
      <div class="pago-meta-grid">${selFacturas}</div>
      ${checksRec}
      <div class="acciones" style="margin-top:0.55rem;">
        <button type="button" class="boton boton--compacto" data-accion-pago="aplicar-fuentes">Aplicar selección al trámite</button>
      </div>
    </div>`;
}

/** Enlaces a los instructivos que el servidor sí tiene; sin el PDF, el enlace daría error 404. */
function enlacesInstructivos(instructivos) {
  return (instructivos || [])
    .map(
      (i) => `
        <a class="boton boton--compacto" href="/api/instructivos/${encodeURIComponent(i.slug)}" target="_blank" rel="noopener">${escaparHtml(i.titulo)} (PDF)</a>`
    )
    .join("");
}

function renderizarAsistenteSiif(catalogos, registrado, instructivos) {
  const pasos = (catalogos.guia_registro_siif || [])
    .map(
      (p) => `
      <article class="pago-siif-paso region-prosa">
        <h3>Paso ${p.numero}: ${escaparHtml(p.titulo)}</h3>
        <p class="prosa">${escaparHtml(p.resumen)}</p>
        <ul>${(p.detalles || []).map((d) => `<li>${escaparHtml(d)}</li>`).join("")}</ul>
      </article>`
    )
    .join("");
  return `
    <details class="pago-guia-contextual pago-siif-asistente" ${registrado ? "" : "open"}>
      <summary>
        Asistente de primera vez: Registro como supervisor en SIIF Nación
        ${registrado ? ' — <span class="pago-estado-badge pago-estado-badge--ok">Ya registrado</span>' : ""}
      </summary>
      <div class="pago-siif-pasos">${pasos}</div>
      <div class="acciones" style="margin-top:0.75rem;">
        <button type="button" class="boton boton--compacto" data-accion-pago="toggle-siif">
          ${registrado ? "Mostrar recordatorio de registro" : "Ya estoy registrado en SIIF"}
        </button>${enlacesInstructivos(instructivos)}
      </div>
    </details>`;
}

function renderizarGuiaHito(guia) {
  if (!guia) return "";
  const colsRol = (guia.rol_proveedor && guia.rol_proveedor.length) || (guia.rol_supervisor && guia.rol_supervisor.length)
    ? `<div class="pago-roles-grid">
        <div class="pago-rol-tarjeta pago-rol-tarjeta--proveedor">
          <h4>Qué hace el proveedor</h4>
          <ul>${(guia.rol_proveedor || []).map((a) => `<li>${escaparHtml(a)}</li>`).join("")}</ul>
        </div>
        <div class="pago-rol-tarjeta pago-rol-tarjeta--supervisor">
          <h4>Qué haces tú ahora</h4>
          <ul>${(guia.rol_supervisor || []).map((a) => `<li>${escaparHtml(a)}</li>`).join("")}</ul>
        </div>
      </div>`
    : "";
  const rutaHtml = guia.ruta_plataforma
    ? `<p class="prosa pago-ruta-plataforma"><strong>Ruta exacta:</strong> ${escaparHtml(guia.ruta_plataforma)}</p>`
    : "";
  const planBHtml = guia.nota_plan_b
    ? `<p class="prosa pago-nota-planb"><strong>Importante:</strong> ${escaparHtml(guia.nota_plan_b)}</p>`
    : "";
  return `
    <section class="pago-guia-activa region-prosa" aria-label="Guía del paso actual">
      <p class="prosa pago-guia-objetivo">${escaparHtml(guia.objetivo)}</p>
      ${rutaHtml}
      ${colsRol}
      ${planBHtml}
    </section>
    <details class="pago-guia-contextual region-prosa">
      <summary>Errores frecuentes y qué hacer si rechazan este paso</summary>
      <div class="pago-guia-grid" style="margin-top:0.55rem;">
        <div>
          <h4>Errores frecuentes</h4>
          <ul>${(guia.errores_frecuentes || []).map((e) => `<li>${escaparHtml(e)}</li>`).join("")}</ul>
        </div>
        <div>
          <h4>En caso de rechazo</h4>
          <p class="prosa">${escaparHtml(guia.que_hacer_si_rechaza)}</p>
        </div>
      </div>
    </details>`;
}

function renderizarBloqueCorreo(titulo, correo, idCopia) {
  return `
    <article class="pago-correo-tarjeta tarjeta region-prosa" style="margin-top:0.75rem;">
      <div class="tarjeta__cabeza">
        <h3>${escaparHtml(titulo)}</h3>
        <button type="button" class="boton boton--compacto" data-copiar-correo="${idCopia}">Copiar correo completo</button>
      </div>
      ${correo.para ? `<p class="prosa"><strong>Para:</strong> ${escaparHtml(correo.para)}</p>` : ""}
      <div class="pago-campo-copiable" style="margin:0.45rem 0;">
        <strong>Asunto:</strong>
        <code>${escaparHtml(correo.asunto)}</code>
        <button type="button" class="boton boton--compacto" data-copiar-texto="${escaparHtml(correo.asunto)}">Copiar asunto</button>
      </div>
      <textarea class="pago-correo-texto" readonly id="correo-cuerpo-${idCopia}">${escaparHtml(correo.cuerpo)}</textarea>
    </article>`;
}

function renderizarPaquetesSecop(resumen) {
  const { tramite, nombres_paquetes: nombres, requisitos_paquetes: reqs } = resumen;
  const tipos = [
    { codigo: "fv", titulo: "Factura (FV)", nombre: nombres.fv },
    { codigo: "gf", titulo: "Gestión financiera (GF)", nombre: nombres.gf },
    { codigo: "gc", titulo: "Gestión contractual (GC)", nombre: nombres.gc },
  ];
  const vig = tramite.vigencias || {};
  return `
    <div class="pago-form-grid" style="margin-bottom:0.75rem;">
      <label class="campo">
        <span>Fecha expedición RUT (máx. 180 días)</span>
        <input type="date" data-vigencia="fecha_rut" value="${escaparHtml(vig.fecha_rut || "")}">
      </label>
      <label class="campo">
        <span>Fecha cert. parafiscales (máx. 30 días)</span>
        <input type="date" data-vigencia="fecha_parafiscales" value="${escaparHtml(vig.fecha_parafiscales || "")}">
      </label>
      <label class="campo">
        <span>Fecha cert. bancaria (máx. 30 días)</span>
        <input type="date" data-vigencia="fecha_certificacion_bancaria" value="${escaparHtml(vig.fecha_certificacion_bancaria || "")}">
      </label>
    </div>
    <div class="pago-paquetes-grid">
      ${tipos
        .map((t) => {
          const items = (reqs || [])
            .filter((r) => r.paquete.toLowerCase() === t.codigo)
            .map((r) => {
              const badge =
                r.estado_vigencia && r.estado_vigencia !== "ok" && r.detalle_vigencia
                  ? `<span class="pago-estado-badge pago-estado-badge--${escaparHtml(r.estado_vigencia)}">${escaparHtml(r.detalle_vigencia)}</span>`
                  : r.detalle_vigencia
                    ? `<span class="pago-estado-badge">${escaparHtml(r.detalle_vigencia)}</span>`
                    : "";
              return `
                <li class="pago-req-item ${r.aplica ? "" : "pago-req-item--no-aplica"}">
                  <label class="pago-check">
                    <input type="checkbox" data-req-clave="${escaparHtml(r.clave)}" ${r.marcado ? "checked" : ""} ${r.aplica ? "" : "disabled"}>
                    <span>${r.orden}. ${escaparHtml(r.descripcion)}</span>
                  </label>
                  ${badge}
                </li>`;
            })
            .join("");
          return `
            <article class="pago-paquete-tarjeta">
              <h3>${escaparHtml(t.titulo)}</h3>
              <div class="pago-campo-copiable" style="margin:0.45rem 0;">
                <code>${escaparHtml(t.nombre)}</code>
                <button type="button" class="boton boton--compacto" data-copiar-texto="${escaparHtml(t.nombre)}">Copiar nombre</button>
              </div>
              <ul class="pago-req-lista">${items}</ul>
              <label class="campo" style="margin-top:0.6rem;">
                <span>Ensamblar PDF en orden (opcional)</span>
                <input type="file" multiple accept=".pdf" data-ensamblar-input="${t.codigo}">
              </label>
              <button type="button" class="boton boton--compacto" style="margin-top:0.4rem;" data-ensamblar-btn="${t.codigo}">
                Unir y descargar ${t.codigo.toUpperCase()}_
              </button>
            </article>`;
        })
        .join("")}
    </div>`;
}

function renderizarContenidoHito(resumen, guia, prefacturaHtml = "") {
  const { tramite, correos, plazo_siif: plazo, pendientes, total_pago: totalPago } = resumen;
  const catalogos = datosPagos.catalogos || {};
  const clave = claveContratoActual();
  const pagoId = tramite.identificador;
  const noAplicaAlmacen = tramite.naturaleza === "servicios";
  const regHito = (tramite.hitos || []).find((h) => h.codigo === hitoActivo) || {
    codigo: hitoActivo,
    estado: "pendiente",
  };
  const idxActual = ORDEN_HITOS.indexOf(hitoActivo);
  const anteriorCodigo = idxActual > 0 ? ORDEN_HITOS[idxActual - 1] : "";
  const siguienteCodigo = idxActual >= 0 && idxActual < ORDEN_HITOS.length - 1 ? ORDEN_HITOS[idxActual + 1] : "";
  const controlEstado = `
    <div class="pago-opciones-linea pago-estado-barra">
      <label class="campo">
        <span>Estado de este paso</span>
        <select data-hito-estado="${escaparHtml(hitoActivo)}">
          <option value="pendiente" ${regHito.estado === "pendiente" ? "selected" : ""}>Pendiente</option>
          <option value="en_curso" ${regHito.estado === "en_curso" ? "selected" : ""}>En curso</option>
          <option value="completado" ${regHito.estado === "completado" ? "selected" : ""}>Completado</option>
          <option value="no_aplica" ${regHito.estado === "no_aplica" ? "selected" : ""}>No aplica</option>
        </select>
      </label>
      <button type="button" class="boton boton--compacto" data-accion-pago="guardar">Guardar estado</button>
    </div>`;

  let cuerpo = "";
  if (hitoActivo === "facturacion_proveedor") {
    cuerpo = `
      ${prefacturaHtml}
      <div class="pago-subbloque region-prosa">
        <h3>Datos obligatorios para la factura electrónica</h3>
        <div class="pago-form-grid" style="margin-bottom:0.75rem;">
          <label class="campo">
            <span>Posición PCI del Centro</span>
            <input type="text" data-tramite-campo="pci" value="${escaparHtml(tramite.pci)}">
          </label>
          <label class="campo">
            <span>Número de factura</span>
            <input type="text" data-formato="comunicacion_obligacion" data-campo="numero_factura" value="${escaparHtml(tramite.comunicacion_obligacion.numero_factura)}">
          </label>
        </div>
        <p class="prosa"><strong>Cadena exacta para Notas u observaciones de la factura:</strong></p>
        <div class="pago-campo-copiable" style="margin:0.45rem 0;">
          <code>${escaparHtml(correos.cadena_observaciones_siif)}</code>
          <button type="button" class="boton boton--compacto" data-copiar-texto="${escaparHtml(correos.cadena_observaciones_siif)}">Copiar cadena</button>
        </div>
        <p class="prosa"><strong>Asunto si el proveedor envía el ZIP manualmente:</strong></p>
        <div class="pago-campo-copiable" style="margin:0.45rem 0;">
          <code>${escaparHtml(correos.asunto_envio_manual_siif)}</code>
          <button type="button" class="boton boton--compacto" data-copiar-texto="${escaparHtml(correos.asunto_envio_manual_siif)}">Copiar asunto</button>
        </div>
      </div>
      ${renderizarBloqueCorreo("Correo de instrucciones al proveedor", correos.proveedor_siif, "proveedor")}`;
  } else if (hitoActivo === "validacion_siif") {
    const claseBanner = plazo.nivel === "sin_fecha" ? "" : `pago-siif-banner--${plazo.nivel}`;
    cuerpo = `
      <div class="pago-form-grid">
        <label class="campo">
          <span>Fecha de recepción de la factura en SIIF</span>
          <input type="date" data-tramite-campo="fecha_recepcion_factura_siif" value="${escaparHtml(tramite.fecha_recepcion_factura_siif || "")}">
        </label>
        <label class="pago-check" style="margin-top:1.2rem;">
          <input type="checkbox" data-tramite-check="factura_aprobada_siif" ${tramite.factura_aprobada_siif ? "checked" : ""}>
          <span>Factura ya aprobada en SIIF Nación</span>
        </label>
      </div>
      <div class="pago-siif-banner ${claseBanner}">
        <span class="pago-estado-badge pago-estado-badge--${escaparHtml(plazo.nivel)}">Control 3 días</span>
        <p class="prosa" style="margin:0;flex:1 1 16rem;">${escaparHtml(plazo.mensaje)}</p>
      </div>
      <div class="acciones">
        <button type="button" class="boton boton--principal" data-accion-pago="guardar">Guardar y recalcular plazo</button>
        <a class="boton" href="https://validador.siifnacion.gov.co/auth/login" target="_blank" rel="noopener">Abrir validador SIIF Nación</a>
      </div>
      ${renderizarVerificacionSiif()}`;
  } else if (hitoActivo === "ingreso_almacen") {
    cuerpo = `
      ${renderizarFormularioGil010(tramite.acta_recibo, catalogos, pendientes.gil_f_010, clave, pagoId, noAplicaAlmacen)}
      ${renderizarDespuesDeAlmacen(clave)}
      ${renderizarBloqueCorreo("Correo a Almacén (ingreso de bienes)", correos.almacen, "almacen")}`;
  } else if (hitoActivo === "paquetes_secop") {
    cuerpo = `
      ${renderizarBloqueInformesGc(clave)}
      ${correos.proveedor_secop ? renderizarBloqueCorreo("Correo al proveedor tras notas de almacén (cargue FV_, GF_ y GC_ en SECOP II)", correos.proveedor_secop, "proveedor_secop") : ""}
      <h3>Lista de chequeo y ensamblado de paquetes SECOP II</h3>
      ${renderizarPaquetesSecop(resumen)}
      <h3 style="margin-top:1.2rem;">Formato GRF-F-087 — Relación de notas de entrada</h3>
      ${renderizarFormularioGrf087(tramite.relacion_almacen, catalogos, pendientes.grf_f_087, clave, pagoId)}`;
  } else if (hitoActivo === "comunicacion_obligacion") {
    cuerpo = renderizarFormularioGrf089(tramite.comunicacion_obligacion, pendientes.grf_f_089, clave, pagoId, totalPago);
  } else if (hitoActivo === "solicitud_subdireccion") {
    cuerpo = renderizarBloqueCorreo("Correo de solicitud de pago al Subdirector", correos.subdirector, "subdirector");
  }

  const navPie = `
    <div class="pago-hito-pie">
      ${anteriorCodigo ? `<button type="button" class="boton" data-hito-codigo="${anteriorCodigo}">← Paso anterior</button>` : "<span></span>"}
      <div class="acciones">
        ${siguienteCodigo
          ? `<button type="button" class="boton boton--principal" data-accion-pago="completar-y-avanzar" data-siguiente-hito="${siguienteCodigo}">Marcar paso listo y continuar →</button>`
          : `<button type="button" class="boton boton--principal" data-accion-pago="completar-hito">Marcar trámite completado</button>`}
      </div>
    </div>`;

  return `
    <section class="tarjeta pago-hito-panel">
      <div class="tarjeta__cabeza">
        <h2>${guia ? `Paso ${guia.numero} de 6: ${escaparHtml(guia.titulo)}` : "Paso de pago"}</h2>
      </div>
      ${renderizarGuiaHito(guia)}
      ${cuerpo}
      ${controlEstado}
      ${navPie}
    </section>`;
}

export function pintarPagos() {
  const contenedor = elemento("pago-contenido");
  if (!contenedor) return;
  if (!claveContratoActual()) {
    contenedor.innerHTML = `<div class="pago-vacio"><p class="prosa">Selecciona o analiza primero un contrato para gestionar sus trámites de pago.</p></div>`;
    return;
  }
  if (!datosPagos) {
    contenedor.innerHTML = `<div class="pago-vacio"><p class="prosa">Cargando trámites de pago…</p></div>`;
    return;
  }
  let registradoLocal = false;
  try {
    registradoLocal = localStorage.getItem(CLAVE_SIIF_LOCAL) === "1";
  } catch (_err) {}
  const siifRegistrado = Boolean(datosPagos.siif_registrado_supervisor || registradoLocal);
  const asistente = renderizarAsistenteSiif(
    datosPagos.catalogos || {},
    siifRegistrado,
    datosPagos.instructivos
  );
  const perfilHtml = renderizarPerfilSupervisor(datosPagos.perfil_supervisor);
  const saldoHtml = renderizarSaldoAcumulado(datosPagos.saldo_acumulado, datosPagos.modificacion_pendiente);
  const checklistHtml = renderizarChecklistAntiDevolucion(datosPagos);

  const claveActual = claveContratoActual();
  const prefacturaHtml = renderizarSeccionPrefactura(datosPagos, claveActual);
  const utilidadesHtml = `
    <div class="pago-utilidades-barra">
      <a class="boton boton--compacto" href="/api/analisis/${encodeURIComponent(claveActual)}/items.xlsx">Descargar ítems (.xlsx)</a>${enlacesInstructivos(datosPagos.instructivos)}
    </div>
    <div class="pago-secundarios">
      ${asistente}
      ${perfilHtml}
    </div>`;

  if (!datosPagos.tramites.length) {
    contenedor.innerHTML = `
      ${saldoHtml}
      ${checklistHtml}
      <section class="tarjeta pago-vacio">
        <h2>Inicia tu trámite de pago paso a paso</h2>
        <p class="prosa">Este contrato todavía no tiene trámites de pago creados. Se sugiere naturaleza <strong>${escaparHtml(datosPagos.naturaleza_sugerida)}</strong>.</p>
        <p class="prosa">Al iniciar el trámite se habilitan de inmediato los tres formatos oficiales originales: <strong>GIL-F-010 (.xlsx)</strong>, <strong>GRF-F-087 (.xlsx)</strong> y <strong>GRF-F-089 (.docx)</strong>.</p>
        <div class="acciones" style="justify-content:center;">
          <button type="button" class="boton boton--principal" data-accion-pago="nuevo">+ Iniciar primer trámite de pago</button>
        </div>
      </section>
      ${prefacturaHtml}
      ${utilidadesHtml}`;
    return;
  }

  const resumen = obtenerResumenActivo();
  const tramite = resumen.tramite;
  const pestanas = datosPagos.tramites
    .map(
      (t) => `
      <button type="button" class="pago-pestana ${t.tramite.identificador === tramite.identificador ? "pago-pestana--activa" : ""}" data-pago-id="${escaparHtml(t.tramite.identificador)}">
        Pago ${t.tramite.numero_pago} (${escaparHtml(t.tramite.mes_cobro)} ${t.tramite.anio_cobro})
      </button>`
    )
    .join("");
  const guias = (datosPagos.catalogos && datosPagos.catalogos.guias_hitos) || [];
  const navHitos = guias
    .map((g) => {
      const reg = (tramite.hitos || []).find((h) => h.codigo === g.codigo) || { estado: "pendiente" };
      const marca = reg.estado === "completado" ? "✓" : reg.estado === "no_aplica" ? "—" : String(g.numero);
      return `
        <button type="button" class="pago-hito-tab ${g.codigo === hitoActivo ? "pago-hito-tab--activa" : ""} pago-hito-tab--${escaparHtml(reg.estado)}" data-hito-codigo="${escaparHtml(g.codigo)}">
          <span class="pago-hito-tab__num">${escaparHtml(marca)}</span>
          <span class="pago-hito-tab__titulo">${escaparHtml(g.titulo)}</span>
          <span class="pago-estado-badge pago-estado-badge--${escaparHtml(reg.estado)}">${escaparHtml(reg.estado.replace("_", " "))}</span>
        </button>`;
    })
    .join("");
  const guiaActiva = guias.find((g) => g.codigo === hitoActivo) || guias[0];
  const meses = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"];

  contenedor.innerHTML = `
    <section class="tarjeta pago-cabecera">
      <div class="pago-selector-fila">
        <div class="pago-pestanas">${pestanas}</div>
        <button type="button" class="boton boton--principal boton--compacto" data-accion-pago="nuevo">+ Nuevo pago</button>
        <button type="button" class="boton boton--compacto" data-accion-pago="eliminar">Eliminar pago</button>
      </div>
      <details class="pago-guia-contextual pago-config-detalle">
        <summary>Configuración del pago y fuentes (${escaparHtml(tramite.naturaleza)} · ${escaparHtml(tramite.tipo_pago)} · ${escaparHtml(tramite.mes_cobro)} ${tramite.anio_cobro})</summary>
        <div style="margin-top:0.65rem;">
          ${renderizarFuentesTramite(tramite, datosPagos.facturas_expediente, datosPagos.recibidas_entrega)}
          <div class="pago-meta-grid">
            <label class="campo">
              <span>Naturaleza del contrato</span>
              <select data-tramite-campo="naturaleza">
                <option value="bienes" ${tramite.naturaleza === "bienes" ? "selected" : ""}>Bienes</option>
                <option value="servicios" ${tramite.naturaleza === "servicios" ? "selected" : ""}>Servicios</option>
                <option value="mixto" ${tramite.naturaleza === "mixto" ? "selected" : ""}>Mixto</option>
              </select>
            </label>
            <label class="campo">
              <span>Tipo de pago</span>
              <select data-tramite-campo="tipo_pago">
                <option value="parcial" ${tramite.tipo_pago === "parcial" ? "selected" : ""}>Parcial</option>
                <option value="total" ${tramite.tipo_pago === "total" ? "selected" : ""}>Total</option>
              </select>
            </label>
            <label class="campo">
              <span>Mes de cobro</span>
              <select data-tramite-campo="mes_cobro">
                ${meses.map((m) => `<option value="${m}" ${tramite.mes_cobro === m ? "selected" : ""}>${m}</option>`).join("")}
              </select>
            </label>
            <label class="campo">
              <span>Año de cobro</span>
              <input type="number" data-tramite-campo="anio_cobro" value="${escaparHtml(tramite.anio_cobro)}">
            </label>
          </div>
          <div class="pago-opciones-linea">
            <label class="pago-check"><input type="checkbox" data-tramite-check="es_primer_desembolso" ${tramite.es_primer_desembolso ? "checked" : ""}><span>Primer desembolso</span></label>
            <label class="pago-check"><input type="checkbox" data-tramite-check="incluye_modificacion" ${tramite.incluye_modificacion ? "checked" : ""}><span>Incluye modificación / cambio de cuenta</span></label>
            <label class="pago-check"><input type="checkbox" data-tramite-check="es_persona_juridica" ${tramite.es_persona_juridica ? "checked" : ""}><span>Persona jurídica</span></label>
          </div>
        </div>
      </details>
    </section>
    ${renderizarPanelFaltantes(resumen, datosPagos.catalogos || {})}
    ${saldoHtml}
    ${renderizarPanelFormatosOficiales(resumen, claveActual)}
    ${renderizarFlujoRoles()}
    <nav class="pago-hitos-nav" aria-label="Pasos del trámite de pago">${navHitos}</nav>
    ${renderizarContenidoHito(resumen, guiaActiva, prefacturaHtml)}
    <details class="pago-guia-contextual pago-config-detalle" style="margin-top:0.85rem;">
      <summary>Control previo para evitar devoluciones</summary>
      <div style="margin-top:0.65rem;">${checklistHtml}</div>
    </details>
    ${utilidadesHtml}
  `;
  marcarCamposPendientes(contenedor, resumen.completitud.faltantes);
}

async function ensamblarPdf(tipo) {
  const clave = claveContratoActual();
  const resumen = obtenerResumenActivo();
  if (!clave || !resumen) return;
  const input = document.querySelector(`[data-ensamblar-input="${tipo}"]`);
  if (!input || !input.files || !input.files.length) {
    mostrarAviso("aviso-pago", "Selecciona uno o más archivos PDF en el orden deseado.");
    return;
  }
  const fd = new FormData();
  for (const archivo of input.files) {
    fd.append("archivos", archivo);
  }
  const resp = await fetch(
    `/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(resumen.tramite.identificador)}/ensamblar-pdf/${tipo}`,
    { method: "POST", body: fd }
  );
  if (!resp.ok) {
    mostrarAviso("aviso-pago", "No se pudo ensamblar el paquete PDF. Verifica que sean PDF válidos.");
    return;
  }
  const disp = resp.headers.get("Content-Disposition") || "";
  const coincUtf8 = disp.match(/filename\*=UTF-8''([^;]+)/);
  const coinc = disp.match(/filename="([^"]+)"/);
  const nombre = coincUtf8
    ? decodeURIComponent(coincUtf8[1])
    : coinc
      ? coinc[1]
      : `${tipo.toUpperCase()}_paquete.pdf`;
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nombre;
  a.click();
  URL.revokeObjectURL(url);
  mostrarAviso("aviso-pago", `Paquete ${nombre} ensamblado y descargado.`);
}

export function conectarEventosPagos() {
  if (eventosConectados) return;
  const contenedor = elemento("pago-contenido");
  if (!contenedor) return;
  eventosConectados = true;

  contenedor.addEventListener("input", (ev) => {
    const resumen = obtenerResumenActivo();
    if (!resumen) return;
    aplicarEdicionCampoFormato(resumen.tramite, ev.target);
  });

  contenedor.addEventListener("change", (ev) => {
    if (ev.target && (ev.target.dataset.pfCampo || ev.target.dataset.pfItemIdx !== undefined)) {
      manejarAccionPrefactura(ev, {
        obtenerClave: claveContratoActual,
        datosPagos,
        actualizarLista: (lista) => {
          if (datosPagos) datosPagos.validaciones_prefactura = lista;
        },
        repintar: pintarPagos,
      });
      return;
    }
    const resumen = obtenerResumenActivo();
    if (!resumen) return;
    const t = resumen.tramite;
    const el = ev.target;
    if (el.dataset.tramiteCampo) {
      t[el.dataset.tramiteCampo] = el.dataset.tramiteCampo === "anio_cobro" ? Number(el.value) : el.value;
      if (["naturaleza", "tipo_pago", "mes_cobro"].includes(el.dataset.tramiteCampo)) guardarPagoActual({ silencioso: true });
    } else if (el.dataset.tramiteCheck) {
      t[el.dataset.tramiteCheck] = el.checked;
      guardarPagoActual({ silencioso: true });
    } else if (el.dataset.vigencia) {
      t.vigencias[el.dataset.vigencia] = el.value || null;
      guardarPagoActual({ silencioso: true });
    } else if (el.dataset.reqClave) {
      const set = new Set(t.checklist_paquetes || []);
      if (el.checked) set.add(el.dataset.reqClave);
      else set.delete(el.dataset.reqClave);
      t.checklist_paquetes = Array.from(set);
      guardarPagoActual({ silencioso: true });
    } else if (el.dataset.hitoEstado) {
      const item = (t.hitos || []).find((h) => h.codigo === el.dataset.hitoEstado);
      if (item) item.estado = el.value;
    } else {
      aplicarEdicionCampoFormato(t, el);
    }
  });

  contenedor.addEventListener("click", (ev) => {
    const enlaceDescarga = ev.target.closest("a[data-descarga-directa], a[data-descarga-formato]");
    if (enlaceDescarga) {
      ev.preventDefault();
      const codigo = enlaceDescarga.dataset.descargaDirecta || enlaceDescarga.dataset.descargaFormato;
      if (codigo) descargarFormatoSincronizado(codigo);
      return;
    }
    const btn = ev.target.closest("button");
    if (!btn) return;
    if (btn.dataset.datoConfirmar) {
      confirmarDato(btn.dataset.datoConfirmar);
      return;
    }
    if (btn.dataset.datoSugerencia) {
      usarSugerencia(btn.dataset.datoSugerencia);
      return;
    }
    if (btn.dataset.datoIr) {
      abrirFormatoPago(btn.dataset.datoIr);
      return;
    }
    if (btn.dataset.irFormato) {
      abrirFormatoPago(btn.dataset.irFormato);
      return;
    }
    if (btn.dataset.pfAccion || btn.dataset.pfSeleccionar || btn.dataset.pfEliminarItem !== undefined) {
      const ctxPref = Object.assign({}, datosPagos || {}, {
        tramiteActivoId: pagoActivoId,
        onAplicarAPago: async (data) => {
          datosPagos = data;
          if (data.tramite_aplicado_id) pagoActivoId = data.tramite_aplicado_id;
          hitoActivo = "validacion_siif";
          if (data.informe_sincronizado) await refrescarInformeEnMemoria(claveContratoActual());
          pintarPagos();
          actualizarInsigniaMenu();
        },
      });
      manejarAccionPrefactura(ev, {
        obtenerClave: claveContratoActual,
        datosPagos: ctxPref,
        actualizarLista: (lista) => {
          if (datosPagos) datosPagos.validaciones_prefactura = lista;
        },
        repintar: pintarPagos,
      });
      return;
    }
    if (btn.dataset.pagoId) {
      pagoActivoId = btn.dataset.pagoId;
      pintarPagos();
      return;
    }
    if (btn.dataset.hitoCodigo) {
      hitoActivo = btn.dataset.hitoCodigo;
      pintarPagos();
      return;
    }
    if (btn.dataset.copiarTexto) {
      copiarTexto(btn.dataset.copiarTexto, "Copiado al portapapeles.");
      return;
    }
    if (btn.dataset.copiarCorreo) {
      const ta = elemento(`correo-cuerpo-${btn.dataset.copiarCorreo}`);
      if (ta) copiarTexto(ta.value, "Correo completo copiado al portapapeles.");
      return;
    }
    if (btn.dataset.ensamblarBtn) {
      ensamblarPdf(btn.dataset.ensamblarBtn);
      return;
    }
    const resumen = obtenerResumenActivo();
    if (btn.dataset.eliminarNota !== undefined && resumen) {
      resumen.tramite.relacion_almacen.notas.splice(Number(btn.dataset.eliminarNota), 1);
      pintarPagos();
      return;
    }
    if (btn.dataset.eliminarRp !== undefined && resumen) {
      resumen.tramite.comunicacion_obligacion.filas_rp.splice(Number(btn.dataset.eliminarRp), 1);
      pintarPagos();
      return;
    }
    const accion = btn.dataset.accionPago;
    if (accion === "nuevo") crearNuevoPago();
    else if (accion === "aceptar-adicion-modal") {
      const mod = datosPagos && datosPagos.modificacion_pendiente;
      abrirModalAdicionDesdePago(mod ? mod.valor : "", mod ? mod.nombre : "");
    }
    else if (accion === "ir-formalizar-adicion") irABloqueInforme("bloque-modificacion", "#boton-mod-formalizar");
    else if (accion === "completar-y-avanzar" && resumen) {
      const item = (resumen.tramite.hitos || []).find((h) => h.codigo === hitoActivo);
      if (item && item.estado !== "no_aplica") item.estado = "completado";
      hitoActivo = btn.dataset.siguienteHito || hitoActivo;
      guardarPagoActual({ silencioso: true });
    }
    else if (accion === "completar-hito" && resumen) {
      const item = (resumen.tramite.hitos || []).find((h) => h.codigo === hitoActivo);
      if (item) item.estado = "completado";
      guardarPagoActual();
    }
    else if (accion === "ir-entrega") mostrarVista("vista-entrega");
    else if (accion === "ir-garantias") irABloqueInforme("bloque-garantias");
    else if (accion === "ir-informe") irABloqueInforme("bloque-aspectos");
    else if (accion === "descargar-informe-final") descargarInformeContrato("final");
    else if (accion === "descargar-informe-adicion") descargarInformeContrato("adicion");
    else if (accion === "guardar") guardarPagoActual();
    else if (accion === "completar") completarDesdeExpediente();
    else if (accion === "descargar-todos") descargarTodosLosFormatos();
    else if (accion === "eliminar") eliminarPagoActual();
    else if (accion === "guardar-perfil") guardarPerfilSupervisor();
    else if (accion === "aplicar-fuentes") aplicarFuentesPago();
    else if (accion === "toggle-siif") {
      const actual = Boolean(datosPagos && datosPagos.siif_registrado_supervisor);
      marcarSiifRegistrado(!actual);
    } else if (accion === "agregar-nota" && resumen) {
      const clavePci = (datosPagos.catalogos && datosPagos.catalogos.datos_cgao && datosPagos.catalogos.datos_cgao.clave_pci_grf087) || "";
      resumen.tramite.relacion_almacen.notas.push(proponerNota(resumen.tramite, clavePci));
      pintarPagos();
    } else if (accion === "agregar-rp" && resumen) {
      resumen.tramite.comunicacion_obligacion.filas_rp.push({
        dependencia: "",
        posicion_gasto: "",
        fuente: "",
        recurso: "",
        situacion: "CSF",
        valor_pac: "0",
      });
      pintarPagos();
    }
  });
}
