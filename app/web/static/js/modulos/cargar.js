/* Módulo cargar.js — extraído de aplicacion.js sin dependencias externas. */

import { abrirAnalisis, aplicarResultado } from "./analizar.js";
import { cargarSalud, pintarFaltantes } from "./api.js";
import { preflightArchivos } from "./colaboracion.js";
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

const NOMBRES_TIPO_DOCUMENTO = {
  comite_estructurador: "Comité estructurador",
  solicitud_contratacion: "Solicitud de contratación",
  estudios_previos: "Estudios previos",
  solicitud_estudio_mercado: "Solicitud estudio de mercado",
  constancia_publicacion: "Constancia de publicación",
  cotizacion: "Cotización",
  estudio_mercado: "Estudio de mercado",
  analisis_sector: "Análisis del sector",
  matriz_riesgos: "Matriz de riesgos",
  invitacion_publica: "Invitación pública",
  certificado_paa: "Certificado PAA",
  certificado_inexistencia: "Certificado de inexistencia",
  cdp: "Disponibilidad presupuestal (CDP)",
  informe_evaluacion: "Informe de evaluación",
  comite_evaluador: "Comité evaluador",
  exportacion_secop: "Exportación SECOP II",
  contrato: "Contrato firmado",
  carta_aceptacion: "Carta de aceptación",
  registro_presupuestal: "Registro presupuestal (RP)",
  certificado_repositorio: "Certificado repositorio",
  poliza: "Póliza de garantía",
  aprobacion_garantia: "Aprobación de garantía",
  designacion_supervisor: "Designación de supervisor",
  acta_inicio: "Acta de inicio",
  factura: "Factura electrónica / soporte",
  planilla_seguridad_social: "Planilla seguridad social (PILA)",
  acta_recibo: "Acta de recibo",
  informe_contratista: "Informe del contratista",
  antecedentes: "Antecedentes (Procuraduría/Contraloría/etc.)",
  certificacion_bancaria: "Certificación bancaria",
  soporte_sst_ambiental: "Soporte SST / ambiental",
  modificacion_contrato: "Otrosí / modificación contractual",
  acta_liquidacion: "Acta de liquidación",
  desconocido: "Sin clasificar (revisar)",
};

const CHECKLIST_SENA = [
  { clave: "estudios", titulo: "Estudios previos / Invitación", nota: "Sustento inicial del proceso", tipos: ["estudios_previos", "invitacion_publica"] },
  { clave: "cdp", titulo: "CDP", nota: "Disponibilidad presupuestal", tipos: ["cdp"] },
  { clave: "contrato", titulo: "Contrato / SECOP II", nota: "Aceptación, contrato o exportación", tipos: ["contrato", "carta_aceptacion", "exportacion_secop"] },
  { clave: "rp", titulo: "Registro presupuestal (RP)", nota: "Requerido para ejecución y pagos", tipos: ["registro_presupuestal"] },
  { clave: "poliza", titulo: "Póliza de cumplimiento", nota: "Cuando el contrato exige garantías", tipos: ["poliza"] },
  { clave: "aprobacion", titulo: "Aprobación de póliza", nota: "Requisito previo al inicio", tipos: ["aprobacion_garantia"] },
  { clave: "ejecucion", titulo: "Ejecución y cobro", nota: "Factura, PILA, acta o informe", tipos: ["factura", "planilla_seguridad_social", "informe_contratista", "acta_recibo"] },
];

