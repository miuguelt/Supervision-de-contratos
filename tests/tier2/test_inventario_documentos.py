"""Tier 2 — inventario de documentos guardado en disco.

Clasificar un expediente completo tarda más de un minuto en frío. El inventario guarda el
resumen que la interfaz necesita y lo vuelve a servir mientras la carpeta no cambie. Aquí se
comprueba lo que de verdad importa: que se reutilice cuando debe, que se invalide cuando el
expediente cambia y que ningún fallo de disco tumbe la petición que lo consulta.
"""

from __future__ import annotations

import json
import os

import pytest

from app.servicios import inventario_documentos as inventario

pytestmark = pytest.mark.tier2


def _resumen(nombre: str, tipo: str = "estudios_previos") -> dict[str, object]:
    """Resumen de un documento con las mismas claves que produce la interfaz."""
    return {
        "nombre": nombre,
        "tipo": tipo,
        "paginas": 3,
        "paginas_sin_texto": [],
        "visualizable": nombre.lower().endswith(".pdf"),
        "previsualizable": True,
        "codigo_formato": None,
        "error": "",
    }


@pytest.fixture
def expediente(tmp_path):
    """Carpeta de expediente con tres archivos en ``fuentes`` y sus rutas ordenadas."""
    fuentes = tmp_path / "fuentes"
    fuentes.mkdir()
    rutas = []
    for nombre in ("acta.pdf", "contrato.pdf", "factura.xml"):
        destino = fuentes / nombre
        destino.write_bytes(b"contenido de " + nombre.encode("utf-8"))
        rutas.append(str(destino))
    return str(tmp_path), tuple(rutas)


def _contador(rutas):
    """Constructor de prueba que cuenta cuántas veces se le pidió clasificar."""
    llamadas = {"veces": 0}

    def construir() -> list[dict[str, object]]:
        llamadas["veces"] += 1
        return [_resumen(os.path.basename(ruta)) for ruta in rutas]

    return construir, llamadas


# --------------------------------------------------------------------------------------
# Escritura y reutilización
# --------------------------------------------------------------------------------------


def test_el_inventario_se_escribe_en_salidas(expediente) -> None:
    carpeta, rutas = expediente
    construir, _ = _contador(rutas)

    inventario.resumen_con_inventario(carpeta, rutas, construir)

    ruta = inventario.ruta_inventario(carpeta)
    assert os.path.isfile(ruta)
    with open(ruta, encoding="utf-8") as archivo:
        guardado = json.load(archivo)
    assert guardado["version"] == inventario.VERSION_INVENTARIO
    assert [entrada[0] for entrada in guardado["firma"]] == [
        "fuentes/acta.pdf",
        "fuentes/contrato.pdf",
        "fuentes/factura.xml",
    ]
    assert len(guardado["documentos"]) == 3


def test_la_segunda_lectura_no_vuelve_a_clasificar(expediente) -> None:
    carpeta, rutas = expediente
    construir, llamadas = _contador(rutas)

    primera = inventario.resumen_con_inventario(carpeta, rutas, construir)
    segunda = inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert llamadas["veces"] == 1
    assert segunda == primera


def test_el_orden_servido_es_el_de_los_archivos(expediente) -> None:
    carpeta, rutas = expediente

    def construir_al_reves() -> list[dict[str, object]]:
        return [_resumen(os.path.basename(ruta)) for ruta in reversed(rutas)]

    servido = inventario.resumen_con_inventario(carpeta, rutas, construir_al_reves)

    assert [doc["nombre"] for doc in servido] == ["acta.pdf", "contrato.pdf", "factura.xml"]
    desde_disco = inventario.leer_inventario(carpeta, rutas)
    assert [doc["nombre"] for doc in desde_disco] == [
        "acta.pdf",
        "contrato.pdf",
        "factura.xml",
    ]


# --------------------------------------------------------------------------------------
# Invalidación
# --------------------------------------------------------------------------------------


