# ADR-013. Identidad de documentos y contratos al cargar

- **Estado:** aceptada
- **Fecha:** 2026-12-23
- **Ámbito:** `_projects/Supervision de contratos`
- **Complementa:** ADR-002 y ADR-005

## Contexto

Cargar dos veces el mismo archivo lo guardaba como `nombre (2).pdf`. El Paso 1 abría un contrato
nuevo en cada carga, aunque hubiera uno abierto. En la base local, un mismo proceso llegó a tener
cuatro contratos, cada uno con su propia bitácora y sus propios documentos.

## Decisión

1. **Un documento es su contenido.** Se compara la huella SHA-256, no el nombre. Un repetido no se
   guarda y se informa. El mismo nombre con otro contenido se conserva como una versión aparte.
2. **Un proceso tiene un contrato.** `app/dominio/destino_carga.py` decide el destino:
   - gana el contrato con el mismo número de proceso;
   - si ningún documento es de un tipo que aporte ese número, vale el único proceso que citen;
   - sin esa coincidencia, gana el que ya tenga al menos la mitad de los archivos recibidos;
   - si se sabe que es de otro proceso, debe tenerlos todos.
3. **Se busca solo entre los contratos del propietario.** No se revela ni se modifica uno ajeno.
4. **Se recibe aparte y se incorpora al final.** Los archivos se leen en una carpeta temporal. Un
   paquete dañado no deja residuos en el contrato.
5. **El borrador se integra al analizar.** A veces el número solo se conoce en ese momento. El
   borrador sin trabajo propio pasa a su contrato y se retira después de comprobar las huellas.
6. **Si todo estaba cargado, no se hace nada más.** No hay lectura, análisis ni asiento.

## Consecuencias

- No cambia el esquema de la base: las huellas se calculan solo para archivos del mismo tamaño.
- El ejemplo sigue la misma regla y reutiliza su contrato.
- Los contratos analizados que ya estaban repetidos no se fusionan: pueden tener trabajo distinto.
- Los soportes de modificación quedan fuera: tienen su propia carpeta y su propia bitácora.
- Sin un número de proceso legible, un archivo compartido entre dos cargas pequeñas puede llevarlas
  al mismo contrato. El aviso siempre dice a cuál llegaron.
