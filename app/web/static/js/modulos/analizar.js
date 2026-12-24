/* Módulo analizar.js — extraído de aplicacion.js sin dependencias externas. */

import { cargarSalud, conVersionEsperada, pedirConVersion, pintarFuentes, rotuloLegible, sincronizarVersionContrato } from "./api.js";
import { pintarDocumentos } from "./cargar.js";
import { cargarColaboradoresContrato } from "./colaboracion.js";
import { actualizarPanelResumen, actualizarResumenMenu, actualizarRevisionPrevia, cargarHistorico, pintarContratos } from "./dashboard.js";
import { pintarEntrega } from "./entrega.js";
import { conProgreso, conPunto, elemento, estado, fechaYHora, formatearPesos, mostrarAviso, pedir, plural, recordarContratoActivo, soloFecha, texto } from "./estado.js";
import { ejecutarDestinoHallazgo, filtrarHallazgosPorRegla, filtrarHallazgosPorReglas, pintarHallazgos, verificarResolucionHallazgoActivo } from "./hallazgos.js";
import { guardarBitacora, marcarCambiosSinGuardar, pintarGarantias, pintarInforme, pintarObligaciones, pintarResultadosExcelModificacion, verificarRelecturaAutomaticaPoliza } from "./informe.js";
import { alternarSeccion, navegarASeccion } from "./navegacion.js";
import { pintarAvisoImagenes } from "./visor.js";

