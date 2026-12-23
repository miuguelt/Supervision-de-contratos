/* Módulo autorizacion_pago.js — Paso 7: Autorización de pago. */

import { elemento, estado, mostrarAviso } from "./estado.js";
import { mostrarVista } from "./navegacion.js";
import { escaparHtml } from "./pago_formatos.js";

let datosAut = null;
let pagoActivoId = "";
let eventosConectados = false;
let cargando = false;

function claveContratoActual() {
  if (typeof estado.analisis === "string" && estado.analisis) return estado.analisis;
  return (estado.analisis && estado.analisis.identificador) || estado.borradorId || "";
}

function formatearMoneda(valor) {
  const num = Number(valor);
  if (!Number.isFinite(num)) return "—";
  return num.toLocaleString("es-CO", {
    style: "currency",
    currency: "COP",
    maximumFractionDigits: 2,
  });
}

function actualizarInsigniaMenu() {
  const enlace = elemento("menu-enlace-autorizacion");
  const insignia = elemento("menu-conteo-autorizacion");
  const hayContrato = Boolean(claveContratoActual());
  if (enlace) enlace.setAttribute("aria-disabled", String(!hayContrato));
  if (!insignia) return;
  const diag = datosAut && datosAut.diagnostico;
  if (!diag) {
    insignia.hidden = true;
    return;
  }
  insignia.hidden = false;
  insignia.textContent = `${diag.listos_total}/${diag.exigidos_total}`;
}

function copiarTexto(texto, okMsg) {
  if (!navigator.clipboard) {
    mostrarAviso("aviso-autorizacion-pago", "Selecciona y copia el texto manualmente.");
    return;
  }
  navigator.clipboard.writeText(texto).then(
    () => mostrarAviso("aviso-autorizacion-pago", okMsg || "Copiado al portapapeles."),
    () => mostrarAviso("aviso-autorizacion-pago", "No se pudo copiar automáticamente.", true)
  );
}

function resumenPaginas(fuente) {
  const pags = fuente.paginas || [];
  if (!pags.length) return "";
  if (pags.length === 1) return `pág. ${pags[0]}`;
  const min = pags[0];
  const max = pags[pags.length - 1];
  return pags.length === max - min + 1 ? `págs. ${min}–${max}` : `${pags.length} págs.`;
}

function renderizarCargando() {
  return `
    <div class="aut-pago-estado-vacio region-prosa" role="status" aria-live="polite">
      <p class="aut-pago-vacio-titulo">Revisando documentos del expediente…</p>
      <p class="prosa">Se están verificando los soportes cargados, las alertas cruzadas y el correo de autorización.</p>
    </div>`;
}

function renderizarSinContrato() {
  return `
    <div class="aut-pago-estado-vacio region-prosa">
      <p class="aut-pago-vacio-titulo">Selecciona o analiza un contrato</p>
      <p class="prosa">Abre un contrato en «Mis contratos» o completa los Pasos 1 a 6 para preparar su autorización de pago.</p>
    </div>`;
}

function renderizarSinPagos() {
  return `
    <div class="aut-pago-estado-vacio region-prosa">
      <p class="aut-pago-vacio-titulo">Todavía no hay trámites de pago registrados</p>
      <p class="prosa">Puedes crear el Pago 1 ahora mismo con los datos del contrato o configurarlo primero en el Paso 6.</p>
      <div class="acciones">
        <button type="button" class="boton boton--principal" data-aut-accion="iniciar-pago">Iniciar autorización del Pago 1</button>
        <button type="button" class="boton" data-aut-accion="ir-pago">Ir al Paso 6 (Pago)</button>
      </div>
    </div>`;
}

