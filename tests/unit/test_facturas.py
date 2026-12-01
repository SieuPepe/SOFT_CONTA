import json

import pytest

from core.errores import ErrorUsuario

NIF_PROV = "A58818501"
NIF_PROV2 = "B95758389"


@pytest.fixture
def emp(servicio, admin, empresa):
    for codigo, nombre in [("6000001", "Compras"), ("6230001", "Asesoría"), ("6290001", "Otros servicios"),
                           ("7050001", "Servicios prestados")]:
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": nombre})
    return empresa


def factura(servicio, admin, emp, **kw):
    datos = {"empresa": emp, "tipo": "recibida", "nif": NIF_PROV, "nombre": "Proveedor Uno SA",
             "numero": "F-1", "fecha": "2026-03-10", "total": "121",
             "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}],
             "contrapartida": "6000001"}
    datos.update(kw)
    return servicio.ejecutar_confirmado(admin, "registrar_factura", datos)


def estado(conn, factura_id):
    f = conn.execute("SELECT estado, motivos_revision FROM facturas WHERE id = ?", (factura_id,)).fetchone()
    return f["estado"], json.loads(f["motivos_revision"])


def apuntes(conn, factura_id):
    asiento = conn.execute("SELECT asiento_id FROM facturas WHERE id = ?", (factura_id,)).fetchone()[0]
    return sorted((c, d, h) for c, d, h in conn.execute(
        """SELECT c.codigo, p.debe, p.haber FROM apuntes p JOIN cuentas c ON c.id = p.cuenta_id
           WHERE p.asiento_id = ?""", (asiento,)))


def contabilizar(servicio, admin, emp, **kw):
    return servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": emp, **kw})


def test_recibida_correcta_se_contabiliza(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp)
    assert estado(conn, r.valor) == ("lista", [])
    contabilizar(servicio, admin, emp)
    assert estado(conn, r.valor)[0] == "contabilizada"
    assert apuntes(conn, r.valor) == [("4000001", 0, 12100), ("4720000", 2100, 0), ("6000001", 10000, 0)]
    t = conn.execute("SELECT subcuenta_proveedor, contrapartida_gasto FROM terceros").fetchone()
    assert tuple(t) == ("4000001", "6000001")


def test_retencion_profesional(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp, total="106", contrapartida="6230001",
                retenciones=[{"clave": "actividades_economicas", "base": "100", "tipo": "15", "cuota": "15"}])
    contabilizar(servicio, admin, emp)
    assert apuntes(conn, r.valor) == [("4000001", 0, 10600), ("4720000", 2100, 0),
                                      ("4751000", 0, 1500), ("6230001", 10000, 0)]


def test_inversion_sujeto_pasivo_autorrepercute(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp, total="100",
                lineas_iva=[{"clave": "isp", "base": "100", "tipo_iva": "21", "cuota": "21"}])
    assert estado(conn, r.valor)[0] == "lista"
    contabilizar(servicio, admin, emp)
    assert apuntes(conn, r.valor) == [("4000001", 0, 10000), ("4720000", 2100, 0),
                                      ("4770000", 0, 2100), ("6000001", 10000, 0)]


