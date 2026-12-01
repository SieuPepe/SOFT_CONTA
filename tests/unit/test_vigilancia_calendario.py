"""Vigilancia mensual del calendario fiscal oficial (tarea automática del servidor)."""

import json
import re
import shutil
from datetime import date
from pathlib import Path

from admin import calendario as calmod, vigilancia_calendario as vig
from rules.common.paquete import cargar

ORIGEN = Path("rules/territories/gipuzkoa")


def preparar(tmp_path: Path) -> Path:
    base = tmp_path / "territories"
    shutil.copytree(ORIGEN, base / "gipuzkoa")
    return base


def web_falsa(base: Path, cambios: dict[str, str] | None = None):
    """Sirve, mes a mes, los eventos de los .ics guardados en los paquetes (como la web oficial)."""
    bloques = {}
    for ruta in sorted((base / "gipuzkoa").glob("*/calendario_oficial_*.ics")):
        texto = re.sub(r"\r?\n[ \t]", "", ruta.read_text("utf-8"))
        for b in re.findall(r"BEGIN:VEVENT\r?\n.*?END:VEVENT", texto, re.S):
            fecha = re.search(r"DTSTART[^:]*:(\d{8})", b).group(1)
            for antes, ahora in (cambios or {}).items():
                if fecha == antes:
                    b = b.replace(antes, ahora)
            bloques[b] = b
    pedidas = []

    def descargar(url: str) -> str:
        desde, hasta = re.search(r"from=([\d-]+).*to=([\d-]+)", url).groups()
        pedidas.append(desde)
        d, h = desde.replace("-", ""), hasta.replace("-", "")
        eventos = [b for b in bloques if d <= re.search(r"DTSTART[^:]*:(\d{8})", b).group(1) < h]
        return calmod.unir_ics([ "BEGIN:VCALENDAR\n" + "\n".join(eventos) + "\nEND:VCALENDAR\n"]) if eventos else ""

    descargar.pedidas = pedidas
    return descargar


def test_sin_cambios_no_hay_novedades_de_calendario(tmp_path):
    base = preparar(tmp_path)
    web = web_falsa(base)
    informe, novedades = vig.vigilar(date(2026, 12, 1), aplicar=True, base=base, descargar_url=web)
    texto = "\n".join(informe)
    assert "### Paquete gipuzkoa/2026" in texto and "Sin cambios" in texto
    assert "CAMBIADO" not in texto and "NUEVO" not in texto
    assert not novedades
    # cada año se descarga una sola vez (12 meses), aunque lo usen dos paquetes
    assert len(web.pedidas) == len(set(web.pedidas)) == 36
    # no se ha tocado nada
    assert (base / "gipuzkoa/2026/paquete.json").read_bytes() == (ORIGEN / "2026/paquete.json").read_bytes()


def test_cambio_de_fecha_queda_pendiente_de_revision_y_conserva_las_demas_firmas(tmp_path):
    base = preparar(tmp_path)
    web = web_falsa(base, {"20260727": "20260728"})  # la Diputación mueve el plazo del 2T
    informe, novedades = vig.vigilar(date(2026, 12, 1), aplicar=False, base=base, descargar_url=web)
    texto = "\n".join(informe)
    assert novedades
    assert "CAMBIADO**: modelo 300 2T (trimestral): antes 2026-07-27, ahora 2026-07-28" in texto
    assert (base / "gipuzkoa/2026/paquete.json").read_bytes() == (ORIGEN / "2026/paquete.json").read_bytes()

    vig.vigilar(date(2026, 12, 1), aplicar=True, base=base, descargar_url=web)
    paquete = cargar(base / "gipuzkoa/2026")  # sigue siendo válido y está sellado
    assert paquete is not None
    plazos = {(p["modelo"], p["periodo"]): p for p in json.loads((base / "gipuzkoa/2026/paquete.json").read_text("utf-8"))["plazos"]}
    assert plazos[("300", "2T")]["vence"] == "2026-07-28"
    assert plazos[("300", "2T")]["fuente"]["verificacion"] == "por_verificar"
    assert plazos[("300", "1T")]["fuente"]["verificacion"] == "verificado"
    assert "Promotor" in plazos[("300", "1T")]["fuente"]["nota"] or "Promotor" in plazos[("300", "1T")]["fuente"]["referencia"]


def test_aviso_si_falta_el_paquete_del_anio_siguiente(tmp_path):
    base = preparar(tmp_path)
    shutil.rmtree(base / "gipuzkoa/2027")
    informe, novedades = vig.vigilar(date(2026, 11, 1), aplicar=False, base=base, descargar_url=web_falsa(base))
    assert novedades
    assert "nuevo_ejercicio gipuzkoa 2027" in "\n".join(informe)


def test_error_de_descarga_devuelve_codigo_de_error(monkeypatch, capsys):
    def falla(*_a, **_k):
        raise OSError("sin conexión")
    monkeypatch.setattr(calmod, "descargar", falla)
    assert vig.main(["--hoy", "2026-12-01"]) == vig.ERROR
    assert "sin conexión" in capsys.readouterr().err