function renderizarConfiguracion(cfg) {
  const c = cfg || {};
  return `
    <details class="tarjeta aut-pago-seccion aut-pago-config region-prosa">
      <summary class="tarjeta__titulo-grupo" style="cursor:pointer;">
        <strong>Destinatarios de correo del Centro</strong>
      </summary>
      <p class="prosa">Estos nombres y correos se usan en la solicitud a Subdirección y en el borrador de autorización hacia Recursos Financieros.</p>
      <div class="aut-pago-config-grid">
        <div class="aut-pago-campo">
          <label for="aut-nombre-sub">Nombre de Subdirección u ordenador del gasto</label>
          <input id="aut-nombre-sub" type="text" data-aut-cfg="nombre_subdireccion" value="${escaparHtml(c.nombre_subdireccion || "")}" placeholder="Ej.: Subdirección de Centro">
        </div>
        <div class="aut-pago-campo">
          <label for="aut-correo-sub">Correo de Subdirección</label>
          <input id="aut-correo-sub" type="email" data-aut-cfg="correo_subdireccion" value="${escaparHtml(c.correo_subdireccion || "")}" placeholder="subdireccion@sena.edu.co">
        </div>
        <div class="aut-pago-campo">
          <label for="aut-nombre-rf">Nombre del grupo de Recursos Financieros</label>
          <input id="aut-nombre-rf" type="text" data-aut-cfg="nombre_recursos_financieros" value="${escaparHtml(c.nombre_recursos_financieros || "Grupo de Recursos Financieros")}">
        </div>
        <div class="aut-pago-campo">
          <label for="aut-correo-rf">Correo de Recursos Financieros</label>
          <input id="aut-correo-rf" type="email" data-aut-cfg="correo_recursos_financieros" value="${escaparHtml(c.correo_recursos_financieros || "")}" placeholder="financiera@sena.edu.co">
        </div>
      </div>
      <div class="acciones" style="margin-top:0.75rem;">
        <button type="button" class="boton boton--compacto" data-aut-accion="guardar-config">Guardar destinatarios</button>
      </div>
    </details>`;
}

function renderizarAlertas(alertas) {
  if (!alertas || !alertas.length) return "";
  const items = alertas
    .map(
      (a) => `
      <li class="aut-pago-alerta aut-pago-alerta--${escaparHtml(a.severidad)}">
        <p class="aut-pago-alerta__titulo">${escaparHtml(a.titulo)}</p>
        <p class="prosa" style="margin:0;">${escaparHtml(a.detalle)}${a.documentos && a.documentos.length ? ` <em>(${escaparHtml(a.documentos.join(" · "))})</em>` : ""}</p>
      </li>`
    )
    .join("");
  return `
    <section class="tarjeta aut-pago-seccion aut-pago-alertas region-prosa" aria-label="Alertas de revisión cruzada">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Revisión cruzada antes de radicar (${alertas.length})</h3>
        </div>
      </div>
      <p class="prosa">Revisa estas diferencias antes de enviar. Puedes descargar el paquete como borrador mientras las corriges.</p>
      <ul class="aut-pago-alerta-lista">${items}</ul>
    </section>`;
}

function botonBorrador(def, clave, pagoId) {
  if (!def.borrador_codigo) return "";
  if (def.borrador_codigo === "gccon-f-031") {
    return `<button type="button" class="boton boton--compacto" data-aut-accion="bajar-gccon" data-clave="${escaparHtml(clave)}">Descargar borrador GCCON-F-031</button>`;
  }
  return `<a class="boton boton--compacto" href="/api/analisis/${encodeURIComponent(clave)}/pagos/${encodeURIComponent(pagoId)}/formato/${encodeURIComponent(def.borrador_codigo)}">Descargar borrador ${escaparHtml(def.borrador_codigo.toUpperCase())}</a>`;
}

