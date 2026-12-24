/* Módulo dashboard.js — extraído de aplicacion.js sin dependencias externas. */

import { abrirAnalisis, analizar, aplicarResultado, contarSeveridad } from "./analizar.js";
import { cargarSalud } from "./api.js";
import { actualizarDestinoCarga } from "./cargar.js";
import { cargarSolicitudesAcceso } from "./colaboracion.js";
import { ROTULOS_GENERALES, agruparDocumentosPorEtapa, conProgreso, crearEnlaceDescarga, descargar, elemento, estado, fechaYHora, formatearBytes, formatearPesos, mostrarAviso, pedir, plural, texto, urlArchivoExpediente, urlArchivoModificacion } from "./estado.js";
import { eliminarSoporteModificacion } from "./informe.js";
import { MAPA_SECCION_A_VISTA, confirmarAccion, iniciarNuevoContrato, irABloqueInforme } from "./navegacion.js";
import { abrirVisorDesdeContrato } from "./visor.js";

let secuenciaHistorico = 0;

export function actualizarDashboardDetalle() {
  const vacio = elemento("dashboard-vacio");
  const activo = elemento("dashboard-activo");
  if (!vacio || !activo) return;

  const hayContrato = Boolean(
    estado.analisis || estado.borradorId || (estado.documentos && estado.documentos.length)
  );
  vacio.hidden = hayContrato;
  activo.hidden = !hayContrato;
  if (!hayContrato) return;

  const bloques = construirBloquesInformeResumen();
  const grid = elemento("dashboard-bloques-grid");
  const resumenBloques = elemento("dash-bloques-resumen");
  const btnIrInforme = elemento("dash-btn-ir-informe");
  const btnAgregarSoportes = elemento("dash-btn-agregar-soportes");
  const barra = elemento("dash-progreso-barra");
  const textoPct = elemento("dash-progreso-porcentaje");

  if (btnIrInforme) btnIrInforme.disabled = !estado.informe;
  if (btnAgregarSoportes) {
    btnAgregarSoportes.disabled = !estado.analisis && !estado.borradorId;
  }

  let pasosCompletos = 0;
  if ((estado.documentos || []).length > 0) pasosCompletos += 1;
  if (estado.analisis) pasosCompletos += 1;
  if (estado.analisis && (contarSeveridad(estado.hallazgos || []).alta || 0) === 0) pasosCompletos += 1;
  if (estado.informe) {
    const pendientesInforme = Number(elemento("conteo-pendientes")?.textContent || "0") || 0;
    if (pendientesInforme === 0) pasosCompletos += 1;
  }

  let porcentaje = Math.round((pasosCompletos / 4) * 100);
  if (bloques.length) {
    const bloquesOk = bloques.filter((b) => !b.pendiente).length;
    porcentaje = Math.round(((pasosCompletos + bloquesOk) / (4 + bloques.length)) * 100);
    if (resumenBloques) {
      resumenBloques.textContent = `${bloquesOk} de ${bloques.length} al día`;
    }
  } else if (resumenBloques) {
    resumenBloques.textContent = "Pendiente de análisis";
  }

  if (barra) barra.style.width = `${porcentaje}%`;
  if (textoPct) textoPct.textContent = `${porcentaje} %`;

  if (!grid) return;
  grid.replaceChildren();

  if (!bloques.length) {
    const aviso = document.createElement("p");
    aviso.className = "prosa";
    aviso.textContent =
      "Ejecuta el análisis del expediente para precargar los 10 bloques del informe GCCON-F-031 y ver su avance detallado.";
    grid.append(aviso);
    return;
  }

  for (const bloque of bloques) {
    const tarjeta = document.createElement("button");
    tarjeta.type = "button";
    tarjeta.className = `bloque-item-card ${bloque.pendiente ? "bloque-item-card--pendiente" : "bloque-item-card--ok"}`;
    tarjeta.addEventListener("click", () => irABloqueInforme(bloque.id));

    const titulo = document.createElement("span");
    titulo.className = "bloque-item-card__titulo";
    titulo.textContent = bloque.titulo;

    const meta = document.createElement("span");
    meta.className = "bloque-item-card__meta";
    meta.textContent = bloque.meta;

    tarjeta.append(titulo, meta);
    grid.append(tarjeta);
  }
}

export function construirBloquesInformeResumen() {
  if (!estado.informe) return [];
  const pendientesGenerales = ROTULOS_GENERALES.filter(([clave]) => {
    const campo = estado.informe[clave];
    return !campo || !campo.valor || campo.resaltado === "por_confirmar";
  }).length;
  const garantias = (estado.informe.garantias || []).length;
  const obligaciones = (estado.informe.obligaciones || []).filter((o) => o.incluida !== false).length;
  const pagos = (estado.informe.avance_financiero || []).length;
  const aportes = (estado.informe.seguridad_social || []).length;
  const detMod = estado.informe.detalle_modificacion;
  const modActiva = Boolean(detMod && detMod.activa);
  const modFormalizada = modActiva && detMod.estado_tramite === "formalizada";
  const cierrePendiente =
    (estado.informe.resaltado_constancia === "por_confirmar") ||
    (estado.informe.resaltado_observaciones === "por_confirmar");
  return [
    {
      id: "bloque-aspectos",
      titulo: "Aspectos generales",
      meta: pendientesGenerales ? `${pendientesGenerales} pend.` : "Al día",
      pendiente: pendientesGenerales > 0,
      palabras: "contrato contratista objeto valor fecha plazo periodo numero",
    },
    {
      id: "bloque-clasificacion",
      titulo: "Clasificación",
      meta: "Ley 1712",
      pendiente: false,
      palabras: "informacion publica clasificada reservada",
    },
    {
      id: "bloque-garantias",
      titulo: "Garantías",
      meta: garantias === 1 ? "1 póliza" : `${garantias} pólizas`,
      pendiente: garantias === 0,
      palabras: "poliza polizas aseguradora amparo cumplimiento garantia",
    },
    {
      id: "bloque-ejecucion",
      titulo: "Obligaciones",
      meta: `${obligaciones}`,
      pendiente: obligaciones === 0,
      palabras: "ejecucion contractual actividades evidencia obligaciones",
    },
    {
      id: "bloque-siga",
      titulo: "SIGA",
      meta: "Entregables",
      pendiente: false,
      palabras: "sistema integrado gestion autocontrol siga",
    },
    {
      id: "bloque-avance",
      titulo: "Avance financiero",
      meta: pagos === 1 ? "1 pago" : `${pagos} pagos`,
      pendiente: false,
      palabras: "pagos factura saldo ejecucion financiero",
    },
    {
      id: "bloque-seguridad",
      titulo: "Seguridad social",
      meta: aportes === 1 ? "1 per." : `${aportes} per.`,
      pendiente: false,
      palabras: "pila aportes salud pension arl parafiscales",
    },
    {
      id: "bloque-modificacion",
      titulo: "Prórroga o adición",
      meta: modActiva ? (modFormalizada ? "Formalizada" : "Solicitud previa") : "Opcional",
      pendiente: modActiva && !modFormalizada,
      palabras: "seccion 7 adicion prorroga otrosi suspension modificacion",
    },
    {
      id: "bloque-cierre",
      titulo: "Cierre y firmas",
      meta: cierrePendiente ? "Revisar" : "Al día",
      pendiente: cierrePendiente,
      palabras: "multas sanciones antecedentes justificacion certificacion observaciones supervisor apoyo elaboro",
    },
    {
      id: "bloque-trazabilidad",
      titulo: "Origen de datos",
      meta: "Archivos",
      pendiente: false,
      palabras: "trazabilidad archivo fuente verificacion",
    },
  ];
}

