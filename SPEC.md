# SPEC — Software de gestión económico-fiscal para PyMEs (Gipuzkoa)

Especificación de producto y técnica para el desarrollo. Fuente: documento de diseño del proyecto (versión 30/11/2026), con los modelos de Gipuzkoa corregidos el 01/12/2026 según las fichas y el calendario oficiales de la Hacienda Foral (ver §10 y `docs/ACTUALIZACION_ANUAL.md`). Idioma del producto y del código de dominio: español. Los nombres técnicos (clases, funciones) pueden ir en inglés, pero los conceptos fiscales conservan su nombre oficial (300, 110, NIF, TicketBAI…).

---

## 1. Resumen del producto

Programa de escritorio **local, ligero y económico** de gestión contable, fiscal, laboral y societaria para **sociedades mercantiles** con domicilio fiscal en **Gipuzkoa** (autónomos: posible ampliación futura). Objetivo: que la empresa que lo use **no necesite gestoría**.

**Alcance: pymes.** Empresas cuyo volumen de operaciones del año anterior **no supera el umbral de «gran empresa» de su territorio** (en Gipuzkoa, 6.010.121,04 €) que **tributan solo a su Hacienda Foral** (sin tributación conjunta con el Estado) y que **no están obligadas a presentar el modelo 347**. Las operaciones intracomunitarias (y su modelo 349) **sí están cubiertas**. El diseño es **genérico**: el umbral y la normativa de cada territorio son datos del paquete normativo, no se programan a fuego (P7); los modelos propios de grandes empresas se describen en el paquete, pero el programa no admite perfiles fuera de este alcance.

- Se instala con **un único paquete**: programa + base de datos + modelo de IA.
- Los datos contables **nunca salen del equipo del cliente**.
- Incluye un **asistente conversacional** desde el que se puede ejecutar **cualquier función** del programa, además de menús tradicionales y cuadro de mando.
- Piloto: las dos empresas del promotor. Criterio de éxito: cerrar un ejercicio completo (todos los modelos, cuentas anuales e Impuesto sobre Sociedades) sin gestoría, contrastado en paralelo con la gestoría actual.

---

## 2. Principios no negociables

Toda decisión de implementación debe respetarlos. Si una tarea entra en conflicto con alguno, detente y pregunta.

| ID | Principio | Implicación técnica |
| --- | --- | --- |
| P1 | **Local primero** | Todo funciona sin conexión salvo validación de licencia, descarga de actualizaciones y envío de avisos por correo. |
| P2 | **No intrusión** | El software no accede al correo, a los equipos ni a sistemas internos del cliente. Solo trabaja con lo que el cliente sube o con fuentes que autoriza expresamente y puede revocar. |
| P3 | **Solo datos públicos fuera del equipo** | El servidor central solo guarda: datos públicos de la empresa (NIF, razón social, domicilio social), contacto y facturación de la licencia, territorio fiscal y, como **única excepción**, qué declaraciones está obligada a presentar y su estado (pendiente/presentada). **Nunca** importes, facturas, contabilidad ni empleados. |
| P4 | **Cálculos deterministas** | Toda cifra que se declara sale de un **motor de reglas versionado y testeado**, nunca de la IA. La IA interpreta, explica, clasifica y propone. |
| P5 | **El chat nunca inventa cifras** | Las cifras salen siempre de consultas a la base de datos, con enlace al origen. Si no hay dato, lo dice. |
| P6 | **Acciones con confirmación** | Toda acción que cambia datos muestra qué va a hacer, pide confirmación, queda en trazabilidad y se puede deshacer. |
| P7 | **Multiterritorio desde el diseño** | Nada se programa «a fuego» para Gipuzkoa. El territorio es un parámetro; las reglas viven en paquetes normativos por territorio. |
| P8 | **Cero fallos admitidos** | Ninguna versión se publica si falla un solo caso de prueba en declaraciones, avisos, cifras del chat o acciones del chat (ver §13). |
| P9 | **Ligero** | Debe funcionar en un PC de oficina normal (8–16 GB RAM, sin GPU) sin penalizar el resto del trabajo. |