function renderizarFaltantes(faltantes, clave, pagoId) {
  const bloqueMultiple = `
    <div class="aut-pago-dropzone" id="aut-pago-dropzone">
      <div>
        <strong>Subir varios soportes o un PDF combinado</strong>
        <p class="prosa" style="margin:0.2rem 0 0;">El sistema clasifica cada archivo, lo guarda en el repositorio del contrato sin duplicar por huella y completa solo campos vacíos en los demás pasos.</p>
      </div>
      <label class="boton boton--compacto aut-pago-archivo-label">
        Elegir archivos PDF
        <input type="file" accept=".pdf,application/pdf" multiple class="aut-pago-oculto" data-aut-input-multiple="1">
      </label>
    </div>`;

  if (!faltantes || !faltantes.length) {
    return `
      <section class="tarjeta aut-pago-seccion aut-pago-faltantes region-prosa" aria-label="Documentos faltantes">
        <div class="tarjeta__cabeza">
          <div class="tarjeta__titulo-grupo">
            <h3>Todos los documentos exigidos están en el repositorio</h3>
          </div>
        </div>
        <p class="prosa">Ya puedes armar y descargar el paquete completo. Si necesitas sumar un soporte adicional o reemplazar una versión firmada, úsalo aquí abajo.</p>
        ${bloqueMultiple}
      </section>`;
  }

  const tarjetas = faltantes
    .map((item) => {
      const def = item.definicion;
      return `
        <li class="aut-pago-faltante">
          <div class="aut-pago-faltante__info">
            <span class="aut-pago-grupo-etiqueta">${escaparHtml(def.grupo.toUpperCase())}</span>
            <strong>${escaparHtml(def.titulo)}</strong>
            <p class="prosa" style="margin:0.2rem 0 0;">${escaparHtml(def.descripcion)}</p>
          </div>
          <div class="aut-pago-faltante__acciones">
            ${botonBorrador(def, clave, pagoId)}
            <label class="boton boton--principal boton--compacto aut-pago-archivo-label">
              Subir PDF
              <input type="file" accept=".pdf,application/pdf" multiple class="aut-pago-oculto" data-aut-input-rol="${escaparHtml(def.rol)}">
            </label>
          </div>
        </li>`;
    })
    .join("");

  return `
    <section class="tarjeta aut-pago-seccion aut-pago-faltantes region-prosa" aria-label="Documentos que faltan">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Solo falta subir (${faltantes.length})</h3>
        </div>
      </div>
      <p class="prosa">Los demás documentos ya están guardados en el repositorio del contrato. Sube únicamente lo que aparece en esta lista.</p>
      <ul class="aut-pago-faltantes-lista">${tarjetas}</ul>
      ${bloqueMultiple}
    </section>`;
}

function renderizarIncluidos(cubiertos) {
  if (!cubiertos || !cubiertos.length) return "";
  const filas = cubiertos
    .map((item) => {
      const def = item.definicion;
      const detalleFuentes = (item.fuentes || [])
        .map((f) => `${f.archivo}${resumenPaginas(f) ? ` (${resumenPaginas(f)})` : ""}`)
        .join(", ");
      return `
        <li class="aut-pago-incluido">
          <div>
            <span class="aut-pago-grupo-etiqueta">${escaparHtml(def.grupo.toUpperCase())}</span>
            <strong>${escaparHtml(def.titulo)}</strong>
            <div class="aut-pago-incluido__meta">${escaparHtml(detalleFuentes)}</div>
          </div>
          <label class="boton boton--compacto aut-pago-archivo-label">
            Reemplazar
            <input type="file" accept=".pdf,application/pdf" class="aut-pago-oculto" data-aut-input-rol="${escaparHtml(def.rol)}">
          </label>
        </li>`;
    })
    .join("");
  return `
    <details class="tarjeta aut-pago-seccion aut-pago-incluidos region-prosa">
      <summary class="tarjeta__titulo-grupo" style="cursor:pointer;">
        <strong>Ver documentos ya incluidos (${cubiertos.length})</strong>
      </summary>
      <ul class="aut-pago-incluidos-lista">${filas}</ul>
    </details>`;
}

function renderizarCorreos(correos, clave, pagoId) {
  const s = correos.solicitud_supervisor;
  const a = correos.autorizacion_subdireccion;
  return `
    <section class="tarjeta aut-pago-seccion aut-pago-correos region-prosa" aria-label="Correo de solicitud y autorización">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Correo de solicitud y autorización</h3>
        </div>
        <div class="acciones">
          <button type="button" class="boton boton--compacto" data-aut-copiar="asunto">Copiar asunto</button>
          <a class="boton boton--compacto" href="/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago/${encodeURIComponent(pagoId)}/descargar/correo-docx">Descargar Word</a>
        </div>
      </div>
      <p class="prosa"><strong>Asunto:</strong> ${escaparHtml(correos.asunto_estandar)}</p>
      <div class="aut-pago-correos-grid">
        <div>
          <h4>1. Solicitud del supervisor</h4>
          <p class="aut-pago-incluido__meta">Para: ${escaparHtml(s.para || "Configurar arriba")}</p>
          <pre class="aut-pago-correo-pre">${escaparHtml(s.cuerpo)}</pre>
          <button type="button" class="boton boton--compacto" data-aut-copiar="solicitud">Copiar solicitud</button>
        </div>
        <div>
          <h4>2. Borrador de autorización</h4>
          <p class="aut-pago-incluido__meta">Para: ${escaparHtml(a.para || "Configurar arriba")}</p>
          <pre class="aut-pago-correo-pre">${escaparHtml(a.cuerpo)}</pre>
          <button type="button" class="boton boton--compacto" data-aut-copiar="autorizacion">Copiar autorización</button>
        </div>
      </div>
    </section>`;
}

