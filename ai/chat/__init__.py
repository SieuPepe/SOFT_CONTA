"""Asistente conversacional (M11, SPEC §8).

El chat no tiene acciones propias: traduce la petición a una acción del
catálogo (``core.actions``) con sus parámetros, y el ``Servicio`` aplica
permisos, confirmación, trazabilidad y deshacer igual que en los menús.

Intérpretes:
* ``InterpreteReglas`` (``ai.chat.interprete``): determinista, en español, sin IA.
* PENDIENTE (anotado para el final del proyecto): intérprete con modelo de IA
  local (SPEC §8.3, modelo por decidir, §15). Implementará la misma interfaz
  ``Interprete`` y el de reglas quedará como respaldo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Pregunta:
    parametro: str                                   # parámetro que falta o hay que aclarar
    texto: str                                       # pregunta que se hace al usuario
    opciones: list[tuple[str, Any]] = field(default_factory=list)  # (etiqueta, valor); vacía = respuesta libre
    tipo: str = "texto"                              # texto | fichero | entero | periodo_modelo | periodo


@dataclass
class Intencion:
    accion: str | None                               # None si no se entiende o es ayuda
    parametros: dict[str, Any] = field(default_factory=dict)
    preguntas: list[Pregunta] = field(default_factory=list)
    explicacion: str = ""                            # cómo se ha entendido la petición (se muestra al usuario)
    mensaje: str | None = None                       # respuesta directa sin acción (ayuda, no encontrado…)


class Interprete(Protocol):
    def interpretar(self, texto: str, contexto: Any) -> Intencion: ...
