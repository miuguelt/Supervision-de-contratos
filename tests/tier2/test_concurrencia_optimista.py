"""Pruebas Tier 2 de concurrencia optimista (ADR-016) en las rutas de mutación.

Verifica que:
(a) Una versión desactualizada devuelve HTTP 409 con mensaje claro en español de Colombia
    sin sobrescribir cambios previos.
(b) Una versión vigente guarda los cambios e incrementa ``version``.
(c) Omitir ``version_esperada`` conserva la compatibilidad hacia atrás y devuelve ``version``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.dominio.guias_hallazgos import clave_estable_hallazgo
from app.dominio.modelos import (
    AdvertenciaModificacion,
    BitacoraModificaciones,
    CategoriaAdvertencia,
    EstadoAdvertencia,
    Hallazgo,
    Perspectiva,
    Severidad,
)
from app.dominio.modelos_prefactura import (
    DatosPrefactura,
    ResultadoValidacionPrefactura,
)
from app.dominio.tramite_pago import GestionPagosContrato
from app.servicios.rutas_analisis import (
    extraer_version_esperada,
    verificar_version_esperada,
)
from tests.tier2.test_regresion_auditoria import _contrato, _guardar, _leer, servidor  # noqa: F401
from tests.tier2.test_seguridad_y_usuarios import entorno_seguro  # noqa: F401

pytestmark = pytest.mark.tier2


def _es_conflicto_claro(respuesta) -> None:
    assert respuesta.status_code == 409, respuesta.text
    detalle = respuesta.json()["detail"]
    assert "Otro colaborador" in detalle
    assert "Recarga" in detalle


def test_pagos_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-PAGOS-2026"))
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # (b) Versión vigente crea pago e incrementa versión
        creacion = cliente.post(
            f"/api/analisis/{clave}/pagos",
            json={"version_esperada": ver_inicial},
        )
        assert creacion.status_code == 200, creacion.text
        ver_2 = creacion.json()["version"]
        pago_id = creacion.json()["tramite_creado_id"]
        assert ver_2 == ver_inicial + 1

        # (a) Versión vieja en configuración => 409 sin sobrescribir
        conflicto_cfg = cliente.put(
            f"/api/analisis/{clave}/pagos/configuracion",
            json={"siif_registrado_supervisor": True, "version_esperada": ver_inicial},
        )
        _es_conflicto_claro(conflicto_cfg)
        assert _leer(main, clave).gestion_pagos.siif_registrado_supervisor is False

        # (b) Versión vigente en configuración => 200 e incrementa
        cfg_ok = cliente.put(
            f"/api/analisis/{clave}/pagos/configuracion",
            json={"siif_registrado_supervisor": True, "version_esperada": ver_2},
        )
        assert cfg_ok.status_code == 200, cfg_ok.text
        ver_3 = cfg_ok.json()["version"]
        assert ver_3 == ver_2 + 1

        # (a) Versión vieja en actualización de pago => 409 sin sobrescribir PCI
        conflicto_upd = cliente.put(
            f"/api/analisis/{clave}/pagos/{pago_id}",
            json={"pci": "PCI-VIEJO", "version_esperada": ver_2},
        )
        _es_conflicto_claro(conflicto_upd)
        assert _leer(main, clave).gestion_pagos.tramites[0].pci != "PCI-VIEJO"

        # (c) Omitir version_esperada mantiene compatibilidad y devuelve versión nueva
        upd_compat = cliente.put(
            f"/api/analisis/{clave}/pagos/{pago_id}",
            json={"pci": "PCI-COMPAT"},
        )
        assert upd_compat.status_code == 200, upd_compat.text
        ver_4 = upd_compat.json()["version"]
        assert ver_4 == ver_3 + 1
        assert _leer(main, clave).gestion_pagos.tramites[0].pci == "PCI-COMPAT"

        # (a) completar con versión desactualizada => 409
        conflicto_comp = cliente.post(
            f"/api/analisis/{clave}/pagos/{pago_id}/completar",
            json={"version_esperada": ver_3},
        )
        _es_conflicto_claro(conflicto_comp)

        # (b) completar con versión vigente => 200 e incrementa
        comp_ok = cliente.post(
            f"/api/analisis/{clave}/pagos/{pago_id}/completar",
            json={"version_esperada": ver_4},
        )
        assert comp_ok.status_code == 200, comp_ok.text
        ver_5 = comp_ok.json()["version"]
        assert ver_5 == ver_4 + 1

        # (a) DELETE con versión vieja => 409 y no elimina el pago
        conflicto_del = cliente.delete(
            f"/api/analisis/{clave}/pagos/{pago_id}",
            params={"version_esperada": ver_4},
        )
        _es_conflicto_claro(conflicto_del)
        assert len(_leer(main, clave).gestion_pagos.tramites) == 1

        # (b) DELETE con versión vigente => 200 y elimina
        del_ok = cliente.delete(
            f"/api/analisis/{clave}/pagos/{pago_id}",
            params={"version_esperada": ver_5},
        )
        assert del_ok.status_code == 200, del_ok.text
        assert del_ok.json()["version"] == ver_5 + 1
        assert len(_leer(main, clave).gestion_pagos.tramites) == 0


def test_entregas_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-ENTREGAS-2026"))
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # (b) Crear elemento con versión vigente
        alta = cliente.post(
            f"/api/analisis/{clave}/entrega/elementos",
            json={
                "descripcion": "Casco de seguridad",
                "unidad": "Unidad",
                "cantidad_contratada": "3",
                "version_esperada": ver_inicial,
            },
        )
        assert alta.status_code == 200, alta.text
        ver_2 = alta.json()["version"]
        assert ver_2 == ver_inicial + 1
        elem_id = alta.json()["verificacion"]["elementos"][-1]["identificador"]

        # (a) Editar con versión vieja => 409 sin sobrescribir descripción
        conflicto_put = cliente.put(
            f"/api/analisis/{clave}/entrega/elementos/{elem_id}",
            json={
                "descripcion": "Sobrescrito indebido",
                "unidad": "Unidad",
                "cantidad_contratada": "99",
                "version_esperada": ver_inicial,
            },
        )
        _es_conflicto_claro(conflicto_put)
        guardado = _leer(main, clave)
        assert any(e.descripcion == "Casco de seguridad" for e in guardado.verificacion_entrega.elementos)
        assert not any(e.descripcion == "Sobrescrito indebido" for e in guardado.verificacion_entrega.elementos)

        # (c) Omitir version_esperada en enlace mantiene compatibilidad
        enlace_ok = cliente.post(
            f"/api/analisis/{clave}/entrega/enlace",
            json={"activo": True},
        )
        assert enlace_ok.status_code == 200, enlace_ok.text
        ver_3 = enlace_ok.json()["version"]
        assert ver_3 == ver_2 + 1

        # (a) Sincronizar con versión vieja => 409
        conflicto_sync = cliente.post(
            f"/api/analisis/{clave}/entrega/sincronizar",
            json={"version_esperada": ver_2},
        )
        _es_conflicto_claro(conflicto_sync)

        # (b) Verificar elemento con versión vigente => 200 e incrementa
        verif_ok = cliente.patch(
            f"/api/analisis/{clave}/entrega/elementos/{elem_id}/verificar",
            json={"cantidad_recibida": "1", "version_esperada": ver_3},
        )
        assert verif_ok.status_code == 200, verif_ok.text
        ver_4 = verif_ok.json()["version"]
        assert ver_4 == ver_3 + 1

        # (a) Borrar con versión vieja => 409 y conserva elemento
        conflicto_del = cliente.delete(
            f"/api/analisis/{clave}/entrega/elementos/{elem_id}",
            params={"version_esperada": ver_3},
        )
        _es_conflicto_claro(conflicto_del)
        assert any(e.identificador == elem_id for e in _leer(main, clave).verificacion_entrega.elementos)

        # (b) Borrar con versión vigente => 200
        del_ok = cliente.delete(
            f"/api/analisis/{clave}/entrega/elementos/{elem_id}",
            params={"version_esperada": ver_4},
        )
        assert del_ok.status_code == 200, del_ok.text
        assert del_ok.json()["version"] == ver_4 + 1


def test_garantias_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-GAR-2026"))
    ver_inicial = _leer(main, clave).version
    texto_portal = (
        "Seguros del Estado S.A.\n"
        "Póliza No. P-1\n"
        "Estado: VIGENTE\n"
    )

    with TestClient(main.aplicacion) as cliente:
        # (b) Versión vigente aplica verificación e incrementa versión
        ok = cliente.post(
            f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
            json={"texto_portal": texto_portal, "version_esperada": ver_inicial},
        )
        assert ok.status_code == 200, ok.text
        ver_2 = ok.json()["version"]
        assert ver_2 == ver_inicial + 1

        # (a) Versión vieja => 409 sin sobrescribir
        conflicto = cliente.post(
            f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
            json={"texto_portal": texto_portal, "version_esperada": ver_inicial},
        )
        _es_conflicto_claro(conflicto)
        assert _leer(main, clave).version == ver_2

        # (c) Omitir version_esperada mantiene compatibilidad
        compat = cliente.post(
            f"/api/analisis/{clave}/garantias/0/aplicar-verificacion",
            json={"texto_portal": texto_portal},
        )
        assert compat.status_code == 200, compat.text
        assert compat.json()["version"] == ver_2 + 1


def test_modificaciones_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    ahora = datetime.now(timezone.utc)
    contrato = _contrato("MC-CONC-MOD-2026")
    contrato.bitacora = BitacoraModificaciones(
        advertencias=(
            AdvertenciaModificacion(
                codigo="ADV-01",
                categoria=CategoriaAdvertencia.PARSEO,
                severidad=Severidad.MEDIA,
                mensaje="Revisar formato de la hoja cargada.",
                estado=EstadoAdvertencia.VIGENTE,
                registrada=ahora,
            ),
        )
    )
    clave = _guardar(main, contrato)
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # (b) Aplicar modificación con versión vigente
        aplicar = cliente.post(
            f"/api/analisis/{clave}/modificacion/aplicar",
            json={
                "detalle": {
                    "activa": True,
                    "tipo": "adicion_valor",
                    "justificacion": "Necesidad verificada en comité técnico.",
                    "items": [
                        {
                            "numero": 1,
                            "descripcion": "Señal adicional",
                            "unidad": "Unidad",
                            "cantidad": "2",
                            "precio_unitario": "100000",
                        }
                    ],
                },
                "version_esperada": ver_inicial,
            },
        )
        assert aplicar.status_code == 200, aplicar.text
        ver_2 = aplicar.json()["version"]
        assert ver_2 == ver_inicial + 1

        # (a) Marcar advertencia con versión vieja => 409 sin alterar estado
        conflicto = cliente.post(
            f"/api/analisis/{clave}/modificacion/advertencias/ADV-01",
            json={
                "estado": "atendida",
                "nota": "No debe guardarse.",
                "version_esperada": ver_inicial,
            },
        )
        _es_conflicto_claro(conflicto)
        despues_conflicto = _leer(main, clave)
        assert despues_conflicto.version == ver_2
        adv_actual = next(
            a for a in despues_conflicto.bitacora.advertencias if a.codigo == "ADV-01"
        )
        assert adv_actual.estado is EstadoAdvertencia.VIGENTE

        # (c) Omitir version_esperada mantiene compatibilidad
        ok = cliente.post(
            f"/api/analisis/{clave}/modificacion/advertencias/ADV-01",
            json={"estado": "atendida", "nota": "Validado con presupuesto."},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["version"] == ver_2 + 1
        adv_final = next(
            a for a in _leer(main, clave).bitacora.advertencias if a.codigo == "ADV-01"
        )
        assert adv_final.estado is EstadoAdvertencia.ATENDIDA


def test_prefactura_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    ahora = datetime.now(timezone.utc)
    contrato = _contrato("MC-CONC-PREF-2026")
    validacion = ResultadoValidacionPrefactura(
        identificador="pf-test-1",
        validado_en=ahora,
        datos=DatosPrefactura(
            archivo="pf.pdf",
            numero_prefactura="PF-001",
            nit_emisor="900123456-7",
            subtotal=Decimal("100000"),
            iva=Decimal("19000"),
            total=Decimal("119000"),
        ),
    )
    contrato.gestion_pagos = replace(
        GestionPagosContrato(), validaciones_prefactura=(validacion,)
    )
    clave = _guardar(main, contrato)
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # (b) Actualizar prefactura con versión vigente
        upd = cliente.put(
            f"/api/analisis/{clave}/prefacturas/pf-test-1",
            json={
                "datos": {"numero_prefactura": "PF-002", "nit_emisor": "900123456-7"},
                "version_esperada": ver_inicial,
            },
        )
        assert upd.status_code == 200, upd.text
        ver_2 = upd.json()["version"]
        assert ver_2 == ver_inicial + 1

        # (a) Actualizar con versión vieja => 409 sin sobrescribir
        conflicto = cliente.put(
            f"/api/analisis/{clave}/prefacturas/pf-test-1",
            json={
                "datos": {"numero_prefactura": "PF-VIEJA"},
                "version_esperada": ver_inicial,
            },
        )
        _es_conflicto_claro(conflicto)
        assert _leer(main, clave).gestion_pagos.validaciones_prefactura[0].datos.numero_prefactura == "PF-002"

        # (a) Aplicar a pago con versión vieja => 409 sin crear trámite
        conflicto_ap = cliente.post(
            f"/api/analisis/{clave}/prefacturas/pf-test-1/aplicar-a-pago",
            json={"version_esperada": ver_inicial},
        )
        _es_conflicto_claro(conflicto_ap)
        assert len(_leer(main, clave).gestion_pagos.tramites) == 0

        # (c) Aplicar a pago omitiendo version_esperada mantiene compatibilidad
        ap_ok = cliente.post(
            f"/api/analisis/{clave}/prefacturas/pf-test-1/aplicar-a-pago",
            json={},
        )
        assert ap_ok.status_code == 200, ap_ok.text
        ver_3 = ap_ok.json()["version"]
        assert ver_3 == ver_2 + 1
        assert len(_leer(main, clave).gestion_pagos.tramites) == 1

        # (a) Eliminar prefactura con versión vieja => 409
        conflicto_del = cliente.delete(
            f"/api/analisis/{clave}/prefacturas/pf-test-1",
            params={"version_esperada": ver_2},
        )
        _es_conflicto_claro(conflicto_del)
        assert len(_leer(main, clave).gestion_pagos.validaciones_prefactura) == 1

        # (b) Eliminar prefactura con versión vigente => 200
        del_ok = cliente.delete(
            f"/api/analisis/{clave}/prefacturas/pf-test-1",
            params={"version_esperada": ver_3},
        )
        assert del_ok.status_code == 200, del_ok.text
        assert del_ok.json()["version"] == ver_3 + 1


def test_autorizacion_pago_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-AUT-2026"))
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # (a) Iniciar con versión vieja => 409 sin crear trámite
        conflicto_ini = cliente.post(
            f"/api/analisis/{clave}/autorizacion-pago/iniciar",
            json={"version_esperada": ver_inicial + 5},
        )
        _es_conflicto_claro(conflicto_ini)
        assert len(_leer(main, clave).gestion_pagos.tramites) == 0

        # (b) Iniciar con versión vigente => 200 e incrementa
        ini_ok = cliente.post(
            f"/api/analisis/{clave}/autorizacion-pago/iniciar",
            json={"version_esperada": ver_inicial},
        )
        assert ini_ok.status_code == 200, ini_ok.text
        ver_2 = ini_ok.json()["version"]
        assert ver_2 == ver_inicial + 1

        # (a) Guardar configuración con versión vieja => 409 sin sobrescribir correo
        conflicto_cfg = cliente.put(
            f"/api/analisis/{clave}/autorizacion-pago/configuracion",
            json={
                "correo_subdireccion": "viejo@sena.edu.co",
                "version_esperada": ver_inicial,
            },
        )
        _es_conflicto_claro(conflicto_cfg)
        assert _leer(main, clave).gestion_pagos.configuracion_autorizacion.correo_subdireccion == ""

        # (c) Omitir version_esperada mantiene compatibilidad
        cfg_ok = cliente.put(
            f"/api/analisis/{clave}/autorizacion-pago/configuracion",
            json={"correo_subdireccion": "subdireccion@sena.edu.co"},
        )
        assert cfg_ok.status_code == 200, cfg_ok.text
        assert cfg_ok.json()["version"] == ver_2 + 1
        assert (
            _leer(main, clave).gestion_pagos.configuracion_autorizacion.correo_subdireccion
            == "subdireccion@sena.edu.co"
        )


def test_hallazgos_gestion_y_validacion_version_invalida(servidor) -> None:  # noqa: F811
    main = servidor
    hallazgo = Hallazgo(
        regla="R-CONC-1",
        perspectiva=Perspectiva.LEGAL,
        severidad=Severidad.MEDIA,
        titulo="Verificar soporte",
        descripcion="Falta acta de inicio.",
        recomendacion="Adjuntar acta firmada.",
    )
    contrato = _contrato("MC-CONC-HALL-2026")
    contrato.hallazgos = (hallazgo,)
    clave = _guardar(main, contrato)
    clave_h = clave_estable_hallazgo(hallazgo)
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # Versión inválida => 400
        for valor in (0, -2, "abc", True):
            res = cliente.put(
                f"/api/analisis/{clave}/hallazgos/{clave_h}/gestion",
                json={"estado": "atendido", "nota": "Listo", "version_esperada": valor},
            )
            assert res.status_code == 400, (valor, res.text)

        # (b) Versión vigente guarda e incrementa
        ok = cliente.put(
            f"/api/analisis/{clave}/hallazgos/{clave_h}/gestion",
            json={"estado": "atendido", "nota": "Adjuntada", "version_esperada": ver_inicial},
        )
        assert ok.status_code == 200, ok.text
        ver_2 = ok.json()["version"]
        assert ver_2 == ver_inicial + 1

        # (a) Versión vieja => 409 (con nota >= 10 caracteres para pasar la validación de negocio)
        conflicto = cliente.put(
            f"/api/analisis/{clave}/hallazgos/{clave_h}/gestion",
            json={
                "estado": "justificado",
                "nota": "No pisar el cambio previo.",
                "version_esperada": ver_inicial,
            },
        )
        _es_conflicto_claro(conflicto)
        guardado_tras_409 = _leer(main, clave)
        assert guardado_tras_409.version == ver_2
        assert guardado_tras_409.metadatos["gestion_hallazgos"][clave_h]["estado"] == "atendido"


def test_persistir_traduce_conflicto_a_409_y_helpers(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-PERSIST-2026"))
    guardado = _leer(main, clave)
    ver = guardado.version

    # Compatibilidad sin version_esperada
    main._persistir(guardado)
    assert _leer(main, clave).version == ver + 1

    # Versión desactualizada levanta HTTPException 409 con mensaje en es-CO
    viejo = _leer(main, clave)
    with pytest.raises(HTTPException) as exc:
        main._persistir(viejo, version_esperada=ver)
    assert exc.value.status_code == 409
    assert "Otro colaborador" in str(exc.value.detail)

    assert extraer_version_esperada({}) is None
    assert extraer_version_esperada({"version_esperada": ""}) is None
    assert extraer_version_esperada({"version_esperada": "3"}) == 3
    with pytest.raises(HTTPException) as exc_ver:
        verificar_version_esperada(viejo, ver)
    assert exc_ver.value.status_code == 409


def test_recibidas_finalizar_y_anular_concurrencia_optimista(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-RECIBIDAS-2026"))
    ver_inicial = _leer(main, clave).version

    with TestClient(main.aplicacion) as cliente:
        # Crear elemento y registrar una partida para habilitar la finalización
        alta = cliente.post(
            f"/api/analisis/{clave}/entrega/elementos",
            json={
                "descripcion": "Guante dieléctrico",
                "unidad": "Par",
                "cantidad_contratada": "5",
                "version_esperada": ver_inicial,
            },
        )
        assert alta.status_code == 200, alta.text
        elem_id = alta.json()["verificacion"]["elementos"][-1]["identificador"]

        partida = cliente.patch(
            f"/api/analisis/{clave}/entrega/recibidas/partida",
            json={"elemento_id": elem_id, "cantidad": "2"},
        )
        assert partida.status_code == 200, partida.text
        ver_tras_partida = partida.json()["version"]
        rec1_id = partida.json()["recibida_activa_id"]
        assert rec1_id

        # finalizar con versión inválida => 400
        fin_invalida = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/finalizar",
            json={"version_esperada": "abc"},
        )
        assert fin_invalida.status_code == 400, fin_invalida.text
        assert "entero positivo" in fin_invalida.json()["detail"]

        # finalizar con versión vieja => 409 y sigue en curso
        fin_409 = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/finalizar",
            json={"version_esperada": ver_inicial},
        )
        _es_conflicto_claro(fin_409)
        rec1_estado = next(
            r for r in _leer(main, clave).verificacion_entrega.recibidas if r.identificador == rec1_id
        )
        assert rec1_estado.estado.value == "en_curso"

        # finalizar con versión vigente => 200 e incrementa version
        fin_ok = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/finalizar",
            json={"version_esperada": ver_tras_partida},
        )
        assert fin_ok.status_code == 200, fin_ok.text
        ver_tras_fin = fin_ok.json()["version"]
        assert ver_tras_fin == ver_tras_partida + 1
        rec1_final = next(
            r for r in _leer(main, clave).verificacion_entrega.recibidas if r.identificador == rec1_id
        )
        assert rec1_final.estado.value == "finalizada"

        # Crear segunda recibida para probar anular
        segunda = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas",
            json={"recibido_por": "Supervisora Prueba"},
        )
        assert segunda.status_code == 200, segunda.text
        ver_rec2 = segunda.json()["version"]
        rec2_id = segunda.json()["recibida_activa_id"]
        assert rec2_id and rec2_id != rec1_id

        # anular con versión inválida => 400
        anul_invalida = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/{rec2_id}/anular",
            json={"motivo": "Error", "version_esperada": "xyz"},
        )
        assert anul_invalida.status_code == 400, anul_invalida.text
        assert "entero positivo" in anul_invalida.json()["detail"]

        # anular con versión vieja => 409 y no la anula
        anul_409 = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/{rec2_id}/anular",
            json={"motivo": "Error", "version_esperada": ver_tras_partida},
        )
        _es_conflicto_claro(anul_409)
        rec2_estado = next(
            r for r in _leer(main, clave).verificacion_entrega.recibidas if r.identificador == rec2_id
        )
        assert rec2_estado.anulada_en is None

        # anular con versión vigente => 200 e incrementa version
        anul_ok = cliente.post(
            f"/api/analisis/{clave}/entrega/recibidas/{rec2_id}/anular",
            json={"motivo": "Registro duplicado", "version_esperada": ver_rec2},
        )
        assert anul_ok.status_code == 200, anul_ok.text
        assert anul_ok.json()["version"] == ver_rec2 + 1
        rec2_final = next(
            r for r in _leer(main, clave).verificacion_entrega.recibidas if r.identificador == rec2_id
        )
        assert rec2_final.anulada_en is not None


def test_delete_version_esperada_no_numerica_devuelve_400(servidor) -> None:  # noqa: F811
    main = servidor
    clave = _guardar(main, _contrato("MC-CONC-DEL400-2026"))

    rutas_delete = [
        f"/api/analisis/{clave}/entrega/elementos/elem-1",
        f"/api/analisis/{clave}/entrega/elementos/elem-1/evidencias/ev-1",
        f"/api/analisis/{clave}/modificacion/archivos/noexiste.pdf",
        f"/api/analisis/{clave}/modificacion/soportes",
        f"/api/analisis/{clave}/pagos/pago-1",
        f"/api/analisis/{clave}/prefacturas/pf-1",
    ]
    with TestClient(main.aplicacion) as cliente:
        for ruta in rutas_delete:
            for valor in ("abc", "0", "-1"):
                resp = cliente.delete(ruta, params={"version_esperada": valor})
                assert resp.status_code == 400, (ruta, valor, resp.text)
                assert "entero positivo" in resp.json()["detail"]
