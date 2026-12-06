"""Tier 2 — anexo con el resultado del análisis.

El anexo es el documento que el supervisor adjunta al informe para dejar constancia de qué
se revisó. Se verifica que recoja los hallazgos con su norma y su evidencia, y que diga con
claridad qué no se pudo verificar.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.adaptadores.volcado_docx import volcar_documento
from app.dominio.modelos import (
    Certeza,
    ConsultaExterna,
    EstadoConsulta,
    Evidencia,
    Expediente,
    Hallazgo,
    ModalidadSeleccion,
    MotivoFallo,
    Origen,
    Perspectiva,
    Severidad,
)
from app.servicios.anexo_analisis import generar_anexo

pytestmark = pytest.mark.tier2


@pytest.fixture
def hallazgos() -> tuple[Hallazgo, ...]:
    return (
        Hallazgo(
            regla="PR-04",
            perspectiva=Perspectiva.PRECIOS,
            severidad=Severidad.ALTA,
            titulo="Promedio declarado distinto del promedio real",
            descripcion="El ítem 2 declara $1.150.000 y el promedio real es $1.550.000.",
            recomendacion="Corregir el promedio y recalcular el presupuesto oficial.",
            fundamento="Decreto 1082 de 2015, artículo 2.2.1.1.1.6.1.",
            evidencias=(Evidencia(Origen("mercado.pdf", 1), "Set de béisbol"),),
        ),
        Hallazgo(
            regla="LG-08",
            perspectiva=Perspectiva.LEGAL,
            severidad=Severidad.INFORMATIVA,
            titulo="Verificación de inhabilidades del contratista",
            descripcion="La consulta de antecedentes no se hace de forma automática.",
            recomendacion="Adjuntar las cuatro consultas con su fecha.",
            fundamento="Ley 80 de 1993, artículos 8 y 9.",
            certeza=Certeza.SIN_VERIFICAR,
        ),
    )


def test_el_anexo_recoge_el_proceso_y_sus_hallazgos(
    expediente_minimo, hallazgos, tmp_path
) -> None:
    destino = str(tmp_path / "anexo.docx")

    ruta = generar_anexo(
        expediente_minimo,
        hallazgos,
        destino,
        sintesis="El expediente requiere corregir el promedio del ítem 2.",
        fuentes_sin_respuesta=("Tienda Virtual: tiempo de espera agotado",),
        fecha_analisis=date(2026, 11, 25),
    )
    volcado = volcar_documento(ruta)

    assert "MC-RS-CGAO-032-2026" in volcado
    assert "$12.139.050" in volcado
    assert "PR-04 · Promedio declarado distinto del promedio real" in volcado
    assert "severidad alta" in volcado
    assert "Qué hacer: Corregir el promedio" in volcado
    assert "Evidencia: mercado.pdf, página 1" in volcado
    assert "Decreto 1082 de 2015" in volcado
    assert "Perspectiva de precios" in volcado
    assert "Perspectiva legal" in volcado
    assert "mínima cuantía" in volcado


def test_el_anexo_marca_lo_que_no_se_pudo_verificar(
    expediente_minimo, hallazgos, tmp_path
) -> None:
    ruta = generar_anexo(
        expediente_minimo,
        hallazgos,
        str(tmp_path / "anexo.docx"),
        fuentes_sin_respuesta=("Tienda Virtual: tiempo de espera agotado",),
    )
    volcado = volcar_documento(ruta)

    assert "sin verificar" in volcado
    assert "Tienda Virtual: tiempo de espera agotado" in volcado
    assert "no la reemplaza ni certifica por él" in volcado


def test_el_anexo_advierte_sobre_la_sintesis_automatizada(
    expediente_minimo, hallazgos, tmp_path
) -> None:
    ruta = generar_anexo(
        expediente_minimo,
        hallazgos,
        str(tmp_path / "anexo.docx"),
        sintesis="Todo en orden.",
    )
    volcado = volcar_documento(ruta)
    assert "proviene de un asistente automatizado y requiere revisión" in volcado


def test_un_expediente_sin_hallazgos_tambien_produce_anexo(tmp_path) -> None:
    expediente = Expediente(
        numero_proceso="",
        modalidad=ModalidadSeleccion.DESCONOCIDA,
        presupuesto_oficial=None,
    )

    volcado = volcar_documento(generar_anexo(expediente, (), str(tmp_path / "anexo.docx")))

    assert "no encontró hallazgos" in volcado
    assert "Sin identificar" in volcado
    assert "Sin dato" in volcado


def test_el_anexo_se_guarda_en_la_ruta_pedida(expediente_minimo, hallazgos, tmp_path) -> None:
    destino = str(tmp_path / "carpeta" / "anexo.docx")
    assert generar_anexo(expediente_minimo, hallazgos, destino) == destino


def test_el_anexo_cuenta_los_hallazgos_por_severidad(
    expediente_minimo, hallazgos, tmp_path
) -> None:
    volcado = volcar_documento(
        generar_anexo(expediente_minimo, hallazgos, str(tmp_path / "anexo.docx"))
    )
    assert "se encontraron 2 hallazgos" in volcado
    assert "1 de severidad alta" in volcado
    assert "1 informativos" in volcado


# --------------------------------------------------------------------------------------
# Fuentes públicas consultadas
# --------------------------------------------------------------------------------------


MOMENTO = datetime(2026, 11, 30, 14, 12)


def _consulta(estado: EstadoConsulta, dataset: str = "jbjy-vk9h", **cambios) -> ConsultaExterna:
    datos = {
        "fuente": "SECOP II (datos abiertos)",
        "dataset": dataset,
        "estado": estado,
        "momento": MOMENTO,
        "filas": 1,
    }
    datos.update(cambios)
    return ConsultaExterna(**datos)


def test_el_anexo_enumera_las_fuentes_consultadas_con_su_momento(tmp_path, hallazgos) -> None:
    """Hoy el anexo solo lista los fallos: una consulta que sí respondió no deja constancia,
    y sin ella no hay forma de saber de cuándo son los datos públicos del informe."""
    ruta = generar_anexo(
        Expediente(numero_proceso="MC-RS-CGAO-032-2026"),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        consultas=(
            _consulta(EstadoConsulta.CONFIRMADO),
            _consulta(
                EstadoConsulta.REZAGADO,
                dataset="gjp9-cutm",
                verdad_del_conjunto=datetime(2026, 10, 27, 9, 13),
            ),
        ),
        fecha_analisis=date(2026, 11, 30),
    )

    texto = volcar_documento(ruta)
    assert "Fuentes públicas consultadas" in texto
    assert "jbjy-vk9h" in texto
    assert "gjp9-cutm" in texto
    assert "30/11/2026" in texto
    assert "27/10/2026" in texto


def test_una_respuesta_vacia_se_escribe_sin_afirmar_que_no_existe(tmp_path, hallazgos) -> None:
    ruta = generar_anexo(
        Expediente(),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        consultas=(_consulta(EstadoConsulta.SIN_COINCIDENCIA, filas=0),),
    )

    texto = volcar_documento(ruta)
    assert "no prueba" in texto
    assert "sin antecedentes" not in texto


def test_sin_consultas_el_anexo_no_inventa_la_seccion(tmp_path, hallazgos) -> None:
    ruta = generar_anexo(Expediente(), hallazgos, str(tmp_path / "anexo.docx"))

    assert "Fuentes públicas consultadas" not in volcar_documento(ruta)


def test_el_anexo_no_lleva_el_texto_crudo_de_una_excepcion(tmp_path, hallazgos) -> None:
    """Un mensaje de la librería de red no es redacción para un documento que se archiva."""
    ruta = generar_anexo(
        Expediente(),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        consultas=(
            _consulta(
                EstadoConsulta.SIN_RESPUESTA,
                codigo_http=503,
                motivo=MotivoFallo.ERROR_SERVIDOR,
                detalle="httpx.ConnectError: [Errno 11001] getaddrinfo failed",
                filas=0,
            ),
        ),
    )

    texto = volcar_documento(ruta)
    assert "httpx" not in texto
    assert "Errno" not in texto
    assert "Traceback" not in texto
    assert "HTTP 503" in texto


def test_el_anexo_distingue_la_fecha_del_analisis_de_la_del_documento(
    tmp_path, hallazgos
) -> None:
    """Hoy se imprime una sola fecha y se confunden dos cosas: cuándo se analizó el
    expediente y cuándo se generó este archivo."""
    ruta = generar_anexo(
        Expediente(),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        fecha_analisis=date(2026, 11, 25),
    )

    texto = volcar_documento(ruta)
    assert "Análisis del 25/11/2026" in texto
    assert "generado el" in texto


def test_el_anexo_concuerda_el_numero_con_el_sustantivo(tmp_path, hallazgos) -> None:
    ruta = generar_anexo(
        Expediente(),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        consultas=(
            _consulta(
                EstadoConsulta.CONFIRMADO,
                filas=1,
                verdad_del_conjunto=datetime(2026, 11, 29, 9, 0),
            ),
            _consulta(EstadoConsulta.CONFIRMADO, dataset="hgi6-6wh3", filas=4),
        ),
        fecha_analisis=date(2026, 11, 30),
    )

    texto = volcar_documento(ruta)
    assert "1 registro," in texto or "1 registro " in texto or "1 registro|" in texto
    assert "1 registros" not in texto
    assert "4 registros" in texto
    assert "1 día de rezago" in texto
    assert "1 días" not in texto


def test_un_conjunto_del_dia_se_informa_sin_hablar_de_rezago(tmp_path, hallazgos) -> None:
    ruta = generar_anexo(
        Expediente(),
        hallazgos,
        str(tmp_path / "anexo.docx"),
        consultas=(
            _consulta(
                EstadoConsulta.CONFIRMADO,
                verdad_del_conjunto=datetime(2026, 11, 30, 5, 30),
            ),
        ),
        fecha_analisis=date(2026, 11, 30),
    )

    texto = volcar_documento(ruta)
    assert "Actualizado el 30/11/2026" in texto
    assert "rezago" not in texto
