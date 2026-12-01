"""Modelos fiscales: borradores casilla a casilla, validaciones cruzadas y presentación (M5, SPEC §6.5–6.6).

La definición de cada modelo vive en el paquete normativo; aquí se reúnen los
datos (libros registro y retenciones), se evalúa el borrador con el motor de
``rules.common.borradores`` y se comprueba contra la contabilidad.
"""

from __future__ import annotations

import calendar
import json
from dataclasses import dataclass
from datetime import date

from core import accounting as cont
from core import invoices as fac
from core.calendar import perfil as perfil_mod
from core.errores import ErrorUsuario
from core.money import formatear
from rules.common import borradores

CONFIG_LIQUIDACION = {
    "hp_acreedora_iva": ("4750000", "Hacienda Pública, acreedora por IVA"),
    "hp_deudora_iva": ("4700000", "Hacienda Pública, deudora por IVA"),
}


class ErrorModelo(ErrorUsuario, ValueError):
    pass


def periodo_fechas(ejercicio: int, periodo: str) -> tuple[date, date]:
    """«1T»…«4T» trimestres, «01»…«12» meses, «anual»."""
    p = (periodo or "").strip().upper()
    if p in ("1T", "2T", "3T", "4T"):
        t = int(p[0])
        inicio = date(ejercicio, 3 * t - 2, 1)
        fin_mes = 3 * t
        return inicio, date(ejercicio, fin_mes, calendar.monthrange(ejercicio, fin_mes)[1])
    if p.isdigit() and 1 <= int(p) <= 12 and len(p) == 2:
        m = int(p)
        return date(ejercicio, m, 1), date(ejercicio, m, calendar.monthrange(ejercicio, m)[1])
    if p == "ANUAL":
        return date(ejercicio, 1, 1), date(ejercicio, 12, 31)
    raise ErrorModelo(f"Periodo no válido: {periodo!r}. Usa 1T…4T, 01…12 o anual")


@dataclass(frozen=True)
class Borrador:
    empresa_id: int
    modelo: str
    nombre: str
    ejercicio: int
    periodo: str
    desde: date
    hasta: date
    lineas: tuple[borradores.LineaBorrador, ...]
    avisos: tuple[str, ...]
    paquete: str
    contabilizacion: str | None
    facturas_sin_contabilizar: int

    @property
    def resultado(self) -> int:
        for l in self.lineas:
            if l.id == "resultado":
                return int(l.valor or 0)
        raise ErrorModelo("El borrador no define la línea «resultado»")

    def valor(self, ident: str) -> int:
        for l in self.lineas:
            if l.id == ident:
                return int(l.valor or 0)
        return 0


def _datos(conn, empresa_id: int, desde: date, hasta: date) -> dict[str, list[dict]]:
    iva = []
    for f in conn.execute(
        """SELECT l.*, f.tipo AS libro, f.rectificativa, f.contrapartida, f.tercero_id, t.pais, t.nif, t.nombre
           FROM lineas_iva l JOIN facturas f ON f.id = l.factura_id JOIN terceros t ON t.id = f.tercero_id
           WHERE f.empresa_id = ? AND f.estado IN ('lista', 'contabilizada')
             AND f.fecha_expedicion BETWEEN ? AND ?""", (empresa_id, desde.isoformat(), hasta.isoformat())):
        iva.append({"libro": f["libro"], "clave": f["clave"], "tipo_iva": f["tipo_iva"], "deducible": bool(f["deducible"]),
                    "inversion": (f["contrapartida"] or "").startswith("2"), "rectificativa": bool(f["rectificativa"]),
                    "base": f["base"], "cuota": f["cuota"], "factura_id": f["factura_id"], "tercero_id": f["tercero_id"],
                    "naturaleza": f["naturaleza"], "pais": f["pais"], "nif": f["nif"], "nombre": f["nombre"]})
    retenciones = [dict(f) for f in conn.execute(
        """SELECT r.clave, r.base, r.cuota, r.factura_id, f.tercero_id
           FROM retenciones r JOIN facturas f ON f.id = r.factura_id
           WHERE f.empresa_id = ? AND f.tipo = 'recibida' AND f.estado IN ('lista', 'contabilizada')
             AND f.fecha_expedicion BETWEEN ? AND ?""", (empresa_id, desde.isoformat(), hasta.isoformat()))]
    return {"iva": iva, "retenciones": retenciones}


