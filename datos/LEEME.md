# Serie del índice de precios al consumidor

La aplicación indexa cotizaciones antiguas para saber si un precio quedó desfasado por el
paso del tiempo y no por sobrecosto. Para eso necesita la serie del IPC del DANE en este
archivo:

    datos/ipc_dane.csv

Con dos columnas y una fila por mes:

```csv
periodo,indice
2026-01,100.00
2026-02,100.85
```

`periodo` va en formato `aaaa-mm` e `indice` es el número índice publicado por el DANE, con
la base que el DANE tenga vigente. Lo que importa para la indexación es la relación entre dos
meses de la misma serie, no la base.

Mientras el archivo no exista, la regla PR-07 informa la antigüedad de la cotización y dice
que no pudo indexarla. La aplicación no inventa una inflación.

El archivo no se versiona: cada equipo descarga la serie vigente del DANE.
