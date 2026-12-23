/* Orquestador principal de arranque y eventos globales (ES Modules nativos). */

import { abrirAnalisis, analizar, consultarSecopPublico, contrastarSecopAnalisis, limpiarConsultaSecop } from "./modulos/analizar.js";
import { cargarCatalogo, cargarFuentes, cargarSalud, comprobarFuentes, crearRespaldoAhora, descargarRespaldoProyecto, restaurarDesdeRespaldo } from "./modulos/api.js";
import { cargarEstadoAuth, conectarEventosAuth } from "./modulos/auth.js";
import { agregarDocumentos, analizarEjemploPrecontractual, cargarArchivos, cargarEjemplo, descargarEjemploCompleto, descargarEjemploPrecontractual, pintarDocumentos } from "./modulos/cargar.js";
import { actualizarDashboardDetalle, agregarDocumentosAContrato, cargarHistorico, contratosFiltradosYOrdenados, eliminarContratosEnLote, limpiarCarpetasHuerfanas, pintarContratos } from "./modulos/dashboard.js";
import { conectarEventosAutorizacionPago } from "./modulos/autorizacion_pago.js";
import { conectarEventosDocumentosGenerables } from "./modulos/documentos_generables.js";
import { conectarEventosEntrega } from "./modulos/entrega.js";
import { conectarEventosPagos } from "./modulos/pago.js";
import { elemento, estado, leerContratoActivo, mostrarAviso, texto } from "./modulos/estado.js";
import { abrirSoporteHallazgoActivo, cerrarFranjaHallazgoActivo, irASiguienteHallazgoPendiente, pintarHallazgos } from "./modulos/hallazgos.js";
import { aplicarBorradorCompleto, aplicarModificacionAlInforme, aplicarPeriodoYConstancia, asegurarDetalleModificacion, cargarTramiteModificacion, confirmarObligacionesVisibles, copiarCorreoTramite, descargarAnexo, descargarItemsExcel, exportarExcelModificacion, extraerArchivosExcelModificacion, formalizarModificacionEnContrato, formatearFechaCorta, generarInforme, guardarInforme, importarSolicitudCsvModificacion, limpiarSoportesModificacion, marcarCambiosSinGuardar, marcarObligacionesEventuales, parsearMontoLocal, pintarAvance, pintarDiagnosticoModificacionLocal, pintarGarantias, pintarObligaciones, pintarSeguridadSocial, pintarTablaItemsModificacion, recalcularAvanceLocal, subirSoportesModificacion, sugerirTopeModificacion, verificarBitacoraModificacion } from "./modulos/informe.js";
import { abrirMenuMovil, abrirModalApp, activarBloqueInforme, activarTabGuia, actualizarBuscadorNavegacion, actualizarSeccionActivaPorScroll, alternarBloquesInforme, alternarMenuCuenta, alternarPopoverBuscador, alternarSeccion, alternarSubindiceInforme, cargarDatosDeVistaActiva, cerrarBuscadorNavegacion, cerrarMenuCuenta, cerrarMenuMovil, cerrarModalApp, cerrarPopoverBuscador, consultaEscritorioMenu, contraerTodasLasSecciones, expandirTodasLasSecciones, inicializarSidebarColapsable, iniciarNuevoContrato, irABloqueInforme, mostrarAvisoMenu, mostrarVista, navegarASeccion, obtenerIndiceResultadoBuscador, resaltarNodoTemporal, resaltarResultadoBuscador, sincronizarAccesibilidadMenu } from "./modulos/navegacion.js";
import { abrirVisor, actualizarVisor, actualizarZoomImagen, cambiarPestanaVisor, cerrarVisor, copiarAlPortapapeles, ejecutarBusquedaVisor, limpiarBusquedaVisor, moverCoincidenciaVisor, textoCompletoVista, textoDePaginaVista } from "./modulos/visor.js";