export function actualizarIndicesInforme() {
  const sublistaMenu = elemento("menu-subindice-informe");
  const btnSubindice = elemento("boton-alternar-subindice");
  const indiceLista = elemento("indice-bloques-lista");
  const bloqueIndice = elemento("indice-bloques-informe");
  const bloques = construirBloquesInformeResumen();

  if (sublistaMenu) {
    sublistaMenu.replaceChildren();
    const hayBloques = bloques.length > 0;
    if (btnSubindice) {
      btnSubindice.hidden = !hayBloques;
      btnSubindice.setAttribute("aria-expanded", String(hayBloques && !estado.subindiceInformePlegado));
    }
    sublistaMenu.hidden = !hayBloques || Boolean(estado.subindiceInformePlegado);
    for (const bloque of bloques) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      const activo = estado.bloqueInformeActivo === bloque.id;
      btn.className = "menu-subenlace" + (activo ? " menu-subenlace--activo" : "");
      btn.dataset.bloqueDestino = bloque.id;
      if (activo) btn.setAttribute("aria-current", "location");
      const spanNombre = document.createElement("span");
      spanNombre.textContent = bloque.titulo;
      const spanMeta = document.createElement("span");
      spanMeta.className =
        "menu-subenlace__meta" + (bloque.pendiente ? " menu-subenlace__meta--pendiente" : "");
      spanMeta.textContent = bloque.meta;
      btn.append(spanNombre, spanMeta);
      btn.addEventListener("click", () => irABloqueInforme(bloque.id));
      li.append(btn);
      sublistaMenu.append(li);
    }
  }

  const bloquesPorId = new Map(bloques.map((b) => [b.id, b]));
  const badgeAvanceInforme = elemento("informe-indice-avance");
  if (badgeAvanceInforme && bloques.length) {
    const okCount = bloques.filter((b) => !b.pendiente).length;
    badgeAvanceInforme.textContent = `${okCount}/${bloques.length} al día`;
  }
  for (const tab of document.querySelectorAll("#informe-subtabs .informe-subtab")) {
    const info = bloquesPorId.get(tab.dataset.bloqueTab);
    let badge = tab.querySelector(".informe-subtab__meta");
    if (!info) {
      if (badge) badge.remove();
      continue;
    }
    if (!badge) {
      badge = document.createElement("span");
      tab.append(badge);
    }
    const esOk = !info.pendiente;
    badge.className = `informe-subtab__meta ${esOk ? "informe-subtab__meta--ok" : "informe-subtab__meta--pendiente"}`;
    if (info.id === "bloque-modificacion" && info.meta === "Opcional") {
      badge.textContent = "Opc.";
    } else {
      badge.textContent = info.meta;
    }
  }

  const sidebarMod = elemento("sidebar-estado-modificacion");
  if (sidebarMod) {
    const detMod = estado.informe && estado.informe.detalle_modificacion;
    const activa = Boolean(detMod && detMod.activa);
    sidebarMod.hidden = !activa;
    if (activa) {
      const formalizada = detMod.estado_tramite === "formalizada";
      sidebarMod.textContent = formalizada ? "Formalizada" : "Previa";
      sidebarMod.classList.toggle("menu-insignia--media", !formalizada);
    }
  }

  if (indiceLista && bloqueIndice) {
    indiceLista.replaceChildren();
    bloqueIndice.hidden = !bloques.length;
    for (const bloque of bloques) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className =
        "indice-bloque-pildora" + (bloque.pendiente ? " indice-bloque-pildora--pendiente" : "");
      btn.dataset.bloqueDestino = bloque.id;
      const spanNombre = document.createElement("span");
      spanNombre.textContent = bloque.titulo;
      const spanMeta = document.createElement("span");
      spanMeta.className = "indice-bloque-pildora__meta";
      spanMeta.textContent = bloque.meta;
      btn.append(spanNombre, spanMeta);
      btn.addEventListener("click", () => irABloqueInforme(bloque.id));
      indiceLista.append(btn);
    }
  }
}

export function actualizarPanelResumen() {
  const totalDocs = estado.documentos.length;
  const analisisCompleto = Boolean(estado.analisis);
  const hallazgos = estado.hallazgos || [];
  const altos = hallazgos.filter((hallazgo) => hallazgo.severidad === "alta").length;
  const totalPendientes = Number(elemento("conteo-pendientes")?.textContent || "0") || 0;

  const resumenEstado = elemento("resumen-estado");
  if (resumenEstado) {
    if (!totalDocs) {
      resumenEstado.textContent = "Sin documentos cargados.";
    } else if (!analisisCompleto) {
      resumenEstado.textContent = `${totalDocs} ${totalDocs === 1 ? "documento listo" : "documentos listos"} para analizar.`;
    } else {
      const txtCriticos = altos === 1 ? "1 crítico" : `${altos} críticos`;
      const txtPendientes = totalPendientes === 1 ? "1 campo pendiente" : `${totalPendientes} campos pendientes`;
      resumenEstado.textContent = `Análisis completado · ${txtCriticos} · ${txtPendientes}.`;
    }
  }

  texto(elemento("resumen-total-documentos"), totalDocs);
  texto(elemento("resumen-hallazgos-altos"), altos);
  texto(
    elemento("resumen-informe-estado"),
    !analisisCompleto
      ? "Informe pendiente"
      : totalPendientes
        ? `${totalPendientes} ${totalPendientes === 1 ? "campo pendiente" : "campos pendientes"}`
        : "Listo para revisar"
  );

  const actualizarPaso = (id, habilitado, estadoPaso, activo = false, completo = false) => {
    const paso = elemento(id);
    if (!paso) return;
    paso.setAttribute("aria-disabled", String(!habilitado));
    paso.classList.toggle("resumen-paso--activo", activo);
    paso.classList.toggle("resumen-paso--completo", completo && !activo);
    if (activo) paso.setAttribute("aria-current", "step");
    else paso.removeAttribute("aria-current");
    const meta = paso.querySelector(".resumen-paso__estado");
    if (meta) meta.textContent = estadoPaso;
  };

  actualizarPaso("resumen-paso-carga", true, totalDocs ? "Completo" : "Por iniciar", !totalDocs, totalDocs > 0);
  actualizarPaso(
    "resumen-paso-analisis",
    totalDocs > 0,
    analisisCompleto ? "Completo" : totalDocs ? "Siguiente" : "Pendiente",
    totalDocs > 0 && !analisisCompleto,
    analisisCompleto
  );
  actualizarPaso(
    "resumen-paso-hallazgos",
    analisisCompleto,
    !analisisCompleto ? "Pendiente" : altos ? `${altos} críticos` : "Disponible",
    analisisCompleto && altos > 0,
    analisisCompleto && altos === 0
  );
  actualizarPaso(
    "resumen-paso-informe",
    analisisCompleto,
    !analisisCompleto
      ? "Pendiente"
      : estado.cambiosSinGuardar
        ? "Cambios sin guardar"
        : totalPendientes
          ? "Por completar"
          : "Listo para revisar",
    analisisCompleto && altos === 0,
    analisisCompleto && totalPendientes === 0 && !estado.cambiosSinGuardar
  );

  const resumenEntrega = (estado.entrega && estado.entrega.resumen) || null;
  const hayContratoEntrega = Boolean(estado.analisis || estado.borradorId);
  const totalEntrega = resumenEntrega ? Number(resumenEntrega.total || 0) : 0;
  const recibidosEntrega = resumenEntrega ? Number(resumenEntrega.recibidos || 0) : 0;
  texto(
    elemento("resumen-entrega-detalle"),
    totalEntrega ? `${recibidosEntrega} de ${totalEntrega} elementos` : "Lista de recepción"
  );
  actualizarPaso(
    "resumen-paso-entrega",
    hayContratoEntrega,
    !hayContratoEntrega
      ? "Pendiente"
      : totalEntrega > 0 && recibidosEntrega === totalEntrega
        ? "Completo"
        : totalEntrega > 0
          ? `${recibidosEntrega}/${totalEntrega}`
          : "Disponible",
    false,
    totalEntrega > 0 && recibidosEntrega === totalEntrega
  );

  actualizarPaso(
    "resumen-paso-pago",
    hayContratoEntrega,
    !hayContratoEntrega ? "Pendiente" : "Disponible",
    false,
    false
  );

  const accion = elemento("resumen-accion-siguiente");
  const siguiente = elemento("resumen-siguiente-texto");
  if (!accion || !siguiente) {
    actualizarCopilotoContrato();
    return;
  }
  let destino = "seccion-cargar";
  let etiqueta = "Cargar documentos";
  let mensaje = "Carga los documentos del contrato para empezar.";
  if (totalDocs > 0 && !analisisCompleto) {
    destino = "seccion-analizar";
    etiqueta = "Analizar expediente";
    mensaje = "Los documentos están cargados. Analiza el expediente para revisar sus hallazgos.";
  } else if (analisisCompleto && altos > 0) {
    destino = "seccion-hallazgos";
    etiqueta = "Revisar hallazgos";
    mensaje = `Revisa los ${altos} hallazgos de severidad alta antes de cerrar el informe.`;
  } else if (analisisCompleto && estado.cambiosSinGuardar) {
    destino = "seccion-informe";
    etiqueta = "Guardar y revisar reglas";
    mensaje = "Hay cambios pendientes por guardar en el borrador del informe.";
  } else if (analisisCompleto && totalPendientes > 0) {
    destino = "seccion-informe";
    etiqueta = "Completar informe";
    mensaje = `Revisa los ${totalPendientes} campos pendientes y confirma los datos antes de generar el Word.`;
  } else if (analisisCompleto) {
    destino = "seccion-informe";
    etiqueta = "Revisar y generar Word";
    mensaje = "Revisa el informe GCCON-F-031 y genera el documento cuando esté listo.";
  }
  const vistaDestino = MAPA_SECCION_A_VISTA[destino] || "vista-dashboard";
  accion.href = `#/${vistaDestino.replace(/^vista-/, "")}`;
  accion.dataset.destino = destino;
  accion.dataset.vistaDestino = vistaDestino;
  accion.textContent = etiqueta;
  siguiente.textContent = mensaje;
  actualizarCopilotoContrato();
}

