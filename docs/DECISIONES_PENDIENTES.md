# Decisiones pendientes y cómo quedan en el código

SPEC §15 y AGENTS.md: no se inventan; se dejan interfaces, stubs o valores configurables.

| Decisión (SPEC §15) | Dónde queda preparado |
| --- | --- |
| Nombre del producto | Nombre provisional `soft-conta` en `pyproject.toml` |
| Modelo de IA | `ai/__init__.py`: interfaz `ModeloLocal`; `SinModelo` por defecto. **Decidido (30/11/2026): se deja para el final del proyecto.** Mientras tanto el chat usa el intérprete por reglas (`ai/chat/interprete.py`) |
| Formato de exportación TicketBAI del cliente | **Resuelto (2026-12-01)**: importación del XML TicketBAI oficial (`core/invoices/ticketbai.py`, acción `importar_facturas_electronicas`), válida para cualquier software TicketBAI y también para facturas recibidas |
| Lector de facturas existente | **Decidido (2026-12-01)**: no se reaprovecha (usa un agente de IA externo). Lector propio local y sin IA: `core/invoices/lector_pdf.py`, acción `leer_facturas`. OCR local con Tesseract para fotos y PDF escaneados (siempre a revisión) |
| Convenios colectivos | M7 (Fase 2) |
| Frecuencia de repetición de avisos | M6 (Fase 1) |
| Pagos a cuenta del IS en Gipuzkoa | **Cerrado (2026-12-01)**: el 202 solo es para entidades con tributación conjunta, que quedan fuera de alcance (SPEC §3). Ninguna empresa piloto tributa conjuntamente ni supera el umbral de gran empresa |
| Servicios de la Hacienda Foral / colaborador social | Fase posterior (§7.3) |
| Consulta TicketBAI de recibidas automatizable | Fase 1 (M1) |
| Proveedor de datos del Registro Mercantil | Fase 3 (alta web) |
| Validación de certificados para el alta web | Fase 3 |
| Tramos y precios de licencias | Fase 3 |
| Consulta legal | — |

## Otras cuestiones abiertas detectadas en Fase 0

- **Modelos y plazos de Gipuzkoa** (2026-12-01): cotejados con las fichas oficiales y
  cargados desde el calendario fiscal oficial (ver `docs/ACTUALIZACION_ANUAL.md`).
  Corrigen SPEC §10: el IVA periódico de 2026 es el **300** (el 4T va en el 390) o el
  **320** (grandes empresas); desde 2027, el **303** (OF 418/2026). Retenciones: **110**
  trimestral y **111** mensual solo para grandes empresas. **Plazos cargados «pendientes
  de revisión humana»**: revisar y firmar con `admin.actualizar_plazos --revisado-por`.
- **Pendiente**: casillas oficiales de los borradores; resumen anual del 390 (hoy el
  borrador calcula la liquidación del último periodo); 390 de 2027 (con el 303 el 4T ya no va
  en el 390).
- **Cuadro de cuentas PGC PyMEs** (`core/accounting/pgc_pymes.csv`): transcrito,
  pendiente de cotejar con el texto consolidado del BOE (RD 1515/2007 y RD 1/2021).
- **Firma de paquetes normativos.** Hoy se comprueban huellas SHA-256 y solo se
  aceptan paquetes «desarrollo». La firma con clave del entorno administrador
  queda para Fase 3 (`rules/common/paquete.py`, `VerificadorFirma`).
- **Datos de empresa desde la licencia.** Mientras no hay licencias, las empresas
  piloto se dan de alta con la acción `alta_empresa` (solo administrador). Una vez
  creadas, NIF, razón social y domicilio no se pueden modificar.
- **Identificación de usuarios.** La interfaz provisional identifica al usuario por
  su nombre, sin contraseña. Antes de usar el programa con más de una persona hay
  que añadir autenticación local.
- **Formas jurídicas y regímenes de IVA del perfil**: lista inicial genérica
  (`core/calendar/perfil.py`); revisar con las empresas piloto.

## Tareas aplazadas al final del proyecto

- **Asistente con IA local** (SPEC §8.3). Elegir el modelo (1,5–3 B, cuantizado) probando
  candidatos en PCs de 8 y 16 GB; implementar un intérprete con la misma interfaz
  `ai.chat.Interprete` que el de reglas (que quedará como respaldo para equipos lentos);
  el modelo solo elige acción y parámetros: las cifras siguen saliendo del catálogo (P4/P5).
  Debe superar las áreas `cifras_chat` y `acciones_chat` de la batería con 0 fallos.
  Incluir aquí también las consultas libres en SQL de solo lectura sobre vistas (SPEC §8.2).

## Alcance del producto (decidido 2026-12-01)

Pymes por debajo del umbral de «gran empresa» de su territorio (Gipuzkoa: 6.010.121,04 €,
tabla `alcance` del paquete normativo), con tributación solo foral y no obligadas a presentar
el modelo 347 (condición de uso: el programa no lo genera). Las operaciones intracomunitarias
y el modelo 349 sí se cubren.

Pendiente del 349: cotejar las letras de clave (E, A, S, I) con la OF 126/2020; operaciones
triangulares (T) y el detalle de las rectificaciones (periodo y base rectificados) se completan a mano. Diseño genérico: el
umbral es un dato del paquete; los modelos de grandes empresas (320, 111 y 115 mensuales)
se describen en el paquete, pero `guardar_perfil_fiscal` rechaza los perfiles de gran empresa.
