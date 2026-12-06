/*
  Módulo compartido de captura móvil, cámara en vivo multi-foto, compresión en cliente y firma táctil.
  Usado por la vista del supervisor (entrega.js) y el enlace público móvil (verificar_entrega.js).
*/

"use strict";

const UMBRAL_COMPRESION_BYTES = 350 * 1024;
const LADO_MAXIMO_CLIENTE = 1600;
const CALIDAD_JPEG_CLIENTE = 0.82;

export async function comprimirImagenCliente(archivo) {
  if (!archivo || !archivo.type || !archivo.type.startsWith("image/")) {
    return archivo;
  }
  if (archivo.size <= UMBRAL_COMPRESION_BYTES) {
    return archivo;
  }
  try {
    const url = URL.createObjectURL(archivo);
    try {
      const img = await new Promise((resolve, reject) => {
        const i = new Image();
        i.onload = () => resolve(i);
        i.onerror = reject;
        i.src = url;
      });
      const ancho = img.naturalWidth || img.width || 0;
      const alto = img.naturalHeight || img.height || 0;
      if (!ancho || !alto) return archivo;

      const escala = Math.min(1, LADO_MAXIMO_CLIENTE / Math.max(ancho, alto));
      const destW = Math.max(1, Math.round(ancho * escala));
      const destH = Math.max(1, Math.round(alto * escala));

      const lienzo = document.createElement("canvas");
      lienzo.width = destW;
      lienzo.height = destH;
      const ctx = lienzo.getContext("2d");
      if (!ctx) return archivo;
      ctx.drawImage(img, 0, 0, destW, destH);

      const blob = await new Promise((resolve) =>
        lienzo.toBlob(resolve, "image/jpeg", CALIDAD_JPEG_CLIENTE)
      );
      if (!blob || blob.size >= archivo.size) {
        return archivo;
      }
      const base = (archivo.name || "foto").replace(/\.[^.]+$/, "");
      return new File([blob], `${base}.jpg`, { type: "image/jpeg" });
    } finally {
      URL.revokeObjectURL(url);
    }
  } catch (_err) {
    return archivo;
  }
}

export async function prepararArchivosParaSubida(archivos) {
  const lista = Array.from(archivos || []);
  const resultado = [];
  for (const archivo of lista) {
    resultado.push(await comprimirImagenCliente(archivo));
  }
  return resultado;
}

function asegurarModalCamaraDOM() {
  let dialogo = document.getElementById("modal-camara-entrega");
  if (dialogo) return dialogo;

  dialogo = document.createElement("dialog");
  dialogo.id = "modal-camara-entrega";
  dialogo.className = "modal-app modal-camara";
  dialogo.hidden = true;
  dialogo.setAttribute("aria-modal", "true");
  dialogo.setAttribute("aria-labelledby", "modal-camara-titulo");

  dialogo.innerHTML = `
    <div class="modal-app__superficie modal-camara__superficie">
      <header class="modal-app__cabeza">
        <div>
          <p class="modal-app__ceja">Registro fotográfico del elemento</p>
          <h2 id="modal-camara-titulo">Tomar fotos</h2>
        </div>
        <button type="button" class="boton boton--compacto" id="camara-btn-cerrar">Cerrar</button>
      </header>
      <div class="modal-app__cuerpo modal-camara__cuerpo">
        <p class="aviso" id="camara-estado" role="status" aria-live="polite"></p>
        <div class="camara-visor-caja" id="camara-visor-caja">
          <video id="camara-video" autoplay playsinline muted></video>
        </div>
        <div class="camara-controles-vivo" id="camara-controles-vivo">
          <button type="button" class="boton boton--principal camara-btn-disparo" id="camara-btn-disparar">
            Tomar foto
          </button>
          <button type="button" class="boton boton--compacto" id="camara-btn-voltear">
            Cambiar cámara
          </button>
        </div>
        <div class="camara-respaldo" id="camara-respaldo">
          <label class="boton boton--compacto" id="camara-lbl-nativa">
            Abrir cámara del celular
            <input type="file" id="camara-input-nativa" accept="image/*" capture="environment" hidden>
          </label>
          <label class="boton boton--compacto" id="camara-lbl-galeria">
            Elegir de galería o PDF
            <input type="file" id="camara-input-galeria" accept="image/*,.pdf" multiple hidden>
          </label>
        </div>
        <div class="camara-tira-caja" id="camara-tira-caja" hidden>
          <p class="camara-tira__titulo" id="camara-tira-titulo">Fotos listas para guardar (0)</p>
          <div class="camara-tira" id="camara-tira"></div>
        </div>
        <div class="acciones camara-pie">
          <button type="button" class="boton boton--principal" id="camara-btn-guardar" disabled>
            Guardar fotos
          </button>
        </div>
      </div>
    </div>
  `;
  document.body.append(dialogo);
  return dialogo;
}

