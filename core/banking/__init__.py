"""Bancos y tesorería (M4): cuentas, extractos, conciliación y previsión.

Conciliación automática prudente: solo se concilia sola una operación cuando
hay UN único candidato claro. Todo lo demás queda pendiente para la persona.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from core import accounting as cont
from core import invoices as fac
from core.banking import norma43
from core.errores import ErrorUsuario
from core.money import ImporteInvalido, a_centimos, formatear

VENTANA_ANTES = 30    # días que un cobro/pago puede adelantarse a la fecha de la factura
VENTANA_DESPUES = 365  # días que puede retrasarse respecto a la fecha (o el vencimiento)


class ErrorBanco(ErrorUsuario, ValueError):
    pass


# ---------------------------------------------------------------- IBAN y cuentas
def normalizar_iban(iban: str) -> str:
    return re.sub(r"\s", "", iban or "").upper()


def validar_iban(iban: str) -> bool:
    iban = normalizar_iban(iban)
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{10,30}", iban):
        return False
    if iban.startswith("ES") and len(iban) != 24:
        return False
    reordenado = iban[4:] + iban[:4]
    numero = "".join(str(int(c, 36)) for c in reordenado)
    return int(numero) % 97 == 1


def validar_cuenta_nueva(conn, empresa_id: int, iban: str, nombre: str, subcuenta: str | None):
    cont.empresa(conn, empresa_id)
    iban = normalizar_iban(iban)
    if not validar_iban(iban):
        raise ErrorBanco(f"El IBAN {iban} no es válido")
    if not (nombre or "").strip():
        raise ErrorBanco("Falta el nombre de la cuenta")
    if conn.execute("SELECT 1 FROM cuentas_bancarias WHERE empresa_id = ? AND iban = ?", (empresa_id, iban)).fetchone():
        raise ErrorBanco(f"La cuenta {iban} ya está dada de alta")
    if subcuenta:
        if not subcuenta.startswith("57"):
            raise ErrorBanco("La subcuenta de un banco debe ser del subgrupo 57 (Tesorería)")
        nueva = cont.subcuenta(conn, empresa_id, subcuenta) is None
        if nueva:
            cont.validar_subcuenta_nueva(conn, empresa_id, subcuenta, nombre)
    else:
        subcuenta = fac.siguiente_subcuenta(conn, empresa_id, "572")
        nueva = True
    return iban, subcuenta, nueva


def crear_cuenta(conn, empresa_id: int, iban: str, nombre: str, subcuenta: str, nueva: bool) -> int:
    if nueva:
        cont.crear_subcuenta(conn, empresa_id, subcuenta, nombre.strip())
    return int(conn.execute(
        "INSERT INTO cuentas_bancarias (empresa_id, iban, nombre, subcuenta) VALUES (?, ?, ?, ?)",
        (empresa_id, iban, nombre.strip(), subcuenta)).lastrowid)


def cuenta_bancaria(conn, cuenta_id: int, empresa_id: int | None = None):
    fila = conn.execute("SELECT * FROM cuentas_bancarias WHERE id = ?", (cuenta_id,)).fetchone()
    if fila is None or (empresa_id is not None and fila["empresa_id"] != empresa_id):
        raise ErrorBanco(f"No existe la cuenta bancaria {cuenta_id}")
    return fila


# ---------------------------------------------------------------- Extractos
@dataclass(frozen=True)
class MovimientoLeido:
    fecha_operacion: date
    fecha_valor: date | None
    importe: int
    concepto: str
    referencia: str = ""


def leer_norma43(texto: str, iban: str) -> list[MovimientoLeido]:
    cuentas = norma43.leer(texto)
    entidad, oficina, numero = iban[4:8], iban[8:12], iban[14:24]
    propias = [c for c in cuentas if (c.entidad, c.oficina, c.cuenta) == (entidad, oficina, numero)]
    if not propias:
        leidas = ", ".join(f"{c.entidad}-{c.oficina}-{c.cuenta}" for c in cuentas)
        raise ErrorBanco(f"El fichero no contiene la cuenta {iban} (contiene: {leidas})")
    if any(c.divisa != "978" for c in propias):
        raise ErrorBanco("Solo se admiten extractos en euros (divisa 978)")
    return [MovimientoLeido(m.fecha_operacion, m.fecha_valor, m.importe, m.concepto,
                            " ".join(x for x in (m.documento.lstrip("0"), m.referencia1) if x))
            for c in propias for m in c.movimientos]


def leer_csv(texto: str) -> list[MovimientoLeido]:
    texto = texto.lstrip("﻿")
    lineas = [l for l in texto.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lineas:
        raise ErrorBanco("El fichero está vacío")
    lector = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=";")
    cabecera = [c.strip().lower() for c in lector.fieldnames or []]
    faltan = [c for c in ("fecha", "concepto", "importe") if c not in cabecera]
    if faltan:
        raise ErrorBanco(f"Faltan columnas: {', '.join(faltan)} (separador «;»)")
    resultado = []
    for n, bruta in enumerate(lector, start=2):
        f = {(k or "").strip().lower(): (v or "").strip() for k, v in bruta.items()}
        try:
            importe = a_centimos(f["importe"])
            resultado.append(MovimientoLeido(
                date.fromisoformat(f["fecha"]),
                date.fromisoformat(f["fecha_valor"]) if f.get("fecha_valor") else None,
                importe, f["concepto"], f.get("referencia", "")))
        except (ValueError, ImporteInvalido) as exc:
            raise ErrorBanco(f"Línea {n}: {exc}") from exc
        if importe == 0:
            raise ErrorBanco(f"Línea {n}: movimiento sin importe")
    return resultado


def claves_unicas(movimientos: list[MovimientoLeido]) -> list[str]:
    """Huella de cada movimiento; los idénticos dentro del fichero se numeran (1.º, 2.º…)."""
    vistos: dict[str, int] = {}
    claves = []
    for m in movimientos:
        base = "|".join([m.fecha_operacion.isoformat(), m.fecha_valor.isoformat() if m.fecha_valor else "",
                         str(m.importe), m.concepto.strip().upper(), m.referencia.strip().upper()])
        vistos[base] = vistos.get(base, 0) + 1
        claves.append(hashlib.sha256(f"{base}|{vistos[base]}".encode()).hexdigest()[:32])
    return claves


def preparar_importacion(conn, cuenta_id: int, movimientos: list[MovimientoLeido]):
    """Devuelve (nuevos con su clave, número de repetidos)."""
    claves = claves_unicas(movimientos)
    existentes = {f[0] for f in conn.execute(
        "SELECT clave_unica FROM movimientos_bancarios WHERE cuenta_bancaria_id = ?", (cuenta_id,))}
    nuevos = [(m, c) for m, c in zip(movimientos, claves) if c not in existentes]
    return nuevos, len(movimientos) - len(nuevos)


def importar(conn, cuenta_id: int, nuevos, origen: str) -> list[int]:
    ids = []
    for m, clave in nuevos:
        ids.append(int(conn.execute(
            """INSERT INTO movimientos_bancarios (cuenta_bancaria_id, fecha_operacion, fecha_valor, importe, concepto,
               referencia, clave_unica, origen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (cuenta_id, m.fecha_operacion.isoformat(), m.fecha_valor.isoformat() if m.fecha_valor else None,
             m.importe, m.concepto.strip(), m.referencia.strip(), clave, origen)).lastrowid))
    return ids


