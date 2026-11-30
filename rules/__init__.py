"""Motor de reglas determinista (P4) con paquetes normativos por territorio (P7)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rules.common import condiciones
from rules.common.paquete import (
    Fuente,
    Paquete,
    PaqueteInvalido,
    PaqueteNoEncontrado,
    VerificadorFirma,
    cargar,
)

DIRECTORIO_TERRITORIOS = Path(__file__).resolve().parent / "territories"

__all__ = [
    "MotorReglas",
    "ModeloAplicable",
    "PaqueteInvalido",
    "PaqueteNoEncontrado",
]


@dataclass(frozen=True)
class ModeloAplicable:
    codigo: str
    nombre: str
    periodicidad: str | None
    fuente: Fuente


class MotorReglas:
    """Elige el paquete por (territorio, ejercicio) del perfil y aplica sus reglas.

    Un modelo de un ejercicio se calcula siempre con el paquete de ese
    ejercicio (SPEC §4): no hay «paquete más reciente» por defecto.
    """

    def __init__(self, directorio: Path | None = None, verificador: VerificadorFirma | None = None):
        self.directorio = Path(directorio) if directorio else DIRECTORIO_TERRITORIOS
        self.verificador = verificador
        self._cache: dict[tuple[str, int], Paquete] = {}

    def territorios(self) -> list[str]:
        return sorted(p.name for p in self.directorio.iterdir() if p.is_dir() and not p.name.startswith("_"))

    def paquete(self, territorio: str, ejercicio: int) -> Paquete:
        clave = (territorio, int(ejercicio))
        if clave not in self._cache:
            ruta = self.directorio / territorio / str(int(ejercicio))
            if not ruta.is_dir():
                raise PaqueteNoEncontrado(
                    f"No hay paquete normativo para el territorio «{territorio}» y el ejercicio {ejercicio}"
                )
            self._cache[clave] = cargar(ruta, self.verificador)
        return self._cache[clave]

    def modelos_aplicables(self, perfil: dict[str, Any]) -> list[ModeloAplicable]:
        paquete = self.paquete(perfil["territorio"], perfil["ejercicio"])
        resultado = []
        for m in paquete.modelos:
            if condiciones.evaluar(m.aplica_si, perfil):
                resultado.append(ModeloAplicable(m.codigo, m.nombre, _periodicidad(m.periodicidad, perfil), m.fuente))
        return resultado


def _periodicidad(reglas: list[dict[str, Any]], perfil: dict[str, Any]) -> str | None:
    for r in reglas:
        if "si" not in r or condiciones.evaluar(r["si"], perfil):
            return r["valor"]
    return None
