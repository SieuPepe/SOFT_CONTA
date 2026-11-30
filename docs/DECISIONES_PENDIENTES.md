# Decisiones pendientes y cómo quedan en el código

SPEC §15 y AGENTS.md: no se inventan; se dejan interfaces, stubs o valores configurables.

| Decisión (SPEC §15) | Dónde queda preparado |
| --- | --- |
| Nombre del producto | Nombre provisional `soft-conta` en `pyproject.toml` |
| Modelo de IA | `ai/__init__.py`: interfaz `ModeloLocal`; `SinModelo` por defecto |
| Formato de exportación TicketBAI del cliente | M2 (Fase 1). Sin código aún |
| Lector de facturas existente | M1 (Fase 1). `ai/extraction` vacío |
| Convenios colectivos | M7 (Fase 2) |
| Frecuencia de repetición de avisos | M6 (Fase 1) |
| Pagos a cuenta del IS en Gipuzkoa | Anotado en `pendientes` del paquete `gipuzkoa/2026`; no se incluye el 202 |
| Servicios de la Hacienda Foral / colaborador social | Fase posterior (§7.3) |
| Consulta TicketBAI de recibidas automatizable | Fase 1 (M1) |
| Proveedor de datos del Registro Mercantil | Fase 3 (alta web) |
| Validación de certificados para el alta web | Fase 3 |
| Tramos y precios de licencias | Fase 3 |
| Consulta legal | — |

## Otras cuestiones abiertas detectadas en Fase 0

- **Datos normativos sin verificar.** El paquete `rules/territories/gipuzkoa/2026`
  solo recoge lo que dice SPEC §10. Todo está marcado `por_verificar` y **no hay
  plazos** hasta cotejarlos con el calendario oficial de la Hacienda Foral.
  Las periodicidades de 303, 111 y 115 quedan «pendiente».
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