export function abrirModalCamara({ titulo, onSubirFotos }) {
  const dialogo = asegurarModalCamaraDOM();
  const tituloEl = dialogo.querySelector("#modal-camara-titulo");
  const estadoEl = dialogo.querySelector("#camara-estado");
  const visorCaja = dialogo.querySelector("#camara-visor-caja");
  const controlesVivo = dialogo.querySelector("#camara-controles-vivo");
  const video = dialogo.querySelector("#camara-video");
  const btnDisparar = dialogo.querySelector("#camara-btn-disparar");
  const btnVoltear = dialogo.querySelector("#camara-btn-voltear");
  const inputNativa = dialogo.querySelector("#camara-input-nativa");
  const inputGaleria = dialogo.querySelector("#camara-input-galeria");
  const tiraCaja = dialogo.querySelector("#camara-tira-caja");
  const tiraTitulo = dialogo.querySelector("#camara-tira-titulo");
  const tira = dialogo.querySelector("#camara-tira");
  const btnGuardar = dialogo.querySelector("#camara-btn-guardar");
  const btnCerrar = dialogo.querySelector("#camara-btn-cerrar");

  if (tituloEl) tituloEl.textContent = titulo || "Tomar fotos";

  let flujoActual = null;
  let facingMode = "environment";
  let subiendo = false;
  const capturas = [];

  function detenerFlujo() {
    if (flujoActual) {
      for (const pista of flujoActual.getTracks()) {
        pista.stop();
      }
      flujoActual = null;
    }
    if (video) {
      video.srcObject = null;
    }
  }

  function limpiarCapturas() {
    for (const item of capturas) {
      if (item.url) URL.revokeObjectURL(item.url);
    }
    capturas.length = 0;
  }

  function actualizarTira() {
    if (!tira || !tiraCaja || !tiraTitulo || !btnGuardar) return;
    tira.replaceChildren();
    const total = capturas.length;
    tiraCaja.hidden = total === 0;
    tiraTitulo.textContent = `Fotos listas para guardar (${total})`;
    btnGuardar.disabled = total === 0 || subiendo;
    btnGuardar.textContent = total === 1 ? "Guardar 1 foto" : `Guardar ${total} fotos`;

    capturas.forEach((cap, idx) => {
      const marco = document.createElement("div");
      marco.className = "camara-tira__item";
      const img = document.createElement("img");
      img.src = cap.url;
      img.alt = cap.archivo.name || `Foto ${idx + 1}`;
      const btnQuitar = document.createElement("button");
      btnQuitar.type = "button";
      btnQuitar.className = "entrega-miniatura__borrar";
      btnQuitar.setAttribute("aria-label", `Descartar foto ${idx + 1}`);
      btnQuitar.textContent = "×";
      btnQuitar.addEventListener("click", () => {
        if (cap.url) URL.revokeObjectURL(cap.url);
        capturas.splice(idx, 1);
        actualizarTira();
      });
      marco.append(img, btnQuitar);
      tira.append(marco);
    });
  }

  function ponerEstado(texto, esAlerta = false) {
    if (!estadoEl) return;
    estadoEl.textContent = texto;
    estadoEl.classList.toggle("aviso--error", esAlerta);
  }

  async function iniciarCamara() {
    detenerFlujo();
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
      if (visorCaja) visorCaja.hidden = true;
      if (controlesVivo) controlesVivo.hidden = true;
      ponerEstado(
        "El navegador no habilitó cámara en vivo en esta dirección. Usa «Abrir cámara del celular» o «Elegir de galería o PDF»."
      );
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: facingMode },
          width: { ideal: 1600 },
          height: { ideal: 1200 },
        },
        audio: false,
      });
      flujoActual = stream;
      if (visorCaja) visorCaja.hidden = false;
      if (controlesVivo) controlesVivo.hidden = false;
      if (video) {
        video.srcObject = stream;
        await video.play().catch(() => {});
      }
      ponerEstado(
        facingMode === "environment"
          ? "Cámara trasera lista. Toca «Tomar foto» tantas veces como necesites."
          : "Cámara frontal lista. Toca «Tomar foto» tantas veces como necesites."
      );
    } catch (_err) {
      if (visorCaja) visorCaja.hidden = true;
      if (controlesVivo) controlesVivo.hidden = true;
      ponerEstado(
        "No fue posible abrir la cámara en vivo aquí. Usa «Abrir cámara del celular» o «Elegir de galería o PDF»."
      );
    }
  }

  function cerrarModal() {
    detenerFlujo();
    limpiarCapturas();
    if (typeof dialogo.close === "function" && dialogo.open) {
      dialogo.close();
    }
    dialogo.hidden = true;
  }

  async function capturarFotograma() {
    if (!video || !video.srcObject) return;
    const w = video.videoWidth || 1280;
    const h = video.videoHeight || 720;
    const escala = Math.min(1, LADO_MAXIMO_CLIENTE / Math.max(w, h));
    const destW = Math.max(1, Math.round(w * escala));
    const destH = Math.max(1, Math.round(h * escala));

    const lienzo = document.createElement("canvas");
    lienzo.width = destW;
    lienzo.height = destH;
    const ctx = lienzo.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, destW, destH);
    const blob = await new Promise((resolve) =>
      lienzo.toBlob(resolve, "image/jpeg", CALIDAD_JPEG_CLIENTE)
    );
    if (!blob) return;
    const archivo = new File([blob], `camara_${Date.now()}_${capturas.length + 1}.jpg`, {
      type: "image/jpeg",
    });
    capturas.push({ archivo, url: URL.createObjectURL(blob) });
    actualizarTira();
  }

  async function subirListaArchivos(listaArchivos) {
    if (!listaArchivos.length || subiendo) return;
    subiendo = true;
    btnGuardar.disabled = true;
    ponerEstado(`Subiendo ${listaArchivos.length} evidencia(s)…`);
    try {
      const preparados = await prepararArchivosParaSubida(listaArchivos);
      await onSubirFotos(preparados);
      cerrarModal();
    } catch (error) {
      subiendo = false;
      actualizarTira();
      ponerEstado(error?.message || "No se pudo subir la evidencia.", true);
    }
  }

  if (btnDisparar) btnDisparar.onclick = capturarFotograma;
  if (btnVoltear) {
    btnVoltear.onclick = () => {
      facingMode = facingMode === "environment" ? "user" : "environment";
      iniciarCamara();
    };
  }
  if (btnCerrar) btnCerrar.onclick = cerrarModal;
  dialogo.oncancel = (e) => {
    e.preventDefault();
    cerrarModal();
  };
  if (btnGuardar) {
    btnGuardar.onclick = () => subirListaArchivos(capturas.map((c) => c.archivo));
  }
  if (inputNativa) {
    inputNativa.onchange = async () => {
      const lista = Array.from(inputNativa.files || []);
      inputNativa.value = "";
      if (!lista.length) return;
      await subirListaArchivos(lista);
    };
  }
  if (inputGaleria) {
    inputGaleria.onchange = async () => {
      const lista = Array.from(inputGaleria.files || []);
      inputGaleria.value = "";
      if (!lista.length) return;
      await subirListaArchivos(lista);
    };
  }

  actualizarTira();
  dialogo.hidden = false;
  if (typeof dialogo.showModal === "function" && !dialogo.open) {
    dialogo.showModal();
  }
  iniciarCamara();
}