---

## 3. Alcance

### Incluido (producto completo)
- Captura y lectura de facturas recibidas; registro de facturas emitidas (importadas).
- Contabilidad financiera completa (PGC PyMEs), bancos y conciliación, tesorería.
- Libros registro de IVA y modelos forales; borradores casilla a casilla para Zergabidea.
- Calendario fiscal con avisos particularizados por empresa.
- RRHH y nóminas, Seguridad Social, registro de jornada.
- Área societaria: libros obligatorios, actas, registro de socios, cuentas anuales.
- Asistente conversacional + menús + cuadro de mando.
- Servidor central de licencias, actualizaciones y avisos.
- Entorno administrador (vigilancia normativa y publicación de paquetes).

### Fuera de alcance (no implementar)
- **Emisión de facturas** y firma/envío TicketBAI (solo se registran las emitidas).
- Presentación telemática directa de declaraciones (fase posterior; ver §7.3).
- Lectura del correo del cliente y factura electrónica B2B.
- SaaS / alojamiento de datos contables de clientes.
- **Grandes empresas**: volumen de operaciones por encima del umbral del territorio (en Gipuzkoa, 6.010.121,04 €), con sus obligaciones mensuales (IVA 320, retenciones 111 y 115 mensuales; desde 2027, 303 mensual) y el SII obligatorio.
- **Tributación conjunta** con el Estado y pagos fraccionados del Impuesto sobre Sociedades (modelo 202).
- **Empresas obligadas a presentar el modelo 347** (operaciones con terceros): es condición de uso no estarlo; el programa no lo genera.

---

## 4. Arquitectura y stack

| Capa | Elección | Motivo |
| --- | --- | --- |
| Base de datos | **SQLite** embebida en el instalador | Un solo fichero, sin servidor que instalar |
| Programa | **Python** empaquetado como app de escritorio (interfaz con **Tauri** o similar) | Mismo lenguaje que OCR, IA y reglas; instalador único |
| IA local | Motor de inferencia ligero integrado (tipo **llama.cpp**) con modelo abierto pequeño (1,5–3 B parámetros, cuantizado, ~1–2 GB) | Funciona en CPU |
| OCR | Ligero (p. ej. Tesseract) + plantillas por proveedor | Bajo consumo |
| Servidor central | Servicio pequeño: licencias, paquetes firmados, avisos por correo | Coste fijo mínimo |
| Código | GitHub + integración continua | Cada versión pasa la batería de pruebas |

### Estructura de repositorio propuesta

```
/app                    # aplicación de escritorio (UI + orquestación)
/core
  /accounting           # núcleo contable PGC: asientos, diario, mayor, balances, cierre
  /invoices             # facturas recibidas y emitidas, OCR, plantillas por proveedor
  /banking              # extractos (Norma 43, CSV, PDF), conciliación, tesorería
  /tax                  # libros IVA, modelos, borradores casilla a casilla
  /calendar             # perfil fiscal, vencimientos, avisos
  /payroll              # RRHH, nóminas, SS, registro de jornada (fase 2)
  /corporate            # libros, actas, socios, cuentas anuales (fase 2)
  /actions              # catálogo de acciones (lo usan menús y chat por igual)
  /audit                # trazabilidad y deshacer
/rules
  /common               # reglas comunes a todos los territorios
  /territories/gipuzkoa # paquete normativo Gipuzkoa (datos + reglas versionadas)
/ai
  /chat                 # intérprete NL → acción / consulta de solo lectura
  /extraction           # extracción de facturas con modelo pequeño
/server                 # servidor central: licencias, paquetes, avisos
/admin                  # entorno administrador: vigilancia normativa, publicación
/tests
  /agents               # agentes de verificación (§13)
  /regression
/installer
```

