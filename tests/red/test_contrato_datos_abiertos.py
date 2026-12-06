"""Contrato contra los conjuntos públicos reales de ``datos.gov.co``.

Estas pruebas salen a internet, así que quedan fuera de la integración continua y de la
ejecución normal. Se corren a propósito:

    python -m pytest -m red -q

Para qué sirven: el adaptador declara en ``CAMPOS_REQUERIDOS`` los campos que lee de cada
conjunto. Socrata publica en la cabecera ``X-SODA2-Fields`` los campos que el conjunto tiene.
Si el portal deja de publicar un campo, el informe empezaría a salir incompleto sin que nada
lo advierta: estas pruebas son las que lo advierten.

Un campo **nuevo** en el portal no es deriva y no falla. Solo falla un campo que **falta**, o
una respuesta que no es 200.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx
import pytest

from app.adaptadores.cliente_datos_abiertos import AGENTE
from app.adaptadores.secop_abierto import CAMPOS_REQUERIDOS
from app.config import cargar as cargar_configuracion

pytestmark = pytest.mark.red

TIEMPO_ESPERA = httpx.Timeout(30.0, connect=10.0)


def _conjuntos() -> list[tuple[str, str]]:
    """Conjuntos configurados, con el rótulo con el que se nombran en el informe."""
    config = cargar_configuracion()
    return [
        ("contratos", config.dataset_contratos),
        ("procesos", config.dataset_procesos),
        ("proponentes", config.dataset_proponentes),
        ("garantías", config.dataset_garantias),
        ("facturas", config.dataset_facturas),
        ("adiciones", config.dataset_adiciones),
        ("modificaciones", config.dataset_modificaciones),
        ("proveedores", config.dataset_proveedores),
    ]


@pytest.fixture(scope="module")
def cliente() -> httpx.Client:
    config = cargar_configuracion()
    encabezados = {"Accept": "application/json", "User-Agent": AGENTE}
    if config.token_socrata:
        encabezados["X-App-Token"] = config.token_socrata
    with httpx.Client(
        base_url=f"https://{config.dominio_socrata}",
        timeout=TIEMPO_ESPERA,
        headers=encabezados,
    ) as abierto:
        yield abierto


@pytest.fixture(scope="module")
def respuestas(cliente) -> dict[str, httpx.Response]:
    """Una consulta por conjunto, reutilizada por las pruebas para no repetir tráfico."""
    recogidas: dict[str, httpx.Response] = {}
    for _, dataset in _conjuntos():
        recogidas[dataset] = cliente.get(f"/resource/{dataset}.json", params={"$limit": "1"})
    return recogidas


@pytest.mark.parametrize(("rotulo", "dataset"), _conjuntos())
def test_el_conjunto_sigue_respondiendo(rotulo, dataset, respuestas) -> None:
    respuesta = respuestas[dataset]

    assert respuesta.status_code == 200, (
        f"El conjunto de {rotulo} ({dataset}) respondió {respuesta.status_code}. "
        "Si el conjunto se retiró o cambió de identificador, hay que actualizar la "
        "configuración antes de que el análisis lo reporte como fuente caída."
    )


@pytest.mark.parametrize(("rotulo", "dataset"), _conjuntos())
def test_el_conjunto_sigue_publicando_los_campos_que_el_adaptador_lee(
    rotulo, dataset, respuestas
) -> None:
    respuesta = respuestas[dataset]
    if respuesta.status_code != 200:
        pytest.fail(f"El conjunto de {rotulo} ({dataset}) no respondió 200.")

    crudo = respuesta.headers.get("X-SODA2-Fields", "")
    assert crudo, (
        f"El conjunto de {rotulo} ({dataset}) no publicó la cabecera X-SODA2-Fields, "
        "así que no se puede comprobar su esquema."
    )
    publicados = set(json.loads(crudo))
    declarados = CAMPOS_REQUERIDOS[dataset]
    ausentes = sorted(declarados - publicados)

    assert not ausentes, (
        f"El conjunto de {rotulo} ({dataset}) dejó de publicar {', '.join(ausentes)}. "
        f"Tipos que sí publica: {respuesta.headers.get('X-SODA2-Types', 'sin dato')}. "
        "Mientras eso siga así, el informe saldrá sin esos datos y sin avisar."
    )


@pytest.mark.parametrize(("rotulo", "dataset"), _conjuntos())
def test_el_conjunto_publica_su_fecha_de_corte(rotulo, dataset, respuestas) -> None:
    """Sin fecha de corte no se puede decir de cuándo son los datos, y el rezago queda
    invisible. No falla si el conjunto está rezagado: eso lo informa el análisis."""
    respuesta = respuestas[dataset]
    if respuesta.status_code != 200:
        pytest.fail(f"El conjunto de {rotulo} ({dataset}) no respondió 200.")

    crudo = respuesta.headers.get("X-SODA2-Truth-Last-Modified") or respuesta.headers.get(
        "Last-Modified", ""
    )
    assert crudo, f"El conjunto de {rotulo} ({dataset}) no publica su fecha de corte."

    corte = parsedate_to_datetime(crudo)
    assert corte <= datetime.now(timezone.utc) + timedelta(days=1), (
        f"El conjunto de {rotulo} ({dataset}) declara un corte en el futuro: {crudo}."
    )


def test_la_declaracion_del_adaptador_cubre_los_conjuntos_configurados() -> None:
    """Si alguien agrega un conjunto a la configuración sin declarar sus campos, esta prueba
    lo detecta sin salir a la red."""
    configurados = {dataset for _, dataset in _conjuntos()}

    assert set(CAMPOS_REQUERIDOS) == configurados
