/* Módulo auth.js — Acceso local/Google, política de datos y gestión de usuarios. */

import { cargarHistorico } from "./dashboard.js";
import { elemento, estado, mostrarAviso, pedir, soloFecha, texto } from "./estado.js";
import { abrirModalApp, cerrarModalApp } from "./navegacion.js";

const estadoAuth = {
  authObligatoria: false,
  googleHabilitado: false,
  devAuthHabilitado: false,
  perfilesDev: [],
  versionPolitica: "2026-12",
  usuario: null,
  bloqueado: false,
};

function mostrarMensaje(id, mensaje, esError = false) {
  const nodo = elemento(id);
  if (!nodo) return;
  nodo.hidden = !mensaje;
  mostrarAviso(id, mensaje, esError);
}

export function activarTabAcceso(modo) {
  const esRegistro = modo === "registro";
  const tabIng = elemento("tab-acceso-ingresar");
  const tabReg = elemento("tab-acceso-registro");
  const panelIng = elemento("panel-acceso-ingresar");
  const panelReg = elemento("panel-acceso-registro");
  if (tabIng && tabReg && panelIng && panelReg) {
    panelIng.hidden = esRegistro;
    panelReg.hidden = !esRegistro;
    tabIng.classList.toggle("modal-app__tab--activa", !esRegistro);
    tabReg.classList.toggle("modal-app__tab--activa", esRegistro);
    tabIng.setAttribute("aria-selected", String(!esRegistro));
    tabReg.setAttribute("aria-selected", String(esRegistro));
  }
}

const MENSAJES_ERROR_OAUTH = {
  google_cancelado: "Cancelaste el acceso con Google. Puedes intentarlo de nuevo o usar correo y contraseña.",
  cuenta_conflicto: "Este correo ya está vinculado a otra cuenta de Google. Usa la cuenta original o contacta a Coordinación.",
  google_error: "No fue posible iniciar sesión con Google. Inténtalo de nuevo o usa correo y contraseña.",
};

function procesarErrorOAuthUrl() {
  const params = new URLSearchParams(window.location.search);
  const codigo = params.get("auth_error");
  if (!codigo) return;
  params.delete("auth_error");
  const consulta = params.toString();
  const urlLimpia = `${window.location.pathname}${consulta ? `?${consulta}` : ""}${window.location.hash}`;
  window.history.replaceState({}, "", urlLimpia);
  const mensaje = MENSAJES_ERROR_OAUTH[codigo] || MENSAJES_ERROR_OAUTH.google_error;
  abrirModalAcceso("ingresar", { bloqueante: estadoAuth.authObligatoria && !estadoAuth.usuario });
  mostrarMensaje("aviso-auth-google", mensaje, true);
}

export function abrirModalAcceso(modo = "ingresar", { bloqueante = false } = {}) {
  estadoAuth.bloqueado = bloqueante;
  const btnCerrar = elemento("cerrar-modal-acceso");
  if (btnCerrar) btnCerrar.hidden = bloqueante;
  const bloqueGoogle = elemento("bloque-google-acceso");
  if (bloqueGoogle) bloqueGoogle.hidden = !estadoAuth.googleHabilitado;
  const btnGoogle = elemento("boton-google-ingresar");
  if (btnGoogle) btnGoogle.hidden = !estadoAuth.googleHabilitado;
  const divisor = elemento("divisor-auth-google");
  if (divisor) divisor.hidden = !estadoAuth.googleHabilitado;
  mostrarMensaje("aviso-auth-google", "");
  mostrarMensaje("aviso-dev-auth", "");
  pintarControlesDev();
  const ver = elemento("registro-version-politica");
  if (ver) texto(ver, estadoAuth.versionPolitica);
  activarTabAcceso(modo);
  abrirModalApp("modal-acceso");
  const destinoFoco = elemento(modo === "registro" ? "registro-nombre" : "ingreso-correo");
  if (destinoFoco && typeof window.requestAnimationFrame === "function") {
    window.requestAnimationFrame(() => destinoFoco.focus({ preventScroll: true }));
  }
}

