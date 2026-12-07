/*
  Módulo compartido de captura móvil, cámara en vivo multi-foto, compresión en cliente,
  visor carrusel de evidencias y firma táctil.
  Usado por la vista del supervisor (entrega.js) y el enlace público móvil (verificar_entrega.js).
*/

"use strict";

const UMBRAL_COMPRESION_BYTES = 350 * 1024;
const LADO_MAXIMO_CLIENTE = 1600;
const CALIDAD_JPEG_CLIENTE = 0.82;
const EXTENSIONES_IMAGEN_RE = /\.(jpe?g|jfif|png|webp|gif|bmp)$/i;
const ARCHIVOS_OPTIMIZADOS = new WeakSet();

function esArchivoImagenCliente(archivo) {
  if (!archivo) return false;
  if (archivo.type && archivo.type.startsWith("image/")) return true;
  return EXTENSIONES_IMAGEN_RE.test(archivo.name || "");
}

function esReduccionMovimiento() {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

async function decodificarImagenCliente(archivo) {
  if (typeof createImageBitmap === "function") {
    try {
      const bitmap = await createImageBitmap(archivo);
      return {
        fuente: bitmap,
        ancho: bitmap.width,
        alto: bitmap.height,
        liberar: () => bitmap.close(),
      };
    } catch (_err) {
      // Fallback a Image + ObjectURL si el navegador no decodifica este formato con createImageBitmap.
    }
  }
  const url = URL.createObjectURL(archivo);
  try {
    const img = await new Promise((resolve, reject) => {
      const i = new Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = url;
    });
    return {
      fuente: img,
      ancho: img.naturalWidth || img.width || 0,
      alto: img.naturalHeight || img.height || 0,
      liberar: () => URL.revokeObjectURL(url),
    };
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

export async function comprimirImagenCliente(archivo) {
  if (!esArchivoImagenCliente(archivo)) {
    return archivo;
  }
  if (ARCHIVOS_OPTIMIZADOS.has(archivo)) {
    return archivo;
  }
  if (archivo.size <= UMBRAL_COMPRESION_BYTES) {
    ARCHIVOS_OPTIMIZADOS.add(archivo);
    return archivo;
  }
  try {
    const decodificada = await decodificarImagenCliente(archivo);
    try {
      const { fuente, ancho, alto } = decodificada;
      if (!ancho || !alto) return archivo;

      const escala = Math.min(1, LADO_MAXIMO_CLIENTE / Math.max(ancho, alto));
      const destW = Math.max(1, Math.round(ancho * escala));
      const destH = Math.max(1, Math.round(alto * escala));

      const lienzo = document.createElement("canvas");
      lienzo.width = destW;
      lienzo.height = destH;
      const ctx = lienzo.getContext("2d");
      if (!ctx) return archivo;
      ctx.drawImage(fuente, 0, 0, destW, destH);

      const blob = await new Promise((resolve) =>
        lienzo.toBlob(resolve, "image/jpeg", CALIDAD_JPEG_CLIENTE)
      );
      if (!blob || blob.size >= archivo.size) {
        ARCHIVOS_OPTIMIZADOS.add(archivo);
        return archivo;
      }
      const base = (archivo.name || "foto").replace(/\.[^.]+$/, "");
      const optimizado = new File([blob], `${base}.jpg`, { type: "image/jpeg" });
      ARCHIVOS_OPTIMIZADOS.add(optimizado);
      return optimizado;
    } finally {
      decodificada.liberar();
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

function asegurarVisorCapturaDOM() {
  let dialogo = document.getElementById("modal-visor-captura");
  if (dialogo) return dialogo;

  dialogo = document.createElement("dialog");
  dialogo.id = "modal-visor-captura";
  dialogo.className = "modal-app modal-visor-foto";
  dialogo.hidden = true;
  dialogo.setAttribute("aria-modal", "true");
  dialogo.setAttribute("aria-labelledby", "modal-visor-captura-titulo");
  dialogo.innerHTML = `
    <div class="modal-app__superficie modal-visor-foto__superficie">
      <header class="modal-app__cabeza">
        <div>
          <p class="modal-app__ceja">Vista previa de evidencia</p>
          <h2 id="modal-visor-captura-titulo">Foto</h2>
        </div>
        <div class="acciones">
          <a id="modal-visor-captura-descargar" class="boton boton--compacto" download hidden>Descargar</a>
          <button type="button" class="boton boton--compacto" id="modal-visor-captura-cerrar">Cerrar</button>
        </div>
      </header>
      <div class="modal-app__cuerpo entrega-modal-foto__cuerpo">
        <div class="visor-foto-carrusel" id="modal-visor-captura-carrusel" hidden>
          <button type="button" class="boton boton--compacto" id="modal-visor-captura-prev">‹ Anterior</button>
          <span class="visor-foto-carrusel__contador" id="modal-visor-captura-contador">1 de 1</span>
          <button type="button" class="boton boton--compacto" id="modal-visor-captura-sig">Siguiente ›</button>
        </div>
        <div class="visor-foto-marco">
          <img id="modal-visor-captura-imagen" alt="Vista ampliada de la fotografía">
          <p class="aviso aviso--error" id="modal-visor-captura-error" hidden>
            No fue posible cargar esta imagen.
          </p>
        </div>
        <div class="visor-foto-pie">
          <p class="prosa" id="modal-visor-captura-meta"></p>
          <button type="button" class="boton boton--compacto boton--peligro" id="modal-visor-captura-eliminar" hidden>
            Eliminar foto
          </button>
        </div>
      </div>
    </div>
  `;
  document.body.append(dialogo);
  return dialogo;
}

function resolverReferenciasVisor(modalId) {
  if (modalId === "pub-modal-foto") {
    return {
      modal: document.getElementById("pub-modal-foto"),
      titulo: document.getElementById("pub-modal-foto-titulo"),
      img: document.getElementById("pub-modal-foto-imagen"),
      meta: document.getElementById("pub-modal-foto-meta"),
      error: document.getElementById("pub-modal-foto-error"),
      carrusel: document.getElementById("pub-modal-foto-carrusel"),
      contador: document.getElementById("pub-modal-foto-contador"),
      btnPrev: document.getElementById("pub-modal-foto-prev"),
      btnSig: document.getElementById("pub-modal-foto-sig"),
      btnDescargar: document.getElementById("pub-modal-foto-descargar"),
      btnEliminar: document.getElementById("pub-modal-foto-eliminar"),
      btnCerrar: document.getElementById("pub-cerrar-modal-foto"),
    };
  }
  if (modalId === "modal-foto-entrega") {
    return {
      modal: document.getElementById("modal-foto-entrega"),
      titulo: document.getElementById("modal-foto-titulo"),
      img: document.getElementById("modal-foto-imagen"),
      meta: document.getElementById("modal-foto-meta"),
      error: document.getElementById("modal-foto-error"),
      carrusel: document.getElementById("modal-foto-carrusel"),
      contador: document.getElementById("modal-foto-contador"),
      btnPrev: document.getElementById("modal-foto-prev"),
      btnSig: document.getElementById("modal-foto-sig"),
      btnDescargar: document.getElementById("modal-foto-descargar"),
      btnEliminar: document.getElementById("modal-foto-eliminar"),
      btnCerrar: document.getElementById("cerrar-modal-foto"),
    };
  }
  asegurarVisorCapturaDOM();
  return {
    modal: document.getElementById("modal-visor-captura"),
    titulo: document.getElementById("modal-visor-captura-titulo"),
    img: document.getElementById("modal-visor-captura-imagen"),
    meta: document.getElementById("modal-visor-captura-meta"),
    error: document.getElementById("modal-visor-captura-error"),
    carrusel: document.getElementById("modal-visor-captura-carrusel"),
    contador: document.getElementById("modal-visor-captura-contador"),
    btnPrev: document.getElementById("modal-visor-captura-prev"),
    btnSig: document.getElementById("modal-visor-captura-sig"),
    btnDescargar: document.getElementById("modal-visor-captura-descargar"),
    btnEliminar: document.getElementById("modal-visor-captura-eliminar"),
    btnCerrar: document.getElementById("modal-visor-captura-cerrar"),
  };
}

export function abrirVisorFotos({
  modalId = "modal-visor-captura",
  fotos = [],
  indiceInicial = 0,
  onEliminar = null,
}) {
  const lista = Array.isArray(fotos) ? fotos.filter((f) => f && f.url) : [];
  if (!lista.length) return;

  const refs = resolverReferenciasVisor(modalId);
  if (!refs.modal || !refs.img) return;

  if (refs.modal._visorAbort) {
    refs.modal._visorAbort.abort();
  }
  const controlador = new AbortController();
  const { signal } = controlador;
  refs.modal._visorAbort = controlador;

  let indice = Math.max(0, Math.min(indiceInicial, lista.length - 1));
  let toqueInicioX = null;

  function cerrar() {
    controlador.abort();
    if (typeof refs.modal.close === "function" && refs.modal.open) {
      refs.modal.close();
    }
    refs.modal.hidden = true;
  }

  function pintarActual() {
    if (!lista.length) {
      cerrar();
      return;
    }
    indice = Math.max(0, Math.min(indice, lista.length - 1));
    const foto = lista[indice];

    if (refs.titulo) refs.titulo.textContent = foto.titulo || "Evidencia fotográfica";
    if (refs.meta) refs.meta.textContent = foto.meta || "";
    if (refs.error) refs.error.hidden = true;

    refs.img.hidden = false;
    refs.img.alt = foto.titulo || "Evidencia fotográfica";
    refs.img.src = foto.url;

    if (refs.carrusel) {
      refs.carrusel.hidden = lista.length <= 1;
    }
    if (refs.contador) {
      refs.contador.textContent = `Foto ${indice + 1} de ${lista.length}`;
    }
    if (refs.btnPrev) {
      refs.btnPrev.disabled = lista.length <= 1;
    }
    if (refs.btnSig) {
      refs.btnSig.disabled = lista.length <= 1;
    }

    if (refs.btnDescargar) {
      const urlDesc = foto.urlDescarga || foto.url;
      refs.btnDescargar.hidden = !urlDesc;
      if (urlDesc) {
        refs.btnDescargar.href = urlDesc;
        if (foto.nombreArchivo) {
          refs.btnDescargar.setAttribute("download", foto.nombreArchivo);
        } else {
          refs.btnDescargar.setAttribute("download", "");
        }
      }
    }

    if (refs.btnEliminar) {
      const mostrarEliminar = Boolean(foto.puedeEliminar && typeof onEliminar === "function");
      refs.btnEliminar.hidden = !mostrarEliminar;
      refs.btnEliminar.disabled = false;
      refs.btnEliminar.textContent = foto.textoEliminar || "Eliminar foto";
    }
  }

  function irA(delta) {
    if (lista.length <= 1) return;
    indice = (indice + delta + lista.length) % lista.length;
    pintarActual();
  }

  refs.img.addEventListener(
    "error",
    () => {
      refs.img.hidden = true;
      if (refs.error) refs.error.hidden = false;
    },
    { signal }
  );

  refs.btnPrev?.addEventListener("click", () => irA(-1), { signal });
  refs.btnSig?.addEventListener("click", () => irA(1), { signal });
  refs.btnCerrar?.addEventListener("click", cerrar, { signal });

  refs.btnEliminar?.addEventListener(
    "click",
    async () => {
      if (typeof onEliminar !== "function" || !lista[indice]) return;
      const actual = lista[indice];
      refs.btnEliminar.disabled = true;
      try {
        const eliminada = await onEliminar(actual, indice);
        if (eliminada === false) {
          refs.btnEliminar.disabled = false;
          return;
        }
        lista.splice(indice, 1);
        pintarActual();
      } catch (_err) {
        refs.btnEliminar.disabled = false;
      }
    },
    { signal }
  );

  refs.modal.addEventListener(
    "click",
    (evento) => {
      if (evento.target === refs.modal) cerrar();
    },
    { signal }
  );

  refs.modal.addEventListener(
    "cancel",
    (evento) => {
      evento.preventDefault();
      cerrar();
    },
    { signal }
  );

  refs.modal.addEventListener(
    "keydown",
    (evento) => {
      if (evento.key === "ArrowLeft") {
        evento.preventDefault();
        irA(-1);
      } else if (evento.key === "ArrowRight") {
        evento.preventDefault();
        irA(1);
      }
    },
    { signal }
  );

  refs.img.addEventListener(
    "touchstart",
    (evento) => {
      if (evento.changedTouches && evento.changedTouches.length === 1) {
        toqueInicioX = evento.changedTouches[0].clientX;
      }
    },
    { signal, passive: true }
  );

  refs.img.addEventListener(
    "touchend",
    (evento) => {
      if (toqueInicioX === null || !evento.changedTouches || !evento.changedTouches.length) return;
      const deltaX = evento.changedTouches[0].clientX - toqueInicioX;
      toqueInicioX = null;
      if (Math.abs(deltaX) >= 48) {
        irA(deltaX < 0 ? 1 : -1);
      }
    },
    { signal, passive: true }
  );

  pintarActual();
  refs.modal.hidden = false;
  if (typeof refs.modal.showModal === "function" && !refs.modal.open) {
    refs.modal.showModal();
  }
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
      <header class="modal-app__cabeza modal-camara__cabeza">
        <div class="modal-camara__titulo-bloque">
          <h2 id="modal-camara-titulo">Tomar fotos</h2>
          <span class="modal-camara__meta" id="modal-camara-ceja"></span>
        </div>
        <button type="button" class="boton boton--compacto" id="camara-btn-cerrar">Cerrar</button>
      </header>
      <div class="modal-app__cuerpo modal-camara__cuerpo">
        <div class="modal-camara__escena" id="camara-escena">
          <div class="camara-estado-fila">
            <p class="aviso" id="camara-estado" role="status" aria-live="polite"></p>
            <button type="button" class="boton boton--compacto" id="camara-btn-reintentar" hidden>
              Reintentar cámara
            </button>
          </div>
          <div class="camara-visor-caja" id="camara-visor-caja">
            <span class="camara-lente-badge" id="camara-lente-badge">Cámara trasera</span>
            <video id="camara-video" autoplay playsinline muted></video>
            <div class="camara-visor-flash" id="camara-visor-flash" aria-hidden="true"></div>
          </div>
        </div>
        <div class="camara-barra">
          <div class="camara-respaldo" id="camara-respaldo">
            <label class="boton boton--compacto camara-respaldo__btn" id="camara-lbl-nativa">
              Abrir cámara del celular
              <input type="file" id="camara-input-nativa" class="solo-lector" accept="image/*" capture="environment">
            </label>
            <label class="boton boton--compacto camara-respaldo__btn" id="camara-lbl-galeria">
              <span class="camara-galeria-largo">Elegir de galería o PDF</span>
              <span class="camara-galeria-corto" aria-hidden="true">Galería o PDF</span>
              <input type="file" id="camara-input-galeria" class="solo-lector" accept="image/*,.pdf" multiple aria-label="Elegir de galería o PDF">
            </label>
          </div>
          <div class="camara-controles-vivo" id="camara-controles-vivo">
            <button type="button" class="boton boton--principal camara-btn-disparo" id="camara-btn-disparar">
              Tomar foto
            </button>
            <button type="button" class="boton boton--compacto camara-btn-voltear" id="camara-btn-voltear" aria-label="Cambiar cámara">
              <span class="camara-voltear-largo">Cambiar cámara</span>
              <span class="camara-voltear-corto" aria-hidden="true">Cambiar</span>
            </button>
          </div>
        </div>
        <footer class="modal-camara__pie">
          <div class="camara-tira-caja" id="camara-tira-caja" hidden>
            <p class="solo-lector" id="camara-tira-titulo">Fotos listas para guardar (0)</p>
            <div class="camara-tira" id="camara-tira" title="Toca una miniatura para ampliarla"></div>
          </div>
          <button type="button" class="boton boton--principal camara-btn-guardar" id="camara-btn-guardar" disabled>
            Guardar fotos
          </button>
        </footer>
      </div>
    </div>
  `;
  document.body.append(dialogo);
  return dialogo;
}

export function abrirModalCamara({ titulo, fotosExistentes = 0, onSubirFotos }) {
  const dialogo = asegurarModalCamaraDOM();
  const cejaEl = dialogo.querySelector("#modal-camara-ceja");
  const tituloEl = dialogo.querySelector("#modal-camara-titulo");
  const estadoEl = dialogo.querySelector("#camara-estado");
  const btnReintentar = dialogo.querySelector("#camara-btn-reintentar");
  const visorCaja = dialogo.querySelector("#camara-visor-caja");
  const lenteBadge = dialogo.querySelector("#camara-lente-badge");
  const flashEl = dialogo.querySelector("#camara-visor-flash");
  const controlesVivo = dialogo.querySelector("#camara-controles-vivo");
  const video = dialogo.querySelector("#camara-video");
  const btnDisparar = dialogo.querySelector("#camara-btn-disparar");
  const btnVoltear = dialogo.querySelector("#camara-btn-voltear");
  const lblNativa = dialogo.querySelector("#camara-lbl-nativa");
  const inputNativa = dialogo.querySelector("#camara-input-nativa");
  const inputGaleria = dialogo.querySelector("#camara-input-galeria");
  const tiraCaja = dialogo.querySelector("#camara-tira-caja");
  const tiraTitulo = dialogo.querySelector("#camara-tira-titulo");
  const tira = dialogo.querySelector("#camara-tira");
  const btnGuardar = dialogo.querySelector("#camara-btn-guardar");
  const btnCerrar = dialogo.querySelector("#camara-btn-cerrar");

  if (tituloEl) {
    tituloEl.textContent = titulo || "Tomar fotos";
    tituloEl.title = titulo || "Tomar fotos";
  }
  if (cejaEl) {
    cejaEl.textContent =
      fotosExistentes > 0 ? `${fotosExistentes} ya guardada(s)` : "";
  }
  dialogo.classList.remove("modal-camara--vivo");

  if (dialogo._camaraAbort) {
    dialogo._camaraAbort.abort();
  }
  const modalAbort = new AbortController();
  dialogo._camaraAbort = modalAbort;

  let flujoActual = null;
  let facingMode = "environment";
  let subiendo = false;
  let modalCerrado = false;
  let videoListo = false;
  let flashTimer = null;
  const capturas = [];

  function detenerFlujo() {
    videoListo = false;
    if (flujoActual) {
      for (const pista of flujoActual.getTracks()) {
        pista.onended = null;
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

  function activarFlash() {
    if (!flashEl || esReduccionMovimiento()) return;
    if (flashTimer) clearTimeout(flashTimer);
    flashEl.classList.remove("camara-visor-flash--activo");
    void flashEl.offsetWidth;
    flashEl.classList.add("camara-visor-flash--activo");
    flashTimer = setTimeout(() => {
      flashEl.classList.remove("camara-visor-flash--activo");
      flashTimer = null;
    }, 180);
  }

  function abrirPreviaTira(indiceCaptura) {
    const imagenes = [];
    let indiceEnImagenes = 0;
    capturas.forEach((cap, i) => {
      if (!cap.esImagen || !cap.url) return;
      if (i === indiceCaptura) indiceEnImagenes = imagenes.length;
      imagenes.push({
        url: cap.url,
        titulo: `${titulo || "Evidencia"} · Captura ${i + 1}`,
        meta: `${cap.archivo.name} · ${(cap.archivo.size / 1024).toFixed(0)} KB (sin guardar aún)`,
        nombreArchivo: cap.archivo.name,
        puedeEliminar: true,
        textoEliminar: "Descartar foto",
        capturaRef: cap,
      });
    });
    if (!imagenes.length) return;
    abrirVisorFotos({
      modalId: "modal-visor-captura",
      fotos: imagenes,
      indiceInicial: indiceEnImagenes,
      onEliminar: (fotoVisor) => {
        const idx = capturas.indexOf(fotoVisor.capturaRef);
        if (idx !== -1) {
          const [quitada] = capturas.splice(idx, 1);
          if (quitada?.url) URL.revokeObjectURL(quitada.url);
          actualizarTira();
        }
        return true;
      },
    });
  }

  function actualizarTira() {
    if (!tira || !tiraCaja || !tiraTitulo || !btnGuardar) return;
    tira.replaceChildren();
    const total = capturas.length;
    tiraCaja.hidden = total === 0;
    tiraTitulo.textContent = `Fotos listas para guardar (${total})`;
    btnGuardar.disabled = total === 0 || subiendo;
    if (total === 0) {
      btnGuardar.textContent = "Guardar fotos";
    } else if (total === 1) {
      btnGuardar.textContent = "Guardar 1 foto";
    } else {
      btnGuardar.textContent = `Guardar ${total} fotos`;
    }

    capturas.forEach((cap, idx) => {
      const marco = document.createElement("div");
      marco.className = "camara-tira__item";

      if (cap.esImagen && cap.url) {
        const btnVista = document.createElement("button");
        btnVista.type = "button";
        btnVista.className = "camara-tira__vista";
        btnVista.setAttribute("aria-label", `Ampliar foto ${idx + 1} antes de guardar`);
        const img = document.createElement("img");
        img.src = cap.url;
        img.alt = cap.archivo.name || `Foto ${idx + 1}`;
        btnVista.append(img);
        btnVista.addEventListener("click", () => abrirPreviaTira(idx));
        marco.append(btnVista);
      } else {
        const docChip = document.createElement("div");
        docChip.className = "camara-tira__archivo";
        docChip.textContent = "PDF";
        docChip.title = cap.archivo.name || "Documento PDF";
        marco.append(docChip);
      }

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
      marco.append(btnQuitar);
      tira.append(marco);
    });

    if (total > 0) {
      tira.scrollLeft = tira.scrollWidth;
    }
  }

  // Con la cámara en vivo, los avisos informativos solo se anuncian al lector de
  // pantalla; las alertas y la carga sí se muestran como etiqueta sobre el visor.
  function ponerEstado(texto, esAlerta = false, { discreto = false } = {}) {
    if (!estadoEl) return;
    estadoEl.textContent = texto;
    estadoEl.classList.toggle("aviso--error", esAlerta);
    estadoEl.classList.toggle("solo-lector", discreto && !esAlerta);
  }

  function modoRespaldo({ mostrarReintentar = false, mensaje = "", esAlerta = false } = {}) {
    dialogo.classList.remove("modal-camara--vivo");
    if (visorCaja) visorCaja.hidden = true;
    if (controlesVivo) controlesVivo.hidden = true;
    if (btnReintentar) btnReintentar.hidden = !mostrarReintentar;
    if (lblNativa) lblNativa.classList.add("boton--principal");
    if (mensaje) ponerEstado(mensaje, esAlerta);
  }

  async function actualizarVisibilidadVoltear() {
    if (!btnVoltear) return;
    if (
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.enumerateDevices !== "function"
    ) {
      btnVoltear.hidden = false;
      return;
    }
    try {
      const dispositivos = await navigator.mediaDevices.enumerateDevices();
      const camaras = dispositivos.filter((d) => d.kind === "videoinput");
      btnVoltear.hidden = camaras.length === 1;
    } catch (_err) {
      btnVoltear.hidden = false;
    }
  }

  async function obtenerFlujoConRespaldo() {
    const intentos = [
      {
        video: {
          facingMode: { ideal: facingMode },
          width: { ideal: 1600 },
          height: { ideal: 1200 },
        },
        audio: false,
      },
      { video: { facingMode }, audio: false },
      { video: true, audio: false },
    ];
    let ultimoError = null;
    for (const restricciones of intentos) {
      try {
        return await navigator.mediaDevices.getUserMedia(restricciones);
      } catch (err) {
        ultimoError = err;
        const nombre = String(err?.name || "");
        if (nombre !== "OverconstrainedError" && nombre !== "ConstraintNotSatisfiedError") {
          throw err;
        }
      }
    }
    throw ultimoError || new Error("No se pudo iniciar la cámara.");
  }

  async function iniciarCamara() {
    detenerFlujo();
    if (btnReintentar) btnReintentar.hidden = true;
    if (lblNativa) lblNativa.classList.remove("boton--principal");

    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
      const msg =
        typeof window !== "undefined" && window.isSecureContext === false
          ? "La cámara integrada requiere conexión segura (HTTPS). Toca «Abrir cámara del celular» para tomar fotos con tu teléfono o elige de la galería."
          : "El navegador no habilitó la cámara en vivo aquí. Toca «Abrir cámara del celular» o «Elegir de galería o PDF».";
      modoRespaldo({ mostrarReintentar: false, mensaje: msg, esAlerta: false });
      return;
    }

    if (btnDisparar) btnDisparar.disabled = true;
    ponerEstado("Activando cámara…");

    try {
      const stream = await obtenerFlujoConRespaldo();
      if (modalCerrado) {
        for (const pista of stream.getTracks()) pista.stop();
        return;
      }
      flujoActual = stream;
      dialogo.classList.add("modal-camara--vivo");
      if (visorCaja) visorCaja.hidden = false;
      if (controlesVivo) controlesVivo.hidden = false;
      if (lenteBadge) {
        lenteBadge.textContent =
          facingMode === "environment" ? "Cámara trasera" : "Cámara frontal";
      }

      for (const pista of stream.getTracks()) {
        pista.onended = () => {
          if (modalCerrado || subiendo) return;
          videoListo = false;
          if (btnDisparar) btnDisparar.disabled = true;
          if (btnReintentar) btnReintentar.hidden = false;
          ponerEstado(
            "La cámara se pausó en segundo plano. Toca «Reintentar cámara» para continuar.",
            true
          );
        };
      }

      if (video) {
        const marcarLista = () => {
          if (modalCerrado || !video.srcObject) return;
          if (video.videoWidth > 0 && video.videoHeight > 0) {
            videoListo = true;
          }
          if (btnDisparar) btnDisparar.disabled = false;
        };
        video.onloadedmetadata = marcarLista;
        video.oncanplay = marcarLista;
        video.srcObject = stream;
        await video.play().catch(() => {});
        if (video.readyState >= 2 && video.videoWidth > 0) {
          marcarLista();
        } else {
          // Seguridad para streams sintéticos o navegadores que demoran en emitir canplay.
          setTimeout(() => {
            if (!modalCerrado && video.srcObject && btnDisparar) {
              btnDisparar.disabled = false;
            }
          }, 300);
        }
      }

      await actualizarVisibilidadVoltear();
      ponerEstado(
        facingMode === "environment"
          ? "Cámara trasera lista. Toca «Tomar foto» tantas veces como necesites."
          : "Cámara frontal lista. Toca «Tomar foto» tantas veces como necesites.",
        false,
        { discreto: true }
      );
    } catch (err) {
      const nombre = String(err?.name || "");
      if (nombre === "NotAllowedError" || nombre === "PermissionDeniedError") {
        modoRespaldo({
          mostrarReintentar: true,
          esAlerta: true,
          mensaje:
            "El navegador bloqueó el acceso a la cámara. Habilita el permiso en la barra de direcciones y toca «Reintentar cámara», o usa «Abrir cámara del celular».",
        });
      } else if (nombre === "NotReadableError" || nombre === "TrackStartError") {
        modoRespaldo({
          mostrarReintentar: true,
          esAlerta: true,
          mensaje:
            "La cámara está ocupada por otra aplicación. Ciérrala y toca «Reintentar cámara», o usa «Abrir cámara del celular».",
        });
      } else if (nombre === "NotFoundError" || nombre === "DevicesNotFoundError") {
        modoRespaldo({
          mostrarReintentar: false,
          esAlerta: false,
          mensaje:
            "No se detectó una cámara disponible en este dispositivo. Usa «Abrir cámara del celular» o «Elegir de galería o PDF».",
        });
      } else {
        modoRespaldo({
          mostrarReintentar: true,
          esAlerta: false,
          mensaje:
            "No fue posible abrir la cámara en vivo aquí. Usa «Abrir cámara del celular» o «Elegir de galería o PDF».",
        });
      }
    }
  }

  function cerrarModal() {
    modalCerrado = true;
    modalAbort.abort();
    detenerFlujo();
    limpiarCapturas();
    if (flashTimer) {
      clearTimeout(flashTimer);
      flashTimer = null;
    }
    if (typeof dialogo.close === "function" && dialogo.open) {
      dialogo.close();
    }
    dialogo.hidden = true;
  }

  async function esperarCuadroValido() {
    if (!video || !video.srcObject) return false;
    if (video.videoWidth > 0 && video.videoHeight > 0) {
      videoListo = true;
      return true;
    }
    return new Promise((resolve) => {
      let resuelto = false;
      const finalizar = (ok) => {
        if (resuelto) return;
        resuelto = true;
        video.removeEventListener("loadedmetadata", verificar);
        video.removeEventListener("loadeddata", verificar);
        video.removeEventListener("canplay", verificar);
        video.removeEventListener("resize", verificar);
        resolve(ok);
      };
      const verificar = () => {
        if (video.videoWidth > 0 && video.videoHeight > 0) {
          videoListo = true;
          finalizar(true);
        }
      };
      video.addEventListener("loadedmetadata", verificar);
      video.addEventListener("loadeddata", verificar);
      video.addEventListener("canplay", verificar);
      video.addEventListener("resize", verificar);
      setTimeout(() => {
        finalizar(Boolean(video.videoWidth > 0 && video.videoHeight > 0));
      }, 1200);
    });
  }

  async function capturarFotograma() {
    if (!video || !video.srcObject || subiendo) return;
    const listo = await esperarCuadroValido();
    const w = video.videoWidth;
    const h = video.videoHeight;
    if (!listo || !w || !h) {
      ponerEstado("La cámara todavía está enfocando. Espera un segundo y vuelve a tocar «Tomar foto».", true);
      return;
    }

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
    ARCHIVOS_OPTIMIZADOS.add(archivo);
    capturas.push({ archivo, url: URL.createObjectURL(blob), esImagen: true });
    activarFlash();
    if (typeof navigator.vibrate === "function") {
      try {
        navigator.vibrate(25);
      } catch (_err) {
        // Ignorar si el dispositivo restringe vibración sin gesto compatible.
      }
    }
    actualizarTira();
    ponerEstado(`Foto #${capturas.length} agregada. Toma otra o toca «Guardar».`, false, {
      discreto: true,
    });
  }

  function agregarArchivosATira(lista) {
    let agregadas = 0;
    for (const archivo of lista) {
      const esImg = esArchivoImagenCliente(archivo);
      const url = esImg ? URL.createObjectURL(archivo) : "";
      capturas.push({ archivo, url, esImagen: esImg });
      agregadas += 1;
    }
    if (agregadas > 0) {
      actualizarTira();
      ponerEstado(
        agregadas === 1
          ? "Se agregó 1 archivo a la vista previa. Tócalo para ampliarlo o toca «Guardar»."
          : `Se agregaron ${agregadas} archivos a la vista previa. Tócalos para revisarlos o toca «Guardar».`
      );
    }
  }

  async function subirListaArchivos(listaArchivos) {
    if (!listaArchivos.length || subiendo) return;
    subiendo = true;
    btnGuardar.disabled = true;
    if (btnDisparar) btnDisparar.disabled = true;
    ponerEstado(`Optimizando y subiendo ${listaArchivos.length} evidencia(s)…`);
    try {
      const preparados = await prepararArchivosParaSubida(listaArchivos);
      await onSubirFotos(preparados);
      cerrarModal();
    } catch (error) {
      subiendo = false;
      if (btnDisparar && flujoActual) btnDisparar.disabled = false;
      actualizarTira();
      ponerEstado(error?.message || "No se pudo subir la evidencia.", true);
    }
  }

  if (btnDisparar) btnDisparar.onclick = capturarFotograma;
  if (btnReintentar) btnReintentar.onclick = iniciarCamara;
  if (btnVoltear) {
    btnVoltear.onclick = () => {
      facingMode = facingMode === "environment" ? "user" : "environment";
      iniciarCamara();
    };
  }
  if (btnCerrar) btnCerrar.onclick = cerrarModal;
  dialogo.onclick = (evento) => {
    if (evento.target === dialogo) cerrarModal();
  };
  dialogo.oncancel = (e) => {
    e.preventDefault();
    cerrarModal();
  };
  if (btnGuardar) {
    btnGuardar.onclick = () => subirListaArchivos(capturas.map((c) => c.archivo));
  }
  if (inputNativa) {
    inputNativa.onchange = () => {
      const lista = Array.from(inputNativa.files || []);
      inputNativa.value = "";
      if (!lista.length) return;
      agregarArchivosATira(lista);
    };
  }
  if (inputGaleria) {
    inputGaleria.onchange = () => {
      const lista = Array.from(inputGaleria.files || []);
      inputGaleria.value = "";
      if (!lista.length) return;
      agregarArchivosATira(lista);
    };
  }

  document.addEventListener(
    "visibilitychange",
    () => {
      if (modalCerrado || subiendo || document.visibilityState !== "visible") return;
      if (!visorCaja || visorCaja.hidden) return;
      const algunaViva =
        flujoActual && flujoActual.getTracks().some((t) => t.readyState === "live");
      if (!algunaViva) {
        iniciarCamara();
      }
    },
    { signal: modalAbort.signal }
  );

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

  if (canvas._firmaAbort) {
    canvas._firmaAbort.abort();
  }
  const controlador = new AbortController();
  const { signal } = controlador;
  canvas._firmaAbort = controlador;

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

  canvas.addEventListener(
    "pointerdown",
    (evento) => {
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
    },
    { signal }
  );

  canvas.addEventListener(
    "pointermove",
    (evento) => {
      if (!dibujando) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const p = posicion(evento);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    },
    { signal }
  );

  const terminarTrazo = () => {
    dibujando = false;
  };
  canvas.addEventListener("pointerup", terminarTrazo, { signal });
  canvas.addEventListener("pointercancel", terminarTrazo, { signal });
  canvas.addEventListener(
    "mousedown",
    (evento) => {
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
    },
    { signal }
  );
  canvas.addEventListener(
    "mousemove",
    (evento) => {
      if (!dibujando) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const p = posicion(evento);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    },
    { signal }
  );
  canvas.addEventListener("mouseup", terminarTrazo, { signal });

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
    btnLimpiar.addEventListener("click", limpiar, { signal });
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
