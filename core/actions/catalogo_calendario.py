"""Acciones de calendario fiscal, avisos (M6) y cuadro de mando (M10)."""

from __future__ import annotations

from datetime import date

from core import accounting as cont
from core import banking as ban
from core import calendar as cal
from core import tax
from core.actions.base import ESCRITURA, Accion, Columna, Contexto, ErrorAccion, Parametro, Plan, Tabla
from core.actions.catalogo import CATALOGO, P_EJERCICIO, P_EMPRESA, _nombre_empresa
from core.calendar import perfil as perfil_mod
from core.money import formatear

registrar = CATALOGO.registrar

P_HOY = Parametro("hoy", "fecha", "Fecha de referencia (hoy si no se indica)", obligatorio=False)


def _hoy(p: dict) -> date:
    return p.get("hoy") or date.today()


def _vencimientos(ctx: Contexto, p: dict) -> Tabla:
    lista, avisos = cal.vencimientos(ctx.conn, ctx.motor, p["empresa"], p["ejercicio"], _hoy(p))
    filas = [{"vence": v.vence.isoformat() if v.vence else "", "modelo": v.modelo, "nombre": v.nombre,
              "periodo": v.periodo, "estado": v.estado.replace("sin_plazo", "sin plazo publicado"),
              "presentada": v.fecha_presentacion or "",
              "fuente": f"{v.fuente} ({v.verificacion.replace('_', ' ')})"} for v in lista]
    return Tabla(
        (Columna("vence", "Vence", "fecha"), Columna("modelo", "Modelo"), Columna("nombre", "Declaración"),
         Columna("periodo", "Periodo"), Columna("estado", "Estado"), Columna("presentada", "Presentada el", "fecha"),
         Columna("fuente", "Fuente del plazo")),
        filas, f"Calendario fiscal {p['ejercicio']} de {_nombre_empresa(ctx, p['empresa'])}: modelos que aplican según "
               "el perfil fiscal × plazos oficiales del paquete normativo", tuple(avisos))


registrar(Accion("calendario_fiscal", "Calendario fiscal", "Vencimientos del ejercicio y su estado.",
                 "consulta", "Fiscal", (P_EMPRESA, P_EJERCICIO, P_HOY), consultar=_vencimientos))


def _avisos(ctx: Contexto, p: dict) -> Tabla:
    hoy = _hoy(p)
    lista = cal.avisos(ctx.conn, ctx.motor, p["empresa"], hoy)
    filas = []
    for v, faltan in lista:
        if v.vence is None:
            cuando = "plazo oficial aún no publicado (el periodo ya ha terminado)"
        else:
            dias = (v.vence - hoy).days
            cuando = f"vence en {dias} días" if dias > 0 else ("vence HOY" if dias == 0 else f"VENCIDA hace {-dias} días")
        filas.append({"vence": v.vence.isoformat() if v.vence else "", "modelo": v.modelo,
                      "periodo": f"{v.periodo}/{v.ejercicio}",
                      "cuando": cuando, "faltan": "; ".join(faltan) or "—"})
    return Tabla(
        (Columna("vence", "Vence", "fecha"), Columna("modelo", "Modelo"), Columna("periodo", "Periodo"),
         Columna("cuando", "Plazo"), Columna("faltan", "Faltan datos")),
        filas, f"Declaraciones sin presentar que vencen en los próximos {cal.antelacion(ctx.conn, p['empresa'])} días "
               "o ya vencidas. Se repiten hasta marcarlas como presentadas")


registrar(Accion("avisos", "Avisos de declaraciones", "Declaraciones próximas o vencidas sin presentar.",
                 "consulta", "Fiscal", (P_EMPRESA, P_HOY), consultar=_avisos))


def _v_configurar_avisos(ctx: Contexto, p: dict) -> Plan:
    cont.empresa(ctx.conn, p["empresa"])
    if not 1 <= p["dias"] <= 90:
        raise ErrorAccion("La antelación debe estar entre 1 y 90 días")
    return Plan([f"Avisar de las declaraciones {p['dias']} días antes del vencimiento "
                 f"(antes: {cal.antelacion(ctx.conn, p['empresa'])})"], None, p["empresa"])


registrar(Accion(
    "configurar_avisos", "Configurar avisos", "Días de antelación con que se avisa de cada declaración.",
    "modificacion", "Herramientas", (P_EMPRESA, Parametro("dias", "entero", "Días de antelación")),
    roles=ESCRITURA, validar=_v_configurar_avisos,
    aplicar=lambda ctx, p, plan: ctx.conn.execute(
        """INSERT INTO config_contable (empresa_id, clave, subcuenta) VALUES (?, 'avisos_dias_antelacion', ?)
           ON CONFLICT (empresa_id, clave) DO UPDATE SET subcuenta = excluded.subcuenta""",
        (p["empresa"], str(p["dias"])))))


