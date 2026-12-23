/* Módulo navegacion.js — extraído de aplicacion.js sin dependencias externas. */

import { pintarFuentes } from "./api.js";
import { pintarDocumentos } from "./cargar.js";
import { actualizarCopilotoContrato, actualizarResumenMenu, construirBloquesInformeResumen, pintarContratos } from "./dashboard.js";
import { cargarAutorizacionPago } from "./autorizacion_pago.js";
import { cargarDocumentosGenerables, pintarDocumentosGenerables } from "./documentos_generables.js";
import { cargarEntrega, pintarEntrega } from "./entrega.js";
import { abrirFormatoPago, cargarPagos } from "./pago.js";
import { BLOQUES_INFORME_IDS, ROTULOS_GENERALES, elemento, estado, mostrarAviso, recordarContratoActivo } from "./estado.js";
import { pintarFranjaHallazgoActivo, pintarHallazgos } from "./hallazgos.js";
import { cancelarAutoguardado, marcarCambiosSinGuardar, normalizarTextoSimple } from "./informe.js";
import { cerrarVisor } from "./visor.js";

export const consultaEscritorioMenu =
  typeof window.matchMedia === "function" ? window.matchMedia("(min-width: 68.75rem)") : null;

let temporizadorAvisoMenu = null;

let indiceResultadoBuscador = -1;

export const MAPA_SECCION_A_VISTA = {
  "seccion-contratos": "vista-dashboard",
  "vista-dashboard": "vista-dashboard",
  "seccion-cargar": "vista-cargar",
  "vista-cargar": "vista-cargar",
  "seccion-analizar": "vista-analizar",
  "vista-analizar": "vista-analizar",
  "seccion-hallazgos": "vista-hallazgos",
  "vista-hallazgos": "vista-hallazgos",
  "seccion-informe": "vista-informe",
  "vista-informe": "vista-informe",
  "seccion-entrega": "vista-entrega",
  "vista-entrega": "vista-entrega",
  "seccion-pago": "vista-pago",
  "vista-pago": "vista-pago",
  "seccion-autorizacion-pago": "vista-autorizacion-pago",
  "vista-autorizacion-pago": "vista-autorizacion-pago",
  "seccion-documentos": "vista-documentos",
  "vista-documentos": "vista-documentos",
};

function esVistaEscritorioMenu() {
  return window.innerWidth >= 1100;
}

function aplicarEstadoSidebarColapsada(colapsada) {
  const marco = elemento("marco-app");
  const boton = elemento("boton-colapsar-sidebar");
  if (!marco) return;
  marco.classList.toggle("marco-app--sidebar-colapsada", Boolean(colapsada));
  if (boton) {
    boton.setAttribute("aria-expanded", String(!colapsada));
  }
}

export function inicializarSidebarColapsable() {
  const boton = elemento("boton-colapsar-sidebar");
  let colapsada = false;
  try {
    colapsada = localStorage.getItem("supervision_sidebar_colapsada") === "1";
  } catch (_err) {
    colapsada = false;
  }
  aplicarEstadoSidebarColapsada(colapsada);
  if (!boton) return;
  boton.addEventListener("click", () => {
    const marco = elemento("marco-app");
    const siguiente = !(marco && marco.classList.contains("marco-app--sidebar-colapsada"));
    aplicarEstadoSidebarColapsada(siguiente);
    try {
      localStorage.setItem("supervision_sidebar_colapsada", siguiente ? "1" : "0");
    } catch (_err) {}
  });
}

export function sincronizarAccesibilidadMenu() {
  const nav = elemento("nav-vistas");
  const sidebar = elemento("barra-lateral");
  const velo = elemento("velo-menu");
  const boton = elemento("boton-menu-movil");
  if (!nav) return;
  if (esVistaEscritorioMenu()) {
    nav.classList.remove("nav-vistas--abierta");
    if (sidebar) sidebar.classList.remove("barra-lateral--abierta");
    if (velo) velo.hidden = true;
    if (boton) boton.setAttribute("aria-expanded", "false");
  }
}

