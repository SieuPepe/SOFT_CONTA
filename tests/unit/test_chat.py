from datetime import date

import pytest

from ai.chat.asistente import Asistente
from ai.chat.texto import detectar_periodo

HOY = date(2026, 10, 15)


@pytest.fixture
def datos(servicio, admin, empresa):
    for cod in ("6000001", "7050001"):
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": cod, "nombre": "x"})
    for nif, nombre, num in (("A58818501", "Marcos Instalaciones SA", "1"), ("B95758389", "Marcos Ruiz SL", "2"),
                             ("A08000143", "Talleres SA", "3")):
        servicio.ejecutar_confirmado(admin, "registrar_factura", {
            "empresa": empresa, "tipo": "recibida", "nif": nif, "nombre": nombre, "numero": num, "fecha": "2026-07-10",
            "total": "121", "contrapartida": "6000001",
            "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": empresa, "tipo": "emitida", "nif": "A08000143", "nombre": "Talleres SA", "serie": "A", "numero": "1",
        "fecha": "2026-08-10", "total": "1210", "contrapartida": "7050001",
        "lineas_iva": [{"clave": "sujeta", "base": "1000", "tipo_iva": "21", "cuota": "210"}]})
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    return empresa


@pytest.fixture
def chat(servicio, admin, datos):
    return Asistente(servicio, admin, hoy=HOY)


@pytest.mark.parametrize("texto,desde,hasta,codigo", [
    ("los últimos cuatro meses", "2026-06-01", "2026-09-30", None),
    ("tercer trimestre", "2026-07-01", "2026-09-30", "3T"),
    ("septiembre", "2026-09-01", "2026-09-30", "09"),
    ("noviembre", "2025-11-01", "2025-11-30", "11"),
    ("de enero a marzo", "2026-01-01", "2026-03-31", None),
    ("el 2T de 2025", "2025-04-01", "2025-06-30", "2T"),
    ("el trimestre pasado", "2026-07-01", "2026-09-30", "3T"),
    ("este año", "2026-01-01", "2026-12-31", "anual"),
])
def test_periodos(texto, desde, hasta, codigo):
    p = detectar_periodo(texto, HOY)
    assert (p.desde.isoformat(), p.hasta.isoformat(), p.codigo) == (desde, hasta, codigo)


def test_se_presenta_como_asistente_automatico(chat):
    assert "no soy una persona" in chat.presentacion()


def test_ingresos_con_origen(chat):
    r = chat.responder("dame los ingresos de los últimos cuatro meses")
    assert r.accion == "ingresos_gastos"
    assert r.parametros["desde"] == "2026-06-01" and r.parametros["hasta"] == "2026-09-30"
    assert "Ingresos: 1.000,00 €" in r.texto and "grupo 7" in r.texto


def test_pregunta_si_es_ambiguo(chat):
    r = chat.responder("¿qué facturas tengo del proveedor Marcos?")
    assert r.accion is None and r.opciones == ["Marcos Instalaciones SA (A58818501)", "Marcos Ruiz SL (B95758389)"]
    r = chat.responder("Ruiz")
    assert r.parametros["tercero"] == "B95758389" and len(r.tabla.filas) == 1
    assert "Marcos Ruiz SL" in r.texto


def test_proveedor_inexistente(chat):
    assert "No encuentro" in chat.responder("facturas del proveedor Zapatería").texto


def test_falta_el_periodo(chat):
    r = chat.responder("dame los gastos")
    assert "periodo" in r.texto
    r = chat.responder("5")  # este año
    assert r.parametros["desde"] == "2026-01-01" and "Gastos: 300,00 €" in r.texto


def test_cambio_solo_con_confirmacion_explicita(conn, chat):
    antes = conn.total_changes
    r = chat.responder("prepara el 303 del tercer trimestre")
    assert r.accion == "borrador_modelo" and "Resultado" in r.texto
    r = chat.responder("marca el 303 del tercer trimestre como presentado")
    assert r.propuesta is not None and r.accion == "marcar_presentada"
    assert conn.total_changes == antes
    r = chat.responder("¿cuánto dinero tengo en el banco?")  # otra cosa: descarta la propuesta
    assert "descartado" in r.texto and conn.total_changes == antes
    chat.responder("marca el 303 del tercer trimestre como presentado")
    r = chat.responder("sí")
    assert r.operacion_id is not None
    assert conn.execute("SELECT COUNT(*) FROM declaraciones").fetchone()[0] == 1


def test_mismo_resultado_que_el_menu(servicio, admin, datos, chat):
    r = chat.responder("marca el 111 del 3T como presentado")
    directo = servicio.proponer(admin, "marcar_presentada", {"empresa": datos, "modelo": "111", "ejercicio": 2026,
                                                             "periodo": "3T", "fecha": HOY.isoformat()})
    assert r.propuesta.resumen == directo.resumen


def test_respeta_el_rol(servicio, admin, datos):
    servicio.ejecutar_confirmado(admin, "crear_usuario", {"nombre": "asesora", "rol": "asesor_externo"})
    chat = Asistente(servicio, servicio.usuario("asesora"), hoy=HOY)
    r = chat.responder("contabiliza las facturas")
    assert r.propuesta is None and "rol" in r.texto
    assert "Ingresos" in chat.responder("ingresos de agosto").texto


def test_deshacer_por_chat(conn, chat):
    chat.responder("concilia el banco de septiembre")  # sin cuentas: no se puede
    r = chat.responder("deshaz la última operación")
    assert r.accion == "deshacer_operacion" and "contabilizar_facturas" in r.texto
    chat.responder("sí")
    assert conn.execute("SELECT COUNT(*) FROM asientos").fetchone()[0] == 0


def test_no_entiende_y_ayuda(chat):
    assert "No te he entendido" in chat.responder("hola qué tal").texto
    assert "Antes de cambiar cualquier dato" in chat.responder("ayuda").texto


def test_varias_empresas_pregunta_cual(servicio, admin, datos):
    servicio.ejecutar_confirmado(admin, "alta_empresa", {"nif": "A58818501", "razon_social": "Otra SA",
                                                         "domicilio_social": "x", "territorio": "gipuzkoa"})
    chat = Asistente(servicio, admin, hoy=HOY)
    r = chat.responder("saldo del banco")
    assert "¿De qué empresa?" in r.texto
    r = chat.responder("Otra")
    assert r.accion == "cuentas_bancarias" and r.parametros["empresa"] == 2
