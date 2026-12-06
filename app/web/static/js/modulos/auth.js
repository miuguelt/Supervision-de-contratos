/* Módulo auth.js — Acceso local/Google, política de datos y gestión de usuarios. */

import { cargarHistorico } from "./dashboard.js";
import { elemento, estado, mostrarAviso, pedir, soloFecha, texto } from "./estado.js";
import { abrirModalApp, cerrarModalApp } from "./navegacion.js";

const estadoAuth = {
  authObligatoria: false,
  googleHabilitado: false,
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

export function abrirModalAcceso(modo = "ingresar", { bloqueante = false } = {}) {
  estadoAuth.bloqueado = bloqueante;
  const btnCerrar = elemento("cerrar-modal-acceso");
  if (btnCerrar) btnCerrar.hidden = bloqueante;
  const btnGoogle = elemento("boton-google-ingresar");
  if (btnGoogle) btnGoogle.hidden = !estadoAuth.googleHabilitado;
  const ver = elemento("registro-version-politica");
  if (ver) texto(ver, estadoAuth.versionPolitica);
  activarTabAcceso(modo);
  abrirModalApp("modal-acceso");
}

function pintarBarraUsuario() {
  const btnAbrir = elemento("boton-abrir-acceso");
  const barra = elemento("usuario-barra");
  const nombre = elemento("usuario-barra-nombre");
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
  if (nombre) texto(nombre, estadoAuth.usuario.nombre || estadoAuth.usuario.correo);
  if (rol) texto(rol, estadoAuth.usuario.rol === "coordinacion" ? "Coordinación" : "Supervisor");
  if (btnUsuarios) btnUsuarios.hidden = estadoAuth.usuario.rol !== "coordinacion";
}

function aplicarEstadoAuth(datos) {
  estadoAuth.authObligatoria = Boolean(datos.auth_obligatoria);
  estadoAuth.googleHabilitado = Boolean(datos.google_habilitado);
  estadoAuth.versionPolitica = datos.version_politica || "2026-12";
  estadoAuth.usuario = datos.usuario || null;
  estado.usuario = estadoAuth.usuario;
  pintarBarraUsuario();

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
    return aplicarEstadoAuth(datos);
  } catch (_err) {
    return true;
  }
}

async function enviarIngreso(evento) {
  evento.preventDefault();
  const correo = (elemento("ingreso-correo")?.value || "").trim();
  const clave = elemento("ingreso-clave")?.value || "";
  mostrarMensaje("aviso-ingreso", "");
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
  }
}

async function enviarRegistro(evento) {
  evento.preventDefault();
  const nombre = (elemento("registro-nombre")?.value || "").trim();
  const correo = (elemento("registro-correo")?.value || "").trim();
  const clave = elemento("registro-clave")?.value || "";
  const confirmar = elemento("registro-clave-confirmar")?.value || "";
  const acepta = Boolean(elemento("registro-acepta-politica")?.checked);
  mostrarMensaje("aviso-registro", "");

  if (clave !== confirmar) {
    mostrarMensaje("aviso-registro", "Las contraseñas no coinciden.", true);
    return;
  }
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
  window.addEventListener("supervision:requiere-auth", () => {
    abrirModalAcceso("ingresar", { bloqueante: estadoAuth.authObligatoria });
  });
}
