import pytest

from core.actions import AccionDenegada, ErrorAccion, PropuestaCaducada
from core.actions.base import ESCRITURA
from core.actions.catalogo import CATALOGO
from core.errores import ErrorUsuario

VENTA = [{"subcuenta": "4300001", "debe": "121"}, {"subcuenta": "7000001", "haber": "100"},
         {"subcuenta": "4770001", "haber": "21"}]


def volcado(conn):
    tablas = ["usuarios", "empresas", "perfiles_fiscales", "ejercicios", "cuentas", "asientos", "apuntes"]
    return {t: [tuple(f) for f in conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tablas}


def crear_usuario(servicio, admin, nombre, rol):
    servicio.ejecutar_confirmado(admin, "crear_usuario", {"nombre": nombre, "rol": rol})
    return servicio.usuario(nombre)


def test_catalogo_coherente():
    for a in CATALOGO.todas():
        assert a.titulo and a.descripcion and a.menu
        if a.tipo == "modificacion":
            assert a.roles <= ESCRITURA


def test_proponer_no_cambia_datos(conn, servicio, admin, empresa):
    antes = volcado(conn)
    p = servicio.proponer(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-02-01", "concepto": "Venta", "lineas": VENTA})
    assert volcado(conn) == antes
    assert p.resumen[0].startswith("Asiento normal del 2026-02-01")
    assert p.resumen[-1].strip() == "Total: 121,00"


def test_consulta_y_modificacion_no_se_mezclan(servicio, admin, empresa):
    with pytest.raises(ErrorAccion, match="proponer"):
        servicio.consultar(admin, "registrar_asiento", {})
    with pytest.raises(ErrorAccion, match="consulta"):
        servicio.proponer(admin, "libro_diario", {})
    with pytest.raises(ErrorAccion, match="No existe la acción"):
        servicio.consultar(admin, "borrar_todo", {})


def test_parametros(servicio, admin, empresa):
    with pytest.raises(ErrorAccion, match="Falta el parámetro «concepto»"):
        servicio.proponer(admin, "registrar_asiento", {"empresa": empresa, "fecha": "2026-02-01", "lineas": VENTA})
    with pytest.raises(ErrorAccion, match="no reconocidos"):
        servicio.consultar(admin, "listar_empresas", {"x": 1})
    with pytest.raises(ErrorAccion, match="fecha"):
        servicio.consultar(admin, "libro_diario", {"empresa": empresa, "ejercicio": 2026, "desde": "01/02/2026"})
    with pytest.raises(ErrorAccion, match="No existe la empresa"):
        servicio.consultar(admin, "listar_ejercicios", {"empresa": "B99999999"})


def test_roles(servicio, admin, empresa):
    asesor = crear_usuario(servicio, admin, "asesora", "asesor_externo")
    adm = crear_usuario(servicio, admin, "aux", "administrativo")
    assert servicio.consultar(asesor, "libro_diario", {"empresa": empresa, "ejercicio": 2026}).filas == []
    with pytest.raises(AccionDenegada):
        servicio.proponer(asesor, "registrar_asiento", {
            "empresa": empresa, "fecha": "2026-02-01", "concepto": "x", "lineas": VENTA})
    with pytest.raises(AccionDenegada):
        servicio.proponer(adm, "crear_usuario", {"nombre": "z", "rol": "administrador"})
    with pytest.raises(AccionDenegada):
        servicio.consultar(asesor, "listar_usuarios")
    assert all(a.tipo == "consulta" for a in servicio.catalogo.visibles(asesor))


def test_confirmacion_unica_y_personal(servicio, admin, empresa):
    adm = crear_usuario(servicio, admin, "aux", "administrativo")
    p = servicio.proponer(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-02-01", "concepto": "Venta", "lineas": VENTA})
    with pytest.raises(AccionDenegada):
        servicio.confirmar(adm, p.token)
    servicio.confirmar(admin, p.token)
    with pytest.raises(PropuestaCaducada):
        servicio.confirmar(admin, p.token)


def test_propuesta_caduca_si_cambian_los_datos(conn, servicio, admin, empresa):
    p1 = servicio.proponer(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    p2 = servicio.proponer(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    servicio.confirmar(admin, p1.token)
    with pytest.raises(ErrorUsuario, match="ya existe"):
        servicio.confirmar(admin, p2.token)

    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "si", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"})
    cambio = {"empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
              "tiene_empleados": "no", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"}
    p3 = servicio.proponer(admin, "guardar_perfil_fiscal", cambio)
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {**cambio, "sii": "si"})
    with pytest.raises(PropuestaCaducada):
        servicio.confirmar(admin, p3.token)


def test_error_en_aplicar_no_deja_nada(conn, servicio, admin, empresa, monkeypatch):
    from core import accounting

    antes = volcado(conn)
    n_ops = conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0]

    def falla(*a, **k):
        raise RuntimeError("fallo simulado")

    p = servicio.proponer(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-02-01", "concepto": "Venta", "lineas": VENTA})
    monkeypatch.setattr(accounting, "registrar_asiento", falla)
    with pytest.raises(RuntimeError):
        servicio.confirmar(admin, p.token)
    assert volcado(conn) == antes
    assert conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0] == n_ops
    assert conn.execute("SELECT operacion_id FROM contexto_operacion").fetchone()[0] is None


def test_deshacer(conn, servicio, admin, empresa):
    antes = volcado(conn)
    r = servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-02-01", "concepto": "Venta", "lineas": VENTA})
    assert volcado(conn) != antes
    p = servicio.proponer(admin, "deshacer_operacion", {"operacion": r.operacion_id})
    assert "Deshacer la operación" in p.resumen[0]
    servicio.confirmar(admin, p.token)
    assert volcado(conn) == antes
    with pytest.raises(ErrorUsuario, match="ya está deshecha"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": r.operacion_id})
    hist = servicio.consultar(admin, "historial_operaciones", {"empresa": empresa})
    assert hist.filas[0]["accion"] == "deshacer_operacion"


def test_deshacer_perfil_restaura_valores(conn, servicio, admin, empresa):
    base = {"empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
            "tiene_empleados": True, "paga_profesionales": False, "tiene_alquileres": False, "sii": False}
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", base)
    antes = volcado(conn)
    r = servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {**base, "regimen_iva": "exento"})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r.operacion_id})
    assert volcado(conn) == antes


def test_deshacer_con_dependencias(servicio, admin, empresa):
    r1 = servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    r2 = servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-02-01", "concepto": "Venta",
        "lineas": [{"subcuenta": "4300002", "debe": "1"}, {"subcuenta": "7000001", "haber": "1"}]})
    # La subcuenta la usa un asiento posterior: no se puede borrar
    with pytest.raises(ErrorUsuario, match="se usa en 1 registro"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": r1.operacion_id})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r2.operacion_id})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r1.operacion_id})


def test_deshacer_con_cambio_posterior_en_la_misma_fila(servicio, admin, empresa):
    base = {"empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
            "tiene_empleados": True, "paga_profesionales": False, "tiene_alquileres": False, "sii": False}
    r1 = servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", base)
    r2 = servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {**base, "sii": True})
    with pytest.raises(ErrorUsuario, match="posteriores"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": r1.operacion_id})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r2.operacion_id})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r1.operacion_id})


def test_solo_admin_deshace_lo_ajeno(servicio, admin, empresa):
    aux = crear_usuario(servicio, admin, "aux", "administrativo")
    r = servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    with pytest.raises(AccionDenegada):
        servicio.proponer(aux, "deshacer_operacion", {"operacion": r.operacion_id})
    r2 = servicio.ejecutar_confirmado(aux, "crear_subcuenta", {"empresa": empresa, "codigo": "4300003", "nombre": "C"})
    servicio.ejecutar_confirmado(aux, "deshacer_operacion", {"operacion": r2.operacion_id})


def test_no_se_deshace_instalacion_ni_deshacer(conn, servicio, admin, empresa):
    with pytest.raises(ErrorUsuario, match="instalación"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": 1})
    r = servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    d = servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": r.operacion_id})
    with pytest.raises(ErrorUsuario, match="«deshacer»"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": d.operacion_id})
