import pytest

from core.errores import ErrorUsuario
from core.tax import periodo_fechas
from rules.common import borradores


def test_periodos():
    assert [d.isoformat() for d in periodo_fechas(2026, "1T")] == ["2026-01-01", "2026-03-31"]
    assert [d.isoformat() for d in periodo_fechas(2024, "02")] == ["2024-02-01", "2024-02-29"]
    assert [d.isoformat() for d in periodo_fechas(2026, "anual")] == ["2026-01-01", "2026-12-31"]
    for malo in ("5T", "13", "2", ""):
        with pytest.raises(ErrorUsuario):
            periodo_fechas(2026, malo)


def test_motor_borradores():
    defn = {"lineas": [
        {"id": "a", "descripcion": "A", "suma": {"origen": "iva", "campo": "base", "filtro": {"libro": "emitida"}}},
        {"id": "n", "descripcion": "N", "suma": {"origen": "retenciones", "campo": "perceptores", "filtro": {}}},
        {"id": "x", "descripcion": "X", "suma": {"origen": "nominas", "campo": "cuota", "filtro": {}}},
        {"id": "resultado", "descripcion": "R", "formula": {"sumar": ["a", "x"], "restar": []}}]}
    borradores.validar(defn)
    datos = {"iva": [{"libro": "emitida", "base": 5, "factura_id": 1}, {"libro": "recibida", "base": 7, "factura_id": 2}],
             "retenciones": [{"tercero_id": 1}, {"tercero_id": 1}, {"tercero_id": 2}]}
    lineas, faltan = borradores.calcular(defn, datos)
    assert [l.valor for l in lineas] == [5, 2, None, 5]
    assert lineas[0].documentos == (1,) and faltan == ["X"]
    for malo in ({"lineas": []},
                 {"lineas": [{"id": "a", "descripcion": "A", "formula": {"sumar": ["b"]}}]},
                 {"lineas": [{"id": "a", "descripcion": "A", "suma": {"origen": "iva", "campo": "base", "filtro": {"raro": 1}}}]}):
        with pytest.raises(borradores.BorradorInvalido):
            borradores.validar(malo)


@pytest.fixture
def emp(servicio, admin, empresa):
    for codigo, nombre in [("6000001", "Compras"), ("6230001", "Asesoría"), ("6210001", "Alquiler"),
                           ("2170001", "Ordenadores"), ("7050001", "Servicios")]:
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": nombre})
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "no", "paga_profesionales": "sí", "tiene_alquileres": "sí", "sii": "no"})
    return empresa


def fra(servicio, admin, emp, tipo, numero, fecha, lineas, total, contrapartida, nif="A58818501", ret=None, **kw):
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": emp, "tipo": tipo, "nif": nif, "nombre": f"Tercero {nif}", "numero": numero, "fecha": fecha,
        "serie": "A" if tipo == "emitida" else "", "total": total, "lineas_iva": lineas,
        "retenciones": ret or [], "contrapartida": contrapartida, **kw})


def l(base, tipo, cuota, clave="sujeta"):
    return {"clave": clave, "base": base, "tipo_iva": tipo, "cuota": cuota}


@pytest.fixture
def trimestre(servicio, admin, emp):
    fra(servicio, admin, emp, "emitida", "1", "2026-01-15", [l("1000", "21", "210"), l("200", "10", "20")], "1430", "7050001")
    fra(servicio, admin, emp, "emitida", "2", "2026-02-15", [{**l("500", "0", "0", "intracomunitaria"), "naturaleza": "bienes"}],
        "500", "7050001", nif="FR40303265045", pais="FR")
    fra(servicio, admin, emp, "emitida", "R1", "2026-03-01", [l("-100", "21", "-21")], "-121", "7050001", rectificativa=True)
    fra(servicio, admin, emp, "recibida", "C1", "2026-01-20", [l("400", "21", "84")], "484", "6000001")
    fra(servicio, admin, emp, "recibida", "C2", "2026-02-20", [l("1000", "21", "210")], "1210", "2170001", nif="B95758389")
    fra(servicio, admin, emp, "recibida", "C3", "2026-03-05", [l("300", "21", "63", "isp")], "300", "6000001", nif="A08000143")
    fra(servicio, admin, emp, "recibida", "P1", "2026-03-10", [l("500", "21", "105")], "530", "6230001", nif="A08000143",
        ret=[{"clave": "actividades_economicas", "base": "500", "tipo": "15", "cuota": "75"}])
    fra(servicio, admin, emp, "recibida", "AL1", "2026-03-01", [l("800", "21", "168")], "816", "6210001", nif="B95758389",
        ret=[{"clave": "arrendamiento", "base": "800", "tipo": "19", "cuota": "152"}])
    fra(servicio, admin, emp, "recibida", "ABR", "2026-04-01", [l("100", "21", "21")], "121", "6000001")  # otro trimestre
    return emp


def valores(t):
    return {f["descripcion"]: f["valor"] for f in t.filas}