function pintarBarraUsuario() {
  const btnAbrir = elemento("boton-abrir-acceso");
  const barra = elemento("usuario-barra");
  const nombre = elemento("usuario-barra-nombre");
  const nombreCorto = elemento("usuario-barra-nombre-corto");
  const avatar = elemento("usuario-barra-avatar");
  const rol = elemento("usuario-barra-rol");
  const btnUsuarios = elemento("boton-gestionar-usuarios");
  if (!btnAbrir || !barra) return;

  if (!estadoAuth.usuario) {
    btnAbrir.hidden = false;
    barra.hidden = true;
    if (btnUsuarios) btnUsuarios.hidden = true;
    return;
  }

  btnAbrir.hidden = true;
  barra.hidden = false;
  const etiqueta = estadoAuth.usuario.nombre || estadoAuth.usuario.correo || "Cuenta";
  if (nombre) texto(nombre, etiqueta);
  if (nombreCorto) texto(nombreCorto, etiqueta.split("@")[0].slice(0, 18));
  if (avatar) texto(avatar, (etiqueta.trim()[0] || "U").toUpperCase());
  if (rol) texto(rol, estadoAuth.usuario.rol === "coordinacion" ? "Coordinación" : "Supervisor");
  if (btnUsuarios) btnUsuarios.hidden = estadoAuth.usuario.rol !== "coordinacion";
}

function pintarControlesDev() {
  const barraDev = elemento("dev-auth-barra");
  const selectorDev = elemento("selector-perfil-dev");
  const bloqueModal = elemento("bloque-dev-acceso");
  const contBotones = elemento("botones-perfil-dev");
  const activo = Boolean(estadoAuth.devAuthHabilitado && estadoAuth.perfilesDev.length);

  if (barraDev) barraDev.hidden = !activo;
  if (bloqueModal) bloqueModal.hidden = !activo;
  if (!activo) return;

  const correoActual = (estadoAuth.usuario?.correo || "").toLowerCase();
  if (selectorDev) {
    selectorDev.innerHTML = "";
    const opcionVacia = document.createElement("option");
    opcionVacia.value = "";
    opcionVacia.textContent = "Cambiar perfil…";
    selectorDev.append(opcionVacia);
    for (const perfil of estadoAuth.perfilesDev) {
      const opcion = document.createElement("option");
      opcion.value = perfil.clave;
      opcion.textContent = perfil.etiqueta;
      const correoEsperado =
        perfil.clave === "coordinacion"
          ? "dev.coordinacion@local.test"
          : `dev.${perfil.clave.replace("_", ".")}@local.test`;
      if (correoActual && correoActual === correoEsperado) {
        opcion.selected = true;
      }
      selectorDev.append(opcion);
    }
  }

  if (contBotones) {
    contBotones.innerHTML = "";
    for (const perfil of estadoAuth.perfilesDev) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "boton boton--compacto";
      btn.textContent = perfil.etiqueta;
      btn.dataset.perfilDev = perfil.clave;
      btn.addEventListener("click", () => ingresarPerfilDev(perfil.clave));
      contBotones.append(btn);
    }
  }
}

async function ingresarPerfilDev(clave) {
  if (!clave) return;
  mostrarMensaje("aviso-dev-auth", "");
  try {
    const datos = await pedir("/api/auth/dev/ingresar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ perfil: clave }),
    });
    aplicarEstadoAuth({
      ...estadoAuth,
      auth_obligatoria: estadoAuth.authObligatoria,
      google_habilitado: estadoAuth.googleHabilitado,
      dev_auth_habilitado: estadoAuth.devAuthHabilitado,
      perfiles_dev: estadoAuth.perfilesDev,
      version_politica: estadoAuth.versionPolitica,
      usuario: datos.usuario,
    });
    await cargarHistorico();
  } catch (error) {
    mostrarMensaje("aviso-dev-auth", error.message, true);
  }
}

function aplicarEstadoAuth(datos) {
  estadoAuth.authObligatoria = Boolean(datos.auth_obligatoria);
  estadoAuth.googleHabilitado = Boolean(datos.google_habilitado);
  estadoAuth.devAuthHabilitado = Boolean(datos.dev_auth_habilitado);
  estadoAuth.perfilesDev = Array.isArray(datos.perfiles_dev) ? datos.perfiles_dev : [];
  estadoAuth.versionPolitica = datos.version_politica || "2026-12";
  estadoAuth.usuario = datos.usuario || null;
  estado.usuario = estadoAuth.usuario;
  pintarBarraUsuario();
  pintarControlesDev();

  if (estadoAuth.authObligatoria && !estadoAuth.usuario) {
    cerrarModalApp("modal-politica-datos");
    abrirModalAcceso("ingresar", { bloqueante: true });
    return false;
  }

  cerrarModalApp("modal-acceso");
  if (estadoAuth.usuario && !estadoAuth.usuario.acepto_datos) {
    const ver = elemento("politica-version-texto");
    if (ver) texto(ver, estadoAuth.versionPolitica);
    abrirModalApp("modal-politica-datos");
    return false;
  }
  cerrarModalApp("modal-politica-datos");
  return true;
}