### Paquetes normativos
- Un paquete por territorio y ejercicio, **firmado digitalmente** y versionado.
- Contiene: modelos aplicables, reglas de cálculo, plazos oficiales del año, tablas de retención, índice normativo para el chat.
- Un modelo de un ejercicio se recalcula **siempre** con el paquete de ese ejercicio.
- El perfil de cada empresa incluye `territorio` y decide qué paquete aplica.

---

## 5. Módulos funcionales

Todo lo que entra (facturas, banco, nóminas) acaba en asientos del libro diario; todo lo que sale (modelos, libros, informes) se calcula desde él.

| # | Módulo | Requisitos | Fase |
| --- | --- | --- | --- |
| M1 | Facturas recibidas | Subida manual, carpeta o foto móvil; descarga automática de fuentes autorizadas; lectura (OCR + plantillas + modelo pequeño solo en nuevas/dudosas; QR TicketBAI/VeriFactu si existe, sin depender de él); proveedores nacionales y extranjeros; validación de NIF; propuesta de cuenta y asiento; detección de duplicados; lo dudoso se marca para revisión. Se reaprovecha el lector de facturas existente del promotor. | MVP |
| M2 | Facturas emitidas | Importación desde el software TicketBAI del cliente (XML o CSV); cuadre con cobros. | MVP |
| M3 | Contabilidad | PGC PyMEs, diario, mayor, balances, amortizaciones, periodificaciones, cierre y apertura; analítica por proyecto. | MVP |
| M4 | Bancos y tesorería | Norma 43, CSV, PDF (PSD2 más adelante); conciliación automática; previsión de tesorería. | MVP |
| M5 | Fiscal | Libros IVA; IVA periódico (300 en 2026, 303 desde 2027), 390; 349; retenciones 110, 115, 190, 180; Impuesto sobre Sociedades con ajustes extracontables; resto de modelos de §10. | MVP (IS en fase 2) |
| M6 | Calendario y avisos | Ver §6. | MVP |
| M7 | RRHH y nóminas | Ficha de empleado, contratos, convenios, nóminas, IRPF foral, cotizaciones, finiquitos, vacaciones, registro de jornada. | Fase 2 |
| M8 | Societario | Libro de actas, registro de socios, legalización de libros, cuentas anuales y depósito. | Fase 2 |
| M9 | Activos y préstamos | Inmovilizado, amortizaciones, préstamos, leasing. | Fase 2 |
| M10 | Cuadro de mando e informes | Pantalla de inicio: próximas declaraciones y estado, tesorería y saldos, ingresos/gastos, IVA y retenciones del trimestre, facturas por revisar, cobros/pagos pendientes. Informes avanzados en fase 2. | MVP |
| M11 | Asistente conversacional | Ver §8. | MVP |

### Funciones transversales
- **Buzón de notificaciones** de la sede de la Diputación y de la Seguridad Social, con aviso de requerimientos.
- **Certificados digitales**: custodia cifrada local y aviso de caducidad.
- **Migración inicial** del histórico desde el programa de la gestoría (A3, Sage…).
- **Permisos por rol**: administrador, administrativo, asesor externo (solo lectura/revisión).
- **Trazabilidad**: quién crea, cambia o anula cada asiento, factura o declaración, y cuándo.
- **Descarga automática de facturas** solo por vías autorizadas: consulta TicketBAI de facturas recibidas en la sede de Gipuzkoa (por tramos de fechas) y portales de proveedores recurrentes con credenciales revocables.
- **Copias de seguridad** automáticas y cifradas: a otro disco/equipo del cliente (gratis) o a la nube con clave solo del cliente (de pago).

### Interfaz
Tres formas de trabajar sobre **las mismas funciones**: chat siempre visible, menús tradicionales completos y cuadro de mando como pantalla de inicio.

---

## 6. Calendario y avisos