def test_borrador_300(servicio, admin, trimestre):
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026, "periodo": "1T"})
    por = {f["descripcion"]: f["valor"] for f in t.filas}
    assert por["Régimen general 21 %: base imponible"] == "1.000,00"
    assert por["Régimen general 21 %: cuota"] == "210,00"
    assert por["Régimen general 10 %: cuota"] == "20,00"
    assert por["Modificación de bases y cuotas: cuota"] == "-21,00"
    assert por["Otras operaciones con inversión del sujeto pasivo: cuota"] == "63,00"
    assert por["Total cuota devengada"] == "272,00"            # 210 + 20 + 63 − 21
    assert por["Cuotas soportadas en operaciones interiores corrientes: cuota"] == "420,00"  # 84 + 63 + 105 + 168
    assert por["Cuotas soportadas en operaciones interiores con bienes de inversión: cuota"] == "210,00"
    assert por["Total a deducir"] == "630,00"
    assert por["Resultado (devengado − a deducir)"] == "-358,00"
    assert por["Información: entregas intracomunitarias exentas"] == "500,00"
    assert all(f["casilla"] == "pendiente" for f in t.filas)
    assert any("POR VERIFICAR" in a for a in t.avisos)
    assert any("no están contabilizadas" in a for a in t.avisos)


def test_borrador_110_y_115(servicio, admin, trimestre):
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "110", "ejercicio": 2026, "periodo": "1T"})
    por = valores(t)
    assert por["Rendimientos de actividades económicas: número de perceptores"] == "1"
    assert por["Rendimientos de actividades económicas: retenciones e ingresos a cuenta"] == "75,00"
    assert por["Rendimientos del trabajo: retenciones (módulo de nóminas, Fase 2)"] == "no disponible"
    assert por["Total a ingresar"] == "75,00"
    assert any("no disponible" in a for a in t.avisos)
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "115", "ejercicio": 2026, "periodo": "1T"})
    assert valores(t)["Total a ingresar"] == "152,00"


def test_modelo_sin_borrador_y_no_aplicable(servicio, admin, trimestre):
    with pytest.raises(ErrorUsuario, match="aún no está disponible"):
        servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "190", "ejercicio": 2026, "periodo": "anual"})
    with pytest.raises(ErrorUsuario, match="no está en el paquete"):
        servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "999", "ejercicio": 2026, "periodo": "1T"})


def test_presentar_300_contabiliza_liquidacion_y_pago(tmp_path, conn, servicio, admin, trimestre):
    with pytest.raises(ErrorUsuario, match="Contabiliza antes"):
        servicio.proponer(admin, "marcar_presentada", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-20"})
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": trimestre})
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026, "periodo": "1T"})
    assert not any("Validación cruzada" in a for a in t.avisos)
    just = tmp_path / "justificante.pdf"
    just.write_bytes(b"%PDF justificante")
    p = servicio.proponer(admin, "marcar_presentada", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-20", "justificante": str(just)})
    assert "Resultado: -358,00" in p.resumen[1]
    servicio.confirmar(admin, p.token)
    saldos = {f["codigo"]: f["saldo_deudor"] - f["saldo_acreedor"] for f in servicio.consultar(
        admin, "sumas_y_saldos", {"empresa": trimestre, "ejercicio": 2026, "hasta": "2026-03-31"}).filas}
    assert saldos["4770000"] == 0 and saldos["4700000"] == 35800
    assert saldos["4720000"] == 0
    with pytest.raises(ErrorUsuario, match="ya está marcado"):
        servicio.proponer(admin, "marcar_presentada", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026,
                                                       "periodo": "1T", "fecha": "2026-04-20"})
    d = servicio.consultar(admin, "declaraciones", {"empresa": trimestre})
    assert [(f["modelo"], f["periodo"], f["resultado"], f["justificante"]) for f in d.filas] == [("300", "1T", -35800, "sí")]


def test_presentar_110_con_pago_y_deshacer(conn, servicio, admin, trimestre):
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": trimestre})
    cuenta = servicio.ejecutar_confirmado(admin, "alta_cuenta_bancaria", {
        "empresa": trimestre, "iban": "ES9121000418450200051332", "nombre": "Banco"}).valor
    op = servicio.ejecutar_confirmado(admin, "marcar_presentada", {
        "empresa": trimestre, "modelo": "110", "ejercicio": 2026, "periodo": "1T", "fecha": "2026-04-20",
        "cuenta_bancaria": cuenta})
    mayor = servicio.consultar(admin, "libro_mayor", {"empresa": trimestre, "ejercicio": 2026, "cuenta": "4751000"})
    assert mayor.filas[-1]["saldo"] == -15200  # queda solo la retención del alquiler (115)
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": op.operacion_id})
    assert servicio.consultar(admin, "declaraciones", {"empresa": trimestre}).filas == []


def test_validacion_cruzada_detecta_asiento_manual(servicio, admin, trimestre):
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": trimestre})
    servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": trimestre, "fecha": "2026-02-01", "concepto": "Ajuste manual",
        "lineas": [{"subcuenta": "5720001", "debe": "10"}, {"subcuenta": "4770000", "haber": "10"}]})
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": trimestre, "modelo": "300", "ejercicio": 2026, "periodo": "1T"})
    assert any("Validación cruzada" in a and "4770000" in a for a in t.avisos)


