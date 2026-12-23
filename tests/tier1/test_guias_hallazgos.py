"""Tier 1 — guías de corrección, navegación directa y gestión de hallazgos."""

from __future__ import annotations

import pytest

from app.dominio.fuentes_documentales import CATALOGO_FUENTES, cobertura
from app.dominio.guias_hallazgos import (
    EstadoGestionHallazgo,
    RegistroGestionHallazgo,
    TipoCorreccion,
    cargar_gestion_desde_metadatos,
    clave_estable_hallazgo,
    conteo_severidad_efectivo,
    esta_resuelto,
    guardar_gestion_en_metadatos,
    guia_a_dict,
    guia_de_regla,
    registro_gestion_a_dict,
    validar_registro_gestion,
)
from app.dominio.guias_hallazgos_catalogo import GUIAS_HALLAZGOS, GUIA_GENERICA
from app.dominio.modelos import (
    DocumentoExpediente,
    Expediente,
    Hallazgo,
    InformeSupervision,
    Perspectiva,
    Severidad,
)
from app.dominio.plan_accion import evaluar_semaforo_juridico, plan_de_accion, recomendaciones
from app.dominio.reglas.catalogo import CATALOGO

pytestmark = pytest.mark.tier1


def _hallazgo(regla: str, severidad: Severidad = Severidad.ALTA, descripcion: str = "Falta soporte.") -> Hallazgo:
    return Hallazgo(
        regla=regla,
        perspectiva=Perspectiva.LEGAL,
        severidad=severidad,
        titulo=f"Título {regla}",
        descripcion=descripcion,
        recomendacion="Corregir el hallazgo.",
    )


def test_todas_las_reglas_del_catalogo_tienen_guia_completa_sin_huerfanas() -> None:
    ids_catalogo = {regla.identificador for regla in CATALOGO}
    assert set(GUIAS_HALLAZGOS.keys()) == ids_catalogo

    vistas_validas = {
        "vista-cargar",
        "vista-analizar",
        "vista-hallazgos",
        "vista-informe",
        "vista-entrega",
        "vista-pago",
        "vista-autorizacion-pago",
    }
    for regla_id, guia in GUIAS_HALLAZGOS.items():
        assert guia.donde.strip(), regla_id
        assert guia.destino.vista in vistas_validas, regla_id
        assert guia.destino.etiqueta.strip(), regla_id
        assert guia.que_necesitas.strip(), regla_id
        assert len(guia.pasos) >= 2, regla_id
        assert guia.como_verificar.strip(), regla_id
        for sec in guia.acciones_secundarias:
            assert sec.vista in vistas_validas, regla_id
        for enlace in guia.enlaces_oficiales:
            assert enlace.url.startswith("https://"), regla_id


def test_guia_generica_y_serializacion_de_guia() -> None:
    assert guia_de_regla("XX-99") is GUIA_GENERICA
    datos = guia_a_dict(guia_de_regla("lg-08"))
    assert datos["tipo"] == TipoCorreccion.TRAMITE_EXTERNO.value
    assert datos["destino"]["vista"] == "vista-informe"
    assert datos["destino"]["bloque"] == "bloque-seguridad"
    assert len(datos["enlaces_oficiales"]) == 4


def test_destinos_corrigieron_mapeo_de_reglas_financieras_y_precios() -> None:
    assert guia_de_regla("FI-04").destino.bloque == "bloque-modificacion"
    assert guia_de_regla("FI-06").destino.bloque == "bloque-garantias"
    assert guia_de_regla("PR-10").destino.vista == "vista-analizar"
    assert guia_de_regla("PR-12").destino.bloque == "bloque-modificacion"
    assert guia_de_regla("LG-14").destino.bloque == "bloque-modificacion"
    assert guia_de_regla("LG-17").destino.bloque == "bloque-cierre"


def test_clave_estable_normaliza_tildes_espacios_y_mayusculas() -> None:
    h1 = _hallazgo("LG-06", descripcion="Póliza  vencida en ejecución.")
    h2 = _hallazgo("lg-06", descripcion="poliza vencida en ejecucion")
    h3 = _hallazgo("LG-06", descripcion="Otro defecto distinto")
    assert clave_estable_hallazgo(h1) == clave_estable_hallazgo(h2)
    assert clave_estable_hallazgo(h1) != clave_estable_hallazgo(h3)
    assert clave_estable_hallazgo(h1).startswith("LG-06-")


