# Fase 0 — Base

## Qué incluye

| Pieza (SPEC §14) | Estado | Dónde |
| --- | --- | --- |
| Modelo de datos contable (SQLite) | Hecho | `core/db/schema.sql` |
| Plan de cuentas PGC PyMEs | Hecho (por cotejar con BOE) | `core/accounting/pgc_pymes.csv` |
| Asientos, diario, mayor, sumas y saldos | Hecho | `core/accounting` |
| Perfil fiscal | Hecho | `core/calendar/perfil.py` |
| Importación de saldos iniciales y asientos | Hecho (CSV) | ver `docs/FORMATOS_IMPORTACION.md` |
| Catálogo de acciones con confirmación, trazabilidad y deshacer | Hecho | `core/actions`, `core/audit` |
| Motor de reglas con paquetes por territorio | Hecho; paquete Gipuzkoa sin verificar | `rules/` |
| Arnés de agentes de §13 | Hecho para las áreas de Fase 0 | `tests/agents` |
| Instalador único con SQLite y modelo | Pendiente (sin interfaz de escritorio ni modelo elegido) | `installer/` |

### Garantías que da el diseño

- **Ningún dato cambia sin una acción confirmada.** Disparadores de la base de datos
  rechazan cualquier escritura fuera de una operación, y registran el antes/después
  de cada fila (trazabilidad + deshacer genérico).
- **Proponer no escribe nada.** Al confirmar se vuelve a validar; si los datos han
  cambiado desde la propuesta, se pide revisarla de nuevo.
- **Deshacer** comprueba que ninguna operación posterior dependa de lo que se
  deshace.
- **Importes en céntimos enteros**: sin errores de redondeo.
- **Ejercicio cerrado = intocable** (protegido en la base de datos).
- **Paquetes normativos sellados**: si alguien modifica un fichero del paquete, no se carga.

## Batería de verificación (Fase 0)

```
python -m tests.agents.ejecutar --empresas 40 --asientos 150 --informe informes
```

Áreas (0 fallos admitidos): sumas y saldos frente a un calculador independiente,
aceptación/rechazo de asientos (incluye casos adversarios: descuadre de 1 céntimo,
fechas fuera de ejercicio, subcuentas inexistentes…), confirmación y trazabilidad
de cada acción, y deshacer exacto. Las áreas de declaraciones, avisos y chat se
añadirán con sus módulos (Fase 1).

La CI usa una semilla distinta en cada ejecución; si una falla, el informe indica
la semilla y el caso, que debe pasar a `tests/regression`.

## Puerta de la fase: un mes de contabilidad de ambas empresas piloto

Pasos (con la interfaz provisional; sustituir los datos de ejemplo por los reales):

1. `python -m app instalar --admin <tu nombre>`
2. `python -m app --usuario <tu nombre> alta_empresa nif=... "razon_social=..." "domicilio_social=..." territorio=gipuzkoa`
3. `python -m app --usuario <tu nombre> abrir_ejercicio empresa=<NIF> ejercicio=2026`
4. `python -m app --usuario <tu nombre> guardar_perfil_fiscal empresa=<NIF> ejercicio=2026 forma_juridica=SL regimen_iva=general tiene_empleados=si paga_profesionales=si tiene_alquileres=no sii=no`
5. `python -m app --usuario <tu nombre> importar_saldos_iniciales empresa=<NIF> ejercicio=2026 fichero=saldos.csv`
6. `python -m app --usuario <tu nombre> importar_asientos empresa=<NIF> fichero=asientos_mes.csv`
7. Contrastar `sumas_y_saldos` con el balance de la gestoría a fin de mes.

Repetir para la segunda empresa. Los datos reales se quedan en el fichero
`soft_conta.sqlite3` del equipo: **no se suben a GitHub** (está en `.gitignore`).