# ---------------------------------------------------------------- Conciliación
def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if unicodedata.category(c) != "Mn")


def _palabras(texto: str) -> set[str]:
    return {p for p in re.split(r"[^a-z0-9]+", _sin_acentos(texto)) if len(p) >= 4}


_FORMAS = {"sl", "sa", "slu", "sau", "sll", "scoop", "coop", "slp"}


@dataclass(frozen=True)
class Conciliacion:
    movimiento_id: int
    contrapartida: str                # subcuenta del tercero o de la regla
    factura_id: int | None
    explicacion: str
    asiento: cont.AsientoValidado


def facturas_candidatas(conn, empresa_id: int, mov) -> list:
    tipo = "emitida" if mov["importe"] > 0 else "recibida"
    fecha = date.fromisoformat(mov["fecha_operacion"])
    filas = conn.execute(
        """SELECT f.*, t.nombre, t.nif, t.subcuenta_proveedor, t.subcuenta_cliente
           FROM facturas f JOIN terceros t ON t.id = f.tercero_id
           WHERE f.empresa_id = ? AND f.tipo = ? AND f.estado = 'contabilizada' AND f.total = ?
             AND NOT EXISTS (SELECT 1 FROM movimientos_bancarios m WHERE m.factura_id = f.id)""",
        (empresa_id, tipo, abs(mov["importe"]))).fetchall()
    resultado = []
    for f in filas:
        desde = date.fromisoformat(f["fecha_expedicion"]) - timedelta(days=VENTANA_ANTES)
        referencia = date.fromisoformat(f["fecha_vencimiento"] or f["fecha_expedicion"])
        hasta = max(referencia, date.fromisoformat(f["fecha_expedicion"])) + timedelta(days=VENTANA_DESPUES)
        if desde <= fecha <= hasta:
            resultado.append(f)
    return resultado


