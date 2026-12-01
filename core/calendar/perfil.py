"""Perfil fiscal de la empresa (SPEC §6.1).

El perfil es neutro respecto al territorio: los valores admitidos son
genéricos y es el paquete normativo del territorio el que decide qué
modelos aplica cada combinación.
"""

from __future__ import annotations

import sqlite3

from core.accounting import ErrorContable, empresa

FORMAS_JURIDICAS = ("SA", "SL", "SAL", "SLL", "cooperativa", "otra")
REGIMENES_IVA = ("general", "criterio_caja", "exento", "otro")
CAMPOS_BOOLEANOS = ("tiene_empleados", "paga_profesionales", "tiene_alquileres", "sii", "gran_empresa",
                    "operaciones_intracomunitarias", "intracomunitarias_mensual")
# Campos que se pueden omitir (valor por defecto «no»): añadidos después de la primera versión.
OPCIONALES = {"gran_empresa", "operaciones_intracomunitarias", "intracomunitarias_mensual"}


def validar_perfil(conn, empresa_id: int, ejercicio: int, datos: dict) -> dict:
    empresa(conn, empresa_id)
    if datos.get("forma_juridica") not in FORMAS_JURIDICAS:
        raise ErrorContable(f"Forma jurídica no válida. Opciones: {', '.join(FORMAS_JURIDICAS)}")
    if datos.get("regimen_iva") not in REGIMENES_IVA:
        raise ErrorContable(f"Régimen de IVA no válido. Opciones: {', '.join(REGIMENES_IVA)}")
    limpio = {
        "forma_juridica": datos["forma_juridica"],
        "regimen_iva": datos["regimen_iva"],
    }
    for campo in CAMPOS_BOOLEANOS:
        valor = datos.get(campo)
        if valor is None and campo in OPCIONALES:
            valor = False
        if not isinstance(valor, bool):
            raise ErrorContable(f"Falta indicar «{campo}» (sí/no)")
        limpio[campo] = valor
    if not 1900 < int(ejercicio) < 3000:
        raise ErrorContable("Ejercicio no válido")
    return limpio


def guardar_perfil(conn, empresa_id: int, ejercicio: int, datos: dict) -> int:
    d = validar_perfil(conn, empresa_id, ejercicio, datos)
    campos = ("forma_juridica", "regimen_iva") + CAMPOS_BOOLEANOS
    valores = tuple(int(d[c]) if isinstance(d[c], bool) else d[c] for c in campos)
    existente = conn.execute(
        "SELECT id FROM perfiles_fiscales WHERE empresa_id = ? AND ejercicio = ?", (empresa_id, ejercicio)
    ).fetchone()
    if existente:
        conn.execute(f"UPDATE perfiles_fiscales SET {', '.join(f'{c} = ?' for c in campos)} WHERE id = ?",
                     valores + (existente["id"],))
        return int(existente["id"])
    cur = conn.execute(
        f"INSERT INTO perfiles_fiscales ({', '.join(campos)}, empresa_id, ejercicio) "
        f"VALUES ({', '.join('?' for _ in campos)}, ?, ?)",
        valores + (empresa_id, ejercicio),
    )
    return int(cur.lastrowid)


def perfil(conn: sqlite3.Connection, empresa_id: int, ejercicio: int) -> dict | None:
    """Perfil como diccionario, incluido el territorio de la empresa (lo usa el motor de reglas)."""
    fila = conn.execute(
        """SELECT p.*, e.territorio FROM perfiles_fiscales p JOIN empresas e ON e.id = p.empresa_id
           WHERE p.empresa_id = ? AND p.ejercicio = ?""",
        (empresa_id, ejercicio),
    ).fetchone()
    if fila is None:
        return None
    d = dict(fila)
    for campo in CAMPOS_BOOLEANOS:
        d[campo] = bool(d[campo])
    d.pop("id")
    return d
