"""Tier 3 — clasificación de documentos del expediente por formato, nombre y contenido."""

from __future__ import annotations

import os

import pytest

from app.adaptadores.clasificador import (
    CODIGOS_FORMATO,
    TIPOS_CON_TABLAS,
    clasificar,
    clasificar_por_contenido,
    clasificar_por_nombre,
    codigo_formato,
    requiere_tablas,
)
from app.adaptadores.extractores import leer_documento
from app.dominio.modelos import TipoDocumento
from app.puertos.extraccion import DocumentoLeido

pytestmark = pytest.mark.tier3

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Aprobacion_garantia_poliza.pdf", TipoDocumento.APROBACION_GARANTIA),
        ("Poliza_cumplimiento_4540.pdf", TipoDocumento.POLIZA),
        ("Factura_FE1042.xml", TipoDocumento.FACTURA),
        ("Planilla_PILA_noviembre.pdf", TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL),
        ("Acta_de_recibo_satisfaccion.pdf", TipoDocumento.ACTA_RECIBO),
        ("Informe_del_contratista_01.pdf", TipoDocumento.INFORME_CONTRATISTA),
        ("Acta_de_inicio_contrato.pdf", TipoDocumento.ACTA_INICIO),
        ("Antecedentes_procuraduria_contraloria.pdf", TipoDocumento.ANTECEDENTES),
        ("Certificacion_bancaria_bancolombia.pdf", TipoDocumento.CERTIFICACION_BANCARIA),
        ("Soporte_SST_y_ambiental.pdf", TipoDocumento.SOPORTE_SST_AMBIENTAL),
        ("Modificacion_contrato_otrosi_1.pdf", TipoDocumento.MODIFICACION_CONTRATO),
    ],
)
def test_clasificar_por_nombre_documentos_ejecucion(nombre: str, esperado: TipoDocumento) -> None:
    assert clasificar_por_nombre(nombre) is esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        (
            "Constancia de APROBACION DE GARANTIA. GARANTIA APROBADA el 20/11/2026.",
            TipoDocumento.APROBACION_GARANTIA,
        ),
        (
            "GARANTIA UNICA DE CUMPLIMIENTO. ASEGURADORA Seguros del Estado. AMPARO cumplimiento. VIGENCIA 2026.",
            TipoDocumento.POLIZA,
        ),
        (
            "FACTURA ELECTRONICA DE VENTA. CUFE abc123. NIT EMISOR 901498034. VALOR TOTAL 10318193.",
            TipoDocumento.FACTURA,
        ),
        (
            "PLANILLA INTEGRADA DE LIQUIDACION DE APORTES. SEGURIDAD SOCIAL. SALUD, PENSION y ARL.",
            TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        ),
        (
            "ACTA DE RECIBO A SATISFACCION de bienes y servicios recibidos.",
            TipoDocumento.ACTA_RECIBO,
        ),
        (
            "INFORME DEL CONTRATISTA. PERIODO REPORTADO: noviembre de 2026. EJECUCION DE ACTIVIDADES.",
            TipoDocumento.INFORME_CONTRATISTA,
        ),
        (
            "ACTA DE INICIO. FECHA DE INICIO DE EJECUCION: 25/11/2026.",
            TipoDocumento.ACTA_INICIO,
        ),
        (
            "CERTIFICADO DE ANTECEDENTES. PROCURADURIA GENERAL DE LA NACION. NO REGISTRA SANCIONES.",
            TipoDocumento.ANTECEDENTES,
        ),
        (
            "CERTIFICACION BANCARIA. CUENTA DE AHORROS numero 12345.",
            TipoDocumento.CERTIFICACION_BANCARIA,
        ),
        (
            "SEGURIDAD Y SALUD EN EL TRABAJO. Entrega de ELEMENTOS DE PROTECCION PERSONAL y POSCONSUMO.",
            TipoDocumento.SOPORTE_SST_AMBIENTAL,
        ),
        (
            "OTROSI No. 1. PRORROGA DEL CONTRATO y ADICION AL CONTRATO.",
            TipoDocumento.MODIFICACION_CONTRATO,
        ),
        (
            "COMPAÑIA MUNDIAL DE SEGUROS S.A. ASEGURADO SENA. GARANTIZAR EL PAGO DE LOS PERJUICIOS DERIVADOS.",
            TipoDocumento.POLIZA,
        ),
    ],
)
def test_clasificar_por_contenido_documentos_ejecucion(texto: str, esperado: TipoDocumento) -> None:
    documento = DocumentoLeido(nombre="anexo_sin_nombre.pdf", paginas=(texto,))
    assert clasificar_por_contenido(documento) is esperado
    assert clasificar(documento)[0] is esperado


def test_tipos_con_tablas_incluyen_los_documentos_de_ejecucion() -> None:
    for tipo in (
        TipoDocumento.POLIZA,
        TipoDocumento.APROBACION_GARANTIA,
        TipoDocumento.FACTURA,
        TipoDocumento.PLANILLA_SEGURIDAD_SOCIAL,
        TipoDocumento.ACTA_RECIBO,
    ):
        assert tipo in TIPOS_CON_TABLAS
        assert requiere_tablas(tipo) is True
    assert requiere_tablas(TipoDocumento.ANTECEDENTES) is False


def _muestra_por_contenido() -> list[tuple[str, ...]]:
    """Rutas de ``doc/`` agrupadas por contenido, en un orden que no cambia entre procesos.

    Cada grupo es un caso aparte para que xdist los reparta: en una sola prueba, el
    reconocimiento óptico de toda la carpeta ocupaba casi todo el tiempo del push. Las copias
    idénticas van juntas porque la lectura se guarda por huella y así se leen una vez.
    """
    if not os.path.isdir(CARPETA_MUESTRA):
        return []
    from app.servicios.huellas import sha256_archivo
    from app.servicios.ingesta import rutas_admitidas

    grupos: dict[str, list[str]] = {}
    for ruta in sorted(rutas_admitidas(CARPETA_MUESTRA)):
        grupos.setdefault(sha256_archivo(ruta), []).append(ruta)
    return [tuple(rutas) for rutas in grupos.values()]


