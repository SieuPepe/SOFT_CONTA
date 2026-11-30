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