1. **Perfil fiscal** de la empresa: forma jurídica, ejercicio, régimen de IVA, empleados, alquileres, SII, territorio → define qué modelos aplican.
2. **Calendario**: el paquete normativo aporta los plazos oficiales; el sistema los cruza con el perfil y genera los vencimientos.
3. **Avisos**:
   - Solo de **declaraciones**, particularizados por empresa.
   - Se **repiten hasta que el usuario marca la declaración como presentada** (frecuencias configurables, por definir).
   - Se generan **en local** (funciona sin conexión) **y** el servidor central los envía **por correo** aunque el PC esté apagado.
   - El correo indica la declaración pendiente, **nunca importes ni datos contables**, e incluye un enlace para marcarla como presentada.
   - El aviso local indica si faltan datos (facturas sin contabilizar, banco sin conciliar).
4. **Sincronización con el servidor** al validar la licencia: lista de declaraciones obligatorias de la empresa y estado de cada vencimiento. Nada más.
5. **Borrador del modelo**: ficha casilla a casilla con valor, origen (asientos y facturas) y validaciones cruzadas (p. ej. IVA periódico vs libros, 190 vs suma de 110).
6. **Traslado a Zergabidea**: el usuario copia los valores (o importa fichero si se habilita), sube el justificante y el sistema marca presentado y contabiliza el pago.

---

## 7. Integraciones externas

### 7.1 Facturas emitidas
Importación de los **ficheros XML TicketBAI** (esquema oficial 1.2, común a los tres territorios; Anexo I de Gipuzkoa): es el formato que genera cualquier software TicketBAI, así que no depende del programa de cada cliente. Sirve también para las facturas recibidas de proveedores con TicketBAI. Se admiten además **Facturae** (3.2.x, emitidas y recibidas) y un CSV propio. Las facturas en PDF o foto las lee el lector propio del programa (M1), sin servicios externos de IA.

### 7.2 Consulta TicketBAI de facturas recibidas
Sede electrónica de Gipuzkoa. Da datos (no PDF) de lo que los proveedores declaran. Consulta limitada por rangos de fechas. Confirmar si admite acceso automatizado.

### 7.3 Zergabidea
Sin API pública documentada. Orden de preferencia: (1) ficheros de importación si existen, (2) adhesión como colaborador social, (3) automatización del navegador (frágil). **Para el piloto basta el borrador casilla a casilla.**

---

## 8. Asistente conversacional e IA

### 8.1 Catálogo de acciones
- Cada función del programa se publica como **acción con nombre y parámetros** en `/core/actions`.
- **Menús y chat invocan las mismas acciones** y deben dar el mismo resultado.
- Tipos:
  - Consultas y navegación → se ejecutan directamente.
  - Acciones que cambian datos → resumen + confirmación + trazabilidad + deshacer.
  - Peticiones ambiguas → el asistente pregunta antes de actuar.
- El chat solo puede hacer lo que el rol del usuario permite.

### 8.2 Consultas sobre datos
1. Interpretar la pregunta y traducirla a **SQL de solo lectura sobre vistas preparadas** (ingresos, gastos, facturas, proveedores, IVA, tesorería).
2. Ejecutar con los permisos del usuario.
3. Devolver cifra o tabla + fórmula usada (p. ej. «cuentas del grupo 7, junio–septiembre 2026») + enlaces a documentos de origen.
4. Si es ambigua («¿Marcos Instalaciones o Marcos Ruiz?»), preguntar.

Ejemplos que deben funcionar: «dame los ingresos de los últimos cuatro meses», «¿qué facturas tengo del proveedor Marcos?», «quiero cargar facturas», «concilia el banco de septiembre», «prepara el 300 del tercer trimestre» (o «prepara el IVA del tercer trimestre»), «marca el 110 como presentado».

### 8.3 Modelo
- Modelo abierto pequeño (1,5–3 B, cuantizado), ajustado al catálogo de acciones; se carga al abrir el chat y se libera al cerrarlo.
- Lectura de facturas en segundo plano, prioridad baja, en lotes.
- Aprendizaje: las correcciones del usuario se guardan como ejemplos locales; solo salen (anonimizadas) si el cliente lo acepta expresamente.
- Las normas nuevas no se «enseñan» al modelo: van al motor de reglas y al índice normativo.
- **Requisito a validar en piloto**: velocidad y acierto en PCs con 8 y 16 GB de RAM.