_MUESTRA = _muestra_por_contenido()
_TIPOS_OBLIGATORIOS = {
    "CO1_PCCNTR_10147763.pdf": TipoDocumento.CONTRATO,
    "CO1_PCCNTR_10147763_En ejecución.pdf": TipoDocumento.CONTRATO,
    "BB-MÍNIMA_CUANTÍA_CO1.PCCNTR.10147763 GRAN COMERCIALIZADORA _2026.pdf": (
        TipoDocumento.CERTIFICADO_REPOSITORIO
    ),
}
_TIPOS_SI_ESTAN = {
    "CUM_100087722_0 VELEZ.pdf": TipoDocumento.POLIZA,
    "CertificadoComercial38781120261109103141.pdf": TipoDocumento.CERTIFICACION_BANCARIA,
}


@pytest.mark.skipif(not _MUESTRA, reason="No existe la carpeta doc/.")
def test_la_muestra_conserva_los_archivos_que_se_verifican() -> None:
    nombres = {os.path.basename(ruta) for rutas in _MUESTRA for ruta in rutas}
    assert len(nombres) >= 21
    assert _TIPOS_OBLIGATORIOS.keys() <= nombres


@pytest.mark.skipif(not _MUESTRA, reason="No existe la carpeta doc/.")
@pytest.mark.parametrize("numero", range(len(_MUESTRA)))
def test_clasificacion_de_los_archivos_de_muestra_no_cambia(numero: int) -> None:
    from app.servicios.ingesta import clasificar_documentos

    rutas = _MUESTRA[numero]
    clasificados = {c.documento.nombre: c.tipo for c in clasificar_documentos(rutas)}

    assert clasificados.keys() == {os.path.basename(ruta) for ruta in rutas}
    for nombre, tipo in clasificados.items():
        esperado = (_TIPOS_OBLIGATORIOS | _TIPOS_SI_ESTAN).get(nombre, tipo)
        assert tipo is esperado, nombre


def test_un_texto_sin_codigo_no_tiene_formato() -> None:
    assert codigo_formato(DocumentoLeido(nombre="sin.pdf", paginas=("texto",))) is None


def test_gccon_f031_y_informe_supervision_no_se_clasifican_como_contrato_ni_estudios_previos() -> None:
    assert "GCCON-F-031" not in CODIGOS_FORMATO

    por_codigo = DocumentoLeido(
        nombre="GCCON-F-031_Contrato.pdf",
        paginas=("GCCON-F-031 V.05\nCONTRATO NRO. CO1.PCCNTR.10147763",),
    )
    assert clasificar_por_nombre(por_codigo.nombre) is None
    assert clasificar(por_codigo) == (TipoDocumento.DESCONOCIDO, "GCCON-F-031")

    informe_citando_ep = DocumentoLeido(
        nombre="Informe de supervision MC-RS-CGAO-032-2026.docx",
        paginas=(
            "INFORME DE SUPERVISIÓN – CONTRATOS DE BIENES Y SERVICIOS\n"
            "Soporte verificado contra estudios previos GCCON-F-046.\n"
            "ASEGURADORA Seguros del Estado. AMPARO cumplimiento. VIGENCIA 2026. TOMADOR.",
        ),
    )
    assert clasificar_por_contenido(informe_citando_ep) is None
    tipo, _ = clasificar(informe_citando_ep)
    assert tipo is TipoDocumento.DESCONOCIDO


def test_gccon_f032_designacion_supervisor_se_clasifica_como_designacion_y_no_como_planilla() -> None:
    texto_f032 = (
        "GCCON-F-032 V.03\n"
        "FORMATO DE DESIGNACIÓN DE SUPERVISOR Y/O APOYO A LA SUPERVISIÓN\n"
        "En caso de presentar incompatibilidad deberá manifestarlo por escrito.\n"
        "Garantizar actas de iniciación, suspensión y liquidación del contrato.\n"
        "Exigir el cumplimiento del Sistema de seguridad social integral y parafiscales."
    )
    doc_con_codigo = DocumentoLeido(
        nombre="GCCON-F-032DESIGNACIONDELSUPERVISOR_contrato.pdf",
        paginas=(texto_f032,),
    )
    assert clasificar_por_nombre(doc_con_codigo.nombre) is TipoDocumento.DESIGNACION_SUPERVISOR
    assert clasificar_por_contenido(doc_con_codigo) is TipoDocumento.DESIGNACION_SUPERVISOR
    assert clasificar(doc_con_codigo) == (TipoDocumento.DESIGNACION_SUPERVISOR, "GCCON-F-032")

    doc_sin_codigo = DocumentoLeido(
        nombre="designacion.pdf",
        paginas=(texto_f032.replace("GCCON-F-032 V.03\n", ""),),
    )
    assert clasificar_por_contenido(doc_sin_codigo) is TipoDocumento.DESIGNACION_SUPERVISOR
    assert clasificar(doc_sin_codigo) == (TipoDocumento.DESIGNACION_SUPERVISOR, None)

    doc_liq = DocumentoLeido(
        nombre="Acta_de_liquidacion_final.pdf",
        paginas=("ACTA DE LIQUIDACION BILATERAL. BALANCE FINANCIERO FINAL.",),
    )
    assert clasificar(doc_liq)[0] is TipoDocumento.ACTA_LIQUIDACION