export function mostrarAvisoMenu(mensaje = "") {
  const nodo = elemento("menu-estado-aviso");
  if (!nodo) return;
  if (temporizadorAvisoMenu !== null) {
    clearTimeout(temporizadorAvisoMenu);
    temporizadorAvisoMenu = null;
  }
  if (!mensaje) {
    nodo.textContent = "";
    nodo.hidden = true;
    return;
  }
  nodo.textContent = mensaje;
  nodo.hidden = false;
  temporizadorAvisoMenu = setTimeout(() => {
    temporizadorAvisoMenu = null;
    nodo.hidden = true;
    nodo.textContent = "";
  }, 4500);
}

export function alternarSeccion(idSeccion, forzarExpandir) {
  const seccion = elemento(idSeccion);
  if (!seccion) return;
  const boton = seccion.querySelector(".tarjeta__alternar");
  const idCuerpo = boton ? boton.getAttribute("aria-controls") : "";
  const cuerpo = idCuerpo ? elemento(idCuerpo) : null;
  if (!boton || !cuerpo) return;

  const actual = boton.getAttribute("aria-expanded") === "true";
  const expandir = typeof forzarExpandir === "boolean" ? forzarExpandir : !actual;
  boton.setAttribute("aria-expanded", String(expandir));
  cuerpo.hidden = !expandir;
  seccion.classList.toggle("tarjeta--colapsada", !expandir);
  const etiqueta = boton.querySelector(".tarjeta__alternar-texto");
  if (etiqueta) {
    etiqueta.textContent = expandir ? "Contraer" : "Expandir";
  }
}

export function expandirTodasLasSecciones() {
  for (const seccion of document.querySelectorAll('section.tarjeta[data-colapsable="true"]')) {
    if (!seccion.hidden) alternarSeccion(seccion.id, true);
  }
  alternarBloquesInforme(true);
}

export function contraerTodasLasSecciones() {
  for (const seccion of document.querySelectorAll('section.tarjeta[data-colapsable="true"]')) {
    if (!seccion.hidden) alternarSeccion(seccion.id, false);
  }
}

export function alternarBloquesInforme(abrir) {
  for (const bloque of document.querySelectorAll("#formulario-informe details.bloque-colapsable")) {
    bloque.open = Boolean(abrir);
  }
}

export function abrirMenuMovil() {
  const nav = elemento("nav-vistas");
  const sidebar = elemento("barra-lateral");
  const velo = elemento("velo-menu");
  const boton = elemento("boton-menu-movil");
  if (!nav || !boton || esVistaEscritorioMenu()) return;
  nav.classList.add("nav-vistas--abierta");
  if (sidebar) sidebar.classList.add("barra-lateral--abierta");
  if (velo) velo.hidden = false;
  boton.setAttribute("aria-expanded", "true");
}

export function cerrarMenuMovil({ restaurarFoco = false } = {}) {
  const nav = elemento("nav-vistas");
  const sidebar = elemento("barra-lateral");
  const velo = elemento("velo-menu");
  const boton = elemento("boton-menu-movil");
  if (!nav || !boton) return;
  const estabaAbierto =
    nav.classList.contains("nav-vistas--abierta") ||
    Boolean(sidebar && sidebar.classList.contains("barra-lateral--abierta"));
  nav.classList.remove("nav-vistas--abierta");
  if (sidebar) sidebar.classList.remove("barra-lateral--abierta");
  if (velo) velo.hidden = true;
  boton.setAttribute("aria-expanded", "false");
  if (estabaAbierto && restaurarFoco && !esVistaEscritorioMenu()) {
    boton.focus({ preventScroll: true });
  }
}

export function abrirModalApp(idModal) {
  const modal = elemento(idModal);
  if (!modal) return;
  modal.hidden = false;
  if (typeof modal.showModal === "function" && !modal.open) {
    modal.showModal();
  }
}

export function cerrarModalApp(idModal) {
  const modal = elemento(idModal);
  if (!modal) return;
  if (typeof modal.close === "function" && modal.open) {
    modal.close();
  }
  modal.hidden = true;
}

