"""Adaptador de Datos Abiertos del SECOP II (``datos.gov.co``).

Consulta los conjuntos públicos del portal Socrata para enriquecer el expediente con datos
del contrato, procedimiento, proponentes, garantías, facturas y modificaciones.

Reglas de veracidad:
* Si todos los puntos de consulta principales fallan por red, HTTP o formato inválido, se
  lanza ``FuenteNoDisponible``.
* Si un conjunto secundario devuelve cero filas o no está disponible, esa colección queda
  vacía; nunca se inventan valores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.dominio.modelos import (
    Amparo,
    ConsultaExterna,
    DatosPublicosSecop,
    EstadoConsulta,
    FacturaExpediente,
    Garantia,
    HitoCronograma,
    ModificacionContrato,
    Proponente,
    ProveedorSecop,
)
from app.dominio.normalizacion import a_decimal, clave_rotulo, colapsar_espacios, solo_digitos
from app.puertos.precios import FuenteNoDisponible

_VALORES_VACIOS = frozenset(
    {
        "",
        "no definido",
        "no aplica",
        "sin descripcion",
        "sin descripción",
        "none",
        "null",
    }
)


def _texto_limpio(valor: object) -> str:
    if valor is None:
        return ""
    texto = colapsar_espacios(str(valor))
    if texto.lower() in _VALORES_VACIOS:
        return ""
    return texto


def _fecha_socrata(valor: object) -> date | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    limpio = valor.strip()
    try:
        return datetime.fromisoformat(limpio.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _entero(valor: object, predeterminado: int = 0) -> int:
    texto = _texto_limpio(valor)
    if not texto:
        return predeterminado
    coincidencia = re.search(r"-?\d+", texto)
    if coincidencia is None:
        return predeterminado
    return int(coincidencia.group(0))


def _plazo_en_dias(valor: object, unidad: object = "") -> int | None:
    texto = _texto_limpio(valor)
    if not texto:
        return None
    coincidencia = re.search(r"\d+", texto)
    if coincidencia is None:
        return None
    cantidad = int(coincidencia.group(0))
    referencia = f"{texto} {_texto_limpio(unidad)}".lower()
    if "mes" in referencia:
        return cantidad * 30
    if "año" in referencia or "ano" in referencia:
        return cantidad * 365
    return cantidad


def _decimal_limpio(valor: object) -> Decimal | None:
    texto = _texto_limpio(valor)
    if not texto:
        return None
    return a_decimal(texto)


# Campos que este adaptador lee de cada conjunto. Se declaran aquí, y no en la prueba, para
# que el adaptador diga lo que necesita: la prueba de contrato marcada ``red`` compara esta
# declaración contra la cabecera ``X-SODA2-Fields`` del portal y así detecta que un conjunto
# dejó de publicar un campo antes de que el informe salga incompleto.
CAMPOS_REQUERIDOS: dict[str, frozenset[str]] = {
    "jbjy-vk9h": frozenset(
        {
            "id_contrato",
            "estado_contrato",
            "objeto_del_contrato",
            "descripcion_del_proceso",
            "tipo_de_contrato",
            "modalidad_de_contratacion",
            "fecha_de_firma",
            "fecha_de_inicio_del_contrato",
            "fecha_de_fin_del_contrato",
            "duraci_n_del_contrato",
            "valor_del_contrato",
            "valor_facturado",
            "valor_pagado",
            "dias_adicionados",
            "proveedor_adjudicado",
            "documento_proveedor",
            "nombre_representante_legal",
            "nombre_supervisor",
            "nombre_ordenador_del_gasto",
            "direcci_n_de_ejecuci_n_del_contrato",
            "ciudad",
            "departamento",
        }
    ),
    "p6dx-8zbt": frozenset(
        {
            "id_del_proceso",
            "referencia_del_proceso",
            "id_contrato",
            "estado_resumen",
            "descripci_n_del_procedimiento",
            "nombre_del_procedimiento",
            "tipo_de_contrato",
            "modalidad_de_contratacion",
            "precio_base",
            "respuestas_al_procedimiento",
            "id_adjudicacion",
            "nombre_del_proveedor",
            "nit_del_proveedor_adjudicado",
            "nombre_del_adjudicador",
            "valor_total_adjudicacion",
            "duracion",
            "unidad_de_duracion",
            "ciudad_entidad",
            "departamento_entidad",
            "fecha_de_publicacion_del",
            "fecha_de_publicacion_fase_3",
            "fecha_de_recepcion_de",
            "fecha_de_apertura_de_respuesta",
            "fecha_de_apertura_efectiva",
            "fecha_adjudicacion",
        }
    ),
    "hgi6-6wh3": frozenset({"id_procedimiento", "proveedor", "nit_proveedor"}),
    "gjp9-cutm": frozenset(
        {
            "id_contrato",
            "tipopoliza",
            "subtipopoliza",
            "aseguradora",
            "numeropoliza",
            "estado",
            "fechadecreacionpoliza",
            "fechafinpoliza",
            "valor",
        }
    ),
    "ibyt-yi2f": frozenset(
        {
            "id_contrato",
            "numero_de_factura",
            "radicado",
            "id_pago",
            "valor_total",
            "valor_a_pagar",
            "valor_neto",
            "fecha_factura",
            "fecha_de_entrega",
        }
    ),
    "cb9c-h8sn": frozenset({"id_contrato", "identificador", "tipo", "descripcion"}),
    "u8cx-r425": frozenset(
        {
            "id_contrato",
            "identificador_modificacion",
            "identificador",
            "numero_version",
            "proposito_modificacion",
            "estado_modificacion",
            "dias_extendidos",
            "valor_modificacion",
            "fecha_fin_contrato",
            "descripcion",
        }
    ),
    "qmzu-gj57": frozenset(
        {
            "nit",
            "nombre",
            "esta_activa",
            "tipo_empresa",
            "direccion",
            "telefono",
            "correo",
            "municipio",
            "departamento",
        }
    ),
}


def _estado_del_conjunto(sellos: list[ConsultaExterna]) -> EstadoConsulta:
    """Estado de los datos públicos a partir de lo que respondió cada conjunto.

    Un conjunto rezagado manda sobre uno confirmado: si cualquiera de los datos que se
    integraron viene de un corte viejo, el conjunto entero no puede presentarse como actual.
    """
    if any(sello.estado is EstadoConsulta.REZAGADO for sello in sellos):
        return EstadoConsulta.REZAGADO
    return EstadoConsulta.CONFIRMADO


@dataclass
class ClienteSecopAbierto:
    """Cliente HTTP para los conjuntos de Datos Abiertos del SECOP II en Socrata."""

    dominio: str = "www.datos.gov.co"
    token: str = ""
    tiempo_espera: float = 12.0
    dataset_contratos: str = "jbjy-vk9h"
    dataset_procesos: str = "p6dx-8zbt"
    dataset_proponentes: str = "hgi6-6wh3"
    dataset_garantias: str = "gjp9-cutm"
    dataset_facturas: str = "ibyt-yi2f"
    dataset_adiciones: str = "cb9c-h8sn"
    dataset_modificaciones: str = "u8cx-r425"
    dataset_proveedores: str = "qmzu-gj57"
    nombre: str = "SECOP II (datos abiertos)"
    # Transporte compartido. Se inyecta desde el arranque de la aplicación para que las ocho
    # consultas de un análisis reutilicen la conexión; si no llega, se crea uno propio.
    cliente: ClienteDatosAbiertos | None = None
    reintentos: int = 2
    ttl_cache: float = 21600.0
    dias_rezago: int = 15

    def _datos_abiertos(self) -> ClienteDatosAbiertos:
        if self.cliente is None:
            self.cliente = ClienteDatosAbiertos(
                dominio=self.dominio,
                token=self.token,
                tiempo_espera=self.tiempo_espera,
                reintentos=self.reintentos,
                ttl_cache=self.ttl_cache,
                dias_rezago=self.dias_rezago,
            )
        return self.cliente

    def cerrar(self) -> None:
        """Cierra el transporte propio. No toca un cliente que llegó inyectado."""
        if self.cliente is not None:
            self.cliente.cerrar()

    def _consultar_dataset(
        self,
        dataset: str,
        parametros: dict[str, str],
        sellos: list[ConsultaExterna],
    ) -> list[dict[str, Any]]:
        """Consulta un conjunto y deja el sello de la consulta, salga bien o mal."""
        try:
            respuesta = self._datos_abiertos().consultar(self.nombre, dataset, parametros)
        except FuenteNoDisponible as error:
            if error.consulta is not None:
                sellos.append(error.consulta)
            raise
        sellos.append(respuesta.consulta)
        return respuesta.filas

    def _consultar_secundario(
        self,
        dataset: str,
        parametros: dict[str, str],
        sellos: list[ConsultaExterna],
    ) -> list[dict[str, Any]]:
        try:
            return self._consultar_dataset(dataset, parametros, sellos)
        except FuenteNoDisponible:
            return []

    def consultar(
        self,
        id_contrato: str = "",
        numero_proceso: str = "",
        nit_contratista: str = "",
    ) -> DatosPublicosSecop:
        """Consulta el contrato, el proceso y sus conjuntos asociados en SECOP II."""
        contrato_id = _texto_limpio(id_contrato)
        proceso_ref = _texto_limpio(numero_proceso)
        if not contrato_id and not proceso_ref:
            raise FuenteNoDisponible(
                f"{self.nombre}: se requiere id_contrato o numero_proceso para consultar."
            )

        sellos: list[ConsultaExterna] = []
        intentos_principales = 0
        fallos_principales = 0
        ultimo_error: FuenteNoDisponible | None = None

        fila_contrato: dict[str, Any] | None = None
        if contrato_id:
            intentos_principales += 1
            try:
                filas = self._consultar_dataset(
                    self.dataset_contratos,
                    {"id_contrato": contrato_id, "$limit": "5"},
                    sellos,
                )
                fila_contrato = filas[0] if filas else None
            except FuenteNoDisponible as error:
                fallos_principales += 1
                ultimo_error = error

        fila_proceso: dict[str, Any] | None = None
        parametros_proceso: dict[str, str] = {"$limit": "5"}
        if proceso_ref:
            parametros_proceso["referencia_del_proceso"] = proceso_ref
        else:
            parametros_proceso["id_contrato"] = contrato_id
        intentos_principales += 1
        try:
            filas_proc = self._consultar_dataset(
                self.dataset_procesos, parametros_proceso, sellos
            )
            fila_proceso = filas_proc[0] if filas_proc else None
        except FuenteNoDisponible as error:
            fallos_principales += 1
            ultimo_error = error

        if fallos_principales == intentos_principales and ultimo_error is not None:
            raise ultimo_error

        if not contrato_id and fila_proceso is not None:
            contrato_id = _texto_limpio(fila_proceso.get("id_contrato"))
            if contrato_id and fila_contrato is None:
                filas = self._consultar_secundario(
                    self.dataset_contratos,
                    {"id_contrato": contrato_id, "$limit": "5"},
                    sellos,
                )
                fila_contrato = filas[0] if filas else None

        if fila_contrato is None and fila_proceso is None:
            return DatosPublicosSecop(
                id_contrato=contrato_id,
                numero_proceso=proceso_ref,
                consultado=False,
                estado=EstadoConsulta.SIN_COINCIDENCIA,
                consultas=tuple(sellos),
            )

        c = fila_contrato or {}
        p = fila_proceso or {}
        id_del_proceso = _texto_limpio(p.get("id_del_proceso"))
        contrato_efectivo = contrato_id or _texto_limpio(c.get("id_contrato"))

        proponentes = self._extraer_proponentes(id_del_proceso, sellos)
        garantias, garantias_rechazadas = self._extraer_garantias(contrato_efectivo, sellos)
        facturas = self._extraer_facturas(contrato_efectivo, sellos)
        modificaciones = self._extraer_modificaciones(contrato_efectivo, sellos)
        cronograma = self._extraer_cronograma(p)
        doc_contratista = _texto_limpio(
            c.get("documento_proveedor") or p.get("nit_del_proveedor_adjudicado")
        )
        proveedor_publico = self._extraer_proveedor(
            nit_contratista or doc_contratista, sellos
        )

        lugar = _texto_limpio(c.get("direcci_n_de_ejecuci_n_del_contrato"))
        if not lugar:
            ciudad = _texto_limpio(c.get("ciudad") or p.get("ciudad_entidad"))
            depto = _texto_limpio(c.get("departamento") or p.get("departamento_entidad"))
            lugar = ", ".join(parte for parte in (ciudad, depto) if parte)

        plazo = _plazo_en_dias(c.get("duraci_n_del_contrato"))
        if plazo is None:
            plazo = _plazo_en_dias(p.get("duracion"), p.get("unidad_de_duracion"))

        return DatosPublicosSecop(
            id_contrato=contrato_efectivo,
            numero_proceso=_texto_limpio(p.get("referencia_del_proceso")) or proceso_ref,
            estado_contrato=_texto_limpio(c.get("estado_contrato") or p.get("estado_resumen")),
            objeto=_texto_limpio(
                c.get("objeto_del_contrato")
                or c.get("descripcion_del_proceso")
                or p.get("descripci_n_del_procedimiento")
                or p.get("nombre_del_procedimiento")
            ),
            tipo_contrato=_texto_limpio(c.get("tipo_de_contrato") or p.get("tipo_de_contrato")),
            modalidad=_texto_limpio(
                c.get("modalidad_de_contratacion") or p.get("modalidad_de_contratacion")
            ),
            fecha_firma=_fecha_socrata(c.get("fecha_de_firma")),
            fecha_inicio=_fecha_socrata(c.get("fecha_de_inicio_del_contrato")),
            fecha_fin=_fecha_socrata(c.get("fecha_de_fin_del_contrato")),
            plazo_dias=plazo,
            valor_contrato=_decimal_limpio(
                c.get("valor_del_contrato") or p.get("valor_total_adjudicacion")
            ),
            valor_facturado=_decimal_limpio(c.get("valor_facturado")),
            valor_pagado=_decimal_limpio(c.get("valor_pagado")),
            dias_adicionados=_entero(c.get("dias_adicionados"), 0),
            contratista=_texto_limpio(
                c.get("proveedor_adjudicado") or p.get("nombre_del_proveedor")
            ),
            documento_contratista=doc_contratista,
            representante_legal=_texto_limpio(c.get("nombre_representante_legal")),
            supervisor=_texto_limpio(c.get("nombre_supervisor")),
            ordenador_gasto=_texto_limpio(
                c.get("nombre_ordenador_del_gasto") or p.get("nombre_del_adjudicador")
            ),
            lugar_ejecucion=lugar,
            presupuesto_oficial=_decimal_limpio(p.get("precio_base")),
            ofertas_recibidas=_entero(p.get("respuestas_al_procedimiento"), 0),
            id_adjudicacion=_texto_limpio(p.get("id_adjudicacion")),
            proponentes=proponentes,
            cronograma=cronograma,
            garantias=garantias,
            garantias_rechazadas=garantias_rechazadas,
            proveedor_publico=proveedor_publico,
            facturas=facturas,
            modificaciones=modificaciones,
            consultado=True,
            estado=_estado_del_conjunto(sellos),
            consultas=tuple(sellos),
        )

    def _extraer_cronograma(self, proceso: dict[str, Any]) -> tuple[HitoCronograma, ...]:
        campos = (
            ("Publicación del proceso", "fecha_de_publicacion_del"),
            ("Publicación fase 3", "fecha_de_publicacion_fase_3"),
            ("Presentación de ofertas", "fecha_de_recepcion_de"),
            ("Apertura de respuestas", "fecha_de_apertura_de_respuesta"),
            ("Apertura efectiva", "fecha_de_apertura_efectiva"),
            ("Adjudicación", "fecha_adjudicacion"),
        )
        hitos: list[HitoCronograma] = []
        for nombre, campo in campos:
            fecha = _fecha_socrata(proceso.get(campo))
            if fecha is not None:
                hitos.append(HitoCronograma(nombre=nombre, fecha=fecha))
        return tuple(hitos)

    def _extraer_proponentes(
        self, id_procedimiento: str, sellos: list[ConsultaExterna]
    ) -> tuple[Proponente, ...]:
        if not id_procedimiento:
            return ()
        filas = self._consultar_secundario(
            self.dataset_proponentes,
            {"id_procedimiento": id_procedimiento, "$limit": "50"},
            sellos,
        )
        resultado: list[Proponente] = []
        vistos: set[tuple[str, str | None]] = set()
        for fila in filas:
            nombre = _texto_limpio(fila.get("proveedor"))
            if not nombre:
                continue
            nit = _texto_limpio(fila.get("nit_proveedor")) or None
            clave = (nombre.upper(), nit)
            if clave in vistos:
                continue
            vistos.add(clave)
            resultado.append(Proponente(nombre=nombre, nit=nit))
        return tuple(resultado)

    def _extraer_garantias(
        self, id_contrato: str, sellos: list[ConsultaExterna]
    ) -> tuple[tuple[Garantia, ...], tuple[Garantia, ...]]:
        if not id_contrato:
            return (), ()
        # El sello se toma de la consulta que acaba de hacerse, para que cada póliza diga
        # contra qué conjunto y en qué momento se verificó.
        sello: ConsultaExterna | None = None
        try:
            filas = self._consultar_dataset(
                self.dataset_garantias,
                {"id_contrato": id_contrato, "$limit": "50"},
                sellos,
            )
            sello = sellos[-1]
        except FuenteNoDisponible:
            filas = []
        garantias: list[Garantia] = []
        rechazadas: list[Garantia] = []
        for fila in filas:
            titulo = (
                _texto_limpio(fila.get("tipopoliza"))
                or _texto_limpio(fila.get("subtipopoliza"))
                or "Garantía SECOP II"
            )
            aseguradora = _texto_limpio(fila.get("aseguradora"))
            numero_poliza = _texto_limpio(fila.get("numeropoliza"))
            estado = _texto_limpio(fila.get("estado"))
            fecha_exp = _fecha_socrata(
                fila.get("fechadecreacionpoliza") or fila.get("fecha_de_creacion")
            )
            fecha_fin = _fecha_socrata(fila.get("fechafinpoliza"))
            valor = _decimal_limpio(fila.get("valor"))
            nombre_amparo = _texto_limpio(fila.get("subtipopoliza")) or titulo
            amparos: tuple[Amparo, ...] = ()
            if nombre_amparo or fecha_fin or valor is not None:
                amparos = (
                    Amparo(
                        nombre=nombre_amparo,
                        desde=fecha_exp,
                        hasta=fecha_fin,
                        valor=valor,
                    ),
                )
            estado_clave = clave_rotulo(estado)
            es_rechazada = "RECHAZ" in estado_clave or "ANUL" in estado_clave
            item = Garantia(
                titulo=titulo,
                aseguradora=aseguradora,
                numero_poliza=numero_poliza,
                fecha_expedicion=fecha_exp,
                amparos=amparos,
                estado_verificacion_web=(
                    "rechazada_secop" if es_rechazada else "verificada_secop"
                ),
                fuente_verificacion=f"SECOP II ({self.dataset_garantias})",
                verificacion=sello,
            )
            if es_rechazada:
                rechazadas.append(item)
            else:
                garantias.append(item)
        return tuple(garantias), tuple(rechazadas)

    def _extraer_proveedor(
        self, nit_contratista: str, sellos: list[ConsultaExterna]
    ) -> ProveedorSecop | None:
        base = solo_digitos(nit_contratista.partition("-")[0])
        if not base:
            return None
        filas = self._consultar_secundario(
            self.dataset_proveedores, {"nit": base, "$limit": "5"}, sellos
        )
        if not filas:
            return None
        fila = filas[0]
        esta_activa = clave_rotulo(_texto_limpio(fila.get("esta_activa")))
        activo = True if esta_activa == "SI" else (False if esta_activa == "NO" else None)
        return ProveedorSecop(
            nit=_texto_limpio(fila.get("nit")) or base,
            nombre=_texto_limpio(fila.get("nombre")),
            activo=activo,
            tipo_empresa=_texto_limpio(fila.get("tipo_empresa")),
            direccion=_texto_limpio(fila.get("direccion")),
            telefono=_texto_limpio(fila.get("telefono")),
            correo=_texto_limpio(fila.get("correo")),
            municipio=_texto_limpio(fila.get("municipio")),
            departamento=_texto_limpio(fila.get("departamento")),
        )

    def _extraer_facturas(
        self, id_contrato: str, sellos: list[ConsultaExterna]
    ) -> tuple[FacturaExpediente, ...]:
        if not id_contrato:
            return ()
        filas = self._consultar_secundario(
            self.dataset_facturas, {"id_contrato": id_contrato, "$limit": "100"}, sellos
        )
        facturas: list[FacturaExpediente] = []
        for fila in filas:
            numero = (
                _texto_limpio(fila.get("numero_de_factura"))
                or _texto_limpio(fila.get("radicado"))
                or _texto_limpio(fila.get("id_pago"))
            )
            valor = _decimal_limpio(
                fila.get("valor_total") or fila.get("valor_a_pagar") or fila.get("valor_neto")
            )
            if not numero and valor is None:
                continue
            fecha = _fecha_socrata(fila.get("fecha_factura") or fila.get("fecha_de_entrega"))
            facturas.append(FacturaExpediente(numero=numero, fecha=fecha, valor=valor))
        return tuple(facturas)

    def _extraer_modificaciones(
        self, id_contrato: str, sellos: list[ConsultaExterna]
    ) -> tuple[ModificacionContrato, ...]:
        if not id_contrato:
            return ()
        modificaciones: list[ModificacionContrato] = []
        vistos: set[tuple[str, str, int, Decimal | None, str]] = set()

        for fila in self._consultar_secundario(
            self.dataset_adiciones, {"id_contrato": id_contrato, "$limit": "50"}, sellos
        ):
            mod = ModificacionContrato(
                numero=_texto_limpio(fila.get("identificador")),
                tipo=_texto_limpio(fila.get("tipo")),
                justificacion=_texto_limpio(fila.get("descripcion")),
            )
            clave = (mod.numero, mod.tipo, mod.dias, mod.valor, mod.justificacion)
            if any(clave) and clave not in vistos:
                vistos.add(clave)
                modificaciones.append(mod)

        for fila in self._consultar_secundario(
            self.dataset_modificaciones,
            {"id_contrato": id_contrato, "$limit": "50"},
            sellos,
        ):
            mod = ModificacionContrato(
                numero=_texto_limpio(
                    fila.get("identificador_modificacion")
                    or fila.get("identificador")
                    or fila.get("numero_version")
                ),
                tipo=_texto_limpio(
                    fila.get("proposito_modificacion") or fila.get("estado_modificacion")
                ),
                dias=_entero(fila.get("dias_extendidos"), 0),
                valor=_decimal_limpio(fila.get("valor_modificacion")),
                nueva_fecha_terminacion=_fecha_socrata(fila.get("fecha_fin_contrato")),
                justificacion=_texto_limpio(fila.get("descripcion")),
            )
            clave = (mod.numero, mod.tipo, mod.dias, mod.valor, mod.justificacion)
            if any(clave) and clave not in vistos:
                vistos.add(clave)
                modificaciones.append(mod)

        return tuple(modificaciones)