export async function cargarEstadoAuth() {
  try {
    const datos = await pedir("/api/auth/estado");
    const ok = aplicarEstadoAuth(datos);
    procesarErrorOAuthUrl();
    return ok;
  } catch (_err) {
    return true;
  }
}

async function enviarIngreso(evento) {
  evento.preventDefault();
  const correo = (elemento("ingreso-correo")?.value || "").trim();
  const clave = elemento("ingreso-clave")?.value || "";
  const boton = elemento("boton-enviar-ingreso");
  mostrarMensaje("aviso-ingreso", "");
  if (boton) boton.disabled = true;
  try {
    const datos = await pedir("/api/auth/ingresar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ correo, clave }),
    });
    aplicarEstadoAuth({ ...estadoAuth, auth_obligatoria: estadoAuth.authObligatoria, google_habilitado: estadoAuth.googleHabilitado, version_politica: estadoAuth.versionPolitica, usuario: datos.usuario });
    await cargarHistorico();
  } catch (error) {
    mostrarMensaje("aviso-ingreso", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

async function enviarRegistro(evento) {
  evento.preventDefault();
  const nombre = (elemento("registro-nombre")?.value || "").trim();
  const correo = (elemento("registro-correo")?.value || "").trim();
  const clave = elemento("registro-clave")?.value || "";
  const confirmar = elemento("registro-clave-confirmar")?.value || "";
  const acepta = Boolean(elemento("registro-acepta-politica")?.checked);
  const boton = elemento("boton-enviar-registro");
  mostrarMensaje("aviso-registro", "");

  if (clave !== confirmar) {
    mostrarMensaje("aviso-registro", "Las contraseñas no coinciden.", true);
    return;
  }
  if (boton) boton.disabled = true;
  try {
    const datos = await pedir("/api/auth/registro", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre, correo, clave, acepta_politica: acepta }),
    });
    aplicarEstadoAuth({ ...estadoAuth, auth_obligatoria: estadoAuth.authObligatoria, google_habilitado: estadoAuth.googleHabilitado, version_politica: estadoAuth.versionPolitica, usuario: datos.usuario });
    await cargarHistorico();
  } catch (error) {
    mostrarMensaje("aviso-registro", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

async function aceptarPolitica() {
  mostrarMensaje("aviso-politica-datos", "");
  try {
    const datos = await pedir("/api/auth/aceptar-politica", { method: "POST" });
    aplicarEstadoAuth({ ...estadoAuth, auth_obligatoria: estadoAuth.authObligatoria, google_habilitado: estadoAuth.googleHabilitado, version_politica: estadoAuth.versionPolitica, usuario: datos.usuario });
    await cargarHistorico();
  } catch (error) {
    mostrarMensaje("aviso-politica-datos", error.message, true);
  }
}

async function cerrarSesion() {
  await pedir("/api/auth/cerrar", { method: "POST" }).catch(() => null);
  estado.contratos = [];
  aplicarEstadoAuth({
    auth_obligatoria: estadoAuth.authObligatoria,
    google_habilitado: estadoAuth.googleHabilitado,
    version_politica: estadoAuth.versionPolitica,
    usuario: null,
  });
  await cargarHistorico().catch(() => null);
}

async function cargarTablaUsuarios() {
  const cuerpo = elemento("cuerpo-tabla-usuarios");
  if (!cuerpo) return;
  try {
    const datos = await pedir("/api/usuarios");
    const lista = datos.usuarios || [];
    cuerpo.innerHTML = "";
    if (!lista.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 5;
      td.textContent = "No hay usuarios registrados.";
      tr.append(td);
      cuerpo.append(tr);
      return;
    }
    for (const u of lista) {
      const tr = document.createElement("tr");
      const tdNombre = document.createElement("td");
      tdNombre.textContent = u.nombre || "—";
      const tdCorreo = document.createElement("td");
      tdCorreo.textContent = u.correo;
      const tdOrigen = document.createElement("td");
      tdOrigen.textContent = u.origen === "local" ? "Local" : "Google";
      const tdRol = document.createElement("td");
      const sel = document.createElement("select");
      sel.setAttribute("aria-label", `Rol de ${u.correo}`);
      for (const opVal of ["supervisor", "coordinacion"]) {
        const op = document.createElement("option");
        op.value = opVal;
        op.textContent = opVal === "coordinacion" ? "Coordinación" : "Supervisor";
        op.selected = u.rol === opVal;
        sel.append(op);
      }
      sel.addEventListener("change", async () => {
        try {
          await pedir(`/api/usuarios/${u.identificador}/rol`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ rol: sel.value }),
          });
          mostrarMensaje("aviso-usuario-coord", `Rol actualizado para ${u.correo}.`, false);
        } catch (err) {
          mostrarMensaje("aviso-usuario-coord", err.message, true);
          cargarTablaUsuarios();
        }
      });
      tdRol.append(sel);
      const tdPolitica = document.createElement("td");
      tdPolitica.textContent = u.acepto_datos ? soloFecha(u.acepto_datos_en) || "Aceptada" : "Pendiente";
      tr.append(tdNombre, tdCorreo, tdOrigen, tdRol, tdPolitica);
      cuerpo.append(tr);
    }
  } catch (error) {
    mostrarMensaje("aviso-usuario-coord", error.message, true);
  }
}

