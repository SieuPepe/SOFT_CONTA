"""Actualiza los plazos oficiales de un paquete normativo desde el calendario fiscal oficial.

Uso (entorno administrador, SPEC §9.2):

    # 1) Ver qué se haría (descarga el calendario oficial; no cambia nada):
    python -m admin.actualizar_plazos gipuzkoa 2027

    # 2) Tras revisar el informe, escribir los plazos en el paquete y sellarlo:
    python -m admin.actualizar_plazos gipuzkoa 2027 --escribir --revisado-por "Nombre Apellido"

    # Escribir sin revisión (quedan «por verificar» y el programa lo indica):
    python -m admin.actualizar_plazos gipuzkoa 2027 --escribir --pendiente-de-revision

    # Sin conexión: con ficheros .ics descargados a mano (uno por año: ejercicio y siguiente)
    python -m admin.actualizar_plazos gipuzkoa 2027 --ics cal_2027.ics cal_2028.ics

Cada año hay que repetirlo, y también cuando la Diputación publique cambios
(por ejemplo, en enero ya están los plazos del 4T y de los modelos anuales).
Los ficheros del calendario usados se guardan dentro del paquete, junto a
paquete.json, para saber de dónde sale cada fecha.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from admin import calendario as calmod
from rules.common.paquete import cargar, sellar

RAIZ = Path(__file__).resolve().parents[1] / "rules" / "territories"


def ejecutar(territorio: str, ejercicio: int, ics: list[Path] | None, escribir: bool, revisado_por: str | None,
             base: Path = RAIZ, salida=print, pendiente_de_revision: bool = False) -> int:
    dir_territorio = base / territorio
    dir_paquete = dir_territorio / str(ejercicio)
    if not (dir_paquete / "paquete.json").exists():
        salida(f"No existe el paquete {territorio}/{ejercicio}. Créalo antes (copiando y revisando el del año anterior).")
        return 2
    config = calmod.cargar_config(dir_territorio)
    textos: list[tuple[str, str]] = []  # (nombre de fichero, contenido)
    if ics:
        for ruta in ics:
            with open(ruta, encoding="utf-8", newline="") as f:  # bytes intactos: es la fuente oficial
                textos.append((ruta.name, f.read()))
        referencia = f"{config['fuente_ics']['descripcion']} (ficheros {', '.join(r.name for r in ics)})"
    else:
        salida("Descargando el calendario oficial mes a mes (24 meses)…")
        por_anio: dict[int, list[str]] = {}
        for desde, hasta in calmod.rango_descarga(ejercicio):
            texto = calmod.descargar(calmod.url_calendario(config, desde, hasta))
            n = len(calmod.leer_ics(texto))
            if n >= calmod.TOPE_EVENTOS:
                raise calmod.ErrorCalendario(
                    f"El mes {desde.isoformat()[:7]} devuelve {n} eventos (tope de la web): la descarga puede estar "
                    "incompleta. Descárgalo por tramos más cortos y usa --ics.")
            por_anio.setdefault(desde.year, []).append(texto)
        for anio, partes in sorted(por_anio.items()):
            textos.append((f"calendario_oficial_{anio}.ics", calmod.unir_ics(partes)))
        referencia = f"{config['fuente_ics']['descripcion']}, descargado el {calmod.hoy().isoformat()}"
    eventos = [e for _, t in textos for e in calmod.leer_ics(t)]
    for nombre, t in textos:
        if len(calmod.leer_ics(t)) == calmod.TOPE_EVENTOS:
            salida(f"AVISO: {nombre} tiene exactamente {calmod.TOPE_EVENTOS} eventos: puede estar cortado por la web.")
    salida(f"{len(eventos)} plazos leídos del calendario oficial.")

    datos = json.loads((dir_paquete / "paquete.json").read_text("utf-8"))
    asignaciones = calmod.asignar(eventos, datos["modelos"], ejercicio, config)

    salida(f"\nPlazos del paquete {territorio}/{ejercicio} (revisar):")
    salida(f"{'Modelo':7} {'Periodicidad':12} {'Periodo':8} {'Vence':11} Origen / motivo")
    for a in asignaciones:
        vence = a.vence.isoformat() if a.vence else "—"
        salida(f"{a.modelo:7} {a.periodicidad:12} {a.periodo:8} {vence:11} {a.evento or a.motivo}")
    avisos = calmod.avisos_revision(asignaciones)
    if avisos:
        salida("\nComprobar especialmente:")
        for aviso in avisos:
            salida(f"  - {aviso}")
    pendientes = [a for a in asignaciones if a.vence is None and a.motivo.startswith("sin plazo")]
    salida(f"\n{sum(1 for a in asignaciones if a.vence)} plazos asignados; {len(pendientes)} sin fecha publicada todavía.")

    if not escribir:
        salida("\nNo se ha cambiado nada. Si el informe es correcto, repite con --escribir --revisado-por \"Nombre\".")
        return 0
    revisor = (revisado_por or "").strip() or None
    if revisor is None and not pendiente_de_revision:
        salida("Para escribir hace falta --revisado-por (la revisión humana es obligatoria, SPEC §9.2), o "
               "--pendiente-de-revision para dejar los plazos marcados «por verificar».")
        return 2
    datos["plazos"] = calmod.plazos_para_paquete(asignaciones, referencia, revisor, datos.get("plazos", []))
    datos["plazos_sin_publicar"] = calmod.sin_publicar(asignaciones)
    datos["plazos_actualizados"] = {"fecha": calmod.hoy().isoformat(),
                                    "revisado_por": revisor or "PENDIENTE de revisión humana",
                                    "ficheros": [n for n, _ in textos]}
    for nombre, texto in textos:
        with open(dir_paquete / nombre, "w", encoding="utf-8", newline="") as f:
            f.write(texto)
    (dir_paquete / "paquete.json").write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", "utf-8")
    sellar(dir_paquete)
    cargar(dir_paquete)  # comprueba que el paquete sigue siendo válido
    salida(f"\nPaquete {territorio}/{ejercicio} actualizado y sellado con {len(datos['plazos'])} plazos.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m admin.actualizar_plazos", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("territorio")
    ap.add_argument("ejercicio", type=int)
    ap.add_argument("--ics", nargs="+", type=Path, help="Ficheros .ics ya descargados (en lugar de descargar)")
    ap.add_argument("--escribir", action="store_true", help="Escribir los plazos en el paquete y sellarlo")
    ap.add_argument("--revisado-por", help="Persona que ha revisado el informe (obligatorio con --escribir)")
    ap.add_argument("--pendiente-de-revision", action="store_true",
                    help="Escribir sin revisión: los plazos quedan «por verificar» hasta repetir con --revisado-por")
    a = ap.parse_args(argv)
    try:
        return ejecutar(a.territorio, a.ejercicio, a.ics, a.escribir, a.revisado_por,
                        pendiente_de_revision=a.pendiente_de_revision)
    except (calmod.ErrorCalendario, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