function conectarEventos() {
  for (const boton of document.querySelectorAll(".tarjeta__alternar")) {
    boton.addEventListener("click", () => {
      alternarSeccion(boton.dataset.alternar);
    });
  }
  for (const enlace of document.querySelectorAll(".menu-enlace")) {
    enlace.addEventListener("click", (e) => {
      e.preventDefault();
      if (enlace.getAttribute("aria-disabled") === "true") {
        mostrarAvisoMenu("Carga documentos y ejecuta el análisis para habilitar esta sección.");
        return;
      }
      navegarASeccion(enlace.dataset.destino);
    });
  }
  const btnSubindice = elemento("boton-alternar-subindice");
  if (btnSubindice) {
    btnSubindice.addEventListener("click", () => alternarSubindiceInforme());
  }
  for (const enlace of document.querySelectorAll("#panel-resumen [data-destino]")) {
    enlace.addEventListener("click", (e) => {
      e.preventDefault();
      if (enlace.getAttribute("aria-disabled") === "true") return;
      navegarASeccion(enlace.dataset.destino);
    });
  }
  const revisionPrevia = elemento("revision-previa");
  if (revisionPrevia) {
    revisionPrevia.addEventListener("click", (e) => {
      const enlace = e.target.closest("[data-destino]");
      if (!enlace) return;
      e.preventDefault();
      navegarASeccion(enlace.dataset.destino);
    });
  }
  inicializarSidebarColapsable();
  const botonMenuMovil = elemento("boton-menu-movil");
  if (botonMenuMovil) {
    botonMenuMovil.addEventListener("click", () => {
      const abierto = botonMenuMovil.getAttribute("aria-expanded") === "true";
      if (abierto) cerrarMenuMovil({ restaurarFoco: true });
      else abrirMenuMovil();
    });
  }
  const botonCerrarMenu = elemento("boton-cerrar-menu");
  if (botonCerrarMenu) {
    botonCerrarMenu.addEventListener("click", () => cerrarMenuMovil({ restaurarFoco: true }));
  }
  const veloMenu = elemento("velo-menu");
  if (veloMenu) {
    veloMenu.addEventListener("click", () => cerrarMenuMovil({ restaurarFoco: true }));
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") cerrarMenuMovil({ restaurarFoco: true });
  });
  if (consultaEscritorioMenu && typeof consultaEscritorioMenu.addEventListener === "function") {
    consultaEscritorioMenu.addEventListener("change", sincronizarAccesibilidadMenu);
  }
  window.addEventListener("resize", sincronizarAccesibilidadMenu, { passive: true });

  const botonExpandirTodo = elemento("boton-expandir-todo");
  if (botonExpandirTodo) botonExpandirTodo.addEventListener("click", expandirTodasLasSecciones);
  const botonContraerTodo = elemento("boton-contraer-todo");
  if (botonContraerTodo) botonContraerTodo.addEventListener("click", contraerTodasLasSecciones);
  const botonExpandirInforme = elemento("boton-expandir-informe");
  if (botonExpandirInforme) {
    botonExpandirInforme.addEventListener("click", () => alternarBloquesInforme(true));
  }
  const botonContraerInforme = elemento("boton-contraer-informe");
  if (botonContraerInforme) {
    botonContraerInforme.addEventListener("click", () => alternarBloquesInforme(false));
  }
  for (const enlace of document.querySelectorAll("[data-vista-destino]")) {
    enlace.addEventListener("click", (e) => {
      e.preventDefault();
      if (enlace.getAttribute("aria-disabled") === "true") {
        mostrarAvisoMenu("Carga documentos y ejecuta el análisis para habilitar esta sección.");
        return;
      }
      mostrarVista(enlace.dataset.vistaDestino);
    });
  }
  for (const acceso of document.querySelectorAll("[data-acceso-bloque]")) {
    acceso.addEventListener("click", () => {
      if (!estado.analisis || !estado.informe) {
        mostrarAvisoMenu("Carga y analiza un contrato para abrir este bloque del informe.");
        return;
      }
      irABloqueInforme(acceso.dataset.accesoBloque);
      cerrarMenuMovil();
    });
  }
  for (const mBtn of document.querySelectorAll("[data-mision]")) {
    mBtn.addEventListener("click", () => {
      const mision = mBtn.dataset.mision;
      if (mision === "informe") {
        if (!estado.analisis || !estado.informe) {
          mostrarAvisoMenu("Analiza el expediente primero para abrir el informe mensual.");
          mostrarVista("vista-analizar");
          return;
        }
        irABloqueInforme("bloque-aspectos");
      } else if (mision === "entrega") {
        if (!estado.analisis && !estado.borradorId) {
          mostrarAvisoMenu("Carga documentos primero para registrar entregas.");
          mostrarVista("vista-cargar");
          return;
        }
        mostrarVista("vista-entrega");
      } else if (mision === "adicion") {
        if (!estado.analisis || !estado.informe) {
          mostrarAvisoMenu("Analiza el expediente primero para tramitar una adición.");
          mostrarVista("vista-analizar");
          return;
        }
        irABloqueInforme("bloque-modificacion");
      } else if (mision === "pago") {
        if (!estado.analisis && !estado.borradorId) {
          mostrarAvisoMenu("Carga documentos primero para iniciar un trámite de pago.");
          mostrarVista("vista-cargar");
          return;
        }
        mostrarVista("vista-pago");
      }
    });
  }
  for (const btnVisor of [elemento("acceso-sidebar-visor"), elemento("dash-btn-visor")]) {
    if (!btnVisor) continue;
    btnVisor.addEventListener("click", () => {
      const hayDocs = Boolean((estado.documentos && estado.documentos.length) || estado.analisis || estado.borradorId);
      if (!hayDocs) {
        mostrarAvisoMenu("Carga documentos primero para abrir el centro documental.");
        return;
      }
      abrirVisor("", 1, "vista");
      cerrarMenuMovil();
    });
  }
  for (const tab of document.querySelectorAll("#informe-subtabs .informe-subtab")) {
    tab.addEventListener("click", () => {
      activarBloqueInforme(tab.dataset.bloqueTab);
    });
  }
  for (const boton of [
    elemento("boton-nuevo-contrato"),
    elemento("boton-nuevo-contrato-dash"),
    elemento("boton-vacio-nuevo"),
  ]) {
    if (boton) boton.addEventListener("click", () => abrirModalApp("modal-nuevo-contrato"));
  }
  const btnAbrirSistema = elemento("boton-abrir-sistema");
  if (btnAbrirSistema) btnAbrirSistema.addEventListener("click", () => abrirModalApp("modal-sistema"));
  for (const b of [elemento("boton-abrir-respaldos"), elemento("boton-abrir-respaldos-dash")]) {
    if (b) b.addEventListener("click", () => abrirModalApp("modal-respaldos"));
  }
  for (const b of [elemento("boton-abrir-guia"), elemento("boton-abrir-guia-dash")]) {
    if (b) {
      b.addEventListener("click", () => {
        activarTabGuia("panel-guia-fuentes");
        abrirModalApp("modal-guia");
      });
    }
  }
  const btnVacioEjemplo = elemento("boton-vacio-ejemplo");
  if (btnVacioEjemplo) {
    btnVacioEjemplo.addEventListener("click", () => {
      activarTabGuia("panel-guia-ejemplos");
      abrirModalApp("modal-guia");
    });
  }
  for (const [idBtn, idModal] of [
    ["cerrar-modal-nuevo", "modal-nuevo-contrato"],
    ["cerrar-modal-sistema", "modal-sistema"],
    ["cerrar-modal-respaldos", "modal-respaldos"],
    ["cerrar-modal-guia", "modal-guia"],
    ["cerrar-modal-foto", "modal-foto-entrega"],
  ]) {
    const btnCerrar = elemento(idBtn);
    if (btnCerrar) btnCerrar.addEventListener("click", () => cerrarModalApp(idModal));
    const dialog = elemento(idModal);
    if (dialog) {
      dialog.addEventListener("click", (e) => {
        if (e.target === dialog) cerrarModalApp(idModal);
      });
      dialog.addEventListener("cancel", (e) => {
        e.preventDefault();
        cerrarModalApp(idModal);
      });
    }
  }
  const tabGuiaBtn = elemento("tab-guia-btn");
  if (tabGuiaBtn) tabGuiaBtn.addEventListener("click", () => activarTabGuia("panel-guia-fuentes"));
  const tabEjemplosBtn = elemento("tab-ejemplos-btn");
  if (tabEjemplosBtn) tabEjemplosBtn.addEventListener("click", () => activarTabGuia("panel-guia-ejemplos"));

  const formModal = elemento("formulario-carga-modal");
  if (formModal) {
    formModal.addEventListener("submit", async (e) => {
      e.preventDefault();
      const inputModal = elemento("archivos-modal");
      const inputPrincipal = elemento("archivos");
      if (!inputModal || !inputModal.files || !inputModal.files.length) {
        mostrarAviso("aviso-modal-nuevo", "Selecciona al menos un archivo para crear el contrato.", true);
        return;
      }
      if (!(await iniciarNuevoContrato())) return;
      if (inputPrincipal) {
        if (typeof DataTransfer === "function") {
          const transferencia = new DataTransfer();
          for (const archivo of inputModal.files) {
            transferencia.items.add(archivo);
          }
          inputPrincipal.files = transferencia.files;
          inputModal.value = "";
        } else {
          inputPrincipal.files = inputModal.files;
        }
      }
      cerrarModalApp("modal-nuevo-contrato");
      mostrarVista("vista-cargar");
      const formPrincipal = elemento("formulario-carga");
      if (formPrincipal) {
        formPrincipal.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
      }
    });
  }
  const btnIrCargarVacio = elemento("boton-ir-cargar-vacio");
  if (btnIrCargarVacio) {
    btnIrCargarVacio.addEventListener("click", async () => {
      if (!(await iniciarNuevoContrato())) return;
      cerrarModalApp("modal-nuevo-contrato");
      mostrarVista("vista-cargar");
    });
  }
  const btnModalEjemplo = elemento("boton-modal-ejemplo");
  if (btnModalEjemplo) {
    btnModalEjemplo.addEventListener("click", () => {
      cerrarModalApp("modal-nuevo-contrato");
      activarTabGuia("panel-guia-ejemplos");
      abrirModalApp("modal-guia");
    });
  }
  const dashBtnSoportes = elemento("dash-btn-agregar-soportes");
  if (dashBtnSoportes) {
    dashBtnSoportes.addEventListener("click", () => {
      const clave = estado.analisis || estado.borradorId;
      if (!clave) return;
      estado.contratoParaAgregar = clave;
      const inputDirecto = elemento("archivos-contrato-directo");
      if (inputDirecto) inputDirecto.click();
    });
  }
  const dashBtnInforme = elemento("dash-btn-ir-informe");
  if (dashBtnInforme) {
    dashBtnInforme.addEventListener("click", () => mostrarVista("vista-informe"));
  }
  conectarEventosEntrega();

  const btnAbrirBuscador = elemento("boton-abrir-buscador");
  if (btnAbrirBuscador) {
    btnAbrirBuscador.addEventListener("click", () => alternarPopoverBuscador());
  }
  const btnCuenta = elemento("menu-cuenta-trigger");
  if (btnCuenta) {
    btnCuenta.addEventListener("click", () => alternarMenuCuenta());
  }
  document.addEventListener("click", (e) => {
    const buscadorWrap = elemento("buscador-desplegable");
    if (buscadorWrap && !buscadorWrap.contains(e.target)) {
      cerrarPopoverBuscador();
    }
    const cuentaWrap = elemento("usuario-barra");
    if (cuentaWrap && !cuentaWrap.contains(e.target)) {
      cerrarMenuCuenta();
    }
    for (const menu of document.querySelectorAll("details.menu-fila[open]")) {
      if (!menu.contains(e.target)) menu.open = false;
    }
  });
  const btnToggleIndice = elemento("boton-toggle-indice-informe");
  const asideIndice = elemento("informe-indice-lateral");
  if (btnToggleIndice && asideIndice) {
    btnToggleIndice.addEventListener("click", () => {
      const abierto = asideIndice.classList.toggle("informe-indice-lateral--abierto");
      btnToggleIndice.setAttribute("aria-expanded", String(abierto));
    });
    const subtabs = elemento("informe-subtabs");
    if (subtabs) {
      subtabs.addEventListener("click", (e) => {
        if (e.target.closest(".informe-subtab")) {
          asideIndice.classList.remove("informe-indice-lateral--abierto");
          btnToggleIndice.setAttribute("aria-expanded", "false");
        }
      });
    }
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      alternarPopoverBuscador(true);
    } else if (e.key === "Escape") {
      cerrarPopoverBuscador();
      cerrarMenuCuenta();
    }
  });

  const buscadorNav = elemento("buscador-navegacion");
  if (buscadorNav) {
    buscadorNav.addEventListener("input", actualizarBuscadorNavegacion);
    buscadorNav.addEventListener("keydown", (e) => {
      const panel = elemento("resultados-buscador-navegacion");
      const items = panel ? Array.from(panel.querySelectorAll(".menu-buscador__item")) : [];
      if (e.key === "ArrowDown" && items.length) {
        e.preventDefault();
        resaltarResultadoBuscador(obtenerIndiceResultadoBuscador() + 1);
      } else if (e.key === "ArrowUp" && items.length) {
        e.preventDefault();
        resaltarResultadoBuscador(obtenerIndiceResultadoBuscador() <= 0 ? items.length - 1 : obtenerIndiceResultadoBuscador() - 1);
      } else if (e.key === "Enter" && items.length) {
        e.preventDefault();
        const objetivo = items[obtenerIndiceResultadoBuscador() >= 0 ? obtenerIndiceResultadoBuscador() : 0];
        if (objetivo) objetivo.click();
      } else if (e.key === "Escape") {
        cerrarBuscadorNavegacion({ limpiarTexto: true, cerrarPanel: true });
      }
    });
  }
  const btnLimpiarNav = elemento("limpiar-buscador-navegacion");
  if (btnLimpiarNav) {
    btnLimpiarNav.addEventListener("click", () => {
      cerrarBuscadorNavegacion({ limpiarTexto: true });
      if (buscadorNav) buscadorNav.focus();
    });
  }

  for (const ficha of document.querySelectorAll("#resumen [data-salto-severidad]")) {
    ficha.addEventListener("click", () => {
      const sev = ficha.dataset.saltoSeveridad || "";
      const selSev = elemento("filtro-severidad");
      const selPersp = elemento("filtro-perspectiva");
      const busqH = elemento("filtro-texto-hallazgos");
      if (selSev) selSev.value = sev;
      if (selPersp) selPersp.value = "";
      if (busqH) busqH.value = "";
      estado.filtroHallazgosTexto = "";
      estado.filtroHallazgosCerteza = "";
      pintarHallazgos();
      navegarASeccion("seccion-hallazgos");
    });
  }
  const fichaPendientes = elemento("ficha-resumen-pendientes");
  if (fichaPendientes) {
    fichaPendientes.addEventListener("click", () => navegarASeccion("seccion-informe"));
  }

  for (const btnSaltoMod of document.querySelectorAll("[data-mod-salto]")) {
    btnSaltoMod.addEventListener("click", () => {
      const destino = elemento(btnSaltoMod.dataset.modSalto);
      if (!destino) return;
      if (destino.tagName === "DETAILS") destino.open = true;
      destino.scrollIntoView({ behavior: "smooth", block: "start" });
      resaltarNodoTemporal(destino);
    });
  }

  const botonSubirInicio = elemento("boton-subir-inicio");
  if (botonSubirInicio) {
    const actualizarBotonSubir = () => {
      botonSubirInicio.hidden = window.scrollY < 900;
    };
    window.addEventListener("scroll", actualizarBotonSubir, { passive: true });
    botonSubirInicio.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    actualizarBotonSubir();
  }

  let programadoScrollMenu = false;
  window.addEventListener(
    "scroll",
    () => {
      if (programadoScrollMenu) return;
      programadoScrollMenu = true;
      window.requestAnimationFrame(() => {
        programadoScrollMenu = false;
        actualizarSeccionActivaPorScroll();
      });
    },
    { passive: true }
  );

  const buscador = elemento("buscar-contratos");
  if (buscador) {
    buscador.addEventListener("input", () => {
      estado.filtroContratos = buscador.value;
      pintarContratos();
    });
  }
  const filtroEstado = elemento("filtro-estado-contratos");
  if (filtroEstado) {
    filtroEstado.addEventListener("change", () => {
      estado.filtroEstadoContratos = filtroEstado.value;
      pintarContratos();
    });
  }
  const ordenContratos = elemento("orden-contratos");
  if (ordenContratos) {
    ordenContratos.addEventListener("change", () => {
      estado.ordenContratos = ordenContratos.value;
      pintarContratos();
    });
  }
  const seleccionarTodos = elemento("seleccionar-todos-contratos");
  if (seleccionarTodos) {
    seleccionarTodos.addEventListener("change", () => {
      const visibles = contratosFiltradosYOrdenados();
      for (const fila of visibles) {
        if (estado.eliminandoContratos.has(fila.identificador)) continue;
        if (seleccionarTodos.checked) {
          estado.contratosSeleccionados.add(fila.identificador);
        } else {
          estado.contratosSeleccionados.delete(fila.identificador);
        }
      }
      pintarContratos();
    });
  }
  const botonEliminarSeleccionados = elemento("boton-eliminar-seleccionados");
  if (botonEliminarSeleccionados) {
    botonEliminarSeleccionados.addEventListener("click", () => {
      const claves = Array.from(estado.contratosSeleccionados);
      eliminarContratosEnLote(
        claves,
        "Eliminar contratos seleccionados",
        `¿Seguro que deseas eliminar los ${claves.length} contratos seleccionados y sus documentos? Esta acción no se puede deshacer.`
      );
    });
  }
  const botonLimpiarSinCarpeta = elemento("boton-limpiar-sin-carpeta");
  if (botonLimpiarSinCarpeta) {
    botonLimpiarSinCarpeta.addEventListener("click", () => {
      const claves = estado.contratos
        .filter((f) => f.carpeta_disponible === false)
        .map((f) => f.identificador);
      eliminarContratosEnLote(
        claves,
        "Limpiar registros sin carpeta en disco",
        `Se encontraron ${claves.length} registros antiguos sin carpeta en el almacén. ¿Deseas eliminarlos definitivamente?`
      );
    });
  }
  const botonLimpiarBorradores = elemento("boton-limpiar-borradores");
  if (botonLimpiarBorradores) {
    botonLimpiarBorradores.addEventListener("click", () => {
      const claves = estado.contratos
        .filter((f) => f.estado === "cargado")
        .map((f) => f.identificador);
      eliminarContratosEnLote(
        claves,
        "Limpiar borradores pendientes de análisis",
        `Se eliminarán ${claves.length} expedientes cargados que aún no han sido analizados (los contratos analizados y con informe no se tocan).`
      );
    });
  }
  const botonLimpiarHuerfanas = elemento("boton-limpiar-huerfanas");
  if (botonLimpiarHuerfanas) {
    botonLimpiarHuerfanas.addEventListener("click", limpiarCarpetasHuerfanas);
  }
  const botonLimpiarBusqueda = elemento("boton-limpiar-busqueda");
  if (botonLimpiarBusqueda) {
    botonLimpiarBusqueda.addEventListener("click", () => {
      estado.filtroContratos = "";
      estado.filtroEstadoContratos = "todos";
      if (buscador) buscador.value = "";
      if (filtroEstado) filtroEstado.value = "todos";
      mostrarAviso("aviso-contratos", "");
      pintarContratos();
    });
  }
  const archivosContratoDirecto = elemento("archivos-contrato-directo");
  if (archivosContratoDirecto) {
    archivosContratoDirecto.addEventListener("change", agregarDocumentosAContrato);
  }
  const botonCrearRespaldo = elemento("boton-crear-respaldo");
  if (botonCrearRespaldo) {
    botonCrearRespaldo.addEventListener("click", crearRespaldoAhora);
  }
  const botonDescargarRespaldo = elemento("boton-descargar-respaldo");
  if (botonDescargarRespaldo) {
    botonDescargarRespaldo.addEventListener("click", descargarRespaldoProyecto);
  }
  const botonRestaurarRespaldo = elemento("boton-restaurar-respaldo");
  const archivoRestaurarRespaldo = elemento("archivo-restaurar-respaldo");
  if (botonRestaurarRespaldo && archivoRestaurarRespaldo) {
    botonRestaurarRespaldo.addEventListener("click", () => archivoRestaurarRespaldo.click());
    archivoRestaurarRespaldo.addEventListener("change", restaurarDesdeRespaldo);
  }

  elemento("formulario-carga").addEventListener("submit", cargarArchivos);
  const filtroDocs = elemento("filtro-documentos");
  if (filtroDocs) {
    filtroDocs.addEventListener("input", () => {
      estado.filtroDocumentos = filtroDocs.value;
      pintarDocumentos(estado.documentos);
    });
  }
  const filtroEtapaDocs = elemento("filtro-etapa-documentos");
  if (filtroEtapaDocs) {
    filtroEtapaDocs.addEventListener("change", () => {
      estado.filtroEtapaDocumentos = filtroEtapaDocs.value;
      pintarDocumentos(estado.documentos);
    });
  }
  const botonVistaDocs = elemento("boton-vista-documentos");
  if (botonVistaDocs) {
    botonVistaDocs.addEventListener("click", () => {
      estado.vistaDocumentosTabla = !estado.vistaDocumentosTabla;
      pintarDocumentos(estado.documentos);
    });
  }
  elemento("boton-agregar-documentos").addEventListener("click", () => {
    elemento("archivos-adicionales").click();
  });
  elemento("archivos-adicionales").addEventListener("change", agregarDocumentos);
  elemento("boton-ejemplo").addEventListener("click", cargarEjemplo);
  elemento("boton-comprobar-fuentes").addEventListener("click", comprobarFuentes);
  elemento("boton-analizar").addEventListener("click", analizar);
  elemento("formulario-secop").addEventListener("submit", consultarSecopPublico);
  elemento("boton-limpiar-secop").addEventListener("click", limpiarConsultaSecop);
  elemento("boton-contrastar-secop").addEventListener("click", contrastarSecopAnalisis);
  elemento("filtro-perspectiva").addEventListener("change", pintarHallazgos);
  elemento("filtro-severidad").addEventListener("change", () => {
    estado.filtroHallazgosCerteza = "";
    pintarHallazgos();
  });
  const filtroTextoHallazgos = elemento("filtro-texto-hallazgos");
  if (filtroTextoHallazgos) {
    filtroTextoHallazgos.addEventListener("input", () => {
      estado.filtroHallazgosTexto = filtroTextoHallazgos.value;
      estado.filtroHallazgosReglas = [];
      pintarHallazgos();
    });
  }
  const filtroTipoCorr = elemento("filtro-tipo-correccion");
  if (filtroTipoCorr) {
    filtroTipoCorr.addEventListener("change", () => {
      estado.filtroHallazgosTipoCorreccion = filtroTipoCorr.value;
      pintarHallazgos();
    });
  }
  const filtroDestHallazgos = elemento("filtro-destino-hallazgos");
  if (filtroDestHallazgos) {
    filtroDestHallazgos.addEventListener("change", () => {
      estado.filtroHallazgosDestino = filtroDestHallazgos.value;
      pintarHallazgos();
    });
  }
  const filtroGestHallazgos = elemento("filtro-gestion-hallazgos");
  if (filtroGestHallazgos) {
    filtroGestHallazgos.addEventListener("change", () => {
      estado.filtroHallazgosGestion = filtroGestHallazgos.value;
      pintarHallazgos();
    });
  }
  const toggleAgrupar = elemento("toggle-agrupar-hallazgos");
  if (toggleAgrupar) {
    toggleAgrupar.addEventListener("change", () => {
      estado.agruparHallazgosPorRegla = toggleAgrupar.checked;
      pintarHallazgos();
    });
  }
  const btnFranjaSoporte = elemento("franja-hallazgo-soporte");
  if (btnFranjaSoporte) {
    btnFranjaSoporte.addEventListener("click", abrirSoporteHallazgoActivo);
  }
  const btnFranjaVolver = elemento("franja-hallazgo-volver");
  if (btnFranjaVolver) {
    btnFranjaVolver.addEventListener("click", () => {
      navegarASeccion("seccion-hallazgos");
    });
  }
  const btnFranjaSiguiente = elemento("franja-hallazgo-siguiente");
  if (btnFranjaSiguiente) {
    btnFranjaSiguiente.addEventListener("click", irASiguienteHallazgoPendiente);
  }
  const btnFranjaCerrar = elemento("franja-hallazgo-cerrar");
  if (btnFranjaCerrar) {
    btnFranjaCerrar.addEventListener("click", cerrarFranjaHallazgoActivo);
  }
  const btnLimpiarHallazgos = elemento("boton-limpiar-filtros-hallazgos");
  if (btnLimpiarHallazgos) {
    btnLimpiarHallazgos.addEventListener("click", () => {
      estado.filtroHallazgosTexto = "";
      estado.filtroHallazgosCerteza = "";
      estado.filtroHallazgosTipoCorreccion = "";
      estado.filtroHallazgosDestino = "";
      estado.filtroHallazgosGestion = "";
      estado.filtroHallazgosReglas = [];
      if (filtroTextoHallazgos) filtroTextoHallazgos.value = "";
      if (filtroTipoCorr) filtroTipoCorr.value = "";
      if (filtroDestHallazgos) filtroDestHallazgos.value = "";
      if (filtroGestHallazgos) filtroGestHallazgos.value = "";
      elemento("filtro-perspectiva").value = "";
      elemento("filtro-severidad").value = "";
      pintarHallazgos();
    });
  }
  for (const btnRapido of document.querySelectorAll("[data-rapido-severidad]")) {
    btnRapido.addEventListener("click", () => {
      estado.filtroHallazgosCerteza = "";
      elemento("filtro-severidad").value = btnRapido.dataset.rapidoSeveridad || "";
      pintarHallazgos();
    });
  }
  const btnFiltroSinVerificar = elemento("boton-filtro-sin-verificar");
  if (btnFiltroSinVerificar) {
    btnFiltroSinVerificar.addEventListener("click", () => {
      const yaActivo = estado.filtroHallazgosCerteza === "sin_verificar";
      estado.filtroHallazgosCerteza = yaActivo ? "" : "sin_verificar";
      if (!yaActivo) elemento("filtro-severidad").value = "";
      pintarHallazgos();
    });
  }
  elemento("boton-aplicar-periodo").addEventListener("click", aplicarPeriodoYConstancia);
  const botonBorrador = elemento("boton-borrador-completo");
  if (botonBorrador) botonBorrador.addEventListener("click", aplicarBorradorCompleto);
  elemento("boton-marcar-eventuales").addEventListener("click", marcarObligacionesEventuales);
  const botonConfirmarObligaciones = elemento("boton-confirmar-obligaciones");
  if (botonConfirmarObligaciones) {
    botonConfirmarObligaciones.addEventListener("click", confirmarObligacionesVisibles);
  }
  const botonRecalcularAvance = elemento("boton-recalcular-avance");
  if (botonRecalcularAvance) {
    botonRecalcularAvance.addEventListener("click", () => {
      recalcularAvanceLocal();
      marcarCambiosSinGuardar(true);
    });
  }
  const botonFecharAntecedentes = elemento("boton-fechar-antecedentes");
  if (botonFecharAntecedentes) {
    botonFecharAntecedentes.addEventListener("click", () => {
      if (!estado.informe) return;
      const hoy = new Date();
      const fechaHoy = formatearFechaCorta({
        anio: hoy.getFullYear(),
        mes: hoy.getMonth() + 1,
        dia: hoy.getDate(),
      });
      const base = [
        "Certificación de antecedentes fiscales",
        "Certificación de antecedentes penales",
        "Certificación de antecedentes disciplinarios",
        "Certificación de registro nacional de medidas correctivas",
      ];
      estado.informe.antecedentes_verificados = base.map(
        (rotulo) => `${rotulo} — fecha de consulta: ${fechaHoy} (sin novedad)`
      );
      const nodo = elemento("antecedentes-verificados");
      if (nodo) nodo.value = estado.informe.antecedentes_verificados.join("\n");
      marcarCambiosSinGuardar(true);
    });
  }
  const formularioInforme = elemento("formulario-informe");
  if (formularioInforme) {
    formularioInforme.addEventListener("input", () => marcarCambiosSinGuardar(true));
  }
  window.addEventListener("beforeunload", (evento) => {
    if (!estado.cambiosSinGuardar) return;
    evento.preventDefault();
    evento.returnValue = "";
  });
  const botonAgregarObligacion = elemento("boton-agregar-obligacion");
  if (botonAgregarObligacion) {
    botonAgregarObligacion.addEventListener("click", () => {
      if (!estado.informe) return;
      estado.informe.obligaciones = estado.informe.obligaciones || [];
      const siguienteNumero =
        estado.informe.obligaciones.reduce(
          (max, item) => Math.max(max, Number(item.numero) || 0),
          0
        ) + 1;
      estado.informe.obligaciones.push({
        numero: siguienteNumero,
        texto: "",
        grupo: "especifica",
        actividad: "",
        evidencia: "",
        origen: null,
        resaltado: "por_confirmar",
        incluida: true,
        motivo_exclusion: "",
      });
      const filtro = elemento("filtro-grupo-obligaciones");
      if (filtro && filtro.value === "excluidas") filtro.value = "";
      pintarObligaciones();
    });
  }
  const filtroObligaciones = elemento("filtro-grupo-obligaciones");
  if (filtroObligaciones) {
    filtroObligaciones.addEventListener("change", pintarObligaciones);
  }
  const filtroTextoObligaciones = elemento("filtro-texto-obligaciones");
  if (filtroTextoObligaciones) {
    filtroTextoObligaciones.addEventListener("input", () => {
      estado.filtroObligacionesTexto = filtroTextoObligaciones.value;
      pintarObligaciones();
    });
  }
  const btnLimpiarObligaciones = elemento("boton-limpiar-obligaciones");
  if (btnLimpiarObligaciones) {
    btnLimpiarObligaciones.addEventListener("click", () => {
      estado.filtroObligacionesTexto = "";
      if (filtroTextoObligaciones) filtroTextoObligaciones.value = "";
      if (filtroObligaciones) filtroObligaciones.value = "";
      pintarObligaciones();
    });
  }
  elemento("boton-guardar").addEventListener("click", guardarInforme);
  elemento("boton-generar").addEventListener("click", () => generarInforme("final"));
