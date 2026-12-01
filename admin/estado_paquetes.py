"""Estado de los paquetes normativos: qué falta revisar o actualizar (entorno administrador).

Uso:  python -m admin.estado_paquetes
"""

from __future__ import annotations

import json

from rules import MotorReglas


def informe(motor: MotorReglas | None = None) -> list[str]:
    motor = motor or MotorReglas()
    lineas = [f"{'Paquete':16} {'Versión':18} {'Plazos':>6} {'Sin publicar':>12} {'Por verificar':>13}  Plazos revisados por"]
    for territorio in motor.territorios():
        anios = sorted(int(p.name) for p in (motor.directorio / territorio).iterdir() if p.is_dir() and p.name.isdigit())
        for anio in anios:
            p = motor.paquete(territorio, anio)
            por_verificar = sum(1 for m in p.modelos if m.fuente.verificacion != "verificado") + \
                sum(1 for x in p.plazos if x["fuente"]["verificacion"] != "verificado")
            revisado = ""
            datos = json.loads((p.ruta / "paquete.json").read_text("utf-8"))
            if "plazos_actualizados" in datos:
                a = datos["plazos_actualizados"]
                revisado = f"{a['revisado_por']} ({a['fecha']})"
            lineas.append(f"{territorio + '/' + str(anio):16} {p.version:18} {len(p.plazos):>6} {len(p.sin_plazo):>12} "
                          f"{por_verificar:>13}  {revisado}")
    return lineas


if __name__ == "__main__":
    print("\n".join(informe()))