def _movimiento_cuenta(conn, empresa_id: int, subcuenta: str, desde: date, hasta: date) -> int:
    """Haber − debe de una subcuenta en el periodo, sin los asientos de liquidación de declaraciones."""
    fila = conn.execute(
        """SELECT COALESCE(SUM(haber - debe), 0) FROM v_apuntes v
           WHERE v.empresa_id = ? AND v.subcuenta = ? AND v.fecha BETWEEN ? AND ?
             AND v.asiento_id NOT IN (SELECT asiento_id FROM declaraciones WHERE asiento_id IS NOT NULL
                                      UNION SELECT asiento_pago_id FROM declaraciones WHERE asiento_pago_id IS NOT NULL)""",
        (empresa_id, subcuenta, desde.isoformat(), hasta.isoformat())).fetchone()
    return int(fila[0])


def _contabilizado(conn, empresa_id: int, desde: date, hasta: date) -> dict[str, int]:
    """Cuotas de las facturas YA contabilizadas del periodo, para comparar con las cuentas."""
    fila = conn.execute(
        """SELECT
             COALESCE(SUM(CASE WHEN (f.tipo = 'emitida' AND l.clave = 'sujeta')
                                 OR (f.tipo = 'recibida' AND l.clave IN ('isp', 'intracomunitaria')) THEN l.cuota END), 0),
             COALESCE(SUM(CASE WHEN f.tipo = 'recibida' AND l.deducible = 1
                                    AND l.clave IN ('sujeta', 'isp', 'intracomunitaria') THEN l.cuota END), 0)
           FROM lineas_iva l JOIN facturas f ON f.id = l.factura_id
           WHERE f.empresa_id = ? AND f.estado = 'contabilizada' AND f.fecha_expedicion BETWEEN ? AND ?""",
        (empresa_id, desde.isoformat(), hasta.isoformat())).fetchone()
    ret = conn.execute(
        """SELECT COALESCE(SUM(r.cuota), 0) FROM retenciones r JOIN facturas f ON f.id = r.factura_id
           WHERE f.empresa_id = ? AND f.tipo = 'recibida' AND f.estado = 'contabilizada'
             AND f.fecha_expedicion BETWEEN ? AND ?""", (empresa_id, desde.isoformat(), hasta.isoformat())).fetchone()
    return {"repercutido": int(fila[0]), "soportado": int(fila[1]), "retenciones": int(ret[0])}