const btnGenerarAdicion = elemento("boton-generar-adicion");
if (btnGenerarAdicion) {
  btnGenerarAdicion.addEventListener("click", () => generarInforme("adicion"));
}
  elemento("boton-anexo").addEventListener("click", descargarAnexo);
  elemento("informe-btn-items-xlsx")?.addEventListener("click", descargarItemsExcel);
  elemento("boton-ejemplo-precontractual").addEventListener("click", analizarEjemploPrecontractual);
  elemento("boton-ejemplo-precontractual-word").addEventListener("click", descargarEjemploPrecontractual);
  elemento("boton-ejemplo-completo").addEventListener("click", descargarEjemploCompleto);
  elemento("visor-cerrar").addEventListener("click", cerrarVisor);
  const dialogoVisor = elemento("visor-documentos");
  if (dialogoVisor) {
    dialogoVisor.addEventListener("cancel", (e) => {
      e.preventDefault();
      cerrarVisor();
    });
    dialogoVisor.addEventListener("click", (e) => {
      if (e.target === dialogoVisor) cerrarVisor();
    });
  }
  for (const botonTab of document.querySelectorAll(".visor-tab[data-visor-tab]")) {
    botonTab.addEventListener("click", () => cambiarPestanaVisor(botonTab.dataset.visorTab));
  }
  const btnCentroAnalisis = elemento("boton-centro-verificacion");
  if (btnCentroAnalisis) {
    btnCentroAnalisis.addEventListener("click", () => abrirVisor("", 1, "vista"));
  }
  const btnCentroInforme = elemento("boton-centro-verificacion-informe");
  if (btnCentroInforme) {
    btnCentroInforme.addEventListener("click", () => abrirVisor("", 1, "sanciones"));
  }
  elemento("visor-documento").addEventListener("change", (e) => {
    const crudo = String(e.target.value || "");
    if (crudo.includes("::")) {
      const indice = crudo.indexOf("::");
      const origen = crudo.slice(0, indice);
      const nombre = crudo.slice(indice + 2);
      abrirVisor(nombre, 1, estado.visor.pestana, {
        origen,
        analisisId: origen === "modificacion" ? estado.analisis : "",
      });
    } else {
      abrirVisor(crudo, 1, estado.visor.pestana);
    }
  });
  elemento("visor-anterior").addEventListener("click", () => {
    if (estado.visor.pagina > 1) {
      estado.visor.pagina -= 1;
      actualizarVisor();
    }
  });
  elemento("visor-siguiente").addEventListener("click", () => {
    if (estado.visor.pagina < estado.visor.totalPaginas) {
      estado.visor.pagina += 1;
      actualizarVisor();
    }
  });
  const btnZoomMenos = elemento("visor-zoom-menos");
  if (btnZoomMenos) {
    btnZoomMenos.addEventListener("click", () => {
      estado.visor.zoom = Math.max(0.75, Math.round((estado.visor.zoom - 0.25) * 100) / 100);
      actualizarZoomImagen();
    });
  }
  const btnZoomMas = elemento("visor-zoom-mas");
  if (btnZoomMas) {
    btnZoomMas.addEventListener("click", () => {
      estado.visor.zoom = Math.min(2, Math.round((estado.visor.zoom + 0.25) * 100) / 100);
      actualizarZoomImagen();
    });
  }
  const btnZoomReset = elemento("visor-zoom-restablecer");
  if (btnZoomReset) {
    btnZoomReset.addEventListener("click", () => {
      estado.visor.zoom = 1;
      actualizarZoomImagen();
    });
  }
  const btnCopiarPagina = elemento("visor-copiar-pagina");
  if (btnCopiarPagina) {
    btnCopiarPagina.addEventListener("click", () => {
      const textoPag = textoDePaginaVista(estado.visor.vistaPrevia, estado.visor.pagina);
      copiarAlPortapapeles(
        textoPag,
        `Contenido de la página/hoja ${estado.visor.pagina} copiado al portapapeles.`
      );
    });
  }
  const btnCopiarTodo = elemento("visor-copiar-todo");
  if (btnCopiarTodo) {
    btnCopiarTodo.addEventListener("click", () => {
      const textoDoc = textoCompletoVista(estado.visor.vistaPrevia);
      copiarAlPortapapeles(textoDoc, "Contenido completo del documento copiado al portapapeles.");
    });
  }
  const formBusquedaVisor = elemento("visor-busqueda-form");
  if (formBusquedaVisor) {
    formBusquedaVisor.addEventListener("submit", (e) => {
      e.preventDefault();
      ejecutarBusquedaVisor();
    });
  }
  const btnLimpiarBusq = elemento("visor-buscar-limpiar");
  if (btnLimpiarBusq) {
    btnLimpiarBusq.addEventListener("click", limpiarBusquedaVisor);
  }
  const btnCoincAnt = elemento("visor-coincidencia-anterior");
  if (btnCoincAnt) {
    btnCoincAnt.addEventListener("click", () => moverCoincidenciaVisor(-1));
  }
  const btnCoincSig = elemento("visor-coincidencia-siguiente");
  if (btnCoincSig) {
    btnCoincSig.addEventListener("click", () => moverCoincidenciaVisor(1));
  }

  elemento("boton-agregar-garantia").addEventListener("click", () => {
    if (!estado.informe) return;
    estado.informe.garantias = estado.informe.garantias || [];
    estado.informe.garantias.push({
      titulo: "GARANTÍA ÚNICA DE CUMPLIMIENTO",
      aseguradora: "",
      numero_poliza: "",
      certificado: "",
      anexo: "",
      codigo_seguridad: "",
      estado_verificacion_web: "",
      fuente_verificacion: "",
      fecha_expedicion: null,
      fecha_aprobacion: null,
      amparos: [{ nombre: "Cumplimiento", desde: null, hasta: null, valor: null }],
    });
    pintarGarantias();
  });

  elemento("boton-agregar-pago").addEventListener("click", () => {
    if (!estado.informe) return;
    estado.informe.avance_financiero = estado.informe.avance_financiero || [];
    estado.informe.avance_financiero.push({
      fecha: null,
      numero_factura: "",
      valor_facturado: null,
      valor_ejecutado: null,
      saldo: null,
      porcentaje: null,
    });
    pintarAvance();
  });

  elemento("boton-agregar-aporte").addEventListener("click", () => {
    if (!estado.informe) return;
    estado.informe.seguridad_social = estado.informe.seguridad_social || [];
    estado.informe.seguridad_social.push({
      conceptos: "SALUD, PENSIÓN Y ARL",
      periodo: "",
      planilla: "",
      fecha_pago: null,
    });
    pintarSeguridadSocial();
  });

  const btnModAgregarContrato = elemento("boton-mod-agregar-contrato");
  if (btnModAgregarContrato) {
    btnModAgregarContrato.addEventListener("click", () => {
      const det = asegurarDetalleModificacion();
      const num = Number(elemento("modificacion-item-contrato")?.value || 0);
      const cant = Number(elemento("modificacion-item-cant")?.value || 1) || 1;
      const itemsExp = (estado.expedienteDatos && estado.expedienteDatos.items) || [];
      const encontrado = itemsExp.find((i) => Number(i.numero) === num);
      if (!det || !encontrado) return;
      det.items = det.items || [];
      const existente = det.items.find((i) => Number(i.numero) === num);
      if (existente) {
        existente.cantidad_modificada = String((parsearMontoLocal(existente.cantidad_modificada) ?? 0) + cant);
      } else {
        det.items.push({
          numero: encontrado.numero,
          descripcion: encontrado.descripcion,
          unidad: encontrado.unidad || "UND",
          cantidad_inicial: encontrado.cantidad || "0",
          cantidad_modificada: String(cant),
          valor_unitario: encontrado.precio_unitario_adjudicado || null,
          subtotal_declarado: null,
          origen_solicitud: (elemento("modificacion-area")?.value || "Contrato").trim(),
          observacion: "",
        });
      }
      marcarCambiosSinGuardar(true);
      pintarTablaItemsModificacion();
      pintarDiagnosticoModificacionLocal();
    });
  }
  const btnModManual = elemento("boton-mod-agregar-manual");
  if (btnModManual) {
    btnModManual.addEventListener("click", () => {
      const det = asegurarDetalleModificacion();
      if (!det) return;
      det.items = det.items || [];
      const sig = det.items.reduce((m, i) => Math.max(m, Number(i.numero) || 0), 0) + 1;
      det.items.push({
        numero: sig,
        descripcion: "",
        unidad: "UND",
        cantidad_inicial: "0",
        cantidad_modificada: "1",
        valor_unitario: null,
        subtotal_declarado: null,
        origen_solicitud: "Manual",
        observacion: "",
      });
      marcarCambiosSinGuardar(true);
      pintarTablaItemsModificacion();
      pintarDiagnosticoModificacionLocal();
    });
  }
  const btnModLimpiar = elemento("boton-mod-limpiar-items");
  if (btnModLimpiar) {
    btnModLimpiar.addEventListener("click", () => {
      const det = asegurarDetalleModificacion();
      if (!det) return;
      det.items = [];
      marcarCambiosSinGuardar(true);
      pintarTablaItemsModificacion();
      pintarDiagnosticoModificacionLocal();
    });
  }
  const inputSoportesMod = elemento("modificacion-soportes-archivo");
  if (inputSoportesMod) {
    inputSoportesMod.addEventListener("change", async (evento) => {
      await subirSoportesModificacion(evento.target.files);
      evento.target.value = "";
    });
  }
  const botonVerificarBitacora = elemento("boton-mod-verificar");
  if (botonVerificarBitacora) {
    botonVerificarBitacora.addEventListener("click", verificarBitacoraModificacion);
  }
  const botonLimpiarSoportes = elemento("boton-mod-limpiar-soportes");
  if (botonLimpiarSoportes) {
    botonLimpiarSoportes.addEventListener("click", limpiarSoportesModificacion);
  }
  const botonCopiarCorreo = elemento("boton-mod-copiar-correo");
  if (botonCopiarCorreo) {
    botonCopiarCorreo.addEventListener("click", copiarCorreoTramite);
  }
  const botonActualizarTramite = elemento("boton-mod-actualizar-tramite");
  if (botonActualizarTramite) {
    botonActualizarTramite.addEventListener("click", () => cargarTramiteModificacion());
  }
  const inputExcelMod = elemento("modificacion-excel-archivo");
  if (inputExcelMod) {
    inputExcelMod.addEventListener("change", async (ev) => {
      const archivos = ev.target.files;
      if (!archivos || !archivos.length) return;
      await extraerArchivosExcelModificacion(archivos, "aviso-mod-excel");
      ev.target.value = "";
    });
  }
  const inputCsvMod = elemento("modificacion-csv-archivo");
  if (inputCsvMod) {
    inputCsvMod.addEventListener("change", async (ev) => {
      const archivos = Array.from(ev.target.files || []);
      if (!archivos.length) return;
      const esExcel = archivos.some((a) => /\.(xlsx|xlsm|xls)$/i.test(a.name));
      if (esExcel || archivos.length > 1) {
        await extraerArchivosExcelModificacion(archivos, "aviso-mod-csv");
        ev.target.value = "";
        return;
      }
      const archivo = archivos[0];
      elemento("modificacion-csv-texto").value = await archivo.text();
      if (!(elemento("modificacion-csv-origen").value || "").trim()) {
        elemento("modificacion-csv-origen").value = archivo.name;
      }
    });
  }
  const btnModExportar = elemento("boton-mod-exportar-excel");
  if (btnModExportar) btnModExportar.addEventListener("click", exportarExcelModificacion);
  const btnModParsear = elemento("boton-mod-parsear-csv");
  if (btnModParsear) btnModParsear.addEventListener("click", importarSolicitudCsvModificacion);
  const btnModSugerir = elemento("boton-mod-sugerir-tope");
  if (btnModSugerir) btnModSugerir.addEventListener("click", sugerirTopeModificacion);
  const btnModFormalizar = elemento("boton-mod-formalizar");
  if (btnModFormalizar) {
    btnModFormalizar.addEventListener("click", () => formalizarModificacionEnContrato());
  }
  const btnModGenerar = elemento("boton-mod-generar");
  if (btnModGenerar) {
    btnModGenerar.addEventListener("click", () => aplicarModificacionAlInforme({ descargarWord: true }));
  }
  const btnModAplicar = elemento("boton-mod-aplicar");
  if (btnModAplicar) {
    btnModAplicar.addEventListener("click", () => aplicarModificacionAlInforme({ descargarWord: false }));
  }

  conectarZonaArrastre("formulario-carga", "archivos", "aviso-carga");
  conectarZonaArrastre("formulario-carga-modal", "archivos-modal", "aviso-modal-nuevo");
}

