"""Orquestación del análisis del expediente.

Une las piezas: lee los documentos, arma el expediente, consulta SECOP Abierto si está
habilitado, precarga el informe, consulta las fuentes de precio, corre el catálogo de
reglas y, si hay asistente configurado, le pide los riesgos que el catálogo no calcula.

Las fuentes externas se consultan con un límite de ítems, porque un estudio de mercado de
veinticinco ítems multiplicado por tres fuentes son setenta y cinco consultas de red para un
análisis que el supervisor espera en pantalla. Las fuentes que no responden quedan
registradas y el análisis lo informa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.dominio.borrador_informe import completar_borrador
from app.dominio.evidencias_obligaciones import enriquecer_obligaciones, fusionar_garantias
from app.dominio.financiero import recalcular_avance, valor_actual_contrato
from app.dominio.verificacion_polizas import validar_extraccion_poliza
from app.dominio.modelos import (
    ANTECEDENTES_PREDETERMINADOS,
    Campo,
    Clasificacion,
    ConsultaExterna,
    EstadoConsulta,
    Expediente,
    Firma,
    Hallazgo,
    InformeSupervision,
    ItemPrecio,
    MotivoFallo,
    Obligacion,
    Origen,
    PrecioReferencia,
    RegistroFinanciero,
    TipoDocumento,
)
from app.dominio.normalizacion import (
    fecha_en_palabras,
    formatear_fecha,
    formatear_pesos,
    periodo_en_texto,
)
from app.dominio.reglas.base import ContextoAnalisis, Umbrales
from app.dominio.reglas.catalogo import evaluar, resumen, resumen_por_perspectiva
from app.dominio.reglas.precios import REFERENCIA_PROCESO
from app.puertos.ia import AsistenteNoDisponible, LectorPolizaVision, SolicitudAnalisis
from app.puertos.precios import ALCANCE_PROCESO, ConsultaPrecio, FuenteNoDisponible
from app.puertos.secop_abierto import FuenteSecopAbierto
from app.servicios.extraccion_campos import (
    DocumentoClasificado,
    construir_expediente,
    enriquecer_con_secop,
)
from app.servicios.extraccion_ejecucion import (
    construir_garantia_desde_vision,
    garantia_necesita_respaldo_vision,
    reforzar_extraccion_poliza_con_pasada2,
)

OBLIGACIONES_SIGA_PREDETERMINADAS = (
    "1. Presentar informe detallado de las actividades realizadas durante la ejecución del "
    "objeto contractual, que incluya:",
    "* Registro fotográfico de las actividades o de los bienes entregados.",
    "* Relación de las sustancias químicas utilizadas, cuando el objeto lo implique, y el "
    "procedimiento seguro de manejo.",
    "* Soporte y/o evidencia de entrega y uso de elementos de protección personal durante la "
    "ejecución del objeto contractual.",
    "* Reporte de incidentes y accidentes ocurridos durante el periodo de vigencia del "
    "contrato.",
    "* Observaciones y novedades presentadas en las actividades realizadas.",
    "* Certificado de afiliación a la ARL con el nivel de riesgo correspondiente a la "
    "actividad económica, en concordancia con el objeto contractual.",
    "**Nota: Este informe debe ser presentado tres (3) días antes de finalizar el contrato al "
    "supervisor de contrato, de acuerdo con el artículo 2.2.4.6.28 numeral 6 y Parágrafo del "
    "Decreto 1072/2015.",
)

_ORDEN_ANTECEDENTES: tuple[tuple[str, str], ...] = (
    ("fiscal", "Certificación de antecedentes fiscales"),
    ("judicial", "Certificación de antecedentes penales"),
    ("disciplinario", "Certificación de antecedentes disciplinarios"),
    ("medidas_correctivas", "Certificación de registro nacional de medidas correctivas"),
)


NOMBRE_SECOP = "SECOP II (datos abiertos)"
NOMBRE_IPC = "IPC del DANE"


def _ahora() -> datetime:
    return datetime.now()


def _no_consultada(
    fuente: str, motivo: MotivoFallo, criterio: str = ""
) -> ConsultaExterna:
    """Constancia de una fuente que no se llegó a consultar, y por qué."""
    return ConsultaExterna(
        fuente=fuente,
        criterio=criterio,
        estado=EstadoConsulta.NO_CONSULTADO,
        motivo=motivo,
    )


def _criterio_de(consulta: ConsultaPrecio) -> str:
    """Resumen legible de lo que se le pidió a una fuente de precios."""
    partes = [consulta.descripcion[:80]]
    if consulta.unspsc:
        partes.append(f"UNSPSC {consulta.unspsc}")
    return " · ".join(parte for parte in partes if parte)


def _de_la_caida(
    fuente: str, error: FuenteNoDisponible, criterio: str = ""
) -> ConsultaExterna:
    """Constancia de una fuente que falló, reusando el sello del adaptador si lo trae."""
    if error.consulta is not None:
        return error.consulta
    return ConsultaExterna(
        fuente=fuente,
        criterio=criterio,
        momento=_ahora(),
        estado=EstadoConsulta.SIN_RESPUESTA,
        codigo_http=error.codigo_http,
        motivo=error.motivo,
        detalle=str(error),
    )


def _respondida(fuente: str, criterio: str, filas: int) -> ConsultaExterna:
    """Constancia de una fuente que respondió, con o sin registros."""
    estado = (
        EstadoConsulta.CONFIRMADO if filas else EstadoConsulta.SIN_COINCIDENCIA
    )
    return ConsultaExterna(
        fuente=fuente,
        criterio=criterio,
        momento=_ahora(),
        estado=estado,
        motivo=MotivoFallo.NINGUNO,
        filas=filas,
    )


@dataclass
class ResultadoAnalisis:
    """Lo que el análisis entrega a la interfaz."""

    expediente: Expediente
    informe: InformeSupervision
    hallazgos: tuple[Hallazgo, ...] = ()
    sintesis: str = ""
    # Texto crudo de cada fallo, tal como lo ve la interfaz y como se guarda en los
    # metadatos. Se conserva por compatibilidad con los análisis ya guardados.
    fuentes_sin_respuesta: tuple[str, ...] = ()
    asistente_disponible: bool = False
    referencias: dict[int, tuple[PrecioReferencia, ...]] = field(default_factory=dict)
    # Registro estructurado: una entrada por consulta, haya traído dato o no.
    consultas: tuple[ConsultaExterna, ...] = ()

    def conteo_por_severidad(self) -> dict[str, int]:
        return resumen(self.hallazgos)

    def conteo_por_perspectiva(self) -> dict[str, int]:
        return resumen_por_perspectiva(self.hallazgos)


def _antecedentes_para_informe(expediente: Expediente) -> tuple[str, ...]:
    if not expediente.antecedentes:
        return ANTECEDENTES_PREDETERMINADOS
    por_tipo = {cert.tipo.strip().lower(): cert for cert in expediente.antecedentes}
    lineas: list[str] = []
    for tipo, rotulo in _ORDEN_ANTECEDENTES:
        cert = por_tipo.get(tipo)
        if cert is not None and cert.fecha is not None:
            estado = "sin novedad" if cert.sin_novedad else "con novedad"
            lineas.append(
                f"{rotulo} — fecha de consulta: {formatear_fecha(cert.fecha)} ({estado})"
            )
        else:
            lineas.append(rotulo)
    return tuple(lineas)


def _soportes_ordenados(expediente: Expediente) -> list:
    prioridad = {
        TipoDocumento.ACTA_RECIBO: 0,
        TipoDocumento.INFORME_CONTRATISTA: 1,
        TipoDocumento.SOPORTE_SST_AMBIENTAL: 2,
        TipoDocumento.CERTIFICACION_BANCARIA: 3,
    }
    return sorted(
        expediente.soportes_ejecucion,
        key=lambda s: prioridad.get(s.tipo_documento, 9),
    )


def _origen_web(extras: dict[str, object], campo: str) -> Origen | None:
    """Procedencia web del campo, si la consulta publica fue la que lo completo.

    ``enriquecer_con_secop`` deja en ``extras`` los campos que llenó. Sin esta consulta,
    ``_origen_primero`` atribuía el valor al primer documento local del tipo que
    correspondiera, de modo que el informe citaba un PDF que no contenía el dato.
    """
    origenes = extras.get("origenes_secop")
    if not isinstance(origenes, dict):
        return None
    valor = origenes.get(campo)
    return valor if isinstance(valor, Origen) else None


def precargar_informe(
    expediente: Expediente,
    extras: dict[str, object],
    fecha_corte: date | None = None,
) -> InformeSupervision:
    """Arma el informe con lo que se pudo extraer del expediente.

    Lo que no está en los documentos queda vacío a propósito: el formulario lo marca como
    pendiente y el supervisor lo diligencia.
    """
    origen_ep = _origen_primero(expediente, "estudios_previos", "contrato", "invitacion_publica")
    origen_cto = _origen_primero(expediente, "contrato", "exportacion_secop", "carta_aceptacion")
    origen_contratista = _origen_primero(
        expediente, "contrato", "carta_aceptacion", "informe_evaluacion", "registro_presupuestal"
    )
    origen_valor = _origen_primero(
        expediente, "contrato", "carta_aceptacion", "registro_presupuestal"
    )
    origen_condiciones = _origen_primero(
        expediente, "contrato", "estudios_previos", "invitacion_publica"
    )

    informe = InformeSupervision(clasificacion=Clasificacion.NO_MARCADA)
    informe.contratante = Campo(expediente.entidad, origen_condiciones)
    informe.objeto = Campo(
        expediente.objeto, _origen_web(extras, "objeto") or origen_ep
    )
    informe.contratista = Campo(
        expediente.adjudicatario,
        _origen_web(extras, "adjudicatario") or origen_contratista,
    )
    informe.documento_contratista = Campo(
        expediente.nit_adjudicatario,
        _origen_web(extras, "nit_adjudicatario") or origen_contratista,
    )
    informe.lugar_ejecucion = Campo(
        expediente.lugar_ejecucion,
        _origen_web(extras, "lugar_ejecucion") or origen_condiciones,
    )
    if expediente.plazo_dias:
        informe.plazo_inicial = Campo(
            f"{expediente.plazo_dias} días",
            _origen_web(extras, "plazo_dias") or origen_condiciones,
        )

    adiciones_valores = tuple(
        m.valor for m in expediente.modificaciones if m.valor is not None and m.valor > 0
    )
    valor_actual = valor_actual_contrato(expediente.valor_adjudicado, adiciones_valores)
    if expediente.valor_adjudicado is not None:
        origen_del_valor = _origen_web(extras, "valor_adjudicado") or origen_valor
        informe.valor_inicial = Campo(
            formatear_pesos(expediente.valor_adjudicado), origen_del_valor
        )
        informe.valor_actual = Campo(formatear_pesos(valor_actual), origen_del_valor)

    if expediente.numero_contrato:
        informe.numero_contrato = Campo(
            expediente.numero_contrato,
            _origen_web(extras, "numero_contrato") or origen_cto,
        )
    elif expediente.identificador_secop.startswith("CO1.PCCNTR"):
        informe.numero_contrato = Campo(
            expediente.identificador_secop,
            _origen_web(extras, "identificador_secop") or origen_cto,
        )
    if expediente.fecha_suscripcion is not None:
        informe.fecha_suscripcion = Campo(
            formatear_fecha(expediente.fecha_suscripcion),
            _origen_web(extras, "fecha_suscripcion") or origen_cto,
        )
    if expediente.fecha_inicio is not None:
        informe.fecha_inicio = Campo(
            formatear_fecha(expediente.fecha_inicio),
            _origen_web(extras, "fecha_inicio") or origen_cto,
        )
    if expediente.fecha_terminacion is not None:
        informe.fecha_terminacion = Campo(
            formatear_fecha(expediente.fecha_terminacion),
            _origen_web(extras, "fecha_terminacion") or origen_cto,
        )

    if expediente.modificaciones:
        prorrogas = [
            m for m in expediente.modificaciones if m.dias > 0 or "prorroga" in m.tipo.lower()
        ]
        adiciones = [
            m
            for m in expediente.modificaciones
            if (m.valor is not None and m.valor > 0) or "adicion" in m.tipo.lower()
        ]
        if prorrogas:
            informe.prorroga = Campo(str(len(prorrogas)), prorrogas[-1].origen)
            fechas_fin = [
                m.nueva_fecha_terminacion
                for m in prorrogas
                if m.nueva_fecha_terminacion is not None
            ]
            if fechas_fin:
                informe.fecha_terminacion = Campo(
                    formatear_fecha(max(fechas_fin)), prorrogas[-1].origen
                )
        if adiciones:
            informe.adicion = Campo(str(len(adiciones)), adiciones[-1].origen)
        justificaciones = [
            m.justificacion.strip()
            for m in expediente.modificaciones
            if m.justificacion.strip()
        ]
        if justificaciones:
            informe.justificacion_modificacion = "; ".join(justificaciones)
    elif (
        expediente.datos_secop_abierto is not None
        and expediente.datos_secop_abierto.dias_adicionados > 0
    ):
        informe.prorroga = Campo(
            f"1 ({expediente.datos_secop_abierto.dias_adicionados} días)"
        )

    informe.garantias = expediente.garantias_constituidas
    if expediente.supervisor:
        informe.firmas = (
            Firma(nombre=expediente.supervisor, rol="Supervisor(a) del contrato"),
            Firma(nombre="N/A", rol="Apoyo a la supervisión"),
        )
        informe.elaboro = f"Elaboró: {expediente.supervisor} – Supervisor"

    forma_pago = extras.get("forma_pago")
    if isinstance(forma_pago, str) and forma_pago:
        informe.forma_pago = Campo(forma_pago, origen_condiciones)
    clasificacion = extras.get("clasificacion")
    if isinstance(clasificacion, Clasificacion):
        informe.clasificacion = clasificacion
    informe.numero_informe = Campo("01")

    if expediente.facturas:
        ordenadas = sorted(
            expediente.facturas,
            key=lambda f: (f.fecha or date.max, f.numero),
        )
        registros = tuple(
            RegistroFinanciero(
                fecha=f.fecha,
                numero_factura=f.numero,
                valor_facturado=f.valor,
            )
            for f in ordenadas
        )
        informe.avance_financiero = recalcular_avance(registros, valor_actual)

    if expediente.aportes_seguridad_social:
        informe.seguridad_social = expediente.aportes_seguridad_social

    soportes = _soportes_ordenados(expediente)
    for soporte in soportes:
        if (
            not informe.periodo_informe.diligenciado
            and soporte.periodo_desde is not None
            and soporte.periodo_hasta is not None
        ):
            informe.periodo_informe = Campo(
                periodo_en_texto(soporte.periodo_desde, soporte.periodo_hasta),
                soporte.origen,
            )
        if not informe.constancia_firma and soporte.fecha is not None and soporte.tipo_documento in (
            TipoDocumento.ACTA_RECIBO,
            TipoDocumento.INFORME_CONTRATISTA,
        ):
            informe.constancia_firma = (
                f"Para constancia se firma a los {fecha_en_palabras(soporte.fecha)}."
            )

    observaciones = [s.observaciones.strip() for s in soportes if s.observaciones.strip()]
    if observaciones:
        informe.observaciones = "\n".join(observaciones)

    items_siga = [item for s in soportes for item in s.items_siga]
    if items_siga:
        informe.obligaciones_siga = tuple(dict.fromkeys(items_siga))
    else:
        informe.obligaciones_siga = ()

    informe.antecedentes_verificados = _antecedentes_para_informe(expediente)

    obligaciones_base = tuple(
        Obligacion(
            numero=obligacion.numero,
            texto=obligacion.texto,
            grupo=obligacion.grupo,
            actividad=obligacion.actividad,
            evidencia=obligacion.evidencia,
            origen=obligacion.origen,
        )
        for obligacion in expediente.obligaciones
    )
    informe.obligaciones = enriquecer_obligaciones(expediente, obligaciones_base)
    return completar_borrador(expediente, informe, fecha_corte or date.today())


def _origen_primero(expediente: Expediente, *tipos: str) -> Origen | None:
    for tipo in tipos:
        for documento in expediente.documentos:
            if documento.tipo.value == tipo:
                return Origen(documento.nombre)
    return None


class ServicioAnalisis:
    """Ejecuta el análisis completo de un expediente."""

    def __init__(
        self,
        fuentes_precio: tuple[object, ...] = (),
        fuente_ipc: object | None = None,
        asistente: object | None = None,
        repositorio: object | None = None,
        umbrales: Umbrales | None = None,
        items_a_contrastar: int = 5,
        fuente_secop_abierto: FuenteSecopAbierto | None = None,
        lector_vision: LectorPolizaVision | None = None,
    ) -> None:
        self.fuentes_precio = fuentes_precio
        self.fuente_ipc = fuente_ipc
        self.asistente = asistente
        self.repositorio = repositorio
        self.umbrales = umbrales or Umbrales()
        self.items_a_contrastar = items_a_contrastar
        self.fuente_secop_abierto = fuente_secop_abierto
        self.lector_vision = lector_vision

    # ------------------------------------------------------------------ análisis

    def analizar(
        self,
        clasificados: tuple[DocumentoClasificado, ...],
        fecha_analisis: date | None = None,
        informe_previo: InformeSupervision | None = None,
    ) -> ResultadoAnalisis:
        expediente, extras = construir_expediente(clasificados)
        consultas: list[ConsultaExterna] = []
        self._reforzar_polizas_local(clasificados, expediente, extras)
        self._respaldo_vision_polizas(clasificados, expediente, extras, consultas)
        falla_secop = self._consultar_secop_abierto(expediente, extras, consultas)
        informe = informe_previo or precargar_informe(
            expediente, extras, fecha_corte=fecha_analisis or date.today()
        )
        textos = {c.documento.nombre: c.documento.paginas for c in clasificados}

        referencias, sin_respuesta = self._consultar_precios(expediente, consultas)
        if falla_secop:
            sin_respuesta = sin_respuesta + (falla_secop,)
        ipc, falla_ipc = self._consultar_ipc(
            expediente, fecha_analisis or date.today(), consultas
        )
        if falla_ipc:
            sin_respuesta = sin_respuesta + (falla_ipc,)
        sin_respuesta = tuple(dict.fromkeys(sin_respuesta))

        contexto = ContextoAnalisis(
            expediente=expediente,
            informe=informe,
            referencias=referencias,
            textos=textos,
            ipc=ipc,
            # El registro reemplaza aquí a la lista de texto: así PR-10 informa con el
            # rótulo legible y el mensaje crudo de la librería de red no llega al documento.
            consultas_externas=tuple(consultas),
            fecha_analisis=fecha_analisis or date.today(),
            umbrales=self.umbrales,
        )
        hallazgos = evaluar(contexto)

        disponible = bool(getattr(self.asistente, "disponible", False))
        sintesis = ""
        if disponible:
            adicionales, sintesis = self._consultar_asistente(
                expediente, hallazgos, consultas
            )
            hallazgos = hallazgos + adicionales

        return ResultadoAnalisis(
            expediente=expediente,
            informe=informe,
            hallazgos=hallazgos,
            sintesis=sintesis,
            fuentes_sin_respuesta=sin_respuesta,
            asistente_disponible=disponible,
            referencias=referencias,
            consultas=tuple(consultas),
        )

    def _reforzar_polizas_local(
        self,
        clasificados: tuple[DocumentoClasificado, ...],
        expediente: Expediente,
        extras: dict[str, object],
    ) -> None:
        """Ejecuta pasada 2 100 % local (OpenCV + Windows OCR + QR) cuando la pasada 1 deja huecos."""
        docs_poliza = [
            c.documento
            for c in clasificados
            if c.tipo in (TipoDocumento.POLIZA, TipoDocumento.APROBACION_GARANTIA)
            and c.documento.ruta
            and (
                c.documento.metadatos.get("paginas_en_imagen")
                or c.documento.metadatos.get("es_imagen") == "true"
            )
        ]
        if not docs_poliza:
            return

        total_declarado = extras.get("total_asegurado_poliza")
        total_dec = total_declarado if isinstance(total_declarado, Decimal) else None
        base = (
            expediente.garantias_constituidas[0]
            if expediente.garantias_constituidas
            else None
        )
        adiciones_valores = tuple(
            m.valor for m in expediente.modificaciones if m.valor is not None and m.valor > 0
        )
        valor_vigente = valor_actual_contrato(expediente.valor_adjudicado, adiciones_valores)
        reforzada, total_ref = reforzar_extraccion_poliza_con_pasada2(
            docs_poliza,
            base,
            total_dec,
            valor_contrato=valor_vigente,
            garantias_exigidas=expediente.garantias_exigidas,
        )
        if total_ref is not None and total_dec is None:
            extras["total_asegurado_poliza"] = total_ref
            total_dec = total_ref
        if reforzada is None:
            return

        fusionadas = (
            fusionar_garantias(expediente.garantias_constituidas, (reforzada,))
            if expediente.garantias_constituidas
            else (reforzada,)
        )
        expediente.garantias_constituidas = tuple(
            validar_extraccion_poliza(
                g,
                valor_contrato=valor_vigente,
                garantias_exigidas=expediente.garantias_exigidas,
                total_declarado=total_dec,
            )
            for g in fusionadas
        )

    def _respaldo_vision_polizas(
        self,
        clasificados: tuple[DocumentoClasificado, ...],
        expediente: Expediente,
        extras: dict[str, object],
        consultas: list[ConsultaExterna],
    ) -> None:
        """Usa visión multimodal solo cuando el OCR dejó campos clave vacíos o por confirmar."""
        if self.lector_vision is None or not getattr(self.lector_vision, "disponible", False):
            return
        if not expediente.garantias_constituidas or not any(
            garantia_necesita_respaldo_vision(g) for g in expediente.garantias_constituidas
        ):
            return
        docs_poliza = [
            c.documento
            for c in clasificados
            if c.tipo is TipoDocumento.POLIZA
            and c.documento.ruta
            and (
                c.documento.metadatos.get("paginas_en_imagen")
                or c.documento.metadatos.get("es_imagen") == "true"
            )
        ]
        if not docs_poliza:
            return

        from app.adaptadores.extractores import renderizar_pagina_imagen

        nombre_lector = getattr(self.lector_vision, "nombre", "Visión multimodal")
        total_declarado = extras.get("total_asegurado_poliza")
        total_dec = total_declarado if isinstance(total_declarado, Decimal) else None
        for doc in docs_poliza:
            imagenes: list[bytes] = []
            max_paginas = 1 if doc.metadatos.get("es_imagen") == "true" else min(2, doc.total_paginas)
            for pagina in range(1, max_paginas + 1):
                try:
                    imagenes.append(renderizar_pagina_imagen(doc.ruta, pagina=pagina, escala=2.0))
                except Exception:
                    continue
            if not imagenes:
                continue
            try:
                datos_vision = self.lector_vision.leer_caratula(imagenes, doc.nombre)
            except AsistenteNoDisponible as error:
                consultas.append(
                    ConsultaExterna(
                        fuente=nombre_lector,
                        criterio=doc.nombre,
                        momento=_ahora(),
                        estado=EstadoConsulta.SIN_RESPUESTA,
                        motivo=MotivoFallo.DESCONOCIDO,
                        detalle=str(error),
                    )
                )
                continue
            garantia_ia, total_ia = construir_garantia_desde_vision(
                datos_vision,
                garantia_base=expediente.garantias_constituidas[0],
            )
            consultas.append(_respondida(nombre_lector, doc.nombre, len(garantia_ia.amparos) or 1))
            expediente.garantias_constituidas = fusionar_garantias(
                expediente.garantias_constituidas,
                (garantia_ia,),
            )
            expediente.garantias_constituidas = tuple(
                validar_extraccion_poliza(
                    g,
                    valor_contrato=expediente.valor_adjudicado,
                    garantias_exigidas=expediente.garantias_exigidas,
                    total_declarado=total_ia or total_dec,
                )
                for g in expediente.garantias_constituidas
            )

    def _consultar_secop_abierto(
        self,
        expediente: Expediente,
        extras: dict[str, object],
        consultas: list[ConsultaExterna],
    ) -> str:
        nombre = getattr(self.fuente_secop_abierto, "nombre", NOMBRE_SECOP)
        if self.fuente_secop_abierto is None:
            consultas.append(
                _no_consultada(NOMBRE_SECOP, MotivoFallo.DESHABILITADA)
            )
            return ""
        id_contrato = expediente.numero_contrato or (
            expediente.identificador_secop
            if expediente.identificador_secop.startswith("CO1.PCCNTR")
            else ""
        )
        numero_proceso = expediente.numero_proceso
        if not id_contrato and not numero_proceso:
            # Antes se devolvía en silencio: el expediente quedaba sin datos públicos y
            # nadie podía distinguirlo de una consulta que sí se hizo y no encontró nada.
            consultas.append(_no_consultada(nombre, MotivoFallo.SIN_IDENTIFICADOR))
            return ""
        try:
            datos = self.fuente_secop_abierto.consultar(
                id_contrato=id_contrato,
                numero_proceso=numero_proceso,
                nit_contratista=expediente.nit_adjudicatario,
            )
        except FuenteNoDisponible as error:
            consultas.append(_de_la_caida(nombre, error))
            return str(error)
        consultas.extend(datos.consultas)
        enriquecer_con_secop(expediente, datos, extras)
        return ""

    # ------------------------------------------------------------------ precios

    def _consultar_precios(
        self, expediente: Expediente, registro: list[ConsultaExterna]
    ) -> tuple[dict[int, tuple[PrecioReferencia, ...]], tuple[str, ...]]:
        referencias: dict[int, tuple[PrecioReferencia, ...]] = {}
        sin_respuesta: list[str] = []
        if not self.fuentes_precio:
            return referencias, ()

        del_proceso: list[tuple[int, ConsultaPrecio]] = [
            (
                REFERENCIA_PROCESO,
                ConsultaPrecio(
                    descripcion=expediente.objeto,
                    unspsc=expediente.unspsc[0] if expediente.unspsc else None,
                ),
            )
        ]
        por_item: list[tuple[int, ConsultaPrecio]] = [
            (
                item.numero,
                ConsultaPrecio(
                    descripcion=item.descripcion,
                    unspsc=item.unspsc,
                    unidad=item.unidad,
                ),
            )
            for item in self._items_prioritarios(expediente.items)
        ]

        for fuente in self.fuentes_precio:
            nombre = getattr(fuente, "nombre", "Fuente de precios")
            alcance = getattr(fuente, "alcance", ALCANCE_PROCESO)
            consultas = del_proceso if alcance == ALCANCE_PROCESO else por_item
            fallo = False
            preguntadas = 0
            encontradas_totales = 0
            for numero, consulta in consultas:
                if fallo:
                    break
                preguntadas += 1
                try:
                    encontradas = fuente.buscar(consulta)
                except FuenteNoDisponible as error:
                    sin_respuesta.append(str(error))
                    registro.append(
                        _de_la_caida(nombre, error, _criterio_de(consulta))
                    )
                    fallo = True
                    continue
                encontradas_totales += len(encontradas)
                if encontradas:
                    referencias[numero] = referencias.get(numero, ()) + tuple(encontradas)
            if fallo:
                # Se dejó de insistir contra una fuente caída, así que queda constancia de
                # cuántas consultas de esa fuente no se llegaron a hacer.
                pendientes = len(consultas) - preguntadas
                if pendientes:
                    registro.append(
                        _no_consultada(
                            nombre,
                            MotivoFallo.SIN_CONEXION,
                            criterio=f"{pendientes} consultas pendientes tras el fallo",
                        )
                    )
                continue
            registro.append(
                _respondida(
                    nombre,
                    f"{preguntadas} consultas de alcance {alcance}",
                    encontradas_totales,
                )
            )
        return referencias, tuple(dict.fromkeys(sin_respuesta))

    def _items_prioritarios(self, items: tuple[ItemPrecio, ...]) -> tuple[ItemPrecio, ...]:
        """Ítems que más pesan en el presupuesto, que son los que vale la pena contrastar."""

        def peso(item: ItemPrecio) -> Decimal:
            if item.promedio_declarado is not None:
                return item.promedio_declarado
            if item.cotizaciones:
                return max(c.valor for c in item.cotizaciones)
            return Decimal(0)

        ordenados = sorted(items, key=peso, reverse=True)
        return tuple(ordenados[: self.items_a_contrastar])

    def _consultar_ipc(
        self, expediente: Expediente, fecha: date, consultas: list[ConsultaExterna]
    ) -> tuple[dict[str, Decimal], str]:
        if self.fuente_ipc is None:
            consultas.append(_no_consultada(NOMBRE_IPC, MotivoFallo.DESHABILITADA))
            return {}, ""
        nombre = getattr(self.fuente_ipc, "nombre", NOMBRE_IPC)
        fechas = [
            cotizacion.fecha
            for item in expediente.items
            for cotizacion in item.cotizaciones
            if cotizacion.fecha is not None
        ]
        if not fechas:
            # Sin cotización fechada no hay rango que pedir: se deja constancia de que no se
            # consultó, que no es lo mismo que haberlo consultado sin resultado.
            consultas.append(_no_consultada(nombre, MotivoFallo.SIN_IDENTIFICADOR))
            return {}, ""
        desde = min(fechas)
        criterio = f"{desde.year}-{desde.month:02d} a {fecha.year}-{fecha.month:02d}"
        try:
            serie = self.fuente_ipc.serie(
                f"{desde.year}-{desde.month:02d}", f"{fecha.year}-{fecha.month:02d}"
            )
        except FuenteNoDisponible as error:
            consultas.append(_de_la_caida(nombre, error, criterio))
            return {}, str(error)
        consultas.append(_respondida(nombre, criterio, len(serie)))
        return serie, ""

    # ------------------------------------------------------------------ asistente

    def _consultar_asistente(
        self,
        expediente: Expediente,
        hallazgos: tuple[Hallazgo, ...],
        consultas: list[ConsultaExterna],
    ) -> tuple[tuple[Hallazgo, ...], str]:
        solicitud = SolicitudAnalisis(
            objeto=expediente.objeto,
            modalidad=expediente.modalidad.value,
            resumen_expediente=resumir_expediente(expediente),
            hallazgos_previos=tuple(f"{h.regla}: {h.titulo}" for h in hallazgos),
        )
        nombre = getattr(self.asistente, "nombre", "Asistente de análisis")
        try:
            adicionales = tuple(self.asistente.analizar(solicitud))
            sintesis = self.asistente.sintetizar(solicitud)
        except AsistenteNoDisponible as error:
            # Antes se devolvía en silencio: si el asistente se caía, nadie se enteraba y la
            # síntesis simplemente no aparecía.
            consultas.append(
                ConsultaExterna(
                    fuente=nombre,
                    momento=_ahora(),
                    estado=EstadoConsulta.SIN_RESPUESTA,
                    motivo=MotivoFallo.DESCONOCIDO,
                    detalle=str(error),
                )
            )
            return (), ""
        consultas.append(_respondida(nombre, "análisis y síntesis", len(adicionales)))
        return adicionales, sintesis


def resumir_expediente(expediente: Expediente, maximo_items: int = 30) -> str:
    """Resumen en texto del expediente, para entregárselo al asistente."""
    lineas = [
        f"Número del proceso: {expediente.numero_proceso}",
        f"Entidad: {expediente.entidad}",
        f"Modalidad: {expediente.modalidad.value}",
        f"Tipo de contrato: {expediente.tipo_contrato}",
        f"Presupuesto oficial: {formatear_pesos(expediente.presupuesto_oficial)}",
        f"Valor adjudicado: {formatear_pesos(expediente.valor_adjudicado)}",
        f"Adjudicatario: {expediente.adjudicatario} ({expediente.nit_adjudicatario})",
        f"Plazo: {expediente.plazo_dias} días",
        f"Lugar de ejecución: {expediente.lugar_ejecucion}",
        f"Ofertas recibidas: {expediente.ofertas_recibidas}",
        f"Proponentes evaluados: {len(expediente.proponentes)}",
        f"Documentos del expediente: {len(expediente.documentos)}",
        "",
        "Ítems del estudio de mercado:",
    ]
    for item in expediente.items[:maximo_items]:
        precios = ", ".join(
            f"{c.proveedor} {formatear_pesos(c.valor)}" for c in item.cotizaciones
        )
        lineas.append(
            f"- {item.numero}. {item.descripcion[:160]} | cantidad {item.cantidad} "
            f"{item.unidad} | {precios} | promedio declarado "
            f"{formatear_pesos(item.promedio_declarado)}"
        )
    if len(expediente.items) > maximo_items:
        lineas.append(f"- (y {len(expediente.items) - maximo_items} ítems más)")
    return "\n".join(lineas)
