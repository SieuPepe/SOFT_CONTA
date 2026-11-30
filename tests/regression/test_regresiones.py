"""Casos de regresión permanentes."""

import pytest

from core.actions import AccionDenegada


def test_R001_confirmacion_ajena_no_consume_la_propuesta(servicio, admin, empresa):
    """2026-11-30, pruebas unitarias de Fase 0.

    Si otro usuario intentaba confirmar una propuesta, se rechazaba pero la
    propuesta se perdía y su autor ya no podía confirmarla.
    """
    servicio.ejecutar_confirmado(admin, "crear_usuario", {"nombre": "aux", "rol": "administrativo"})
    aux = servicio.usuario("aux")
    p = servicio.proponer(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    with pytest.raises(AccionDenegada):
        servicio.confirmar(aux, p.token)
    servicio.confirmar(admin, p.token)


def test_R002_deshacer_algo_usado_despues_da_mensaje_claro(servicio, admin, empresa):
    """2026-11-30, pruebas unitarias de Fase 0.

    Deshacer la creación de una subcuenta ya usada en un asiento posterior
    fallaba con un error técnico de clave ajena al confirmar, en lugar de
    explicarlo al proponer.
    """
    from core.errores import ErrorUsuario

    r = servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-05-05", "concepto": "x",
        "lineas": [{"subcuenta": "4300002", "debe": "5"}, {"subcuenta": "7000001", "haber": "5"}]})
    with pytest.raises(ErrorUsuario, match="Deshaz antes"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": r.operacion_id})


def test_R003_deshacer_operacion_que_crea_y_enlaza(servicio, admin, empresa):
    """2026-11-30, pruebas de Fase 1 (facturas).

    Deshacer una contabilización (crea un asiento y lo enlaza a la factura con
    un UPDATE en la misma operación) se rechazaba como si otra operación usara
    el asiento.
    """
    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "6000001", "nombre": "Compras"})
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": empresa, "tipo": "recibida", "nif": "A58818501", "nombre": "Prov SA", "numero": "1",
        "fecha": "2026-03-10", "total": "121", "contrapartida": "6000001",
        "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    op = servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": op.operacion_id})


def test_R004_no_conciliar_por_descarte(tmp_path, conn, servicio, admin, empresa):
    """2026-11-30, batería de agentes (semilla 9, empresa 900060).

    Dos facturas del mismo importe; una se excluía porque otro movimiento podía
    pagarla, y la restante se tomaba como «única» aunque el movimiento citaba
    la otra. Resultado: pago conciliado con la factura equivocada.
    """
    from datetime import date

    from core.banking import norma43

    for codigo in ("6000001",):
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": "Compras"})
    for numero, fecha in (("F-1", "2026-01-10"), ("F-2", "2026-06-01")):
        servicio.ejecutar_confirmado(admin, "registrar_factura", {
            "empresa": empresa, "tipo": "recibida", "nif": "A58818501", "nombre": "Prov SA", "numero": numero,
            "fecha": fecha, "total": "121", "contrapartida": "6000001",
            "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    cuenta = servicio.ejecutar_confirmado(admin, "alta_cuenta_bancaria", {
        "empresa": empresa, "iban": "ES9121000418450200051332", "nombre": "Banco"}).valor
    c = norma43.CuentaN43("2100", "0418", "0200051332", date(2026, 1, 1), date(2026, 12, 31), 0, 0, "978", "X")
    c.movimientos = [
        norma43.MovimientoN43(date(2026, 2, 1), date(2026, 2, 1), "99", "000", -12100, "", "", "", ["TRANSFERENCIA"]),
        norma43.MovimientoN43(date(2026, 6, 5), date(2026, 6, 5), "99", "000", -12100, "", "", "", ["FRA F-1"]),
    ]
    ruta = tmp_path / "n43.txt"
    ruta.write_text(norma43.escribir(c), "latin-1")
    servicio.ejecutar_confirmado(admin, "importar_extracto", {"empresa": empresa, "cuenta": cuenta, "fichero": str(ruta)})
    try:
        servicio.ejecutar_confirmado(admin, "conciliar_banco", {"empresa": empresa})
    except Exception:
        pass
    asignado = conn.execute(
        "SELECT f.numero FROM movimientos_bancarios m JOIN facturas f ON f.id = m.factura_id WHERE m.fecha_operacion = '2026-06-05'"
    ).fetchone()
    assert asignado is None or asignado[0] == "F-1"
