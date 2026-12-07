/* Módulo cargar.js — extraído de aplicacion.js sin dependencias externas. */

import { aplicarResultado } from "./analizar.js";
import { cargarSalud, pintarFaltantes } from "./api.js";
import { actualizarResumenMenu, cargarHistorico } from "./dashboard.js";
import { agruparDocumentosPorEtapa, conProgreso, crearEnlaceDescarga, descargar, elemento, estado, etapaDeDocumento, mostrarAviso, pedir, recordarContratoActivo, texto, urlArchivoExpediente } from "./estado.js";
import { abrirVisor, asegurarDocumentoVisual } from "./visor.js";

function documentosFiltrados() {
  const textoFiltro = (estado.filtroDocumentos || "").trim().toLowerCase();
  const etapaFiltro = estado.filtroEtapaDocumentos || "";
  return (estado.documentos || []).filter((documento) => {
    if (etapaFiltro && etapaDeDocumento(documento.tipo).clave !== etapaFiltro) {
      return false;
    }
    if (!textoFiltro) return true;
    const texto = [
      documento.nombre || "",
      documento.codigo_formato || "",
      (documento.tipo || "").replace(/_/g, " "),
    ]
      .join(" ")
      .toLowerCase();
    return texto.includes(textoFiltro);
  });
}

function crearSelectorTipoDocumento(documento, tipos) {
  const selector = document.createElement("select");
  selector.setAttribute("aria-label", `Tipo de ${documento.nombre}`);
  if (estado.inventarioPendiente) {
    selector.disabled = true;
    selector.title = "Se habilita cuando termine la revisión de los documentos.";
  }
  for (const tipo of tipos) {
    const opcion = document.createElement("option");
    opcion.value = tipo;
    opcion.textContent = tipo.replace(/_/g, " ");
    if (tipo === documento.tipo) opcion.selected = true;
    selector.append(opcion);
  }
  selector.addEventListener("change", () => {
    documento.tipo = selector.value;
    if (estado.visor && estado.visor.cacheVistas) {
      estado.visor.cacheVistas.clear();
    }
    pintarDocumentos(estado.documentos);
  });
  return selector;
}

function crearAccionesDocumentoExpediente(documento) {
  const sinTexto = documento.paginas_sin_texto || [];
  const accionesDoc = document.createElement("div");
  accionesDoc.className = "contrato-acciones";
  const carpeta = estado.expediente || estado.carpeta;
  if (carpeta || documento.visualizable) {
    const botonVer = document.createElement("button");
    botonVer.type = "button";
    botonVer.className = "boton boton--compacto";
    botonVer.textContent =
      sinTexto.length && documento.visualizable ? "Ver imagen" : "Vista previa";
    botonVer.addEventListener("click", () => {
      estado.carpeta = carpeta;
      asegurarDocumentoVisual(documento);
      abrirVisor(documento.nombre, sinTexto[0] || 1);
    });
    accionesDoc.append(botonVer);
  }
  if (carpeta) {
    accionesDoc.append(
      crearEnlaceDescarga(
        urlArchivoExpediente(carpeta, documento.nombre, { descargar: true }),
        documento.nombre
      )
    );
  }
  if (estado.expediente) {
    const botonQuitar = document.createElement("button");
    botonQuitar.type = "button";
    botonQuitar.className = "boton boton--compacto boton--peligro";
    botonQuitar.textContent = "Quitar";
    botonQuitar.addEventListener("click", () => quitarDocumentoExpediente(documento.nombre));
    accionesDoc.append(botonQuitar);
  }
  return accionesDoc;
}

