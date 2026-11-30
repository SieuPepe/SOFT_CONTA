from datetime import date

import pytest

from core.accounting import cargar_pgc
from core.actions import ErrorAccion
from core.errores import ErrorUsuario


def asiento(servicio, admin, empresa, fecha="2026-03-01", lineas=None, concepto="Venta"):
    lineas = lineas or [{"subcuenta": "4300001", "debe": "121,00"},
                        {"subcuenta": "7000001", "haber": "100,00"},
                        {"subcuenta": "4770001", "haber": "21,00"}]
    return servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": fecha, "concepto": concepto, "lineas": lineas})


def test_pgc_estructura():
    pgc = cargar_pgc()
    codigos = [c for c, _ in pgc]
    assert len(codigos) == len(set(codigos))
    assert {c for c in codigos if len(c) == 1} == set("1234567")
    for c in codigos:
        if len(c) > 1:
            assert c[:-1] in codigos, f"{c} sin padre"
    nombres = dict(pgc)
    assert nombres["572"].startswith("Bancos")
    assert nombres["477"] == "Hacienda Pública, IVA repercutido"


def test_asiento_y_libros(servicio, admin, empresa):
    r = asiento(servicio, admin, empresa)
    assert r.valor["numero"] == 1
    asiento(servicio, admin, empresa, "2026-04-15", [
        {"subcuenta": "5720001", "debe": "121"}, {"subcuenta": "4300001", "haber": "121"}], "Cobro")

    diario = servicio.consultar(admin, "libro_diario", {"empresa": empresa, "ejercicio": 2026})
    assert [f["asiento"] for f in diario.filas] == [1, 1, 1, 2, 2]
    assert sum(f["debe"] for f in diario.filas) == sum(f["haber"] for f in diario.filas) == 24200

    mayor = servicio.consultar(admin, "libro_mayor", {"empresa": empresa, "ejercicio": 2026, "cuenta": "4300001"})
    assert [f["saldo"] for f in mayor.filas] == [12100, 0]
    mayor = servicio.consultar(admin, "libro_mayor",
                               {"empresa": empresa, "ejercicio": 2026, "cuenta": "4300001", "desde": "2026-04-01"})
    assert [f["saldo"] for f in mayor.filas] == [0]

    sys_ = servicio.consultar(admin, "sumas_y_saldos", {"empresa": empresa, "ejercicio": 2026})
    por = {f["codigo"]: f for f in sys_.filas}
    assert por["7000001"]["saldo_acreedor"] == 10000
    assert por["5720001"]["saldo_deudor"] == 12100
    assert por["4300001"]["saldo_deudor"] == por["4300001"]["saldo_acreedor"] == 0
    grupos = servicio.consultar(admin, "sumas_y_saldos", {"empresa": empresa, "ejercicio": 2026, "nivel": "grupo"})
    assert [f["codigo"] for f in grupos.filas] == ["4", "5", "7"]
    assert grupos.filas[0]["nombre"].startswith("Acreedores y deudores")
    hasta = servicio.consultar(admin, "sumas_y_saldos", {"empresa": empresa, "ejercicio": 2026, "hasta": "2026-03-31"})
    assert {f["codigo"] for f in hasta.filas} == {"4300001", "7000001", "4770001"}
    assert "sumas y saldos" in hasta.origen


@pytest.mark.parametrize("lineas,mensaje", [
    ([{"subcuenta": "4300001", "debe": "100"}, {"subcuenta": "7000001", "haber": "99,99"}], "no cuadra"),
    ([{"subcuenta": "4300001", "debe": "100"}], "al menos dos"),
    ([{"subcuenta": "4300001", "debe": "100", "haber": "100"}, {"subcuenta": "7000001", "haber": "0"}], "solo en uno"),
    ([{"subcuenta": "4300009", "debe": "1"}, {"subcuenta": "7000001", "haber": "1"}], "no existe"),
    ([{"subcuenta": "430", "debe": "1"}, {"subcuenta": "7000001", "haber": "1"}], "no existe"),
    ([{"subcuenta": "4300001", "debe": "-1"}, {"subcuenta": "7000001", "haber": "-1"}], "negativos"),
    ([{"subcuenta": "4300001", "debe": "1,001"}, {"subcuenta": "7000001", "haber": "1,001"}], "decimales"),
])
def test_asientos_invalidos(servicio, admin, empresa, lineas, mensaje):
    with pytest.raises(ErrorUsuario, match=mensaje):
        asiento(servicio, admin, empresa, lineas=lineas)
    assert servicio.conn.execute("SELECT COUNT(*) FROM asientos").fetchone()[0] == 0


