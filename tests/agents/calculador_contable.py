"""Calculador contable independiente (SPEC §13).

Calcula sumas y saldos a partir de los datos generados, sin usar el código de
producción. Una diferencia de un céntimo es un fallo.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date


def centimos(texto: str) -> int:
    texto = texto.strip()
    if "," in texto:
        entero, dec = texto.rsplit(",", 1)
        entero = entero.replace(".", "")
    else:
        entero, dec = texto.rsplit(".", 1)
    return int(entero) * 100 + int(dec.ljust(2, "0"))


def sumas_y_saldos(empresa, aceptados, hasta: date | None = None, digitos: int | None = None) -> dict[str, tuple[int, int]]:
    """{codigo: (suma_debe, suma_haber)}. ``aceptados``: asientos que el programa debió grabar."""
    sumas: dict[str, list[int]] = defaultdict(lambda: [0, 0])

    def clave(c: str) -> str:
        return c[:digitos] if digitos else c

    for c, _, d, h in empresa.saldos_iniciales:
        if d or h:
            sumas[clave(c)][0] += d
            sumas[clave(c)][1] += h
    for a in aceptados:
        if hasta and a.fecha > hasta:
            continue
        for l in a.lineas:
            if "debe" in l:
                sumas[clave(l["subcuenta"])][0] += centimos(l["debe"])
            else:
                sumas[clave(l["subcuenta"])][1] += centimos(l["haber"])
    return {k: (v[0], v[1]) for k, v in sumas.items()}