export function pintarDocumentos(documentos) {
  estado.documentos = documentos;
  const contenedor = elemento("documentos");
  const tarjetasContenedor = elemento("documentos-tarjetas");
  const tablaContenedor = elemento("documentos-tabla-contenedor");
  const cuerpo = elemento("documentos-cuerpo");
  const botonVista = elemento("boton-vista-documentos");
  cuerpo.innerHTML = "";
  if (tarjetasContenedor) tarjetasContenedor.replaceChildren();
  const tipos = (estado.catalogo && estado.catalogo.tipos_documento) || [];
  const visibles = documentosFiltrados();
  const enTabla = Boolean(estado.vistaDocumentosTabla);

  if (tarjetasContenedor) tarjetasContenedor.hidden = enTabla;
  if (tablaContenedor) tablaContenedor.hidden = !enTabla;
  if (botonVista) {
    botonVista.setAttribute("aria-pressed", String(enTabla));
    botonVista.textContent = enTabla ? "Ver en tarjetas agrupadas" : "Ver en tabla compacta";
  }

  if (tarjetasContenedor) {
    if (!visibles.length && documentos.length) {
      const vacio = document.createElement("p");
      vacio.className = "ayuda";
      vacio.textContent = "Ningún documento coincide con el filtro aplicado.";
      tarjetasContenedor.append(vacio);
    } else {
      for (const grupo of agruparDocumentosPorEtapa(visibles)) {
        const tarjetaGrupo = document.createElement("section");
        tarjetaGrupo.className = "doc-etapa-tarjeta";
        tarjetaGrupo.dataset.etapa = grupo.clave;

        const cabeza = document.createElement("header");
        cabeza.className = "doc-etapa-tarjeta__cabeza";
        const tituloGrupo = document.createElement("div");
        const h = document.createElement("h3");
        h.textContent = grupo.titulo;
        const desc = document.createElement("p");
        desc.className = "ayuda";
        desc.textContent = grupo.descripcion;
        tituloGrupo.append(h, desc);
        const insignia = document.createElement("span");
        insignia.className = "tarjeta__insignia";
        insignia.textContent =
          grupo.documentos.length === 1
            ? "1 archivo"
            : `${grupo.documentos.length} archivos`;
        cabeza.append(tituloGrupo, insignia);
        tarjetaGrupo.append(cabeza);

        const grid = document.createElement("div");
        grid.className = "doc-tarjetas-grid";
        for (const documento of grupo.documentos) {
          const card = document.createElement("article");
          card.className = "doc-tarjeta";

          const nombreEl = document.createElement("p");
          nombreEl.className = "doc-tarjeta__nombre";
          nombreEl.textContent = documento.nombre;

          const meta = document.createElement("p");
          meta.className = "doc-tarjeta__meta";
          const partesMeta = [];
          partesMeta.push(
            documento.paginas ? `${documento.paginas} pág.` : "Sin págs."
          );
          if (documento.codigo_formato) partesMeta.push(documento.codigo_formato);
          meta.textContent = partesMeta.join(" · ");

          const campoTipo = document.createElement("label");
          campoTipo.className = "campo doc-tarjeta__tipo";
          const rotTipo = document.createElement("span");
          rotTipo.textContent = "Tipo documental";
          campoTipo.append(rotTipo, crearSelectorTipoDocumento(documento, tipos));

          card.append(nombreEl, meta, campoTipo);

          if (documento.error) {
            const aviso = document.createElement("p");
            aviso.className = "aviso aviso--error";
            aviso.textContent = documento.error;
            card.append(aviso);
          }

          const sinTexto = documento.paginas_sin_texto || [];
          if (sinTexto.length && documento.paginas > 0) {
            const marca = document.createElement("p");
            marca.className = "nota-fuente";
            marca.textContent = `Páginas en imagen (sin texto): ${sinTexto.join(", ")}`;
            card.append(marca);
          }

          const accionesDoc = crearAccionesDocumentoExpediente(documento);
          if (accionesDoc.childElementCount) {
            card.append(accionesDoc);
          }
          grid.append(card);
        }
        tarjetaGrupo.append(grid);
        tarjetasContenedor.append(tarjetaGrupo);
      }
    }
  }

  for (const documento of visibles) {
    const fila = cuerpo.insertRow();
    fila.insertCell().textContent = documento.nombre;
    fila.insertCell().textContent = documento.paginas || "—";
    fila.insertCell().textContent = documento.codigo_formato || "—";

    const celdaTipo = fila.insertCell();
    celdaTipo.append(crearSelectorTipoDocumento(documento, tipos));

    if (documento.error) {
      const aviso = document.createElement("p");
      aviso.className = "aviso aviso--error";
      aviso.textContent = documento.error;
      celdaTipo.append(aviso);
    }

    const sinTexto = documento.paginas_sin_texto || [];
    if (sinTexto.length && documento.paginas > 0) {
      const marca = document.createElement("p");
      marca.className = "nota-fuente";
      marca.textContent = `Páginas en imagen (sin texto): ${sinTexto.join(", ")}`;
      celdaTipo.append(marca);
    }

    const celdaVista = fila.insertCell();
    const accionesDoc = crearAccionesDocumentoExpediente(documento);
    if (accionesDoc.childElementCount) {
      celdaVista.append(accionesDoc);
    } else {
      celdaVista.textContent = "—";
    }
  }

  contenedor.hidden = documentos.length === 0;
  elemento("boton-analizar").disabled = documentos.length === 0;
  const botonCentro = elemento("boton-centro-verificacion");
  if (botonCentro) {
    botonCentro.disabled = documentos.length === 0 || !(estado.expediente || estado.carpeta);
  }
  const botonAgregar = elemento("boton-agregar-documentos");
  if (botonAgregar) {
    botonAgregar.disabled = !estado.expediente;
  }
  actualizarResumenMenu();
}

