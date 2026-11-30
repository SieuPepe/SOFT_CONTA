"""Agente generador de extractos bancarios Norma 43 (independiente del código de producción)."""

from __future__ import annotations

import random
from datetime import date, timedelta

IBAN = "ES9121000418450200051332"  # entidad 2100, oficina 0418, cuenta 0200051332


def _fecha(d: date) -> str:
    return d.strftime("%y%m%d")


def fichero_norma43(movimientos: list[tuple[date, int, str]], saldo_inicial: int = 0) -> str:
    entidad, oficina, cuenta = IBAN[4:8], IBAN[8:12], IBAN[14:24]
    fechas = [m[0] for m in movimientos] or [date(2026, 1, 1)]
    r = [f"11{entidad}{oficina}{cuenta}{_fecha(min(fechas))}{_fecha(max(fechas))}"
         f"{'2' if saldo_inicial >= 0 else '1'}{abs(saldo_inicial):014d}9783{'AGENTE':<26}   "]
    for fecha, importe, concepto in movimientos:
        r.append(f"22    {oficina}{_fecha(fecha)}{_fecha(fecha)}99000{'2' if importe > 0 else '1'}"
                 f"{abs(importe):014d}{'0' * 10}{'':<12}{'':<16}")
        r.append(f"2301{concepto[:38]:<38}{concepto[38:76]:<38}")
    debe = [-m[1] for m in movimientos if m[1] < 0]
    haber = [m[1] for m in movimientos if m[1] > 0]
    final = saldo_inicial + sum(haber) - sum(debe)
    r.append(f"33{entidad}{oficina}{cuenta}{len(debe):05d}{sum(debe):014d}{len(haber):05d}{sum(haber):014d}"
             f"{'2' if final >= 0 else '1'}{abs(final):014d}978    ")
    r.append(f"88{'9' * 18}{len(r):06d}{'':<54}")
    assert all(len(x) == 80 for x in r)
    return "\n".join(r) + "\n"


def generar(semilla: int, pagos: list[tuple[int, str, date, int, str, str]], anio: int):
    """``pagos``: (factura_id, tipo, fecha, total, nombre, numero) de facturas contabilizadas.

    Devuelve (movimientos, esperado) donde esperado[i] es la factura que paga el
    movimiento i, o None si no paga ninguna.
    """
    rnd = random.Random(semilla)
    movimientos, esperado = [], []
    for factura_id, tipo, fecha, total, nombre, numero in pagos:
        if rnd.random() < 0.4:
            continue  # sin cobrar/pagar aún
        dia = min(fecha + timedelta(days=rnd.randint(0, 60)), date(anio, 12, 31))
        concepto = rnd.choice(["TRANSFERENCIA", f"PAGO {nombre.upper()}", f"FRA {numero}", "RECIBO DOMICILIADO"])
        movimientos.append((dia, total if tipo == "emitida" else -total, concepto))
        esperado.append(factura_id)
    for _ in range(max(3, len(movimientos) // 5)):  # ruido: comisiones, cargos varios
        dia = date(anio, 1, 1) + timedelta(days=rnd.randint(0, 364))
        movimientos.append((dia, -rnd.randint(1, 9999) * 7 - 1, rnd.choice(["COMISION", "CARGO TARJETA", "VARIOS"])))
        esperado.append(None)
    orden = sorted(range(len(movimientos)), key=lambda i: movimientos[i][0])
    return [movimientos[i] for i in orden], [esperado[i] for i in orden]