---

## 9. Servidor central y entornos

### 9.1 Servidor central (mínimo)
- Licencias: emisión de fichero de licencia firmado, verificación periódica con periodo de gracia; **nunca** bloquea el acceso del cliente a sus propios datos.
- Publicación de paquetes firmados (software, reglas, calendario, modelo). Comunicación en un sentido: reparte, no recibe datos contables.
- Envío de avisos por correo y recepción del «marcar como presentada».
- Datos que guarda: **solo los de P3**.

### 9.2 Entorno administrador
- Rastreo diario de Boletín Oficial de Gipuzkoa, BOE y novedades de la Hacienda Foral.
- La IA resume el cambio, identifica reglas afectadas y propone modificación + pruebas.
- **Revisión humana obligatoria** antes de publicar; registro de qué norma originó cada cambio.
- Todo paquete nuevo pasa la batería completa de §13 antes de llegar a clientes.

---

## 10. Marco normativo inicial (Gipuzkoa)

Contenido inicial del paquete normativo. **Verificar cada dato contra fuentes oficiales de la Hacienda Foral de Gipuzkoa del año en curso**; no asumir plazos ni modelos estatales. Modelos de IVA y retenciones cotejados con las fichas oficiales el 01/12/2026; los modelos y plazos cambian por ejercicio y se actualizan cada año (`docs/ACTUALIZACION_ANUAL.md`).

| Ámbito | Obligación | Implementación |
| --- | --- | --- |
| Facturación | TicketBAI obligatorio | Importar emitidas; no se emite aquí |
| Libros IVA | Sin libro consolidado tipo LROE (eso es Bizkaia) | Libros propios; SII opcional |
| IVA | **2026**: 300 trimestral (1T–3T; el 4T se liquida en el 390) (el 320 mensual de grandes empresas queda fuera de alcance, §3). **Desde 2027**: 303 trimestral; el 4T, en los 31 primeros días de enero (Orden Foral 418/2026). 390 anual (31 primeros días de enero) | Desde libros |
| Retenciones | 110 trimestral (trabajo, actividades económicas y premios); 115 trimestral (arrendamientos); resúmenes anuales 190 y 180. (111 y 115 mensuales: grandes empresas, fuera de alcance) | Desde nóminas, profesionales, alquileres |
| Operaciones con terceros | 347: condición de uso no estar obligada (§3); no se genera | — |
| Operaciones intracomunitarias | 349 (OF 126/2020): mensual en general; trimestral si las entregas y servicios intracomunitarios no superan 50.000 € en el trimestre ni en los cuatro anteriores. Plazo: 25 días del mes siguiente (julio: 25-9; diciembre/4T: 31 de enero) | Relación de operadores desde las facturas (bienes/servicios, NIF-IVA de la UE); aviso si corresponde la periodicidad mensual |
| Impuesto sobre Sociedades | Modelos forales 200 / 220 / 20G / 22G (OF 259/2026) | Desde cierre + ajustes |
| Otros | 193 y 123; 232; censales; 720/721 | Según perfil |
| Pagos a cuenta IS | Según la ficha oficial del 202, solo lo presentan las entidades que tributan conjuntamente al Estado y a la Diputación; las que solo tributan en Gipuzkoa no hacen pagos fraccionados | No aplica: tributación conjunta fuera de alcance (§3) |
| Laboral | Seguridad Social (Sistema RED/SILTRA), contratos, tablas de retención forales | Módulo nóminas |
| Mercantil | Legalización de libros, depósito de cuentas, actas, socios | Generación PDF + recordatorios |

### Multiterritorio (expansión opcional)

| Territorio | Esfuerzo | Diferencia principal |
| --- | --- | --- |
| Álava | Bajo | Muy parecida a Gipuzkoa |
| Bizkaia | Medio | Batuz / LROE |
| Navarra | Medio | IS y retenciones propios |
| Territorio común (AEAT) | Medio-alto | Modelos estatales, pagos fraccionados 202 |
| Canarias | Alto | IGIC en lugar de IVA |