def preparar_borrador(conn, motor, empresa_id: int, modelo: str, ejercicio: int, periodo: str) -> Borrador:
    emp = cont.empresa(conn, empresa_id)
    desde, hasta = periodo_fechas(ejercicio, periodo)
    paquete = motor.paquete(emp["territorio"], ejercicio)
    definicion = next((m for m in paquete.modelos if m.codigo == modelo), None)
    if definicion is None:
        raise ErrorModelo(f"El modelo {modelo} no está en el paquete normativo {emp['territorio']}/{ejercicio}")
    if not definicion.borrador:
        raise ErrorModelo(f"El borrador del modelo {modelo} aún no está disponible")
    avisos: list[str] = []
    perfil = perfil_mod.perfil(conn, empresa_id, ejercicio)

    # Declaraciones anuales que liquidan el último periodo (p. ej. el 390 de Gipuzkoa en 2026).
    liquida = definicion.borrador.get("liquida_periodo")
    if liquida and periodo_normalizado(periodo) == "anual":
        codigo = _resolver(liquida, perfil)
        if codigo is None:
            codigo = next(p["valor"] for p in reversed(liquida) if "si" not in p)
            avisos.append(f"Sin perfil fiscal se supone que el último periodo es {codigo}; complétalo para confirmarlo")
        desde, hasta = periodo_fechas(ejercicio, codigo)
        avisos.append(f"Este modelo liquida el último periodo del año ({codigo}): el borrador calcula esa liquidación. "
                      "El resumen anual de todo el año aún no está disponible")
    else:
        # ¿Se pide un periodo que no corresponde a este modelo?
        posibles = {p["valor"] for p in definicion.periodicidad}
        tipo = _periodicidad_de(periodo)
        if posibles and tipo not in posibles:
            avisos.append(f"El modelo {modelo} se presenta con periodicidad {' o '.join(sorted(posibles))}, "
                          f"no {tipo}")
        for otro in paquete.modelos:
            if otro.borrador and any(p.get("valor") == periodo_normalizado(periodo)
                                     for p in otro.borrador.get("liquida_periodo", [])) and otro.codigo != modelo:
                avisos.append(f"El periodo {periodo_normalizado(periodo)} no se declara con el modelo {modelo}: "
                              f"se liquida en el modelo {otro.codigo}")
    lineas, no_disponibles = borradores.calcular(definicion.borrador, _datos(conn, empresa_id, desde, hasta))
    avisos += _aviso_periodicidad_por_importe(conn, empresa_id, definicion, perfil, hasta)

    if perfil is None:
        avisos.append(f"No hay perfil fiscal {ejercicio}: no se puede comprobar si el modelo {modelo} te corresponde")
    elif modelo not in {m.codigo for m in motor.modelos_aplicables(perfil)}:
        avisos.append(f"Según tu perfil fiscal, el modelo {modelo} no te corresponde")
    if definicion.fuente.verificacion != "verificado" or definicion.borrador["fuente"]["verificacion"] != "verificado":
        avisos.append("Definición del modelo POR VERIFICAR contra la Hacienda Foral: "
                      "contrasta el borrador antes de presentarlo")
    if any(l.casilla is None for l in lineas):
        avisos.append("Los números de casilla oficiales están pendientes: guíate por la descripción de cada línea")
    for d in no_disponibles:
        avisos.append(f"Dato no disponible todavía (se toma 0): {d}")
    rango = (empresa_id, desde.isoformat(), hasta.isoformat())
    revisar = conn.execute("SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = 'revisar' "
                           "AND fecha_expedicion BETWEEN ? AND ?", rango).fetchone()[0]
    if revisar:
        avisos.append(f"Faltan datos: {revisar} facturas del periodo están pendientes de revisión y NO se incluyen")
    sin_cont = conn.execute("SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = 'lista' "
                            "AND fecha_expedicion BETWEEN ? AND ?", rango).fetchone()[0]
    if sin_cont:
        avisos.append(f"Faltan datos: {sin_cont} facturas del periodo se incluyen pero aún no están contabilizadas")
    banco = conn.execute(
        """SELECT COUNT(*) FROM movimientos_bancarios m JOIN cuentas_bancarias c ON c.id = m.cuenta_bancaria_id
           WHERE c.empresa_id = ? AND m.estado = 'pendiente' AND m.fecha_operacion BETWEEN ? AND ?""", rango).fetchone()[0]
    if banco:
        avisos.append(f"Faltan datos: {banco} movimientos bancarios del periodo sin conciliar")

    # Validaciones cruzadas: libros (facturas contabilizadas) frente a contabilidad.
    hecho = _contabilizado(conn, empresa_id, desde, hasta)
    comprobaciones = []
    if definicion.borrador.get("contabilizacion") == "iva":
        comprobaciones = [("iva_repercutido", hecho["repercutido"], 1, "IVA repercutido"),
                          ("iva_soportado", hecho["soportado"], -1, "IVA soportado")]
    elif definicion.borrador.get("contabilizacion") == "retenciones":
        comprobaciones = [("retenciones_practicadas", hecho["retenciones"], 1, "retenciones practicadas (111 + 115)")]
    for clave, esperado, signo, nombre in comprobaciones:
        subcuenta = fac.config(conn, empresa_id, clave)
        real = signo * _movimiento_cuenta(conn, empresa_id, subcuenta, desde, hasta)
        if real != esperado:
            avisos.append(f"Validación cruzada: la contabilidad ({subcuenta}) muestra {formatear(real)} de {nombre} "
                          f"y los libros {formatear(esperado)}: hay asientos manuales o descuadres que revisar")

    return Borrador(empresa_id, modelo, definicion.nombre, ejercicio, periodo_normalizado(periodo), desde, hasta,
                    tuple(lineas), tuple(avisos), f"{paquete.territorio}/{paquete.ejercicio} v{paquete.version}",
                    definicion.borrador.get("contabilizacion"), sin_cont)


