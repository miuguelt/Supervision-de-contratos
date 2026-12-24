/* Módulo colaboracion.js — preflight SHA-256, colaboradores del contrato y bandeja de solicitudes. */

import { mensajeErrorHttp, pedirConVersion } from "./api.js";
import { elemento, estado, mostrarAviso, pedir, texto } from "./estado.js";
import { confirmarAccion } from "./navegacion.js";

let secuenciaColaboradores = 0;

const ETIQUETAS_ORIGEN = {
  auto_sha256: "Vínculo automático (SHA-256)",
  automatico: "Vínculo automático (SHA-256)",
  sha256: "Vínculo automático (SHA-256)",
  solicitud_aprobada: "Solicitud aprobada",
  aprobada: "Solicitud aprobada",
  manual: "Vínculo manual",
  migracion: "Migración de duplicados",
  coordinacion: "Asignado por coordinación",
};

function claveContratoActivo() {
  return estado.analisis || estado.borradorId || "";
}

function etiquetaOrigen(origen) {
  const clave = String(origen || "").trim().toLowerCase();
  if (!clave) return "Vínculo registrado";
  return ETIQUETAS_ORIGEN[clave] || clave.replace(/_/g, " ");
}

function etiquetaRol(rol) {
  return String(rol || "").toLowerCase() === "coordinacion" ? "Coordinación" : "Supervisor";
}

function puedeGestionarColaboradores(propietarioId) {
  const usuario = estado.usuario;
  if (!usuario) return false;
  if (usuario.rol === "coordinacion") return true;
  return Boolean(propietarioId && usuario.identificador === propietarioId);
}

function describirPropietario(propietarioId) {
  if (!propietarioId) return "Sin propietario asignado (contrato local).";
  if (estado.usuario && estado.usuario.identificador === propietarioId) {
    const etiqueta = estado.usuario.nombre || estado.usuario.correo || propietarioId;
    return `${etiqueta} (tú)`;
  }
  return propietarioId;
}

function mostrarAvisoColaboradores(mensaje, esError = false) {
  const nodo = elemento("aviso-colaboradores");
  if (!nodo) return;
  nodo.hidden = !mensaje;
  mostrarAviso("aviso-colaboradores", mensaje, esError);
}

function fijarEstadoPanelColaboradores(modo, { propietarioId = "", detalleError = "", total = 0 } = {}) {
  const panel = elemento("panel-colaboradores");
  const insignia = elemento("insignia-colaboradores");
  const bloquePropietario = elemento("colaboradores-propietario");
  const bloqueCargando = elemento("colaboradores-cargando");
  const bloqueVacio = elemento("colaboradores-vacio");
  const bloqueError = elemento("colaboradores-error");
  const textoError = elemento("colaboradores-error-texto");
  const lista = elemento("colaboradores-lista");
  if (!panel) return;

  panel.dataset.estadoColaboradores = modo;
  if (bloqueCargando) bloqueCargando.hidden = modo !== "cargando";
  if (bloqueVacio) bloqueVacio.hidden = modo !== "vacio";
  if (bloqueError) bloqueError.hidden = modo !== "error";
  if (lista) lista.hidden = modo !== "datos";

  if (bloquePropietario) {
    const mostrarProp = modo === "vacio" || modo === "datos";
    bloquePropietario.hidden = !mostrarProp;
    if (mostrarProp) {
      bloquePropietario.replaceChildren();
      const rotulo = document.createElement("span");
      rotulo.className = "colaboradores-propietario__rotulo";
      rotulo.textContent = "Propietario: ";
      const valor = document.createElement("strong");
      valor.textContent = describirPropietario(propietarioId);
      bloquePropietario.append(rotulo, valor);
    }
  }

  if (modo === "error" && textoError) {
    texto(textoError, detalleError || "No fue posible cargar los colaboradores de este contrato.");
  }

  if (insignia) {
    if (modo === "cargando") texto(insignia, "Cargando…");
    else if (modo === "error") texto(insignia, "Error");
    else if (modo === "vacio") texto(insignia, "Solo propietario");
    else if (modo === "datos") {
      texto(insignia, total === 1 ? "1 colaborador" : `${total} colaboradores`);
    } else {
      texto(insignia, "—");
    }
  }
}

export function limpiarPanelColaboradores() {
  secuenciaColaboradores += 1;
  const lista = elemento("colaboradores-lista");
  if (lista) lista.replaceChildren();
  mostrarAvisoColaboradores("");
  fijarEstadoPanelColaboradores("inactivo");
}

