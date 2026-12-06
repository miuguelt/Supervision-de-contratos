# ADR-001. Arquitectura del analizador de contratos del CGAO

- **Estado:** aceptada
- **Fecha:** 2026-11-25
- **Ámbito:** `_projects/Supervision de contratos`

## Contexto

El Centro de Gestión Agroempresarial del Oriente contrata por SECOP II y debe producir, por
cada contrato y cada periodo, el informe de supervisión GCCON-F-031. Hoy el supervisor lo
diligencia leyendo decenas de PDF, con tres riesgos que ya se materializaron en expedientes
reales: campos copiados de otro proceso, precios que nadie contrasta y obligaciones sin
evidencia verificable.

Al revisar el expediente de muestra `MC-RS-CGAO-032-2026` se confirmaron cuatro hechos que
condicionan cualquier diseño:

1. `community.secop.gov.co` responde `HTTP 403` al acceso automatizado. No hay forma estable
   de leer el proceso desde el portal público.
2. Los documentos del Centro traen capa de texto y nombres consistentes
   (`E.P`, `E.M`, `A.S`, `M.R`, `I.P`), y el SENA imprime el código de formato
   `GCCON-F-0xx` en el pie de sus plantillas.
3. La exportación del proceso en PDF usa dos columnas visuales: en el texto plano de la
   página los rótulos quedan en un bloque y los valores en otro.
4. Un expediente precontractual no tiene contrato firmado, ni pólizas, ni facturas, ni
   planillas, que son justamente varios campos del informe.

## Decisión

### Puertos y adaptadores con el dominio puro

El dominio —modelos, normalización, cálculos financieros y las 39 reglas— no hace entrada ni
salida. La lectura de PDF, las consultas a datos abiertos, el asistente de IA y la
persistencia viven detrás de interfaces tipadas (`app/puertos`).

La razón no es la elegancia: la compuerta de calidad del taller exige 100 % de cobertura de
funciones y ramas en el núcleo de dominio y prohíbe los mocks sobre la lógica de negocio. Con
el dominio puro, ese 100 % se alcanza con casos reales del expediente y sin un solo doble de
prueba.

### El informe se genera sobre la plantilla real, no se reconstruye

El informe se escribe llenando una plantilla derivada del propio formato del SENA, llenando
**por rótulo y no por posición**: se busca la celda que dice «VALOR INICIAL DEL CONTRATO» y se
escribe en la vecina. Así el generador sobrevive a que el SENA agregue una fila, y el
documento conserva estilos, encabezados, pie y escudo.

La aceptación es una prueba dorada: regenerar el informe del contrato real desde sus propios
campos y comparar el volcado normalizado y su huella SHA-256.

### Las fuentes externas declaran su alcance

Los datos abiertos del SECOP II publican el valor **por proceso**, no por artículo. En la
primera versión se consultaban también por ítem, y el resultado fue ruido: la aplicación
reportaba que un balón de voleibol estaba «95 % por debajo» de la mediana de contrataciones
completas. Cada fuente declara ahora su alcance (`proceso` o `item`) y el servicio le envía
solo las consultas que esa fuente puede responder con sentido.

### Ninguna fuente caída se reemplaza por un valor supuesto

Cuando una fuente no responde, el adaptador lanza `FuenteNoDisponible`, el servicio lo
registra y la regla `PR-10` deja constancia en el informe de análisis. Un hallazgo que
depende de una fuente que no contestó sale marcado con certeza `SIN_VERIFICAR`. La ausencia
de hallazgos de precio nunca debe leerse como que los precios se verificaron.

Por la misma razón, la verificación de inhabilidades (`LG-08`) entrega la lista de
verificación en lugar de afirmar un resultado que la aplicación no puede comprobar.

### El informe en blanco no se juzga como defectuoso

Las reglas que revisan el informe (`LG-06`, `LG-07`, `IN-06`, `IN-09`) se abstienen mientras
el informe sea un borrador recién precargado, y en su lugar `LG-13` avisa una sola vez que
falta diligenciarlo. Sin esta distinción, un expediente precontractual correcto producía seis
alertas de severidad alta por documentos que todavía no existen, y una herramienta que avisa
de todo no avisa de nada.

### Persistencia en PostgreSQL con respaldo en memoria

El histórico vive en el PostgreSQL nativo del equipo (`127.0.0.1:5434`), que permite comparar
precios de un mismo elemento entre procesos del Centro. Si la base no responde, la aplicación
sigue analizando y generando informes con un repositorio en memoria, y lo dice en la
interfaz: un histórico que desaparece en silencio sería peor que no tenerlo.

El resultado de esa comprobación se recuerda un minuto, porque cada intento de conexión
fallido cuesta segundos y la interfaz quedaba inservible cuando faltaba la credencial.

## Consecuencias

**A favor**

- El dominio se prueba completo y rápido, sin red ni base de datos.
- Cambiar de proveedor de IA, de fuente de precios o de motor de persistencia es escribir un
  adaptador nuevo, no tocar las reglas.
- Cada hallazgo cita su norma y su evidencia con documento y página, que es lo que un
  organismo de control pide.

**En contra**

- Hay más archivos y más indirección que en un guion que leyera los PDF y escribiera el Word.
- La extracción depende de las convenciones de nombre y formato del Centro; otro centro del
  SENA necesitaría revisar el clasificador.
- La prueba dorada falla ante cualquier cambio del formato, lo que obliga a volver a derivar
  la plantilla de forma consciente. Es el comportamiento buscado.

## Alternativas descartadas

- **Raspar el portal del SECOP II.** Devuelve `HTTP 403` y cambiaría sin aviso.
- **Delegar todo el análisis a un modelo de lenguaje.** No es reproducible ni auditable, y un
  informe de supervisión es un documento con consecuencias disciplinarias y fiscales.
- **Reconstruir el formato GCCON-F-031 desde cero con python-docx.** El resultado se parece,
  pero no es el formato del sistema de calidad del SENA.
- **Guardar cada campo del informe en su propia columna.** El formato cambia de versión; el
  JSON con los ítems de precio en tabla aparte da lo que se consulta sin quedar desactualizado.