def test_iva_no_deducible_va_al_gasto_tras_revisar(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp,
                lineas_iva=[{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21", "deducible": "no"}])
    assert estado(conn, r.valor)[0] == "revisar"
    servicio.ejecutar_confirmado(admin, "revisar_factura", {"empresa": emp, "factura": r.valor})
    contabilizar(servicio, admin, emp)
    assert apuntes(conn, r.valor) == [("4000001", 0, 12100), ("6000001", 12100, 0)]


@pytest.mark.parametrize("cambios,motivo", [
    ({"nif": "A58818502"}, "NIF"),
    ({"total": "121,01"}, "no cuadra"),
    ({"lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "20"}], "total": "120"}, "cuota"),
    ({"lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "7", "cuota": "7"}], "total": "107"}, "no previsto"),
    ({"contrapartida": None}, "Falta la cuenta"),
    ({"contrapartida": "6000099"}, "no existe"),
    ({"contrapartida": "7050001"}, "no es habitual"),
    ({"lineas_iva": [{"clave": "exenta", "base": "100", "tipo_iva": "21", "cuota": "21"}]}, "con IVA"),
    ({"fecha": "2019-03-10"}, "paquete normativo"),
])
def test_dudosas_quedan_para_revisar_y_no_se_contabilizan(conn, servicio, admin, emp, cambios, motivo):
    r = factura(servicio, admin, emp, **cambios)
    est, motivos = estado(conn, r.valor)
    assert est == "revisar" and any(motivo in m for m in motivos), motivos
    with pytest.raises(ErrorUsuario, match="No hay facturas listas"):
        contabilizar(servicio, admin, emp)
    assert conn.execute("SELECT COUNT(*) FROM asientos").fetchone()[0] == 0


def test_errores_estructurales(servicio, admin, emp):
    with pytest.raises(ErrorUsuario, match="al menos una línea"):
        factura(servicio, admin, emp, lineas_iva=[])
    with pytest.raises(ErrorUsuario, match="Clave de IVA"):
        factura(servicio, admin, emp, lineas_iva=[{"clave": "rara", "base": "1"}])
    with pytest.raises(ErrorUsuario, match="negativos"):
        factura(servicio, admin, emp, total="-121",
                lineas_iva=[{"clave": "sujeta", "base": "-100", "tipo_iva": "21", "cuota": "-21"}])
    with pytest.raises(ErrorUsuario, match="propia empresa"):
        factura(servicio, admin, emp, nif="B12345674")


def test_duplicada(servicio, admin, emp):
    factura(servicio, admin, emp)
    with pytest.raises(ErrorUsuario, match="duplicada"):
        factura(servicio, admin, emp)
    factura(servicio, admin, emp, nif=NIF_PROV2, nombre="Otro SL")  # mismo número, otro proveedor: válido


def test_emitida_con_retencion_soportada(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp, tipo="emitida", nif=NIF_PROV, nombre="Cliente SA", serie="A",
                numero="1", total="106", contrapartida="7050001",
                retenciones=[{"clave": "actividades_economicas", "base": "100", "tipo": "15", "cuota": "15"}])
    contabilizar(servicio, admin, emp)
    # la empresa de prueba ya tiene 4300001: el cliente nuevo recibe 4300002
    assert apuntes(conn, r.valor) == [("4300002", 10600, 0), ("4730000", 1500, 0),
                                      ("4770000", 0, 2100), ("7050001", 0, 10000)]
    with pytest.raises(ErrorUsuario, match="duplicada"):
        factura(servicio, admin, emp, tipo="emitida", nif=NIF_PROV2, nombre="Otro", serie="A", numero="1",
                contrapartida="7050001")


def test_rectificativa_negativa(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp, numero="R-1", rectificativa=True, total="-121",
                lineas_iva=[{"clave": "sujeta", "base": "-100", "tipo_iva": "21", "cuota": "-21"}])
    assert estado(conn, r.valor)[0] == "lista"
    contabilizar(servicio, admin, emp)
    assert apuntes(conn, r.valor) == [("4000001", 12100, 0), ("4720000", 0, 2100), ("6000001", 0, 10000)]


def test_mismo_proveedor_nuevo_en_lote_y_aprendizaje(conn, servicio, admin, emp):
    a = factura(servicio, admin, emp, numero="F-1")
    b = factura(servicio, admin, emp, numero="F-2", contrapartida=None)  # aprende la cuenta de la anterior
    assert estado(conn, b.valor)[0] == "lista"
    c = factura(servicio, admin, emp, numero="F-9", nif=NIF_PROV2, nombre="Proveedor Dos SL")
    contabilizar(servicio, admin, emp)
    assert apuntes(conn, a.valor)[0][0] == apuntes(conn, b.valor)[0][0] == "4000001"
    assert apuntes(conn, c.valor)[0][0] == "4000002"


def test_deshacer_contabilizacion(conn, servicio, admin, emp):
    r = factura(servicio, admin, emp)
    op = contabilizar(servicio, admin, emp)
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": op.operacion_id})
    assert estado(conn, r.valor)[0] == "lista"
    assert conn.execute("SELECT COUNT(*) FROM asientos").fetchone()[0] == 0
    assert conn.execute("SELECT subcuenta_proveedor FROM terceros").fetchone()[0] is None


def test_anular_solo_si_no_contabilizada(servicio, admin, emp):
    r = factura(servicio, admin, emp)
    contabilizar(servicio, admin, emp)
    with pytest.raises(ErrorUsuario, match="contabilizada"):
        servicio.proponer(admin, "anular_factura", {"empresa": emp, "factura": r.valor})
    r2 = factura(servicio, admin, emp, numero="F-2")
    servicio.ejecutar_confirmado(admin, "anular_factura", {"empresa": emp, "factura": r2.valor})
    assert len(servicio.consultar(admin, "listar_facturas", {"empresa": emp}).filas) == 1


def test_libro_iva(servicio, admin, emp):
    factura(servicio, admin, emp, total="231", lineas_iva=[
        {"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"},
        {"clave": "sujeta", "base": "100", "tipo_iva": "10", "cuota": "10"}])
    factura(servicio, admin, emp, numero="F-2", fecha="2026-05-01")
    libro = servicio.consultar(admin, "libro_iva", {"empresa": emp, "tipo": "recibida",
                                                    "desde": "2026-01-01", "hasta": "2026-03-31"})
    assert [(f["base"], f["tipo_iva"], f["cuota"]) for f in libro.filas] == [(10000, "21,00", 2100), (10000, "10,00", 1000)]
    assert "recibidas" in libro.origen


CSV = """serie;numero;fecha;nif;nombre;pais;clave;base;tipo_iva;cuota;total;contrapartida;ret_clave;ret_base;ret_tipo;ret_cuota
;F-1;2026-02-01;A58818501;Proveedor Uno SA;ES;sujeta;100,00;21;21,00;231,00;6000001;;;;
;F-1;2026-02-01;A58818501;Proveedor Uno SA;ES;sujeta;100,00;10;10,00;231,00;6000001;;;;
;F-2;2026-02-03;B95758389;Asesores SL;ES;sujeta;500,00;21;105,00;530,00;6230001;actividades_economicas;500;15;75
;X9;2026-02-04;B95758389;Asesores SL;ES;sujeta;10,00;21;2,10;99,00;6230001;;;;
"""


def test_importar_facturas(tmp_path, conn, servicio, admin, emp):
    ruta = tmp_path / "f.csv"
    ruta.write_text(CSV, "utf-8")
    p = servicio.proponer(admin, "importar_facturas", {"empresa": emp, "tipo": "recibida", "fichero": str(ruta)})
    assert "3 nuevas: 2 listas para contabilizar y 1 para revisar" in p.resumen[1]
    servicio.confirmar(admin, p.token)
    p2 = servicio.proponer(admin, "importar_facturas", {"empresa": emp, "tipo": "recibida", "fichero": str(ruta)})
    assert "0 nuevas" in p2.resumen[1] and "3 ya estaban registradas" in p2.resumen[3]
    contabilizar(servicio, admin, emp)
    pendientes = servicio.consultar(admin, "listar_facturas", {"empresa": emp, "estado": "revisar"})
    assert [f["numero"] for f in pendientes.filas] == ["X9"] and "no cuadra" in pendientes.filas[0]["motivos"]


def test_intracomunitaria_exige_pais_ue_y_naturaleza(conn, servicio, admin, emp):
    """Modelo 349: el operador debe ser de otro Estado de la UE y hay que saber si son bienes o servicios."""
    base = {"empresa": emp, "tipo": "recibida", "nif": "123456789", "pais": "DE", "nombre": "Lieferant GmbH",
            "numero": "R-1", "fecha": "2026-03-10", "total": "100", "contrapartida": "6000001"}
    linea = {"clave": "intracomunitaria", "base": "100", "tipo_iva": "21", "cuota": "21"}
    r = factura(servicio, admin, emp, **{**base, "lineas_iva": [linea]})
    assert estado(conn, r.valor)[0] == "revisar" and any("bienes o servicios" in m for m in estado(conn, r.valor)[1])
    r = factura(servicio, admin, emp, **{**base, "numero": "R-2", "pais": "US",
                                         "lineas_iva": [{**linea, "naturaleza": "bienes"}]})
    assert any("otro Estado de la UE" in m for m in estado(conn, r.valor)[1])
    p = servicio.proponer(admin, "registrar_factura", {**base, "numero": "R-3", "lineas_iva": [{**linea, "naturaleza": "bienes"}]})
    assert "[bienes]" in "\n".join(p.resumen)
    assert any("perfil fiscal" in l and "349" in l for l in p.resumen)  # el perfil aún no lo indica
    r = servicio.confirmar(admin, p.token)
    assert estado(conn, r.valor) == ("lista", [])