def _menciona(mov, f) -> bool:
    texto = f"{mov['concepto']} {mov['referencia']}"
    plano = _sin_acentos(texto).replace(" ", "")
    if f["nif"] and f["nif"].lower() in plano:
        return True
    numero = _sin_acentos(f"{f['serie']}{f['numero']}").replace(" ", "")
    if len(numero) >= 3 and numero in plano:
        return True
    nombre = _palabras(f["nombre"]) - _FORMAS
    return bool(nombre) and nombre <= _palabras(texto)


def proponer_conciliacion(conn, empresa_id: int, mov, cuenta, reglas, excluidas: set[int]) -> Conciliacion | None:
    """Devuelve la conciliación si hay un único candidato claro; si no, None.

    ``excluidas``: facturas que no se pueden asignar solas (por ejemplo, porque
    otro movimiento pendiente también podría pagarlas).
    """
    posibles = facturas_candidatas(conn, empresa_id, mov)
    if any(f["id"] in excluidas for f in posibles):
        return None  # la unicidad se mide sobre TODAS las posibles, no sobre las que quedan
    candidatas = posibles
    elegida = None
    explicacion = ""
    if len(candidatas) == 1:
        elegida = candidatas[0]
        explicacion = "única factura pendiente por ese importe y fechas"
    elif len(candidatas) > 1:
        mencionadas = [f for f in candidatas if _menciona(mov, f)]
        if len(mencionadas) == 1:
            elegida = mencionadas[0]
            explicacion = "el concepto del banco cita esta factura o su proveedor/cliente"
    if elegida is not None:
        columna = "subcuenta_cliente" if elegida["tipo"] == "emitida" else "subcuenta_proveedor"
        contrapartida = elegida[columna]
        referencia = f"{elegida['serie']}{elegida['numero']}"
        concepto = f"{'Cobro' if mov['importe'] > 0 else 'Pago'} factura {referencia} {elegida['nombre']}"
        return _conciliacion(conn, empresa_id, mov, cuenta, contrapartida, elegida["id"], concepto,
                             f"Factura {referencia} de {elegida['nombre']}: {explicacion}")
    if candidatas:
        return None  # varias facturas posibles: decide la persona
    texto = _sin_acentos(mov["concepto"])
    aplicables = [r for r in reglas if _sin_acentos(r["patron"]) in texto]
    if len({r["subcuenta"] for r in aplicables}) == 1:
        r = aplicables[0]
        return _conciliacion(conn, empresa_id, mov, cuenta, r["subcuenta"], None, mov["concepto"],
                             f"Regla «{r['patron']}» → {r['subcuenta']}")
    return None


def _conciliacion(conn, empresa_id, mov, cuenta, contrapartida, factura_id, concepto, explicacion) -> Conciliacion:
    importe = mov["importe"]
    if importe > 0:
        lineas = [cont.Linea(cuenta["subcuenta"], debe=importe), cont.Linea(contrapartida, haber=importe)]
    else:
        lineas = [cont.Linea(contrapartida, debe=-importe), cont.Linea(cuenta["subcuenta"], haber=-importe)]
    asiento = cont.validar_asiento(conn, empresa_id, date.fromisoformat(mov["fecha_operacion"]), concepto[:200],
                                   lineas, "normal", mov["referencia"] or None)
    return Conciliacion(mov["id"], contrapartida, factura_id, explicacion, asiento)


