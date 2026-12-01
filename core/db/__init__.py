"""Acceso a la base de datos local SQLite (un único fichero, SPEC §4)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from importlib import resources
from typing import Iterator

VERSION_ESQUEMA = 5

# Tablas de negocio con trazabilidad y deshacer automáticos.
TABLAS_AUDITADAS = (
    "usuarios",
    "empresas",
    "perfiles_fiscales",
    "ejercicios",
    "cuentas",
    "asientos",
    "apuntes",
    "config_contable",
    "terceros",
    "facturas",
    "lineas_iva",
    "retenciones",
    "cuentas_bancarias",
    "movimientos_bancarios",
    "reglas_conciliacion",
    "declaraciones",
)


def conectar(ruta: str = ":memory:") -> sqlite3.Connection:
    """Abre (y si hace falta crea) la base de datos."""
    conn = sqlite3.connect(ruta, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if ruta != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    _inicializar(conn)
    return conn


def _inicializar(conn: sqlite3.Connection) -> None:
    from core.audit.disparadores import instalar_disparadores

    actual = _version(conn)
    if actual > VERSION_ESQUEMA:
        raise RuntimeError(
            f"La base de datos es de una versión más nueva ({actual}) que el programa ({VERSION_ESQUEMA})"
        )
    with transaccion(conn):
        for sentencia in _sentencias(resources.files("core.db").joinpath("schema.sql").read_text("utf-8")):
            conn.execute(sentencia)
        _migrar_columnas(conn)
        instalar_disparadores(conn, TABLAS_AUDITADAS)
        conn.execute(
            "INSERT OR REPLACE INTO meta (clave, valor) VALUES ('version_esquema', ?)",
            (str(VERSION_ESQUEMA),),
        )


# Columnas añadidas a tablas que ya existían (las bases de datos antiguas se actualizan al abrirse).
COLUMNAS_NUEVAS = (
    ("perfiles_fiscales", "gran_empresa", "INTEGER NOT NULL DEFAULT 0 CHECK (gran_empresa IN (0, 1))"),  # v4
    ("perfiles_fiscales", "operaciones_intracomunitarias",
     "INTEGER NOT NULL DEFAULT 0 CHECK (operaciones_intracomunitarias IN (0, 1))"),  # v5
    ("perfiles_fiscales", "intracomunitarias_mensual",
     "INTEGER NOT NULL DEFAULT 0 CHECK (intracomunitarias_mensual IN (0, 1))"),  # v5
    ("lineas_iva", "naturaleza", "TEXT CHECK (naturaleza IN ('bienes', 'servicios'))"),  # v5
)


def _migrar_columnas(conn: sqlite3.Connection) -> None:
    for tabla, columna, definicion in COLUMNAS_NUEVAS:
        existentes = {f[1] for f in conn.execute(f"PRAGMA table_info({tabla})")}
        if columna not in existentes:
            conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}")


def _version(conn: sqlite3.Connection) -> int:
    existe = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
    ).fetchone()
    if not existe:
        return 0
    fila = conn.execute("SELECT valor FROM meta WHERE clave = 'version_esquema'").fetchone()
    return int(fila[0]) if fila else 0


def _sentencias(script: str) -> Iterator[str]:
    """Divide un script SQL en sentencias completas (respeta BEGIN…END de disparadores)."""
    actual = ""
    for linea in script.splitlines(keepends=True):
        if linea.lstrip().startswith("--"):
            continue
        actual += linea
        if sqlite3.complete_statement(actual):
            if actual.strip():
                yield actual.strip()
            actual = ""
    if actual.strip():
        raise ValueError(f"Sentencia SQL incompleta: {actual[:80]}")


@contextmanager
def transaccion(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transacción explícita. Anida usando SAVEPOINT."""
    if conn.in_transaction:
        nombre = f"sp_{id(object())}"
        conn.execute(f"SAVEPOINT {nombre}")
        try:
            yield conn
        except BaseException:
            conn.execute(f"ROLLBACK TO {nombre}")
            conn.execute(f"RELEASE {nombre}")
            raise
        conn.execute(f"RELEASE {nombre}")
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
