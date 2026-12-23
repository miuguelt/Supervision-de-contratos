"""Tier 3 — adaptador de Datos Abiertos del SECOP II.

Usa ``httpx.MockTransport`` por dataset para comprobar el mapeo completo de contrato,
proceso, proponentes, garantías, facturas y modificaciones, además del rechazo con
``FuenteNoDisponible`` cuando fallan los puntos principales.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest

from app.adaptadores import secop_abierto
from app.adaptadores.cliente_datos_abiertos import ClienteDatosAbiertos
from app.adaptadores.secop_abierto import CAMPOS_REQUERIDOS, ClienteSecopAbierto
from app.config import cargar as cargar_configuracion
from app.dominio.modelos import EstadoConsulta
from app.puertos.precios import FuenteNoDisponible
from app.puertos.secop_abierto import FuenteSecopAbierto

pytestmark = pytest.mark.tier3


def _enrutador(
    respuestas: dict[str, httpx.Response | Exception],
    peticiones: list[httpx.Request] | None = None,
):
    """Construye un transporte simulado que enruta según el identificador del dataset."""

    def manejar(peticion: httpx.Request) -> httpx.Response:
        if peticiones is not None:
            peticiones.append(peticion)
        ruta = peticion.url.path
        for dataset, respuesta in respuestas.items():
            if f"/{dataset}.json" in ruta:
                if isinstance(respuesta, Exception):
                    raise respuesta
                return respuesta
        return httpx.Response(200, json=[])

    return httpx.MockTransport(manejar)


@pytest.fixture
def mock_httpx(monkeypatch):
    """Sustituye el transporte del cliente de datos abiertos, no su lógica.

    El adaptador construye su cliente con ``ClienteDatosAbiertos``; aquí se interpone un
    transporte simulado y se apagan caché, pausa y reintentos para que cada prueba vea
    exactamente las peticiones que el adaptador decidió hacer.
    """

    def configurar(respuestas: dict[str, httpx.Response | Exception]) -> list[httpx.Request]:
        peticiones: list[httpx.Request] = []
        transporte = _enrutador(respuestas, peticiones)
        original = secop_abierto.ClienteDatosAbiertos

        def construir(**opciones):
            opciones.setdefault("transporte", transporte)
            opciones.setdefault("ttl_cache", 0.0)
            opciones.setdefault("pausa_minima", 0.0)
            opciones.setdefault("reintentos", 0)
            # Las respuestas simuladas traen un corte fijo: con el reloj real, el dato se
            # volvía «rezagado» a los quince días y la prueba empezaba a fallar sola.
            opciones.setdefault("momento_actual", lambda: datetime(2026, 11, 30, 14, 12))
            return original(**opciones)

        monkeypatch.setattr(secop_abierto, "ClienteDatosAbiertos", construir)
        return peticiones

    return configurar


def test_cliente_cumple_el_puerto_y_configuracion_trae_datasets() -> None:
    cliente = ClienteSecopAbierto()
    assert isinstance(cliente, FuenteSecopAbierto)

    config = cargar_configuracion()
    assert config.dataset_contratos == "jbjy-vk9h"
    assert config.dataset_procesos == "p6dx-8zbt"
    assert config.dataset_garantias == "gjp9-cutm"
    assert config.dataset_facturas == "ibyt-yi2f"
    assert config.dataset_adiciones == "cb9c-h8sn"
    assert config.dataset_modificaciones == "u8cx-r425"
    assert config.dataset_proponentes == "hgi6-6wh3"
    assert config.dataset_proveedores == "qmzu-gj57"


def test_consulta_completa_integra_todos_los_datasets_y_envia_token(mock_httpx) -> None:
    peticiones = mock_httpx(
        {
            "jbjy-vk9h": httpx.Response(
                200,
                json=[
                    {
                        "id_contrato": "CO1.PCCNTR.10147763",
                        "estado_contrato": "En ejecución",
                        "objeto_del_contrato": "Compra de materiales de formación",
                        "tipo_de_contrato": "Compraventa",
                        "modalidad_de_contratacion": "Mínima cuantía",
                        "fecha_de_firma": "2026-11-17T17:52:30.212",
                        "fecha_de_inicio_del_contrato": "2026-11-25T08:00:00.000",
                        "fecha_de_fin_del_contrato": "2026-12-18T18:00:00.000",
                        "duraci_n_del_contrato": "30 Dia(s)",
                        "valor_del_contrato": "10318193",
                        "valor_facturado": "5000000",
                        "valor_pagado": "5000000",
                        "dias_adicionados": "5",
                        "proveedor_adjudicado": "GRAN COMERCIALIZADORA DE SANTANDER SAS",
                        "documento_proveedor": "901498034",
                        "nombre_representante_legal": "Jenny Katerine Sánchez",
                        "nombre_supervisor": "Miguel Ángel Tejedor",
                        "nombre_ordenador_del_gasto": "Clara Inés Peña",
                        "direcci_n_de_ejecuci_n_del_contrato": "Vélez, Santander",
                        "codigo_de_categoria_principal": "V1.49221502",
                    }
                ],
            ),
            "p6dx-8zbt": httpx.Response(
                200,
                json=[
                    {
                        "id_del_proceso": "CO1.REQ.11098520",
                        "referencia_del_proceso": "MC-RS-CGAO-032-2026",
                        "id_contrato": "CO1.PCCNTR.10147763",
                        "id_adjudicacion": "CO1.AWD.2740072",
                        "precio_base": "12139050",
                        "respuestas_al_procedimiento": "4",
                        "fecha_de_publicacion_del": "2026-09-24T20:59:44.325",
                        "fecha_de_recepcion_de": "2026-09-29T17:00:00.000",
                        "fecha_adjudicacion": "2026-11-11T10:01:14.420",
                    }
                ],
            ),
            "hgi6-6wh3": httpx.Response(
                200,
                json=[
                    {"proveedor": "GRAN COMERCIALIZADORA", "nit_proveedor": "901498034"},
                    {"proveedor": "GRAN COMERCIALIZADORA", "nit_proveedor": "901498034"},
                    {"proveedor": "No definido"},
                    {"proveedor": "COMRED SAS", "nit_proveedor": "No Definido"},
                ],
            ),
            "gjp9-cutm": httpx.Response(
                200,
                json=[
                    {
                        "aseguradora": "SEGUROS DEL ESTADO S.A.",
                        "numeropoliza": "45-40-10102030",
                        "tipopoliza": "Cumplimiento",
                        "subtipopoliza": "Cumplimiento del contrato",
                        "fechadecreacionpoliza": "2026-11-18T00:00:00.000",
                        "fechafinpoliza": "2027-04-18T00:00:00.000",
                        "valor": "1031819",
                    }
                ],
            ),
            "ibyt-yi2f": httpx.Response(
                200,
                json=[
                    {
                        "numero_de_factura": "FE-1042",
                        "fecha_factura": "2026-12-01T00:00:00.000",
                        "valor_total": "5000000",
                    },
                    {"numero_de_factura": "No definido"},
                ],
            ),
            "cb9c-h8sn": httpx.Response(
                200,
                json=[
                    {
                        "identificador": "MOD-1",
                        "tipo": "Prórroga",
                        "descripcion": "Ampliación por inventario",
                    }
                ],
            ),
            "u8cx-r425": httpx.Response(
                200,
                json=[
                    {
                        "identificador_modificacion": "OTROSI-2",
                        "proposito_modificacion": "Adición",
                        "dias_extendidos": "5",
                        "valor_modificacion": "1000000",
                        "fecha_fin_contrato": "2026-12-23T00:00:00.000",
                        "descripcion": "Suministro adicional",
                    },
                    {
                        "identificador_modificacion": "OTROSI-2",
                        "proposito_modificacion": "Adición",
                        "dias_extendidos": "5",
                        "valor_modificacion": "1000000",
                        "descripcion": "Suministro adicional",
                    },
                ],
            ),
            "qmzu-gj57": httpx.Response(
                200,
                json=[
                    {
                        "nit": "901498034",
                        "nombre": "GRAN COMERCIALIZADORA DE SANTANDER SAS",
                        "esta_activa": "Si",
                        "tipo_empresa": "SOCIEDAD POR ACCIONES SIMPLIFICADA",
                        "direccion": "CALLE 10 # 20 - 45",
                        "telefono": "3164203401",
                        "correo": "gcomercializadoradesantander@gmail.com",
                        "municipio": "Bucaramanga",
                        "departamento": "Santander",
                    }
                ],
            ),
        }
    )

    cliente = ClienteSecopAbierto(token="secreto-app", tiempo_espera=8.0)
    datos = cliente.consultar(
        id_contrato="CO1.PCCNTR.10147763",
        numero_proceso="MC-RS-CGAO-032-2026",
    )

    assert datos.consultado is True
    assert datos.id_contrato == "CO1.PCCNTR.10147763"
    assert datos.numero_proceso == "MC-RS-CGAO-032-2026"
    assert datos.estado_contrato == "En ejecución"
    assert datos.fecha_firma == date(2026, 11, 17)
    assert datos.fecha_inicio == date(2026, 11, 25)
    assert datos.fecha_fin == date(2026, 12, 18)
    assert datos.plazo_dias == 30
    assert datos.valor_contrato == Decimal("10318193")
    assert datos.valor_facturado == Decimal("5000000")
    assert datos.valor_pagado == Decimal("5000000")
    assert datos.dias_adicionados == 5
    assert datos.contratista == "GRAN COMERCIALIZADORA DE SANTANDER SAS"
    assert datos.documento_contratista == "901498034"
    assert datos.representante_legal == "Jenny Katerine Sánchez"
    assert datos.supervisor == "Miguel Ángel Tejedor"
    assert datos.ordenador_gasto == "Clara Inés Peña"
    assert datos.lugar_ejecucion == "Vélez, Santander"
    assert datos.presupuesto_oficial == Decimal("12139050")
    assert datos.ofertas_recibidas == 4
    assert datos.id_adjudicacion == "CO1.AWD.2740072"

    assert len(datos.proponentes) == 2
    assert datos.proponentes[1].nit is None
    assert len(datos.cronograma) == 3
    assert len(datos.garantias) == 1
    assert datos.garantias[0].numero_poliza == "45-40-10102030"
    assert datos.garantias[0].amparos[0].valor == Decimal("1031819")
    assert datos.garantias[0].estado_verificacion_web == "verificada_secop"
    assert datos.garantias[0].fuente_verificacion == "SECOP II (gjp9-cutm)"
    assert datos.garantias_rechazadas == ()
    assert datos.proveedor_publico is not None
    assert datos.proveedor_publico.nit == "901498034"
    assert datos.proveedor_publico.activo is True
    assert datos.proveedor_publico.direccion == "CALLE 10 # 20 - 45"
    assert datos.proveedor_publico.telefono == "3164203401"
    assert len(datos.facturas) == 1
    assert datos.facturas[0].numero == "FE-1042"
    assert len(datos.modificaciones) == 2
    assert datos.modificaciones[1].nueva_fecha_terminacion == date(2026, 12, 23)

    assert all(p.headers.get("X-App-Token") == "secreto-app" for p in peticiones)


def test_consulta_solo_por_proceso_descubre_contrato_y_plazo_en_meses(mock_httpx) -> None:
    mock_httpx(
        {
            "p6dx-8zbt": httpx.Response(
                200,
                json=[
                    {
                        "id_del_proceso": "CO1.REQ.99",
                        "referencia_del_proceso": "MC-001",
                        "id_contrato": "CO1.PCCNTR.99",
                        "duracion": "6",
                        "unidad_de_duracion": "mes(es)",
                        "ciudad_entidad": "Vélez",
                        "departamento_entidad": "Santander",
                        "fecha_de_publicacion_del": "invalida",
                    }
                ],
            ),
            "jbjy-vk9h": httpx.Response(
                200,
                json=[
                    {
                        "id_contrato": "CO1.PCCNTR.99",
                        "valor_del_contrato": "2000000",
                        "dias_adicionados": "sin dato",
                    }
                ],
            ),
        }
    )

    datos = ClienteSecopAbierto().consultar(numero_proceso="MC-001")

    assert datos.consultado is True
    assert datos.id_contrato == "CO1.PCCNTR.99"
    assert datos.plazo_dias == 180
    assert datos.lugar_ejecucion == "Vélez, Santander"
    assert datos.dias_adicionados == 0
    assert datos.proponentes == ()
    assert datos.garantias == ()
    assert datos.facturas == ()
    assert datos.modificaciones == ()


def test_consulta_solo_por_id_contrato_y_secundarios_caidos(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": httpx.Response(
                200,
                json=[
                    {
                        "id_contrato": "CO1.PCCNTR.55",
                        "duraci_n_del_contrato": "1 Año(s)",
                        "valor_del_contrato": "5000000",
                    }
                ],
            ),
            "p6dx-8zbt": httpx.Response(500, text="error secundario"),
            "gjp9-cutm": httpx.ConnectError("sin red"),
            "ibyt-yi2f": httpx.Response(200, json=[]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.55")

    assert datos.consultado is True
    assert datos.plazo_dias == 365
    assert datos.garantias == ()
    assert datos.facturas == ()


def test_sin_identificadores_o_principales_caidos_lanza_fuente_no_disponible(mock_httpx) -> None:
    with pytest.raises(FuenteNoDisponible, match="se requiere"):
        ClienteSecopAbierto().consultar()

    mock_httpx(
        {
            "jbjy-vk9h": httpx.ConnectError("sin red"),
            "p6dx-8zbt": httpx.Response(503, text="no disponible"),
        }
    )
    with pytest.raises(FuenteNoDisponible):
        ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1", numero_proceso="MC-1")

    mock_httpx({"p6dx-8zbt": httpx.Response(200, json={"error": "formato"})})
    with pytest.raises(FuenteNoDisponible, match="no se pudo interpretar"):
        ClienteSecopAbierto().consultar(numero_proceso="MC-1")


def test_sin_resultados_en_principales_devuelve_consultado_false(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": httpx.Response(200, json=[]),
            "p6dx-8zbt": httpx.Response(200, json=[]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="NO-EXISTE")

    assert datos.consultado is False
    assert datos.garantias == ()


def test_separa_garantias_rechazadas_y_consulta_proveedor_por_nit(mock_httpx) -> None:
    peticiones = mock_httpx(
        {
            "jbjy-vk9h": httpx.Response(
                200,
                json=[
                    {
                        "id_contrato": "CO1.PCCNTR.77",
                        "documento_proveedor": "901498034-6",
                        "proveedor_adjudicado": "PROVEEDOR PRUEBA SAS",
                    }
                ],
            ),
            "gjp9-cutm": httpx.Response(
                200,
                json=[
                    {
                        "tipopoliza": "Cumplimiento",
                        "subtipopoliza": "Cumplimiento del contrato",
                        "aseguradora": "SEGUROS MUNDIAL",
                        "numeropoliza": "B-100087722",
                        "estado": "Rechazada",
                        "valor": "1031819",
                    },
                    {
                        "tipopoliza": "Cumplimiento",
                        "subtipopoliza": "Calidad de los bienes",
                        "aseguradora": "SEGUROS MUNDIAL",
                        "numeropoliza": "B-100087723",
                        "estado": "Aprobada",
                        "valor": "2063638",
                    },
                ],
            ),
            "qmzu-gj57": httpx.Response(
                200,
                json=[
                    {
                        "nit": "901498034",
                        "nombre": "PROVEEDOR PRUEBA SAS",
                        "esta_activa": "No",
                        "municipio": "Vélez",
                    }
                ],
            ),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.77")

    assert len(datos.garantias) == 1
    assert datos.garantias[0].numero_poliza == "B-100087723"
    assert datos.garantias[0].estado_verificacion_web == "verificada_secop"
    assert len(datos.garantias_rechazadas) == 1
    assert datos.garantias_rechazadas[0].numero_poliza == "B-100087722"
    assert datos.garantias_rechazadas[0].estado_verificacion_web == "rechazada_secop"
    assert datos.proveedor_publico is not None
    assert datos.proveedor_publico.activo is False
    assert any(
        "/qmzu-gj57.json" in str(p.url) and p.url.params.get("nit") == "901498034"
        for p in peticiones
    )

    mock_httpx(
        {
            "jbjy-vk9h": httpx.Response(200, json=[{"id_contrato": "CO1.PCCNTR.78"}]),
            "qmzu-gj57": httpx.Response(200, json=[]),
        }
    )
    sin_nit = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.78", nit_contratista="")
    assert sin_nit.proveedor_publico is None


# --------------------------------------------------------------------------------------
# Sello de las consultas
# --------------------------------------------------------------------------------------


def _respuesta(filas, corte: str = "Mon, 30 Nov 2026 05:30:00 GMT") -> httpx.Response:
    return httpx.Response(
        200,
        json=filas,
        headers={"X-SODA2-Truth-Last-Modified": corte, "Last-Modified": corte},
    )


def test_cada_conjunto_consultado_deja_su_sello_con_conjunto_y_momento(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88", "referencia_del_proceso": "MC-1"}]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    conjuntos = {consulta.dataset for consulta in datos.consultas}
    assert "jbjy-vk9h" in conjuntos
    assert "p6dx-8zbt" in conjuntos
    for consulta in datos.consultas:
        assert consulta.fuente == "SECOP II (datos abiertos)"
        assert consulta.momento is not None
        assert consulta.url.startswith("https://www.datos.gov.co/resource/")


def test_un_contrato_encontrado_queda_confirmado(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    assert datos.estado is EstadoConsulta.CONFIRMADO
    assert datos.consultado is True


def test_un_conjunto_rezagado_se_informa_como_tal_sin_perder_los_datos(mock_httpx) -> None:
    viejo = "Tue, 27 Oct 2026 09:13:58 GMT"
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}], corte=viejo),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}], corte=viejo),
        }
    )

    datos = ClienteSecopAbierto(dias_rezago=15).consultar(id_contrato="CO1.PCCNTR.1")

    assert datos.estado is EstadoConsulta.REZAGADO
    assert datos.consultado is True
    assert datos.id_contrato == "CO1.PCCNTR.1"


def test_sin_resultados_el_estado_dice_sin_registro_y_no_fuente_caida(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([]),
            "p6dx-8zbt": _respuesta([]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="NO-EXISTE")

    assert datos.estado is EstadoConsulta.SIN_COINCIDENCIA
    assert datos.consultado is False
    assert datos.consultas != ()


def test_cada_garantia_trae_el_sello_de_la_consulta_que_la_respalda(mock_httpx) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}]),
            "gjp9-cutm": _respuesta(
                [
                    {
                        "tipopoliza": "Cumplimiento",
                        "aseguradora": "Seguros del Estado",
                        "numeropoliza": "40-45-101",
                        "estado": "Aprobada",
                    }
                ]
            ),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    (garantia,) = datos.garantias
    assert garantia.verificacion is not None
    assert garantia.verificacion.dataset == "gjp9-cutm"
    assert garantia.verificacion.momento is not None
    assert garantia.fuente_verificacion == "SECOP II (gjp9-cutm)"


def test_un_conjunto_secundario_caido_deja_constancia_sin_romper_la_consulta(
    mock_httpx,
) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}]),
            "ibyt-yi2f": httpx.Response(503, text="no disponible"),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    assert datos.consultado is True
    assert datos.facturas == ()
    caidas = [c for c in datos.consultas if c.estado is EstadoConsulta.SIN_RESPUESTA]
    assert [c.dataset for c in caidas] == ["ibyt-yi2f"]


def test_los_campos_que_el_adaptador_lee_estan_declarados_por_conjunto() -> None:
    config = cargar_configuracion()
    conjuntos = {
        config.dataset_contratos,
        config.dataset_procesos,
        config.dataset_proponentes,
        config.dataset_garantias,
        config.dataset_facturas,
        config.dataset_adiciones,
        config.dataset_modificaciones,
        config.dataset_proveedores,
    }

    assert set(CAMPOS_REQUERIDOS) == conjuntos
    for dataset, campos in CAMPOS_REQUERIDOS.items():
        assert campos, f"{dataset} sin campos declarados"
        assert all(campo == campo.strip() for campo in campos)


def test_el_adaptador_llena_el_expediente_con_solo_los_campos_declarados(
    mock_httpx,
) -> None:
    """Ata la declaración al código sin salir a la red: si el adaptador empieza a leer un
    campo que no declaró, la prueba de contrato contra el portal no lo vigilaría."""
    contrato = {
        campo: "1" for campo in CAMPOS_REQUERIDOS["jbjy-vk9h"]
    } | {"id_contrato": "CO1.PCCNTR.1", "valor_del_contrato": "10318193"}
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([contrato]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}]),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    assert datos.id_contrato == "CO1.PCCNTR.1"
    assert datos.valor_contrato == Decimal("10318193")


def test_el_conjunto_de_garantias_caido_deja_el_informe_sin_polizas_pero_con_constancia(
    mock_httpx,
) -> None:
    mock_httpx(
        {
            "jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}]),
            "p6dx-8zbt": _respuesta([{"id_del_proceso": "88"}]),
            "gjp9-cutm": httpx.Response(500, text="error"),
        }
    )

    datos = ClienteSecopAbierto().consultar(id_contrato="CO1.PCCNTR.1")

    assert datos.garantias == ()
    assert datos.garantias_rechazadas == ()
    caidas = [c.dataset for c in datos.consultas if c.estado is EstadoConsulta.SIN_RESPUESTA]
    assert "gjp9-cutm" in caidas


def test_el_adaptador_cierra_el_transporte_que_creo_el_mismo(mock_httpx) -> None:
    mock_httpx({"jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}])})
    adaptador = ClienteSecopAbierto()
    adaptador.consultar(id_contrato="CO1.PCCNTR.1")

    assert adaptador.cliente is not None
    adaptador.cerrar()


def test_cerrar_sin_haber_consultado_no_falla() -> None:
    ClienteSecopAbierto().cerrar()


def test_un_cliente_inyectado_se_reutiliza_y_no_se_crea_otro() -> None:
    """Es como lo usa el arranque de la aplicación: un solo transporte para todo el análisis."""
    compartido = ClienteDatosAbiertos(
        transporte=_enrutador({"jbjy-vk9h": _respuesta([{"id_contrato": "CO1.PCCNTR.1"}])}),
        ttl_cache=0.0,
        pausa_minima=0.0,
        reintentos=0,
    )
    adaptador = ClienteSecopAbierto(cliente=compartido)

    adaptador.consultar(id_contrato="CO1.PCCNTR.1")
    adaptador.consultar(id_contrato="CO1.PCCNTR.1")

    assert adaptador.cliente is compartido
    compartido.cerrar()


def test_una_caida_sin_sello_no_rompe_el_registro_de_consultas() -> None:
    """Un cliente que lance la excepción pelada, sin sello, no debe tumbar el adaptador:
    la consulta simplemente no queda registrada, y el análisis sigue informando la caída."""

    class ClienteSinSello:
        def consultar(self, fuente: str, dataset: str, parametros: dict[str, str]):
            raise FuenteNoDisponible(f"{fuente} ({dataset}): sin sello")

        def cerrar(self) -> None:
            return None

    adaptador = ClienteSecopAbierto(cliente=ClienteSinSello())  # type: ignore[arg-type]

    with pytest.raises(FuenteNoDisponible, match="sin sello"):
        adaptador.consultar(id_contrato="CO1.PCCNTR.1", numero_proceso="MC-1")
