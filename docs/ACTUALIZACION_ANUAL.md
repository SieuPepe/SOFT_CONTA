# Actualización anual de la normativa (paquetes normativos)

Cada territorio y ejercicio tiene su paquete en `rules/territories/<territorio>/<año>/`.
Un modelo de un ejercicio se calcula **siempre** con el paquete de ese ejercicio.
Todo cambio requiere **revisión humana** (SPEC §9.2): las herramientas proponen y
una persona revisa y firma.

## Calendario de tareas (Gipuzkoa)

| Cuándo | Qué hacer |
| --- | --- |
| **Diciembre** (la Diputación publica el calendario del año siguiente) | Crear el paquete del año nuevo, revisar modelos y cargar sus plazos |
| **Enero** (se publican los plazos de enero: 4T, diciembre y modelos anuales del año anterior) | Volver a cargar los plazos del paquete del año **anterior** y del actual |
| **Cada vez que salga una Orden Foral** que cambie modelos o plazos | Revisar el paquete afectado |
| **Cuando el programa avise** «plazo oficial aún no publicado» | Cargar de nuevo los plazos |

## Vigilancia automática mensual del calendario oficial

El **día 1 de cada mes** el servidor de tareas automáticas (hoy GitHub Actions,
`.github/workflows/vigilancia-calendario.yml`; en Fase 3, el servidor central) ejecuta:

```
python -m admin.vigilancia_calendario --aplicar --informe informe
```

Descarga el calendario fiscal oficial (mes a mes) de cada territorio y lo compara con los
plazos de los paquetes del año anterior, del actual y del siguiente:

- **Sin novedades**: no hace nada.
- **Fechas nuevas, cambiadas o retiradas**: las escribe en el paquete como
  **pendientes de revisión** (las fechas ya firmadas que no cambian conservan su firma) y abre
  una *pull request* con el informe. Nada llega a los usuarios hasta que una persona la revisa,
  firma con `admin.actualizar_plazos … --revisado-por "Nombre"` y la integra.
- **Solo avisos** (plazos aún sin firmar, falta el paquete del año siguiente en
  noviembre/diciembre): abre una incidencia (*issue*) con el informe.
- **Error de descarga**: la ejecución falla y GitHub lo notifica por correo.

Se puede lanzar a mano desde GitHub (Actions → «Vigilancia del calendario fiscal» → *Run
workflow*) o en local sin `--aplicar` para ver solo el informe. Requisito en GitHub:
*Settings → Actions → General → «Allow GitHub Actions to create and approve pull requests»*.

## Pasos

### 1. Ver el estado de los paquetes

```bash
python -m admin.estado_paquetes
```

Muestra, por paquete, los plazos cargados, los periodos sin plazo publicado, los
datos «por verificar» y quién revisó los plazos.

### 2. Crear el paquete del año nuevo (solo la primera vez)

```bash
python -m admin.nuevo_ejercicio gipuzkoa 2028
```

Copia el del año anterior, deja los plazos vacíos y marca **todo** como «por verificar».

### 3. Revisar los modelos con las fichas oficiales

Para cada modelo del paquete, abrir su ficha oficial
(`https://www.gipuzkoa.eus/es/web/ogasuna/impuestos/modelo/<número>`) y comprobar:
quién está obligado, periodicidad, periodos, plazo y Orden Foral. Corregir
`paquete.json` (campos `aplica_si`, `periodicidad`, `fuente`) y poner
`"verificacion": "verificado"` con la referencia a la ficha y su fecha de lectura.

Ejemplo real: en 2027 el IVA pasa del 300/320 al nuevo **303** (Orden Foral 418/2026).

Tras editar, volver a sellar: `python -m admin.sellar_paquete rules/territories/gipuzkoa/2028`.

### 4. Cargar los plazos del calendario oficial

```bash
python -m admin.actualizar_plazos gipuzkoa 2028
```