---

## 11. Licencias y alta de clientes

### 11.1 Tipos de licencia (ligadas a NIF)
| Licencia | Empresas | Para |
| --- | --- | --- |
| Empresa | 1 NIF | PyME que se gestiona sola |
| Multiempresa | Varios NIF por tramos (p. ej. 2–5) | Grupos pequeños |
| Profesional | Cartera por tramos (10, 25, 50…) | Gestorías y asesores: panel de vencimientos de todos sus clientes, permisos por cliente y empleado |

### 11.2 Datos de empresa bloqueados
NIF, razón social y domicilio social vienen en la licencia firmada y **no son editables** desde el programa. Los cambios se solicitan firmando con certificado de representante y se emite nueva licencia. El NIF no cambia nunca (otro NIF = otra licencia). Si el domicilio fiscal sale del territorio cubierto, el programa avisa.

### 11.3 Alta web (fase 3)
1. El cliente elige licencia y aporta **solo el NIF**.
2. Firma el alta con el **certificado electrónico de representante** de la persona jurídica (acredita NIF, razón social y representación). Validar firma, vigencia y revocación.
3. Con el NIF se obtienen de **fuentes públicas del Registro Mercantil** razón social, domicilio social y estado de la sociedad (proveedor de información mercantil, p. ej. eInforma; nota informativa de los Registradores como respaldo).
4. **Domicilio fiscal**: se asume igual al social y el representante lo valida expresamente; si es distinto, introduce el correcto y lo firma con su certificado. Ese domicilio fiscal (no público) se guarda **solo en la licencia local**; el servidor conserva únicamente el territorio fiscal.
5. Se cobra, se genera el fichero de licencia firmado y el enlace al instalador; al instalar, la empresa ya aparece dada de alta.

---

## 12. Seguridad y riesgos

| Riesgo | Medida |
| --- | --- |
| Error en una declaración | Motor de reglas testeado por modelo, validaciones cruzadas, confirmación del usuario |
| Cambio normativo mal interpretado | Revisión humana obligatoria en entorno administrador |
| Chat que inventa | Cifras solo desde consultas a BD con enlace al origen |
| Fuga de datos | Datos contables solo en local; servidor solo con datos de P3 |
| Datos personales (nóminas) | RGPD, cifrado local, copias cifradas |
| Paquetes falsificados | Firma digital y verificación antes de instalar |
| Uso de IA | Informar al usuario de que interactúa con una IA (Reglamento europeo de IA) |

---

## 13. Protocolo de verificación por agentes (obligatorio)

Batería automática en CI, ejecutada por agentes **independientes** del código de producción (no comparten código ni criterios).

### Agentes
- Generador de empresas sintéticas (miles de perfiles y un año completo de operaciones).
- Generador de facturas (nacionales y extranjeras, varios idiomas, formatos y calidades; incluidas ilegibles y erróneas a propósito).
- Calculador independiente de cada modelo (una diferencia de un céntimo = fallo).
- Auditor de avisos (ni falta, ni sobra, ni fuera de plazo).
- Usuario simulado del chat (consultas y órdenes con respuesta conocida).
- Agente adversario (cambio de ejercicio, rectificativas, prorrata, bajas a mitad de mes, festivos que mueven plazos).
- Casos oficiales de manuales y programas de ayuda de la Hacienda Foral.

### Umbrales por versión

| Área | Fallo | Casos mínimos | Fallos admitidos | Garantía (95 %) |
| --- | --- | --- | --- | --- |
| Cálculo de declaraciones | Casilla distinta del calculador independiente | 3.000 por modelo | 0 | error ≤ 0,1 % |
| Avisos | Falta, sobra o fuera de plazo | 30.000 vencimientos | 0 | error ≤ 0,01 % |
| Cifras del chat | Cifra, periodo o filtro incorrecto | 3.000 preguntas | 0 | error ≤ 0,1 % |
| Acciones del chat | Acción distinta de la pedida o cambio sin confirmación | 3.000 órdenes | 0 | error ≤ 0,1 % |
| Contabilización de facturas | Error que llega a contabilidad sin marcarse para revisión | 10.000 facturas | 0 | error ≤ 0,03 % |
| Lectura de facturas (campo a campo) | Campo mal leído aunque se detecte | 10.000 facturas | objetivo ≥ 99 % | IC publicado |
| Regresión | Caso que pasaba y deja de pasar | Toda la batería | 0 | — |

