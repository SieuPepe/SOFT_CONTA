"""IA local (SPEC §8.3). Fase 0: solo interfaces.

PENDIENTE (SPEC §15): elegir el modelo concreto (familia y tamaño 1,5–3 B,
cuantizado) y el motor de inferencia (tipo llama.cpp). Hasta entonces el
programa funciona sin IA: menús y consultas no dependen de ella.

Reglas que cualquier implementación debe cumplir:
* La IA nunca calcula cifras que se declaran (P4) ni las inventa (P5).
* El modelo se carga al abrir el chat y se libera al cerrarlo (P9).
* El usuario debe saber que habla con una IA (Reglamento europeo de IA).
"""

from __future__ import annotations

from typing import Protocol


class IANoDisponible(RuntimeError):
    pass


class ModeloLocal(Protocol):
    def cargar(self) -> None: ...
    def liberar(self) -> None: ...
    def completar(self, instrucciones: str, texto: str, max_tokens: int = 256) -> str: ...


class SinModelo:
    """Implementación por defecto mientras no se decida el modelo."""

    def cargar(self) -> None:
        raise IANoDisponible("El asistente con IA aún no está disponible (modelo pendiente de decidir)")

    def liberar(self) -> None:
        return None

    def completar(self, instrucciones: str, texto: str, max_tokens: int = 256) -> str:
        raise IANoDisponible("El asistente con IA aún no está disponible (modelo pendiente de decidir)")