export function activarTabGuia(idPanel) {
  const tabGuia = elemento("tab-guia-btn");
  const tabEjemplos = elemento("tab-ejemplos-btn");
  const panelGuia = elemento("panel-guia-fuentes");
  const panelEjemplos = elemento("panel-guia-ejemplos");
  if (!panelGuia || !panelEjemplos) return;
  const esEjemplos = idPanel === "panel-guia-ejemplos";
  panelGuia.hidden = esEjemplos;
  panelEjemplos.hidden = !esEjemplos;
  if (tabGuia) {
    tabGuia.classList.toggle("modal-app__tab--activa", !esEjemplos);
    tabGuia.setAttribute("aria-selected", String(!esEjemplos));
  }
  if (tabEjemplos) {
    tabEjemplos.classList.toggle("modal-app__tab--activa", esEjemplos);
    tabEjemplos.setAttribute("aria-selected", String(esEjemplos));
  }
}

export function mostrarVista(idVista, { actualizarHash = true } = {}) {
  const vistaDestino = elemento(idVista);
  if (!vistaDestino) return;

  for (const vista of document.querySelectorAll("main .vista")) {
    const activa = vista.id === idVista;
    vista.hidden = !activa;
    vista.classList.toggle("vista--activa", activa);
  }

  for (const enlace of document.querySelectorAll(".nav-vista")) {
    const activo = enlace.dataset.vistaDestino === idVista;
    enlace.classList.toggle("nav-vista--activo", activo);
    if (activo) enlace.setAttribute("aria-current", "page");
    else enlace.removeAttribute("aria-current");
  }

  if (actualizarHash) {
    const rutaHash = `#/${idVista.replace("vista-", "")}`;
    if (window.location.hash !== rutaHash) {
      try {
        history.replaceState(null, "", rutaHash);
      } catch (_err) {
        window.location.hash = rutaHash;
      }
    }
  }

  cerrarMenuMovil();
  mostrarAvisoMenu("");
  actualizarCopilotoContrato();
  pintarFranjaHallazgoActivo();
  window.scrollTo({ top: 0, behavior: "auto" });
  cargarDatosDeVistaActiva();
}

/**
 * Pide los datos propios de Entrega o Pago. También se usa al recargar la página: la vista se
 * abre antes de que llegue el contrato, y sin esta segunda llamada quedaba en blanco.
 */
export function cargarDatosDeVistaActiva() {
  const idVista = document.querySelector("main .vista--activa")?.id;
  if (idVista === "vista-documentos") {
    if (!estado.analisis) pintarDocumentosGenerables();
    else cargarDocumentosGenerables({ silencioso: true });
    return;
  }
  if (!estado.analisis && !estado.borradorId) return;
  if (idVista === "vista-entrega") cargarEntrega({ silencioso: true });
  if (idVista === "vista-pago") cargarPagos({ silencioso: true });
  if (idVista === "vista-autorizacion-pago") cargarAutorizacionPago({ silencioso: true });
}

function marcarEnlaceActivo(idSeccion) {
  const idVista = MAPA_SECCION_A_VISTA[idSeccion] || "vista-dashboard";
  for (const enlace of document.querySelectorAll(".nav-vista")) {
    const activo = enlace.dataset.vistaDestino === idVista;
    enlace.classList.toggle("nav-vista--activo", activo);
    if (activo) enlace.setAttribute("aria-current", "page");
    else enlace.removeAttribute("aria-current");
  }
}

export function actualizarSeccionActivaPorScroll() {
  // En la arquitectura SPA la navegación activa se determina por la vista visible.
}

export function navegarASeccion(idSeccion) {
  if (idSeccion === "seccion-fuentes") {
    activarTabGuia("panel-guia-fuentes");
    abrirModalApp("modal-guia");
    return;
  }
  if (idSeccion === "seccion-ejemplos") {
    activarTabGuia("panel-guia-ejemplos");
    abrirModalApp("modal-guia");
    return;
  }
  const idVista = MAPA_SECCION_A_VISTA[idSeccion] || "vista-dashboard";
  mostrarVista(idVista);
}