def test_cambiar_el_contenido_de_un_archivo_invalida(expediente) -> None:
    carpeta, rutas = expediente
    construir, llamadas = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    # Otro tamaño y otra marca de tiempo: no se depende de la granularidad del reloj.
    with open(rutas[0], "wb") as archivo:
        archivo.write(b"un contenido claramente distinto y mas largo")
    estado = os.stat(rutas[0])
    os.utime(rutas[0], ns=(estado.st_atime_ns, estado.st_mtime_ns + 10_000_000))

    inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert llamadas["veces"] == 2


def test_agregar_un_archivo_invalida(expediente) -> None:
    carpeta, rutas = expediente
    construir, llamadas = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    nuevo = os.path.join(carpeta, "fuentes", "poliza.pdf")
    with open(nuevo, "wb") as archivo:
        archivo.write(b"poliza")
    ampliadas = tuple(sorted([*rutas, nuevo]))
    construir_ampliado, llamadas_ampliado = _contador(ampliadas)

    inventario.resumen_con_inventario(carpeta, ampliadas, construir_ampliado)

    assert llamadas["veces"] == 1
    assert llamadas_ampliado["veces"] == 1
    assert len(inventario.leer_inventario(carpeta, ampliadas)) == 4


def test_quitar_un_archivo_invalida(expediente) -> None:
    carpeta, rutas = expediente
    construir, _ = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    os.remove(rutas[-1])
    reducidas = rutas[:-1]
    construir_reducido, llamadas_reducido = _contador(reducidas)

    servido = inventario.resumen_con_inventario(carpeta, reducidas, construir_reducido)

    assert llamadas_reducido["veces"] == 1
    assert len(servido) == 2


def test_subir_la_version_invalida(expediente, monkeypatch) -> None:
    carpeta, rutas = expediente
    construir, llamadas = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    monkeypatch.setattr(
        inventario, "VERSION_INVENTARIO", inventario.VERSION_INVENTARIO + 1
    )
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert llamadas["veces"] == 2


def test_un_archivo_que_desaparece_no_deja_firma(expediente) -> None:
    carpeta, rutas = expediente
    inexistente = (*rutas, os.path.join(carpeta, "fuentes", "no-esta.pdf"))

    assert inventario.firma_de_archivos(carpeta, inexistente) is None
    assert inventario.leer_inventario(carpeta, inexistente) is None


# --------------------------------------------------------------------------------------
# Resistencia a un inventario inservible
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "contenido",
    [
        b"{no es json",
        json.dumps({"version": 1}).encode("utf-8"),
        json.dumps(
            {"version": 1, "firma": [], "documentos": [{"nombre": "acta.pdf"}]}
        ).encode("utf-8"),
        json.dumps(["una lista, no un objeto"]).encode("utf-8"),
    ],
)
def test_un_inventario_inservible_reclasifica_sin_fallar(expediente, contenido) -> None:
    carpeta, rutas = expediente
    ruta = inventario.ruta_inventario(carpeta)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "wb") as archivo:
        archivo.write(contenido)
    construir, llamadas = _contador(rutas)

    assert inventario.leer_inventario(carpeta, rutas) is None
    servido = inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert llamadas["veces"] == 1
    assert len(servido) == 3
    # El inventario quedó reescrito y la siguiente lectura ya lo aprovecha.
    assert inventario.leer_inventario(carpeta, rutas) is not None


def test_no_se_escribe_un_resumen_parcial(expediente) -> None:
    carpeta, rutas = expediente

    escrito = inventario.escribir_inventario(carpeta, rutas, [_resumen("acta.pdf")])

    assert escrito is False
    assert not os.path.isfile(inventario.ruta_inventario(carpeta))


def test_no_se_escribe_un_resumen_con_claves_ajenas(expediente) -> None:
    carpeta, rutas = expediente
    documentos = [_resumen(os.path.basename(ruta)) for ruta in rutas]
    documentos[0]["tipo_confirmado_por_usuario"] = True

    assert inventario.escribir_inventario(carpeta, rutas, documentos) is False
    assert not os.path.isfile(inventario.ruta_inventario(carpeta))


