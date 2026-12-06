# ADR-008. Cadencia de las instantáneas de respaldo

- **Estado:** aceptada
- **Fecha:** 2026-12-04
- **Ámbito:** `_projects/Supervision de contratos`
- **Antecedente:** [ADR-002](ADR-002-persistencia-sqlite-respaldos-y-contenedores.md)

## Contexto

La suite de interfaz (`pytest -m tier4`, 69 pruebas contra un servidor real) dejó de terminar.
El síntoma era siempre el mismo y nunca una aserción: hacia el final de la corrida, `Page.goto`
sobre `GET /` agotaba sus 30 segundos y las pruebas restantes caían en error de arnés. Cada una
de ellas pasaba al correrse sola o en grupos pequeños.

No era un bloqueo mutuo. La medición, con el registro del servidor en un archivo y la latencia
tomada desde afuera, mostró inanición:

| Momento de la corrida | Peso de `respaldos/` | Latencia de `GET /salud` |
|---|---|---|
| Servidor en reposo | — | 0,004 s |
| Prueba 30, mientras respaldaba | 1,5 GB | 6,1 s |

Esa misma corrida terminó con 68 pruebas en verde y una en rojo, la número 66 de 69, cuando
`respaldos/` ya pesaba 1,8 GB. Una corrida anterior, con otro trabajo compitiendo por el disco,
se había caído desde la prueba 41 en adelante.

El mecanismo quedó a la vista en los tiempos de las propias instantáneas: cinco paquetes de
181 a 203 MB escritos en 35 segundos, uno cada 6 a 12 segundos. El hilo de respaldo recomprimía
el árbol completo —250 MB en ese momento— una vez por cada análisis, y como cada prueba carga el
expediente de ejemplo y lo analiza, el árbol crecía y el costo de cada pasada crecía con él. El
trabajo total de la suite era cuadrático. El servidor no estaba detenido: estaba compartiendo
disco, procesador y GIL con un hilo que no paraba de comprimir.

Lo que la corrida de la suite exagera también existe en producción. Un supervisor con el
archivo de un año paga ese costo en cada análisis, y la ventana de recuperación que compra no
es mejor: como solo se conservan las últimas cinco instantáneas, una por análisis cubre los
últimos cinco análisis, es decir unos minutos de trabajo.

## Decisión

1. **La copia caliente sigue siendo por mutación.** `respaldos/actual/` —la base de datos
   consistente, los documentos de cada expediente, la plantilla y el manifiesto con huellas
   SHA-256— se sincroniza en cada mutación persistente, como antes. Copia solo lo que cambió,
   así que su costo es proporcional al cambio, no al archivo.

2. **La instantánea comprimida se toma con cadencia.** El paquete `.zip` rotado es lo que
   recomprime el árbol entero, y es lo que se espacia: con `SUPERVISION_INTERVALO_INSTANTANEAS`
   segundos de distancia mínima entre dos automáticas, 900 por defecto. Con cero se conserva el
   comportamiento anterior, una por análisis. Las mismas cinco copias pasan a cubrir la jornada
   en lugar de los últimos cinco análisis, de modo que la decisión no reduce la protección: la
   ensancha.

3. **La que pide el supervisor se toma siempre.** `POST /api/respaldos/crear` y el botón
   «Crear instantánea» no consultan la cadencia. Quien la pide a mano la quiere ahora.

4. **El turno se reserva, no solo se consulta.** `instantanea_vencida` decide y marca dentro de
   un cerrojo corto, aparte del que sostiene la sincronización, para que dos peticiones seguidas
   no pidan dos paquetes del mismo estado. Cuando no hay marca en memoria —servidor recién
   arrancado— la cadencia se lee de la fecha de la instantánea más reciente en disco, así que
   reiniciar no regala una copia.

