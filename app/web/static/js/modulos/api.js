/* Módulo api.js — extraído de aplicacion.js sin dependencias externas. */

import { RESULTADO_CONSULTA } from "./analizar.js";
import { cargarHistorico } from "./dashboard.js";
import { ROTULOS_GENERALES, conProgreso, elemento, estado, fechaYHora, mostrarAviso, pedir, plural, soloFecha, texto } from "./estado.js";

export const MENSAJE_CONFLICTO_VERSION =
  "Otro usuario actualizó este contrato antes de guardar tus cambios. Recarga el contrato para continuar con la versión más reciente.";

export function sincronizarVersionContrato(datos) {
  if (datos && typeof datos === "object" && datos.version !== undefined && datos.version !== null) {
    const version = Number(datos.version);
    if (Number.isInteger(version) && version > 0) {
      estado.versionContrato = version;
    }
  }
  return estado.versionContrato;
}

export function conVersionEsperada(cuerpo = {}) {
  const version = Number(estado.versionContrato);
  if (Number.isInteger(version) && version > 0) {
    return { ...cuerpo, version_esperada: version };
  }
  return { ...cuerpo };
}

export function esConflictoVersion(status, detalle = "") {
  if (Number(status) !== 409) return false;
  const textoDetalle = String(detalle || "").toLowerCase();
  if (
    textoDetalle.includes("supera lo contratado") ||
    textoDetalle.includes("ya está cerrada") ||
    textoDetalle.includes("ya fue resuelta") ||
    textoDetalle.includes("en curso")
  ) {
    return false;
  }
  return (
    textoDetalle.includes("versión") ||
    textoDetalle.includes("version") ||
    textoDetalle.includes("modific") ||
    textoDetalle.includes("actualiz") ||
    textoDetalle.includes("otro usuario") ||
    textoDetalle.includes("recarg") ||
    textoDetalle.trim() === ""
  );
}

export function mensajeErrorHttp(status, detalle = "") {
  const limpio = String(detalle || "").trim();
  if (esConflictoVersion(status, limpio)) {
    if (limpio && limpio.toLowerCase().includes("recarg")) {
      return limpio;
    }
    return MENSAJE_CONFLICTO_VERSION;
  }
  return limpio || `Error ${status}`;
}

export async function pedirConVersion(url, opciones = {}) {
  const respuesta = await fetch(url, opciones);
  if (!respuesta.ok) {
    if (respuesta.status === 401 && !url.startsWith("/api/auth/")) {
      window.dispatchEvent(new CustomEvent("supervision:requiere-auth"));
    }
    let detalle = "";
    try {
      const cuerpo = await respuesta.json();
      detalle = cuerpo && cuerpo.detail ? String(cuerpo.detail) : "";
    } catch (_) {
      /* la respuesta no trae JSON */
    }
    const error = new Error(mensajeErrorHttp(respuesta.status, detalle));
    error.status = respuesta.status;
    error.esConflictoVersion = esConflictoVersion(respuesta.status, detalle);
    throw error;
  }
  const datos = await respuesta.json();
  sincronizarVersionContrato(datos);
  return datos;
}

export async function cargarSalud() {
  try {
    const salud = await pedir("/salud");
    texto(elemento("estado-reglas"), `${salud.reglas} activas`);
    const etiquetaPersistencia =
      salud.persistencia === "sqlite"
        ? "SQLite local"
        : salud.persistencia === "postgresql"
          ? "PostgreSQL 5434"
          : "Solo en memoria";
    texto(elemento("estado-persistencia"), etiquetaPersistencia);
    texto(
      elemento("estado-asistente"),
      salud.asistente.disponible ? salud.asistente.proveedor : "Solo reglas"
    );
    const visorIa = salud.vision_polizas;
    texto(
      elemento("estado-lector-polizas"),
      visorIa && visorIa.disponible
        ? `Local + ${visorIa.proveedor}`
        : "Local sin IA"
    );
    texto(elemento("estado-plantilla"), salud.plantilla ? "Lista" : "No encontrada");
    if (salud.respaldos) {
      pintarEstadoRespaldo(salud.respaldos);
    }
    pintarFuentesExternas(salud.fuentes_externas);
  } catch (error) {
    texto(elemento("estado-reglas"), "Sin conexión");
  }
}