export function actualizarCopilotoContrato() {
  const caja = elemento("copiloto-contrato");
  if (!caja) return;
  const vistaActiva = document.querySelector("main .vista.vista--activa")?.id || "vista-dashboard";
  const hayContrato = Boolean(
    estado.analisis || estado.borradorId || (estado.documentos && estado.documentos.length)
  );
  if (!hayContrato || vistaActiva === "vista-dashboard") {
    caja.hidden = true;
    return;
  }
  caja.hidden = false;

  const totalDocs = (estado.documentos || []).length;
  const hayAnalisis = Boolean(estado.analisis);
  const hallazgos = estado.hallazgos || [];
  const altos = hallazgos.filter((h) => h.severidad === "alta").length;
  const totalPendientes = Number(elemento("conteo-pendientes")?.textContent || "0") || 0;
  const detMod = estado.informe && estado.informe.detalle_modificacion;
  const modActiva = Boolean(detMod && detMod.activa);
  const modPrevia = modActiva && detMod.estado_tramite !== "formalizada";

  // Ocultar la etiqueta técnica «Sec. 7» en los resúmenes de bloques del informe
  const etiquetaEl = elemento("copiloto-estado-etiqueta");
  const msgEl = elemento("copiloto-mensaje");
  const btn = elemento("copiloto-btn-siguiente");
  const metricas = elemento("copiloto-metricas");

  let etiqueta = "Siguiente paso sugerido";
  let mensaje = "Continúa revisando los datos del expediente.";
  let textoBoton = "Ir al informe";
  let variante = "normal";
  let accionBoton = () => irABloqueInforme("bloque-aspectos");

  if (!totalDocs) {
    etiqueta = "Paso 1 · Inicio";
    mensaje = "Carga los archivos del expediente SECOP II para iniciar el análisis automático.";
    textoBoton = "Ir a 1. Cargar";
    accionBoton = () => {
      const target = document.querySelector('[data-vista-destino="vista-cargar"]');
      if (target) target.click();
    };
  } else if (!hayAnalisis) {
    etiqueta = "Paso 2 · Por analizar";
    mensaje = `Ya hay ${totalDocs} ${totalDocs === 1 ? "documento cargado" : "documentos cargados"}. Ejecuta el análisis para detectar alertas y precargar el informe.`;
    textoBoton = "Analizar ahora";
    accionBoton = () => {
      const target = document.querySelector('[data-vista-destino="vista-analizar"]');
      if (target) target.click();
    };
  } else if (modPrevia) {
    etiqueta = "Adición sin aceptar";
    variante = "alerta";
    mensaje = "Tienes una adición en solicitud previa. Acéptala para que se sume al valor vigente en Entrega y Trámite de pago.";
    textoBoton = "Aceptar adición";
    accionBoton = () => {
      if (typeof window.abrirModalAceptarAdicion === "function") {
        window.abrirModalAceptarAdicion();
      } else {
        irABloqueInforme("bloque-modificacion");
      }
    };
  } else if (altos > 0) {
    etiqueta = `Atención · ${altos} ${altos === 1 ? "alerta alta" : "alertas altas"}`;
    variante = "alerta";
    mensaje = `Hay ${altos} hallazgos de severidad alta. Revísalos antes de firmar el informe o radicar un pago.`;
    textoBoton = "Ver hallazgos urgentes";
    accionBoton = () => {
      const filtroSev = elemento("filtro-severidad");
      if (filtroSev) {
        filtroSev.value = "alta";
        filtroSev.dispatchEvent(new Event("change"));
      }
      const target = document.querySelector('[data-vista-destino="vista-hallazgos"]');
      if (target) target.click();
    };
  } else if (totalPendientes > 0) {
    etiqueta = `Informe · ${totalPendientes} ${totalPendientes === 1 ? "campo pendiente" : "campos pendientes"}`;
    mensaje = `Quedan ${totalPendientes} campos resaltados en amarillo por confirmar en el informe GCCON-F-031 antes de descargar el Word.`;
    textoBoton = "Completar campos";
    accionBoton = () => irABloqueInforme("bloque-aspectos");
  } else {
    etiqueta = "Expediente al día";
    variante = "ok";
    mensaje = "El informe no tiene pendientes ni alertas altas. Puedes generar el Word, registrar entregas físicas o iniciar el trámite de pago.";
    textoBoton = "Ir a 6. Trámite de pago";
    accionBoton = () => {
      const target = document.querySelector('[data-vista-destino="vista-pago"]');
      if (target) target.click();
    };
  }

  if (estado.informe) {
    const detModDash = estado.informe.detalle_modificacion;
    const modPreviaDash = Boolean(
      detModDash && detModDash.activa && detModDash.estado_tramite !== "formalizada"
    );
    const dashBanner = elemento("dash-banner-adicion");
    if (dashBanner) {
      dashBanner.hidden = !modPreviaDash;
      const btnDashAceptar = elemento("dash-btn-aceptar-adicion");
      if (btnDashAceptar && !btnDashAceptar.dataset.conectado) {
        btnDashAceptar.dataset.conectado = "1";
        btnDashAceptar.addEventListener("click", () => {
          if (typeof window.abrirModalAceptarAdicion === "function") {
            window.abrirModalAceptarAdicion();
          } else {
            irABloqueInforme("bloque-modificacion");
          }
        });
      }
    }
  } else {
    const dashBanner = elemento("dash-banner-adicion");
    if (dashBanner) dashBanner.hidden = true;
  }

  caja.dataset.estadoCopiloto = variante;
  if (etiquetaEl) etiquetaEl.textContent = etiqueta;
  if (msgEl) msgEl.textContent = mensaje;
  if (btn) {
    btn.textContent = textoBoton;
    btn.onclick = accionBoton;
  }

  if (metricas) {
    metricas.replaceChildren();
    const agregarChip = (rotulo, valor, clase = "") => {
      const chip = document.createElement("span");
      chip.className = "copiloto-chip" + (clase ? ` copiloto-chip--${clase}` : "");
      const r = document.createElement("span");
      r.className = "copiloto-chip__rotulo";
      r.textContent = `${rotulo}: `;
      const v = document.createElement("strong");
      v.textContent = valor;
      chip.append(r, v);
      metricas.append(chip);
    };
    const valorVigente =
      (estado.informe && estado.informe.valor_actual && estado.informe.valor_actual.valor) ||
      (estado.expedienteDatos && estado.expedienteDatos.valor_adjudicado) ||
      "";
    if (valorVigente) {
      agregarChip("Valor vigente", formatearPesos(valorVigente));
    }
    if (modActiva) {
      agregarChip(
        "Modificación",
        modPrevia ? "Solicitud previa" : "Formalizada",
        modPrevia ? "media" : "ok"
      );
    }
    const resEnt = (estado.entrega && estado.entrega.resumen) || null;
    if (resEnt && Number(resEnt.total || 0) > 0) {
      agregarChip("Entrega", `${resEnt.recibidos || 0}/${resEnt.total}`);
    }
    if (hayAnalisis) {
      agregarChip(
        "Pendientes",
        totalPendientes === 0 ? "0" : String(totalPendientes),
        totalPendientes > 0 ? "media" : "ok"
      );
    }
  }

  const misionActiva =
    vistaActiva === "vista-entrega"
      ? "entrega"
      : vistaActiva === "vista-pago"
        ? "pago"
        : vistaActiva === "vista-informe" && estado.bloqueInformeActivo === "bloque-modificacion"
          ? "adicion"
          : vistaActiva === "vista-informe"
            ? "informe"
            : "";
  for (const mBtn of caja.querySelectorAll("[data-mision]")) {
    const activa = mBtn.dataset.mision === misionActiva;
    mBtn.classList.toggle("copiloto-mision--activa", activa);
    mBtn.setAttribute("aria-pressed", String(activa));
  }
}

