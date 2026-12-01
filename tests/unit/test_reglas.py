import json
import shutil
from pathlib import Path

import pytest

from rules import MotorReglas, PaqueteInvalido, PaqueteNoEncontrado
from rules.common import condiciones
from rules.common.paquete import sellar

PERFIL = {"territorio": "gipuzkoa", "ejercicio": 2026, "empresa_id": 1, "forma_juridica": "SL",
          "regimen_iva": "general", "tiene_empleados": False, "paga_profesionales": False,
          "tiene_alquileres": False, "sii": False, "gran_empresa": False,
          "operaciones_intracomunitarias": False, "intracomunitarias_mensual": False}


def test_condiciones():
    d = {"a": True, "b": "x"}
    assert condiciones.evaluar({"siempre": True}, d)
    assert condiciones.evaluar({"campo": "a", "es": True}, d)
    assert condiciones.evaluar({"campo": "b", "en": ["x", "y"]}, d)
    assert not condiciones.evaluar({"no": {"campo": "b", "igual": "x"}}, d)
    assert condiciones.evaluar({"alguna": [{"campo": "a", "es": False}, {"campo": "b", "igual": "x"}]}, d)
    assert not condiciones.evaluar({"todas": [{"campo": "a", "es": False}, {"campo": "b", "igual": "x"}]}, d)
    for mala in ({}, {"campo": "zz", "igual": 1}, {"raro": 1}, {"campo": "b", "es": True}):
        with pytest.raises(condiciones.CondicionInvalida):
            condiciones.evaluar(mala, d)


def test_paquete_gipuzkoa_carga_y_todo_tiene_fuente():
    motor = MotorReglas()
    p = motor.paquete("gipuzkoa", 2026)
    assert p.estado == "desarrollo"
    codigos = {m.codigo for m in p.modelos}
    # Fichas oficiales (2026-12-01): IVA 300 trimestral / 320 mensual grandes empresas / 390 anual;
    # retenciones 110 trimestral / 111 mensual grandes empresas; 115.
    assert codigos == {"300", "320", "390", "349", "110", "111", "115", "190", "180", "200"}
    assert "303" not in codigos and "202" not in codigos  # el 303 foral empieza en 2027; el 202 no aplica
    for m in p.modelos:
        assert m.fuente.referencia and m.categoria
        if m.borrador:
            assert m.borrador["fuente"]["verificacion"] == "por_verificar"  # casillas aún sin cotejar
    for plazo in p.plazos:
        assert plazo["fuente"]["referencia"].startswith("Calendario fiscal oficial")
    assert "303" in {m.codigo for m in motor.paquete("gipuzkoa", 2027).modelos}


@pytest.mark.parametrize("cambios,esperados", [
    ({}, {"300", "390", "200"}),
    ({"tiene_empleados": True}, {"300", "390", "110", "190", "200"}),
    ({"paga_profesionales": True}, {"300", "390", "110", "190", "200"}),
    ({"tiene_alquileres": True}, {"300", "390", "115", "180", "200"}),
    ({"regimen_iva": "exento"}, {"200"}),
    ({"gran_empresa": True}, {"320", "390", "200"}),
    ({"operaciones_intracomunitarias": True}, {"300", "390", "349", "200"}),
    ({"gran_empresa": True, "tiene_empleados": True, "tiene_alquileres": True},
     {"320", "390", "111", "190", "115", "180", "200"}),
])
def test_modelos_aplicables(cambios, esperados):
    modelos = MotorReglas().modelos_aplicables({**PERFIL, **cambios})
    assert {m.codigo for m in modelos} == esperados


def test_periodicidad_segun_perfil():
    motor = MotorReglas()
    per = {m.codigo: m.periodicidad for m in motor.modelos_aplicables({**PERFIL, "tiene_alquileres": True})}
    assert per["115"] == "trimestral"
    per = {m.codigo: m.periodicidad for m in motor.modelos_aplicables({**PERFIL, "tiene_alquileres": True, "gran_empresa": True})}
    assert per["115"] == "mensual"
    per = {m.codigo: m.periodicidad for m in motor.modelos_aplicables({**PERFIL, "operaciones_intracomunitarias": True})}
    assert per["349"] == "trimestral"
    per = {m.codigo: m.periodicidad for m in motor.modelos_aplicables(
        {**PERFIL, "operaciones_intracomunitarias": True, "intracomunitarias_mensual": True})}
    assert per["349"] == "mensual"