function pintarFuentesExternas(info) {
  const resumen = elemento("estado-fuentes");
  const cuerpo = elemento("cuerpo-tabla-fuentes");
  if (!resumen || !cuerpo) return;

  if (!info || !info.habilitado) {
    texto(resumen, "Deshabilitadas");
    cuerpo.innerHTML = "";
    const fila = document.createElement("tr");
    const celda = document.createElement("td");
    celda.colSpan = 4;
    celda.textContent =
      "Las consultas a datos abiertos están deshabilitadas en la configuración.";
    fila.append(celda);
    cuerpo.append(fila);
    return;
  }

  const conjuntos = info.conjuntos || [];
  const consultados = conjuntos.filter((c) => c.estado !== "no_consultado");
  const conProblema = conjuntos.filter(
    (c) => c.estado === "sin_respuesta" || c.estado === "rezagado"
  );
  if (!consultados.length) {
    texto(resumen, "Sin consultar");
  } else if (conProblema.length) {
    texto(resumen, `${conProblema.length} con novedad`);
  } else {
    texto(resumen, `${consultados.length} al día`);
  }

  cuerpo.innerHTML = "";
  for (const conjunto of conjuntos) {
    const fila = document.createElement("tr");
    for (const valor of [
      conjunto.nombre,
      conjunto.dataset,
      RESULTADO_CONSULTA[conjunto.estado] || conjunto.estado,
      frescuraDeConjuntoDeSalud(conjunto),
    ]) {
      const celda = document.createElement("td");
      celda.textContent = valor;
      fila.append(celda);
    }
    cuerpo.append(fila);
  }
}

function frescuraDeConjuntoDeSalud(conjunto) {
  if (!conjunto.corte) return "Sin fecha de corte conocida";
  const corte = soloFecha(conjunto.corte);
  const dias = conjunto.rezago_dias;
  return dias > 0
    ? `Actualizado el ${corte} (${plural(dias, "día")} de rezago)`
    : `Actualizado el ${corte}`;
}