export function actualizarRevisionPrevia() {
  const listaPendientes = elemento("revision-pendientes-lista");
  const listaAlertas = elemento("revision-alertas-lista");
  if (!listaPendientes || !listaAlertas) return;
  listaPendientes.replaceChildren();
  listaAlertas.replaceChildren();

  const pendientes = Array.from(elemento("pendientes")?.querySelectorAll("li") || [])
    .slice(1)
    .map((item) => item.textContent.trim())
    .filter(Boolean);
  const total = Number(elemento("conteo-pendientes")?.textContent || "0") || pendientes.length;
  texto(
    elemento("revision-pendientes-total"),
    total ? `${total} ${total === 1 ? "pendiente" : "pendientes"}` : "Sin pendientes"
  );
  texto(
    elemento("revision-estado"),
    total
      ? "El documento conservará las marcas «POR DILIGENCIAR» para estos campos."
      : "No se reportan campos pendientes. Revisa los hallazgos y la cobertura de fuentes antes de firmar."
  );

  const agregarItem = (lista, mensaje, destino = null, clase = "") => {
    const item = document.createElement("li");
    if (clase) item.className = clase;
    if (destino) {
      const enlace = document.createElement("a");
      enlace.href = `#${destino}`;
      enlace.dataset.destino = destino;
      enlace.textContent = mensaje;
      item.append(enlace);
    } else {
      item.textContent = mensaje;
    }
    lista.append(item);
  };

  const clavePorRotulo = (textoRotulo) => {
    const limpio = String(textoRotulo || "").trim().toLowerCase();
    const match = ROTULOS_GENERALES.find(([, r]) => r.toLowerCase() === limpio);
    return match ? match[0] : "";
  };

  if (pendientes.length) {
    for (const pendiente of pendientes.slice(0, 6)) {
      const clave = clavePorRotulo(pendiente);
      if (clave) {
        const item = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "enlace-pendiente-campo";
        btn.textContent = `${pendiente} →`;
        btn.addEventListener("click", () => {
          irABloqueInforme(
            "bloque-aspectos",
            `[data-clave="${clave}"] input, [data-clave="${clave}"] textarea`
          );
        });
        item.append(btn);
        listaPendientes.append(item);
      } else {
        agregarItem(listaPendientes, pendiente, "seccion-informe");
      }
    }
    if (pendientes.length > 6) {
      agregarItem(listaPendientes, `Y ${pendientes.length - 6} campos más.`, "seccion-informe");
    }
  } else {
    agregarItem(listaPendientes, "No se reportan campos pendientes.");
  }

  const hallazgos = estado.hallazgos || [];
  const altos = hallazgos.filter((hallazgo) => hallazgo.severidad === "alta");
  const sinVerificar = hallazgos.filter((hallazgo) => hallazgo.certeza === "sin_verificar").length;
  for (const hallazgo of altos.slice(0, 5)) {
    agregarItem(
      listaAlertas,
      `${hallazgo.regla} · ${hallazgo.titulo}`,
      "seccion-hallazgos",
      "revision-previa__alerta"
    );
  }
  if (altos.length > 5) {
    agregarItem(listaAlertas, `Y ${altos.length - 5} hallazgos altos más.`, "seccion-hallazgos");
  }
  if (sinVerificar) {
    agregarItem(
      listaAlertas,
      `${sinVerificar} ${sinVerificar === 1 ? "hallazgo depende" : "hallazgos dependen"} de fuentes sin verificar.`,
      "seccion-hallazgos"
    );
  }
  if (!altos.length && !sinVerificar) {
    agregarItem(listaAlertas, "No se reportan hallazgos altos ni fuentes pendientes de verificar.");
  }
}