def test_si_no_se_puede_escribir_el_resumen_se_devuelve_igual(
    expediente, monkeypatch
) -> None:
    carpeta, rutas = expediente
    construir, llamadas = _contador(rutas)

    def negar(*_args, **_kwargs):
        raise PermissionError("el antivirus tiene el archivo abierto")

    monkeypatch.setattr(inventario.os, "replace", negar)
    servido = inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert llamadas["veces"] == 1
    assert len(servido) == 3
    assert not os.path.isfile(inventario.ruta_inventario(carpeta))
    # El temporal no queda tirado en la carpeta de salidas.
    salidas = os.path.join(carpeta, "salidas")
    assert not [n for n in os.listdir(salidas) if n.endswith(".tmp")]


def test_eliminar_el_inventario_cuando_el_expediente_queda_vacio(expediente) -> None:
    carpeta, rutas = expediente
    construir, _ = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    assert inventario.eliminar_inventario(carpeta) is True
    assert not os.path.isfile(inventario.ruta_inventario(carpeta))
    # Borrarlo dos veces no es un error.
    assert inventario.eliminar_inventario(carpeta) is False


# --------------------------------------------------------------------------------------
# Ramas de borde
# --------------------------------------------------------------------------------------


def test_un_archivo_en_otra_unidad_queda_en_la_firma_por_su_nombre(
    expediente, monkeypatch
) -> None:
    carpeta, rutas = expediente

    def otra_unidad(*_args, **_kwargs):
        raise ValueError("no hay ruta relativa entre dos unidades")

    monkeypatch.setattr(inventario.os.path, "relpath", otra_unidad)
    firma = inventario.firma_de_archivos(carpeta, rutas)

    assert [entrada[0] for entrada in firma] == ["acta.pdf", "contrato.pdf", "factura.xml"]


def test_lo_que_no_es_una_lista_de_documentos_no_se_escribe(expediente) -> None:
    carpeta, rutas = expediente

    assert inventario.escribir_inventario(carpeta, rutas, "no es una lista") is False
    assert not os.path.isfile(inventario.ruta_inventario(carpeta))


def test_no_se_escribe_el_resumen_de_un_archivo_inexistente(expediente) -> None:
    carpeta, _ = expediente
    ausente = os.path.join(carpeta, "fuentes", "no-esta.pdf")

    escrito = inventario.escribir_inventario(carpeta, (ausente,), [_resumen("no-esta.pdf")])

    assert escrito is False


def test_ordenar_respeta_el_resumen_cuando_los_nombres_no_corresponden(expediente) -> None:
    _, rutas = expediente
    con_repetidos = [_resumen("acta.pdf"), _resumen("acta.pdf"), _resumen("contrato.pdf")]
    de_otro_expediente = [_resumen("otro.pdf")]

    assert inventario.ordenar_como_rutas(rutas, con_repetidos) == con_repetidos
    assert inventario.ordenar_como_rutas(rutas, de_otro_expediente) == de_otro_expediente


def test_un_inventario_con_la_firma_al_dia_pero_documentos_danados_no_se_usa(
    expediente,
) -> None:
    carpeta, rutas = expediente
    construir, _ = _contador(rutas)
    inventario.resumen_con_inventario(carpeta, rutas, construir)

    ruta = inventario.ruta_inventario(carpeta)
    with open(ruta, encoding="utf-8") as archivo:
        guardado = json.load(archivo)
    guardado["documentos"] = [{"nombre": "acta.pdf"}]
    with open(ruta, "w", encoding="utf-8") as archivo:
        json.dump(guardado, archivo)

    assert inventario.leer_inventario(carpeta, rutas) is None


def test_un_temporal_que_no_se_puede_borrar_no_tumba_la_escritura(
    expediente, monkeypatch
) -> None:
    carpeta, rutas = expediente
    documentos = [_resumen(os.path.basename(ruta)) for ruta in rutas]

    def negar(*_args, **_kwargs):
        raise PermissionError("el archivo está tomado")

    monkeypatch.setattr(inventario.os, "replace", negar)
    monkeypatch.setattr(inventario.os, "remove", negar)

    assert inventario.escribir_inventario(carpeta, rutas, documentos) is False