Descarga el **calendario fiscal oficial** de la Hacienda Foral (exportación
iCalendar de gipuzkoa.eus, mes a mes porque la web corta las búsquedas largas en
200 resultados) del año y del siguiente, asigna cada fecha a su modelo y periodo,
y muestra un informe **sin cambiar nada**. Revisarlo, sobre todo los avisos
«Comprobar especialmente» y los periodos «sin plazo publicado todavía».

Si es correcto:

```bash
python -m admin.actualizar_plazos gipuzkoa 2028 --escribir --revisado-por "Nombre Apellido"
```

Escribe los plazos (con su fuente), guarda los ficheros del calendario dentro del
paquete y lo sella. Sin `--revisado-por` no escribe. Con `--pendiente-de-revision`
escribe dejando los plazos «por verificar» (el programa lo muestra así).

Sin conexión: descargar los `.ics` desde la búsqueda avanzada del calendario fiscal
(botón «Descargar calendario completo de la búsqueda (iCalendar)») y usar
`--ics fichero_2028.ics fichero_2029.ics`.

### 5. Comprobar y publicar

```bash
python -m pytest
python -m tests.agents.ejecutar
```

Si todo pasa, subir el cambio (y en Fase 3, publicar el paquete firmado).

## Cómo se asigna cada fecha a un periodo

El calendario oficial dice qué modelos vencen cada día, pero no de qué periodo
son. Para cada periodo se toma la primera fecha en la que aparece el modelo entre
15 y 62 días después del fin del periodo (240 para los anuales). Excepciones del
territorio en `rules/territories/gipuzkoa/calendario.json` (p. ej. el 300 no tiene
4T porque se declara en el 390). Ejemplos 2026: 1T → 27-4; julio y agosto → 25-9;
noviembre → 28-12.

## Gipuzkoa: datos cotejados el 1 de diciembre de 2026

| Modelo | Quién | Periodicidad | Plazo (ficha oficial) | Norma |
| --- | --- | --- | --- | --- |
| 300 (hasta 2026) | IVA régimen general | Trimestral (1T–3T) | 25 primeros días de abril, julio y octubre; el 4T va en el 390 | OF 421/2021 |
| 320 (hasta 2026) | Volumen > 6.010.121,04 € | Mensual (ene–nov) | 25 primeros días del mes siguiente; julio hasta el 25-9; diciembre en el 390 | OF 421/2021 |
| 303 (desde 2027) | IVA (trimestral o mensual) | Trimestral o mensual | 25 días; 4T y diciembre: 31 primeros días de enero | OF 418/2026 |
| 390 | IVA régimen general | Anual | 31 primeros días de enero | OF 545/2023 |
| 110 | Retenedores (no grandes empresas) | Trimestral | 25 días de abril, julio y octubre; 4T hasta el 31-1 | OF 631/2014 |
| 111 | Retenedores con volumen > 6.010.121,04 € | Mensual | 25 días del mes siguiente; julio hasta el 25-9; diciembre hasta el 31-1 | OF 631/2014 |
| 115 | Arrendamientos de inmuebles urbanos | Trimestral (mensual si > 6.010.121,04 €) | Como 110/111 | OF 662/2014 |
| 349 | Operaciones intracomunitarias | Mensual; trimestral si ≤ 50.000 € en el trimestre y los 4 anteriores | 25 días del mes siguiente; julio hasta el 25-9; diciembre/4T: 31 primeros días de enero | OF 126/2020 |
| 190 / 180 | Resúmenes anuales de retenciones | Anual | 1 al 31 de enero | OF 586/2023 / OF 677/2014 |
| 200 | Impuesto sobre Sociedades | Anual | 25 días naturales tras los 6 meses posteriores al cierre | OF 259/2026 |
| 202 | Solo entidades que tributan conjuntamente al Estado y a la Diputación | — | Plazos de la AEAT | OF 533/2016 |
