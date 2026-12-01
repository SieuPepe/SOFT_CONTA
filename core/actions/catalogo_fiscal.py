"""Acciones de modelos fiscales: borrador casilla a casilla y presentación (M5)."""

from __future__ import annotations

from core import banking as ban
from core import tax
from core.actions.base import ESCRITURA, Accion, Columna, Contexto, Parametro, Plan, Tabla, huella_fichero
from core.actions.catalogo import CATALOGO, P_EJERCICIO, P_EMPRESA, _nombre_empresa, _resumen_asiento
from core.money import formatear

registrar = CATALOGO.registrar

P_MODELO = Parametro("modelo", "texto", "Código del modelo (los de su territorio: ver modelos_aplicables)")
P_PERIODO = Parametro("periodo", "texto", "Periodo: 1T…4T, 01…12 o anual")


def _borrador(ctx: Contexto, p: dict) -> Tabla:
    b = tax.preparar_borrador(ctx.conn, ctx.motor, p["empresa"], p["modelo"], p["ejercicio"], p["periodo"])
    filas = []
    for l in b.lineas:
        valor = l.valor
        filas.append({
            "clave_linea": l.id,  # identificador estable de la línea (no se muestra como columna)
            "casilla": l.casilla or "pendiente",
            "descripcion": l.descripcion,
            "valor": "no disponible" if valor is None else (str(valor) if l.tipo == "numero" else formatear(valor)),
            "origen": l.origen,
            "documentos": ", ".join(map(str, l.documentos[:15])) + (" …" if len(l.documentos) > 15 else ""),
        })
    return Tabla(
        (Columna("casilla", "Casilla"), Columna("descripcion", "Concepto"), Columna("valor", "Valor"),
         Columna("origen", "Cálculo"), Columna("documentos", "Facturas de origen (nº)")),
        filas,
        f"Borrador del modelo {b.modelo} ({b.nombre}) {b.periodo}/{b.ejercicio}, del {b.desde.isoformat()} al "
        f"{b.hasta.isoformat()}, de {_nombre_empresa(ctx, p['empresa'])}. Calculado con el paquete {b.paquete} "
        "a partir de los libros registro (facturas revisadas)",
        b.avisos,
    )


registrar(Accion(
    "borrador_modelo", "Borrador de declaración",
    "Calcula el borrador casilla a casilla de un modelo de su territorio (ver modelos_aplicables) con el origen de cada cifra.",
    "consulta", "Fiscal", (P_EMPRESA, P_MODELO, P_EJERCICIO, P_PERIODO), consultar=_borrador))


def _v_presentada(ctx: Contexto, p: dict) -> Plan:
    subcuenta_banco = None
    if p.get("cuenta_bancaria"):
        subcuenta_banco = ban.cuenta_bancaria(ctx.conn, p["cuenta_bancaria"], p["empresa"])["subcuenta"]
    justificante = huella_fichero(p["justificante"]) if p.get("justificante") else None
    pres = tax.preparar_presentacion(ctx.conn, ctx.motor, p["empresa"], p["modelo"], p["ejercicio"], p["periodo"],
                                     p["fecha"], justificante, p["contabilizar"], subcuenta_banco, p.get("resultado"))
    b = pres.borrador
    resumen = [f"Marcar como PRESENTADO el modelo {b.modelo} {b.periodo}/{b.ejercicio} el {p['fecha'].isoformat()}",
               f"  Resultado: {formatear(b.resultado)}"]
    resumen.append(f"  Justificante: huella {justificante}" if justificante else "  Sin justificante adjunto")
    for a in b.avisos:
        resumen.append(f"  AVISO: {a}")
    if pres.asiento:
        resumen += ["  " + l for l in _resumen_asiento(pres.asiento)]
    if pres.asiento_pago:
        resumen += ["  " + l for l in _resumen_asiento(pres.asiento_pago)]
    if p["contabilizar"] and not pres.asiento_pago and b.resultado > 0:
        resumen.append("  El pago se contabilizará al conciliar el cargo del banco")
    return Plan(resumen, pres, p["empresa"])


registrar(Accion(
    "marcar_presentada", "Marcar declaración como presentada",
    "Tras presentarla en Zergabidea: guarda la foto del borrador, el justificante y contabiliza la liquidación.",
    "modificacion", "Fiscal",
    (P_EMPRESA, P_MODELO, P_EJERCICIO, P_PERIODO,
     Parametro("fecha", "fecha", "Fecha de presentación"),
     Parametro("justificante", "fichero", "Justificante de presentación (PDF)", obligatorio=False),
     Parametro("contabilizar", "booleano", "¿Contabilizar la liquidación?", obligatorio=False, por_defecto=True),
     Parametro("cuenta_bancaria", "entero", "Cuenta bancaria del pago (si ya se ha pagado)", obligatorio=False),
     Parametro("resultado", "importe", "Resultado presentado (obligatorio solo en modelos sin borrador; "
               "si se indica en los demás debe coincidir)", obligatorio=False)),
    roles=ESCRITURA, validar=_v_presentada,
    aplicar=lambda ctx, p, plan: tax.presentar(ctx.conn, p["empresa"], plan.datos)))


def _declaraciones(ctx: Contexto, p: dict) -> Tabla:
    sql = """SELECT id, modelo, ejercicio, periodo, fecha_presentacion, resultado, paquete,
                    CASE WHEN justificante IS NULL THEN 'no' ELSE 'sí' END AS justificante
             FROM declaraciones WHERE empresa_id = ?"""
    args: list = [p["empresa"]]
    if p.get("ejercicio"):
        sql += " AND ejercicio = ?"
        args.append(p["ejercicio"])
    filas = [dict(f) for f in ctx.conn.execute(sql + " ORDER BY ejercicio, modelo, periodo", args)]
    return Tabla(
        (Columna("modelo", "Modelo"), Columna("periodo", "Periodo"), Columna("ejercicio", "Ejercicio", "entero"),
         Columna("fecha_presentacion", "Presentada", "fecha"), Columna("resultado", "Resultado", "importe"),
         Columna("justificante", "Justificante"), Columna("paquete", "Paquete normativo")),
        filas, "Declaraciones marcadas como presentadas")


registrar(Accion("declaraciones", "Declaraciones presentadas", "Lista de declaraciones presentadas.",
                 "consulta", "Fiscal",
                 (P_EMPRESA, Parametro("ejercicio", "entero", "Ejercicio", obligatorio=False)),
                 consultar=_declaraciones))