function pintarChecklistDocumentosSena(documentos) {
  const grid = elemento("checklist-documentos-grid");
  const resumen = elemento("checklist-sena-resumen");
  if (!grid) return;
  const tiposPresentes = new Set((documentos || []).map((d) => String(d.tipo || "")));
  grid.replaceChildren();
  let listos = 0;
  for (const item of CHECKLIST_SENA) {
    const presente = item.tipos.some((t) => tiposPresentes.has(t));
    if (presente) listos += 1;
    const card = document.createElement("div");
    card.className = `checklist-sena__item ${presente ? "checklist-sena__item--ok" : "checklist-sena__item--falta"}`;
    const titulo = document.createElement("strong");
    titulo.textContent = item.titulo;
    const estadoEl = document.createElement("span");
    estadoEl.className = "checklist-sena__estado";
    estadoEl.textContent = presente ? "Cargado" : "Pendiente";
    const nota = document.createElement("small");
    nota.textContent = item.nota;
    card.append(titulo, estadoEl, nota);
    grid.append(card);
  }
  if (resumen) {
    resumen.textContent = `${listos} de ${CHECKLIST_SENA.length} listos`;
  }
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
    opcion.textContent = NOMBRES_TIPO_DOCUMENTO[tipo] || tipo.replace(/_/g, " ");
    if (tipo === documento.tipo) opcion.selected = true;
    selector.append(opcion);
  }
  selector.addEventListener("change", () => {
    documento.tipo = selector.value;
    documento.tipoElegido = true;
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
  pintarChecklistDocumentosSena(documentos);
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

function claveContratoAbierto() {
  return estado.analisis || estado.borradorId || "";
}

/* Dice en el Paso 1 a qué contrato van los archivos: el abierto o uno nuevo. */
export function actualizarDestinoCarga() {
  const aviso = elemento("destino-carga");
  const boton = elemento("boton-cargar");
  if (!aviso || !boton) return;
  const clave = claveContratoAbierto();
  const abierto = Boolean(clave || estado.expediente);
  boton.textContent = abierto ? "Agregar a este contrato" : "Cargar documentos";
  if (!abierto) {
    aviso.textContent =
      "Los archivos abrirán un contrato. Si el proceso ya está guardado, se agregarán a ese contrato.";
    return;
  }
  const fila = (estado.contratos || []).find((item) => item.identificador === clave);
  const nombre = (fila && fila.numero_proceso) || "que tienes abierto";
  aviso.textContent = `Los archivos se agregarán al contrato ${nombre}. Para cargar otro, usa «Nuevo contrato».`;
}

function rutaDeCarga() {
  if (estado.expediente) {
    return `/api/expedientes/${encodeURIComponent(estado.expediente)}/documentos`;
  }
  const clave = claveContratoAbierto();
  // Un contrato guardado sin carpeta también recibe archivos: el servidor se la crea.
  return clave
    ? `/api/analisis/${encodeURIComponent(clave)}/documentos?reanalizar=false`
    : "/api/expedientes";
}

/* Conserva los tipos que la persona corrigió: agregar otro archivo no debe deshacerlos. */
function conTiposElegidos(documentos) {
  const elegidos = new Map(
    (estado.documentos || []).filter((d) => d.tipoElegido).map((d) => [d.nombre, d.tipo])
  );
  return documentos.map((documento) =>
    elegidos.has(documento.nombre)
      ? { ...documento, tipo: elegidos.get(documento.nombre), tipoElegido: true }
      : documento
  );
}

async function enviarDocumentos(entrada) {
  const claveInicial = claveContratoAbierto();
  const habiaContrato = Boolean(claveInicial || estado.expediente);
  const botones = ["boton-cargar", "boton-agregar-documentos"].map(elemento).filter(Boolean);
  for (const boton of botones) boton.disabled = true;
  try {
    let archivosParaSubir = Array.from(entrada.files || []);
    let mensajePreflight = "";
    let vinculadoPreflight = false;
    if (!habiaContrato && archivosParaSubir.length) {
      const pre = await preflightArchivos(archivosParaSubir);
      if (pre && pre.estado === "solicitud_creada") {
        entrada.value = "";
        mostrarAvisoCarga(pre.mensaje || "Se envió una solicitud de acceso al propietario y a coordinación.");
        return;
      }
      if (pre && pre.estado === "existente_completo" && pre.analisis) {
        entrada.value = "";
        await abrirAnalisis(pre.analisis, { desplazar: false });
        await cargarHistorico();
        cargarSalud();
        mostrarAvisoCarga(pre.mensaje || "Este contrato ya estaba en el sistema: se abrió sin volver a subir archivos.");
        return;
      }
      if (pre && pre.estado === "existente_parcial" && Array.isArray(pre.faltantes)) {
        const faltantes = new Set(pre.faltantes);
        archivosParaSubir = archivosParaSubir.filter((f) => faltantes.has(f.name));
        mensajePreflight = pre.mensaje || "";
        vinculadoPreflight = Boolean(pre.vinculado);
      }
    }
    const cuerpo = new FormData();
    for (const archivo of archivosParaSubir) {
      cuerpo.append("archivos", archivo);
    }
    const datos = await conProgresoCarga(
      "Leyendo y clasificando los documentos; la primera vez puede tardar un minuto",
      () => pedir(rutaDeCarga(), { method: "POST", body: cuerpo })
    );
    entrada.value = "";
    if (datos.solicitud_creada) {
      mostrarAvisoCarga(datos.mensaje || "Se envió una solicitud de acceso al propietario y a coordinación.");
      return;
    }
    if (claveContratoAbierto() !== claveInicial) {
      // Mientras se leían los archivos se abrió otro contrato: no se reemplaza lo que está en pantalla.
      await cargarHistorico();
      mostrarAvisoCarga(`Carga terminada en el otro contrato. ${datos.mensaje}`);
      return;
    }
    const carpeta = datos.expediente || datos.carpeta;
    if (!habiaContrato && datos.reutilizado) {
      await abrirAnalisis(datos.analisis, { desplazar: false });
    } else {
      estado.expediente = carpeta;
      estado.carpeta = carpeta;
      if (!habiaContrato) estado.analisis = "";
      estado.borradorId = datos.analisis || estado.borradorId;
      recordarContratoActivo(claveContratoAbierto());
      pintarDocumentos(conTiposElegidos(datos.documentos || []));
    }
    await cargarHistorico();
    cargarSalud();
    const partes = [];
    if (mensajePreflight && vinculadoPreflight) {
      partes.push(mensajePreflight);
    } else if (!habiaContrato && datos.reutilizado) {
      partes.push("Este contrato ya estaba en el sistema: se abrió el que tenías guardado, sin crear otro.");
    }
    partes.push(datos.mensaje);
    if (datos.agregados) {
      partes.push("Presiona «Analizar documentos» para incluir los cambios en el análisis.");
    }
    mostrarAvisoCarga(partes.join(" "));
  } catch (error) {
    mostrarAvisoCarga(error.message, true);
  } finally {
    for (const boton of botones) boton.disabled = false;
    const agregar = elemento("boton-agregar-documentos");
    if (agregar) agregar.disabled = !estado.expediente;
  }
}

export async function agregarDocumentos(evento) {
  const entrada = evento.target;
  if (!estado.expediente || !entrada.files || !entrada.files.length) return;
  await enviarDocumentos(entrada);
  entrada.value = "";
}

export async function cargarArchivos(evento) {
  evento.preventDefault();
  const entrada = elemento("archivos");
  if (!entrada || !entrada.files || !entrada.files.length) {
    mostrarAvisoCarga("Selecciona al menos un archivo.", true);
    return;
  }
  await enviarDocumentos(entrada);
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
    mostrarAvisoCarga(
      datos.reutilizado
        ? "El ejemplo ya estaba cargado: se abrió el contrato que tenías guardado, sin crear otro."
        : `${datos.documentos.length} documentos de ejemplo listos.`
    );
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