export function crearPadFirma(canvas, btnLimpiar) {
  let dibujando = false;
  let conTrazo = false;

  function prepararLienzo() {
    const rect = canvas.getBoundingClientRect();
    const anchoCss = Math.max(240, Math.round(rect.width || canvas.width || 320));
    const altoCss = Math.max(110, Math.round(rect.height || canvas.height || 130));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = anchoCss * dpr;
    canvas.height = altoCss * dpr;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.lineWidth = 2.4;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#1f2a33";
    }
  }

  function posicion(evento) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: evento.clientX - rect.left,
      y: evento.clientY - rect.top,
    };
  }

  prepararLienzo();

  canvas.addEventListener("pointerdown", (evento) => {
    evento.preventDefault();
    if (canvas.setPointerCapture) {
      try {
        canvas.setPointerCapture(evento.pointerId);
      } catch (_err) {
        // Ignorar si el navegador no soporta captura en este puntero.
      }
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const p = posicion(evento);
    dibujando = true;
    conTrazo = true;
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
    ctx.lineTo(p.x + 0.01, p.y + 0.01);
    ctx.stroke();
  });

  canvas.addEventListener("pointermove", (evento) => {
    if (!dibujando) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const p = posicion(evento);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
  });

  const terminarTrazo = () => {
    dibujando = false;
  };
  canvas.addEventListener("pointerup", terminarTrazo);
  canvas.addEventListener("pointercancel", terminarTrazo);
  canvas.addEventListener("mousedown", (evento) => {
    if (conTrazo) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const p = posicion(evento);
    dibujando = true;
    conTrazo = true;
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
    ctx.lineTo(p.x + 0.01, p.y + 0.01);
    ctx.stroke();
  });
  canvas.addEventListener("mousemove", (evento) => {
    if (!dibujando) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const p = posicion(evento);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
  });
  canvas.addEventListener("mouseup", terminarTrazo);

  function limpiar() {
    conTrazo = false;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.restore();
    }
  }

  if (btnLimpiar) {
    btnLimpiar.addEventListener("click", limpiar);
  }

  return {
    tieneTrazo: () => conTrazo,
    limpiar,
    exportarPngDataUrl: () => (conTrazo ? canvas.toDataURL("image/png") : ""),
  };
}