function renderizarDescargas(clave, pagoId, diag, nombres) {
  const base = `/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago/${encodeURIComponent(pagoId)}`;
  const etiquetaZip = diag.es_borrador
    ? "Descargar paquete completo (.zip · borrador)"
    : "Descargar paquete completo (.zip)";
  return `
    <section class="tarjeta aut-pago-seccion aut-pago-descargas region-prosa" aria-label="Descargas del paquete de autorización">
      <div class="tarjeta__cabeza">
        <div class="tarjeta__titulo-grupo">
          <h3>Paquete listo para radicar</h3>
        </div>
      </div>
      <p class="prosa">
        El archivo <code>.zip</code> reúne <code>${escaparHtml(nombres.fv)}</code>,
        <code>${escaparHtml(nombres.gf)}</code>, <code>${escaparHtml(nombres.gc)}</code>,
        el formato <strong>GRF-F-089</strong>, el correo en Word y texto, y el resumen de estado.
      </p>
      <div class="acciones">
        <a class="boton boton--principal" href="${base}/paquete.zip">${etiquetaZip}</a>
        <a class="boton boton--compacto" href="${base}/descargar/fv">PDF FV_</a>
        <a class="boton boton--compacto" href="${base}/descargar/gf">PDF GF_</a>
        <a class="boton boton--compacto" href="${base}/descargar/gc">PDF GC_</a>
        <a class="boton boton--compacto" href="${base}/descargar/grf-f-089">GRF-F-089 (.docx)</a>
        <a class="boton boton--compacto" href="${base}/descargar/correo-txt">Correo (.txt)</a>
      </div>
    </section>`;
}

function pintarAutorizacion() {
  const contenedor = elemento("autorizacion-pago-contenido");
  if (!contenedor) return;
  if (cargando) {
    contenedor.innerHTML = renderizarCargando();
    return;
  }
  const clave = claveContratoActual();
  if (!clave) {
    contenedor.innerHTML = renderizarSinContrato();
    return;
  }
  if (!datosAut || !datosAut.diagnostico) {
    contenedor.innerHTML = renderizarSinPagos();
    return;
  }

  const diag = datosAut.diagnostico;
  const tramites = datosAut.tramites_resumen || [];
  const selector = tramites
    .map(
      (t) =>
        `<button type="button" class="boton boton--compacto ${t.identificador === datosAut.pago_id ? "boton--principal" : ""}" data-aut-pago-id="${escaparHtml(t.identificador)}">Pago ${t.numero_pago}${t.numero_factura ? ` · ${escaparHtml(t.numero_factura)}` : ""}</button>`
    )
    .join("");

  const kpis = `
    <div class="aut-pago-kpis">
      <div class="aut-pago-kpi ${diag.es_borrador ? "aut-pago-kpi--borrador" : "aut-pago-kpi--listo"}">
        <span class="aut-pago-kpi__rotulo">Estado del paquete</span>
        <strong class="aut-pago-kpi__valor">${diag.es_borrador ? "Borrador" : "Listo"}</strong>
      </div>
      <div class="aut-pago-kpi">
        <span class="aut-pago-kpi__rotulo">Documentos exigidos</span>
        <strong class="aut-pago-kpi__valor">${diag.listos_total} de ${diag.exigidos_total}</strong>
      </div>
      <div class="aut-pago-kpi">
        <span class="aut-pago-kpi__rotulo">Alertas de revisión</span>
        <strong class="aut-pago-kpi__valor">${diag.alertas.length}</strong>
      </div>
      <div class="aut-pago-kpi">
        <span class="aut-pago-kpi__rotulo">Valor del pago</span>
        <strong class="aut-pago-kpi__valor">${formatearMoneda(datosAut.total_pago)}</strong>
      </div>
    </div>`;

  contenedor.innerHTML = `
    <div class="aut-pago-barra-top">
      <div class="aut-pago-selector">${selector}</div>
      <div class="acciones">
        <button type="button" class="boton boton--compacto" data-aut-accion="actualizar">Volver a verificar</button>
        <button type="button" class="boton boton--compacto" data-aut-accion="ir-pago">Editar datos en Paso 6</button>
      </div>
    </div>
    ${kpis}
    ${renderizarDescargas(clave, datosAut.pago_id, diag, datosAut.nombres_paquetes)}
    ${renderizarAlertas(diag.alertas)}
    ${renderizarFaltantes(diag.faltantes, clave, datosAut.pago_id)}
    ${renderizarIncluidos(diag.cubiertos)}
    ${renderizarCorreos(diag.correos, clave, datosAut.pago_id)}
    ${renderizarConfiguracion(datosAut.configuracion_autorizacion)}`;
}