export function actualizarResumenMenu() {
  actualizarDestinoCarga();
  const totalContratos = estado.totalContratos || estado.contratos.length;
  const totalDocs = estado.documentos.length;
  const conteo = contarSeveridad(estado.hallazgos || []);
  const totalHallazgos = (estado.hallazgos || []).length;
  const totalPendientes = Number(elemento("conteo-pendientes")?.textContent || "0") || 0;

  const nodoContratos = elemento("menu-conteo-contratos");
  if (nodoContratos) nodoContratos.textContent = String(totalContratos);
  const insigniaContratos = elemento("insignia-contratos");
  if (insigniaContratos) {
    insigniaContratos.textContent =
      totalContratos === 1 ? "1 contrato" : `${totalContratos} contratos`;
  }

  const nodoDocs = elemento("menu-conteo-documentos");
  if (nodoDocs) nodoDocs.textContent = String(totalDocs);
  const insigniaDocs = elemento("insignia-documentos");
  if (insigniaDocs) {
    insigniaDocs.textContent =
      totalDocs === 0 ? "Sin archivos" : totalDocs === 1 ? "1 archivo" : `${totalDocs} archivos`;
  }

  const hayAnalisis = Boolean(estado.analisis);
  const nodoAltos = elemento("menu-conteo-altos");
  if (nodoAltos) {
    nodoAltos.hidden = !hayAnalisis;
    const cantAltos = conteo.alta || 0;
    nodoAltos.textContent = String(cantAltos);
    nodoAltos.title = cantAltos === 1 ? "1 crítico" : `${cantAltos} críticos`;
    nodoAltos.setAttribute("aria-label", cantAltos === 1 ? "1 crítico" : `${cantAltos} críticos`);
  }
  const insigniaAnalizar = elemento("insignia-analizar");
  if (insigniaAnalizar) {
    insigniaAnalizar.textContent = hayAnalisis ? `${conteo.alta || 0} críticos` : "Pendiente";
  }

  const nodoHallazgos = elemento("menu-conteo-hallazgos");
  if (nodoHallazgos) {
    nodoHallazgos.hidden = !hayAnalisis;
    nodoHallazgos.textContent = String(totalHallazgos);
    nodoHallazgos.title = totalHallazgos === 1 ? "1 en total" : `${totalHallazgos} en total`;
    nodoHallazgos.setAttribute("aria-label", totalHallazgos === 1 ? "1 en total" : `${totalHallazgos} en total`);
  }
  const insigniaHallazgos = elemento("insignia-hallazgos");
  if (insigniaHallazgos) {
    insigniaHallazgos.textContent =
      totalHallazgos === 1 ? "1 en total" : `${totalHallazgos} en total`;
  }

  const nodoPendientes = elemento("menu-conteo-pendientes");
  if (nodoPendientes) {
    nodoPendientes.hidden = !hayAnalisis;
    nodoPendientes.textContent = String(totalPendientes);
  }
  const insigniaInforme = elemento("insignia-informe");
  if (insigniaInforme) {
    insigniaInforme.textContent =
      !hayAnalisis
        ? "Borrador"
        : totalPendientes === 0
          ? "Completo"
          : `${totalPendientes} pendientes`;
  }

  const enlaceHallazgos = elemento("menu-enlace-hallazgos");
  if (enlaceHallazgos) enlaceHallazgos.setAttribute("aria-disabled", String(!hayAnalisis));
  const enlaceInforme = elemento("menu-enlace-informe");
  if (enlaceInforme) enlaceInforme.setAttribute("aria-disabled", String(!hayAnalisis));
  const hayContratoEntrega = Boolean(estado.analisis || estado.borradorId);
  const enlaceEntrega = elemento("menu-enlace-entrega");
  if (enlaceEntrega) enlaceEntrega.setAttribute("aria-disabled", String(!hayContratoEntrega));
  const enlacePago = elemento("menu-enlace-pago");
  if (enlacePago) enlacePago.setAttribute("aria-disabled", String(!hayContratoEntrega));
  const enlaceAut = elemento("menu-enlace-autorizacion");
  if (enlaceAut) enlaceAut.setAttribute("aria-disabled", String(!hayContratoEntrega));
  const nodoEntrega = elemento("menu-conteo-entrega");
  if (nodoEntrega) {
    const resEnt = (estado.entrega && estado.entrega.resumen) || null;
    if (resEnt && Number(resEnt.total || 0) > 0) {
      nodoEntrega.hidden = false;
      nodoEntrega.textContent = `${resEnt.recibidos || 0}/${resEnt.total || 0}`;
    } else {
      nodoEntrega.hidden = true;
    }
  }

  const nombreActivo = elemento("contrato-activo-nombre");
  const detalleActivo = elemento("contrato-activo-detalle");
  const tarjetaActivo = elemento("contrato-activo");
  const pistaMovil = elemento("movil-contrato-pista");
  if (tarjetaActivo) tarjetaActivo.classList.remove("contrato-activo--cargando");
  if (nombreActivo && detalleActivo) {
    if (estado.expedienteDatos) {
      const proceso =
        estado.expedienteDatos.numero_proceso ||
        (estado.informe && estado.informe.numero_contrato && estado.informe.numero_contrato.valor) ||
        "Contrato en revisión";
      nombreActivo.textContent = proceso;
      detalleActivo.textContent = `${totalDocs} documentos · ${conteo.alta || 0} hallazgos altos · ${totalPendientes} pendientes`;
      if (pistaMovil) pistaMovil.textContent = proceso;
    } else if (totalDocs > 0) {
      nombreActivo.textContent = "Expediente cargado";
      detalleActivo.textContent = `${totalDocs} documentos listos para analizar.`;
      if (pistaMovil) pistaMovil.textContent = `${totalDocs} doc. cargados`;
    } else {
      nombreActivo.textContent = "Sin contrato cargado";
      detalleActivo.textContent = "Abre uno de «Mis contratos» o carga documentos nuevos.";
      if (pistaMovil) pistaMovil.textContent = "Sin contrato activo";
    }
  }
  const btnNuevo = elemento("boton-nuevo-contrato");
  if (btnNuevo) {
    btnNuevo.disabled = Boolean(estado.abriendoContrato);
  }
  const modActiva = Boolean(
    estado.informe && estado.informe.modificacion_contractual && estado.informe.modificacion_contractual.activa
  );
  const badgeMod = elemento("sidebar-estado-modificacion");
  if (badgeMod) badgeMod.hidden = !modActiva;
  const dashMod = elemento("dash-btn-modificacion");
  if (dashMod) dashMod.disabled = !hayAnalisis;
  const dashVisor = elemento("dash-btn-visor");
  if (dashVisor) dashVisor.disabled = !(totalDocs > 0 || hayContratoEntrega);
  const dashEnt = elemento("dash-btn-entrega");
  if (dashEnt) dashEnt.disabled = !hayContratoEntrega;

  if (estado.informe) {
    const garantias = (estado.informe.garantias || []).length;
    const obligaciones = (estado.informe.obligaciones || []).length;
    const pagos = (estado.informe.avance_financiero || []).length;
    const aportes = (estado.informe.seguridad_social || []).length;
    const metaGar = elemento("meta-garantias");
    if (metaGar) metaGar.textContent = garantias === 1 ? "1 póliza" : `${garantias} pólizas`;
    const metaOb = elemento("meta-obligaciones");
    if (metaOb) {
      const listaOb = estado.informe.obligaciones || [];
      const incluidas = listaOb.filter((o) => o.incluida !== false).length;
      metaOb.textContent =
        incluidas === listaOb.length
          ? (obligaciones === 1 ? "1 obligación" : `${obligaciones} obligaciones`)
          : `${incluidas} de ${listaOb.length} incluidas`;
    }
    const metaAv = elemento("meta-avance");
    if (metaAv) metaAv.textContent = pagos === 1 ? "1 pago" : `${pagos} pagos`;
    const metaSeg = elemento("meta-seguridad");
    if (metaSeg) metaSeg.textContent = aportes === 1 ? "1 periodo" : `${aportes} periodos`;
  }
  actualizarIndicesInforme();
  actualizarPanelResumen();
  actualizarRevisionPrevia();
  const tieneAnalisis = Boolean(estado.analisis);
  const hallazgosVacio = elemento("hallazgos-vacio");
  if (hallazgosVacio) hallazgosVacio.hidden = tieneAnalisis;
  const informeVacio = elemento("informe-vacio");
  if (informeVacio) informeVacio.hidden = tieneAnalisis;
  actualizarDashboardDetalle();
}

function etiquetaDeContrato(fila) {
  return fila.numero_proceso || (fila.carpeta ? `Carpeta ${fila.carpeta}` : "(sin número)");
}

export async function cargarHistorico() {
  const turno = ++secuenciaHistorico;
  const cuerpo = elemento("historico");
  cuerpo.innerHTML = "";
  try {
    const datos = await pedir("/api/analisis?limite=500");
    if (turno !== secuenciaHistorico) return;
    estado.contratos = datos.analisis || [];
    estado.totalContratos = typeof datos.total === "number" ? datos.total : estado.contratos.length;
    estado.tamanoTotalBytes = Number(datos.tamano_total_bytes) || 0;
    estado.carpetasHuerfanas = datos.carpetas_huerfanas || [];
    const vigentes = new Set(estado.contratos.map((fila) => fila.identificador));
    for (const clave of Array.from(estado.contratosSeleccionados)) {
      if (!vigentes.has(clave)) estado.contratosSeleccionados.delete(clave);
    }
    pintarContratos();
    cargarSolicitudesAcceso(cargarHistorico);
    actualizarResumenMenu();
  } catch (error) {
    if (turno !== secuenciaHistorico) return;
    estado.contratos = [];
    estado.totalContratos = 0;
    estado.tamanoTotalBytes = 0;
    estado.carpetasHuerfanas = [];
    const fila = cuerpo.insertRow();
    const celda = fila.insertCell();
    celda.colSpan = 6;
    celda.textContent = `No se pudo leer el histórico: ${error.message}`;
    actualizarResumenMenu();
  }
}

