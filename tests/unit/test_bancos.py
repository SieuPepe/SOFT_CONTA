from datetime import date

import pytest

from core.banking import norma43, validar_iban
from core.errores import ErrorUsuario

IBAN = "ES9121000418450200051332"


def test_iban():
    assert validar_iban(IBAN)
    assert validar_iban("es91 2100 0418 4502 0005 1332")
    assert not validar_iban("ES9121000418450200051333")
    assert not validar_iban("ES91210004184502000513")


def extracto(movs, saldo_inicial=100000):
    c = norma43.CuentaN43("2100", "0418", "0200051332", date(2026, 3, 1), date(2026, 3, 31),
                          saldo_inicial, 0, "978", "EMPRESA PRUEBAS")
    for fecha, importe, textos in movs:
        c.movimientos.append(norma43.MovimientoN43(fecha, fecha, "99", "000", importe, "", "", "", textos))
    return norma43.escribir(c)


def test_norma43_ida_y_vuelta():
    texto = extracto([(date(2026, 3, 2), -12100, ["TRANSF A PROVEEDOR UNO", "FRA F-1"]),
                      (date(2026, 3, 5), 5000, ["INGRESO"])])
    [c] = norma43.leer(texto)
    assert c.saldo_final == 100000 - 12100 + 5000
    assert [m.importe for m in c.movimientos] == [-12100, 5000]
    assert c.movimientos[0].concepto == "TRANSF A PROVEEDOR UNO FRA F-1"


@pytest.mark.parametrize("estropear,mensaje", [
    (lambda t: t.replace("\n88", "\nXX"), "desconocido"),
    (lambda t: "\n".join(l for l in t.splitlines() if not l.startswith("88")), "fin de fichero"),
    (lambda t: "\n".join(l for l in t.splitlines() if not l.startswith("33")), "final de cuenta"),
    (lambda t: t.replace("00000000012100", "00000000012101", 1), "no coinciden"),
])
def test_norma43_incoherente_se_rechaza(estropear, mensaje):
    texto = extracto([(date(2026, 3, 2), -12100, ["PAGO"])])
    with pytest.raises(norma43.ErrorNorma43, match=mensaje):
        norma43.leer(estropear(texto))


@pytest.fixture
def banco(servicio, admin, empresa):
    for codigo, nombre in [("6000001", "Compras"), ("7050001", "Servicios"), ("6260001", "Comisiones")]:
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": nombre})
    r = servicio.ejecutar_confirmado(admin, "alta_cuenta_bancaria", {"empresa": empresa, "iban": IBAN, "nombre": "Banco"})
    return r.valor


def registrar_factura(servicio, admin, empresa, tipo, numero, nif, nombre, total, fecha="2026-03-01", contrapartida=None):
    base = total * 100 // 121
    cuota = total - base
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": empresa, "tipo": tipo, "nif": nif, "nombre": nombre, "numero": numero, "fecha": fecha,
        "serie": "A" if tipo == "emitida" else "", "total": f"{total // 100},{total % 100:02d}",
        "contrapartida": contrapartida or ("6000001" if tipo == "recibida" else "7050001"),
        "lineas_iva": [{"clave": "sujeta", "base": f"{base // 100},{base % 100:02d}", "tipo_iva": "21",
                        "cuota": f"{cuota // 100},{cuota % 100:02d}"}]})


def importar(servicio, admin, empresa, banco, tmp_path, movs, nombre="n43.txt"):
    ruta = tmp_path / nombre
    ruta.write_text(extracto(movs), "latin-1")
    return servicio.ejecutar_confirmado(admin, "importar_extracto",
                                        {"empresa": empresa, "cuenta": banco, "fichero": str(ruta)})


def test_alta_cuenta(servicio, admin, empresa, banco):
    t = servicio.consultar(admin, "cuentas_bancarias", {"empresa": empresa})
    assert t.filas[0]["subcuenta"] == "5720002"  # 5720001 ya existe en la empresa de prueba
    with pytest.raises(ErrorUsuario, match="ya está dada de alta"):
        servicio.proponer(admin, "alta_cuenta_bancaria", {"empresa": empresa, "iban": IBAN, "nombre": "Otra"})
    with pytest.raises(ErrorUsuario, match="no es válido"):
        servicio.proponer(admin, "alta_cuenta_bancaria", {"empresa": empresa, "iban": "ES00123", "nombre": "X"})


def test_importar_sin_duplicar(servicio, admin, empresa, banco, tmp_path):
    movs = [(date(2026, 3, 2), -1000, ["COMISION"]), (date(2026, 3, 2), -1000, ["COMISION"])]
    r = importar(servicio, admin, empresa, banco, tmp_path, movs)
    assert len(r.valor) == 2  # dos movimientos idénticos en el mismo extracto son dos movimientos
    movs.append((date(2026, 3, 9), 500, ["INGRESO"]))
    p = servicio.proponer(admin, "importar_extracto", {"empresa": empresa, "cuenta": banco,
                                                       "fichero": str(_escribir(tmp_path, movs))})
    assert "1 movimientos nuevos" in p.resumen[1] and "2 movimientos ya estaban" in p.resumen[2]


def _escribir(tmp_path, movs):
    ruta = tmp_path / "otro.txt"
    ruta.write_text(extracto(movs), "latin-1")
    return ruta