export async function cargarAutorizacionPago({ silencioso = false, pagoId = "" } = {}) {
  const clave = claveContratoActual();
  if (!clave) {
    datosAut = null;
    pintarAutorizacion();
    actualizarInsigniaMenu();
    return;
  }
  const destino = pagoId || pagoActivoId;
  cargando = !silencioso;
  if (cargando) pintarAutorizacion();
  try {
    const query = destino ? `?pago_id=${encodeURIComponent(destino)}` : "";
    const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago${query}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    datosAut = await resp.json();
    pagoActivoId = datosAut.pago_id || "";
    cargando = false;
    pintarAutorizacion();
    actualizarInsigniaMenu();
  } catch (err) {
    cargando = false;
    pintarAutorizacion();
    if (!silencioso) {
      mostrarAviso("aviso-autorizacion-pago", `No se pudo cargar la autorización de pago: ${err.message}`, true);
    }
  }
}

async function iniciarPagoDesdeAutorizacion() {
  const clave = claveContratoActual();
  if (!clave) return;
  cargando = true;
  pintarAutorizacion();
  mostrarAviso("aviso-autorizacion-pago", "Preparando el Pago 1 y revisando los PDF del expediente…");
  const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago/iniciar`, {
    method: "POST",
  });
  cargando = false;
  if (!resp.ok) {
    pintarAutorizacion();
    mostrarAviso("aviso-autorizacion-pago", "No se pudo iniciar el trámite de pago.", true);
    return;
  }
  datosAut = await resp.json();
  pagoActivoId = datosAut.pago_id || "";
  pintarAutorizacion();
  actualizarInsigniaMenu();
  mostrarAviso("aviso-autorizacion-pago", "Pago 1 iniciado con los datos del expediente.");
}

async function guardarConfiguracion() {
  const clave = claveContratoActual();
  if (!clave) return;
  const leer = (campo) => {
    const nodo = document.querySelector(`[data-aut-cfg="${campo}"]`);
    return nodo ? nodo.value.trim() : "";
  };
  const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago/configuracion`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      pago_id: pagoActivoId,
      nombre_subdireccion: leer("nombre_subdireccion"),
      correo_subdireccion: leer("correo_subdireccion"),
      nombre_recursos_financieros: leer("nombre_recursos_financieros"),
      correo_recursos_financieros: leer("correo_recursos_financieros"),
    }),
  });
  if (!resp.ok) {
    mostrarAviso("aviso-autorizacion-pago", "No se pudieron guardar los destinatarios.", true);
    return;
  }
  datosAut = await resp.json();
  pintarAutorizacion();
  mostrarAviso("aviso-autorizacion-pago", "Destinatarios guardados y correo actualizado.");
}

