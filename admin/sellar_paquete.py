"""Entorno administrador: sella un paquete normativo tras la revisión humana.

Uso:  python -m admin.sellar_paquete rules/territories/gipuzkoa/2026

Fase 0: solo calcula huellas (paquetes «desarrollo»). La firma con clave
privada y la publicación llegan en Fase 2/3 (SPEC §9.2).
"""

from __future__ import annotations

import sys
from pathlib import Path

from rules.common.paquete import cargar, sellar


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    directorio = Path(argv[0])
    sellar(directorio)
    paquete = cargar(directorio)  # comprueba que el paquete sellado es válido
    print(f"Paquete {paquete.territorio}/{paquete.ejercicio} v{paquete.version} sellado ({len(paquete.modelos)} modelos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
