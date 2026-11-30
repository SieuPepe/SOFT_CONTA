# Formatos de importación (Fase 0)

Ficheros de texto CSV con separador **punto y coma** (`;`), primera línea de
cabecera. Se aceptan UTF-8 y Windows-1252 (lo que guarda Excel en español).
Las líneas que empiezan por `#` se ignoran.

**Importes**: `1234,56`, `1.234,56` o `1234.56`. Se rechaza cualquier importe con
más de dos decimales o ambiguo (por ejemplo `1.234` sin decimales): el programa
nunca adivina una cifra.

**Subcuentas**: de 4 a 12 dígitos y deben colgar de una cuenta de 3 dígitos del
PGC PyMEs (p. ej. `5720001` cuelga de `572`). Si una subcuenta no existe y la fila
trae su nombre, se crea; el resumen previo a la confirmación lo indica.

## Saldos iniciales → asiento de apertura

Acción `importar_saldos_iniciales` (empresa, ejercicio, fichero). Columnas:

| subcuenta | nombre | debe | haber |
| --- | --- | --- | --- |

El saldo va en `debe` (deudor) o en `haber` (acreedor), nunca en los dos. El total
debe cuadrar. Se graba con fecha de inicio del ejercicio; solo puede haber uno.
Ejemplo: [`ejemplos/saldos_iniciales.csv`](ejemplos/saldos_iniciales.csv).

## Asientos

Acción `importar_asientos` (empresa, fichero). Columnas:

| asiento | fecha | subcuenta | nombre_subcuenta | concepto | debe | haber | documento |
| --- | --- | --- | --- | --- | --- | --- | --- |

`asiento` agrupa las líneas de un mismo asiento (es tu numeración; el programa
asigna la suya). `fecha` en formato `AAAA-MM-DD`, igual en todas las líneas del
asiento. Cada asiento debe cuadrar. Si un solo asiento tiene un error, no se
importa nada y se indica cuál falla.
Ejemplo: [`ejemplos/asientos.csv`](ejemplos/asientos.csv).

La conversión desde el formato de exportación del programa de la gestoría
(A3, Sage…) se hará cuando se sepa cuál es (migración inicial, SPEC §5).