export async function analizar() {
  if (!estado.expediente) return;
  const boton = elemento("boton-analizar");
  boton.disabled = true;

  const tipos = {};
  for (const documento of estado.documentos) {
    tipos[documento.nombre] = documento.tipo;
  }
  try {
    const datos = await conProgreso(
      "aviso-analisis",
      "Analizando: extracción de datos, reglas y contraste de precios",
      () =>
        pedirConVersion(`/api/expedientes/${estado.expediente}/analizar`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            conVersionEsperada({
              tipos,
              analisis_id: estado.analisis || estado.borradorId || undefined,
            })
          ),
        })
    );
    estado.borradorId = datos.analisis || "";
    recordarContratoActivo(estado.borradorId);
    aplicarResultado(datos);
    // Cuando el mismo proceso ya tiene otros análisis, eso es lo que hay que leer: seguir en
    // el expediente equivocado hace que el alcance y las adiciones parezcan incompletos.
    mostrarAviso(
      "aviso-analisis",
      datos.mensaje ||
        datos.aviso_proceso_duplicado ||
        "Análisis terminado. Revisa abajo qué falta y qué hacer."
    );
    alternarSeccion("seccion-analizar", true);
    elemento("plan-accion").scrollIntoView({ behavior: "smooth", block: "start" });
    cargarHistorico();
    cargarSalud();
  } catch (error) {
    mostrarAviso("aviso-analisis", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

/*
  Abre un contrato guardado en dos fases.

  La primera trae el informe, los hallazgos y los documentos que ya estaban guardados: el
  servidor no lee ni un archivo, así que responde de inmediato. Si el expediente todavía no
  tiene su inventario en disco, la respuesta lo dice y la segunda fase lo construye con su
  propio testigo, sin dejar la pantalla en blanco mientras tanto.
*/

export async function abrirAnalisis(clave, { desplazar = true } = {}) {
  if (!clave) return;
  if (estado.abriendoContrato) return;
  estado.abriendoContrato = clave;
  const tarjetaActivo = elemento("contrato-activo");
  const nombreActivo = elemento("contrato-activo-nombre");
  const detalleActivo = elemento("contrato-activo-detalle");
  if (tarjetaActivo) tarjetaActivo.classList.add("contrato-activo--cargando");
  if (nombreActivo) nombreActivo.textContent = "Cargando contrato…";
  if (detalleActivo) detalleActivo.textContent = "Recuperando documentos y análisis guardados.";
  const btnNuevo = elemento("boton-nuevo-contrato");
  if (btnNuevo) btnNuevo.disabled = true;
  pintarContratos();
  try {
    const datos = await conProgreso("aviso-contratos", "Abriendo el contrato", () =>
      pedirConVersion(`/api/analisis/${encodeURIComponent(clave)}`)
    );
    datos.analisis = clave;
    estado.expediente = datos.carpeta || "";
    estado.carpeta = datos.carpeta || "";
    sincronizarVersionContrato(datos);
    const esBorradorCargado =
      !(datos.hallazgos || []).length &&
      !(datos.expediente && datos.expediente.numero_proceso);
    if (esBorradorCargado) {
      estado.analisis = "";
      estado.borradorId = clave;
      recordarContratoActivo(clave);
      estado.documentosVisuales = datos.documentos_visuales || [];
      pintarDocumentos(datos.documentos || []);
      if (datos.verificacion_entrega) {
        estado.entrega = {
          analisis: clave,
          verificacion: datos.verificacion_entrega,
          resumen: datos.resumen_entrega || null,
          url_publica: "",
          es_local: false,
        };
        pintarEntrega();
      }
      if (desplazar) navegarASeccion("seccion-cargar");
      mostrarAviso(
        "aviso-contratos",
        "Expediente cargado recuperado. Revisa los documentos y presiona «Analizar el expediente»."
      );
      mostrarAviso(
        "aviso-analisis",
        "Expediente cargado recuperado. Revisa los documentos y presiona «Analizar el expediente»."
      );
    } else {
      estado.borradorId = clave;
      recordarContratoActivo(clave);
      aplicarResultado(datos);
      alternarSeccion("seccion-analizar", true);
      alternarSeccion("seccion-informe", true);
      mostrarAviso("aviso-contratos", `Contrato abierto: ${datos.carpeta || clave}.`);
      mostrarAviso(
        "aviso-analisis",
        "Contrato recuperado de «Mis contratos». Puedes agregar más documentos o editar el informe."
      );
      if (desplazar) {
        elemento("seccion-analizar").scrollIntoView({ behavior: "smooth", block: "start" });
      }
      verificarRelecturaAutomaticaPoliza(clave);
    }
    estado.inventarioPendiente = Boolean(datos.inventario_pendiente);
    if (estado.inventarioPendiente) {
      pintarDocumentos(estado.documentos || []);
      completarInventarioDocumentos(clave);
    }
    cargarColaboradoresContrato(clave);
  } catch (error) {
    mostrarAviso("aviso-contratos", error.message, true);
    mostrarAviso("aviso-analisis", error.message, true);
  } finally {
    estado.abriendoContrato = "";
    pintarContratos();
    actualizarResumenMenu();
  }
}

/*
  Segunda fase de la apertura: pide el inventario de documentos, que es lo único que obliga al
  servidor a leer cada archivo y a reconocer las páginas en imagen. La primera vez tarda; de ahí
  en adelante el inventario queda en disco y responde al instante, también tras reiniciar.
*/

async function completarInventarioDocumentos(clave) {
  const insignia = elemento("insignia-documentos");
  if (insignia) insignia.textContent = "Revisando documentos";
  try {
    const datos = await conProgreso(
      "aviso-documentos",
      "Revisando los documentos del expediente",
      () => pedirConVersion(`/api/analisis/${encodeURIComponent(clave)}/documentos`)
    );
    // Si mientras llegaba la respuesta se abrió otro contrato, esta ya no describe lo que
    // está en pantalla y se descarta.
    if (estado.analisis !== clave && estado.borradorId !== clave) return;
    estado.inventarioPendiente = false;
    estado.documentosVisuales = datos.documentos_visuales || [];
    pintarDocumentos(datos.documentos || []);
    pintarAvisoImagenes();
    mostrarAviso("aviso-documentos", "");
    verificarRelecturaAutomaticaPoliza(clave);
  } catch (error) {
    estado.inventarioPendiente = false;
    pintarDocumentos(estado.documentos || []);
    mostrarAviso("aviso-documentos", error.message, true);
  } finally {
    // ``pintarDocumentos`` ya devuelve la insignia a su cuenta real; si la petición falló,
    // hay que devolverla a mano para no dejarla diciendo que todavía revisa.
    actualizarResumenMenu();
  }
}

export function aplicarResultado(datos) {
  const analisisPrevio = estado.analisis;
  estado.analisis = datos.analisis;
  sincronizarVersionContrato(datos);
  if (datos.analisis && datos.analisis !== analisisPrevio) {
    cargarColaboradoresContrato(datos.analisis);
  }
  if (analisisPrevio && analisisPrevio !== datos.analisis) {
    pintarResultadosExcelModificacion([]);
  }
  estado.carpeta = datos.carpeta || estado.expediente || estado.carpeta;
  if (datos.carpeta) {
    estado.expediente = datos.carpeta;
  }
  if (estado.visor && estado.visor.cacheVistas) {
    estado.visor.cacheVistas.clear();
  }
  estado.documentosVisuales = datos.documentos_visuales || estado.documentosVisuales || [];
  guardarBitacora(datos);
  estado.informe = datos.informe;
  estado.expedienteDatos = datos.expediente;
  estado.hallazgos = datos.hallazgos || [];
  estado.cobertura = datos.cobertura || null;
  if (Array.isArray(datos.plantillas_nota)) {
    estado.plantillasNotaHallazgo = datos.plantillas_nota;
  }
  if (datos.integridad_historial) {
    estado.integridadHistorialHallazgos = datos.integridad_historial;
  }
  if (datos.verificacion_entrega) {
    estado.entrega = {
      analisis: datos.analisis,
      verificacion: datos.verificacion_entrega,
      resumen: datos.resumen_entrega || null,
      url_publica: (estado.entrega && estado.entrega.analisis === datos.analisis && estado.entrega.url_publica) || "",
      es_local: Boolean(estado.entrega && estado.entrega.es_local),
    };
  } else {
    estado.entrega = null;
  }
  pintarEntrega();
  if (Array.isArray(datos.documentos)) {
    pintarDocumentos(datos.documentos);
  }
  pintarFuentes();
  pintarPlanAccion(estado.cobertura);
  pintarAvisoImagenes();

  const conteo = datos.conteo_severidad || contarSeveridad(estado.hallazgos);
  texto(elemento("conteo-alta"), conteo.alta || 0);
  texto(elemento("conteo-media"), conteo.media || 0);
  texto(elemento("conteo-informativa"), conteo.informativa || 0);
  texto(elemento("conteo-pendientes"), (datos.pendientes || []).length);
  elemento("resumen").hidden = false;

  pintarDatosProceso(datos.expediente, datos.modalidad_legible);
  pintarSecopAbierto(datos.expediente && datos.expediente.datos_secop_abierto);
  pintarHallazgos();
  pintarInforme(datos.pendientes);

  pintarAvisoFuentes(datos.fuentes_sin_respuesta || [], datos.consultas || []);

  const sintesis = elemento("sintesis");
  sintesis.hidden = !datos.sintesis;
  sintesis.textContent = datos.sintesis || "";

  if (datos.aviso_persistencia) {
    texto(elemento("estado-persistencia"), "Solo en memoria");
  }

  elemento("seccion-hallazgos").hidden = false;
  elemento("seccion-informe").hidden = false;
  marcarCambiosSinGuardar(false);
  actualizarResumenMenu();
}

export function contarSeveridad(hallazgos) {
  const conteo = { alta: 0, media: 0, informativa: 0 };
  for (const hallazgo of hallazgos) {
    conteo[hallazgo.severidad] = (conteo[hallazgo.severidad] || 0) + 1;
  }
  return conteo;
}

function pintarDatosProceso(expediente, modalidadLegible) {
  const contenedor = elemento("datos-proceso");
  contenedor.innerHTML = "";
  if (!expediente) {
    contenedor.hidden = true;
    return;
  }
  const datos = [
    ["Proceso", expediente.numero_proceso || "—"],
    ["Modalidad", modalidadLegible || (expediente.modalidad || "").replace(/_/g, " ")],
    ["Presupuesto oficial", expediente.presupuesto_oficial ? formatearPesos(expediente.presupuesto_oficial) : "—"],
    ["Valor adjudicado", expediente.valor_adjudicado ? formatearPesos(expediente.valor_adjudicado) : "—"],
    ["Adjudicatario", expediente.adjudicatario || "—"],
    ["Ofertas recibidas", expediente.ofertas_recibidas ?? "—"],
    ["Ítems del estudio", (expediente.items || []).length],
    ["Documentos", (expediente.documentos || []).length],
  ];
  for (const [rotulo, valor] of datos) {
    const bloque = document.createElement("div");
    bloque.className = "datos-proceso__dato";
    const titulo = document.createElement("p");
    titulo.className = "datos-proceso__rotulo";
    titulo.textContent = rotulo;
    const contenido = document.createElement("p");
    contenido.className = "datos-proceso__valor";
    contenido.textContent = valor;
    bloque.append(titulo, contenido);
    contenedor.append(bloque);
  }
  contenedor.hidden = false;
}

function pintarSecopAbierto(secop) {
  const bloque = elemento("secop-abierto");
  const resumenNodo = elemento("secop-abierto-resumen");
  const fichas = elemento("secop-abierto-fichas");
  if (!bloque || !resumenNodo || !fichas) return;
  fichas.innerHTML = "";
  // Una consulta que respondió sin registro también se muestra: esconder el panel la hacía
  // indistinguible de no haber consultado nunca, y son dos cosas distintas.
  const sinRegistro = secop && secop.estado === "sin_coincidencia";
  if (!secop || (!secop.consultado && !sinRegistro)) {
    bloque.hidden = true;
    resumenNodo.textContent = "";
    return;
  }

  if (sinRegistro) {
    resumenNodo.textContent =
      "La consulta pública respondió sin registro para este contrato. Eso no prueba que no " +
      "exista: el punto queda sin verificar y hay que comprobarlo en el portal del SECOP II.";
    pintarConsultasSecop(fichas, secop.consultas || []);
    bloque.hidden = false;
    return;
  }

  const partesResumen = [];
  if (secop.id_contrato) partesResumen.push(`Contrato ${secop.id_contrato}`);
  if (secop.numero_proceso) partesResumen.push(`proceso ${secop.numero_proceso}`);
  if (secop.estado_contrato) partesResumen.push(`estado: ${secop.estado_contrato}`);
  const momento = momentoDeLaConsulta(secop.consultas || []);
  const cuando = momento ? `, consultado el ${momento}` : "";
  resumenNodo.textContent = partesResumen.length
    ? `Consulta en línea verificada (${partesResumen.join(" · ")})${cuando}.`
    : `Consulta pública de SECOP II verificada en datos.gov.co${cuando}.`;
  if (secop.estado === "rezagado") {
    resumenNodo.textContent +=
      " Alguno de los conjuntos consultados viene rezagado, así que el dato no confirma por sí solo.";
  }

  const datos = [
    ["ID contrato SECOP", secop.id_contrato || "—"],
    ["Estado en SECOP II", secop.estado_contrato || "—"],
    ["Ofertas recibidas", secop.ofertas_recibidas ?? 0],
    ["Proponentes públicos", (secop.proponentes || []).length],
    ["Hitos de cronograma", (secop.cronograma || []).length],
    ["Valor contrato", secop.valor_contrato ? formatearPesos(secop.valor_contrato) : "—"],
    ["Valor facturado", secop.valor_facturado ? formatearPesos(secop.valor_facturado) : "—"],
    ["Valor pagado", secop.valor_pagado ? formatearPesos(secop.valor_pagado) : "—"],
    ["Días adicionados", secop.dias_adicionados ?? 0],
    ["Supervisor público", secop.supervisor || "—"],
    ["Ordenador del gasto", secop.ordenador_gasto || "—"],
    [
      "Garantías SECOP II (gjp9-cutm)",
      `${(secop.garantias || []).length} aprobadas · ${(secop.garantias_rechazadas || []).length} rechazadas`,
    ],
  ];
  const proveedor = secop.proveedor_publico;
  if (proveedor) {
    const estadoRegistro =
      proveedor.activo === true ? "Activo" : proveedor.activo === false ? "Inactivo" : "Sin dato";
    datos.push(
      ["Proveedor SECOP II", `${proveedor.nombre || "—"} (NIT ${proveedor.nit || "—"})`],
      ["Estado registro", estadoRegistro],
      ["Dirección registrada", proveedor.direccion || "—"],
      ["Teléfono registrado", proveedor.telefono || "—"],
      ["Municipio", [proveedor.municipio, proveedor.departamento].filter(Boolean).join(", ") || "—"]
    );
  }
  for (const [rotulo, valor] of datos) {
    fichas.append(fichaDeDato(rotulo, valor));
  }
  pintarConsultasSecop(fichas, secop.consultas || []);
  bloque.hidden = false;
}

function pintarAvisoFuentes(fuentesCaidas, consultas) {
  // Tres situaciones distintas, y la diferencia importa: una fuente que no respondió, una
  // que respondió sin registro y una que respondió con datos viejos. Antes se resumían
  // todas en «Fuentes que no respondieron».
  const avisoFuentes = elemento("aviso-fuentes");
  if (!avisoFuentes) return;

  // Cuando hay registro, manda el registro: la lista de texto es la misma información en
  // crudo y mostrar las dos repetía cada fuente caída. La lista solo se usa al abrir un
  // análisis guardado antes de que el registro existiera.
  const caidas = consultas.length ? [] : [...fuentesCaidas];
  const sinRegistro = [];
  const rezagadas = [];
  for (const consulta of consultas) {
    const nombre = consulta.dataset
      ? `${consulta.fuente} (${consulta.dataset})`
      : consulta.fuente;
    if (consulta.estado === "sin_respuesta") {
      caidas.push(consulta.detalle || consulta.rotulo || nombre);
    }
    if (consulta.estado === "sin_coincidencia") sinRegistro.push(nombre);
    if (consulta.estado === "rezagado") {
      const dias = diasDeRezago(consulta);
      rezagadas.push(dias > 0 ? `${nombre}, ${plural(dias, "día")} de rezago` : nombre);
    }
  }

  const lineas = [];
  if (caidas.length) {
    lineas.push(conPunto(`Fuentes que no respondieron: ${[...new Set(caidas)].join(" · ")}`));
  }
  if (sinRegistro.length) {
    lineas.push(
      `Respondieron sin registro para este contrato: ${sinRegistro.join(" · ")}. ` +
        "Que no haya registro no prueba que el hecho no exista."
    );
  }
  if (rezagadas.length) {
    lineas.push(
      `Conjuntos con datos rezagados: ${rezagadas.join(" · ")}. ` +
        "Lo ocurrido después del corte no aparece todavía."
    );
  }

  avisoFuentes.hidden = lineas.length === 0;
  avisoFuentes.textContent = lineas.join(" ");
}

function fichaDeDato(rotulo, valor) {
  const tarjeta = document.createElement("div");
  tarjeta.className = "datos-proceso__dato";
  const titulo = document.createElement("p");
  titulo.className = "datos-proceso__rotulo";
  titulo.textContent = rotulo;
  const contenido = document.createElement("p");
  contenido.className = "datos-proceso__valor";
  contenido.textContent = valor;
  tarjeta.append(titulo, contenido);
  return tarjeta;
}

export const RESULTADO_CONSULTA = {
  confirmado: "Confirmada",
  rezagado: "Confirmada con datos rezagados",
  sin_coincidencia: "Sin registro para lo consultado",
  sin_respuesta: "La fuente no respondió",
  no_consultado: "No se consultó",
};

function momentoDeLaConsulta(consultas) {
  const conMomento = consultas.filter((consulta) => consulta.momento);
  if (!conMomento.length) return "";
  return fechaYHora(conMomento[0].momento);
}

function frescuraDelConjunto(consulta) {
  if (!consulta.verdad_del_conjunto) return "El conjunto no publica su fecha de corte";
  const corte = soloFecha(consulta.verdad_del_conjunto);
  const dias = diasDeRezago(consulta);
  return dias > 0
    ? `Actualizado el ${corte} (${plural(dias, "día")} de rezago)`
    : `Actualizado el ${corte}`;
}

function diasDeRezago(consulta) {
  if (!consulta.verdad_del_conjunto || !consulta.momento) return 0;
  const corte = new Date(consulta.verdad_del_conjunto);
  const momento = new Date(consulta.momento);
  if (Number.isNaN(corte.getTime()) || Number.isNaN(momento.getTime())) return 0;
  const dias = Math.floor((momento - corte) / 86400000);
  return dias > 0 ? dias : 0;
}

function pintarConsultasSecop(fichas, consultas) {
  // Cada conjunto consultado deja su ficha: sin esto el panel decía «verificada» sin decir
  // de cuándo son los datos ni contra qué conjunto se verificaron.
  for (const consulta of consultas) {
    const resultado = RESULTADO_CONSULTA[consulta.estado] || consulta.estado;
    const partes = [resultado];
    if (consulta.momento) partes.push(`consultado el ${fechaYHora(consulta.momento)}`);
    partes.push(frescuraDelConjunto(consulta));
    fichas.append(
      fichaDeDato(`Conjunto ${consulta.dataset || "sin identificar"}`, partes.join(" · "))
    );
  }
}

export async function consultarSecopPublico(evento) {
  evento.preventDefault();
  const entrada = elemento("consulta-secop-id");
  const valor = (entrada.value || "").trim();
  if (!valor) {
    mostrarAviso("aviso-secop", "Ingresa un identificador de contrato o proceso del SECOP II.", true);
    return;
  }
  const boton = elemento("boton-consultar-secop");
  boton.disabled = true;
  const cuerpo = /^CO1\./i.test(valor)
    ? { id_contrato: valor.toUpperCase() }
    : { numero_proceso: valor.toUpperCase() };
  try {
    const datos = await conProgreso(
      "aviso-secop",
      "Consultando datos públicos en SECOP II (datos.gov.co)",
      () =>
        pedir("/api/secop/consultar", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(cuerpo),
        })
    );
    pintarSecopAbierto(datos.secop);
    if (datos.secop && datos.secop.consultado) {
      mostrarAviso("aviso-secop", "Consulta de SECOP II completada.");
    } else {
      mostrarAviso("aviso-secop", "No se encontraron registros públicos para ese identificador.", true);
    }
  } catch (error) {
    mostrarAviso("aviso-secop", error.message, true);
  } finally {
    boton.disabled = false;
  }
}

export function limpiarConsultaSecop() {
  const entrada = elemento("consulta-secop-id");
  if (entrada) entrada.value = "";
  mostrarAviso("aviso-secop", "");
  pintarSecopAbierto(
    estado.expedienteDatos && estado.expedienteDatos.datos_secop_abierto
  );
}

export async function contrastarSecopAnalisis() {
  if (!estado.analisis) {
    mostrarAviso("aviso-secop", "Analiza primero el expediente para contrastarlo con SECOP II.", true);
    return;
  }
  const boton = elemento("boton-contrastar-secop");
  if (boton) boton.disabled = true;
  try {
    const datos = await conProgreso(
      "aviso-secop",
      "Contrastando el análisis con datos abiertos de SECOP II",
      () =>
        pedirConVersion(`/api/analisis/${estado.analisis}/secop/contrastar`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(conVersionEsperada({})),
        })
    );
    estado.expedienteDatos = datos.expediente;
    estado.informe = datos.informe;
    estado.hallazgos = datos.hallazgos || [];
    estado.cobertura = datos.cobertura || null;
    pintarSecopAbierto(datos.secop);
    pintarHallazgos();
    pintarGarantias();
    pintarObligaciones();
    pintarFuentes();
    pintarPlanAccion(estado.cobertura);
    actualizarResumenMenu();
    actualizarPanelResumen();
    actualizarRevisionPrevia();
    mostrarAviso("aviso-secop", "Contraste con SECOP II completado y hallazgos actualizados.");
  } catch (error) {
    mostrarAviso("aviso-secop", error.message, true);
  } finally {
    if (boton) boton.disabled = false;
  }
}