function renderizarListaColaboradores(clave, propietarioId, colaboradores) {
  const lista = elemento("colaboradores-lista");
  if (!lista) return;
  lista.replaceChildren();
  const gestiona = puedeGestionarColaboradores(propietarioId);

  for (const c of colaboradores) {
    const fila = document.createElement("li");
    fila.className = "colaborador-item";
    fila.dataset.colaboradorId = c.usuario_id || "";

    const info = document.createElement("div");
    info.className = "colaborador-item__info";

    const nombre = document.createElement("strong");
    nombre.className = "colaborador-item__nombre";
    const etiqueta = c.nombre || c.correo || c.usuario_id || "Colaborador";
    nombre.textContent = etiqueta;

    const meta = document.createElement("p");
    meta.className = "prosa prosa--izquierda colaborador-item__meta";
    const partes = [etiquetaRol(c.rol)];
    if (c.correo && c.correo !== etiqueta) partes.push(c.correo);
    if (c.origen_vinculo) partes.push(etiquetaOrigen(c.origen_vinculo));
    meta.textContent = partes.join(" · ");

    info.append(nombre, meta);
    fila.append(info);

    if (gestiona && c.usuario_id) {
      const btnRetirar = document.createElement("button");
      btnRetirar.type = "button";
      btnRetirar.className = "boton boton--compacto boton--peligro";
      btnRetirar.dataset.retirarColaborador = c.usuario_id;
      btnRetirar.textContent = "Retirar";
      btnRetirar.setAttribute("aria-label", `Retirar a ${etiqueta} del contrato`);
      btnRetirar.addEventListener("click", () =>
        retirarColaboradorContrato(clave, c.usuario_id, etiqueta)
      );
      fila.append(btnRetirar);
    }

    lista.append(fila);
  }
}

export function conectarEventosColaboradores() {
  const btnRecargar = elemento("boton-recargar-colaboradores");
  if (btnRecargar && !btnRecargar.dataset.conectado) {
    btnRecargar.dataset.conectado = "1";
    btnRecargar.addEventListener("click", () => cargarColaboradoresContrato());
  }
  const btnReintentar = elemento("boton-reintentar-colaboradores");
  if (btnReintentar && !btnReintentar.dataset.conectado) {
    btnReintentar.dataset.conectado = "1";
    btnReintentar.addEventListener("click", () => cargarColaboradoresContrato());
  }
}

export async function cargarColaboradoresContrato(claveExplicita = "") {
  const panel = elemento("panel-colaboradores");
  if (!panel) return;
  conectarEventosColaboradores();
  const clave = claveExplicita || claveContratoActivo();
  if (!clave) {
    limpiarPanelColaboradores();
    return;
  }

  const solicitudActual = (secuenciaColaboradores += 1);
  mostrarAvisoColaboradores("");
  fijarEstadoPanelColaboradores("cargando");

  try {
    const datos = await pedirConVersion(
      `/api/analisis/${encodeURIComponent(clave)}/colaboradores`
    );
    if (solicitudActual !== secuenciaColaboradores) return;
    if (claveContratoActivo() && claveContratoActivo() !== clave) return;

    const propietarioId = datos.propietario_id || "";
    const colaboradores = Array.isArray(datos.colaboradores) ? datos.colaboradores : [];
    if (!colaboradores.length) {
      const lista = elemento("colaboradores-lista");
      if (lista) lista.replaceChildren();
      fijarEstadoPanelColaboradores("vacio", { propietarioId });
      return;
    }

    renderizarListaColaboradores(clave, propietarioId, colaboradores);
    fijarEstadoPanelColaboradores("datos", {
      propietarioId,
      total: colaboradores.length,
    });
  } catch (error) {
    if (solicitudActual !== secuenciaColaboradores) return;
    fijarEstadoPanelColaboradores("error", {
      detalleError: error.message || "No fue posible consultar los colaboradores.",
    });
  }
}

async function retirarColaboradorContrato(clave, colaboradorId, etiqueta) {
  const confirmado = await confirmarAccion({
    titulo: "Retirar colaborador",
    mensaje: `¿Seguro que deseas retirar a ${etiqueta} de este contrato compartido? Perderá el acceso hasta que vuelva a acreditarlo o se apruebe una nueva solicitud.`,
    textoConfirmar: "Retirar colaborador",
    textoCancelar: "Cancelar",
    esPeligroso: true,
  });
  if (!confirmado) return;

  mostrarAvisoColaboradores("");
  try {
    const respuesta = await fetch(
      `/api/analisis/${encodeURIComponent(clave)}/colaboradores/${encodeURIComponent(colaboradorId)}`,
      { method: "DELETE" }
    );
    if (!respuesta.ok) {
      let detalle = "";
      try {
        const cuerpo = await respuesta.json();
        detalle = cuerpo && cuerpo.detail ? String(cuerpo.detail) : "";
      } catch (_) {
        /* respuesta sin JSON */
      }
      throw new Error(mensajeErrorHttp(respuesta.status, detalle));
    }
    await cargarColaboradoresContrato(clave);
    mostrarAvisoColaboradores(`Se retiró a ${etiqueta} del contrato.`);
  } catch (error) {
    mostrarAvisoColaboradores(
      error.message || "No se pudo retirar al colaborador.",
      true
    );
  }
}

