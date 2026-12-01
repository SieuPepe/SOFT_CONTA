"""Herramienta de actualización anual de plazos (entorno administrador)."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from admin import actualizar_plazos, calendario as calmod
from rules import MotorReglas


def ics(eventos, plegar=False):
    partes = ["BEGIN:VCALENDAR", "PRODID:prueba", "VERSION:2.0"]
    for fecha, resumen, modelos in eventos:
        desc = f"DESCRIPTION:Modelos: {' '.join(modelos)} "
        if plegar:
            desc = desc[:20] + "\r\n " + desc[20:]
        partes += ["BEGIN:VEVENT", f"DTSTART;VALUE=DATE:{fecha.replace('-', '')}", f"SUMMARY:{resumen}", desc,
                   "UID:x", "END:VEVENT"]
    return "\r\n".join(partes + ["END:VCALENDAR"]) + "\r\n"


# Fechas reales del calendario oficial de Gipuzkoa 2026 (y supuestas de enero de 2027, solo para la prueba).
EVENTOS = [
    ("2026-02-02", "IVA", ["390", "110", "111", "115", "190", "180"]),  # del ejercicio 2025: no deben usarse para 2026
    ("2026-02-25", "Renta", ["111", "115", "320"]),
    ("2026-03-25", "Renta", ["111", "115", "320"]),
    ("2026-04-27", "IVA", ["300", "110", "111", "115", "320"]),
    ("2026-05-25", "Renta", ["111", "115", "320"]),
    ("2026-06-25", "Renta", ["111", "115", "320"]),
    ("2026-07-27", "IVA", ["300", "110", "111", "115", "200", "320"]),
    ("2026-09-25", "Renta", ["111", "115", "320"]),
    ("2026-10-26", "IVA", ["300", "110", "111", "115", "320"]),
    ("2026-11-25", "Renta", ["111", "115", "320"]),
    ("2026-12-28", "Renta", ["111", "115", "320"]),
    ("2027-02-01", "IVA", ["390", "110", "111", "115", "190", "180"]),
]
CONFIG = json.loads(Path("rules/territories/gipuzkoa/calendario.json").read_text("utf-8"))


def modelos_2026():
    return json.loads(Path("rules/territories/gipuzkoa/2026/paquete.json").read_text("utf-8"))["modelos"]


def test_lector_ics():
    eventos = calmod.leer_ics(ics(EVENTOS[:2], plegar=True))
    assert eventos[0].fecha == date(2026, 2, 2) and "390" in eventos[0].modelos and "180" in eventos[0].modelos
    assert calmod.leer_ics("") == []  # la web devuelve vacío los meses sin plazos
    with pytest.raises(calmod.ErrorCalendario):
        calmod.leer_ics("<html>error</html>")


def asignado(asig, modelo, per, periodo):
    return next(a for a in asig if (a.modelo, a.periodicidad, a.periodo) == (modelo, per, periodo))


def test_asignacion_de_periodos():
    asig = calmod.asignar(calmod.leer_ics(ics(EVENTOS)), modelos_2026(), 2026, CONFIG)
    assert asignado(asig, "300", "trimestral", "1T").vence == date(2026, 4, 27)
    assert asignado(asig, "300", "trimestral", "4T").vence is None  # se declara en el 390
    assert asignado(asig, "320", "mensual", "01").vence == date(2026, 2, 25)  # no el 2-2 (era de 2025)
    assert asignado(asig, "111", "mensual", "07").vence == asignado(asig, "111", "mensual", "08").vence == date(2026, 9, 25)
    assert asignado(asig, "111", "mensual", "11").vence == date(2026, 12, 28)
    assert asignado(asig, "111", "mensual", "12").vence == date(2027, 2, 1)
    assert asignado(asig, "110", "trimestral", "4T").vence == date(2027, 2, 1)
    assert asignado(asig, "390", "anual", "anual").vence == date(2027, 2, 1)
    assert asignado(asig, "200", "anual", "anual").vence is None  # el de julio de 2026 es del ejercicio 2025
    avisos = calmod.avisos_revision(asig)
    assert any("07, 08" in a for a in avisos)


def test_descarga_mes_a_mes():
    tramos = calmod.rango_descarga(2026)
    assert len(tramos) == 24 and tramos[0] == (date(2026, 1, 1), date(2026, 2, 1))
    assert tramos[-1] == (date(2027, 12, 1), date(2028, 1, 1))


@pytest.fixture
def territorio(tmp_path):
    base = tmp_path / "territories"
    shutil.copytree(Path("rules/territories/gipuzkoa"), base / "gipuzkoa")
    for f in (base / "gipuzkoa" / "2026").glob("*.ics"):
        f.unlink()
    a, b = tmp_path / "a.ics", tmp_path / "b.ics"
    # newline="": los .ics ya traen \r\n; en Windows write_text los convertiría en \r\r\n
    a.write_text(ics([e for e in EVENTOS if e[0] < "2027"]), "utf-8", newline="")
    b.write_text(ics([e for e in EVENTOS if e[0] >= "2027"]), "utf-8", newline="")
    return base, [a, b]


def test_sin_escribir_no_cambia_nada(territorio):
    base, ficheros = territorio
    antes = (base / "gipuzkoa" / "2026" / "paquete.json").read_bytes()
    salida = []
    assert actualizar_plazos.ejecutar("gipuzkoa", 2026, ficheros, False, None, base, salida.append) == 0
    assert (base / "gipuzkoa" / "2026" / "paquete.json").read_bytes() == antes
    assert any("No se ha cambiado nada" in l for l in salida)


def test_escribir_exige_revision_humana(territorio):
    base, ficheros = territorio
    salida = []
    assert actualizar_plazos.ejecutar("gipuzkoa", 2026, ficheros, True, None, base, salida.append) == 2
    assert any("revisión humana" in l for l in salida)


def test_escribir_con_revision(territorio):
    base, ficheros = territorio
    assert actualizar_plazos.ejecutar("gipuzkoa", 2026, ficheros, True, "Ana Pérez", base, lambda *_: None) == 0
    paquete = MotorReglas(base).paquete("gipuzkoa", 2026)  # sellado y válido
    p110 = [p for p in paquete.plazos if p["modelo"] == "110"]
    assert [(p["periodo"], p["vence"]) for p in p110] == [
        ("1T", "2026-04-27"), ("2T", "2026-07-27"), ("3T", "2026-10-26"), ("4T", "2027-02-01")]
    assert all(p["fuente"]["verificacion"] == "verificado" and "Ana Pérez" in p["fuente"]["nota"] for p in paquete.plazos)
    assert {(p["modelo"], p["periodo"]) for p in paquete.sin_plazo if p["modelo"] != "349"} == {("200", "anual")}
    assert (base / "gipuzkoa" / "2026" / "a.ics").exists()  # el fichero fuente queda dentro del paquete sellado


def test_pendiente_de_revision_queda_por_verificar(territorio):
    base, ficheros = territorio
    assert actualizar_plazos.ejecutar("gipuzkoa", 2026, ficheros, True, None, base, lambda *_: None,
                                      pendiente_de_revision=True) == 0
    paquete = MotorReglas(base).paquete("gipuzkoa", 2026)
    por = {(p["modelo"], p["periodo"]): p["fuente"]["verificacion"] for p in paquete.plazos}
    assert por[("110", "1T")] == "verificado"        # ya revisado y sin cambios: conserva la firma
    assert por[("110", "4T")] == "por_verificar"     # fecha nueva (enero de 2027): pendiente de revisión


def test_nuevo_ejercicio_copia_y_marca_por_verificar(tmp_path):
    from admin import nuevo_ejercicio

    base = tmp_path / "territories"
    shutil.copytree(Path("rules/territories/gipuzkoa"), base / "gipuzkoa")
    nuevo_ejercicio.crear("gipuzkoa", 2028, base)
    p = MotorReglas(base).paquete("gipuzkoa", 2028)
    assert p.plazos == () and p.modelos
    assert all(m.fuente.verificacion == "por_verificar" for m in p.modelos)
    with pytest.raises(FileExistsError):
        nuevo_ejercicio.crear("gipuzkoa", 2028, base)


def test_estado_paquetes():
    from admin import estado_paquetes

    lineas = estado_paquetes.informe()
    assert any(l.startswith("gipuzkoa/2026") for l in lineas) and any(l.startswith("gipuzkoa/2027") for l in lineas)


def test_diferencias():
    anteriores = [{"modelo": "300", "periodicidad": "trimestral", "periodo": "1T", "vence": "2026-04-27", "fuente": {}},
                  {"modelo": "300", "periodicidad": "trimestral", "periodo": "2T", "vence": "2026-07-27", "fuente": {}},
                  {"modelo": "115", "periodicidad": "trimestral", "periodo": "1T", "vence": "2026-04-27", "fuente": {}}]
    asig = [calmod.Asignacion("300", "trimestral", "1T", date(2026, 4, 27)),
            calmod.Asignacion("300", "trimestral", "2T", date(2026, 7, 28)),
            calmod.Asignacion("110", "trimestral", "4T", date(2027, 2, 1))]
    d = calmod.diferencias(anteriores, asig)
    assert d["nuevos"] == [(("110", "trimestral", "4T"), "2027-02-01")]
    assert d["cambiados"] == [(("300", "trimestral", "2T"), "2026-07-27", "2026-07-28")]
    assert d["retirados"] == [(("115", "trimestral", "1T"), "2026-04-27")]