def _aviso_periodicidad_por_importe(conn, empresa_id: int, definicion, perfil: dict | None, hasta: date) -> list[str]:
    """P. ej. modelo 349: mensual si en el trimestre o en los N anteriores se supera un importe."""
    regla = (definicion.borrador or {}).get("periodicidad_por_importe")
    if not regla:
        return []
    t = (hasta.month - 1) // 3
    trimestres = []
    anio, tri = hasta.year, t
    for _ in range(regla["trimestres_anteriores"] + 1):
        trimestres.append((anio, tri))
        anio, tri = (anio, tri - 1) if tri > 0 else (anio - 1, 3)
    superados = []
    for anio, tri in trimestres:
        desde_t = date(anio, 3 * tri + 1, 1)
        hasta_t = periodo_fechas(anio, f"{tri + 1}T")[1]
        importe = conn.execute(
            """SELECT COALESCE(SUM(l.base), 0) FROM lineas_iva l JOIN facturas f ON f.id = l.factura_id
               WHERE f.empresa_id = ? AND f.tipo = ? AND l.clave = 'intracomunitaria'
                 AND f.estado IN ('lista', 'contabilizada') AND f.fecha_expedicion BETWEEN ? AND ?""",
            (empresa_id, regla["libro"], desde_t.isoformat(), hasta_t.isoformat())).fetchone()[0]
        if importe > regla["umbral"]:
            superados.append(f"{tri + 1}T/{anio} ({formatear(importe)} €)")
    mensual = bool(perfil and perfil.get(regla["campo_perfil"]))
    if superados and not mensual:
        return [f"Las {regla.get('texto', 'operaciones')} superan {formatear(regla['umbral'])} € en "
                f"{', '.join(superados)}: corresponde declarar este modelo MENSUALMENTE. Márcalo en el perfil fiscal"]
    if mensual and not superados:
        return [f"El perfil indica declaración mensual, pero no consta que se hayan superado {formatear(regla['umbral'])} € "
                f"en el trimestre ni en los {regla['trimestres_anteriores']} anteriores: revisa el perfil fiscal"]
    return []


def _periodicidad_de(periodo: str) -> str:
    p = periodo_normalizado(periodo)
    return "anual" if p == "anual" else ("trimestral" if p.endswith("T") else "mensual")


def _resolver(opciones: list[dict], perfil: dict | None) -> str | None:
    """Primera opción cuya condición cumple el perfil (las condicionales necesitan perfil)."""
    from rules.common import condiciones

    for o in opciones:
        if "si" not in o:
            return o["valor"]
        if perfil is None:
            return None
        if condiciones.evaluar(o["si"], perfil):
            return o["valor"]
    return None


def periodo_normalizado(periodo: str) -> str:
    p = periodo.strip().upper()
    return "anual" if p == "ANUAL" else p


# ---------------------------------------------------------------- Presentación
@dataclass(frozen=True)
class Presentacion:
    borrador: Borrador
    fecha: date
    justificante: str | None
    asiento: cont.AsientoValidado | None
    asiento_pago: cont.AsientoValidado | None


def _sin_borrador(conn, motor, empresa_id: int, modelo: str, ejercicio: int, periodo: str,
                  resultado: int | None) -> Borrador:
    """Modelo sin borrador automático todavía: se registra solo su presentación."""
    emp = cont.empresa(conn, empresa_id)
    desde, hasta = periodo_fechas(ejercicio, periodo)
    paquete = motor.paquete(emp["territorio"], ejercicio)
    definicion = next((m for m in paquete.modelos if m.codigo == modelo), None)
    if definicion is None:
        raise ErrorModelo(f"El modelo {modelo} no está en el paquete normativo {emp['territorio']}/{ejercicio}")
    linea = borradores.LineaBorrador("resultado", "Resultado indicado por el usuario", None, resultado or 0,
                                     "importe", "indicado por el usuario (sin borrador automático)")
    return Borrador(empresa_id, modelo, definicion.nombre, ejercicio, periodo_normalizado(periodo), desde, hasta,
                    (linea,), ("Este modelo aún no tiene borrador automático: no se contabiliza nada",),
                    f"{paquete.territorio}/{paquete.ejercicio} v{paquete.version}", None, 0)