export function resaltarNodoTemporal(nodo) {
  if (!nodo) return;
  nodo.classList.add("bloque-resaltado");
  setTimeout(() => nodo.classList.remove("bloque-resaltado"), 1600);
}

function marcarSubenlaceInformeActivo(idBloque) {
  estado.bloqueInformeActivo = idBloque || "";
  for (const btn of document.querySelectorAll("#informe-subtabs .informe-subtab")) {
    const activo = btn.dataset.bloqueTab === idBloque;
    btn.classList.toggle("informe-subtab--activa", activo);
    btn.setAttribute("aria-selected", String(activo));
  }
}

export function activarBloqueInforme(idBloque) {
  const elegido = BLOQUES_INFORME_IDS.includes(idBloque) ? idBloque : "bloque-aspectos";
  for (const id of BLOQUES_INFORME_IDS) {
    const nodo = elemento(id);
    if (!nodo) continue;
    const esElegido = id === elegido;
    nodo.hidden = !esElegido;
    if (esElegido && nodo.tagName === "DETAILS") {
      nodo.open = true;
    }
  }
  marcarSubenlaceInformeActivo(elegido);
  actualizarNavegacionBloquesInforme(elegido);
  actualizarCopilotoContrato();
}

function actualizarNavegacionBloquesInforme(elegido) {
  const nav = elemento("informe-nav-bloques");
  if (!nav) return;
  const idx = BLOQUES_INFORME_IDS.indexOf(elegido);
  if (idx < 0) {
    nav.replaceChildren();
    return;
  }
  const etiquetaDe = (id) => {
    const tab = document.querySelector(`#informe-subtabs [data-bloque-tab="${id}"]`);
    if (!tab) return id;
    const clon = tab.cloneNode(true);
    const meta = clon.querySelector(".informe-subtab__meta");
    if (meta) meta.remove();
    return (clon.textContent || "").trim();
  };
  nav.replaceChildren();
  const btnPrev = document.createElement("button");
  btnPrev.type = "button";
  btnPrev.className = "boton boton--compacto";
  if (idx > 0) {
    const idPrev = BLOQUES_INFORME_IDS[idx - 1];
    btnPrev.textContent = `← Anterior: ${etiquetaDe(idPrev)}`;
    btnPrev.addEventListener("click", () => {
      activarBloqueInforme(idPrev);
      elemento("informe-subtabs")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  } else {
    btnPrev.textContent = "Inicio del informe";
    btnPrev.disabled = true;
  }

  const indicador = document.createElement("span");
  indicador.className = "informe-nav-bloques__estado";
  indicador.textContent = `Sección ${idx + 1} de ${BLOQUES_INFORME_IDS.length}`;

  const btnSig = document.createElement("button");
  btnSig.type = "button";
  btnSig.className = "boton boton--compacto boton--principal";
  if (idx < BLOQUES_INFORME_IDS.length - 1) {
    const idSig = BLOQUES_INFORME_IDS[idx + 1];
    btnSig.textContent = `Siguiente: ${etiquetaDe(idSig)} →`;
    btnSig.addEventListener("click", () => {
      activarBloqueInforme(idSig);
      elemento("informe-subtabs")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  } else {
    btnSig.textContent = "Fin del informe";
    btnSig.disabled = true;
  }

  nav.append(btnPrev, indicador, btnSig);
}

export function alternarSubindiceInforme(_forzarAbrir) {
  // Reemplazado por subpestañas en #informe-subtabs.
}

export function irABloqueInforme(idBloque, selectorEnfoque = "") {
  const seccionInforme = elemento("seccion-informe");
  const bloque = elemento(idBloque);
  if (!seccionInforme || seccionInforme.hidden || !bloque) return;
  mostrarVista("vista-informe");
  activarBloqueInforme(idBloque);
  const destino = selectorEnfoque ? bloque.querySelector(selectorEnfoque) || bloque : bloque;
  if (selectorEnfoque && destino !== bloque && typeof destino.focus === "function") {
    destino.focus({ preventScroll: true });
  }
  resaltarNodoTemporal(destino);
}

function obtenerIndiceNavegacion() {
  const entradas = [
    {
      grupo: "Sección",
      titulo: "Mis contratos guardados",
      palabras: "historico contratos guardados respaldos copia seguridad buscar",
      ir: () => navegarASeccion("seccion-contratos"),
    },
    {
      grupo: "Sección",
      titulo: "1. Cargar los documentos",
      palabras: "subir cargar archivos pdf word excel xml zip documentos",
      ir: () => navegarASeccion("seccion-cargar"),
    },
    {
      grupo: "Sección",
      titulo: "2. Analizar el expediente y plan de acción",
      palabras: "analizar secop datos abiertos semaforo juridico plan accion que falta",
      ir: () => navegarASeccion("seccion-analizar"),
    },
    {
      grupo: "Ayuda",
      titulo: "Guía de documentos y SECOP II",
      palabras: "guia ayuda items 1 a 9 manual secop descargar",
      ir: () => navegarASeccion("seccion-fuentes"),
    },
    {
      grupo: "Ayuda",
      titulo: "Ejemplos para empezar",
      palabras: "ejemplo practica guiada precontractual completo",
      ir: () => navegarASeccion("seccion-ejemplos"),
    },
    {
      grupo: "Sistema",
      titulo: "Estado de los conjuntos públicos",
      palabras: "conjuntos publicos datos abiertos salud fuentes",
      ir: () => {
        const det = elemento("detalle-fuentes");
        if (det) {
          det.open = true;
          det.scrollIntoView({ behavior: "smooth", block: "start" });
          resaltarNodoTemporal(det);
        }
        cerrarMenuMovil();
      },
    },
  ];

  if (estado.analisis) {
    entradas.push({
      grupo: "Sección",
      titulo: "3. Hallazgos del análisis",
      palabras: "hallazgos alertas reglas legal ingenieria precios financiera",
      ir: () => navegarASeccion("seccion-hallazgos"),
    });
    entradas.push({
      grupo: "Sección",
      titulo: "4. Informe de supervisión GCCON-F-031",
      palabras: "informe word gccon f 031 borrador generar guardar",
      ir: () => navegarASeccion("seccion-informe"),
    });
    entradas.push({
      grupo: "Sección",
      titulo: "5. Recibir bienes y entregas",
      palabras: "entrega bienes recibida remision almacen verificar paso 5",
      ir: () => navegarASeccion("seccion-entrega"),
    });
    entradas.push({
      grupo: "Sección",
      titulo: "6. Tramitar pago y formatos SENA",
      palabras: "pago siif facturas formatos sena tramite paso 6",
      ir: () => navegarASeccion("seccion-pago"),
    });
    entradas.push({
      grupo: "Formato SENA",
      titulo: "Formato GIL-F-010 · Acta de recibo a satisfacción de bienes (.xlsx)",
      palabras: "gil f 010 acta recibo satisfaccion bienes almacen excel formato pago",
      ir: () => {
        mostrarVista("vista-pago");
        abrirFormatoPago("gil-f-010");
      },
    });
    entradas.push({
      grupo: "Formato SENA",
      titulo: "Formato GRF-F-087 · Relación de entradas de almacén (.xlsx)",
      palabras: "grf f 087 relacion notas entrada almacen excel formato pago",
      ir: () => {
        mostrarVista("vista-pago");
        abrirFormatoPago("grf-f-087");
      },
    });
    entradas.push({
      grupo: "Formato SENA",
      titulo: "Formato GRF-F-089 · Comunicación interna registro de obligación (.docx)",
      palabras: "grf f 089 comunicacion interna registro obligacion word formato pago",
      ir: () => {
        mostrarVista("vista-pago");
        abrirFormatoPago("grf-f-089");
      },
    });
    entradas.push({
      grupo: "Autorización de pago",
      titulo: "Paso 7 · Autorización de pago y paquete completo (.zip)",
      palabras: "autorizacion pago paquete fv gf gc correo subdireccion recursos financieros zip",
      ir: () => {
        mostrarVista("vista-autorizacion-pago");
      },
    });
    entradas.push({
      grupo: "Documentos y consultas",
      titulo: "Documentos generables del contrato",
      palabras: "documentos generables descargar informes anexo excel pdf zip qr correo respaldo",
      ir: () => {
        mostrarVista("vista-documentos");
      },
    });
    for (const bloque of construirBloquesInformeResumen()) {
      entradas.push({
        grupo: "Bloque del informe",
        titulo: bloque.titulo,
        palabras: bloque.palabras,
        ir: () => irABloqueInforme(bloque.id),
      });
    }
    for (const [clave, rotulo] of ROTULOS_GENERALES) {
      entradas.push({
        grupo: "Campo del informe",
        titulo: rotulo,
        palabras: `${clave} aspectos generales`,
        ir: () => irABloqueInforme("bloque-aspectos", `[data-clave="${clave}"] input, [data-clave="${clave}"] textarea`),
      });
    }
    for (const hallazgo of estado.hallazgos || []) {
      entradas.push({
        grupo: `Hallazgo (${hallazgo.severidad})`,
        titulo: `${hallazgo.regla} · ${hallazgo.titulo}`,
        palabras: `${hallazgo.perspectiva} ${hallazgo.descripcion || ""}`,
        ir: () => {
          const busq = elemento("filtro-texto-hallazgos");
          if (busq) busq.value = hallazgo.regla;
          estado.filtroHallazgosTexto = hallazgo.regla;
          const selPersp = elemento("filtro-perspectiva");
          const selSev = elemento("filtro-severidad");
          if (selPersp) selPersp.value = "";
          if (selSev) selSev.value = "";
          estado.filtroHallazgosCerteza = "";
          pintarHallazgos();
          navegarASeccion("seccion-hallazgos");
        },
      });
    }
  }
  return entradas;
}

export function cerrarPopoverBuscador({ restaurarFoco = false } = {}) {
  const panel = elemento("panel-buscador-rapido");
  const boton = elemento("boton-abrir-buscador");
  if (!panel) return;
  panel.hidden = true;
  if (boton) {
    boton.setAttribute("aria-expanded", "false");
    if (restaurarFoco) boton.focus({ preventScroll: true });
  }
}

export function alternarPopoverBuscador(forzarAbrir) {
  const panel = elemento("panel-buscador-rapido");
  const boton = elemento("boton-abrir-buscador");
  const entrada = elemento("buscador-navegacion");
  if (!panel) return;
  const abrir = typeof forzarAbrir === "boolean" ? forzarAbrir : panel.hidden;
  panel.hidden = !abrir;
  if (boton) boton.setAttribute("aria-expanded", String(abrir));
  if (abrir) {
    cerrarMenuCuenta();
    if (entrada) entrada.focus({ preventScroll: true });
  }
}

export function cerrarMenuCuenta() {
  const panel = elemento("menu-cuenta-panel");
  const boton = elemento("menu-cuenta-trigger");
  if (!panel) return;
  panel.hidden = true;
  if (boton) boton.setAttribute("aria-expanded", "false");
}

export function alternarMenuCuenta(forzarAbrir) {
  const panel = elemento("menu-cuenta-panel");
  const boton = elemento("menu-cuenta-trigger");
  if (!panel) return;
  const abrir = typeof forzarAbrir === "boolean" ? forzarAbrir : panel.hidden;
  panel.hidden = !abrir;
  if (boton) boton.setAttribute("aria-expanded", String(abrir));
  if (abrir) cerrarPopoverBuscador();
}

export function cerrarBuscadorNavegacion({ limpiarTexto = false, cerrarPanel = false } = {}) {
  const entrada = elemento("buscador-navegacion");
  const panel = elemento("resultados-buscador-navegacion");
  const btnLimpiar = elemento("limpiar-buscador-navegacion");
  indiceResultadoBuscador = -1;
  if (limpiarTexto && entrada) entrada.value = "";
  if (btnLimpiar && entrada) btnLimpiar.hidden = (entrada.value || "").trim() === "";
  if (entrada) entrada.setAttribute("aria-expanded", "false");
  if (panel) {
    panel.replaceChildren();
    panel.hidden = true;
  }
  if (cerrarPanel) cerrarPopoverBuscador();
}

export function resaltarResultadoBuscador(indice) {
  const panel = elemento("resultados-buscador-navegacion");
  if (!panel) return;
  const items = Array.from(panel.querySelectorAll(".menu-buscador__item"));
  if (!items.length) {
    indiceResultadoBuscador = -1;
    return;
  }
  indiceResultadoBuscador = Math.max(0, Math.min(indice, items.length - 1));
  items.forEach((btn, i) => {
    btn.classList.toggle("menu-buscador__item--activo", i === indiceResultadoBuscador);
  });
  items[indiceResultadoBuscador].scrollIntoView({ block: "nearest" });
}

export function actualizarBuscadorNavegacion() {
  const entrada = elemento("buscador-navegacion");
  const panel = elemento("resultados-buscador-navegacion");
  const btnLimpiar = elemento("limpiar-buscador-navegacion");
  if (!entrada || !panel) return;

  const crudo = (entrada.value || "").trim();
  if (btnLimpiar) btnLimpiar.hidden = crudo === "";
  indiceResultadoBuscador = -1;
  panel.replaceChildren();
  if (!crudo) {
    panel.hidden = true;
    entrada.setAttribute("aria-expanded", "false");
    return;
  }

  const consulta = normalizarTextoSimple(crudo);
  const coincidencias = obtenerIndiceNavegacion()
    .filter((item) => {
      const textoCompleto = normalizarTextoSimple(`${item.grupo} ${item.titulo} ${item.palabras}`);
      return textoCompleto.includes(consulta);
    })
    .slice(0, 8);

  if (!coincidencias.length) {
    const vacio = document.createElement("p");
    vacio.className = "menu-buscador__vacio";
    vacio.textContent = `Sin coincidencias para «${crudo}». Prueba con póliza, pagos, obligaciones, firmas o sección 7.`;
    panel.append(vacio);
    panel.hidden = false;
    entrada.setAttribute("aria-expanded", "true");
    return;
  }

  for (const item of coincidencias) {
    const boton = document.createElement("button");
    boton.type = "button";
    boton.className = "menu-buscador__item";
    const grupo = document.createElement("span");
    grupo.className = "menu-buscador__item-grupo";
    grupo.textContent = item.grupo;
    const titulo = document.createElement("span");
    titulo.textContent = item.titulo;
    boton.append(grupo, titulo);
    boton.addEventListener("click", () => {
      cerrarBuscadorNavegacion({ limpiarTexto: true, cerrarPanel: true });
      item.ir();
    });
    panel.append(boton);
  }
  panel.hidden = false;
  entrada.setAttribute("aria-expanded", "true");
}

/* Devuelve ``false`` si la persona prefirió conservar los cambios del contrato abierto. */
export async function iniciarNuevoContrato() {
  if (estado.cambiosSinGuardar) {
    const continuar = await confirmarAccion({
      titulo: "Descartar cambios sin guardar",
      mensaje: "Tienes cambios pendientes en el informe actual. ¿Deseas abrir un contrato nuevo?",
      textoConfirmar: "Abrir espacio nuevo",
    });
    if (!continuar) return false;
  }
  cancelarAutoguardado();
  recordarContratoActivo("");
  estado.expediente = "";
  estado.carpeta = "";
  estado.analisis = "";
  estado.borradorId = "";
  estado.informe = null;
  estado.expedienteDatos = null;
  estado.hallazgos = [];
  estado.documentos = [];
  estado.documentosVisuales = [];
  estado.cobertura = null;
  estado.abriendoContrato = "";
  estado.inventarioPendiente = false;
  estado.subindiceInformePlegado = false;
  estado.bloqueInformeActivo = "";
  estado.filtroHallazgosTexto = "";
  estado.filtroHallazgosCerteza = "";
  estado.filtroHallazgosTipoCorreccion = "";
  estado.filtroHallazgosDestino = "";
  estado.filtroHallazgosGestion = "";
  estado.filtroHallazgosReglas = [];
  estado.hallazgoActivo = null;
  estado.hallazgoActivoResuelto = false;
  estado.filtroObligacionesTexto = "";
  pintarFranjaHallazgoActivo();
  estado.entrega = null;
  estado.filtroEntrega = "todos";
  pintarEntrega();
  for (const idCampo of ["buscador-navegacion", "filtro-texto-hallazgos", "filtro-texto-obligaciones"]) {
    const campo = elemento(idCampo);
    if (campo) campo.value = "";
  }
  actualizarBuscadorNavegacion();
  if (estado.visor && estado.visor.cacheVistas) {
    estado.visor.cacheVistas.clear();
  }
  marcarCambiosSinGuardar(false);

  const entrada = elemento("archivos");
  if (entrada) entrada.value = "";
  pintarDocumentos([]);
  pintarFuentes();
  cerrarVisor();

  for (const id of [
    "resumen",
    "datos-proceso",
    "secop-abierto",
    "plan-accion",
    "seccion-hallazgos",
    "seccion-informe",
    "aviso-imagenes-informe",
  ]) {
    const nodo = elemento(id);
    if (nodo) nodo.hidden = true;
  }
  mostrarAviso("aviso-analisis", "Espacio listo para cargar un contrato nuevo.");
  pintarContratos();
  actualizarResumenMenu();
  navegarASeccion("seccion-cargar");
  return true;
}

export function confirmarAccion({
  titulo = "Confirmar eliminación",
  mensaje = "¿Seguro que deseas continuar?",
  detalles = [],
  textoConfirmar = "Eliminar definitivamente",
  textoCancelar = "Cancelar",
  esPeligroso = true,
}) {
  const dialogo = elemento("dialogo-confirmacion");
  const nodoTitulo = elemento("confirmacion-titulo");
  const nodoMensaje = elemento("confirmacion-mensaje");
  const nodoDetalles = elemento("confirmacion-detalles");
  const btnCancelar = elemento("confirmacion-cancelar");
  const btnAceptar = elemento("confirmacion-aceptar");
  if (!dialogo || !nodoTitulo || !nodoMensaje || !btnCancelar || !btnAceptar) {
    return Promise.resolve(false);
  }

  const enfoquePrevio = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  nodoTitulo.textContent = titulo;
  nodoMensaje.textContent = mensaje;
  btnAceptar.textContent = textoConfirmar;
  btnAceptar.classList.toggle("boton--peligro", esPeligroso);
  btnCancelar.textContent = textoCancelar;

  if (nodoDetalles) {
    nodoDetalles.innerHTML = "";
    if (detalles.length) {
      for (const detalle of detalles) {
        const li = document.createElement("li");
        li.textContent = detalle;
        nodoDetalles.append(li);
      }
      nodoDetalles.hidden = false;
    } else {
      nodoDetalles.hidden = true;
    }
  }

  return new Promise((resolver) => {
    let resuelto = false;
    const cerrar = (aceptado) => {
      if (resuelto) return;
      resuelto = true;
      btnCancelar.removeEventListener("click", alCancelar);
      btnAceptar.removeEventListener("click", alAceptar);
      dialogo.removeEventListener("cancel", alCancelarDialogo);
      dialogo.removeEventListener("click", alClicFondo);
      if (dialogo.open && typeof dialogo.close === "function") {
        dialogo.close();
      }
      dialogo.hidden = true;
      if (enfoquePrevio && typeof enfoquePrevio.focus === "function") {
        enfoquePrevio.focus();
      }
      resolver(aceptado);
    };
    const alCancelar = () => cerrar(false);
    const alAceptar = () => cerrar(true);
    const alCancelarDialogo = (evento) => {
      evento.preventDefault();
      cerrar(false);
    };
    const alClicFondo = (evento) => {
      if (evento.target === dialogo) cerrar(false);
    };

    btnCancelar.addEventListener("click", alCancelar);
    btnAceptar.addEventListener("click", alAceptar);
    dialogo.addEventListener("cancel", alCancelarDialogo);
    dialogo.addEventListener("click", alClicFondo);

    dialogo.hidden = false;
    if (!dialogo.open && typeof dialogo.showModal === "function") {
      dialogo.showModal();
    }
    btnCancelar.focus();
  });
}


export function obtenerIndiceResultadoBuscador() {
  return indiceResultadoBuscador;
}
