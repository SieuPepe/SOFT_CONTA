"""Comprobación del equipo: ¿está todo lo necesario para usar el programa? (`python -m app comprobar`).

Solo mira el equipo local; no envía nada a ningún sitio (P1, P3).
"""

from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Comprobacion:
    nombre: str
    correcto: bool
    detalle: str
    obligatoria: bool  # sin ella el programa no funciona; las demás solo limitan una función


def comprobar_equipo() -> list[Comprobacion]:
    r: list[Comprobacion] = []
    v = sys.version_info
    r.append(Comprobacion("Python 3.11 o superior", v >= (3, 11), f"Python {v.major}.{v.minor}.{v.micro}", True))
    r.append(Comprobacion("SQLite", True, f"versión {sqlite3.sqlite_version}", True))
    try:
        import pypdf
        r.append(Comprobacion("pypdf (facturas en PDF)", True, f"versión {pypdf.__version__}", True))
    except ImportError:
        r.append(Comprobacion("pypdf (facturas en PDF)", False, "falta: python -m pip install pypdf", True))
    try:
        from rules import MotorReglas
        motor = MotorReglas()
        paquetes = []
        for t in motor.territorios():
            for d in sorted(p.name for p in (motor.directorio / t).iterdir() if p.name.isdigit()):
                motor.paquete(t, int(d))
                paquetes.append(f"{t}/{d}")
        r.append(Comprobacion("Paquetes normativos", bool(paquetes), ", ".join(paquetes) or "ninguno", True))
    except Exception as exc:  # noqa: BLE001 - se informa al usuario de cualquier fallo del paquete
        r.append(Comprobacion("Paquetes normativos", False, f"no válidos: {exc}", True))
    try:
        import PIL
        r.append(Comprobacion("Pillow (fotos y PDF escaneados)", True, f"versión {PIL.__version__}", False))
    except ImportError:
        r.append(Comprobacion("Pillow (fotos y PDF escaneados)", False, "falta: python -m pip install pillow", False))
    from core.invoices import ocr
    try:
        ruta = ocr.tesseract()
        langs = ocr.idiomas()
        faltan = [i for i in ocr.IDIOMAS_PREFERIDOS if i not in langs.split("+")]
        detalle = f"{ruta}; idiomas {langs}" + (f" (faltan: {', '.join(faltan)})" if faltan else "")
        r.append(Comprobacion("Tesseract OCR (fotos y PDF escaneados)", not faltan, detalle, False))
    except ocr.OCRNoDisponible as exc:
        r.append(Comprobacion("Tesseract OCR (fotos y PDF escaneados)", False, str(exc), False))
    return r


def informe(comprobaciones: list[Comprobacion]) -> tuple[list[str], int]:
    """Líneas para mostrar y código de salida (0 todo bien, 1 falta algo opcional, 2 falta algo obligatorio)."""
    lineas = ["Comprobación del equipo", ""]
    for c in comprobaciones:
        marca = "OK   " if c.correcto else ("FALTA" if c.obligatoria else "AVISO")
        lineas.append(f"[{marca}] {c.nombre}: {c.detalle}")
    if any(not c.correcto and c.obligatoria for c in comprobaciones):
        lineas += ["", "Falta algo imprescindible: el programa no funcionará hasta resolverlo."]
        return lineas, 2
    if any(not c.correcto for c in comprobaciones):
        lineas += ["", "El programa funciona; lo marcado como AVISO solo limita la lectura de fotos y escaneados."]
        return lineas, 1
    lineas += ["", "Todo listo."]
    return lineas, 0
