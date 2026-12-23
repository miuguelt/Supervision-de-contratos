"""Memoria del reconocimiento óptico: no se repite el trabajo ni se recuerda una falla."""

from __future__ import annotations

import io
import os
from pathlib import Path
import threading
import time

import pytest

from app.adaptadores import extractores, memoria_ocr


class LectorFalso:
    """Doble de RapidOCR: cuenta las lecturas y detecta si dos hilos entran a la vez."""

    def __init__(self, texto: str = "POLIZA 123", espera: float = 0.0) -> None:
        self.texto, self.espera = texto, espera
        self.llamadas = self.dentro = self.maximo = 0
        self.falla = False

    def __call__(self, _imagen: object) -> tuple[list, None]:
        self.llamadas += 1
        self.dentro += 1
        self.maximo = max(self.maximo, self.dentro)
        time.sleep(self.espera)
        self.dentro -= 1
        if self.falla:
            raise RuntimeError("motor ocupado")
        caja = [[0, 0], [100, 0], [100, 20], [0, 20]]
        return ([[caja, self.texto, 0.9]] if self.texto else []), None


@pytest.fixture
def carpeta(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SUPERVISION_CACHE_OCR", str(tmp_path / "ocr"))
    return tmp_path / "ocr"


@pytest.fixture
def lector(carpeta: Path, monkeypatch) -> LectorFalso:
    falso = LectorFalso()
    monkeypatch.setattr(extractores, "_obtener_rapidocr", lambda: falso)
    return falso


def _png(color: int) -> bytes:
    from PIL import Image

    bufer = io.BytesIO()
    Image.new("RGB", (12, 12), (color, color, color)).save(bufer, format="PNG")
    return bufer.getvalue()


def test_la_misma_pagina_se_lee_una_vez_y_cada_tratamiento_aparte(lector: LectorFalso) -> None:
    normal = extractores.MotorOcrRapid()
    assert normal.reconocer((_png(1), _png(1), _png(2))) == ("POLIZA 123",) * 3
    assert lector.llamadas == 2
    assert extractores.MotorOcrRapid().reconocer((_png(1),)) == ("POLIZA 123",)
    assert lector.llamadas == 2
    extractores.MotorOcrRapid(suavizar_puntos=True).reconocer((_png(1),))
    assert lector.llamadas == 3


def test_otra_version_del_motor_vuelve_a_leer(lector: LectorFalso, monkeypatch) -> None:
    motor = extractores.MotorOcrRapid()
    motor.reconocer((_png(1),))
    monkeypatch.setattr(extractores, "version", lambda _: "9.9")
    motor.reconocer((_png(1),))
    assert lector.llamadas == 2

    def _ausente(_nombre: str) -> str:
        raise extractores.PackageNotFoundError

    monkeypatch.setattr(extractores, "version", _ausente)
    assert extractores._version_rapidocr() == "desconocida"


def test_una_pagina_en_blanco_se_recuerda_y_una_falla_no(lector: LectorFalso) -> None:
    motor = extractores.MotorOcrRapid()
    lector.falla = True
    assert motor.reconocer((_png(1),)) == ("",)
    lector.falla, lector.texto = False, ""
    assert motor.reconocer((_png(1),)) == ("",)
    assert motor.reconocer((_png(1),)) == ("",)
    assert lector.llamadas == 2


def test_dos_hilos_no_usan_el_motor_a_la_vez_ni_repiten_la_pagina(lector: LectorFalso) -> None:
    lector.espera = 0.05
    motor = extractores.MotorOcrRapid()
    hilos = [threading.Thread(target=motor.reconocer, args=((_png(c),),)) for c in (1, 1, 2, 2)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert lector.maximo == 1
    assert lector.llamadas == 2


def test_windows_solo_lee_lo_pendiente_y_no_recuerda_vacios(carpeta: Path, monkeypatch) -> None:
    recibidas: list[list[bytes]] = []

    def _leer(imagenes) -> tuple[str, ...]:
        recibidas.append(list(imagenes))
        return tuple("" if imagen == b"b" else "texto" for imagen in imagenes)

    monkeypatch.setattr(extractores, "reconocer_imagenes_windows", _leer)
    motor = extractores.MotorOcrWindows()
    assert motor.reconocer((b"a", b"b")) == ("texto", "")
    assert motor.reconocer((b"a", b"b")) == ("texto", "")
    assert recibidas == [[b"a", b"b"], [b"b"]]


def test_la_memoria_apagada_o_danada_obliga_a_leer(carpeta: Path, monkeypatch) -> None:
    assert memoria_ocr.guardar_texto("m", b"x", "ñandú")
    assert memoria_ocr.recordar_texto("m", b"x") == "ñandú"
    assert memoria_ocr.recordar_texto("otro", b"x") is None
    (archivo,) = carpeta.rglob("*.json")
    for contenido in ("{", "[]", '{"texto": 3}'):
        archivo.write_text(contenido, encoding="utf-8")
        assert memoria_ocr.recordar_texto("m", b"x") is None

    monkeypatch.setenv("SUPERVISION_CACHE_OCR", "")
    assert not memoria_ocr.guardar_texto("m", b"x", "a")
    assert memoria_ocr.recordar_texto("m", b"x") is None
    monkeypatch.delenv("SUPERVISION_CACHE_OCR")
    assert memoria_ocr.carpeta_memoria() == os.path.join("datos", "cache", "ocr")


def test_un_disco_que_falla_no_interrumpe_la_lectura(carpeta: Path, monkeypatch) -> None:
    def _lleno(*_args, **_kwargs) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(memoria_ocr.os, "replace", _lleno)
    assert not memoria_ocr.guardar_texto("m", b"x", "a")
    assert not list(carpeta.rglob("*.tmp"))
    monkeypatch.setattr(memoria_ocr.os, "makedirs", _lleno)
    assert not memoria_ocr.guardar_texto("m", b"y", "a")