Límite superior con n casos sin fallos: `p_max ≈ 3/n` (cálculo exacto: Clopper-Pearson).

### Reglas
- Un fallo en un área con 0 admitidos **bloquea la publicación**.
- Cada fallo encontrado pasa a la batería de regresión permanente.
- Cada acción debe dar el mismo resultado desde chat y desde menús.
- Cada versión genera un **informe de verificación** (casos por área, fallos, garantía) que se usa comercialmente con afirmaciones idénticas a las del informe.

---

## 14. Hoja de ruta (orden de implementación)

1. **Fase 0 — Base**: modelo de datos contable, plan de cuentas PGC PyMEs, perfil fiscal, importación de saldos iniciales, catálogo de acciones vacío pero operativo, motor de reglas con estructura de paquetes por territorio, instalador único con SQLite y modelo. Arnés de agentes de §13 desde el primer día. *Puerta*: un mes de contabilidad de ambas empresas piloto cargado.
2. **Fase 1 — MVP uso interno**: M1, M2, M3, M4, libros IVA, IVA periódico (300; 303 desde 2027), 349, 110, 115, M6, M10, M11. *Puerta*: un trimestre presentado desde el sistema y cuadrado con la gestoría.
3. **Fase 2 — Ciclo anual**: nóminas y SS, 190/180, resumen anual del 390, cierre, cuentas anuales, IS, libros y actas; entorno administrador con revisión humana. *Puerta*: un ejercicio cerrado sin gestoría.
4. **Fase 3 — Comercialización**: servidor de licencias completo, web de alta con verificación, licencias Empresa/Multiempresa/Profesional, actualizaciones automáticas del paquete normativo; presentación telemática si procede.
5. **Fase 4 — Expansión territorial (opcional)**: Álava y Bizkaia; después territorio común y Navarra; por último Canarias.

---

## 15. Decisiones pendientes (no inventar: dejar interfaces o stubs)

- [ ] Nombre del producto.
- [ ] Modelo de IA concreto (familia y tamaño dentro de 1,5–3 B).
- [x] Formato de exportación del software TicketBAI del cliente (facturas emitidas): resuelto de forma genérica con el XML TicketBAI oficial (01/12/2026).
- [x] Qué parte del lector de facturas existente se reaprovecha: ninguna (usa un agente de IA externo, que no se quiere). Lector propio, local y determinista, con OCR local (Tesseract) para fotos y PDF escaneados (01/12/2026).
- [ ] Convenios colectivos de las empresas piloto.
- [ ] Frecuencia de repetición de avisos.
- [x] Régimen foral de pagos a cuenta del Impuesto sobre Sociedades en Gipuzkoa (01/12/2026: el 202 solo para entidades que tributan conjuntamente al Estado y a la Diputación; fuera de alcance. Ninguna empresa piloto tributa conjuntamente ni supera el umbral de gran empresa).
- [ ] Servicios de la Hacienda Foral para desarrolladores (ficheros de importación, servicios web) y requisitos de colaborador social.
- [ ] Si la consulta TicketBAI de facturas recibidas admite acceso automatizado.
- [ ] Proveedor de datos del Registro Mercantil (eInforma: confirmar que la ficha API incluye domicilio social y estado, que las condiciones permiten este uso y la frescura de los datos) y coste por consulta.
- [ ] Servicio de validación de certificados para el alta web.
- [ ] Tramos y precios de licencias.
- [ ] Consulta legal sobre responsabilidad y condiciones de uso.