async function crearUsuarioCoord(evento) {
  evento.preventDefault();
  mostrarMensaje("aviso-usuario-coord", "");
  const nombre = (elemento("coord-usuario-nombre")?.value || "").trim();
  const correo = (elemento("coord-usuario-correo")?.value || "").trim();
  const clave = elemento("coord-usuario-clave")?.value || "";
  const rol = elemento("coord-usuario-rol")?.value || "supervisor";
  try {
    await pedir("/api/usuarios", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre, correo, clave, rol }),
    });
    elemento("formulario-usuario-coord")?.reset();
    mostrarMensaje("aviso-usuario-coord", "Usuario creado correctamente.", false);
    await cargarTablaUsuarios();
  } catch (error) {
    mostrarMensaje("aviso-usuario-coord", error.message, true);
  }
}

export function conectarEventosAuth() {
  elemento("boton-abrir-acceso")?.addEventListener("click", () => abrirModalAcceso("ingresar"));
  elemento("cerrar-modal-acceso")?.addEventListener("click", () => {
    if (!estadoAuth.bloqueado) cerrarModalApp("modal-acceso");
  });
  elemento("modal-acceso")?.addEventListener("cancel", (e) => {
    if (estadoAuth.bloqueado) e.preventDefault();
  });
  elemento("modal-politica-datos")?.addEventListener("cancel", (e) => e.preventDefault());
  elemento("tab-acceso-ingresar")?.addEventListener("click", () => activarTabAcceso("ingresar"));
  elemento("tab-acceso-registro")?.addEventListener("click", () => activarTabAcceso("registro"));
  elemento("formulario-ingreso")?.addEventListener("submit", enviarIngreso);
  elemento("formulario-registro")?.addEventListener("submit", enviarRegistro);
  elemento("boton-aceptar-politica")?.addEventListener("click", aceptarPolitica);
  elemento("boton-salir-politica")?.addEventListener("click", cerrarSesion);
  elemento("boton-cerrar-sesion")?.addEventListener("click", cerrarSesion);
  elemento("boton-gestionar-usuarios")?.addEventListener("click", async () => {
    mostrarMensaje("aviso-usuario-coord", "");
    abrirModalApp("modal-usuarios");
    await cargarTablaUsuarios();
  });
  elemento("cerrar-modal-usuarios")?.addEventListener("click", () => cerrarModalApp("modal-usuarios"));
  elemento("formulario-usuario-coord")?.addEventListener("submit", crearUsuarioCoord);
  elemento("selector-perfil-dev")?.addEventListener("change", (e) => {
    const clave = e.target?.value || "";
    if (clave) ingresarPerfilDev(clave);
  });
  for (const botonClave of document.querySelectorAll("[data-alternar-clave]")) {
    botonClave.addEventListener("click", () => {
      const idCampo = botonClave.dataset.alternarClave;
      const campo = idCampo ? elemento(idCampo) : null;
      if (!campo) return;
      const mostrar = campo.type === "password";
      campo.type = mostrar ? "text" : "password";
      botonClave.setAttribute("aria-pressed", String(mostrar));
      botonClave.setAttribute("aria-label", mostrar ? "Ocultar contraseña" : "Mostrar contraseña");
    });
  }
  window.addEventListener("supervision:requiere-auth", () => {
    abrirModalAcceso("ingresar", { bloqueante: estadoAuth.authObligatoria });
  });
}