function anunciarSeleccionArchivos(avisoId, archivos) {
  const total = archivos ? archivos.length : 0;
  if (!total) {
    mostrarAviso(avisoId, "");
    return;
  }
  const etiqueta = total === 1 ? "1 archivo listo para cargar." : `${total} archivos listos para cargar.`;
  mostrarAviso(avisoId, etiqueta);
}

function conectarZonaArrastre(formularioId, inputId, avisoId) {
  const zona = elemento(formularioId);
  const entrada = elemento(inputId);
  if (!zona || !entrada) return;

  entrada.addEventListener("change", () => {
    anunciarSeleccionArchivos(avisoId, entrada.files);
  });

  for (const evento of ["dragenter", "dragover"]) {
    zona.addEventListener(evento, (e) => {
      e.preventDefault();
      zona.classList.add("zona-carga--activa");
    });
  }
  for (const evento of ["dragleave", "drop"]) {
    zona.addEventListener(evento, (e) => {
      e.preventDefault();
      zona.classList.remove("zona-carga--activa");
    });
  }
  zona.addEventListener("drop", (e) => {
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      entrada.files = e.dataTransfer.files;
      anunciarSeleccionArchivos(avisoId, e.dataTransfer.files);
    }
  });
}

let aplicacionIniciada = false;