export async function comprobarFuentes() {
  const boton = elemento("boton-comprobar-fuentes");
  if (!boton) return;
  boton.disabled = true;
  try {
    const info = await pedir("/api/fuentes/comprobar", { method: "POST" });
    pintarFuentesExternas({ ...info, habilitado: true });
    mostrarAviso(
      "aviso-comprobar-fuentes",
      `Conjuntos sondeados el ${fechaYHora(info.momento)}.`,
      false
    );
  } catch (error) {
    mostrarAviso("aviso-comprobar-fuentes", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

function pintarEstadoRespaldo(info) {
  const nodo = elemento("resumen-respaldo");
  if (!nodo || !info) return;
  const fallo =
    (info.ultimo_error
      ? ` El último intento falló el ${fechaYHora(info.ultimo_error_utc)}: ${info.ultimo_error}`
      : "") +
    (info.excede_limite_restauracion
      ? " La copia supera el tamaño que la aplicación puede restaurar: pide ampliar SUPERVISION_MAX_BYTES_RESPALDO."
      : "");
  if (!info.disponible) {
    nodo.textContent =
      "Aún no hay archivos respaldados. Cada carga o análisis genera copia automática con SHA-256." + fallo;
    return;
  }
  const fecha = (info.fecha_utc || "").slice(0, 16).replace("T", " ");
  const totalInst = (info.instantaneas || []).length;
  nodo.textContent =
    `Última copia: ${fecha} UTC · ${info.total_contratos} contratos · ` +
    `${info.total_archivos} archivos verificados · ${totalInst} instantáneas (.zip).` + fallo;
}

export async function cargarCatalogo() {
  try {
    estado.catalogo = await pedir("/api/catalogo");
  } catch (error) {
    estado.catalogo = { tipos_documento: [] };
  }
}

export async function crearRespaldoAhora() {
  const boton = elemento("boton-crear-respaldo");
  if (boton) boton.disabled = true;
  try {
    const estadoResp = await pedir("/api/respaldos/crear", { method: "POST" });
    pintarEstadoRespaldo(estadoResp);
    mostrarAviso(
      "aviso-contratos",
      `Instantánea creada con ${estadoResp.total_archivos} archivos verificados.`
    );
  } catch (error) {
    mostrarAviso("aviso-contratos", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

export function descargarRespaldoProyecto() {
  window.location.assign("/api/respaldos/exportar");
}

export async function restaurarDesdeRespaldo(evento) {
  const entrada = evento.target;
  if (!entrada.files || !entrada.files.length) return;
  const cuerpo = new FormData();
  cuerpo.append("archivo", entrada.files[0]);
  try {
    const resultado = await conProgreso(
      "aviso-contratos",
      "Verificando huellas SHA-256 y restaurando copia de seguridad",
      () =>
        pedir("/api/respaldos/restaurar", {
          method: "POST",
          body: cuerpo,
        })
    );
    await cargarHistorico();
    await cargarSalud();
    if (resultado.tipo === "proyecto") {
      mostrarAviso(
        "aviso-contratos",
        `Proyecto restaurado: ${resultado.contratos_restaurados} contratos y ${resultado.archivos_restaurados} archivos.`
      );
    } else {
      mostrarAviso(
        "aviso-contratos",
        `Contrato restaurado en la carpeta ${resultado.carpeta} (${resultado.archivos_restaurados} archivos).`
      );
    }
  } catch (error) {
    mostrarAviso("aviso-contratos", error.message, true);
  } finally {
    entrada.value = "";
  }
}

export async function cargarFuentes() {
  try {
    const datos = await pedir("/api/fuentes");
    estado.fuentes = datos.fuentes || [];
  } catch (error) {
    estado.fuentes = [];
  }
  pintarFuentes();
}

export function pintarFuentes() {
  const cuerpo = elemento("fuentes-cuerpo");
  cuerpo.innerHTML = "";
  const presentes = new Map();
  if (estado.cobertura) {
    for (const fila of estado.cobertura.fuentes) presentes.set(fila.tipo, fila.presente);
  }
  let etapaAnterior = "";
  for (const fuente of estado.fuentes) {
    if (fuente.etapa !== etapaAnterior) {
      const separador = cuerpo.insertRow();
      separador.className = "fila-etapa";
      const celda = separador.insertCell();
      celda.colSpan = 5;
      celda.textContent = fuente.etapa_legible;
      etapaAnterior = fuente.etapa;
    }
    const fila = cuerpo.insertRow();
    const nombre = fila.insertCell();
    nombre.textContent = fuente.nombre;
    if (!fuente.obligatorio) {
      const nota = document.createElement("span");
      nota.className = "nota-fuente";
      nota.textContent = " (sirve al análisis, no al formato)";
      nombre.append(nota);
    }
    fila.insertCell().textContent = fuente.expide;
    fila.insertCell().textContent = fuente.donde;
    fila.insertCell().textContent = fuente.campos.length
      ? fuente.campos.map(rotuloLegible).join("; ")
      : "Análisis de precios y legalidad";
    const celdaEstado = fila.insertCell();
    if (!estado.cobertura) {
      celdaEstado.textContent = "—";
    } else if (presentes.get(fuente.tipo)) {
      celdaEstado.textContent = "Cargado";
      celdaEstado.className = "estado-fuente estado-fuente--presente";
    } else {
      celdaEstado.textContent = "Falta";
      celdaEstado.className = "estado-fuente estado-fuente--falta";
    }
  }
}

const ROTULO_FORMATO = {
  contratante: "CONTRATANTE",
  numero_contrato: "CONTRATO NRO.",
  fecha_suscripcion: "FECHA DE SUSCRIPCIÓN",
  objeto: "OBJETO",
  contratista: "CONTRATISTA",
  documento_contratista: "CC O NIT",
  lugar_ejecucion: "LUGAR DE EJECUCIÓN",
  fecha_inicio: "FECHA DE INICIO",
  plazo_inicial: "PLAZO INICIAL DEL CONTRATO",
  valor_inicial: "VALOR INICIAL DEL CONTRATO",
  prorroga: "PRÓRROGA NRO.",
  fecha_terminacion: "FECHA DE TERMINACIÓN",
  adicion: "ADICIÓN NRO.",
  valor_actual: "VALOR ACTUAL DEL CONTRATO",
  forma_pago: "FORMA DE PAGO",
  numero_informe: "INFORME DE SUPERVISIÓN NRO.",
  periodo_informe: "PERIODO DEL INFORME",
};

export function rotuloLegible(rotulo) {
  for (const [clave, texto] of ROTULOS_GENERALES) {
    if (ROTULO_FORMATO[clave] === rotulo) return texto;
  }
  return rotulo;
}

export function fuenteDeCampo(clave) {
  const rotulo = ROTULO_FORMATO[clave];
  if (!rotulo) return null;
  const porCampo = estado.cobertura && estado.cobertura.fuente_por_campo;
  if (porCampo && porCampo[rotulo]) return porCampo[rotulo];
  const candidatas = estado.fuentes.filter((f) => f.campos.includes(rotulo));
  return candidatas.length ? candidatas[candidatas.length - 1] : null;
}

export function pintarFaltantes(contenedor, cobertura) {
  contenedor.innerHTML = "";
  const faltan = (cobertura && cobertura.faltantes) || [];
  if (!faltan.length) {
    contenedor.hidden = true;
    return;
  }
  const titulo = document.createElement("h4");
  titulo.textContent = "Para completar el informe falta:";
  contenedor.append(titulo);
  const lista = document.createElement("ol");
  for (const fuente of faltan) {
    const item = document.createElement("li");
    const nombre = document.createElement("strong");
    nombre.textContent = fuente.nombre;
    const completa = document.createElement("p");
    completa.className = "prosa";
    completa.textContent = "Completa: " + fuente.campos_pendientes.map(rotuloLegible).join("; ") + ".";
    const donde = document.createElement("p");
    donde.className = "prosa";
    donde.textContent = "Dónde conseguirlo: " + fuente.donde + " Lo expide: " + fuente.expide + ".";
    item.append(nombre, completa, donde);
    lista.append(item);
  }
  contenedor.append(lista);
  contenedor.hidden = false;
}
