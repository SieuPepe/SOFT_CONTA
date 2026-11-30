"""Intérprete del chat: lenguaje natural → acción del catálogo (Fase 1, SPEC §8).

El chat no tendrá acciones propias: traducirá la petición a una acción del
catálogo (``core.actions``) con sus parámetros, y el ``Servicio`` aplicará
permisos, confirmación, trazabilidad y deshacer igual que en los menús.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Intencion:
    accion: str | None                      # None si no se entiende
    parametros: dict[str, Any] = field(default_factory=dict)
    pregunta: str | None = None             # aclaración si la petición es ambigua