def validar_conciliacion_manual(conn, empresa_id: int, movimiento_id: int, factura_id: int | None,
                                subcuenta: str | None, concepto: str | None) -> Conciliacion:
    mov = movimiento(conn, movimiento_id, empresa_id)
    if mov["estado"] == "conciliado":
        raise ErrorBanco(f"El movimiento {movimiento_id} ya está conciliado")
    cuenta = cuenta_bancaria(conn, mov["cuenta_bancaria_id"])
    if (factura_id is None) == (subcuenta is None):
        raise ErrorBanco("Indica una factura o una subcuenta (solo una de las dos)")
    if factura_id is not None:
        f = fac.factura(conn, factura_id, empresa_id)
        if f["estado"] != "contabilizada":
            raise ErrorBanco("La factura debe estar contabilizada antes de conciliar su cobro o pago")
        if conn.execute("SELECT 1 FROM movimientos_bancarios WHERE factura_id = ?", (factura_id,)).fetchone():
            raise ErrorBanco("La factura ya está conciliada con otro movimiento")
        esperado = f["total"] if f["tipo"] == "emitida" else -f["total"]
        if mov["importe"] != esperado:
            raise ErrorBanco(
                f"El importe del movimiento ({formatear(mov['importe'])}) no coincide con la factura "
                f"({formatear(esperado)}). Los cobros y pagos parciales aún no están disponibles.")
        t = conn.execute("SELECT * FROM terceros WHERE id = ?", (f["tercero_id"],)).fetchone()
        contrapartida = t["subcuenta_cliente" if f["tipo"] == "emitida" else "subcuenta_proveedor"]
        texto = concepto or f"{'Cobro' if mov['importe'] > 0 else 'Pago'} factura {f['serie']}{f['numero']} {t['nombre']}"
        return _conciliacion(conn, empresa_id, mov, cuenta, contrapartida, factura_id, texto, "Indicado por el usuario")
    if cont.subcuenta(conn, empresa_id, subcuenta) is None:
        raise ErrorBanco(f"La subcuenta {subcuenta} no existe")
    return _conciliacion(conn, empresa_id, mov, cuenta, subcuenta, None, concepto or mov["concepto"],
                         "Indicado por el usuario")


def aplicar_conciliacion(conn, empresa_id: int, c: Conciliacion) -> int:
    asiento_id, _ = cont.registrar_asiento(conn, empresa_id, c.asiento)
    conn.execute("UPDATE movimientos_bancarios SET estado = 'conciliado', factura_id = ?, asiento_id = ? WHERE id = ?",
                 (c.factura_id, asiento_id, c.movimiento_id))
    return asiento_id


def movimiento(conn, movimiento_id: int, empresa_id: int):
    fila = conn.execute(
        """SELECT m.* FROM movimientos_bancarios m JOIN cuentas_bancarias c ON c.id = m.cuenta_bancaria_id
           WHERE m.id = ? AND c.empresa_id = ?""", (movimiento_id, empresa_id)).fetchone()
    if fila is None:
        raise ErrorBanco(f"No existe el movimiento {movimiento_id}")
    return fila


# ---------------------------------------------------------------- Tesorería
def pendientes_cobro_pago(conn, empresa_id: int, hasta: date | None = None) -> list[dict]:
    """Facturas contabilizadas sin cobro/pago conciliado en banco."""
    sql = """SELECT f.id, f.tipo, f.serie || f.numero AS numero, t.nombre, f.total,
                    COALESCE(f.fecha_vencimiento, f.fecha_expedicion) AS vencimiento
             FROM facturas f JOIN terceros t ON t.id = f.tercero_id
             WHERE f.empresa_id = ? AND f.estado = 'contabilizada'
               AND NOT EXISTS (SELECT 1 FROM movimientos_bancarios m WHERE m.factura_id = f.id)"""
    args: list = [empresa_id]
    if hasta:
        sql += " AND COALESCE(f.fecha_vencimiento, f.fecha_expedicion) <= ?"
        args.append(hasta.isoformat())
    return [dict(f) for f in conn.execute(sql + " ORDER BY vencimiento, f.id", args)]


def saldo_subcuenta(conn, empresa_id: int, subcuenta: str, hasta: date) -> int:
    fila = conn.execute(
        """SELECT COALESCE(SUM(debe - haber), 0) FROM v_apuntes
           WHERE empresa_id = ? AND subcuenta = ? AND ejercicio = ? AND fecha <= ?""",
        (empresa_id, subcuenta, hasta.year, hasta.isoformat())).fetchone()
    return int(fila[0])
