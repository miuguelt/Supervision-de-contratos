"""El respaldo ocurre fuera de la petición, pero ocurre.

Sacar la sincronización de respaldos de la petición quitó segundos de espera al supervisor. La
garantía que no se puede perder en el camino es la de antes: toda mutación persistente termina
respaldada, y las que llegan juntas se resuelven en una sola pasada más, no en una por clic.
"""

from __future__ import annotations

import threading
import types

from app import main


def _repositorio_falso():
    """Lo mínimo que la cola exige para considerarlo respaldable."""
    return types.SimpleNamespace(listar=lambda **_: [])


def test_quien_muta_no_espera_pero_el_respaldo_se_hace(monkeypatch) -> None:
    hechas: list[bool] = []
    monkeypatch.setattr(
        main, "_respaldar_ahora", lambda repo, con_zip=False: hechas.append(con_zip)
    )
    cola = main._RespaldoEnSegundoPlano()

    cola.pedir(_repositorio_falso())

    assert cola.esperar(10) is True
    assert hechas == [False]


def test_varias_marcas_seguidas_se_juntan_en_una_pasada_mas(monkeypatch) -> None:
    """Diez clics no dejan diez respaldos encolados: el estado final es uno solo."""
    empezo = threading.Event()
    seguir = threading.Event()
    pasadas: list[bool] = []

    def respaldar(_repo, con_zip=False):
        pasadas.append(con_zip)
        empezo.set()
        seguir.wait(10)

    monkeypatch.setattr(main, "_respaldar_ahora", respaldar)
    cola = main._RespaldoEnSegundoPlano()
    repositorio = _repositorio_falso()

    cola.pedir(repositorio)
    assert empezo.wait(10), "la primera pasada debe arrancar sola"
    for _ in range(10):
        cola.pedir(repositorio)
    seguir.set()

    assert cola.esperar(20) is True
    assert pasadas == [False, False]


def test_la_instantanea_pedida_mientras_trabajaba_no_se_pierde(monkeypatch) -> None:
    """Si alguna de las marcas juntadas pedía un .zip, la pasada que las resuelve lo crea."""
    empezo = threading.Event()
    seguir = threading.Event()
    pasadas: list[bool] = []

    def respaldar(_repo, con_zip=False):
        pasadas.append(con_zip)
        empezo.set()
        seguir.wait(10)

    monkeypatch.setattr(main, "_respaldar_ahora", respaldar)
    cola = main._RespaldoEnSegundoPlano()
    repositorio = _repositorio_falso()

    cola.pedir(repositorio)
    assert empezo.wait(10)
    cola.pedir(repositorio, crear_instantanea_zip=True)
    seguir.set()

    assert cola.esperar(20) is True
    assert pasadas == [False, True]


def test_un_repositorio_que_no_sabe_listar_no_se_respalda(monkeypatch) -> None:
    hechas: list[bool] = []
    monkeypatch.setattr(
        main, "_respaldar_ahora", lambda repo, con_zip=False: hechas.append(con_zip)
    )
    cola = main._RespaldoEnSegundoPlano()

    cola.pedir(object())

    assert hechas == []


def test_el_modo_sincrono_respalda_dentro_de_la_peticion(monkeypatch) -> None:
    """``SUPERVISION_RESPALDO_SINCRONO=1`` devuelve el comportamiento anterior, sin hilos."""
    hechas: list[bool] = []
    monkeypatch.setenv("SUPERVISION_RESPALDO_SINCRONO", "1")
    monkeypatch.setattr(
        main, "_respaldar_ahora", lambda repo, con_zip=False: hechas.append(con_zip)
    )
    cola = main._RespaldoEnSegundoPlano()

    cola.pedir(_repositorio_falso(), crear_instantanea_zip=True)

    assert hechas == [True], "en modo síncrono ya está hecho cuando pedir() regresa"