def preparar_presentacion(conn, motor, empresa_id: int, modelo: str, ejercicio: int, periodo: str, fecha: date,
                          justificante: str | None, contabilizar: bool, subcuenta_banco: str | None,
                          resultado: int | None = None) -> Presentacion:
    try:
        b = preparar_borrador(conn, motor, empresa_id, modelo, ejercicio, periodo)
        if resultado is not None and resultado != b.resultado:
            raise ErrorModelo(f"El resultado indicado ({formatear(resultado)}) no coincide con el borrador "
                              f"({formatear(b.resultado)}): revisa los datos antes de marcarla como presentada")
    except ErrorModelo as exc:
        if "aún no está disponible" not in str(exc):
            raise
        b = _sin_borrador(conn, motor, empresa_id, modelo, ejercicio, periodo, resultado)
        contabilizar = False
    if conn.execute("SELECT 1 FROM declaraciones WHERE empresa_id = ? AND modelo = ? AND ejercicio = ? AND periodo = ?",
                    (empresa_id, modelo, ejercicio, b.periodo)).fetchone():
        raise ErrorModelo(f"El modelo {modelo} {b.periodo}/{ejercicio} ya está marcado como presentado")
    if fecha < b.desde:
        raise ErrorModelo("La fecha de presentación es anterior al periodo declarado")
    asiento = asiento_pago = None
    if contabilizar:
        if b.facturas_sin_contabilizar:
            raise ErrorModelo("Contabiliza antes las facturas del periodo (o marca la declaración sin contabilizar)")
        asiento, cuenta_resultado = _asiento_liquidacion(conn, empresa_id, b)
        if subcuenta_banco and b.resultado > 0:
            asiento_pago = cont.validar_asiento(
                conn, empresa_id, fecha, f"Pago modelo {modelo} {b.periodo}/{ejercicio}",
                [cont.Linea(cuenta_resultado, debe=b.resultado, nombre_subcuenta=_nombre(cuenta_resultado)),
                 cont.Linea(subcuenta_banco, haber=b.resultado)],
                "normal", f"Modelo {modelo}", permitir_subcuentas_nuevas=True,
                subcuentas_previstas={c for c, _ in asiento.subcuentas_nuevas} if asiento else set())
    return Presentacion(b, fecha, justificante, asiento, asiento_pago)


def _nombre(codigo: str) -> str | None:
    for clave, (c, nombre) in {**CONFIG_LIQUIDACION, **fac.CONFIG_POR_DEFECTO}.items():
        if c == codigo:
            return nombre
    return None


def _asiento_liquidacion(conn, empresa_id: int, b: Borrador):
    lineas = []
    if b.contabilizacion == "iva":
        repercutido = fac.config(conn, empresa_id, "iva_repercutido")
        soportado = fac.config(conn, empresa_id, "iva_soportado")
        devengado, deducir = b.valor("total_devengado"), b.valor("total_deducir")
        if devengado:
            lineas.append(cont.Linea(repercutido, debe=devengado) if devengado > 0 else cont.Linea(repercutido, haber=-devengado))
        if deducir:
            lineas.append(cont.Linea(soportado, haber=deducir) if deducir > 0 else cont.Linea(soportado, debe=-deducir))
        if b.resultado > 0:
            cuenta = CONFIG_LIQUIDACION["hp_acreedora_iva"][0]
            lineas.append(cont.Linea(cuenta, haber=b.resultado, nombre_subcuenta=_nombre(cuenta)))
        elif b.resultado < 0:
            cuenta = CONFIG_LIQUIDACION["hp_deudora_iva"][0]
            lineas.append(cont.Linea(cuenta, debe=-b.resultado, nombre_subcuenta=_nombre(cuenta)))
        else:
            cuenta = CONFIG_LIQUIDACION["hp_acreedora_iva"][0]
        if len(lineas) < 2:
            return None, cuenta
        asiento = cont.validar_asiento(conn, empresa_id, b.hasta, f"Liquidación IVA modelo {b.modelo} {b.periodo}/{b.ejercicio}",
                                       lineas, "normal", f"Modelo {b.modelo}", permitir_subcuentas_nuevas=True)
        return asiento, cuenta
    # Retenciones: el pago se registra contra la cuenta de retenciones practicadas.
    return None, fac.config(conn, empresa_id, "retenciones_practicadas")


def presentar(conn, empresa_id: int, p: Presentacion) -> int:
    asiento_id = pago_id = None
    if p.asiento is not None:
        asiento_id, _ = cont.registrar_asiento(conn, empresa_id, p.asiento)
    if p.asiento_pago is not None:
        pago_id, _ = cont.registrar_asiento(conn, empresa_id, p.asiento_pago)
    b = p.borrador
    lineas = [{"id": l.id, "descripcion": l.descripcion, "casilla": l.casilla, "valor": l.valor} for l in b.lineas]
    return int(conn.execute(
        """INSERT INTO declaraciones (empresa_id, modelo, ejercicio, periodo, fecha_presentacion, justificante,
           resultado, lineas, paquete, asiento_id, asiento_pago_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (empresa_id, b.modelo, b.ejercicio, b.periodo, p.fecha.isoformat(), p.justificante, b.resultado,
         json.dumps(lineas, ensure_ascii=False), b.paquete, asiento_id, pago_id)).lastrowid)
