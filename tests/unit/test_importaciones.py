import pytest

from core.errores import ErrorUsuario

SALDOS = """subcuenta;nombre;debe;haber
5720001;Banco principal;10.000,00;
1000001;Capital social;;3.000,00
1130001;Reservas voluntarias;;7.000,00
4000001;Proveedor sin saldo;;
"""

ASIENTOS = """asiento;fecha;subcuenta;nombre_subcuenta;concepto;debe;haber;documento
A1;2026-01-10;6000001;Compras mercaderías;Compra F-1;100,00;;F-1
A1;2026-01-10;4720001;IVA soportado 21%;Compra F-1;21,00;;F-1
A1;2026-01-10;4000001;Proveedor Uno;Compra F-1;;121,00;F-1
A2;2026-01-20;4000001;;Pago F-1;121,00;;
A2;2026-01-20;5720001;;Pago F-1;;121,00;
"""


def escribir(tmp_path, nombre, texto, codificacion="utf-8"):
    ruta = tmp_path / nombre
    ruta.write_bytes(texto.encode(codificacion))
    return str(ruta)


def test_saldos_iniciales(servicio, admin, empresa, tmp_path):
    ruta = escribir(tmp_path, "saldos.csv", SALDOS)
    p = servicio.proponer(admin, "importar_saldos_iniciales", {"empresa": empresa, "ejercicio": 2026, "fichero": ruta})
    assert any("Crear subcuenta 1130001" in l for l in p.resumen)
    r = servicio.confirmar(admin, p.token)
    assert r.valor["numero"] == 1
    t = servicio.consultar(admin, "sumas_y_saldos", {"empresa": empresa, "ejercicio": 2026})
    assert {f["codigo"]: f["saldo_deudor"] - f["saldo_acreedor"] for f in t.filas} == {
        "1000001": -300000, "1130001": -700000, "5720001": 1000000}
    with pytest.raises(ErrorUsuario, match="ya tiene asiento de apertura"):
        servicio.proponer(admin, "importar_saldos_iniciales", {"empresa": empresa, "ejercicio": 2026, "fichero": ruta})


def test_saldos_descuadrados(servicio, admin, empresa, tmp_path):
    ruta = escribir(tmp_path, "s.csv", SALDOS.replace("7.000,00", "6.999,99"))
    with pytest.raises(ErrorUsuario, match="no cuadra"):
        servicio.proponer(admin, "importar_saldos_iniciales", {"empresa": empresa, "ejercicio": 2026, "fichero": ruta})


def test_importar_asientos_windows_1252(servicio, admin, empresa, tmp_path):
    ruta = escribir(tmp_path, "asientos.csv", ASIENTOS, "cp1252")
    p = servicio.proponer(admin, "importar_asientos", {"empresa": empresa, "fichero": ruta})
    assert p.resumen[0].startswith("Importar 2 asientos")
    r = servicio.confirmar(admin, p.token)
    assert [x["numero"] for x in r.valor] == [1, 2]
    sub = servicio.consultar(admin, "plan_de_cuentas", {"empresa": empresa, "prefijo": "6000001"})
    assert sub.filas[0]["nombre"] == "Compras mercaderías"
    mayor = servicio.consultar(admin, "libro_mayor", {"empresa": empresa, "ejercicio": 2026, "cuenta": "4000001"})
    assert mayor.filas[-1]["saldo"] == 0
    # deshacer quita asientos y subcuentas creadas
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r.operacion_id})
    assert servicio.consultar(admin, "plan_de_cuentas", {"empresa": empresa, "prefijo": "6000001"}).filas == []


@pytest.mark.parametrize("cambio,mensaje", [
    (("A2;2026-01-20;5720001;;Pago F-1;;121,00;", "A2;2026-01-21;5720001;;Pago F-1;;121,00;"), "misma fecha"),
    (("A2;2026-01-20;5720001;;Pago F-1;;121,00;", "A2;2026-01-20;5720001;;Pago F-1;;120,00;"), "Asiento A2: El asiento no cuadra"),
    (("A2;2026-01-20;4000001;;", "A2;2026-01-20;4000002;;"), "no existe"),
    (("2026-01-10", "10/01/2026"), "fecha no válida"),
    (("asiento;fecha", "num;fecha"), "Faltan columnas"),
])
def test_importar_asientos_errores(servicio, admin, empresa, tmp_path, cambio, mensaje):
    ruta = escribir(tmp_path, "a.csv", ASIENTOS.replace(*cambio))
    with pytest.raises(ErrorUsuario, match=mensaje):
        servicio.proponer(admin, "importar_asientos", {"empresa": empresa, "fichero": ruta})


def test_fichero_modificado_tras_proponer(servicio, admin, empresa, tmp_path):
    from core.actions import PropuestaCaducada

    ruta = escribir(tmp_path, "a.csv", ASIENTOS)
    p = servicio.proponer(admin, "importar_asientos", {"empresa": empresa, "fichero": ruta})
    escribir(tmp_path, "a.csv", ASIENTOS + "A3;2026-01-25;5720001;;x;1;;\nA3;2026-01-25;4000001;;x;;1;\n")
    with pytest.raises(PropuestaCaducada):
        servicio.confirmar(admin, p.token)