async function iniciar() {
  if (aplicacionIniciada) return;
  aplicacionIniciada = true;
  conectarEventos();
  conectarEventosAuth();
  conectarEventosPagos();
  conectarEventosAutorizacionPago();
  conectarEventosDocumentosGenerables();
  sincronizarAccesibilidadMenu();
  activarBloqueInforme("bloque-aspectos");
  const rutaInicial = (window.location.hash || "").replace(/^#\/?/, "");
  const vistasValidas = ["dashboard", "cargar", "analizar", "hallazgos", "informe", "entrega", "pago", "documentos"];
  const vistaInicial = vistasValidas.includes(rutaInicial)
    ? `vista-${rutaInicial}`
    : "vista-dashboard";
  mostrarVista(vistaInicial, { actualizarHash: false });

  window.addEventListener("hashchange", () => {
    const ruta = (window.location.hash || "").replace(/^#\/?/, "");
    if (vistasValidas.includes(ruta)) {
      mostrarVista(`vista-${ruta}`, { actualizarHash: false });
    }
  });

  window.requestAnimationFrame(() => {
    document.body.classList.add("menu-listo");
  });

  const accesoHabilitado = await cargarEstadoAuth();
  if (!accesoHabilitado) {
    return;
  }

  // Se consulta el histórico de forma independiente para hidratar el Dashboard y restaurar el
  // último contrato apenas responda, sin quedar bloqueado si /salud tarda.
  const promesaHistorico = cargarHistorico().then(async () => {
    const ultimaClave = leerContratoActivo();
    if (
      ultimaClave &&
      !estado.analisis &&
      !estado.borradorId &&
      estado.contratos.some((fila) => fila.identificador === ultimaClave)
    ) {
      await abrirAnalisis(ultimaClave, { desplazar: false });
      cargarDatosDeVistaActiva();
    }
    actualizarDashboardDetalle();
  });

  await Promise.allSettled([
    cargarCatalogo(),
    cargarFuentes(),
    cargarSalud(),
    promesaHistorico,
  ]);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", iniciar);
} else {
  iniciar();
}
