"""Candado único para modificar un análisis guardado.

``repositorio.guardar`` reescribe el análisis completo. Si dos peticiones leen, cambian cada
una su parte y guardan, la última borra lo que hizo la otra: una recepción registrada en el
almacén por el enlace público desaparecía si el supervisor guardaba un pago al mismo tiempo.
Por eso todas las rutas que modifican un análisis comparten este candado.

Reglas de uso:

* Leer el cuerpo o los archivos de la petición antes de tomarlo, y releer el análisis dentro.
* No hacer ``await``, OCR ni consultas de red mientras se tiene tomado: lo costoso se calcula
  afuera y se aplica sobre la versión recién leída.
"""

from __future__ import annotations

import threading

CANDADO_ANALISIS = threading.RLock()
