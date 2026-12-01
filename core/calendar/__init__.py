"""Calendario fiscal y avisos (M6, SPEC §6).

Vencimientos = modelos que aplican según el perfil fiscal × plazos oficiales del
paquete normativo del ejercicio. Una declaración deja de avisar cuando se marca
como presentada. Todo se calcula en local (P1).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from core import accounting as cont
from core.calendar import perfil as perfil_mod

# PENDIENTE (SPEC §15): frecuencia de repetición de avisos. Valor provisional configurable.
ANTELACION_AVISOS_POR_DEFECTO = 15


@dataclass(frozen=True)
class Vencimiento:
    modelo: str
    nombre: str
    ejercicio: int
    periodicidad: str
    periodo: str
    vence: date | None       # None: el periodo aplica pero la fecha oficial aún no está publicada
    estado: str              # presentada | pendiente | vencida | sin_plazo
    fecha_presentacion: str | None
    fuente: str
    verificacion: str


def antelacion(conn, empresa_id: int) -> int:
    fila = conn.execute("SELECT subcuenta FROM config_contable WHERE empresa_id = ? AND clave = 'avisos_dias_antelacion'",
                        (empresa_id,)).fetchone()
    return int(fila[0]) if fila else ANTELACION_AVISOS_POR_DEFECTO


def vencimientos(conn, motor, empresa_id: int, ejercicio: int, hoy: date) -> tuple[list[Vencimiento], list[str]]:
    """Vencimientos de las declaraciones del ejercicio y avisos sobre lo que no se puede calcular."""
    cont.empresa(conn, empresa_id)
    perfil = perfil_mod.perfil(conn, empresa_id, ejercicio)
    if perfil is None:
        return [], [f"Falta el perfil fiscal {ejercicio}: sin él no se pueden calcular las declaraciones"]
    paquete = motor.paquete(perfil["territorio"], ejercicio)
    avisos = []
    if not paquete.plazos:
        avisos.append(f"El paquete normativo {paquete.territorio}/{ejercicio} aún no incluye plazos oficiales "
                      "verificados: no se generan vencimientos")
    presentadas = {(f["modelo"], f["periodo"]): f["fecha_presentacion"] for f in conn.execute(
        "SELECT modelo, periodo, fecha_presentacion FROM declaraciones WHERE empresa_id = ? AND ejercicio = ?",
        (empresa_id, ejercicio))}
    resultado = []
    for m in motor.modelos_aplicables(perfil):
        plazos = [p for p in paquete.plazos if p["modelo"] == m.codigo]
        if not plazos and not any(p["modelo"] == m.codigo for p in paquete.sin_plazo):
            continue
        if m.periodicidad is None:
            avisos.append(f"Modelo {m.codigo}: periodicidad pendiente de verificar; no se generan sus vencimientos")
            continue
        for p in plazos:
            if p["periodicidad"] != m.periodicidad:
                continue
            vence = date.fromisoformat(p["vence"])
            fecha = presentadas.get((m.codigo, p["periodo"]))
            estado = "presentada" if fecha else ("vencida" if hoy > vence else "pendiente")
            resultado.append(Vencimiento(m.codigo, m.nombre, ejercicio, p["periodicidad"], p["periodo"], vence,
                                         estado, fecha, p["fuente"]["referencia"], p["fuente"]["verificacion"]))
        for p in paquete.sin_plazo:
            if p["modelo"] != m.codigo or p["periodicidad"] != m.periodicidad:
                continue
            fecha = presentadas.get((m.codigo, p["periodo"]))
            resultado.append(Vencimiento(m.codigo, m.nombre, ejercicio, p["periodicidad"], p["periodo"], None,
                                         "presentada" if fecha else "sin_plazo", fecha,
                                         "plazo oficial aún no publicado: actualizar los plazos del paquete", "por_verificar"))
    resultado.sort(key=lambda v: (v.vence or date.max, v.modelo, v.periodo))
    if any(v.estado == "sin_plazo" for v in resultado):
        avisos.append("Algunas declaraciones aún no tienen plazo oficial publicado: cuando la Diputación lo publique, "
                      "hay que actualizar los plazos del paquete normativo (docs/ACTUALIZACION_ANUAL.md)")
    return resultado, avisos


def avisos(conn, motor, empresa_id: int, hoy: date) -> list[tuple[Vencimiento, list[str]]]:
    """Declaraciones sin presentar que vencen dentro de la antelación configurada (o ya vencidas).

    Para cada una se indica si faltan datos del periodo (facturas sin revisar o sin
    contabilizar, banco sin conciliar). Nunca incluye importes (P3).
    """
    dias = antelacion(conn, empresa_id)
    resultado = []
    for ejercicio in sorted({e["anio"] for e in conn.execute(
            "SELECT anio FROM ejercicios WHERE empresa_id = ?", (empresa_id,))} | {
            p[0] for p in conn.execute("SELECT ejercicio FROM perfiles_fiscales WHERE empresa_id = ?", (empresa_id,))}):
        lista, _ = vencimientos(conn, motor, empresa_id, ejercicio, hoy)
        for v in lista:
            if v.estado == "presentada":
                continue
            if v.vence is None:
                # Sin fecha oficial: se avisa en cuanto termina el periodo, para no perder la declaración.
                from core.tax import periodo_fechas

                if hoy <= periodo_fechas(v.ejercicio, v.periodo)[1]:
                    continue
            elif (v.vence - hoy).days > dias:
                continue
            resultado.append((v, faltan_datos(conn, empresa_id, v)))
    resultado.sort(key=lambda x: (x[0].vence or date.max, x[0].modelo))
    return resultado


def faltan_datos(conn, empresa_id: int, v: Vencimiento) -> list[str]:
    from core.tax import periodo_fechas

    desde, hasta = periodo_fechas(v.ejercicio, v.periodo)
    rango = (empresa_id, desde.isoformat(), hasta.isoformat())
    textos = []
    revisar = conn.execute("SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = 'revisar' "
                           "AND fecha_expedicion BETWEEN ? AND ?", rango).fetchone()[0]
    if revisar:
        textos.append(f"{revisar} facturas por revisar")
    lista = conn.execute("SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = 'lista' "
                         "AND fecha_expedicion BETWEEN ? AND ?", rango).fetchone()[0]
    if lista:
        textos.append(f"{lista} facturas sin contabilizar")
    banco = conn.execute(
        """SELECT COUNT(*) FROM movimientos_bancarios m JOIN cuentas_bancarias c ON c.id = m.cuenta_bancaria_id
           WHERE c.empresa_id = ? AND m.estado = 'pendiente' AND m.fecha_operacion BETWEEN ? AND ?""", rango).fetchone()[0]
    if banco:
        textos.append(f"{banco} movimientos bancarios sin conciliar")
    return textos
