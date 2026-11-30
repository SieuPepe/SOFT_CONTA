"""Acciones de bancos, conciliación y tesorería (M4)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from core import accounting as cont
from core import banking as ban
from core.actions.base import ESCRITURA, Accion, Columna, Contexto, ErrorAccion, Parametro, Plan, Tabla, huella_fichero
from core.actions.catalogo import CATALOGO, P_DESDE, P_EMPRESA, P_HASTA, _leer_fichero, _periodo, _resumen_asiento
from core.money import formatear

registrar = CATALOGO.registrar

P_CUENTA = Parametro("cuenta", "entero", "Número de la cuenta bancaria (ver cuentas_bancarias)")


# ================================================================ Cuentas
def _v_alta_cuenta(ctx: Contexto, p: dict) -> Plan:
    iban, subcuenta, nueva = ban.validar_cuenta_nueva(ctx.conn, p["empresa"], p["iban"], p["nombre"], p.get("subcuenta"))
    resumen = [f"Dar de alta la cuenta bancaria {p['nombre'].strip()} ({iban})",
               f"  Subcuenta contable: {subcuenta}" + (" (se crea)" if nueva else " (ya existe)")]
    return Plan(resumen, (iban, subcuenta, nueva), p["empresa"])


registrar(Accion(
    "alta_cuenta_bancaria", "Alta de cuenta bancaria", "Da de alta una cuenta bancaria y su subcuenta 572.",
    "modificacion", "Bancos",
    (P_EMPRESA, Parametro("iban", "texto", "IBAN"), Parametro("nombre", "texto", "Nombre (p. ej. «Kutxabank principal»)"),
     Parametro("subcuenta", "texto", "Subcuenta 57x (si no se indica, se crea la siguiente 572)", obligatorio=False)),
    roles=ESCRITURA, validar=_v_alta_cuenta,
    aplicar=lambda ctx, p, plan: ban.crear_cuenta(ctx.conn, p["empresa"], plan.datos[0], p["nombre"], plan.datos[1], plan.datos[2])))


def _cuentas_bancarias(ctx: Contexto, p: dict) -> Tabla:
    hoy = date.today()
    filas = []
    for c in ctx.conn.execute("SELECT * FROM cuentas_bancarias WHERE empresa_id = ? ORDER BY id", (p["empresa"],)):
        pend = ctx.conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(importe), 0) FROM movimientos_bancarios WHERE cuenta_bancaria_id = ? AND estado = 'pendiente'",
            (c["id"],)).fetchone()
        filas.append({"id": c["id"], "nombre": c["nombre"], "iban": c["iban"], "subcuenta": c["subcuenta"],
                      "saldo": ban.saldo_subcuenta(ctx.conn, p["empresa"], c["subcuenta"], hoy),
                      "pendientes": pend[0], "importe_pendiente": pend[1]})
    return Tabla(
        (Columna("id", "Nº", "entero"), Columna("nombre", "Cuenta"), Columna("iban", "IBAN"),
         Columna("subcuenta", "Subcuenta"), Columna("saldo", "Saldo contable", "importe"),
         Columna("pendientes", "Mov. sin conciliar", "entero"), Columna("importe_pendiente", "Importe sin conciliar", "importe")),
        filas, f"Saldo contable = debe − haber de la subcuenta en el ejercicio {hoy.year} hasta hoy; "
               "movimientos sin conciliar = importados del banco y aún sin asiento")


registrar(Accion("cuentas_bancarias", "Cuentas bancarias", "Cuentas, saldos y movimientos pendientes de conciliar.",
                 "consulta", "Bancos", (P_EMPRESA,), consultar=_cuentas_bancarias))


# ================================================================ Extractos
def _v_importar_extracto(ctx: Contexto, p: dict) -> Plan:
    cuenta = ban.cuenta_bancaria(ctx.conn, p["cuenta"], p["empresa"])
    texto = _leer_fichero(p["fichero"])
    formato = p["formato"]
    if formato == "norma43":
        movimientos = ban.leer_norma43(texto, cuenta["iban"])
    else:
        movimientos = ban.leer_csv(texto)
    nuevos, repetidos = ban.preparar_importacion(ctx.conn, cuenta["id"], movimientos)
    entradas = sum(m.importe for m, _ in nuevos if m.importe > 0)
    salidas = -sum(m.importe for m, _ in nuevos if m.importe < 0)
    resumen = [f"Importar extracto {formato} de {Path(p['fichero']).name} (huella {huella_fichero(p['fichero'])}) "
               f"en la cuenta {cuenta['nombre']}",
               f"  {len(nuevos)} movimientos nuevos: entradas {formatear(entradas)}, salidas {formatear(salidas)}"]
    if repetidos:
        resumen.append(f"  {repetidos} movimientos ya estaban importados y se omiten")
    if nuevos:
        fechas = sorted(m.fecha_operacion for m, _ in nuevos)
        resumen.append(f"  Del {fechas[0].isoformat()} al {fechas[-1].isoformat()}")
    return Plan(resumen, nuevos, p["empresa"])


registrar(Accion(
    "importar_extracto", "Importar extracto bancario",
    "Importa movimientos desde un fichero Norma 43 o CSV. Los ya importados se omiten.",
    "modificacion", "Bancos",
    (P_EMPRESA, P_CUENTA, Parametro("fichero", "fichero", "Ruta del fichero"),
     Parametro("formato", "opcion", "Formato del fichero", opciones=("norma43", "csv"), obligatorio=False,
               por_defecto="norma43")),
    roles=ESCRITURA, validar=_v_importar_extracto,
    aplicar=lambda ctx, p, plan: ban.importar(ctx.conn, p["cuenta"], plan.datos,
                                              f"{p['formato']}:{huella_fichero(p['fichero'])}")))


def _movimientos(ctx: Contexto, p: dict) -> Tabla:
    sql = """SELECT m.id, m.fecha_operacion AS fecha, m.concepto, m.referencia, m.importe, m.estado,
                    f.serie || f.numero AS factura, c.nombre AS cuenta
             FROM movimientos_bancarios m JOIN cuentas_bancarias c ON c.id = m.cuenta_bancaria_id
             LEFT JOIN facturas f ON f.id = m.factura_id WHERE c.empresa_id = ?"""
    args: list = [p["empresa"]]
    if p.get("cuenta"):
        sql += " AND c.id = ?"
        args.append(p["cuenta"])
    if p.get("estado"):
        sql += " AND m.estado = ?"
        args.append(p["estado"])
    if p.get("desde"):
        sql += " AND m.fecha_operacion >= ?"
        args.append(p["desde"].isoformat())
    if p.get("hasta"):
        sql += " AND m.fecha_operacion <= ?"
        args.append(p["hasta"].isoformat())
    filas = [dict(f) for f in ctx.conn.execute(sql + " ORDER BY m.fecha_operacion, m.id", args)]
    return Tabla(
        (Columna("id", "Nº", "entero"), Columna("fecha", "Fecha", "fecha"), Columna("cuenta", "Cuenta"),
         Columna("concepto", "Concepto"), Columna("importe", "Importe", "importe"), Columna("estado", "Estado"),
         Columna("factura", "Factura")),
        filas, f"Movimientos bancarios importados{_periodo(p)} (positivo = entra dinero)")


registrar(Accion("movimientos_bancarios", "Movimientos bancarios", "Movimientos importados, con su estado de conciliación.",
                 "consulta", "Bancos",
                 (P_EMPRESA, Parametro("cuenta", "entero", "Cuenta bancaria", obligatorio=False),
                  Parametro("estado", "opcion", "Estado", obligatorio=False, opciones=("pendiente", "conciliado")),
                  P_DESDE, P_HASTA),
                 consultar=_movimientos))


# ================================================================ Conciliación
def _v_conciliar(ctx: Contexto, p: dict) -> Plan:
    sql = """SELECT m.* FROM movimientos_bancarios m JOIN cuentas_bancarias c ON c.id = m.cuenta_bancaria_id
             WHERE c.empresa_id = ? AND m.estado = 'pendiente'"""
    args: list = [p["empresa"]]
    if p.get("cuenta"):
        ban.cuenta_bancaria(ctx.conn, p["cuenta"], p["empresa"])
        sql += " AND c.id = ?"
        args.append(p["cuenta"])
    if p.get("desde"):
        sql += " AND m.fecha_operacion >= ?"
        args.append(p["desde"].isoformat())
    if p.get("hasta"):
        sql += " AND m.fecha_operacion <= ?"
        args.append(p["hasta"].isoformat())
    movs = ctx.conn.execute(sql + " ORDER BY m.fecha_operacion, m.id", args).fetchall()
    if not movs:
        raise ErrorAccion("No hay movimientos pendientes de conciliar en ese periodo")
    reglas = ctx.conn.execute("SELECT * FROM reglas_conciliacion WHERE empresa_id = ?", (p["empresa"],)).fetchall()
    propuestas, sin_conciliar, errores = [], 0, []
    # Una factura que podría pagar más de un movimiento pendiente no se asigna sola.
    veces: dict[int, int] = {}
    for m in movs:
        for f in ban.facturas_candidatas(ctx.conn, p["empresa"], m):
            veces[f["id"]] = veces.get(f["id"], 0) + 1
    excluidas = {f for f, n in veces.items() if n > 1}
    cuentas = {}
    for m in movs:
        cuenta = cuentas.setdefault(m["cuenta_bancaria_id"], ban.cuenta_bancaria(ctx.conn, m["cuenta_bancaria_id"]))
        try:
            c = ban.proponer_conciliacion(ctx.conn, p["empresa"], m, cuenta, reglas, excluidas)
        except cont.ErrorContable as exc:
            errores.append(f"  Movimiento {m['id']} ({m['fecha_operacion']}): {exc}")
            continue
        if c is None:
            sin_conciliar += 1
            continue
        propuestas.append(c)
    if not propuestas:
        raise ErrorAccion(f"Ninguno de los {len(movs)} movimientos pendientes tiene una conciliación clara: "
                          "concílialos a mano (conciliar_movimiento) o crea reglas")
    resumen = [f"Conciliar {len(propuestas)} de {len(movs)} movimientos pendientes{_periodo(p)}"]
    if sin_conciliar:
        resumen.append(f"  {sin_conciliar} quedan pendientes (sin candidato claro)")
    resumen += errores
    for c in propuestas:
        resumen.append(f"  Movimiento {c.movimiento_id}: {c.explicacion}")
        resumen += ["  " + l for l in _resumen_asiento(c.asiento)]
    return Plan(resumen, propuestas, p["empresa"])


registrar(Accion(
    "conciliar_banco", "Conciliar banco",
    "Concilia automáticamente los movimientos con un único candidato claro (factura o regla).",
    "modificacion", "Bancos",
    (P_EMPRESA, Parametro("cuenta", "entero", "Cuenta bancaria (todas si no se indica)", obligatorio=False), P_DESDE, P_HASTA),
    roles=ESCRITURA, validar=_v_conciliar,
    aplicar=lambda ctx, p, plan: [ban.aplicar_conciliacion(ctx.conn, p["empresa"], c) for c in plan.datos]))


def _v_conciliar_movimiento(ctx: Contexto, p: dict) -> Plan:
    c = ban.validar_conciliacion_manual(ctx.conn, p["empresa"], p["movimiento"], p.get("factura"),
                                        p.get("subcuenta"), p.get("concepto"))
    return Plan([f"Conciliar el movimiento {p['movimiento']}: {c.explicacion}"] + _resumen_asiento(c.asiento),
                c, p["empresa"])


registrar(Accion(
    "conciliar_movimiento", "Conciliar un movimiento",
    "Concilia un movimiento con una factura o con una subcuenta (p. ej. comisiones → 626).",
    "modificacion", "Bancos",
    (P_EMPRESA, Parametro("movimiento", "entero", "Número del movimiento"),
     Parametro("factura", "entero", "Factura que se cobra o paga", obligatorio=False),
     Parametro("subcuenta", "texto", "Subcuenta de contrapartida", obligatorio=False),
     Parametro("concepto", "texto", "Concepto del asiento", obligatorio=False)),
    roles=ESCRITURA, validar=_v_conciliar_movimiento,
    aplicar=lambda ctx, p, plan: ban.aplicar_conciliacion(ctx.conn, p["empresa"], plan.datos)))


def _v_regla(ctx: Contexto, p: dict) -> Plan:
    patron = p["patron"].strip()
    if len(patron) < 3:
        raise ErrorAccion("El texto de la regla debe tener al menos 3 caracteres")
    if cont.subcuenta(ctx.conn, p["empresa"], p["subcuenta"]) is None:
        raise ErrorAccion(f"La subcuenta {p['subcuenta']} no existe")
    if ctx.conn.execute("SELECT 1 FROM reglas_conciliacion WHERE empresa_id = ? AND patron = ?",
                        (p["empresa"], patron)).fetchone():
        raise ErrorAccion(f"Ya hay una regla para «{patron}»")
    return Plan([f"Crear regla: movimientos cuyo concepto contenga «{patron}» → subcuenta {p['subcuenta']}"],
                patron, p["empresa"])


registrar(Accion(
    "crear_regla_conciliacion", "Regla de conciliación",
    "Movimientos cuyo concepto contiene un texto van a una subcuenta (p. ej. «COMISION» → 6260000).",
    "modificacion", "Bancos",
    (P_EMPRESA, Parametro("patron", "texto", "Texto del concepto"), Parametro("subcuenta", "texto", "Subcuenta")),
    roles=ESCRITURA, validar=_v_regla,
    aplicar=lambda ctx, p, plan: ctx.conn.execute(
        "INSERT INTO reglas_conciliacion (empresa_id, patron, subcuenta) VALUES (?, ?, ?)",
        (p["empresa"], plan.datos, p["subcuenta"])).lastrowid))


# ================================================================ Tesorería
def _tesoreria(ctx: Contexto, p: dict) -> Tabla:
    hoy = p.get("desde") or date.today()
    hasta = p.get("hasta")
    if hasta and hasta < hoy:
        raise ErrorAccion("La fecha final de la previsión es anterior a la inicial")
    saldo = sum(ban.saldo_subcuenta(ctx.conn, p["empresa"], c["subcuenta"], hoy)
                for c in ctx.conn.execute("SELECT subcuenta FROM cuentas_bancarias WHERE empresa_id = ?", (p["empresa"],)))
    filas = [{"fecha": hoy.isoformat(), "concepto": "Saldo contable de bancos", "cobro": 0, "pago": 0, "saldo": saldo}]
    for f in ban.pendientes_cobro_pago(ctx.conn, p["empresa"], hasta):
        cobro = f["total"] if f["tipo"] == "emitida" else 0
        pago = f["total"] if f["tipo"] == "recibida" else 0
        saldo += cobro - pago
        filas.append({"fecha": max(f["vencimiento"], hoy.isoformat()),
                      "concepto": f"{'Cobro' if cobro else 'Pago'} {f['numero']} {f['nombre']}"
                                  + (" (vencida)" if f["vencimiento"] < hoy.isoformat() else ""),
                      "cobro": cobro, "pago": pago, "saldo": saldo})
    return Tabla(
        (Columna("fecha", "Fecha", "fecha"), Columna("concepto", "Concepto"), Columna("cobro", "Cobro", "importe"),
         Columna("pago", "Pago", "importe"), Columna("saldo", "Saldo previsto", "importe")),
        filas,
        "Previsión = saldo contable de las cuentas bancarias + facturas contabilizadas sin cobro/pago conciliado, "
        "por fecha de vencimiento (o de factura si no tiene); las vencidas se sitúan hoy",
    )


registrar(Accion("tesoreria", "Previsión de tesorería", "Saldo de bancos y cobros y pagos pendientes por vencimiento.",
                 "consulta", "Bancos",
                 (P_EMPRESA, Parametro("desde", "fecha", "Fecha de partida (hoy si no se indica)", obligatorio=False),
                  Parametro("hasta", "fecha", "Horizonte de la previsión", obligatorio=False)),
                 consultar=_tesoreria))