export function contratosFiltradosYOrdenados() {
  const consulta = (estado.filtroContratos || "").trim().toLowerCase();
  const filtroEstado = estado.filtroEstadoContratos || "todos";
  const orden = estado.ordenContratos || "recientes";

  const filtrados = estado.contratos.filter((fila) => {
    if (filtroEstado === "analizados" && fila.estado === "cargado") return false;
    if (filtroEstado === "cargados" && fila.estado !== "cargado") return false;
    if (filtroEstado === "sin_carpeta" && fila.carpeta_disponible !== false) return false;
    if (!consulta) return true;
    const textoBusqueda = [
      fila.numero_proceso,
      fila.numero_contrato,
      fila.carpeta,
      fila.objeto,
      fila.contratista,
      ...(fila.documentos || []).map((d) => d.nombre),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return textoBusqueda.includes(consulta);
  });

  const ordenados = [...filtrados];
  ordenados.sort((a, b) => {
    if (orden === "antiguos") {
      return String(a.actualizado || "").localeCompare(String(b.actualizado || ""));
    }
    if (orden === "proceso") {
      return etiquetaDeContrato(a).localeCompare(etiquetaDeContrato(b), "es-CO");
    }
    if (orden === "valor") {
      return (Number(b.valor_adjudicado) || 0) - (Number(a.valor_adjudicado) || 0);
    }
    return String(b.actualizado || "").localeCompare(String(a.actualizado || ""));
  });
  return ordenados;
}

function actualizarControlesLoteContratos(visibles) {
  const totalBase = estado.totalContratos || estado.contratos.length;
  const resumenLista = elemento("resumen-lista-contratos");
  if (resumenLista) {
    const partes = [`Mostrando ${visibles.length} de ${totalBase} ${totalBase === 1 ? "contrato" : "contratos"}`];
    if (estado.tamanoTotalBytes > 0) {
      partes.push(`${formatearBytes(estado.tamanoTotalBytes)} en disco`);
    }
    resumenLista.textContent = partes.join(" · ");
  }

  const seleccionTodos = elemento("seleccionar-todos-contratos");
  if (seleccionTodos) {
    const visiblesSeleccionables = visibles.filter(
      (f) => !estado.eliminandoContratos.has(f.identificador)
    );
    const seleccionadosVisibles = visiblesSeleccionables.filter((f) =>
      estado.contratosSeleccionados.has(f.identificador)
    );
    seleccionTodos.disabled = !visiblesSeleccionables.length || estado.eliminandoLote;
    seleccionTodos.checked =
      visiblesSeleccionables.length > 0 &&
      seleccionadosVisibles.length === visiblesSeleccionables.length;
    seleccionTodos.indeterminate =
      seleccionadosVisibles.length > 0 &&
      seleccionadosVisibles.length < visiblesSeleccionables.length;
  }

  const seleccionadosCount = estado.contratosSeleccionados.size;
  const botonEliminarSel = elemento("boton-eliminar-seleccionados");
  if (botonEliminarSel) {
    botonEliminarSel.hidden = seleccionadosCount === 0;
    botonEliminarSel.disabled = seleccionadosCount === 0 || estado.eliminandoLote;
    botonEliminarSel.textContent =
      seleccionadosCount > 0
        ? `Eliminar seleccionados (${seleccionadosCount})`
        : "Eliminar seleccionados";
  }

  const sinCarpeta = estado.contratos.filter((f) => f.carpeta_disponible === false);
  const btnSinCarpeta = elemento("boton-limpiar-sin-carpeta");
  if (btnSinCarpeta) {
    btnSinCarpeta.hidden = sinCarpeta.length === 0;
    btnSinCarpeta.disabled = estado.eliminandoLote;
    btnSinCarpeta.textContent = `Limpiar sin carpeta (${sinCarpeta.length})`;
  }

  const borradores = estado.contratos.filter((f) => f.estado === "cargado");
  const btnBorradores = elemento("boton-limpiar-borradores");
  if (btnBorradores) {
    btnBorradores.hidden = borradores.length === 0;
    btnBorradores.disabled = estado.eliminandoLote;
    btnBorradores.textContent = `Limpiar borradores (${borradores.length})`;
  }

  const huerfanas = estado.carpetasHuerfanas || [];
  const btnHuerfanas = elemento("boton-limpiar-huerfanas");
  if (btnHuerfanas) {
    btnHuerfanas.hidden = huerfanas.length === 0;
    btnHuerfanas.disabled = estado.eliminandoLote;
    btnHuerfanas.textContent = `Limpiar carpetas huérfanas (${huerfanas.length})`;
  }
}

export function pintarContratos() {
  const cuerpo = elemento("historico");
  if (!cuerpo) return;
  cuerpo.innerHTML = "";

  if (!estado.contratos.length) {
    actualizarControlesLoteContratos([]);
    const fila = cuerpo.insertRow();
    const celda = fila.insertCell();
    celda.colSpan = 4;
    celda.textContent = "Todavía no hay expedientes analizados.";
    return;
  }

  const visibles = contratosFiltradosYOrdenados();
  actualizarControlesLoteContratos(visibles);

  if (!visibles.length) {
    const fila = cuerpo.insertRow();
    const celda = fila.insertCell();
    celda.colSpan = 4;
    celda.textContent = "Ningún contrato coincide con esa búsqueda.";
    return;
  }

  // Varios análisis del mismo proceso se ven idénticos en la lista: hay que distinguirlos
  // por su expediente y su fecha, o se abre el equivocado y el alcance parece incompleto.
  const conteoPorProceso = new Map();
  for (const f of visibles) {
    const clave = f.numero_proceso || "";
    if (!clave) continue;
    conteoPorProceso.set(clave, (conteoPorProceso.get(clave) || 0) + 1);
  }
  const procesoRepetido = (f) => (conteoPorProceso.get(f.numero_proceso || "") || 0) > 1;

  for (const fila of visibles) {
    const tr = cuerpo.insertRow();
    if (fila.identificador === estado.analisis || fila.identificador === estado.borradorId) {
      tr.classList.add("fila-contrato--activa");
    }
    const abriendo = estado.abriendoContrato === fila.identificador;
    const eliminando =
      estado.eliminandoContratos.has(fila.identificador) || estado.eliminandoLote;
    if (abriendo) {
      tr.classList.add("fila-contrato--abriendo");
    }
    if (eliminando) {
      tr.classList.add("fila-contrato--eliminando");
    }

    const etiquetaContrato = etiquetaDeContrato(fila);

    // 0. Selección múltiple
    const celdaSeleccion = tr.insertCell();
    celdaSeleccion.className = "columna-seleccion";
    const casilla = document.createElement("input");
    casilla.type = "checkbox";
    casilla.className = "seleccion-contrato";
    casilla.checked = estado.contratosSeleccionados.has(fila.identificador);
    casilla.disabled = eliminando;
    casilla.setAttribute("aria-label", `Seleccionar ${etiquetaContrato}`);
    casilla.addEventListener("change", () => {
      if (casilla.checked) {
        estado.contratosSeleccionados.add(fila.identificador);
      } else {
        estado.contratosSeleccionados.delete(fila.identificador);
      }
      actualizarControlesLoteContratos(visibles);
    });
    celdaSeleccion.append(casilla);

    // 1. Proceso y contrato
    const celdaProceso = tr.insertCell();
    const bloqueTitulo = document.createElement("div");
    bloqueTitulo.className = "contrato-celda-titulo";
    const enlace = document.createElement("button");
    enlace.type = "button";
    enlace.className = "boton boton--compacto";
    enlace.textContent = abriendo ? "Abriendo…" : etiquetaContrato;
    enlace.disabled = abriendo || eliminando;
    enlace.setAttribute(
      "aria-label",
      abriendo ? `Abriendo ${etiquetaContrato}` : `Abrir ${etiquetaContrato}`
    );
    enlace.addEventListener("click", () => abrirAnalisis(fila.identificador, { desplazar: false }));
    bloqueTitulo.append(enlace);
    if (fila.numero_contrato) {
      const subContrato = document.createElement("p");
      subContrato.className = "contrato-subdato";
      subContrato.textContent = `Contrato: ${fila.numero_contrato}`;
      bloqueTitulo.append(subContrato);
    } else if (fila.carpeta && fila.numero_proceso) {
      const subCarpeta = document.createElement("p");
      subCarpeta.className = "contrato-subdato";
      subCarpeta.textContent = `Carpeta: ${fila.carpeta}`;
      bloqueTitulo.append(subCarpeta);
    }
    if (fila.carpeta && procesoRepetido(fila)) {
      const sufijo = String(fila.carpeta).split("__").pop();
      const subExpediente = document.createElement("p");
      subExpediente.className = "contrato-subdato contrato-subdato--distintivo";
      const actualizado = fechaYHora(fila.actualizado);
      subExpediente.textContent = actualizado
        ? `Expediente ${sufijo} · actualizado ${actualizado}`
        : `Expediente ${sufijo}`;
      bloqueTitulo.append(subExpediente);
    }
    const conAdicion = Number(fila.elementos_con_adicion || 0);
    if (conAdicion > 0) {
      const insignia = document.createElement("span");
      insignia.className = "tarjeta__insignia entrega-badge--adicion";
      insignia.textContent = `Con adición (${conAdicion})`;
      insignia.title = `${plural(conAdicion, "elemento")} con cantidad adicionada en la entrega.`;
      bloqueTitulo.append(insignia);
    }
    const parrafoObjeto = document.createElement("p");
    parrafoObjeto.className = "prosa";
    parrafoObjeto.style.margin = "0.25rem 0 0";
    parrafoObjeto.textContent = fila.objeto || "Sin objeto registrado";
    bloqueTitulo.append(parrafoObjeto);
    if (fila.contratista) {
      const parrafoContratista = document.createElement("p");
      parrafoContratista.className = "contrato-subdato";
      parrafoContratista.textContent = `Contratista: ${fila.contratista}`;
      bloqueTitulo.append(parrafoContratista);
    }
    celdaProceso.append(bloqueTitulo);

    // 2. Estado y documentos
    const docs = fila.documentos || [];
    const totalDocs = fila.total_documentos ?? docs.length;
    const docsMod = fila.documentos_modificacion || [];
    const expandido = estado.contratosExpandidos.has(fila.identificador);
    const celdaEstado = tr.insertCell();
    const resumenEstado = document.createElement("div");
    resumenEstado.className = "estado-resumen";
    const cuentaDocs = document.createElement("span");
    cuentaDocs.textContent = totalDocs === 1 ? "1 documento" : `${totalDocs} documentos`;
    resumenEstado.append(cuentaDocs);
    if (docsMod.length) {
      const cuentaMod = document.createElement("span");
      cuentaMod.className = "contrato-subdato";
      cuentaMod.textContent =
        docsMod.length === 1 ? "1 soporte mod." : `${docsMod.length} soportes mod.`;
      resumenEstado.append(cuentaMod);
    }
    if (fila.carpeta_disponible === false) {
      const sinDisco = document.createElement("span");
      sinDisco.className = "estado-resumen__huerfano";
      sinDisco.textContent = "Sin carpeta en disco";
      resumenEstado.append(sinDisco);
    }
    if (fila.estado === "cargado") {
      const pendienteAnalisis = document.createElement("span");
      pendienteAnalisis.className = "estado-resumen__pendiente";
      pendienteAnalisis.textContent = "Pendiente de análisis";
      const fecha = document.createElement("span");
      fecha.className = "contrato-subdato";
      fecha.textContent = (fila.actualizado || "").slice(0, 16).replace("T", " ");
      resumenEstado.append(pendienteAnalisis, fecha);
    } else {
      const valor = document.createElement("span");
      valor.textContent = fila.valor_adjudicado
        ? `Valor: ${formatearPesos(fila.valor_adjudicado)}`
        : "Valor: —";
      const altos = document.createElement("span");
      altos.className = fila.hallazgos_altos > 0 ? "estado-resumen__alerta" : "";
      altos.textContent = `Hallazgos altos: ${fila.hallazgos_altos}`;
      const pendientes = document.createElement("span");
      pendientes.className = (fila.campos_pendientes || 0) > 0 ? "estado-resumen__pendiente" : "";
      pendientes.textContent = `Pendientes: ${fila.campos_pendientes ?? 0}`;
      const fecha = document.createElement("span");
      fecha.className = "contrato-subdato";
      fecha.textContent = (fila.actualizado || "").slice(0, 16).replace("T", " ");
      resumenEstado.append(valor, altos, pendientes, fecha);
    }
    celdaEstado.append(resumenEstado);

    // 5. Acciones: «Abrir» + menú desplegable «⋯»
    const celdaAcciones = tr.insertCell();
    const acciones = document.createElement("div");
    acciones.className = "contrato-acciones";

    const botonAbrirFila = document.createElement("button");
    botonAbrirFila.type = "button";
    botonAbrirFila.className = "boton boton--compacto";
    botonAbrirFila.textContent = abriendo ? "Abriendo…" : "Abrir";
    botonAbrirFila.disabled = abriendo || eliminando;
    botonAbrirFila.setAttribute("aria-label", `Abrir contrato ${etiquetaContrato}`);
    botonAbrirFila.addEventListener("click", () => abrirAnalisis(fila.identificador, { desplazar: false }));
    acciones.append(botonAbrirFila);

    const menuFila = document.createElement("details");
    menuFila.className = "menu-fila";
    const triggerMenu = document.createElement("summary");
    triggerMenu.className = "menu-fila__trigger";
    triggerMenu.textContent = "⋯";
    triggerMenu.setAttribute("aria-label", `Más acciones para ${etiquetaContrato}`);
    triggerMenu.title = "Más acciones";

    const panelMenu = document.createElement("div");
    panelMenu.className = "menu-fila__panel";

    const cerrarMenu = () => {
      menuFila.open = false;
    };

    if (docs.length || docsMod.length) {
      const botonVerDocs = document.createElement("button");
      botonVerDocs.type = "button";
      botonVerDocs.className = "boton boton--compacto";
      botonVerDocs.disabled = eliminando;
      botonVerDocs.setAttribute("aria-expanded", String(expandido));
      botonVerDocs.textContent = expandido ? "Ocultar archivos" : "Ver archivos";
      botonVerDocs.addEventListener("click", () => {
        cerrarMenu();
        if (estado.contratosExpandidos.has(fila.identificador)) {
          estado.contratosExpandidos.delete(fila.identificador);
        } else {
          estado.contratosExpandidos.add(fila.identificador);
        }
        pintarContratos();
      });
      panelMenu.append(botonVerDocs);
    }

    const botonAgregar = document.createElement("button");
    botonAgregar.type = "button";
    botonAgregar.className = "boton boton--compacto";
    botonAgregar.textContent = "Agregar documentos";
    botonAgregar.disabled = eliminando;
    botonAgregar.addEventListener("click", () => {
      cerrarMenu();
      estado.contratoParaAgregar = fila.identificador;
      elemento("archivos-contrato-directo").click();
    });

    const botonRespaldo = document.createElement("a");
    botonRespaldo.className = "boton boton--compacto";
    botonRespaldo.href = `/api/analisis/${encodeURIComponent(fila.identificador)}/respaldo.zip`;
    botonRespaldo.textContent = "Respaldo (.zip)";
    botonRespaldo.addEventListener("click", cerrarMenu);

    const botonEliminar = document.createElement("button");
    botonEliminar.type = "button";
    botonEliminar.className = "boton boton--compacto boton--peligro";
    botonEliminar.textContent = eliminando ? "Eliminando…" : "Eliminar";
    botonEliminar.disabled = eliminando;
    botonEliminar.addEventListener("click", () => {
      cerrarMenu();
      eliminarContrato(fila.identificador, etiquetaContrato);
    });

    panelMenu.append(botonAgregar, botonRespaldo, botonEliminar);
    menuFila.append(triggerMenu, panelMenu);
    acciones.append(menuFila);
    celdaAcciones.append(acciones);

    // Fila expandible con los documentos agrupados por etapa
    if (expandido && (docs.length || docsMod.length)) {
      const trDetalle = cuerpo.insertRow();
      trDetalle.className = "fila-detalle-contrato";
      const tdDetalle = trDetalle.insertCell();
      tdDetalle.colSpan = 4;

      const tituloDetalle = document.createElement("p");
      tituloDetalle.className = "detalle-contrato__titulo";
      const totalArchivos = docs.length + docsMod.length;
      tituloDetalle.textContent = `Documentos guardados en ${fila.numero_proceso || "este contrato"} (${totalArchivos}):`;
      tdDetalle.append(tituloDetalle);

      const rejillaEtapas = document.createElement("div");
      rejillaEtapas.className = "contrato-etapas-grid";
      const grupos = agruparDocumentosPorEtapa(docs);
      const carpetaDisponible = fila.carpeta && fila.carpeta_disponible !== false;

      const agregarTarjetaGrupo = (tituloGrupo, listaDocs, esModificacion = false) => {
        const tarjeta = document.createElement("section");
        tarjeta.className = "contrato-etapa-tarjeta";
        const cab = document.createElement("div");
        cab.className = "contrato-etapa-tarjeta__cabeza";
        const h = document.createElement("h4");
        h.textContent = tituloGrupo;
        const badge = document.createElement("span");
        badge.className = "tarjeta__insignia";
        badge.textContent = String(listaDocs.length);
        cab.append(h, badge);
        tarjeta.append(cab);

        const lista = document.createElement("ul");
        lista.className = "lista-docs-contrato";
        for (const doc of listaDocs) {
          const item = document.createElement("li");
          item.className = "doc-chip";
          const nombre = document.createElement("span");
          nombre.className = "doc-chip__nombre";
          nombre.textContent = doc.nombre;
          const tipo = document.createElement("span");
          tipo.className = "doc-chip__tipo";
          tipo.textContent = esModificacion
            ? "soporte de modificación"
            : (doc.tipo || "desconocido").replace(/_/g, " ");
          item.append(nombre, tipo);
          if (carpetaDisponible) {
            const accionesChip = document.createElement("div");
            accionesChip.className = "doc-chip__acciones";
            const botonPreview = document.createElement("button");
            botonPreview.type = "button";
            botonPreview.className = "boton boton--compacto";
            botonPreview.textContent = "Vista previa";
            botonPreview.addEventListener("click", async () => {
              botonPreview.disabled = true;
              botonPreview.textContent = "Abriendo…";
              try {
                await abrirVisorDesdeContrato(fila, doc.nombre, {
                  origen: esModificacion ? "modificacion" : "expediente",
                });
              } finally {
                botonPreview.disabled = false;
                botonPreview.textContent = "Vista previa";
              }
            });
            const urlDescarga = esModificacion
              ? urlArchivoModificacion(fila.identificador, doc.nombre, { descargar: true })
              : urlArchivoExpediente(fila.carpeta, doc.nombre, { descargar: true });
            const enlaceDescarga = crearEnlaceDescarga(urlDescarga, doc.nombre);
            accionesChip.append(botonPreview, enlaceDescarga);
            if (esModificacion) {
              const botonQuitarMod = document.createElement("button");
              botonQuitarMod.type = "button";
              botonQuitarMod.className = "boton boton--compacto boton--peligro";
              botonQuitarMod.textContent = "Eliminar";
              botonQuitarMod.addEventListener("click", () =>
                eliminarSoporteModificacion(doc.nombre, fila.identificador)
              );
              accionesChip.append(botonQuitarMod);
            }
            item.append(accionesChip);
          }
          lista.append(item);
        }
        tarjeta.append(lista);
        rejillaEtapas.append(tarjeta);
      };

      for (const grupo of grupos) {
        agregarTarjetaGrupo(grupo.titulo, grupo.documentos, false);
      }
      if (docsMod.length) {
        agregarTarjetaGrupo("Modificación / adición (soportes cargados)", docsMod, true);
      }
      tdDetalle.append(rejillaEtapas);
    }
  }
}

export async function agregarDocumentosAContrato(evento) {
  const entrada = evento.target;
  const clave = estado.contratoParaAgregar;
  if (!clave || !entrada.files || !entrada.files.length) return;

  const cuerpo = new FormData();
  for (const archivo of entrada.files) {
    cuerpo.append("archivos", archivo);
  }
  try {
    const datos = await conProgreso(
      "aviso-contratos",
      "Agregando documentos al contrato y actualizando el análisis",
      () =>
        pedir(`/api/analisis/${encodeURIComponent(clave)}/documentos?reanalizar=true`, {
          method: "POST",
          body: cuerpo,
        })
    );
    if (!datos.agregados) {
      // Todo estaba ya en el contrato: no hay un análisis nuevo que mostrar.
      mostrarAviso("aviso-contratos", datos.mensaje);
      return;
    }
    estado.expediente = datos.carpeta || estado.expediente;
    aplicarResultado(datos);
    estado.contratosExpandidos.add(datos.analisis);
    await cargarHistorico();
    mostrarAviso(
      "aviso-contratos",
      `${datos.mensaje} Total actual: ${(datos.documentos || []).length}.`
    );
  } catch (error) {
    mostrarAviso("aviso-contratos", error.message, true);
  } finally {
    entrada.value = "";
    estado.contratoParaAgregar = "";
  }
}

async function eliminarContrato(clave, etiqueta) {
  if (!clave || estado.eliminandoContratos.has(clave) || estado.eliminandoLote) return;
  const confirmado = await confirmarAccion({
    titulo: "Eliminar contrato guardado",
    mensaje: `¿Seguro que deseas eliminar ${etiqueta} y sus documentos guardados? Esta acción no se puede deshacer.`,
    textoConfirmar: "Eliminar definitivamente",
  });
  if (!confirmado) return;

  estado.eliminandoContratos.add(clave);
  pintarContratos();
  let yaEliminado = false;
  let fallo = "";
  try {
    await conProgreso("aviso-contratos", `Eliminando ${etiqueta}`, () =>
      pedir(`/api/analisis/${encodeURIComponent(clave)}`, { method: "DELETE" })
    );
    estado.contratosExpandidos.delete(clave);
    estado.contratosSeleccionados.delete(clave);
    if (estado.analisis === clave || estado.borradorId === clave) {
      iniciarNuevoContrato();
    }
  } catch (error) {
    if (String(error.message || "").includes("No existe ese análisis")) {
      yaEliminado = true;
      estado.contratosExpandidos.delete(clave);
      estado.contratosSeleccionados.delete(clave);
    } else {
      fallo = error.message;
    }
  } finally {
    estado.eliminandoContratos.delete(clave);
  }

  await cargarHistorico();
  await cargarSalud();
  if (fallo) {
    mostrarAviso("aviso-contratos", fallo, true);
  } else if (yaEliminado) {
    mostrarAviso("aviso-contratos", `${etiqueta} ya había sido eliminado; se actualizó la lista.`);
  } else {
    mostrarAviso("aviso-contratos", `Se eliminó ${etiqueta}.`);
  }
}

export async function eliminarContratosEnLote(claves, titulo, mensaje) {
  const unicas = Array.from(new Set(claves)).filter(Boolean);
  if (!unicas.length || estado.eliminandoLote) return;

  const porClave = new Map(estado.contratos.map((f) => [f.identificador, f]));
  const detalles = unicas.slice(0, 5).map((clave) => {
    const fila = porClave.get(clave);
    return fila ? etiquetaDeContrato(fila) : clave;
  });
  if (unicas.length > 5) {
    detalles.push(`… y ${unicas.length - 5} contratos más.`);
  }

  const confirmado = await confirmarAccion({
    titulo,
    mensaje,
    detalles,
    textoConfirmar: `Eliminar ${unicas.length}`,
  });
  if (!confirmado) return;

  estado.eliminandoLote = true;
  pintarContratos();
  let resultado = null;
  let fallo = "";
  try {
    resultado = await conProgreso(
      "aviso-contratos",
      `Eliminando ${unicas.length} contratos seleccionados`,
      () =>
        pedir("/api/analisis/eliminar-lote", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ claves: unicas }),
        })
    );
    const borrados = new Set([
      ...(resultado.eliminados || []),
      ...(resultado.no_encontrados || []),
    ]);
    for (const clave of borrados) {
      estado.contratosExpandidos.delete(clave);
      estado.contratosSeleccionados.delete(clave);
    }
    if (borrados.has(estado.analisis) || borrados.has(estado.borradorId)) {
      iniciarNuevoContrato();
    }
  } catch (error) {
    fallo = error.message;
  } finally {
    estado.eliminandoLote = false;
  }

  await cargarHistorico();
  await cargarSalud();
  if (fallo) {
    mostrarAviso("aviso-contratos", fallo, true);
    return;
  }
  const totalEliminados = (resultado && resultado.total_eliminados) || 0;
  const errores = (resultado && resultado.errores) || [];
  if (errores.length) {
    mostrarAviso(
      "aviso-contratos",
      `Se eliminaron ${totalEliminados} contratos; ${errores.length} no se pudieron borrar (${errores[0].detalle}).`,
      true
    );
  } else {
    mostrarAviso(
      "aviso-contratos",
      totalEliminados === 1
        ? "Se eliminó 1 contrato."
        : `Se eliminaron ${totalEliminados} contratos.`
    );
  }
}