function asegurarModalFinalizarDOM() {
  let dialogo = document.getElementById("modal-finalizar-recibida");
  if (dialogo) return dialogo;

  dialogo = document.createElement("dialog");
  dialogo.id = "modal-finalizar-recibida";
  dialogo.className = "modal-app modal-finalizar-recibida";
  dialogo.hidden = true;
  dialogo.setAttribute("aria-modal", "true");
  dialogo.setAttribute("aria-labelledby", "modal-finalizar-titulo");

  dialogo.innerHTML = `
    <div class="modal-app__superficie modal-finalizar__superficie">
      <header class="modal-app__cabeza">
        <div>
          <p class="modal-app__ceja">Cierre de recibida en sitio</p>
          <h2 id="modal-finalizar-titulo">Finalizar recibida</h2>
        </div>
        <button type="button" class="boton boton--compacto" id="fin-btn-cerrar">Cerrar</button>
      </header>
      <form class="modal-app__cuerpo modal-finalizar__cuerpo" id="fin-form">
        <p class="prosa" id="fin-resumen-texto"></p>
        <p class="aviso" id="fin-aviso" role="status" aria-live="polite" hidden></p>

        <div class="modal-finalizar__campos">
          <label class="campo">
            <span>Quién recibe (obligatorio)</span>
            <input type="text" id="fin-recibido-por" required placeholder="Ej. Laura Gómez — Almacén">
          </label>
          <label class="campo">
            <span>Quién entrega por el contratista (opcional)</span>
            <input type="text" id="fin-entregado-por" placeholder="Ej. Pedro Transportador">
          </label>
          <label class="campo">
            <span>Número de remisión o factura (opcional)</span>
            <input type="text" id="fin-numero-remision" placeholder="Ej. REM-2026-045">
          </label>
          <label class="campo">
            <span>Observación general de la recibida (opcional)</span>
            <input type="text" id="fin-observacion" placeholder="Ej. Entrega en buen estado">
          </label>
        </div>

        <div class="modal-finalizar__firmas">
          <div class="firma-pad-bloque">
            <div class="firma-pad-bloque__cabeza">
              <span>Firma quien entrega</span>
              <button type="button" class="boton boton--compacto" id="fin-limpiar-entrega">Limpiar</button>
            </div>
            <canvas id="fin-canvas-entrega" class="firma-pad-canvas" width="340" height="130"></canvas>
          </div>
          <div class="firma-pad-bloque">
            <div class="firma-pad-bloque__cabeza">
              <span>Firma quien recibe</span>
              <button type="button" class="boton boton--compacto" id="fin-limpiar-recibe">Limpiar</button>
            </div>
            <canvas id="fin-canvas-recibe" class="firma-pad-canvas" width="340" height="130"></canvas>
          </div>
        </div>

        <div class="acciones">
          <button type="submit" class="boton boton--principal" id="fin-btn-confirmar">
            Confirmar recibida y ver reporte
          </button>
        </div>
      </form>
    </div>
  `;
  document.body.append(dialogo);
  return dialogo;
}