# ================================================================ Cuadro de mando
def _trimestre(d: date) -> str:
    return f"{(d.month - 1) // 3 + 1}T"


def _cuadro(ctx: Contexto, p: dict) -> Tabla:
    hoy = _hoy(p)
    e = p["empresa"]
    conn = ctx.conn
    filas: list[dict] = []

    def fila(seccion, indicador, valor, detalle):
        filas.append({"seccion": seccion, "indicador": indicador, "valor": valor, "detalle": detalle})

    # Declaraciones
    lista = cal.avisos(conn, ctx.motor, e, hoy)
    if lista:
        for v, faltan in lista:
            fila("Próximas declaraciones", f"Modelo {v.modelo} {v.periodo}/{v.ejercicio}",
                 (f"vence {v.vence.isoformat()}" + (" (VENCIDA)" if v.vence < hoy else "")) if v.vence
                 else "plazo aún no publicado",
                 ("Faltan: " + "; ".join(faltan)) if faltan else "calendario_fiscal")
    else:
        fila("Próximas declaraciones", "Pendientes en plazo de aviso", "ninguna", "calendario_fiscal")
    # Tesorería
    total = 0
    for c in conn.execute("SELECT * FROM cuentas_bancarias WHERE empresa_id = ? ORDER BY id", (e,)):
        saldo = ban.saldo_subcuenta(conn, e, c["subcuenta"], hoy)
        total += saldo
        fila("Tesorería", f"Saldo {c['nombre']}", formatear(saldo), f"libro_mayor cuenta={c['subcuenta']}")
    fila("Tesorería", "Saldo total en bancos", formatear(total), "cuentas_bancarias")
    sin = conn.execute("""SELECT COUNT(*) FROM movimientos_bancarios m JOIN cuentas_bancarias c
                          ON c.id = m.cuenta_bancaria_id WHERE c.empresa_id = ? AND m.estado = 'pendiente'""", (e,)).fetchone()[0]
    fila("Tesorería", "Movimientos sin conciliar", str(sin), "movimientos_bancarios estado=pendiente")
    # Ingresos y gastos del ejercicio
    if conn.execute("SELECT 1 FROM ejercicios WHERE empresa_id = ? AND anio = ?", (e, hoy.year)).fetchone():
        grupos = {f["codigo"]: f for f in cont.sumas_y_saldos(conn, e, hoy.year, hoy, "grupo")}
        ingresos = (grupos["7"]["haber"] - grupos["7"]["debe"]) if "7" in grupos else 0
        gastos = (grupos["6"]["debe"] - grupos["6"]["haber"]) if "6" in grupos else 0
        fila("Resultados", f"Ingresos {hoy.year} hasta {hoy.isoformat()}", formatear(ingresos), "sumas_y_saldos nivel=grupo (grupo 7)")
        fila("Resultados", f"Gastos {hoy.year} hasta {hoy.isoformat()}", formatear(gastos), "sumas_y_saldos nivel=grupo (grupo 6)")
        fila("Resultados", "Resultado provisional", formatear(ingresos - gastos), "ingresos − gastos")
    # IVA y retenciones del trimestre
    perfil = perfil_mod.perfil(conn, e, hoy.year)
    periodicos = ("iva_periodico", "retenciones_trabajo_actividades", "retenciones_arrendamientos")
    try:
        aplicables = ctx.motor.modelos_aplicables(perfil) if perfil else []
        categorias = {m.codigo: m.categoria for m in ctx.motor.paquete(perfil["territorio"], hoy.year).modelos} if perfil else {}
    except LookupError:
        aplicables, categorias = [], {}
    for m in aplicables:
        if categorias.get(m.codigo) not in periodicos:
            continue
        periodo = f"{hoy.month:02d}" if m.periodicidad == "mensual" else _trimestre(hoy)
        try:
            b = tax.preparar_borrador(conn, ctx.motor, e, m.codigo, hoy.year, periodo)
            fila("IVA y retenciones del periodo", f"Modelo {m.codigo} {periodo} (borrador, por verificar)",
                 formatear(b.resultado), f"borrador_modelo modelo={m.codigo} periodo={periodo}")
        except Exception as exc:  # noqa: BLE001 - el cuadro de mando nunca debe fallar entero
            fila("IVA y retenciones del periodo", f"Modelo {m.codigo}", "no disponible", str(exc))
    # Facturas
    for estado, texto in (("revisar", "Facturas por revisar"), ("lista", "Facturas sin contabilizar")):
        n = conn.execute("SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = ?", (e, estado)).fetchone()[0]
        fila("Facturas", texto, str(n), f"listar_facturas estado={estado}")
    # Cobros y pagos
    pend = ban.pendientes_cobro_pago(conn, e)
    for tipo, texto in (("emitida", "Cobros pendientes"), ("recibida", "Pagos pendientes")):
        de_tipo = [f for f in pend if f["tipo"] == tipo]
        vencidos = [f for f in de_tipo if f["vencimiento"] < hoy.isoformat()]
        fila("Cobros y pagos", texto, f"{formatear(sum(f['total'] for f in de_tipo))} ({len(de_tipo)} facturas)", "tesoreria")
        fila("Cobros y pagos", f"{texto} vencidos", f"{formatear(sum(f['total'] for f in vencidos))} ({len(vencidos)} facturas)", "tesoreria")
    return Tabla(
        (Columna("seccion", "Sección"), Columna("indicador", "Indicador"), Columna("valor", "Valor"),
         Columna("detalle", "Detalle / de dónde sale")),
        filas, f"Cuadro de mando de {_nombre_empresa(ctx, e)} a {hoy.isoformat()}; cada cifra indica la consulta que la detalla")


