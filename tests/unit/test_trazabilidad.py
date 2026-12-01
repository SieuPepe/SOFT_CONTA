import sqlite3

import pytest

from core.actions import ErrorAccion


def test_ningun_cambio_fuera_de_operacion(conn, admin):
    with pytest.raises(sqlite3.IntegrityError, match="acción confirmada"):
        conn.execute("INSERT INTO usuarios (nombre, rol) VALUES ('x', 'administrativo')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE usuarios SET rol = 'administrativo'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM usuarios")


def test_datos_de_empresa_bloqueados(conn, servicio, admin, empresa):
    from core import audit
    from core.db import transaccion

    with pytest.raises(sqlite3.IntegrityError, match="licencia"):
        with transaccion(conn):
            audit.iniciar_operacion(conn, "prueba", {}, [], admin.id)
            conn.execute("UPDATE empresas SET razon_social = 'Otra' WHERE id = ?", (empresa,))
    assert conn.execute("SELECT operacion_id FROM contexto_operacion").fetchone()[0] is None


def test_cada_cambio_queda_registrado(conn, servicio, admin, empresa):
    r = servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-03-01", "concepto": "Venta",
        "lineas": [{"subcuenta": "4300001", "debe": "121"},
                   {"subcuenta": "7000001", "haber": "100"},
                   {"subcuenta": "4770001", "haber": "21"}]})
    cambios = conn.execute("SELECT tabla, tipo FROM cambios WHERE operacion_id = ?", (r.operacion_id,)).fetchall()
    assert [(c[0], c[1]) for c in cambios] == [("asientos", "I")] + [("apuntes", "I")] * 3
    op = conn.execute("SELECT * FROM operaciones WHERE id = ?", (r.operacion_id,)).fetchone()
    assert op["usuario_id"] == admin.id and op["accion"] == "registrar_asiento" and op["empresa_id"] == empresa


def test_instalar_solo_una_vez(conn, admin):
    from core.actions import instalar

    with pytest.raises(ErrorAccion):
        instalar(conn, "otro")


def test_migracion_anade_columna_a_base_antigua(tmp_path):
    """Una base de datos creada antes de la v4 (sin «gran_empresa») se actualiza al abrirla."""
    import sqlite3

    from core.db import conectar

    ruta = str(tmp_path / "antigua.sqlite3")
    conn = conectar(ruta)
    conn.close()
    bruta = sqlite3.connect(ruta)
    bruta.executescript("""
        DROP TRIGGER IF EXISTS audit_perfiles_fiscales_I; DROP TRIGGER IF EXISTS audit_perfiles_fiscales_U;
        DROP TRIGGER IF EXISTS audit_perfiles_fiscales_D;
        ALTER TABLE perfiles_fiscales DROP COLUMN gran_empresa;
        UPDATE meta SET valor = '3' WHERE clave = 'version_esquema';""")
    bruta.commit()
    bruta.close()
    conn = conectar(ruta)
    columnas = {f[1] for f in conn.execute("PRAGMA table_info(perfiles_fiscales)")}
    assert "gran_empresa" in columnas
    from core.db import VERSION_ESQUEMA

    assert conn.execute("SELECT valor FROM meta WHERE clave = 'version_esquema'").fetchone()[0] == str(VERSION_ESQUEMA)
