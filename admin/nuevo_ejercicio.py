"""Crea el paquete normativo de un ejercicio nuevo a partir del anterior (entorno administrador).

Uso:  python -m admin.nuevo_ejercicio gipuzkoa 2028

Copia modelos, reglas, tablas y borradores del año anterior, pero:
* deja los plazos vacíos (se cargan con admin.actualizar_plazos),
* marca TODOS los datos normativos como «por verificar»: cada modelo y cada
  tabla hay que cotejarlos con las fichas oficiales del nuevo año (SPEC §9.2).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from rules.common.paquete import cargar, sellar

RAIZ = Path(__file__).resolve().parents[1] / "rules" / "territories"


def _por_verificar(fuente: dict, anterior: int) -> dict:
    return {**fuente, "verificacion": "por_verificar",
            "nota": f"Copiado del paquete {anterior}: cotejar con la ficha oficial del nuevo ejercicio. "
                    + fuente.get("nota", "")}


def crear(territorio: str, ejercicio: int, base: Path = RAIZ) -> Path:
    origen = base / territorio / str(ejercicio - 1)
    destino = base / territorio / str(ejercicio)
    if destino.exists():
        raise FileExistsError(f"Ya existe {destino}")
    if not (origen / "paquete.json").exists():
        raise FileNotFoundError(f"No existe el paquete del año anterior: {origen}")
    datos = json.loads((origen / "paquete.json").read_text("utf-8"))
    datos.update(ejercicio=ejercicio, version="0.1.0-desarrollo", estado="desarrollo", plazos=[],
                 plazos_sin_publicar=[])
    datos.pop("plazos_actualizados", None)
    datos["descripcion"] = f"Paquete {territorio} {ejercicio} creado a partir de {ejercicio - 1}: TODO por verificar."
    for m in datos["modelos"]:
        m["fuente"] = _por_verificar(m["fuente"], ejercicio - 1)
    for tabla in datos.get("tablas", {}).values():
        tabla["fuente"] = _por_verificar(tabla["fuente"], ejercicio - 1)
    destino.mkdir(parents=True)
    (destino / "paquete.json").write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", "utf-8")
    sellar(destino)
    cargar(destino)
    return destino


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[1].isdigit():
        print(__doc__)
        return 2
    try:
        destino = crear(argv[0], int(argv[1]))
    except (FileExistsError, FileNotFoundError) as exc:
        print(f"Error: {exc}")
        return 2
    print(f"Creado {destino}. Siguiente paso: revisar modelos y tablas, y cargar los plazos con "
          f"python -m admin.actualizar_plazos {argv[0]} {argv[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
