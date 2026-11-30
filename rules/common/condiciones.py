"""Evaluador de condiciones declarativas de los paquetes normativos.

Las condiciones son datos (JSON), no código, para que un paquete no pueda
ejecutar nada en el equipo del cliente. Formas admitidas::

    {"siempre": true}
    {"campo": "regimen_iva", "igual": "general"}
    {"campo": "regimen_iva", "en": ["general", "criterio_caja"]}
    {"campo": "tiene_empleados", "es": true}
    {"todas": [cond, ...]}   {"alguna": [cond, ...]}   {"no": cond}
"""

from __future__ import annotations

from typing import Any


class CondicionInvalida(ValueError):
    pass


def evaluar(condicion: dict[str, Any], datos: dict[str, Any]) -> bool:
    if not isinstance(condicion, dict) or not condicion:
        raise CondicionInvalida(f"Condición no válida: {condicion!r}")
    if "siempre" in condicion:
        return bool(condicion["siempre"])
    if "todas" in condicion:
        return all(evaluar(c, datos) for c in _lista(condicion["todas"]))
    if "alguna" in condicion:
        return any(evaluar(c, datos) for c in _lista(condicion["alguna"]))
    if "no" in condicion:
        return not evaluar(condicion["no"], datos)
    if "campo" in condicion:
        campo = condicion["campo"]
        if campo not in datos:
            raise CondicionInvalida(f"El perfil no tiene el campo «{campo}»")
        valor = datos[campo]
        if "igual" in condicion:
            return valor == condicion["igual"]
        if "en" in condicion:
            return valor in _lista(condicion["en"])
        if "es" in condicion:
            if not isinstance(valor, bool):
                raise CondicionInvalida(f"El campo «{campo}» no es sí/no")
            return valor is bool(condicion["es"])
    raise CondicionInvalida(f"Condición no reconocida: {condicion!r}")


def validar(condicion: dict[str, Any], campos: set[str]) -> None:
    """Comprueba la forma de una condición sin evaluarla (se usa al cargar el paquete)."""
    if not isinstance(condicion, dict) or len(condicion) == 0:
        raise CondicionInvalida(f"Condición no válida: {condicion!r}")
    if "siempre" in condicion:
        return
    for clave in ("todas", "alguna"):
        if clave in condicion:
            for c in _lista(condicion[clave]):
                validar(c, campos)
            return
    if "no" in condicion:
        validar(condicion["no"], campos)
        return
    if "campo" in condicion:
        if condicion["campo"] not in campos:
            raise CondicionInvalida(f"Campo desconocido en condición: {condicion['campo']}")
        if not any(k in condicion for k in ("igual", "en", "es")):
            raise CondicionInvalida(f"Falta el operador en {condicion!r}")
        return
    raise CondicionInvalida(f"Condición no reconocida: {condicion!r}")


def _lista(valor: Any) -> list:
    if not isinstance(valor, list):
        raise CondicionInvalida(f"Se esperaba una lista: {valor!r}")
    return valor
