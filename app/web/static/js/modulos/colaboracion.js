/* Módulo colaboracion.js — preflight SHA-256 en navegador y bandeja de solicitudes de acceso. */

import { elemento, mostrarAviso, pedir } from "./estado.js";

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
  const contenedor = elemento("bandeja-solicitudes-acceso");
  const lista = elemento("lista-solicitudes-acceso");
  if (!contenedor || !lista) return;
  try {
    const datos = await pedir("/api/solicitudes-acceso");
    const solicitudes = datos.solicitudes || [];
    lista.replaceChildren();
    if (!solicitudes.length) {
      contenedor.hidden = true;
      return;
    }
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
        resolverSolicitud(s.identificador, "aprobada", alResolver)
      );

      const btnRechazar = document.createElement("button");
      btnRechazar.type = "button";
      btnRechazar.className = "boton boton--compacto boton--peligro";
      btnRechazar.textContent = "Rechazar";
      btnRechazar.addEventListener("click", () =>
        resolverSolicitud(s.identificador, "rechazada", alResolver)
      );

      acciones.append(btnAprobar, btnRechazar);
      fila.append(info, acciones);
      lista.append(fila);
    }
    contenedor.hidden = false;
  } catch {
    contenedor.hidden = true;
  }
}

async function resolverSolicitud(solicitudId, estadoDestino, alResolver) {
  try {
    await pedir(`/api/solicitudes-acceso/${encodeURIComponent(solicitudId)}/resolver`, {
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
    if (typeof alResolver === "function") alResolver();
  } catch (error) {
    if (elemento("aviso-contratos")) {
      mostrarAviso("aviso-contratos", error.message, true);
    }
  }
}