function mostrarAvisoCarga(mensaje, esError = false) {
  if (elemento("aviso-carga")) {
    mostrarAviso("aviso-carga", mensaje, esError);
  }
  if (elemento("aviso-analisis")) {
    mostrarAviso("aviso-analisis", mensaje, esError);
  }
}

function conProgresoCarga(mensaje, operacion) {
  const idVisible = elemento("aviso-carga") ? "aviso-carga" : "aviso-analisis";
  return conProgreso(idVisible, mensaje, operacion);
}

async function quitarDocumentoExpediente(nombre) {
  if (!estado.expediente) return;
  try {
    const datos = await pedir(
      `/api/expedientes/${encodeURIComponent(estado.expediente)}/archivos/${encodeURIComponent(nombre)}`,
      { method: "DELETE" }
    );
    pintarDocumentos(datos.documentos || []);
    mostrarAvisoCarga(`Se quitó «${nombre}» del expediente.`);
    cargarHistorico();
    cargarSalud();
  } catch (error) {
    mostrarAvisoCarga(error.message, true);
  }
}

export async function agregarDocumentos(evento) {
  const entrada = evento.target;
  if (!estado.expediente || !entrada.files || !entrada.files.length) return;
  const cuerpo = new FormData();
  for (const archivo of entrada.files) {
    cuerpo.append("archivos", archivo);
  }
  const boton = elemento("boton-agregar-documentos");
  boton.disabled = true;
  try {
    const datos = await conProgresoCarga(
      "Agregando y clasificando los documentos adicionales",
      () =>
        pedir(`/api/expedientes/${estado.expediente}/documentos`, {
          method: "POST",
          body: cuerpo,
        })
    );
    pintarDocumentos(datos.documentos);
    mostrarAvisoCarga(
      `Se agregaron documentos. Total en el expediente: ${datos.documentos.length}.`
    );
    cargarHistorico();
    cargarSalud();
  } catch (error) {
    mostrarAvisoCarga(error.message, true);
  } finally {
    entrada.value = "";
    boton.disabled = !estado.expediente;
  }
}