export async function limpiarCarpetasHuerfanas() {
  const huerfanas = estado.carpetasHuerfanas || [];
  if (!huerfanas.length || estado.eliminandoLote) return;
  const totalBytes = huerfanas.reduce((acc, item) => acc + (Number(item.bytes) || 0), 0);
  const detalles = huerfanas
    .slice(0, 5)
    .map((h) => `${h.carpeta} (${h.archivos} archivos, ${formatearBytes(h.bytes)})`);
  if (huerfanas.length > 5) {
    detalles.push(`… y ${huerfanas.length - 5} carpetas más.`);
  }
  const confirmado = await confirmarAccion({
    titulo: "Limpiar carpetas huérfanas del almacén",
    mensaje: `Se encontraron ${huerfanas.length} carpetas en disco (${formatearBytes(totalBytes)}) sin contrato registrado. ¿Deseas eliminarlas?`,
    detalles,
    textoConfirmar: "Eliminar carpetas huérfanas",
  });
  if (!confirmado) return;

  estado.eliminandoLote = true;
  pintarContratos();
  let resultado = null;
  let fallo = "";
  try {
    resultado = await conProgreso(
      "aviso-contratos",
      "Eliminando carpetas huérfanas del almacén",
      () => pedir("/api/almacen/limpiar-huerfanas", { method: "POST" })
    );
  } catch (error) {
    fallo = error.message;
  } finally {
    estado.eliminandoLote = false;
  }

  await cargarHistorico();
  await cargarSalud();
  if (fallo) {
    mostrarAviso("aviso-contratos", fallo, true);
    return;
  }
  mostrarAviso(
    "aviso-contratos",
    `Se eliminaron ${resultado.total_eliminadas} carpetas huérfanas y se liberaron ${formatearBytes(resultado.bytes_liberados)}.`
  );
}