def test_validacion_de_gestion_exige_clave_y_nota_para_justificar() -> None:
    with pytest.raises(ValueError, match="vacía"):
        validar_registro_gestion("  ", EstadoGestionHallazgo.ATENDIDO, "", actualizado_en="2026-12-23T10:00:00Z")

    with pytest.raises(ValueError, match="al menos 10"):
        validar_registro_gestion(
            "LG-06-abc", EstadoGestionHallazgo.JUSTIFICADO, "Corta", actualizado_en="2026-12-23T10:00:00Z"
        )

    reg = validar_registro_gestion(
        "LG-06-abc",
        EstadoGestionHallazgo.JUSTIFICADO,
        "El contrato no exige garantía adicional según el estudio previo.",
        actualizado_en="2026-12-23T10:00:00Z",
        actualizado_por="supervisor@sena.edu.co",
    )
    assert reg.esta_resuelto is True
    assert registro_gestion_a_dict(reg)["resuelto"] is True
    assert registro_gestion_a_dict(None)["estado"] == "pendiente"


def test_persistencia_en_metadatos_tolera_datos_invalidos_o_vacios() -> None:
    assert cargar_gestion_desde_metadatos(None) == {}
    assert cargar_gestion_desde_metadatos({}) == {}
    assert cargar_gestion_desde_metadatos({"gestion_hallazgos": "invalido"}) == {}
    cargado = cargar_gestion_desde_metadatos(
        {
            "gestion_hallazgos": {
                123: {"estado": "atendido"},
                "k1": "no-es-mapa",
                "k2": {"estado": "desconocido"},
                "k3": {
                    "estado": "atendido",
                    "nota": "Corregido.",
                    "actualizado_en": "2026-12-23",
                    "actualizado_por": "ana",
                },
            }
        }
    )
    assert list(cargado.keys()) == ["k3"]
    assert cargado["k3"].estado is EstadoGestionHallazgo.ATENDIDO

    pendiente = RegistroGestionHallazgo("k4", EstadoGestionHallazgo.PENDIENTE)
    serializado = guardar_gestion_en_metadatos({**cargado, "k4": pendiente})
    assert list(serializado.keys()) == ["k3"]


def test_hallazgo_justificado_o_atendido_deja_de_bloquear_plan_y_semaforo() -> None:
    h_alta = _hallazgo("LG-06", Severidad.ALTA, "Falta vigencia de póliza.")
    h_media = _hallazgo("LG-12", Severidad.MEDIA, "Fecha por confirmar.")
    clave = clave_estable_hallazgo(h_alta)
    gestion = {
        clave: RegistroGestionHallazgo(
            clave=clave,
            estado=EstadoGestionHallazgo.JUSTIFICADO,
            nota="Anexo modificatorio en trámite con la aseguradora.",
        )
    }

    assert esta_resuelto(h_alta, None) is False
    assert esta_resuelto(h_alta, gestion) is True
    assert conteo_severidad_efectivo((h_alta, h_media), gestion) == {
        "alta": 0,
        "media": 1,
        "informativa": 0,
    }

    expediente = Expediente(
        documentos=tuple(DocumentoExpediente(f.nombre, f.tipo) for f in CATALOGO_FUENTES)
    )
    plan = plan_de_accion(
        (h_alta, h_media),
        cobertura(expediente, InformeSupervision()),
        expediente,
        InformeSupervision(),
        gestion=gestion,
    )
    assert plan.urgentes_pendientes == 0
    assert plan.hallazgos_resueltos == 1
    assert plan.listo_para_firmar is True

    recs = recomendaciones((h_alta,), gestion=gestion)
    assert recs[0].casos_resueltos == 1

    semaforo = evaluar_semaforo_juridico((h_alta,), expediente, InformeSupervision(), gestion=gestion)
    ejecucion = next(c for c in semaforo if c.identificador == "ejecucion")
    assert ejecucion.estado == "viable"
