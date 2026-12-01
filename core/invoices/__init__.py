"""Facturas recibidas y emitidas, terceros, libros registro de IVA y contabilización (M1, M2).

Principios:
* Lo estructuralmente imposible se rechaza (``ErrorFactura``).
* Lo dudoso NO se rechaza: la factura queda en estado «revisar» con sus motivos
  y no puede contabilizarse hasta que una persona la revise (SPEC §5 M1, §13).
* Los tipos de IVA admitidos vienen del paquete normativo del territorio.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date

from core import accounting as cont
from core import nif as nif_mod
from core.errores import ErrorUsuario
from core.money import ImporteInvalido, a_centimos, formatear

CLAVES_IVA = ("sujeta", "exenta", "no_sujeta", "isp", "intracomunitaria")
AUTOLIQUIDADAS = ("isp", "intracomunitaria")          # el IVA no va en la factura: lo declara quien recibe
CLAVES_RETENCION = ("actividades_economicas", "arrendamiento")
TIPOS = ("recibida", "emitida")

# Subcuentas por defecto (PGC; se crean al primer uso y se pueden cambiar).
CONFIG_POR_DEFECTO = {
    "iva_soportado": ("4720000", "Hacienda Pública, IVA soportado"),
    "iva_repercutido": ("4770000", "Hacienda Pública, IVA repercutido"),
    "retenciones_practicadas": ("4751000", "Hacienda Pública, acreedora por retenciones practicadas"),
    "retenciones_soportadas": ("4730000", "Hacienda Pública, retenciones y pagos a cuenta"),
    "prefijo_proveedores": ("400", "Cuenta de la que cuelgan los proveedores"),
    "prefijo_clientes": ("430", "Cuenta de la que cuelgan los clientes"),
    "longitud_subcuentas": ("7", "Dígitos de las subcuentas que se crean automáticamente"),
}


# Destinatario no identificado de facturas simplificadas (ventas a consumidores finales).
SIN_NIF = "SINIDENTIFICAR"


class ErrorFactura(ErrorUsuario, ValueError):
    pass


class FacturaDuplicada(ErrorFactura):
    pass


# ---------------------------------------------------------------- Datos
@dataclass(frozen=True)
class LineaIVA:
    clave: str
    base: int
    tipo_iva: int = 0
    cuota: int = 0
    deducible: bool = True
    naturaleza: str | None = None   # bienes | servicios (obligatoria en operaciones intracomunitarias, modelo 349)


NATURALEZAS = ("bienes", "servicios")


@dataclass(frozen=True)
class Retencion:
    clave: str
    base: int
    tipo: int
    cuota: int


@dataclass(frozen=True)
class DatosFactura:
    tipo: str
    nif: str
    nombre: str
    numero: str
    fecha_expedicion: date
    total: int
    lineas: tuple[LineaIVA, ...]
    retenciones: tuple[Retencion, ...] = ()
    pais: str = "ES"
    serie: str = ""
    fecha_operacion: date | None = None
    fecha_vencimiento: date | None = None
    rectificativa: bool = False
    contrapartida: str | None = None
    origen: str = "manual"
    documento: str | None = None
    simplificada: bool = False   # factura simplificada (puede no identificar al destinatario)

    @property
    def referencia(self) -> str:
        return f"{self.serie}{'-' if self.serie else ''}{self.numero}"


@dataclass(frozen=True)
class FacturaValidada:
    datos: DatosFactura
    nif: str
    tercero_id: int | None
    contrapartida: str | None
    motivos: tuple[str, ...] = field(default_factory=tuple)

    @property
    def estado(self) -> str:
        return "revisar" if self.motivos else "lista"


# ---------------------------------------------------------------- Utilidades
def cuota_teorica(base: int, tipo: int) -> int:
    """base × tipo redondeado al céntimo (mitad hacia arriba, simétrico para negativos)."""
    producto = abs(base) * tipo
    cuota = (producto + 5000) // 10000
    return cuota if base >= 0 else -cuota


def porcentaje_a_centesimas(texto) -> int:
    """'21' → 2100; '10,5' → 1050."""
    return a_centimos(texto)


def config(conn, empresa_id: int, clave: str) -> str:
    fila = conn.execute(
        "SELECT subcuenta FROM config_contable WHERE empresa_id = ? AND clave = ?", (empresa_id, clave)
    ).fetchone()
    return fila[0] if fila else CONFIG_POR_DEFECTO[clave][0]


def asegurar_subcuenta(conn, empresa_id: int, codigo: str, nombre: str) -> None:
    if cont.subcuenta(conn, empresa_id, codigo) is None:
        cont.crear_subcuenta(conn, empresa_id, codigo, nombre)


def siguiente_subcuenta(conn, empresa_id: int, prefijo: str, ocupadas: set[str] = frozenset()) -> str:
    longitud = int(config(conn, empresa_id, "longitud_subcuentas"))
    filas = conn.execute(
        "SELECT codigo FROM cuentas WHERE empresa_id = ? AND codigo LIKE ? || '%' AND length(codigo) = ?",
        (empresa_id, prefijo, longitud),
    ).fetchall()
    usados = {int(f[0][len(prefijo):]) for f in filas} | {int(c[len(prefijo):]) for c in ocupadas if c.startswith(prefijo)}
    n = max(usados, default=0) + 1
    codigo = f"{prefijo}{n:0{longitud - len(prefijo)}d}"
    if len(codigo) != longitud:
        raise ErrorFactura(f"No quedan subcuentas libres bajo {prefijo}")
    return codigo


def tercero(conn, empresa_id: int, pais: str, nif: str):
    return conn.execute(
        "SELECT * FROM terceros WHERE empresa_id = ? AND pais = ? AND nif = ?", (empresa_id, pais, nif)
    ).fetchone()


# ---------------------------------------------------------------- Validación
def _tipos_admitidos(motor, territorio: str, anio: int) -> tuple[set[int] | None, str | None]:
    try:
        paquete = motor.paquete(territorio, anio)
    except LookupError:
        return None, f"No hay paquete normativo de {territorio} para {anio}: no se pueden comprobar los tipos de IVA"
    tabla = paquete.tablas.get("iva", {})
    tipos = tabla.get("tipos_impositivos")
    if not tipos:
        return None, f"El paquete normativo {territorio}/{anio} no define tipos de IVA"
    return set(int(t) for t in tipos), None


def validar_factura(conn, motor, empresa_id: int, d: DatosFactura) -> FacturaValidada:
    emp = cont.empresa(conn, empresa_id)
    if d.tipo not in TIPOS:
        raise ErrorFactura(f"Tipo de factura no válido: {d.tipo}")
    if not d.numero.strip():
        raise ErrorFactura("Falta el número de factura")
    if not d.nombre.strip() or not d.nif.strip():
        raise ErrorFactura("Faltan el NIF o el nombre del " + ("proveedor" if d.tipo == "recibida" else "cliente"))
    if not re.fullmatch(r"[A-Z]{2}", d.pais or ""):
        raise ErrorFactura(f"País no válido (código ISO de dos letras): {d.pais!r}")
    if not d.lineas:
        raise ErrorFactura("La factura necesita al menos una línea de IVA (base y tipo)")
    for l in d.lineas:
        if l.clave not in CLAVES_IVA:
            raise ErrorFactura(f"Clave de IVA no válida: {l.clave}. Opciones: {', '.join(CLAVES_IVA)}")
        if not d.rectificativa and (l.base < 0 or l.cuota < 0):
            raise ErrorFactura("Importes negativos: solo se admiten en facturas rectificativas")
        if l.tipo_iva < 0:
            raise ErrorFactura("El tipo de IVA no puede ser negativo")
        if l.naturaleza is not None and l.naturaleza not in NATURALEZAS:
            raise ErrorFactura(f"Naturaleza no válida: {l.naturaleza}. Opciones: bienes, servicios")
    for r in d.retenciones:
        if r.clave not in CLAVES_RETENCION:
            raise ErrorFactura(f"Clave de retención no válida: {r.clave}. Opciones: {', '.join(CLAVES_RETENCION)}")
    claves_ret = [r.clave for r in d.retenciones]
    if len(claves_ret) != len(set(claves_ret)):
        raise ErrorFactura("Retención repetida")

    nif = nif_mod.normalizar(d.nif)
    if nif == emp["nif"] and d.pais == "ES":
        raise ErrorFactura("El NIF del tercero es el de la propia empresa")
    existente = tercero(conn, empresa_id, d.pais, nif)
    _comprobar_duplicado(conn, empresa_id, d, existente["id"] if existente else None)

    motivos: list[str] = []
    sin_identificar = d.simplificada and d.tipo == "emitida" and nif == SIN_NIF
    if d.pais == "ES" and not sin_identificar and not nif_mod.validar(nif):
        motivos.append(f"NIF {nif} no válido")

    if any(l.clave == "intracomunitaria" for l in d.lineas):
        from rules.common.ue import ESTADOS_MIEMBROS

        if d.pais == "ES" or d.pais not in ESTADOS_MIEMBROS:
            motivos.append(f"Operación intracomunitaria con un tercero de {d.pais}: debe ser de otro Estado de la UE "
                           "con NIF-IVA (modelo 349)")
        if any(l.clave == "intracomunitaria" and l.naturaleza is None for l in d.lineas):
            motivos.append("Operación intracomunitaria: indica si son bienes o servicios (modelo 349)")
    tipos, aviso = _tipos_admitidos(motor, emp["territorio"], d.fecha_expedicion.year)
    if aviso:
        motivos.append(aviso)
    for n, l in enumerate(d.lineas, start=1):
        sin_cuota = l.clave in ("exenta", "no_sujeta") or (d.tipo == "emitida" and l.clave in AUTOLIQUIDADAS)
        if sin_cuota:
            if l.tipo_iva or l.cuota:
                motivos.append(f"Línea {n}: operación {l.clave} con IVA en la factura")
            continue
        if tipos is not None and l.tipo_iva not in tipos:
            motivos.append(f"Línea {n}: tipo de IVA {formatear(l.tipo_iva)} % no previsto en la normativa")
        if abs(l.cuota - cuota_teorica(l.base, l.tipo_iva)) > 1:
            motivos.append(
                f"Línea {n}: la cuota {formatear(l.cuota)} no corresponde a {formatear(l.tipo_iva)} % "
                f"de {formatear(l.base)} ({formatear(cuota_teorica(l.base, l.tipo_iva))})")
    for r in d.retenciones:
        if abs(r.cuota - cuota_teorica(r.base, r.tipo)) > 1:
            motivos.append(f"Retención: la cuota {formatear(r.cuota)} no corresponde a {formatear(r.tipo)} % "
                           f"de {formatear(r.base)}")
    calculado = total_calculado(d)
    if calculado != d.total:
        motivos.append(f"El total {formatear(d.total)} no cuadra con bases, IVA y retenciones ({formatear(calculado)})")
    if d.tipo == "recibida" and any(not l.deducible for l in d.lineas):
        motivos.append("Tiene IVA no deducible: confirmar que es correcto")

    contrapartida = d.contrapartida
    if not contrapartida and existente:
        contrapartida = existente["contrapartida_gasto" if d.tipo == "recibida" else "contrapartida_ingreso"]
    if not contrapartida:
        motivos.append("Falta la cuenta de " + ("gasto" if d.tipo == "recibida" else "ingreso"))
    else:
        if cont.subcuenta(conn, empresa_id, contrapartida) is None:
            motivos.append(f"La subcuenta {contrapartida} no existe")
        grupos = ("6", "2") if d.tipo == "recibida" else ("7",)
        if contrapartida[0] not in grupos:
            motivos.append(f"La subcuenta {contrapartida} no es habitual para una factura {d.tipo}")
    return FacturaValidada(d, nif, existente["id"] if existente else None, contrapartida, tuple(motivos))


def total_calculado(d: DatosFactura) -> int:
    total = 0
    for l in d.lineas:
        total += l.base
        if l.clave not in AUTOLIQUIDADAS:
            total += l.cuota
    return total - sum(r.cuota for r in d.retenciones)


def _comprobar_duplicado(conn, empresa_id: int, d: DatosFactura, tercero_id: int | None) -> None:
    if d.tipo == "emitida":
        fila = conn.execute(
            "SELECT id FROM facturas WHERE empresa_id = ? AND tipo = 'emitida' AND serie = ? AND numero = ?",
            (empresa_id, d.serie, d.numero),
        ).fetchone()
    elif tercero_id is None:
        return
    else:
        fila = conn.execute(
            """SELECT id FROM facturas WHERE empresa_id = ? AND tipo = 'recibida' AND tercero_id = ?
               AND serie = ? AND numero = ? AND substr(fecha_expedicion, 1, 4) = ?""",
            (empresa_id, tercero_id, d.serie, d.numero, str(d.fecha_expedicion.year)),
        ).fetchone()
    if fila:
        raise FacturaDuplicada(f"Factura duplicada: {d.referencia} ya está registrada (nº interno {fila[0]})")


# ---------------------------------------------------------------- Registro
def registrar(conn, empresa_id: int, fv: FacturaValidada) -> int:
    d = fv.datos
    tercero_id = fv.tercero_id
    if tercero_id is None:
        existente = tercero(conn, empresa_id, d.pais, fv.nif)  # creado por otra factura del mismo lote
        tercero_id = existente["id"] if existente else int(conn.execute(
            "INSERT INTO terceros (empresa_id, pais, nif, nombre) VALUES (?, ?, ?, ?)",
            (empresa_id, d.pais, fv.nif, d.nombre.strip()),
        ).lastrowid)
    cur = conn.execute(
        """INSERT INTO facturas (empresa_id, tipo, tercero_id, serie, numero, fecha_expedicion, fecha_operacion,
           fecha_vencimiento, total, rectificativa, contrapartida, estado, motivos_revision, origen, documento)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (empresa_id, d.tipo, tercero_id, d.serie, d.numero, d.fecha_expedicion.isoformat(),
         d.fecha_operacion.isoformat() if d.fecha_operacion else None,
         d.fecha_vencimiento.isoformat() if d.fecha_vencimiento else None,
         d.total, int(d.rectificativa), fv.contrapartida, fv.estado,
         json.dumps(list(fv.motivos), ensure_ascii=False), d.origen, d.documento),
    )
    factura_id = int(cur.lastrowid)
    for orden, l in enumerate(d.lineas, start=1):
        conn.execute(
            """INSERT INTO lineas_iva (factura_id, orden, clave, base, tipo_iva, cuota, deducible, naturaleza)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (factura_id, orden, l.clave, l.base, l.tipo_iva, l.cuota, int(l.deducible), l.naturaleza),
        )
    for r in d.retenciones:
        conn.execute(
            "INSERT INTO retenciones (factura_id, clave, base, tipo, cuota) VALUES (?, ?, ?, ?, ?)",
            (factura_id, r.clave, r.base, r.tipo, r.cuota),
        )
    if fv.contrapartida and not fv.motivos:
        _aprender_contrapartida(conn, tercero_id, d.tipo, fv.contrapartida)
    return factura_id


def _aprender_contrapartida(conn, tercero_id: int, tipo: str, contrapartida: str) -> None:
    columna = "contrapartida_gasto" if tipo == "recibida" else "contrapartida_ingreso"
    actual = conn.execute(f"SELECT {columna} FROM terceros WHERE id = ?", (tercero_id,)).fetchone()[0]
    if actual != contrapartida:
        conn.execute(f"UPDATE terceros SET {columna} = ? WHERE id = ?", (contrapartida, tercero_id))


def factura(conn, factura_id: int, empresa_id: int | None = None):
    fila = conn.execute(
        """SELECT f.*, t.nif, t.nombre, t.pais FROM facturas f JOIN terceros t ON t.id = f.tercero_id
           WHERE f.id = ?""", (factura_id,)).fetchone()
    if fila is None or (empresa_id is not None and fila["empresa_id"] != empresa_id):
        raise ErrorFactura(f"No existe la factura {factura_id}")
    return fila


def validar_revision(conn, factura_id: int, contrapartida: str | None):
    f = factura(conn, factura_id)
    if f["estado"] != "revisar":
        raise ErrorFactura(f"La factura {factura_id} no está pendiente de revisión")
    nueva = contrapartida or f["contrapartida"]
    if not nueva:
        raise ErrorFactura("Indica la cuenta de gasto o ingreso")
    if cont.subcuenta(conn, f["empresa_id"], nueva) is None:
        raise ErrorFactura(f"La subcuenta {nueva} no existe")
    return f, nueva


def marcar_revisada(conn, factura_id: int, contrapartida: str, usuario_id: int) -> None:
    f = factura(conn, factura_id)
    conn.execute(
        "UPDATE facturas SET estado = 'lista', contrapartida = ?, revisada_por = ? WHERE id = ?",
        (contrapartida, usuario_id, factura_id),
    )
    _aprender_contrapartida(conn, f["tercero_id"], f["tipo"], contrapartida)


def validar_anulacion(conn, factura_id: int):
    f = factura(conn, factura_id)
    if f["estado"] == "contabilizada":
        raise ErrorFactura("La factura está contabilizada: deshaz antes su contabilización")
    if conn.execute("SELECT 1 FROM movimientos_bancarios WHERE factura_id = ?", (factura_id,)).fetchone():
        raise ErrorFactura("La factura está conciliada con un movimiento bancario")
    return f


def anular(conn, factura_id: int) -> None:
    conn.execute("DELETE FROM lineas_iva WHERE factura_id = ?", (factura_id,))
    conn.execute("DELETE FROM retenciones WHERE factura_id = ?", (factura_id,))
    conn.execute("DELETE FROM facturas WHERE id = ?", (factura_id,))


# ---------------------------------------------------------------- Contabilización
@dataclass(frozen=True)
class ContabilizacionPrevista:
    factura_id: int
    asiento: cont.AsientoValidado
    subcuentas_nuevas: tuple[tuple[str, str], ...]   # (código, nombre) que se crearán
    subcuenta_tercero: str
    tercero_id: int


def _sumar(lineas: dict[str, int], subcuenta: str, importe_debe: int) -> None:
    lineas[subcuenta] = lineas.get(subcuenta, 0) + importe_debe


@dataclass
class Lote:
    """Reservas compartidas por las facturas que se contabilizan juntas."""

    previstas: set[str] = field(default_factory=set)        # subcuentas que el lote creará
    asignadas: dict[tuple, str] = field(default_factory=dict)  # (tercero, tipo) → subcuenta nueva


def preparar_contabilizacion(conn, factura_id: int, lote: Lote | None = None) -> ContabilizacionPrevista:
    """Calcula el asiento de una factura «lista» (sin escribir nada)."""
    lote = lote or Lote()
    previstas = lote.previstas
    f = factura(conn, factura_id)
    empresa_id = f["empresa_id"]
    if f["estado"] == "contabilizada":
        raise ErrorFactura(f"La factura {factura_id} ya está contabilizada")
    if f["estado"] != "lista":
        raise ErrorFactura(f"La factura {factura_id} está pendiente de revisión: no se puede contabilizar")
    t = conn.execute("SELECT * FROM terceros WHERE id = ?", (f["tercero_id"],)).fetchone()
    lineas_iva = conn.execute("SELECT * FROM lineas_iva WHERE factura_id = ? ORDER BY orden", (factura_id,)).fetchall()
    rets = conn.execute("SELECT * FROM retenciones WHERE factura_id = ?", (factura_id,)).fetchall()

    nuevas: dict[str, str] = {}
    columna = "subcuenta_proveedor" if f["tipo"] == "recibida" else "subcuenta_cliente"
    sub_tercero = t[columna] or lote.asignadas.get((t["id"], f["tipo"]))
    if not sub_tercero:
        prefijo = config(conn, empresa_id, "prefijo_proveedores" if f["tipo"] == "recibida" else "prefijo_clientes")
        sub_tercero = siguiente_subcuenta(conn, empresa_id, prefijo, previstas)
        lote.asignadas[(t["id"], f["tipo"])] = sub_tercero
        nuevas[sub_tercero] = t["nombre"]

    def cuenta_config(clave: str) -> str:
        codigo = config(conn, empresa_id, clave)
        if cont.subcuenta(conn, empresa_id, codigo) is None and codigo not in previstas:
            nuevas.setdefault(codigo, CONFIG_POR_DEFECTO.get(clave, ("", clave))[1])
        return codigo

    importes: dict[str, int] = {}
    contrapartida = f["contrapartida"]
    if f["tipo"] == "recibida":
        for l in lineas_iva:
            _sumar(importes, contrapartida, l["base"])
            if l["clave"] in ("sujeta",) + AUTOLIQUIDADAS and l["cuota"]:
                if l["deducible"]:
                    _sumar(importes, cuenta_config("iva_soportado"), l["cuota"])
                else:
                    _sumar(importes, contrapartida, l["cuota"])
                if l["clave"] in AUTOLIQUIDADAS:
                    _sumar(importes, cuenta_config("iva_repercutido"), -l["cuota"])
        for r in rets:
            _sumar(importes, cuenta_config("retenciones_practicadas"), -r["cuota"])
        _sumar(importes, sub_tercero, -f["total"])
    else:
        _sumar(importes, sub_tercero, f["total"])
        for r in rets:
            _sumar(importes, cuenta_config("retenciones_soportadas"), r["cuota"])
        for l in lineas_iva:
            _sumar(importes, contrapartida, -l["base"])
            if l["clave"] == "sujeta" and l["cuota"]:
                _sumar(importes, cuenta_config("iva_repercutido"), -l["cuota"])

    referencia = f"{f['serie']}{'-' if f['serie'] else ''}{f['numero']}"
    concepto = f"Factura {f['tipo']} {referencia} {t['nombre']}"
    lineas = []
    for subcuenta, importe in importes.items():
        if importe > 0:
            lineas.append(cont.Linea(subcuenta, debe=importe, nombre_subcuenta=nuevas.get(subcuenta)))
        elif importe < 0:
            lineas.append(cont.Linea(subcuenta, haber=-importe, nombre_subcuenta=nuevas.get(subcuenta)))
    if sum(importes.values()) != 0:
        raise ErrorFactura(f"La factura {referencia} no cuadra (total frente a bases, IVA y retenciones): corrígela")
    asiento = cont.validar_asiento(
        conn, empresa_id, date.fromisoformat(f["fecha_expedicion"]), concepto, lineas, "normal", referencia,
        permitir_subcuentas_nuevas=True, subcuentas_previstas=previstas,
    )
    previstas.update(c for c, _ in asiento.subcuentas_nuevas)
    return ContabilizacionPrevista(factura_id, asiento, asiento.subcuentas_nuevas, sub_tercero, t["id"])


def contabilizar(conn, empresa_id: int, prev: ContabilizacionPrevista) -> int:
    asiento_id, _ = cont.registrar_asiento(conn, empresa_id, prev.asiento)
    f = factura(conn, prev.factura_id)
    columna = "subcuenta_proveedor" if f["tipo"] == "recibida" else "subcuenta_cliente"
    conn.execute(f"UPDATE terceros SET {columna} = ? WHERE id = ? AND {columna} IS NULL",
                 (prev.subcuenta_tercero, prev.tercero_id))
    conn.execute("UPDATE facturas SET estado = 'contabilizada', asiento_id = ? WHERE id = ?",
                 (asiento_id, prev.factura_id))
    return asiento_id


# ---------------------------------------------------------------- Consultas
def libro_registro(conn, empresa_id: int, tipo: str, desde: date | None, hasta: date | None) -> list[dict]:
    sql = """SELECT f.id AS factura, f.fecha_expedicion AS fecha, f.serie, f.numero, t.nif, t.nombre, t.pais,
                    l.clave, l.base, l.tipo_iva, l.cuota, l.deducible, f.total, f.estado, f.rectificativa
             FROM lineas_iva l JOIN facturas f ON f.id = l.factura_id JOIN terceros t ON t.id = f.tercero_id
             WHERE f.empresa_id = ? AND f.tipo = ?"""
    args: list = [empresa_id, tipo]
    if desde:
        sql += " AND f.fecha_expedicion >= ?"
        args.append(desde.isoformat())
    if hasta:
        sql += " AND f.fecha_expedicion <= ?"
        args.append(hasta.isoformat())
    sql += " ORDER BY f.fecha_expedicion, f.serie, f.numero, l.orden"
    return [dict(f) for f in conn.execute(sql, args)]


# ---------------------------------------------------------------- Importación CSV (formato propio)
COLUMNAS_CSV = ("serie", "numero", "fecha", "nif", "nombre", "clave", "base", "tipo_iva", "cuota", "total")


def leer_csv(texto: str, tipo: str, origen: str) -> list[DatosFactura]:
    texto = texto.lstrip("﻿")
    lineas = [l for l in texto.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not lineas:
        raise ErrorFactura("El fichero está vacío")
    lector = csv.DictReader(io.StringIO("\n".join(lineas)), delimiter=";")
    cabecera = [c.strip().lower() for c in lector.fieldnames or []]
    faltan = [c for c in COLUMNAS_CSV if c not in cabecera]
    if faltan:
        raise ErrorFactura(f"Faltan columnas: {', '.join(faltan)} (separador «;»)")
    grupos: dict[tuple, list[tuple[int, dict]]] = {}
    for n, bruta in enumerate(lector, start=2):
        f = {(k or "").strip().lower(): (v or "").strip() for k, v in bruta.items()}
        pais = (f.get("pais") or "ES").upper()
        clave = (pais, nif_mod.normalizar(f["nif"]), f["serie"], f["numero"]) if tipo == "recibida" else (f["serie"], f["numero"])
        grupos.setdefault(clave, []).append((n, f))
    resultado = []
    for filas in grupos.values():
        n0, p = filas[0]
        try:
            lineas_iva = []
            for n, f in filas:
                lineas_iva.append(LineaIVA(
                    clave=f["clave"] or "sujeta",
                    base=a_centimos(f["base"]),
                    tipo_iva=porcentaje_a_centesimas(f["tipo_iva"] or "0"),
                    cuota=a_centimos(f["cuota"] or "0"),
                    deducible=(f.get("deducible") or "si").lower() not in ("no", "n", "0"),
                    naturaleza=(f.get("naturaleza") or "").lower() or None,
                ))
            retenciones = []
            if p.get("ret_clave"):
                retenciones.append(Retencion(p["ret_clave"], a_centimos(p.get("ret_base")),
                                             porcentaje_a_centesimas(p.get("ret_tipo") or "0"),
                                             a_centimos(p.get("ret_cuota"))))
            resultado.append(DatosFactura(
                tipo=tipo, nif=p["nif"], nombre=p["nombre"], pais=(p.get("pais") or "ES").upper(),
                serie=p["serie"], numero=p["numero"], fecha_expedicion=date.fromisoformat(p["fecha"]),
                fecha_vencimiento=date.fromisoformat(p["vencimiento"]) if p.get("vencimiento") else None,
                total=a_centimos(p["total"]), lineas=tuple(lineas_iva), retenciones=tuple(retenciones),
                rectificativa=(p.get("rectificativa") or "no").lower() in ("si", "sí", "s", "1"),
                contrapartida=p.get("contrapartida") or None, origen=origen,
            ))
        except (ValueError, ImporteInvalido) as exc:
            raise ErrorFactura(f"Línea {n0} (factura {p['serie']}{p['numero']}): {exc}") from exc
    return resultado