const NOMBRE_SEVERIDAD = { alta: "Urgente", media: "Importante", informativa: "Para tener en cuenta" };

const NOMBRE_ESTADO_JURIDICO = {
  bloqueado: "Bloqueado",
  precaucion: "Precaución",
  viable: "Viable",
  pendiente: "Por definir",
};

function pintarSemaforoJuridico(criterios) {
  const bloque = elemento("semaforo-juridico");
  const lista = elemento("semaforo-juridico-lista");
  if (!bloque || !lista) return;
  lista.innerHTML = "";
  if (!Array.isArray(criterios) || !criterios.length) {
    bloque.hidden = true;
    return;
  }
  for (const criterio of criterios) {
    const tarjeta = document.createElement("article");
    tarjeta.className = "semaforo-tarjeta semaforo-tarjeta--" + criterio.estado;
    const cabeza = document.createElement("div");
    cabeza.className = "semaforo-tarjeta__cabeza";
    const titulo = document.createElement("strong");
    titulo.textContent = criterio.decision;
    const insignia = document.createElement("span");
    insignia.className = "semaforo-tarjeta__estado";
    insignia.textContent = NOMBRE_ESTADO_JURIDICO[criterio.estado] || criterio.estado;
    cabeza.append(titulo, insignia);

    const resumen = document.createElement("p");
    resumen.className = "prosa";
    resumen.textContent = criterio.resumen;

    const accion = document.createElement("p");
    accion.className = "prosa semaforo-tarjeta__accion";
    accion.textContent = "Qué hacer: " + criterio.accion;

    tarjeta.append(cabeza, resumen, accion);
    if (Array.isArray(criterio.reglas_relacionadas) && criterio.reglas_relacionadas.length) {
      const reglas = document.createElement("p");
      reglas.className = "plan-lista__nota";
      reglas.textContent = "Reglas: " + criterio.reglas_relacionadas.join(", ");
      const accionesSemaforo = document.createElement("div");
      accionesSemaforo.className = "hallazgo__acciones";
      const btnVer = document.createElement("button");
      btnVer.type = "button";
      btnVer.className = "boton boton--compacto";
      btnVer.textContent = `Ver hallazgos (${criterio.reglas_relacionadas.length})`;
      btnVer.addEventListener("click", () => filtrarHallazgosPorReglas(criterio.reglas_relacionadas));
      accionesSemaforo.append(btnVer);
      tarjeta.append(reglas, accionesSemaforo);
    }
    lista.append(tarjeta);
  }
  bloque.hidden = false;
}