registrar(Accion("cuadro_de_mando", "Cuadro de mando", "Pantalla de inicio: declaraciones, tesorería, resultados y pendientes.",
                 "consulta", "Inicio", (P_EMPRESA, P_HOY), consultar=_cuadro))


# ================================================================ Ingresos y gastos
_GRUPOS = {"ingresos": ("7", -1, "cuentas del grupo 7 (haber − debe)"),
           "gastos": ("6", 1, "cuentas del grupo 6 (debe − haber)")}


def _ingresos_gastos(ctx: Contexto, p: dict) -> Tabla:
    desde, hasta, tipo = p["desde"], p["hasta"], p["tipo"]
    if hasta < desde:
        raise ErrorAccion("La fecha final es anterior a la inicial")
    tipos = ("ingresos", "gastos") if tipo == "resultado" else (tipo,)
    por_mes: dict[str, dict[str, int]] = {}
    for t in tipos:
        grupo, signo, _ = _GRUPOS[t]
        for f in ctx.conn.execute(
                """SELECT substr(fecha, 1, 7) AS mes, SUM(debe - haber) AS neto FROM v_apuntes
                   WHERE empresa_id = ? AND subcuenta LIKE ? || '%' AND fecha BETWEEN ? AND ?
                   GROUP BY mes""", (p["empresa"], grupo, desde.isoformat(), hasta.isoformat())):
            por_mes.setdefault(f["mes"], {})[t] = signo * f["neto"]
    filas = []
    mes = date(desde.year, desde.month, 1)
    totales = {t: 0 for t in tipos}
    while mes <= hasta:
        clave = mes.strftime("%Y-%m")
        fila = {"mes": clave}
        for t in tipos:
            fila[t] = por_mes.get(clave, {}).get(t, 0)
            totales[t] += fila[t]
        if tipo == "resultado":
            fila["resultado"] = fila["ingresos"] - fila["gastos"]
        filas.append(fila)
        mes = date(mes.year + (mes.month == 12), mes.month % 12 + 1, 1)
    total = {"mes": "TOTAL", **totales}
    if tipo == "resultado":
        total["resultado"] = totales["ingresos"] - totales["gastos"]
    filas.append(total)
    cols = [Columna("mes", "Mes")] + [Columna(t, t.capitalize(), "importe") for t in tipos]
    if tipo == "resultado":
        cols.append(Columna("resultado", "Resultado", "importe"))
    formula = " y ".join(_GRUPOS[t][2] for t in tipos)
    return Tabla(tuple(cols), filas,
                 f"{tipo.capitalize()}: {formula}, del {desde.isoformat()} al {hasta.isoformat()}, por mes, "
                 "según el libro diario")


registrar(Accion(
    "ingresos_gastos", "Ingresos y gastos", "Ingresos, gastos o resultado de un periodo, mes a mes.",
    "consulta", "Informes",
    (P_EMPRESA, Parametro("tipo", "opcion", "Qué calcular", opciones=("ingresos", "gastos", "resultado")),
     Parametro("desde", "fecha", "Fecha inicial"), Parametro("hasta", "fecha", "Fecha final")),
    consultar=_ingresos_gastos))