def test_extracto_de_otra_cuenta(servicio, admin, empresa, banco, tmp_path):
    ruta = tmp_path / "x.txt"
    ruta.write_text(extracto([(date(2026, 3, 2), -1, ["X"])]).replace("0200051332", "0200051399"), "latin-1")
    with pytest.raises(ErrorUsuario, match="no contiene la cuenta"):
        servicio.proponer(admin, "importar_extracto", {"empresa": empresa, "cuenta": banco, "fichero": str(ruta)})


def test_conciliacion_automatica(conn, servicio, admin, empresa, banco, tmp_path):
    registrar_factura(servicio, admin, empresa, "recibida", "F-1", "A58818501", "Proveedor Uno SA", 12100)
    registrar_factura(servicio, admin, empresa, "emitida", "7", "B95758389", "Cliente Dos SL", 24200)
    # dos recibidas del mismo importe: solo se concilia la que cita el banco
    registrar_factura(servicio, admin, empresa, "recibida", "X-1", "A08000143", "Talleres Gómez SA", 6050)
    registrar_factura(servicio, admin, empresa, "recibida", "Z-9", "B95758389", "Suministros Norte SL", 6050)
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    servicio.ejecutar_confirmado(admin, "crear_regla_conciliacion",
                                 {"empresa": empresa, "patron": "comision", "subcuenta": "6260001"})
    importar(servicio, admin, empresa, banco, tmp_path, [
        (date(2026, 3, 10), -12100, ["TRANSFERENCIA"]),
        (date(2026, 3, 11), 24200, ["ABONO CLIENTE"]),
        (date(2026, 3, 12), -6050, ["PAGO TALLERES GOMEZ"]),
        (date(2026, 3, 13), -350, ["COMISIÓN MANTENIMIENTO"]),
        (date(2026, 3, 14), -999, ["CARGO DESCONOCIDO"]),
    ])
    p = servicio.proponer(admin, "conciliar_banco", {"empresa": empresa})
    assert p.resumen[0] == "Conciliar 4 de 5 movimientos pendientes"
    servicio.confirmar(admin, p.token)
    movs = servicio.consultar(admin, "movimientos_bancarios", {"empresa": empresa})
    assert [(m["estado"], m["factura"]) for m in movs.filas] == [
        ("conciliado", "F-1"), ("conciliado", "A7"), ("conciliado", "X-1"), ("conciliado", None), ("pendiente", None)]
    mayor = servicio.consultar(admin, "libro_mayor", {"empresa": empresa, "ejercicio": 2026, "cuenta": "5720002"})
    assert mayor.filas[-1]["saldo"] == -12100 + 24200 - 6050 - 350
    # la factura de Suministros sigue pendiente de pago en la previsión
    t = servicio.consultar(admin, "tesoreria", {"empresa": empresa, "desde": "2026-03-31"})
    assert [f["pago"] for f in t.filas[1:]] == [6050]


def test_ambiguo_no_se_concilia(servicio, admin, empresa, banco, tmp_path):
    registrar_factura(servicio, admin, empresa, "recibida", "F-1", "A58818501", "Proveedor Uno SA", 12100)
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    importar(servicio, admin, empresa, banco, tmp_path, [
        (date(2026, 3, 10), -12100, ["TRANSFERENCIA"]), (date(2026, 3, 20), -12100, ["TRANSFERENCIA 2"])])
    with pytest.raises(ErrorUsuario, match="Ninguno"):
        servicio.proponer(admin, "conciliar_banco", {"empresa": empresa})


def test_conciliacion_manual_y_deshacer(conn, servicio, admin, empresa, banco, tmp_path):
    registrar_factura(servicio, admin, empresa, "recibida", "F-1", "A58818501", "Proveedor Uno SA", 12100)
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    r = importar(servicio, admin, empresa, banco, tmp_path, [(date(2026, 3, 10), -12000, ["PAGO"]),
                                                             (date(2026, 3, 11), -12100, ["PAGO"])])
    m1, m2 = r.valor
    with pytest.raises(ErrorUsuario, match="no coincide"):
        servicio.proponer(admin, "conciliar_movimiento", {"empresa": empresa, "movimiento": m1, "factura": 1})
    with pytest.raises(ErrorUsuario, match="solo una"):
        servicio.proponer(admin, "conciliar_movimiento", {"empresa": empresa, "movimiento": m1})
    op = servicio.ejecutar_confirmado(admin, "conciliar_movimiento", {"empresa": empresa, "movimiento": m2, "factura": 1})
    with pytest.raises(ErrorUsuario, match="ya está conciliada"):
        servicio.proponer(admin, "conciliar_movimiento", {"empresa": empresa, "movimiento": m1, "factura": 1})
    servicio.ejecutar_confirmado(admin, "conciliar_movimiento",
                                 {"empresa": empresa, "movimiento": m1, "subcuenta": "6260001"})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": op.operacion_id})
    assert conn.execute("SELECT estado, factura_id FROM movimientos_bancarios WHERE id = ?", (m2,)).fetchone()[:] == ("pendiente", None)


def test_csv_bancario(servicio, admin, empresa, banco, tmp_path):
    ruta = tmp_path / "b.csv"
    ruta.write_text("fecha;concepto;importe;referencia\n2026-03-01;Recibo luz;-45,30;R1\n2026-03-02;Ingreso;100;\n", "utf-8")
    r = servicio.ejecutar_confirmado(admin, "importar_extracto",
                                     {"empresa": empresa, "cuenta": banco, "fichero": str(ruta), "formato": "csv"})
    assert len(r.valor) == 2
