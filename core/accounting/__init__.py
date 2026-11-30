"""Núcleo contable (PGC PyMEs): plan de cuentas, asientos, diario, mayor y sumas y saldos.

Las funciones que escriben deben llamarse dentro de una operación confirmada
(lo garantizan los disparadores de trazabilidad); en la práctica solo las
usan las acciones de ``core.actions``.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
from dataclasses import dataclass
from datetime import date
from importlib import resources

from core import nif as nif_mod
from core.errores import ErrorUsuario
from core.money import ImporteInvalido, a_centimos

NIVELES = {1: "grupo", 2: "subgrupo", 3: "cuenta"}
LONGITUD_SUBCUENTA = (4, 12)


class ErrorContable(ErrorUsuario, ValueError):
    """Error de validación contable; el mensaje se muestra al usuario."""


# ---------------------------------------------------------------- Plan de cuentas
def cargar_pgc() -> list[tuple[str, str]]:
    texto = resources.files("core.accounting").joinpath("pgc_pymes.csv").read_text("utf-8")
    lineas = [l for l in texto.splitlines() if l and not l.startswith("#")]
    lector = csv.DictReader(lineas, delimiter=";")
    return [(f["codigo"].strip(), f["nombre"].strip()) for f in lector]


def sembrar_plan(conn: sqlite3.Connection, empresa_id: int) -> int:
    filas = [(empresa_id, c, n, NIVELES[len(c)], "pgc") for c, n in cargar_pgc()]
    conn.executemany(
        "INSERT INTO cuentas (empresa_id, codigo, nombre, nivel, origen) VALUES (?, ?, ?, ?, ?)", filas
    )
    return len(filas)


# ---------------------------------------------------------------- Empresas y ejercicios
def validar_empresa(conn, nif: str, razon_social: str, domicilio_social: str, territorio: str) -> str:
    nif = nif_mod.normalizar(nif)
    if not nif_mod.validar(nif):
        raise ErrorContable(f"El NIF {nif} no es válido")
    if not nif_mod.es_persona_juridica(nif):
        raise ErrorContable("Por ahora el programa es solo para sociedades (NIF de persona jurídica)")
    if not razon_social.strip() or not domicilio_social.strip():
        raise ErrorContable("Faltan la razón social o el domicilio social")
    if not re.fullmatch(r"[a-z_]+", territorio or ""):
        raise ErrorContable(f"Territorio no válido: {territorio!r}")
    if conn.execute("SELECT 1 FROM empresas WHERE nif = ?", (nif,)).fetchone():
        raise ErrorContable(f"Ya existe una empresa con NIF {nif}")
    return nif


def crear_empresa(conn, nif, razon_social, domicilio_social, territorio, origen_datos) -> int:
    nif = validar_empresa(conn, nif, razon_social, domicilio_social, territorio)
    cur = conn.execute(
        """INSERT INTO empresas (nif, razon_social, domicilio_social, territorio, origen_datos)
           VALUES (?, ?, ?, ?, ?)""",
        (nif, razon_social.strip(), domicilio_social.strip(), territorio, origen_datos),
    )
    empresa_id = int(cur.lastrowid)
    sembrar_plan(conn, empresa_id)
    return empresa_id


def empresa(conn, empresa_id: int) -> sqlite3.Row:
    fila = conn.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    if fila is None:
        raise ErrorContable(f"No existe la empresa {empresa_id}")
    return fila


def validar_ejercicio_nuevo(conn, empresa_id: int, anio: int, inicio: date | None, fin: date | None):
    empresa(conn, empresa_id)
    inicio = inicio or date(anio, 1, 1)
    fin = fin or date(anio, 12, 31)
    if fin < inicio:
        raise ErrorContable("La fecha de fin es anterior a la de inicio")
    try:
        limite = inicio.replace(year=inicio.year + 1)
    except ValueError:  # 29 de febrero
        limite = date(inicio.year + 1, 3, 1)
    if fin >= limite:
        raise ErrorContable("Un ejercicio no puede durar más de doce meses")
    if conn.execute("SELECT 1 FROM ejercicios WHERE empresa_id = ? AND anio = ?", (empresa_id, anio)).fetchone():
        raise ErrorContable(f"El ejercicio {anio} ya existe")
    solape = conn.execute(
        "SELECT anio FROM ejercicios WHERE empresa_id = ? AND fecha_inicio <= ? AND fecha_fin >= ?",
        (empresa_id, fin.isoformat(), inicio.isoformat()),
    ).fetchone()
    if solape:
        raise ErrorContable(f"Las fechas se solapan con el ejercicio {solape[0]}")
    return inicio, fin


def abrir_ejercicio(conn, empresa_id: int, anio: int, inicio: date | None = None, fin: date | None = None) -> int:
    inicio, fin = validar_ejercicio_nuevo(conn, empresa_id, anio, inicio, fin)
    cur = conn.execute(
        "INSERT INTO ejercicios (empresa_id, anio, fecha_inicio, fecha_fin) VALUES (?, ?, ?, ?)",
        (empresa_id, anio, inicio.isoformat(), fin.isoformat()),
    )
    return int(cur.lastrowid)


def ejercicio(conn, empresa_id: int, anio: int) -> sqlite3.Row:
    fila = conn.execute(
        "SELECT * FROM ejercicios WHERE empresa_id = ? AND anio = ?", (empresa_id, anio)
    ).fetchone()
    if fila is None:
        raise ErrorContable(f"No existe el ejercicio {anio}")
    return fila


def ejercicio_de_fecha(conn, empresa_id: int, fecha: date) -> sqlite3.Row:
    fila = conn.execute(
        "SELECT * FROM ejercicios WHERE empresa_id = ? AND fecha_inicio <= ? AND fecha_fin >= ?",
        (empresa_id, fecha.isoformat(), fecha.isoformat()),
    ).fetchone()
    if fila is None:
        raise ErrorContable(f"La fecha {fecha.isoformat()} no pertenece a ningún ejercicio abierto")
    if fila["estado"] != "abierto":
        raise ErrorContable(f"El ejercicio {fila['anio']} está cerrado")
    return fila


# ---------------------------------------------------------------- Subcuentas
def validar_subcuenta_nueva(conn, empresa_id: int, codigo: str, nombre: str) -> str:
    codigo = (codigo or "").strip()
    minimo, maximo = LONGITUD_SUBCUENTA
    if not re.fullmatch(rf"[0-9]{{{minimo},{maximo}}}", codigo):
        raise ErrorContable(f"La subcuenta {codigo!r} debe tener entre {minimo} y {maximo} dígitos")
    if not (nombre or "").strip():
        raise ErrorContable(f"Falta el nombre de la subcuenta {codigo}")
    madre = conn.execute(
        "SELECT 1 FROM cuentas WHERE empresa_id = ? AND codigo = ? AND nivel = 'cuenta'",
        (empresa_id, codigo[:3]),
    ).fetchone()
    if not madre:
        raise ErrorContable(f"La subcuenta {codigo} no cuelga de ninguna cuenta del plan ({codigo[:3]})")
    if conn.execute("SELECT 1 FROM cuentas WHERE empresa_id = ? AND codigo = ?", (empresa_id, codigo)).fetchone():
        raise ErrorContable(f"La subcuenta {codigo} ya existe")
    return codigo


def crear_subcuenta(conn, empresa_id: int, codigo: str, nombre: str) -> int:
    codigo = validar_subcuenta_nueva(conn, empresa_id, codigo, nombre)
    cur = conn.execute(
        "INSERT INTO cuentas (empresa_id, codigo, nombre, nivel, origen) VALUES (?, ?, ?, 'subcuenta', 'usuario')",
        (empresa_id, codigo, nombre.strip()),
    )
    return int(cur.lastrowid)


def subcuenta(conn, empresa_id: int, codigo: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM cuentas WHERE empresa_id = ? AND codigo = ? AND nivel = 'subcuenta'",
        (empresa_id, codigo),
    ).fetchone()


# ---------------------------------------------------------------- Asientos
@dataclass(frozen=True)
class Linea:
    subcuenta: str
    debe: int = 0
    haber: int = 0
    concepto: str | None = None
    nombre_subcuenta: str | None = None  # solo para crearla si no existe (importaciones)


@dataclass(frozen=True)
class AsientoValidado:
    ejercicio_id: int
    anio: int
    fecha: date
    concepto: str
    tipo: str
    documento: str | None
    lineas: tuple[Linea, ...]
    subcuentas_nuevas: tuple[tuple[str, str], ...]

    @property
    def total(self) -> int:
        return sum(l.debe for l in self.lineas)


def linea_desde_dict(d: dict) -> Linea:
    try:
        debe = a_centimos(d.get("debe"))
        haber = a_centimos(d.get("haber"))
    except ImporteInvalido as exc:
        raise ErrorContable(str(exc)) from exc
    return Linea(
        subcuenta=str(d.get("subcuenta", "")).strip(),
        debe=debe,
        haber=haber,
        concepto=(d.get("concepto") or None),
        nombre_subcuenta=(d.get("nombre_subcuenta") or None),
    )


def validar_asiento(
    conn,
    empresa_id: int,
    fecha: date,
    concepto: str,
    lineas: list[Linea],
    tipo: str = "normal",
    documento: str | None = None,
    permitir_subcuentas_nuevas: bool = False,
    subcuentas_previstas: set[str] | None = None,
) -> AsientoValidado:
    empresa(conn, empresa_id)
    if tipo not in ("apertura", "normal"):
        raise ErrorContable(f"Tipo de asiento no admitido: {tipo}")
    if not (concepto or "").strip():
        raise ErrorContable("El asiento necesita un concepto")
    ej = ejercicio_de_fecha(conn, empresa_id, fecha)
    if tipo == "apertura":
        if fecha.isoformat() != ej["fecha_inicio"]:
            raise ErrorContable("El asiento de apertura debe tener la fecha de inicio del ejercicio")
        if conn.execute(
            "SELECT 1 FROM asientos WHERE ejercicio_id = ? AND tipo = 'apertura'", (ej["id"],)
        ).fetchone():
            raise ErrorContable(f"El ejercicio {ej['anio']} ya tiene asiento de apertura")
    if len(lineas) < 2:
        raise ErrorContable("Un asiento necesita al menos dos apuntes")
    nuevas: dict[str, str] = {}
    previstas = subcuentas_previstas or set()
    for n, l in enumerate(lineas, start=1):
        if l.debe < 0 or l.haber < 0:
            raise ErrorContable(f"Apunte {n}: los importes no pueden ser negativos")
        if (l.debe == 0) == (l.haber == 0):
            raise ErrorContable(f"Apunte {n}: debe tener importe en el debe o en el haber (solo en uno)")
        if subcuenta(conn, empresa_id, l.subcuenta) is None and l.subcuenta not in previstas:
            if permitir_subcuentas_nuevas and l.nombre_subcuenta:
                if l.subcuenta not in nuevas:
                    validar_subcuenta_nueva(conn, empresa_id, l.subcuenta, l.nombre_subcuenta)
                    nuevas[l.subcuenta] = l.nombre_subcuenta.strip()
            else:
                raise ErrorContable(f"Apunte {n}: la subcuenta {l.subcuenta!r} no existe")
    debe = sum(l.debe for l in lineas)
    haber = sum(l.haber for l in lineas)
    if debe != haber:
        from core.money import formatear

        raise ErrorContable(
            f"El asiento no cuadra: debe {formatear(debe)} y haber {formatear(haber)}"
        )
    return AsientoValidado(
        ejercicio_id=ej["id"],
        anio=ej["anio"],
        fecha=fecha,
        concepto=concepto.strip(),
        tipo=tipo,
        documento=(documento or None),
        lineas=tuple(lineas),
        subcuentas_nuevas=tuple(nuevas.items()),
    )


def registrar_asiento(conn, empresa_id: int, v: AsientoValidado) -> tuple[int, int]:
    """Graba un asiento ya validado. Devuelve (id, número)."""
    for codigo, nombre in v.subcuentas_nuevas:
        if subcuenta(conn, empresa_id, codigo) is None:
            crear_subcuenta(conn, empresa_id, codigo, nombre)
    numero = conn.execute(
        "SELECT COALESCE(MAX(numero), 0) + 1 FROM asientos WHERE ejercicio_id = ?", (v.ejercicio_id,)
    ).fetchone()[0]
    cur = conn.execute(
        """INSERT INTO asientos (empresa_id, ejercicio_id, numero, fecha, concepto, tipo, documento)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (empresa_id, v.ejercicio_id, numero, v.fecha.isoformat(), v.concepto, v.tipo, v.documento),
    )
    asiento_id = int(cur.lastrowid)
    for orden, l in enumerate(v.lineas, start=1):
        cuenta = subcuenta(conn, empresa_id, l.subcuenta)
        conn.execute(
            """INSERT INTO apuntes (asiento_id, orden, cuenta_id, debe, haber, concepto)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (asiento_id, orden, cuenta["id"], l.debe, l.haber, l.concepto),
        )
    return asiento_id, int(numero)


# ---------------------------------------------------------------- Importaciones CSV
COLUMNAS_SALDOS = ("subcuenta", "nombre", "debe", "haber")
COLUMNAS_ASIENTOS = ("asiento", "fecha", "subcuenta", "nombre_subcuenta", "concepto", "debe", "haber", "documento")


def _leer_csv(texto: str, obligatorias: tuple[str, ...]) -> list[dict[str, str]]:
    texto = texto.lstrip("﻿")
    lineas = [l for l in texto.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lineas:
        raise ErrorContable("El fichero está vacío")
    lector = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=";")
    cabecera = [c.strip().lower() for c in (lector.fieldnames or [])]
    faltan = [c for c in obligatorias if c not in cabecera]
    if faltan:
        raise ErrorContable(f"Faltan columnas en el fichero: {', '.join(faltan)} (separador «;»)")
    filas = []
    for fila in lector:
        filas.append({(k or "").strip().lower(): (v or "").strip() for k, v in fila.items()})
    return filas


def preparar_saldos_iniciales(conn, empresa_id: int, anio: int, texto: str) -> AsientoValidado:
    ej = ejercicio(conn, empresa_id, anio)
    filas = _leer_csv(texto, COLUMNAS_SALDOS)
    lineas = []
    for n, f in enumerate(filas, start=2):
        try:
            debe, haber = a_centimos(f["debe"]), a_centimos(f["haber"])
        except ImporteInvalido as exc:
            raise ErrorContable(f"Línea {n}: {exc}") from exc
        if debe and haber:
            raise ErrorContable(f"Línea {n}: indica el saldo solo en debe o en haber")
        if not debe and not haber:
            continue
        if debe < 0 or haber < 0:
            raise ErrorContable(f"Línea {n}: los saldos no pueden ser negativos")
        lineas.append(Linea(f["subcuenta"], debe, haber, None, f.get("nombre") or None))
    return validar_asiento(
        conn,
        empresa_id,
        date.fromisoformat(ej["fecha_inicio"]),
        f"Asiento de apertura {anio}",
        lineas,
        tipo="apertura",
        permitir_subcuentas_nuevas=True,
    )


def preparar_asientos(conn, empresa_id: int, texto: str) -> list[AsientoValidado]:
    filas = _leer_csv(texto, COLUMNAS_ASIENTOS)
    grupos: dict[str, list[tuple[int, dict]]] = {}
    for n, f in enumerate(filas, start=2):
        if not f["asiento"]:
            raise ErrorContable(f"Línea {n}: falta el identificador de asiento")
        grupos.setdefault(f["asiento"], []).append((n, f))
    resultado = []
    previstas: set[str] = set()
    for clave, filas_asiento in grupos.items():
        fechas = {f["fecha"] for _, f in filas_asiento}
        if len(fechas) != 1:
            raise ErrorContable(f"Asiento {clave}: todas sus líneas deben tener la misma fecha")
        try:
            fecha = date.fromisoformat(fechas.pop())
        except ValueError as exc:
            raise ErrorContable(f"Asiento {clave}: fecha no válida (formato AAAA-MM-DD)") from exc
        lineas = []
        for n, f in filas_asiento:
            try:
                lineas.append(linea_desde_dict(f))
            except ErrorContable as exc:
                raise ErrorContable(f"Línea {n}: {exc}") from exc
        concepto = filas_asiento[0][1]["concepto"] or f"Asiento importado {clave}"
        documento = filas_asiento[0][1].get("documento") or None
        try:
            v = validar_asiento(
                conn, empresa_id, fecha, concepto, lineas, "normal", documento,
                permitir_subcuentas_nuevas=True, subcuentas_previstas=previstas,
            )
        except ErrorContable as exc:
            raise ErrorContable(f"Asiento {clave}: {exc}") from exc
        previstas.update(c for c, _ in v.subcuentas_nuevas)
        resultado.append(v)
    return resultado


# ---------------------------------------------------------------- Consultas
def libro_diario(conn, empresa_id: int, anio: int, desde: date | None = None, hasta: date | None = None):
    sql = "SELECT * FROM v_apuntes WHERE empresa_id = ? AND ejercicio = ?"
    args: list = [empresa_id, anio]
    if desde:
        sql += " AND fecha >= ?"
        args.append(desde.isoformat())
    if hasta:
        sql += " AND fecha <= ?"
        args.append(hasta.isoformat())
    sql += " ORDER BY asiento, orden"
    return [dict(f) for f in conn.execute(sql, args)]


def libro_mayor(conn, empresa_id: int, anio: int, codigo: str, desde: date | None = None, hasta: date | None = None):
    """Movimientos de una subcuenta (o de todas las que empiezan por ``codigo``) con saldo acumulado."""
    sql = """SELECT * FROM v_apuntes WHERE empresa_id = ? AND ejercicio = ? AND subcuenta LIKE ? || '%'"""
    args: list = [empresa_id, anio, codigo]
    if hasta:
        sql += " AND fecha <= ?"
        args.append(hasta.isoformat())
    sql += " ORDER BY fecha, asiento, orden"
    saldo = 0
    filas = []
    for f in conn.execute(sql, args):
        saldo += f["debe"] - f["haber"]
        if desde and f["fecha"] < desde.isoformat():
            continue
        d = dict(f)
        d["saldo"] = saldo
        filas.append(d)
    return filas


def sumas_y_saldos(conn, empresa_id: int, anio: int, hasta: date | None = None, nivel: str = "subcuenta"):
    """Balance de sumas y saldos. ``nivel``: grupo, subgrupo, cuenta o subcuenta."""
    digitos = {"grupo": 1, "subgrupo": 2, "cuenta": 3}.get(nivel)
    if nivel != "subcuenta" and digitos is None:
        raise ErrorContable(f"Nivel no válido: {nivel}")
    clave = "subcuenta" if digitos is None else f"substr(subcuenta, 1, {digitos})"
    sql = f"""SELECT {clave} AS codigo, SUM(debe) AS debe, SUM(haber) AS haber
              FROM v_apuntes WHERE empresa_id = ? AND ejercicio = ?"""
    args: list = [empresa_id, anio]
    if hasta:
        sql += " AND fecha <= ?"
        args.append(hasta.isoformat())
    sql += f" GROUP BY {clave} ORDER BY {clave}"
    nombres = dict(conn.execute("SELECT codigo, nombre FROM cuentas WHERE empresa_id = ?", (empresa_id,)).fetchall())
    resultado = []
    for f in conn.execute(sql, args):
        saldo = f["debe"] - f["haber"]
        resultado.append(
            {
                "codigo": f["codigo"],
                "nombre": nombres.get(f["codigo"], ""),
                "debe": f["debe"],
                "haber": f["haber"],
                "saldo_deudor": saldo if saldo > 0 else 0,
                "saldo_acreedor": -saldo if saldo < 0 else 0,
            }
        )
    return resultado
