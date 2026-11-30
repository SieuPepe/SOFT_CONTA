"""Disparadores de trazabilidad.

Para cada tabla de negocio se generan disparadores que:

* rechazan cualquier cambio si no hay una operación confirmada en curso
  (así ningún dato cambia sin pasar por el catálogo de acciones, P6);
* guardan en ``cambios`` el estado anterior y posterior de cada fila, que es
  lo que permite deshacer de forma genérica.
"""

from __future__ import annotations

import sqlite3

_SIN_OPERACION = "Cambio rechazado: todo cambio de datos debe hacerse mediante una acción confirmada"


def columnas(conn: sqlite3.Connection, tabla: str) -> list[str]:
    return [fila[1] for fila in conn.execute(f"PRAGMA table_info({tabla})")]


def _json(prefijo: str, cols: list[str]) -> str:
    pares = ", ".join(f"'{c}', {prefijo}.{c}" for c in cols)
    return f"json_object({pares})"


def instalar_disparadores(conn: sqlite3.Connection, tablas: tuple[str, ...]) -> None:
    op = "(SELECT operacion_id FROM contexto_operacion WHERE unico = 1)"
    for tabla in tablas:
        cols = columnas(conn, tabla)
        if "id" not in cols:
            raise ValueError(f"La tabla auditada {tabla} necesita columna id")
        for evento, letra, fila, antes, despues in (
            ("INSERT", "I", "NEW.id", "NULL", _json("NEW", cols)),
            ("UPDATE", "U", "NEW.id", _json("OLD", cols), _json("NEW", cols)),
            ("DELETE", "D", "OLD.id", _json("OLD", cols), "NULL"),
        ):
            conn.execute(f"DROP TRIGGER IF EXISTS audit_{tabla}_{letra}")
            conn.execute(
                f"""
                CREATE TRIGGER audit_{tabla}_{letra} AFTER {evento} ON {tabla}
                BEGIN
                    SELECT RAISE(ABORT, '{_SIN_OPERACION}') WHERE {op} IS NULL;
                    INSERT INTO cambios (operacion_id, tabla, fila_id, tipo, antes, despues)
                    VALUES ({op}, '{tabla}', {fila}, '{letra}', {antes}, {despues});
                END
                """
            )