@pytest.mark.parametrize("fecha", ["2025-12-31", "2027-01-01"])
def test_fecha_fuera_de_ejercicio(servicio, admin, empresa, fecha):
    with pytest.raises(ErrorUsuario, match="no pertenece"):
        asiento(servicio, admin, empresa, fecha=fecha)


def test_ejercicio_cerrado_no_admite_cambios(conn, servicio, admin, empresa):
    from core import audit
    from core.db import transaccion

    asiento(servicio, admin, empresa)
    with transaccion(conn):
        audit.iniciar_operacion(conn, "cierre_prueba", {}, [], admin.id)
        conn.execute("UPDATE ejercicios SET estado = 'cerrado'")
        audit.terminar_operacion(conn)
    with pytest.raises(ErrorUsuario, match="cerrado"):
        asiento(servicio, admin, empresa)
    with pytest.raises(Exception, match="cerrado"):
        with transaccion(conn):
            audit.iniciar_operacion(conn, "x", {}, [], admin.id)
            conn.execute("DELETE FROM apuntes")
    audit.limpiar_contexto(conn)


def test_ejercicios(servicio, admin, empresa):
    with pytest.raises(ErrorUsuario, match="ya existe"):
        servicio.proponer(admin, "abrir_ejercicio", {"empresa": empresa, "ejercicio": 2026})
    with pytest.raises(ErrorUsuario, match="doce meses"):
        servicio.proponer(admin, "abrir_ejercicio", {"empresa": empresa, "ejercicio": 2027,
                                                     "inicio": "2027-01-01", "fin": "2028-01-01"})
    with pytest.raises(ErrorUsuario, match="solapan"):
        servicio.proponer(admin, "abrir_ejercicio", {"empresa": empresa, "ejercicio": 2025,
                                                     "inicio": "2025-07-01", "fin": "2026-06-30"})
    servicio.ejecutar_confirmado(admin, "abrir_ejercicio", {"empresa": empresa, "ejercicio": 2027,
                                                             "inicio": "2027-01-01", "fin": "2027-12-31"})
    t = servicio.consultar(admin, "listar_ejercicios", {"empresa": "B12345674"})
    assert [f["anio"] for f in t.filas] == [2026, 2027]


@pytest.mark.parametrize("codigo,nombre,mensaje", [
    ("999", "x", "entre 4 y 12"), ("8000001", "x", "no cuelga"), ("4300001", "x", "ya existe"),
    ("43a0001", "x", "entre 4 y 12"), ("4300002", "", "Falta"),
])
def test_subcuentas_invalidas(servicio, admin, empresa, codigo, nombre, mensaje):
    with pytest.raises(ErrorUsuario, match=mensaje):
        servicio.proponer(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": nombre or " "})


def test_empresa_no_valida(servicio, admin):
    base = {"razon_social": "X SL", "domicilio_social": "C/ 1", "territorio": "gipuzkoa"}
    with pytest.raises(ErrorUsuario, match="no es válido"):
        servicio.proponer(admin, "alta_empresa", {**base, "nif": "B12345675"})
    with pytest.raises(ErrorUsuario, match="sociedades"):
        servicio.proponer(admin, "alta_empresa", {**base, "nif": "12345678Z"})
    with pytest.raises(ErrorUsuario, match="paquete normativo"):
        servicio.proponer(admin, "alta_empresa", {**base, "nif": "B12345674", "territorio": "marte"})


def test_empresas_aisladas(servicio, admin, empresa):
    otra = servicio.ejecutar_confirmado(admin, "alta_empresa", {
        "nif": "A58818501", "razon_social": "Otra SA", "domicilio_social": "C/ 2", "territorio": "gipuzkoa"}).valor
    servicio.ejecutar_confirmado(admin, "abrir_ejercicio", {"empresa": otra, "ejercicio": 2026})
    asiento(servicio, admin, empresa)
    with pytest.raises(ErrorUsuario, match="no existe"):
        asiento(servicio, admin, otra)  # las subcuentas son de la primera empresa
    t = servicio.consultar(admin, "libro_diario", {"empresa": otra, "ejercicio": 2026})
    assert t.filas == []