export function abrirModalFinalizarRecibida({
  numeroRecibida,
  resumenRecibida,
  datosIniciales = {},
  onConfirmar,
}) {
  const dialogo = asegurarModalFinalizarDOM();
  const titulo = dialogo.querySelector("#modal-finalizar-titulo");
  const resumenEl = dialogo.querySelector("#fin-resumen-texto");
  const avisoEl = dialogo.querySelector("#fin-aviso");
  const form = dialogo.querySelector("#fin-form");
  const inpRecibe = dialogo.querySelector("#fin-recibido-por");
  const inpEntrega = dialogo.querySelector("#fin-entregado-por");
  const inpRemision = dialogo.querySelector("#fin-numero-remision");
  const inpObs = dialogo.querySelector("#fin-observacion");
  const btnCerrar = dialogo.querySelector("#fin-btn-cerrar");
  const btnConfirmar = dialogo.querySelector("#fin-btn-confirmar");
  const canvasEntrega = dialogo.querySelector("#fin-canvas-entrega");
  const btnLimpiarEntrega = dialogo.querySelector("#fin-limpiar-entrega");
  const canvasRecibe = dialogo.querySelector("#fin-canvas-recibe");
  const btnLimpiarRecibe = dialogo.querySelector("#fin-limpiar-recibe");

  if (titulo) titulo.textContent = `Finalizar recibida #${numeroRecibida || 1}`;
  if (resumenEl) resumenEl.textContent = resumenRecibida || "";
  if (avisoEl) {
    avisoEl.hidden = true;
    avisoEl.textContent = "";
    avisoEl.classList.remove("aviso--error");
  }
  if (inpRecibe) inpRecibe.value = datosIniciales.recibido_por || "";
  if (inpEntrega) inpEntrega.value = datosIniciales.entregado_por || "";
  if (inpRemision) inpRemision.value = datosIniciales.numero_remision || "";
  if (inpObs) inpObs.value = datosIniciales.observacion || "";

  dialogo.hidden = false;
  if (typeof dialogo.showModal === "function" && !dialogo.open) {
    dialogo.showModal();
  }

  const padEntrega = crearPadFirma(canvasEntrega, btnLimpiarEntrega);
  const padRecibe = crearPadFirma(canvasRecibe, btnLimpiarRecibe);

  function cerrar() {
    if (typeof dialogo.close === "function" && dialogo.open) {
      dialogo.close();
    }
    dialogo.hidden = true;
  }

  if (btnCerrar) btnCerrar.onclick = cerrar;
  dialogo.oncancel = (e) => {
    e.preventDefault();
    cerrar();
  };

  if (form) {
    form.onsubmit = async (evento) => {
      evento.preventDefault();
      const recibidoPor = inpRecibe ? inpRecibe.value.trim() : "";
      if (!recibidoPor) {
        if (avisoEl) {
          avisoEl.hidden = false;
          avisoEl.textContent = "Escribe el nombre de quien recibe antes de finalizar.";
          avisoEl.classList.add("aviso--error");
        }
        inpRecibe?.focus();
        return;
      }
      if (btnConfirmar) btnConfirmar.disabled = true;
      try {
        await onConfirmar({
          recibido_por: recibidoPor,
          entregado_por: inpEntrega ? inpEntrega.value.trim() : "",
          numero_remision: inpRemision ? inpRemision.value.trim() : "",
          observacion: inpObs ? inpObs.value.trim() : "",
          firma_entrega_data_url: padEntrega.exportarPngDataUrl(),
          firma_recibe_data_url: padRecibe.exportarPngDataUrl(),
        });
        cerrar();
      } catch (error) {
        if (avisoEl) {
          avisoEl.hidden = false;
          avisoEl.textContent = error?.message || "No se pudo finalizar la recibida.";
          avisoEl.classList.add("aviso--error");
        }
      } finally {
        if (btnConfirmar) btnConfirmar.disabled = false;
      }
    };
  }
}