def test_sin_paquete_para_el_ejercicio():
    with pytest.raises(PaqueteNoEncontrado, match="2019"):
        MotorReglas().modelos_aplicables({**PERFIL, "ejercicio": 2019})


@pytest.fixture
def copia(tmp_path):
    destino = tmp_path / "territories"
    shutil.copytree(Path("rules/territories/gipuzkoa"), destino / "gipuzkoa")
    return destino


def test_paquete_manipulado_se_rechaza(copia):
    ruta = copia / "gipuzkoa" / "2026" / "paquete.json"
    datos = json.loads(ruta.read_text("utf-8"))
    datos["modelos"][0]["aplica_si"] = {"siempre": True}
    ruta.write_text(json.dumps(datos), "utf-8")
    with pytest.raises(PaqueteInvalido, match="modificado"):
        MotorReglas(copia).paquete("gipuzkoa", 2026)


def test_fichero_extra_se_rechaza(copia):
    (copia / "gipuzkoa" / "2026" / "extra.py").write_text("print(1)")
    with pytest.raises(PaqueteInvalido, match="no coinciden"):
        MotorReglas(copia).paquete("gipuzkoa", 2026)


def test_paquete_publicado_sin_verificador_se_rechaza(copia):
    ruta = copia / "gipuzkoa" / "2026" / "paquete.json"
    datos = json.loads(ruta.read_text("utf-8"))
    datos["estado"] = "publicado"
    ruta.write_text(json.dumps(datos), "utf-8")
    sellar(ruta.parent)
    with pytest.raises(PaqueteInvalido, match="firma"):
        MotorReglas(copia).paquete("gipuzkoa", 2026)


def test_dato_sin_fuente_se_rechaza(copia):
    ruta = copia / "gipuzkoa" / "2026" / "paquete.json"
    datos = json.loads(ruta.read_text("utf-8"))
    del datos["modelos"][0]["fuente"]
    ruta.write_text(json.dumps(datos), "utf-8")
    sellar(ruta.parent)
    with pytest.raises(PaqueteInvalido, match="fuente"):
        MotorReglas(copia).paquete("gipuzkoa", 2026)


def test_motor_es_multiterritorio(copia):
    """Un territorio nuevo funciona solo con añadir su paquete (P7)."""
    nuevo = copia / "pruebas" / "2026"
    nuevo.mkdir(parents=True)
    (nuevo / "paquete.json").write_text(json.dumps({
        "territorio": "pruebas", "ejercicio": 2026, "version": "1", "estado": "desarrollo",
        "modelos": [{"codigo": "X1", "nombre": "Modelo de prueba", "aplica_si": {"siempre": True},
                     "periodicidad": [{"si": {"campo": "sii", "es": True}, "valor": "mensual"}, {"valor": "trimestral"}],
                     "fuente": {"referencia": "prueba", "verificacion": "verificado"}}]}), "utf-8")
    sellar(nuevo)
    motor = MotorReglas(copia)
    assert motor.territorios() == ["gipuzkoa", "pruebas"]
    assert [m.periodicidad for m in motor.modelos_aplicables({**PERFIL, "territorio": "pruebas"})] == ["trimestral"]
    assert [m.periodicidad for m in motor.modelos_aplicables({**PERFIL, "territorio": "pruebas", "sii": True})] == ["mensual"]


def test_accion_modelos_aplicables(servicio, admin, empresa):
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "sí", "paga_profesionales": "no", "tiene_alquileres": "sí", "sii": "no"})
    t = servicio.consultar(admin, "modelos_aplicables", {"empresa": empresa, "ejercicio": 2026})
    assert [f["codigo"] for f in t.filas] == ["300", "390", "110", "115", "190", "180", "200"]
    assert "gipuzkoa/2026" in t.origen
    assert all(f["verificacion"] == "verificado" for f in t.filas)
