"""Agente generador de facturas sintéticas (SPEC §13). Independiente del código de producción.

Genera facturas correctas y otras con errores a propósito, junto con el asiento
que un contable haría para cada correcta (calculado aquí, con criterios propios).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from tests.agents.generador_empresas import cif_aleatorio

TIPOS_IVA = (4, 10, 21)  # tipos vigentes según el criterio del agente
GASTOS = [("6000001", "Compras mercaderías"), ("6230001", "Asesoría"), ("6280001", "Electricidad"),
          ("6210001", "Alquiler local")]
INGRESOS = [("7000001", "Ventas mercaderías"), ("7050001", "Prestación servicios")]
IVA_SOPORTADO, IVA_REPERCUTIDO, RET_PRACTICADAS, RET_SOPORTADAS = "4720000", "4770000", "4751000", "4730000"


def cuota(base: int, tipo_pct: int) -> int:
    return int((Decimal(base) * Decimal(tipo_pct) / Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def texto(centimos: int) -> str:
    signo = "-" if centimos < 0 else ""
    return f"{signo}{abs(centimos) // 100},{abs(centimos) % 100:02d}"


@dataclass
class FacturaSintetica:
    parametros: dict                 # tal cual se enviarían a la acción registrar_factura
    esperado: str                    # "contabilizar" o "revisar"
    motivo: str = ""
    asiento: list[tuple[str, int, int]] = field(default_factory=list)  # (cuenta o "TERCERO", debe, haber)
    clave_tercero: str = ""


def _asiento(movs: dict[str, int]) -> list[tuple[str, int, int]]:
    return sorted((c, v if v > 0 else 0, -v if v < 0 else 0) for c, v in movs.items() if v)


def generar(semilla: int, n: int, anio: int = 2026) -> list[FacturaSintetica]:
    rnd = random.Random(semilla)
    proveedores = [(cif_aleatorio(rnd), f"Proveedor {i} SL", rnd.choice(GASTOS)[0]) for i in range(5)]
    clientes = [(cif_aleatorio(rnd), f"Cliente {i} SA", rnd.choice(INGRESOS)[0]) for i in range(4)]
    facturas = []
    num_emitida = 0
    previas: dict[bool, list] = {}
    for k in range(n):
        emitida = rnd.random() < 0.3
        fecha = date(anio, 1, 1) + timedelta(days=rnd.randint(0, 364))
        nif, nombre, contrapartida = rnd.choice(clientes if emitida else proveedores)
        lineas, movs = [], {}
        base_total = cuota_total = 0
        # Adversario: a veces se repiten exactamente los importes de una factura anterior.
        repetir = previas.get(emitida) if rnd.random() < 0.15 else None
        esquema = repetir or [(t, rnd.randint(100, 500_000)) for t in rnd.sample(TIPOS_IVA, rnd.randint(1, 2))]
        previas[emitida] = esquema
        for tipo, base in esquema:
            c = cuota(base, tipo)
            lineas.append({"clave": "sujeta", "base": texto(base), "tipo_iva": str(tipo), "cuota": texto(c)})
            base_total += base
            cuota_total += c
        retenciones, ret = [], 0
        if not emitida and not repetir and rnd.random() < 0.25:
            tipo_ret = rnd.choice((7, 15, 19))
            ret = cuota(base_total, tipo_ret)
            clave = "arrendamiento" if tipo_ret == 19 else "actividades_economicas"
            retenciones.append({"clave": clave, "base": texto(base_total), "tipo": str(tipo_ret), "cuota": texto(ret)})
        total = base_total + cuota_total - ret
        if emitida:
            num_emitida += 1
            movs = {"TERCERO": total, IVA_REPERCUTIDO: -cuota_total, contrapartida: -base_total}
            params = {"tipo": "emitida", "serie": "A", "numero": str(num_emitida)}
        else:
            movs = {contrapartida: base_total, IVA_SOPORTADO: cuota_total, RET_PRACTICADAS: -ret, "TERCERO": -total}
            params = {"tipo": "recibida", "numero": f"F{k + 1}"}
        params.update({"nif": nif, "nombre": nombre, "fecha": fecha.isoformat(), "total": texto(total),
                       "lineas_iva": lineas, "retenciones": retenciones, "contrapartida": contrapartida})
        f = FacturaSintetica(params, "contabilizar", "", _asiento(movs), f"{params['tipo']}:{nif}")

        error = rnd.random()
        if error < 0.04:
            params["total"] = texto(total + 1)
            f.esperado, f.motivo = "revisar", "total con 1 céntimo de más"
        elif error < 0.07:
            lineas[0]["cuota"] = texto(int(lineas[0]["cuota"].replace(",", "")) + 2)
            params["total"] = texto(total + 2)
            f.esperado, f.motivo = "revisar", "cuota que no corresponde al tipo"
        elif error < 0.09:
            base = int(lineas[0]["base"].replace(",", ""))
            lineas[0].update(tipo_iva="7", cuota=texto(cuota(base, 7)))
            f.esperado, f.motivo = "revisar", "tipo de IVA inexistente"
        elif error < 0.11:
            malo = cif_aleatorio(rnd)
            malo = malo[:-1] + str((int(malo[-1]) + 1) % 10)
            params.update(nif=malo, nombre=f"Desconocido {k}")
            f.esperado, f.motivo, f.clave_tercero = "revisar", "NIF no válido", ""
        elif error < 0.13:
            params.update(nif=cif_aleatorio(rnd), nombre=f"Nuevo {k} SL", contrapartida=None)
            f.esperado, f.motivo, f.clave_tercero = "revisar", "sin cuenta de gasto/ingreso", ""
        if f.esperado == "revisar":
            f.asiento = []
        facturas.append(f)
    return facturas
