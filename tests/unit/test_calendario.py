"""Calendario y avisos con un territorio de PRUEBAS (plazos ficticios), porque el
paquete de Gipuzkoa aún no tiene plazos verificados."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from core.actions import Servicio, instalar
from core.calendar.sincronizacion import CAMPOS_EMPRESA, CAMPOS_VENCIMIENTO, datos_para_servidor
from rules import MotorReglas
from rules.common.paquete import PaqueteInvalido, sellar

FUENTE = {"referencia": "plazo ficticio de pruebas", "verificacion": "verificado"}


def paquete_pruebas(tmp_path, plazos, sin_periodicidad=()):
    base = tmp_path / "territories"
    shutil.copytree(Path("rules/territories/gipuzkoa/2026"), base / "pruebas" / "2026")
    ruta = base / "pruebas" / "2026" / "paquete.json"
    d = json.loads(ruta.read_text("utf-8"))
    d["territorio"] = "pruebas"
    d["plazos"] = plazos
    d["plazos_sin_publicar"] = []
    for m in d["modelos"]:
        if m["codigo"] in sin_periodicidad:
            m["periodicidad"] = []
    ruta.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    sellar(ruta.parent)
    return MotorReglas(base)


PLAZOS = [
    {"modelo": "300", "periodicidad": "trimestral", "periodo": "1T", "vence": "2026-04-20", "fuente": FUENTE},
    {"modelo": "300", "periodicidad": "trimestral", "periodo": "2T", "vence": "2026-07-20", "fuente": FUENTE},
    {"modelo": "320", "periodicidad": "mensual", "periodo": "01", "vence": "2026-02-20", "fuente": FUENTE},
    {"modelo": "110", "periodicidad": "trimestral", "periodo": "1T", "vence": "2026-04-21", "fuente": FUENTE},
    {"modelo": "115", "periodicidad": "trimestral", "periodo": "1T", "vence": "2026-04-22", "fuente": FUENTE},
    {"modelo": "390", "periodicidad": "anual", "periodo": "anual", "vence": "2027-01-30", "fuente": FUENTE},
]


@pytest.fixture
def entorno(tmp_path, conn):
    motor = paquete_pruebas(tmp_path, PLAZOS)
    s = Servicio(conn, motor=motor)
    admin = instalar(conn, "admin")
    e = s.ejecutar_confirmado(admin, "alta_empresa", {"nif": "B12345674", "razon_social": "Pruebas SL",
                                                     "domicilio_social": "C/ 1", "territorio": "pruebas"}).valor
    s.ejecutar_confirmado(admin, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    s.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": e, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "sí", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"})
    return s, admin, e


def test_vencimientos_segun_perfil_y_periodicidad(entorno):
    s, admin, e = entorno
    t = s.consultar(admin, "calendario_fiscal", {"empresa": e, "ejercicio": 2026, "hoy": "2026-04-21"})
    # 300 trimestral (no el 320 de grandes empresas), 110 (tiene empleados), 390; no el 115 (sin alquileres)
    assert [(f["modelo"], f["periodo"], f["estado"]) for f in t.filas] == [
        ("300", "1T", "vencida"), ("110", "1T", "pendiente"), ("300", "2T", "pendiente"), ("390", "anual", "pendiente")]


def test_avisos_hasta_presentar(entorno):
    s, admin, e = entorno
    t = s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-04-10"})
    assert [(f["modelo"], f["cuando"]) for f in t.filas] == [("300", "vence en 10 días"), ("110", "vence en 11 días")]
    assert s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-03-01"}).filas == []
    s.ejecutar_confirmado(admin, "configurar_avisos", {"empresa": e, "dias": 45})
    assert len(s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-03-10"}).filas) == 2
    # se repite (vencida) hasta que se marca como presentada
    assert s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-05-30"}).filas[0]["cuando"] == "VENCIDA hace 40 días"
    s.ejecutar_confirmado(admin, "marcar_presentada", {"empresa": e, "modelo": "300", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-18"})
    s.ejecutar_confirmado(admin, "marcar_presentada", {"empresa": e, "modelo": "110", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-18"})
    assert s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-05-30"}).filas == []
    t = s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-06-10"})  # 2T vence a 40 días (antelación 45)
    assert [(f["modelo"], f["periodo"]) for f in t.filas] == [("300", "2T/2026")]


def test_aviso_indica_datos_que_faltan(entorno):
    s, admin, e = entorno
    s.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": e, "tipo": "recibida", "nif": "A58818501", "nombre": "Prov SA", "numero": "1",
        "fecha": "2026-02-01", "total": "121",
        "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    t = s.consultar(admin, "avisos", {"empresa": e, "hoy": "2026-04-10"})
    assert t.filas[0]["faltan"] == "1 facturas por revisar"


def test_modelo_sin_borrador_se_marca_con_resultado(entorno):
    s, admin, e = entorno
    p = s.proponer(admin, "marcar_presentada", {"empresa": e, "modelo": "190", "ejercicio": 2026, "periodo": "anual",
                                                "fecha": "2027-01-20", "resultado": "150,00"})
    assert any("sin borrador" in l or "no tiene borrador" in l for l in p.resumen)
    s.confirmar(admin, p.token)
    assert s.consultar(admin, "declaraciones", {"empresa": e}).filas[0]["resultado"] == 15000


def test_periodicidad_pendiente_avisa(tmp_path, conn):
    motor = paquete_pruebas(tmp_path, PLAZOS, sin_periodicidad=("300",))
    s = Servicio(conn, motor=motor)
    admin = instalar(conn, "admin")
    e = s.ejecutar_confirmado(admin, "alta_empresa", {"nif": "B12345674", "razon_social": "P SL",
                                                     "domicilio_social": "C/ 1", "territorio": "pruebas"}).valor
    s.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": e, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "no", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"})
    t = s.consultar(admin, "calendario_fiscal", {"empresa": e, "ejercicio": 2026})
    assert any("300: periodicidad pendiente" in a for a in t.avisos)


def test_gipuzkoa_usa_los_plazos_oficiales(servicio, admin, empresa):
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "no", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"})
    t = servicio.consultar(admin, "calendario_fiscal", {"empresa": empresa, "ejercicio": 2026, "hoy": "2026-05-01"})
    filas = {(f["modelo"], f["periodo"]): f for f in t.filas}
    # Calendario fiscal oficial de la Hacienda Foral de Gipuzkoa (25-4-2026 era sábado → 27-4)
    assert filas[("300", "1T")]["vence"] == "2026-04-27"
    assert filas[("300", "3T")]["vence"] == "2026-10-26"
    assert ("300", "4T") not in filas  # el 4T se declara en el 390
    assert "Calendario fiscal oficial" in filas[("300", "1T")]["fuente"]


@pytest.mark.parametrize("plazo,mensaje", [
    ({"modelo": "999", "periodicidad": "anual", "periodo": "anual", "vence": "2027-01-30"}, "modelo desconocido"),
    ({"modelo": "300", "periodicidad": "semanal", "periodo": "1T", "vence": "2026-04-20"}, "periodicidad"),
    ({"modelo": "300", "periodicidad": "trimestral", "periodo": "13", "vence": "2026-04-20"}, "periodo"),
    ({"modelo": "300", "periodicidad": "trimestral", "periodo": "1T", "vence": "20/04/2026"}, "fecha"),
])
def test_plazos_invalidos(tmp_path, plazo, mensaje):
    with pytest.raises(PaqueteInvalido, match=mensaje):
        paquete_pruebas(tmp_path, [{**plazo, "fuente": FUENTE}]).paquete("pruebas", 2026)


def test_sincronizacion_solo_datos_permitidos_p3(entorno):
    s, admin, e = entorno
    s.ejecutar_confirmado(admin, "marcar_presentada", {"empresa": e, "modelo": "300", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-18"})
    datos = datos_para_servidor(s.conn, s.motor, e, 2026, date(2026, 5, 1))
    assert set(datos) == {"empresa", "declaraciones"}
    assert set(datos["empresa"]) == set(CAMPOS_EMPRESA)
    assert all(set(d) == set(CAMPOS_VENCIMIENTO) for d in datos["declaraciones"])
    assert {d["estado"] for d in datos["declaraciones"]} <= {"pendiente", "presentada"}
    texto = json.dumps(datos)
    assert "resultado" not in texto and "importe" not in texto and "total" not in texto


def test_cuadro_de_mando(entorno):
    s, admin, e = entorno
    t = s.consultar(admin, "cuadro_de_mando", {"empresa": e, "hoy": "2026-04-10"})
    secciones = {f["seccion"] for f in t.filas}
    assert secciones == {"Próximas declaraciones", "Tesorería", "Resultados", "IVA y retenciones del periodo",
                         "Facturas", "Cobros y pagos"}
    indicadores = {f["indicador"]: f["valor"] for f in t.filas}
    assert indicadores["Modelo 300 1T/2026"] == "vence 2026-04-20"
    assert indicadores["Saldo total en bancos"] == "0,00"
