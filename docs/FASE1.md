# Fase 1 — MVP de uso interno

Estado por módulo (SPEC §14, Fase 1):

| Módulo | Estado |
| --- | --- |
| M1 Facturas recibidas | **Lector propio de PDF** (local, sin IA: NIF con dígito de control, número, fecha, código TicketBAI impreso, importes que deben cuadrar aritméticamente; castellano, euskera e inglés; la primera factura de cada proveedor y lo dudoso, a revisión), **XML TicketBAI y Facturae**, registro manual e importación CSV, validación de NIF, duplicados, propuesta de cuenta (aprendida por proveedor), contabilización automática, lo dudoso a revisión. Fotos y PDF escaneados con **OCR local (Tesseract)**, siempre a revisión. **Pendiente**: lectura de la imagen del QR, descarga de fuentes autorizadas |
| M2 Facturas emitidas | Importación de XML TicketBAI (cualquier software TicketBAI) y Facturae, y CSV propio |
| M3 Contabilidad | Fase 0 + contabilización automática de facturas, bancos y liquidaciones |
| M4 Bancos y tesorería | Norma 43 y CSV, conciliación automática prudente, reglas, conciliación manual, previsión de tesorería. **Pendiente**: PDF, PSD2 (más adelante), cobros/pagos parciales |
| Libros IVA | Libro de facturas expedidas y recibidas |
| 349 (operaciones intracomunitarias) | Relación de operadores por clave (entregas, adquisiciones, servicios prestados y recibidos) desde las facturas, rectificativas aparte, aviso de periodicidad mensual (> 50.000 €). Letras de clave por verificar |
| IVA periódico (300/320; 303 desde 2027), 390, 110/111, 115 | Borrador casilla a casilla con origen de cada cifra, avisos de datos que faltan, validación cruzada con la contabilidad, marcar como presentada (con justificante) y contabilizar liquidación y pago |
| M6 Calendario y avisos | Vencimientos (perfil fiscal × plazos del paquete), avisos locales que se repiten hasta marcar la declaración como presentada, con lo que falta (facturas sin revisar/contabilizar, banco sin conciliar). Antelación configurable (valor provisional: 15 días; la frecuencia definitiva está pendiente, SPEC §15). Datos para el servidor limitados a P3 (`core/calendar/sincronizacion.py`); el envío por correo es de Fase 3. **El paquete de Gipuzkoa aún no tiene plazos**: hasta cargar los oficiales verificados, el calendario lo avisa y no genera vencimientos |
| M10 Cuadro de mando | Próximas declaraciones, tesorería y saldos, ingresos/gastos, IVA y retenciones del trimestre, facturas por revisar, cobros/pagos pendientes; cada cifra indica la consulta que la detalla |
| M11 Asistente | Chat con **intérprete por reglas (sin IA)**: entiende en español las peticiones de SPEC §8.2 y otras (ingresos/gastos/resultado de un periodo, facturas de un proveedor, borradores, marcar presentado, conciliar, contabilizar, cargar ficheros, saldos, avisos, mayor, deshacer…). Pregunta cuando algo es ambiguo o falta; las cifras salen siempre de una consulta del catálogo con su origen; ningún cambio sin «sí» explícito; mismos permisos y mismo resultado que los menús. Se usa con `python -m app --usuario NOMBRE chat`. **Pendiente para el final**: intérprete con modelo de IA local (ver `docs/DECISIONES_PENDIENTES.md`) |

## Normativa de Gipuzkoa (actualizado 2026-12-01)

Modelos cotejados con las fichas oficiales y plazos cargados del calendario fiscal
oficial: ver `docs/ACTUALIZACION_ANUAL.md` (incluye cómo actualizarlo cada año).
En 2026 el IVA periódico es el **300**/**320** y el 4T se liquida en el **390**; desde 2027,
el nuevo **303**. Retenciones: **110** (trimestral) o **111** (mensual, grandes empresas).
**Alcance**: pymes por debajo del umbral de «gran empresa» del territorio (6.010.121,04 € en
Gipuzkoa, dato del paquete) y con tributación solo foral; el perfil fiscal rechaza las grandes
empresas (SPEC §1 y §3).

## Lo que NO está verificado (importante)

- **Números de casilla** de los borradores (300/320/390, 110/111, 115): aparecen como «pendiente». El borrador
  indica la descripción de cada concepto; hay que cotejarlos con los modelos vigentes
  de la Hacienda Foral de Gipuzkoa antes de usarlos para presentar.
- **Estructura de los modelos** (qué conceptos lleva cada uno) y **tipos de IVA**:
  en el paquete normativo, marcados «por verificar».
- **Rendimientos del trabajo en el 110/111**: llegarán con el módulo de nóminas (Fase 2);
  hasta entonces el borrador lo avisa y toma 0.
- **Fecha de imputación** de las facturas recibidas: se usa la de expedición. Confirmar
  el criterio foral (fecha de registro/recepción) antes del piloto.
- **Plazos oficiales cargados pendientes de tu revisión** (`python -m admin.estado_paquetes`).

## Batería de verificación

Áreas nuevas en Fase 1 (0 fallos admitidos):

- `contabilizacion_facturas`: ninguna factura errónea llega a contabilidad sin revisión
  y cada correcta se contabiliza exactamente como lo haría el agente contable.
- `conciliacion_bancaria`: ningún movimiento se concilia solo con una factura que no es
  la suya (dejarlo pendiente no es fallo; se informa de la cobertura automática).
- `calculo_declaraciones`: cada línea de los borradores de IVA (300, 320, 390), retenciones (110, 111) y 115 coincide al
  céntimo con un calculador independiente (≈ 3.000 casos por modelo, periodos mensuales
  y trimestrales).
- `cifras_chat` y `acciones_chat`: un usuario simulado hace 3.000 preguntas y 3.000 órdenes
  con frases variadas; se comprueba cifra, periodo y filtro de cada respuesta, que cada
  orden propone exactamente la acción pedida, que nada cambia sin confirmación y que el
  resultado es idéntico al del menú. Encontró un fallo real (el chat perdía el filtro de
  proveedor cuando el nombre llevaba números): corregido, regresión R005.
- `importacion_ticketbai` e `importacion_facturae`: ficheros XML generados por los agentes con su propio
  criterio se importan con exactamente las mismas líneas, total y estado.
- `contabilizacion_facturas_pdf`: ninguna factura leída de PDF queda «lista» con un dato distinto del real
  (~10.000 PDF de cinco formatos, con ruido y errores a propósito). Métrica: acierto campo a campo.
- `contabilizacion_facturas_ocr`: nada leído por OCR (fotos y PDF escaneados) queda sin revisar. Métrica de
  acierto campo a campo por OCR (99,8 % en 100 documentos sintéticos). Es lenta (~4 s por documento): la CI
  usa 60 documentos (`--empresas-ocr 3`); para una medición amplia, subir ese valor.
- `avisos`: con territorios sintéticos (modelos, condiciones y plazos aleatorios), ningún
  vencimiento o aviso falta, sobra, tiene otra fecha u otro estado (≈ 30.000 casos).

La batería encontró un fallo real de conciliación (pago asignado a otra factura del
mismo importe); está corregido y en `tests/regression` (R004).