5. **La instantánea se escribe al disco sobre la marcha.** Antes se armaba completa en memoria
   con `io.BytesIO` y luego se volcaba: un proyecto de un gigabyte producía un paquete de ese
   orden dentro del proceso que atiende al supervisor. Ahora se comprime directo sobre un
   archivo provisional que se renombra al terminar, de modo que un corte no deja una instantánea
   a medias haciéndose pasar por buena. El empaquetado en memoria se conserva solo donde el
   navegador recibe el paquete en la respuesta (`/api/respaldos/exportar`).

6. **El arnés de interfaz escribe la salida del servidor a un archivo.** Antes iba a una tubería
   que nadie leía hasta el desmonte. No fue la causa de este cuelgue —se midió: cero bytes
   durante la operación normal— pero una tubería llena deja al proceso bloqueado escribiendo, y
   sin ese archivo no habría sido posible medir nada. `SUPERVISION_REGISTRO_INTERFAZ` y
   `SUPERVISION_NIVEL_REGISTRO_INTERFAZ` permiten dirigirlo y subirle el detalle.

## Medición del antes y el después

Diez vueltas de «cargar el expediente de ejemplo y analizarlo» contra un servidor real con su
propio almacén, midiendo la peor de cinco llamadas a `GET /salud` después de cada vuelta
(`SUPERVISION_INTERVALO_INSTANTANEAS` en `0` reproduce el comportamiento anterior):

| Vuelta | `respaldos/` sin cadencia | Latencia sin cadencia | `respaldos/` con cadencia | Latencia con cadencia |
|---|---|---|---|---|
| 1 | 26 MB | 0,551 s | 26 MB | 0,539 s |
| 3 | 112 MB | 1,410 s | 53 MB | 0,262 s |
| 5 | 245 MB | 2,386 s | 80 MB | 0,250 s |
| 7 | 391 MB | 3,350 s | 108 MB | 0,260 s |
| 10 | 608 MB | 5,018 s | 149 MB | 0,296 s |

La medición se repite con `herramientas/medir_cadencia_respaldos.py <intervalo> <vueltas>`.

Sin cadencia la latencia crece de forma lineal con el archivo; con cadencia se queda plana
entre 0,25 y 0,54 segundos. En la vuelta diez son diecisiete veces menos espera y cuatro veces
menos disco. Extrapolado a los treinta y dos análisis que hace la suite de interfaz, la curva
anterior pasa de los treinta segundos de espera de Playwright, que es exactamente lo que se
observó.

## Consecuencias

- La suite de interfaz termina: 69 de 69 pruebas en verde, con los mismos treinta y dos
  análisis que antes la dejaban a medias. La corrida pasa de un paquete por análisis a uno o
  dos en toda la corrida, según lo que tarde.
- El supervisor deja de esperar segundos por una pantalla mientras el disco comprime: en la
  medición, cinco segundos en la vuelta diez pasaron a tres décimas, y la espera dejó de crecer
  con el archivo.
- Entre dos instantáneas automáticas, lo que respalda la pérdida de un disco es la copia
  caliente de `respaldos/actual/`, que sí está al día. El paquete rotado es para reconstruir en
  otra máquina, no para el minuto anterior.
- `SUPERVISION_INTERVALO_INSTANTANEAS=0` devuelve el comportamiento anterior sin tocar código,
  para quien prefiera pagar el costo.

## Alternativas descartadas

- **Desactivar las instantáneas solo en las pruebas.** Habría dejado la suite verde y el
  problema intacto donde importa, en el equipo del supervisor.
- **Subir el tiempo de espera de Playwright.** Mueve el umbral sin quitar el trabajo
  cuadrático: con el archivo de un año vuelve a agotarse.
- **Respaldar en otro proceso.** Resuelve la competencia por el GIL pero no la del disco, y
  agrega un proceso que hay que vigilar y apagar. La cadencia quita el trabajo en lugar de
  moverlo.
- **Instantánea incremental, solo de lo que cambió.** Es el camino correcto si algún día la
  cadencia no alcanza, pero rompe la propiedad que hoy hace útil al paquete: cada `.zip` se
  importa solo, sin cadena de anteriores.