async function sha256HexNavegador(archivo) {
  if (!window.crypto || !window.crypto.subtle || typeof archivo.arrayBuffer !== "function") {
    return "";
  }
  const buffer = await archivo.arrayBuffer();
  const resumen = await window.crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(resumen))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

/**
 * Calcula SHA-256 de cada archivo en el navegador y pregunta al servidor si el contrato ya existe.
 * Nunca bloquea la carga: si Web Crypto no está disponible o falla el preflight, devuelve ``null``.
 */
export async function preflightArchivos(archivos) {
  if (!archivos || !archivos.length) return null;
  try {
    const lista = [];
    for (const archivo of archivos) {
      const sha256 = await sha256HexNavegador(archivo);
      if (!sha256) return null;
      lista.push({
        nombre: archivo.name,
        tamano_bytes: archivo.size || 0,
        sha256,
      });
    }
    return await pedir("/api/expedientes/preflight", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ archivos: lista }),
    });
  } catch {
    return null;
  }
}

/**
 * Consulta las solicitudes pendientes de acceso compartido y actualiza la bandeja interna.
 */
export async function cargarSolicitudesAcceso(alResolver) {
  conectarEventosColaboradores();
  const contenedor = elemento("bandeja-solicitudes-acceso");
  const lista = elemento("lista-solicitudes-acceso");
  if (!contenedor || !lista) return;
  try {
    const datos = await pedir("/api/solicitudes-acceso");
    const solicitudes = datos.solicitudes || [];
    lista.replaceChildren();
    if (!solicitudes.length) {
      contenedor.hidden = true;
    } else {
      for (const s of solicitudes) {
        const fila = document.createElement("div");
        fila.className = "solicitud-acceso-item";

        const info = document.createElement("p");
        info.className = "prosa";
        const quien = s.solicitante_nombre || s.solicitante_correo || s.solicitante_id;
        const proceso = s.numero_proceso || s.analisis_id;
        info.textContent = `${quien} solicita acceso al contrato ${proceso}. ${s.evidencia_resumen || ""}`.trim();

        const acciones = document.createElement("div");
        acciones.className = "contrato-acciones";

        const btnAprobar = document.createElement("button");
        btnAprobar.type = "button";
        btnAprobar.className = "boton boton--compacto boton--primario";
        btnAprobar.textContent = "Aprobar";
        btnAprobar.addEventListener("click", () =>
          resolverSolicitud(s.identificador, "aprobada", alResolver, s.analisis_id)
        );

        const btnRechazar = document.createElement("button");
        btnRechazar.type = "button";
        btnRechazar.className = "boton boton--compacto boton--peligro";
        btnRechazar.textContent = "Rechazar";
        btnRechazar.addEventListener("click", () =>
          resolverSolicitud(s.identificador, "rechazada", alResolver, s.analisis_id)
        );

        acciones.append(btnAprobar, btnRechazar);
        fila.append(info, acciones);
        lista.append(fila);
      }
      contenedor.hidden = false;
    }
  } catch {
    contenedor.hidden = true;
  }

  const claveActiva = claveContratoActivo();
  if (claveActiva) {
    await cargarColaboradoresContrato(claveActiva);
  }
}

async function resolverSolicitud(solicitudId, estadoDestino, alResolver, analisisId = "") {
  try {
    await pedirConVersion(`/api/solicitudes-acceso/${encodeURIComponent(solicitudId)}/resolver`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ estado: estadoDestino }),
    });
    if (elemento("aviso-contratos")) {
      mostrarAviso(
        "aviso-contratos",
        estadoDestino === "aprobada"
          ? "Solicitud aprobada: el usuario ya tiene acceso al contrato compartido."
          : "Solicitud rechazada."
      );
    }
    await cargarSolicitudesAcceso(alResolver);
    if (estadoDestino === "aprobada" && analisisId && analisisId === claveContratoActivo()) {
      await cargarColaboradoresContrato(analisisId);
    }
    if (typeof alResolver === "function") alResolver();
  } catch (error) {
    if (elemento("aviso-contratos")) {
      mostrarAviso("aviso-contratos", error.message, true);
    }
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", conectarEventosColaboradores);
} else {
  conectarEventosColaboradores();
}
