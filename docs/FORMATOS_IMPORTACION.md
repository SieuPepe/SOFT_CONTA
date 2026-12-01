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

## Facturas recibidas o emitidas (formato propio provisional)

Acción `importar_facturas` (empresa, tipo `recibida`|`emitida`, fichero). Una fila
**por tipo de IVA** de cada factura; las filas de una misma factura repiten serie,
número, NIF, total y retención. Columnas obligatorias:

| serie | numero | fecha | nif | nombre | clave | base | tipo_iva | cuota | total |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

Opcionales: `pais` (ES por defecto), `deducible` (sí/no), `naturaleza` (`bienes` o `servicios`;
**obligatoria en operaciones intracomunitarias**, para el modelo 349), `contrapartida`
(subcuenta de gasto o ingreso), `vencimiento`, `rectificativa` (sí/no),
`ret_clave` (`actividades_economicas` o `arrendamiento`), `ret_base`, `ret_tipo`, `ret_cuota`.

- `clave`: `sujeta`, `exenta`, `no_sujeta`, `isp` (inversión del sujeto pasivo) o
  `intracomunitaria`.
- `tipo_iva` y `ret_tipo` en porcentaje (`21`, `10`, `4`…).
- Las facturas ya registradas se omiten (no se duplican).
- Las dudosas (NIF no válido, total que no cuadra, cuota que no corresponde al tipo,
  tipo de IVA no previsto en el paquete normativo, sin cuenta de gasto/ingreso…)
  se importan **pendientes de revisión** y no se contabilizan hasta revisarlas.

> El formato de exportación del software TicketBAI de cada cliente está pendiente
> (SPEC §15). Cuando se conozca se añadirá un importador específico que convierta
> a este mismo modelo.

## Extractos bancarios

Acción `importar_extracto` (empresa, cuenta, fichero, formato).

- **Norma 43** (`formato=norma43`, por defecto): el fichero estándar que dan todos los
  bancos españoles («Cuaderno 43»). Se comprueba que es de la cuenta indicada, que
  está en euros y que los totales y el saldo final cuadran; si no, no se importa nada.
- **CSV** (`formato=csv`): columnas `fecha;concepto;importe` (opcionales `fecha_valor`,
  `referencia`). El importe es positivo si entra dinero y negativo si sale.
- Los movimientos ya importados se omiten, aunque los extractos se solapen.
- Extractos en PDF: pendiente (se hará con el lector de documentos de M1).

## Conciliación

`conciliar_banco` solo concilia sola una operación cuando hay **un único candidato
claro**: una factura contabilizada, pendiente, del mismo importe exacto y fechas
compatibles (o, si hay varias, la única que el concepto del banco cita por número,
NIF o nombre), o una regla de conciliación («COMISION» → 626…). Si una factura
podría corresponder a más de un movimiento, no se asigna sola. Lo demás queda
pendiente para `conciliar_movimiento`. Los cobros y pagos parciales aún no están
disponibles.

## Facturas electrónicas: TicketBAI y Facturae (XML oficiales)

Acción `importar_facturas_electronicas`: detecta el formato de cada fichero (pueden mezclarse en un ZIP).

### TicketBAI

Acción `importar_facturas_electronicas` (empresa, fichero `.xml` o `.zip` con varios, contrapartida opcional).
Lee el fichero de alta TicketBAI (esquema oficial 1.2, «urn:ticketbai:emision»), el mismo para
cualquier software TicketBAI de Álava, Bizkaia o Gipuzkoa:

- Si el **emisor** es la empresa → factura **emitida**; si la empresa es un **destinatario** →
  factura **recibida** (proveedores con TicketBAI).
- Desglose: S1 → sujeta; S2 → inversión del sujeto pasivo; E5 → entrega intracomunitaria (bienes);
  E1–E4/E6 → exenta; no sujeta por reglas de localización en servicios a un cliente de otro Estado
  de la UE → servicio intracomunitario (modelo 349); resto de no sujetas → no sujeta.
- Facturas simplificadas sin destinatario → cliente «sin identificar».
- Van a **revisión**: regímenes especiales (claves distintas de 01, 02, 07, 11, 12, 13), recargo de
  equivalencia, rectificativas por sustitución, ventas por cuenta de terceros, destinatarios con
  documento distinto del NIF-IVA, varios destinatarios.
- No se comprueba la firma electrónica del fichero. Las ya registradas se omiten.

### Facturae (3.2, 3.2.1 y 3.2.2)

Formato estatal de factura electrónica (esquemas oficiales de facturae.gob.es). Emitida si el
vendedor es la empresa; recibida si lo es el comprador. Un fichero puede traer varias facturas.

- IVA (código 01): una línea por tipo. Al 0 %: exenta si la línea lo indica (evento 01), no sujeta
  (evento 02), operación intracomunitaria si el tercero es de otro Estado de la UE (falta indicar
  bienes o servicios: queda para revisar); en cualquier otro caso, a revisión.
- Retenciones de IRPF (código 04): Facturae no dice si son de actividades económicas o de
  arrendamiento; se indica al importar (`clave_retencion`, por defecto actividades económicas).
- Van a revisión: otros impuestos (IGIC, IPSI…), recargo de equivalencia, otra moneda, copias,
  recapitulativas y rectificaciones íntegras. No se comprueba la firma electrónica.

## Facturas en PDF o foto (lector propio)

Acción `leer_facturas` (empresa, fichero `.pdf`, `.jpg`, `.png`, `.tif` o `.zip`, contrapartida opcional).
Lee facturas en PDF con texto, PDF escaneado o foto (OCR local con Tesseract), en castellano, euskera o inglés, sin servicios externos ni IA:

- **Recibidas** por defecto.
- **Emitidas**: el PDF que genera el programa TicketBAI de la propia empresa (lleva impreso su código
  TicketBAI, `TBAI-<NIF de la empresa>-…`). Así se cargan las emitidas cuando ese programa no exporta
  el XML. El cliente es el otro NIF de la factura; la primera de cada cliente va a revisión.
- PDF cuyos datos están en formularios internos (así los genera, por ejemplo, FakturaBAI): se leen igual.

- NIF del proveedor (solo NIF con dígito de control válido; distinto del de la empresa). Si el PDF
  trae impreso el código TicketBAI, se contrastan NIF y fecha.
- Número y fecha de factura por sus etiquetas («Factura nº», «Zenbakia / Número», «Faktura zk.», «Invoice No.», «Fecha»,
  «Data», «Date»…); la fecha de vencimiento si aparece.
- Importes: se acepta solo una combinación de bases y cuotas que cuadre con los tipos de IVA del
  paquete normativo y con el total (bases + cuotas − retención = total). Si no cuadra, no se lee.
- Siempre a revisión: la primera factura de cada proveedor, varias lecturas posibles, NIF de la
  empresa ausente, número con forma distinta de la habitual del proveedor, retención cuyo tipo
  (actividades/arrendamiento) no se conoce aún.
- **Fotos y PDF escaneados**: OCR local con Tesseract (sin servicios externos). Todo lo leído por OCR
  va **siempre a revisión**: una cifra mal reconocida podría cuadrar por casualidad. Lo ilegible no se lee.
- No se leen (se registran a mano): PDF con contraseña, facturas con operaciones exentas o no sujetas.

Instalación del OCR: el programa gratuito **Tesseract OCR** con los idiomas español, euskera e inglés
(en Windows, instalador de Tesseract; ruta por defecto `C:\Program Files\Tesseract-OCR`, o la indicada
en la variable `SOFT_CONTA_TESSERACT`) y la biblioteca Pillow (`python -m pip install pillow`).
