# AGENTS.md — Instrucciones para agentes de código

Lee `SPEC.md` completo antes de empezar cualquier tarea. Es la fuente de verdad del producto.

## Reglas de trabajo
- Respeta siempre los principios P1–P9 de `SPEC.md` §2. Si una tarea choca con alguno, detente y pregunta.
- Trabaja por fases en el orden de `SPEC.md` §14. No implementes nada de fases posteriores ni de «Fuera de alcance» (§3) sin que se pida.
- Las decisiones pendientes (§15) no se inventan: deja una interfaz, un stub o un valor configurable, y anótalo.
- No inventes datos fiscales (modelos, plazos, tipos, casillas). Todo dato normativo va en el paquete del territorio (`/rules/territories/<territorio>`), con su fuente, y marcado «por verificar» si no está confirmado contra la Hacienda Foral.
- Nada específico de Gipuzkoa fuera de `/rules/territories/gipuzkoa`.
- Los cálculos fiscales son deterministas y nunca dependen de la IA.
- Toda función de usuario se expone en el catálogo de acciones (`/core/actions`); menús y chat usan las mismas acciones.
- Toda acción que cambie datos: confirmación, trazabilidad y deshacer.
- No envíes al servidor central nada fuera de lo permitido en P3.

## Calidad
- Cada cambio incluye pruebas. La batería de verificación (§13) se ejecuta en CI y un solo fallo en áreas de 0 fallos admitidos bloquea el merge.
- Cada fallo corregido añade un caso a `/tests/regression`.
- Mantén el programa ligero: sin dependencias pesadas, funcionando en CPU con 8 GB de RAM.

## Idioma
- Interfaz, mensajes al usuario y documentación: español.
- Conceptos fiscales con su nombre oficial (303, 111, NIF, TicketBAI, Zergabidea…).
