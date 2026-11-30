# Fase 1 — MVP de uso interno

Estado por módulo (SPEC §14, Fase 1):

| Módulo | Estado |
| --- | --- |
| M1 Facturas recibidas | Registro manual e importación CSV, validación de NIF, duplicados, propuesta de cuenta (aprendida por proveedor), contabilización automática, lo dudoso a revisión. **Pendiente**: lectura de PDF/foto (OCR + modelo pequeño), QR TicketBAI, descarga de fuentes autorizadas — dependen de decisiones de SPEC §15 |
| M2 Facturas emitidas | Importación CSV con formato propio. **Pendiente**: formato del software TicketBAI del cliente (SPEC §15) |
| M3 Contabilidad | Fase 0 + contabilización automática de facturas, bancos y liquidaciones |
| M4 Bancos y tesorería | Norma 43 y CSV, conciliación automática prudente, reglas, conciliación manual, previsión de tesorería. **Pendiente**: PDF, PSD2 (más adelante), cobros/pagos parciales |
| Libros IVA | Libro de facturas expedidas y recibidas |
| 303, 111, 115 | Borrador casilla a casilla con origen de cada cifra, avisos de datos que faltan, validación cruzada con la contabilidad, marcar como presentada (con justificante) y contabilizar liquidación y pago |
| M6 Calendario y avisos | Bloque 4 |
| M10 Cuadro de mando | Bloque 4 |
| M11 Asistente | Bloque 5 (pendiente de elegir el modelo de IA) |

## Lo que NO está verificado (importante)

- **Números de casilla** de 303, 111 y 115: aparecen como «pendiente». El borrador
  indica la descripción de cada concepto; hay que cotejarlos con los modelos vigentes
  de la Hacienda Foral de Gipuzkoa antes de usarlos para presentar.
- **Estructura de los modelos** (qué conceptos lleva cada uno) y **tipos de IVA**:
  en el paquete normativo, marcados «por verificar».
- **Rendimientos del trabajo en el 111**: llegarán con el módulo de nóminas (Fase 2);
  hasta entonces el borrador lo avisa y toma 0.
- **Fecha de imputación** de las facturas recibidas: se usa la de expedición. Confirmar
  el criterio foral (fecha de registro/recepción) antes del piloto.
- **Periodicidad** del 303, 111 y 115 (mensual/trimestral): pendiente; el borrador
  admite cualquier periodo.

## Batería de verificación

Áreas nuevas en Fase 1 (0 fallos admitidos):

- `contabilizacion_facturas`: ninguna factura errónea llega a contabilidad sin revisión
  y cada correcta se contabiliza exactamente como lo haría el agente contable.
- `conciliacion_bancaria`: ningún movimiento se concilia solo con una factura que no es
  la suya (dejarlo pendiente no es fallo; se informa de la cobertura automática).
- `calculo_declaraciones`: cada línea de los borradores 303, 111 y 115 coincide al
  céntimo con un calculador independiente.

La batería encontró un fallo real de conciliación (pago asignado a otra factura del
mismo importe); está corregido y en `tests/regression` (R004).