export async function cargarArchivos(evento) {
  evento.preventDefault();
  const entrada = elemento("archivos");
  if (!entrada || !entrada.files || !entrada.files.length) {
    mostrarAvisoCarga("Selecciona al menos un archivo.", true);
    return;
  }
  const cuerpo = new FormData();
  for (const archivo of entrada.files) {
    cuerpo.append("archivos", archivo);
  }
  const boton = elemento("boton-cargar");
  if (boton) boton.disabled = true;
  try {
    const datos = await conProgresoCarga(
      "Leyendo y clasificando los documentos; la primera vez puede tardar un minuto",
      () => pedir("/api/expedientes", { method: "POST", body: cuerpo })
    );
    estado.expediente = datos.expediente;
    estado.carpeta = datos.expediente;
    estado.borradorId = datos.analisis || "";
    estado.analisis = "";
    recordarContratoActivo(estado.borradorId);
    pintarDocumentos(datos.documentos);
    mostrarAvisoCarga(`${datos.documentos.length} documentos listos y respaldados.`);
    cargarHistorico();
    cargarSalud();
  } catch (error) {
    mostrarAvisoCarga(error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

export async function cargarEjemplo() {
  const boton = elemento("boton-ejemplo");
  if (boton) boton.disabled = true;
  try {
    const datos = await conProgresoCarga(
      "Cargando el expediente de ejemplo",
      () => pedir("/api/expedientes/ejemplo", { method: "POST" })
    );
    estado.expediente = datos.expediente;
    estado.carpeta = datos.expediente;
    estado.borradorId = datos.analisis || "";
    estado.analisis = "";
    recordarContratoActivo(estado.borradorId);
    pintarDocumentos(datos.documentos);
    mostrarAvisoCarga(`${datos.documentos.length} documentos de ejemplo listos.`);
    cargarHistorico();
    cargarSalud();
  } catch (error) {
    mostrarAvisoCarga(error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

/*
  Muestra el avance de una operación larga con el tiempo real transcurrido. No simula pasos ni
  porcentajes: solo dice qué se está haciendo y cuánto lleva, para que quien espera sepa que
  el botón respondió.
*/

export async function analizarEjemploPrecontractual() {
  const boton = elemento("boton-ejemplo-precontractual");
  boton.disabled = true;
  try {
    const carga = await conProgreso(
      "aviso-ejemplo-precontractual",
      "Leyendo los documentos del ejemplo",
      () => pedir("/api/expedientes/ejemplo", { method: "POST" })
    );
    estado.expediente = carga.expediente;
    pintarDocumentos(carga.documentos);
    const datos = await conProgreso(
      "aviso-ejemplo-precontractual",
      "Aplicando las reglas y consultando precios de referencia",
      () =>
        pedir("/api/expedientes/" + carga.expediente + "/analizar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        })
    );
    aplicarResultado(datos);
    pintarFaltantes(elemento("faltantes-ejemplo"), datos.cobertura);
    elemento("plan-accion").scrollIntoView({ behavior: "smooth", block: "start" });
    elemento("boton-ejemplo-precontractual-word").disabled = false;
    mostrarAviso(
      "aviso-ejemplo-precontractual",
      "Análisis listo. Los hallazgos y el formulario quedaron cargados más abajo."
    );
    cargarHistorico();
  } catch (error) {
    mostrarAviso("aviso-ejemplo-precontractual", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

export async function descargarEjemploPrecontractual() {
  if (!estado.analisis) return;
  try {
    const respuesta = await fetch("/api/analisis/" + estado.analisis + "/informe.docx", { method: "POST" });
    if (!respuesta.ok) throw new Error("No se pudo generar el informe (" + respuesta.status + ").");
    descargar(await respuesta.blob(), "Informe de supervision MC-RS-CGAO-032-2026.docx");
    mostrarAviso(
      "aviso-ejemplo-precontractual",
      "Informe descargado. Los campos marcados «POR DILIGENCIAR» corresponden a los documentos de la lista."
    );
  } catch (error) {
    mostrarAviso("aviso-ejemplo-precontractual", error.message, true);
  }
}

export async function descargarEjemploCompleto() {
  const boton = elemento("boton-ejemplo-completo");
  boton.disabled = true;
  try {
    const respuesta = await fetch("/api/ejemplos/completo/informe.docx", { method: "POST" });
    if (!respuesta.ok) throw new Error("No se pudo generar el informe (" + respuesta.status + ").");
    descargar(await respuesta.blob(), "Informe de supervision completo (ejemplo).docx");
    mostrarAviso("aviso-ejemplo-completo", "Informe completo descargado: no tiene campos por diligenciar.");
  } catch (error) {
    mostrarAviso("aviso-ejemplo-completo", error.message, true);
  } finally {
    boton.disabled = false;
  }
}