export function pintarPlanAccion(cobertura) {
  const contenedor = elemento("plan-accion");
  const plan = cobertura && cobertura.plan_accion;
  if (!plan) {
    contenedor.hidden = true;
    return;
  }

  const documentos = elemento("plan-documentos");
  documentos.innerHTML = "";
  if (!plan.documentos_faltantes.length) {
    const item = document.createElement("li");
    item.textContent = "El expediente trae todos los documentos que el informe necesita.";
    documentos.append(item);
  }
  for (const fuente of plan.documentos_faltantes) {
    const item = document.createElement("li");
    const nombre = document.createElement("strong");
    nombre.textContent = fuente.nombre;
    const completa = document.createElement("p");
    completa.className = "prosa";
    completa.textContent = "Completa: " + fuente.campos_pendientes.map(rotuloLegible).join("; ") + ".";
    const donde = document.createElement("p");
    donde.className = "prosa";
    donde.textContent = "Dónde conseguirlo: " + fuente.donde;
    const expide = document.createElement("p");
    expide.className = "prosa plan-lista__nota";
    expide.textContent = "Lo expide: " + fuente.expide + ".";
    const btnSubir = document.createElement("button");
    btnSubir.type = "button";
    btnSubir.className = "boton boton--compacto";
    btnSubir.textContent = "Subir en 1. Cargar →";
    btnSubir.addEventListener("click", () => {
      ejecutarDestinoHallazgo({
        etiqueta: "Subir soporte en 1. Cargar",
        vista: "vista-cargar",
        selector: "#boton-agregar-documentos",
      });
    });
    item.append(nombre, completa, donde, expide, btnSubir);
    documentos.append(item);
  }

  const recomendaciones = elemento("plan-recomendaciones");
  recomendaciones.innerHTML = "";
  if (!plan.recomendaciones.length) {
    const item = document.createElement("li");
    item.textContent = "El análisis no dejó recomendaciones pendientes.";
    recomendaciones.append(item);
  }
  for (const rec of plan.recomendaciones) {
    const item = document.createElement("li");
    item.className = "recomendacion recomendacion--" + rec.severidad;
    const cabeza = document.createElement("p");
    cabeza.className = "recomendacion__cabeza";
    const etiqueta = document.createElement("span");
    etiqueta.className = "recomendacion__prioridad";
    etiqueta.textContent = NOMBRE_SEVERIDAD[rec.severidad] || rec.severidad;
    const titulo = document.createElement("strong");
    titulo.textContent = " " + rec.titulo;
    cabeza.append(etiqueta, titulo);
    if (rec.casos > 1) {
      const casos = document.createElement("span");
      casos.className = "plan-lista__nota";
      casos.textContent = " (" + rec.casos + " casos)";
      cabeza.append(casos);
    }
    const accion = document.createElement("p");
    accion.className = "prosa";
    accion.textContent = rec.accion + (rec.por_verificar ? " Requiere comprobación manual." : "");
    item.append(cabeza, accion);
    if (Array.isArray(rec.acciones_adicionales)) {
      for (const extra of rec.acciones_adicionales) {
        const pExtra = document.createElement("p");
        pExtra.className = "prosa plan-lista__nota";
        pExtra.textContent = "Además: " + extra;
        item.append(pExtra);
      }
    }
    const barraRec = document.createElement("div");
    barraRec.className = "hallazgo__acciones";
    if (rec.guia && rec.guia.destino) {
      const btnIr = document.createElement("button");
      btnIr.type = "button";
      btnIr.className = "boton boton--compacto boton--principal";
      btnIr.textContent = `${rec.guia.destino.etiqueta} →`;
      btnIr.addEventListener("click", () => {
        const hallazgoMatch = (estado.hallazgos || []).find((h) => h.regla === rec.regla) || null;
        ejecutarDestinoHallazgo(rec.guia.destino, hallazgoMatch);
      });
      barraRec.append(btnIr);
    }
    const btnVerH = document.createElement("button");
    btnVerH.type = "button";
    btnVerH.className = "boton boton--compacto";
    btnVerH.textContent = `Ver hallazgo ${rec.regla}`;
    btnVerH.addEventListener("click", () => filtrarHallazgosPorRegla(rec.regla));
    barraRec.append(btnVerH);
    item.append(barraRec);
    recomendaciones.append(item);
  }

  pintarSemaforoJuridico(plan.semaforo_juridico);

  const faltan = plan.documentos_faltantes.length;
  const urgentes = typeof plan.urgentes_pendientes === "number"
    ? plan.urgentes_pendientes
    : plan.recomendaciones.filter((rec) => rec.severidad === "alta").length;
  const resueltosTxt = plan.hallazgos_resueltos
    ? ` Ya gestionaste ${plan.hallazgos_resueltos} ${plan.hallazgos_resueltos === 1 ? "hallazgo" : "hallazgos"}.`
    : "";
  elemento("plan-estado").textContent = plan.listo_para_firmar
    ? `El informe tiene todo lo necesario y no hay hallazgos urgentes pendientes. Revísalo antes de firmar.${resueltosTxt}`
    : `Antes de firmar el informe faltan ${faltan} ${faltan === 1 ? "documento" : "documentos"} y hay ${urgentes} ${urgentes === 1 ? "recomendación urgente pendiente" : "recomendaciones urgentes pendientes"}. Consigue los documentos en el orden de la lista y atiende primero lo urgente.${resueltosTxt}`;
  contenedor.hidden = false;
}
