"""Vigilancia mensual del calendario fiscal oficial (entorno administrador, SPEC §9.2).

Tarea automática: se ejecuta al principio de cada mes en el servidor de tareas automáticas
(hoy, GitHub Actions: .github/workflows/vigilancia-calendario.yml; en Fase 3, el servidor central).

Para cada territorio con calendario.json y cada paquete del año anterior, del actual y del
siguiente:
1. descarga el calendario oficial publicado;
2. lo compara con los plazos del paquete (nuevos, cambiados, retirados);
3. con --aplicar, escribe los cambios en el paquete «pendientes de revisión» (los plazos ya
   firmados que no cambian conservan su firma) y guarda los ficheros oficiales usados;
4. deja un informe para la persona que revisa.

Nunca publica nada: la revisión humana es obligatoria. Código de salida: 0 sin novedades,
3 con novedades (cambios propuestos o avisos), 2 error.

Uso:  python -m admin.vigilancia_calendario [--aplicar] [--informe carpeta] [--hoy AAAA-MM-DD]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from admin import calendario as calmod
from rules.common.paquete import cargar, sellar

RAIZ = Path(__file__).resolve().parents[1] / "rules" / "territories"
SIN_NOVEDADES, CON_NOVEDADES, ERROR = 0, 3, 2


def vigilar(hoy: date, aplicar: bool, base: Path = RAIZ, descargar_url=None) -> tuple[list[str], bool]:
    """Devuelve (líneas del informe en Markdown, hay_novedades)."""
    informe = [f"# Vigilancia del calendario fiscal oficial — {hoy.isoformat()}", ""]
    novedades = False
    for dir_territorio in sorted(p for p in base.iterdir() if (p / "calendario.json").exists()):
        territorio = dir_territorio.name
        config = calmod.cargar_config(dir_territorio)
        informe += [f"## {territorio}", ""]
        anios = [a for a in (hoy.year - 1, hoy.year, hoy.year + 1) if (dir_territorio / str(a) / "paquete.json").exists()]
        if hoy.month >= 11 and not (dir_territorio / str(hoy.year + 1)).exists():
            novedades = True
            informe.append(f"- **AVISO**: no existe el paquete {territorio}/{hoy.year + 1}. Créalo con "
                           f"`python -m admin.nuevo_ejercicio {territorio} {hoy.year + 1}` y revisa sus modelos.")
        calendarios: dict[int, str] = {}

        def calendario_de(anio: int) -> str:
            if anio not in calendarios:
                calendarios[anio] = calmod.descargar_anio(config, anio, descargar_url)
            return calendarios[anio]

        for anio in anios:
            dir_paquete = dir_territorio / str(anio)
            datos = json.loads((dir_paquete / "paquete.json").read_text("utf-8"))
            textos = [(f"calendario_oficial_{a}.ics", calendario_de(a)) for a in (anio, anio + 1)]
            eventos = [e for _, t in textos for e in calmod.leer_ics(t)]
            asignaciones = calmod.asignar(eventos, datos["modelos"], anio, config)
            d = calmod.diferencias(datos.get("plazos", []), asignaciones)
            sin_publicar = calmod.sin_publicar(asignaciones)
            pendientes_firma = [p for p in datos.get("plazos", []) if p["fuente"].get("verificacion") != "verificado"]
            hay_cambios = any(d.values())
            informe.append(f"### Paquete {territorio}/{anio}")
            if not hay_cambios:
                informe.append(f"- Sin cambios en el calendario oficial ({len(datos.get('plazos', []))} plazos; "
                               f"{len(sin_publicar)} periodos aún sin fecha publicada).")
            else:
                novedades = True
                for (modelo, per, periodo), vence in d["nuevos"]:
                    informe.append(f"- NUEVO: modelo {modelo} {periodo} ({per}) vence el {vence}")
                for (modelo, per, periodo), antes, ahora in d["cambiados"]:
                    informe.append(f"- **CAMBIADO**: modelo {modelo} {periodo} ({per}): antes {antes}, ahora {ahora}")
                for (modelo, per, periodo), vence in d["retirados"]:
                    informe.append(f"- **RETIRADO** del calendario oficial: modelo {modelo} {periodo} ({per}), {vence}")
                for aviso in calmod.avisos_revision(asignaciones):
                    informe.append(f"- Comprobar: {aviso}")
                if aplicar:
                    referencia = f"{config['fuente_ics']['descripcion']}, descargado el {hoy.isoformat()} (vigilancia mensual)"
                    datos["plazos"] = calmod.plazos_para_paquete(asignaciones, referencia, None, datos.get("plazos", []))
                    datos["plazos_sin_publicar"] = sin_publicar
                    datos["plazos_actualizados"] = {"fecha": hoy.isoformat(), "revisado_por": "PENDIENTE de revisión humana",
                                                    "ficheros": [n for n, _ in textos]}
                    for nombre, texto in textos:
                        with open(dir_paquete / nombre, "w", encoding="utf-8", newline="") as f:
                            f.write(texto)
                    (dir_paquete / "paquete.json").write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", "utf-8")
                    sellar(dir_paquete)
                    cargar(dir_paquete)
                    informe.append("- Cambios escritos en el paquete como **pendientes de revisión** (las fechas ya "
                                   "firmadas que no cambian conservan su firma).")
            if pendientes_firma and not hay_cambios:
                novedades = True
                informe.append(f"- {len(pendientes_firma)} plazos siguen pendientes de revisión humana.")
            informe.append("")
    informe += ["## Qué hacer", "",
                "Si hay novedades: revisar las fechas en el calendario oficial y firmar con",
                "`python -m admin.actualizar_plazos <territorio> <año> --ics <ficheros> --escribir --revisado-por \"Nombre\"`",
                "(los ficheros oficiales usados están dentro de cada paquete). Ver docs/ACTUALIZACION_ANUAL.md.", ""]
    return informe, novedades


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m admin.vigilancia_calendario", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="Escribir los cambios en los paquetes (pendientes de revisión)")
    ap.add_argument("--informe", type=Path, help="Carpeta donde guardar vigilancia_calendario.md")
    ap.add_argument("--hoy", type=date.fromisoformat, default=date.today())
    a = ap.parse_args(argv)
    try:
        informe, novedades = vigilar(a.hoy, a.aplicar)
    except (calmod.ErrorCalendario, OSError) as exc:
        print(f"Error en la vigilancia del calendario: {exc}", file=sys.stderr)
        return ERROR
    texto = "\n".join(informe)
    print(texto)
    if a.informe:
        a.informe.mkdir(parents=True, exist_ok=True)
        (a.informe / "vigilancia_calendario.md").write_text(texto, "utf-8")
    return CON_NOVEDADES if novedades else SIN_NOVEDADES


if __name__ == "__main__":
    raise SystemExit(main())