def test_390_liquida_el_ultimo_trimestre(servicio, admin, emp):
    fra(servicio, admin, emp, "emitida", "9", "2026-11-15", [l("1000", "21", "210")], "1210", "7050001")
    fra(servicio, admin, emp, "emitida", "8", "2026-05-15", [l("5000", "21", "1050")], "6050", "7050001")
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": emp, "modelo": "390", "ejercicio": 2026, "periodo": "anual"})
    assert valores(t)["Total cuota devengada"] == "210,00"  # solo el 4T
    assert any("liquida el último periodo" in a and "4T" in a for a in t.avisos)
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": emp, "modelo": "300", "ejercicio": 2026, "periodo": "4T"})
    assert any("se liquida en el modelo 390" in a for a in t.avisos)


def test_gran_empresa_queda_fuera_de_alcance(servicio, admin, emp):
    """SPEC §1 y §3: el producto es para pymes por debajo del umbral de su territorio."""
    with pytest.raises(ErrorUsuario, match=r"pymes.*6\.010\.121,04 € en gipuzkoa"):
        servicio.proponer(admin, "guardar_perfil_fiscal", {
            "empresa": emp, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general", "gran_empresa": "sí",
            "tiene_empleados": "no", "paga_profesionales": "sí", "tiene_alquileres": "sí", "sii": "no"})


def test_390_liquidaria_diciembre_segun_perfil():
    """La regla del paquete sigue siendo genérica (aunque el programa no admita grandes empresas)."""
    from core.tax import _resolver
    from rules import MotorReglas

    m390 = next(m for m in MotorReglas().paquete("gipuzkoa", 2026).modelos if m.codigo == "390")
    opciones = m390.borrador["liquida_periodo"]
    assert _resolver(opciones, {"gran_empresa": True}) == "12"
    assert _resolver(opciones, {"gran_empresa": False}) == "4T"
    assert _resolver(opciones, None) is None


def _intra(servicio, admin, emp, tipo, numero, fecha, base, naturaleza, nif="40303265045", pais="FR", rect=False):
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": emp, "tipo": tipo, "nif": nif, "pais": pais, "nombre": f"Operador {nif}", "numero": numero,
        "serie": "A" if tipo == "emitida" else "", "fecha": fecha, "total": base if tipo == "emitida" else base,
        "rectificativa": rect, "contrapartida": "7050001" if tipo == "emitida" else "6000001",
        "lineas_iva": [{"clave": "intracomunitaria", "base": base, "tipo_iva": "0" if tipo == "emitida" else "21",
                        "cuota": "0" if tipo == "emitida" else f"{int(base.replace(',', '')) * 21 // 100}",
                        "naturaleza": naturaleza}]})


def test_borrador_349_relacion_de_operadores(servicio, admin, emp):
    _intra(servicio, admin, emp, "emitida", "1", "2026-01-10", "1000", "bienes")
    _intra(servicio, admin, emp, "emitida", "2", "2026-02-10", "500", "bienes")
    _intra(servicio, admin, emp, "emitida", "3", "2026-02-11", "300", "servicios")
    _intra(servicio, admin, emp, "recibida", "C1", "2026-03-01", "200", "bienes", nif="123456789", pais="DE")
    _intra(servicio, admin, emp, "recibida", "C2", "2026-03-02", "100", "servicios", nif="EL094259216", pais="GR")
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": emp, "modelo": "349", "ejercicio": 2026, "periodo": "1T"})
    por = {f["clave_linea"]: f["valor"] for f in t.filas}
    assert por["E:FR40303265045"] == "1.500,00" and por["S:FR40303265045"] == "300,00"
    assert por["A:DE123456789"] == "200,00" and por["I:EL094259216"] == "100,00"
    assert por["total_E"] == "1.500,00" and por["resultado"] == "2.100,00"
    assert any("POR VERIFICAR" in a for a in t.avisos)


def test_349_avisa_si_corresponde_mensual(servicio, admin, emp):
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": emp, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "no", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no",
        "operaciones_intracomunitarias": "sí"})
    _intra(servicio, admin, emp, "emitida", "1", "2026-04-10", "60000", "bienes")
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": emp, "modelo": "349", "ejercicio": 2026, "periodo": "2T"})
    assert any("MENSUALMENTE" in a and "2T/2026" in a for a in t.avisos)
    # el aviso sigue en los trimestres siguientes (cuenta el trimestre y los 4 anteriores)
    t = servicio.consultar(admin, "borrador_modelo", {"empresa": emp, "modelo": "349", "ejercicio": 2026, "periodo": "4T"})
    assert any("MENSUALMENTE" in a for a in t.avisos)


def test_chat_349_por_concepto(servicio, admin, emp):
    from datetime import date

    from ai.chat.asistente import Asistente

    chat = Asistente(servicio, admin, hoy=date(2026, 10, 15))
    r = chat.responder("prepara la declaración de operaciones intracomunitarias del 3T")
    assert r.accion == "borrador_modelo" and r.parametros["modelo"] == "349" and r.parametros["periodo"] == "3T"