async function subirArchivos(files, rol = "") {
  const clave = claveContratoActual();
  if (!clave || !pagoActivoId || !files || !files.length) return;
  const form = new FormData();
  for (const file of files) {
    form.append("archivos", file);
  }
  const query = rol ? `?rol=${encodeURIComponent(rol)}` : "";
  mostrarAviso("aviso-autorizacion-pago", "Cargando al repositorio y verificando datos…");
  const resp = await fetch(
    `/api/analisis/${encodeURIComponent(clave)}/autorizacion-pago/${encodeURIComponent(pagoActivoId)}/documentos${query}`,
    { method: "POST", body: form }
  );
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    mostrarAviso("aviso-autorizacion-pago", err.detail || "No se pudo subir el documento.", true);
    return;
  }
  datosAut = await resp.json();
  pintarAutorizacion();
  actualizarInsigniaMenu();
  const extra = datosAut.notas_agregadas > 0
    ? ` Se extrajeron ${datosAut.notas_agregadas} nota(s) de entrada para GRF-F-087.`
    : "";
  mostrarAviso("aviso-autorizacion-pago", `${datosAut.mensaje || "Documentos actualizados."}${extra}`);
}

async function bajarGccon(clave) {
  const resp = await fetch(`/api/analisis/${encodeURIComponent(clave)}/informe.docx?tipo=final`, {
    method: "POST",
  });
  if (!resp.ok) {
    mostrarAviso("aviso-autorizacion-pago", "No se pudo generar el borrador GCCON-F-031.", true);
    return;
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "GCCON-F-031_borrador.docx";
  a.click();
  URL.revokeObjectURL(url);
  mostrarAviso("aviso-autorizacion-pago", "Borrador GCCON-F-031 descargado.");
}

export function conectarEventosAutorizacionPago() {
  if (eventosConectados) return;
  eventosConectados = true;
  const contenedor = elemento("autorizacion-pago-contenido");
  if (!contenedor) return;

  contenedor.addEventListener("click", (e) => {
    const btnPago = e.target.closest("[data-aut-pago-id]");
    if (btnPago) {
      pagoActivoId = btnPago.dataset.autPagoId;
      cargarAutorizacionPago({ pagoId: pagoActivoId });
      return;
    }
    const btnCopiar = e.target.closest("[data-aut-copiar]");
    if (btnCopiar && datosAut && datosAut.diagnostico) {
      const c = datosAut.diagnostico.correos;
      const tipo = btnCopiar.dataset.autCopiar;
      if (tipo === "asunto") copiarTexto(c.asunto_estandar, "Asunto copiado.");
      if (tipo === "solicitud") copiarTexto(c.solicitud_supervisor.cuerpo, "Solicitud copiada.");
      if (tipo === "autorizacion") copiarTexto(c.autorizacion_subdireccion.cuerpo, "Autorización copiada.");
      return;
    }
    const btn = e.target.closest("[data-aut-accion]");
    if (!btn) return;
    const accion = btn.dataset.autAccion;
    if (accion === "iniciar-pago") iniciarPagoDesdeAutorizacion();
    if (accion === "ir-pago") mostrarVista("vista-pago");
    if (accion === "actualizar") cargarAutorizacionPago({ pagoId: pagoActivoId });
    if (accion === "guardar-config") guardarConfiguracion();
    if (accion === "bajar-gccon") bajarGccon(btn.dataset.clave || claveContratoActual());
  });

  contenedor.addEventListener("change", (e) => {
    const inputRol = e.target.closest("[data-aut-input-rol]");
    if (inputRol && inputRol.files && inputRol.files.length) {
      subirArchivos(inputRol.files, inputRol.dataset.autInputRol);
      inputRol.value = "";
      return;
    }
    const inputMultiple = e.target.closest("[data-aut-input-multiple]");
    if (inputMultiple && inputMultiple.files && inputMultiple.files.length) {
      subirArchivos(inputMultiple.files, "");
      inputMultiple.value = "";
    }
  });

  contenedor.addEventListener("dragover", (e) => {
    const zona = e.target.closest("#aut-pago-dropzone");
    if (!zona) return;
    e.preventDefault();
    zona.classList.add("aut-pago-dropzone--activa");
  });

  contenedor.addEventListener("dragleave", (e) => {
    const zona = e.target.closest("#aut-pago-dropzone");
    if (!zona) return;
    zona.classList.remove("aut-pago-dropzone--activa");
  });

  contenedor.addEventListener("drop", (e) => {
    const zona = e.target.closest("#aut-pago-dropzone");
    if (!zona) return;
    e.preventDefault();
    zona.classList.remove("aut-pago-dropzone--activa");
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      subirArchivos(e.dataTransfer.files, "");
    }
  });
}
