"""Trazabilidad y deshacer (SPEC §5 «Trazabilidad», P6)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from core.db import transaccion
from core.errores import ErrorUsuario


class NoSePuedeDeshacer(ErrorUsuario):
    pass


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iniciar_operacion(
    conn: sqlite3.Connection,
    accion: str,
    parametros: dict[str, Any],
    resumen: list[str],
    usuario_id: int | None,
    empresa_id: int | None = None,
    deshace_a: int | None = None,
) -> int:
    """Registra la operación y la marca como «en curso». Debe ir dentro de una transacción."""
    if not conn.in_transaction:
        raise RuntimeError("iniciar_operacion requiere una transacción abierta")
    en_curso = conn.execute("SELECT operacion_id FROM contexto_operacion WHERE unico = 1").fetchone()[0]
    if en_curso is not None:
        raise RuntimeError("Ya hay una operación en curso")
    cur = conn.execute(
        """INSERT INTO operaciones (accion, parametros, resumen, usuario_id, empresa_id, momento, deshace_a)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            accion,
            json.dumps(parametros, ensure_ascii=False, sort_keys=True, default=str),
            json.dumps(resumen, ensure_ascii=False),
            usuario_id,
            empresa_id,
            ahora(),
            deshace_a,
        ),
    )
    conn.execute("UPDATE contexto_operacion SET operacion_id = ? WHERE unico = 1", (cur.lastrowid,))
    return int(cur.lastrowid)


def terminar_operacion(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE contexto_operacion SET operacion_id = NULL WHERE unico = 1")


def limpiar_contexto(conn: sqlite3.Connection) -> None:
    """Por seguridad: tras un error nunca debe quedar una operación «en curso»."""
    if not conn.in_transaction:
        with transaccion(conn):
            terminar_operacion(conn)


def _cambios_posteriores(conn: sqlite3.Connection, operacion_id: int) -> list[sqlite3.Row]:
    """Cambios de operaciones posteriores (vigentes) sobre las mismas filas."""
    return conn.execute(
        """
        SELECT DISTINCT o.id, o.accion
        FROM cambios c
        JOIN cambios mio ON mio.tabla = c.tabla AND mio.fila_id = c.fila_id
        JOIN operaciones o ON o.id = c.operacion_id
        WHERE mio.operacion_id = :op
          AND c.operacion_id > :op
          AND o.estado = 'aplicada'
          AND NOT EXISTS (
              SELECT 1 FROM operaciones d
              WHERE d.id = o.deshace_a AND d.estado = 'deshecha'
          )
        ORDER BY o.id
        """,
        {"op": operacion_id},
    ).fetchall()


def comprobar_deshacer(conn: sqlite3.Connection, operacion_id: int) -> sqlite3.Row:
    op = conn.execute("SELECT * FROM operaciones WHERE id = ?", (operacion_id,)).fetchone()
    if op is None:
        raise NoSePuedeDeshacer(f"No existe la operación {operacion_id}")
    if op["estado"] == "deshecha":
        raise NoSePuedeDeshacer(f"La operación {operacion_id} ya está deshecha")
    if op["deshace_a"] is not None:
        raise NoSePuedeDeshacer("No se puede deshacer un «deshacer»")
    if op["usuario_id"] is None:
        raise NoSePuedeDeshacer("La operación de instalación no se puede deshacer")
    posteriores = _cambios_posteriores(conn, operacion_id)
    if posteriores:
        lista = ", ".join(f"{p['id']} ({p['accion']})" for p in posteriores)
        raise NoSePuedeDeshacer(
            f"Hay operaciones posteriores que dependen de esta: {lista}. Deshazlas antes."
        )
    _comprobar_referencias(conn, operacion_id)
    return op


def _comprobar_referencias(conn: sqlite3.Connection, operacion_id: int) -> None:
    """Una fila creada por la operación no se puede quitar si otra fila (de fuera) la usa."""
    from core.db import TABLAS_AUDITADAS

    creadas: dict[str, set[int]] = {}
    tocadas: dict[str, set[int]] = {}  # filas que esta misma operación crea o modifica: se revierten antes
    for c in conn.execute(
        "SELECT tabla, fila_id, tipo FROM cambios WHERE operacion_id = ?", (operacion_id,)
    ):
        tocadas.setdefault(c["tabla"], set()).add(c["fila_id"])
        if c["tipo"] == "I":
            creadas.setdefault(c["tabla"], set()).add(c["fila_id"])
    for tabla_hija in TABLAS_AUDITADAS:
        for fk in conn.execute(f"PRAGMA foreign_key_list({tabla_hija})").fetchall():
            tabla_madre, columna = fk["table"], fk["from"]
            ids = creadas.get(tabla_madre)
            if not ids:
                continue
            propias = tocadas.get(tabla_hija, set())
            marcas = ",".join("?" for _ in ids)
            filas = conn.execute(
                f"SELECT id FROM {tabla_hija} WHERE {columna} IN ({marcas})", list(ids)
            ).fetchall()
            ajenas = [f["id"] for f in filas if f["id"] not in propias]
            if ajenas:
                raise NoSePuedeDeshacer(
                    f"Lo creado en esta operación ({tabla_madre}) se usa en {len(ajenas)} "
                    f"registro(s) de {tabla_hija} posteriores. Deshaz antes esas operaciones."
                )


def aplicar_deshacer(conn: sqlite3.Connection, operacion_id: int) -> int:
    """Revierte los cambios de una operación. Debe llamarse dentro de otra operación.

    Devuelve el número de filas restauradas.
    """
    comprobar_deshacer(conn, operacion_id)
    cambios = conn.execute(
        "SELECT * FROM cambios WHERE operacion_id = ? ORDER BY id DESC", (operacion_id,)
    ).fetchall()
    for c in cambios:
        tabla = c["tabla"]
        if c["tipo"] == "I":
            conn.execute(f"DELETE FROM {tabla} WHERE id = ?", (c["fila_id"],))
        elif c["tipo"] == "U":
            antes = json.loads(c["antes"])
            cols = [k for k in antes if k != "id"]
            conn.execute(
                f"UPDATE {tabla} SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                [antes[k] for k in cols] + [c["fila_id"]],
            )
        else:
            antes = json.loads(c["antes"])
            cols = list(antes)
            conn.execute(
                f"INSERT INTO {tabla} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                [antes[k] for k in cols],
            )
    conn.execute("UPDATE operaciones SET estado = 'deshecha' WHERE id = ?", (operacion_id,))
    return len(cambios)
