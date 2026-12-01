"""Agente generador de facturas sintéticas (SPEC §13). Independiente del código de producción.

Genera facturas correctas de muchos tipos (régimen general, inversión del sujeto
pasivo, intracomunitarias, exentas, bienes de inversión, rectificativas, con
retenciones) y otras con errores a propósito, junto con el asiento que haría un
contable para cada correcta (calculado aquí, con criterios propios).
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
INVERSION = [("2170001", "Equipos informáticos")]
INGRESOS = [("7000001", "Ventas mercaderías"), ("7050001", "Prestación servicios")]
IVA_SOPORTADO, IVA_REPERCUTIDO, RET_PRACTICADAS, RET_SOPORTADAS = "4720000", "4770000", "4751000", "4730000"

VARIANTES_RECIBIDA = [("normal", 70), ("isp", 7), ("intracomunitaria", 5), ("inversion", 7), ("rectificativa", 6),
                      ("no_deducible", 3)]
VARIANTES_EMITIDA = [("normal", 75), ("intracomunitaria", 7), ("exenta", 6), ("no_sujeta", 4), ("rectificativa", 8)]


def cuota(base: int, tipo_pct: int) -> int:
    """Redondeo mercantil al céntimo (la mitad se aleja de cero)."""
    return int((Decimal(base) * Decimal(tipo_pct) / Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def texto(centimos: int) -> str:
    signo = "-" if centimos < 0 else ""
    return f"{signo}{abs(centimos) // 100},{abs(centimos) % 100:02d}"


def centimos(t: str) -> int:
    signo = -1 if t.startswith("-") else 1
    entero, dec = t.lstrip("-").split(",")
    return signo * (int(entero) * 100 + int(dec))


@dataclass
class FacturaSintetica:
    parametros: dict                 # tal cual se enviarían a la acción registrar_factura
    esperado: str                    # "contabilizar" o "revisar"
    motivo: str = ""
    asiento: list[tuple[str, int, int]] = field(default_factory=list)  # (cuenta o "TERCERO", debe, haber)
    clave_tercero: str = ""
    variante: str = "normal"
    # Datos para el calculador independiente de declaraciones:
    lineas: list[tuple[str, int, int, int, bool]] = field(default_factory=list)  # clave, tipo %, base, cuota, deducible
    retenciones: list[tuple[str, int, int]] = field(default_factory=list)        # clave, base, cuota
    naturaleza: str | None = None    # bienes | servicios (operaciones intracomunitarias, modelo 349)

    @property
    def tipo(self) -> str:
        return self.parametros["tipo"]

    @property
    def fecha(self) -> date:
        return date.fromisoformat(self.parametros["fecha"])

    @property
    def inversion(self) -> bool:
        return (self.parametros.get("contrapartida") or "").startswith("2")

    @property
    def rectificativa(self) -> bool:
        return bool(self.parametros.get("rectificativa"))


def _asiento(movs: dict[str, int]) -> list[tuple[str, int, int]]:
    return sorted((c, v if v > 0 else 0, -v if v < 0 else 0) for c, v in movs.items() if v)


def _elegir(rnd: random.Random, opciones) -> str:
    return rnd.choices([o for o, _ in opciones], weights=[p for _, p in opciones])[0]


def generar(semilla: int, n: int, anio: int = 2026) -> list[FacturaSintetica]:
    rnd = random.Random(semilla)
    proveedores = [(cif_aleatorio(rnd), f"Proveedor {i} SL", rnd.choice(GASTOS)[0]) for i in range(5)]
    clientes = [(cif_aleatorio(rnd), f"Cliente {i} SA", rnd.choice(INGRESOS)[0]) for i in range(4)]
    # Operadores de otros Estados de la UE (con su NIF-IVA sin prefijo; el país va aparte)
    europeos = [(pais, f"{rnd.randrange(10**8, 10**9)}", f"Operador {pais} {i}") for i, pais in
                enumerate(rnd.sample(["FR", "DE", "IT", "PT", "NL", "GR"], 3))]
    facturas = []
    num_emitida = 0
    previas: dict[bool, list] = {}
    for k in range(n):
        emitida = rnd.random() < 0.3
        variante = _elegir(rnd, VARIANTES_EMITIDA if emitida else VARIANTES_RECIBIDA)
        fecha = date(anio, 1, 1) + timedelta(days=rnd.randint(0, 364))
        nif, nombre, contrapartida = rnd.choice(clientes if emitida else proveedores)
        pais = "ES"
        naturaleza = None
        if variante == "intracomunitaria":
            pais, nif, nombre = rnd.choice(europeos)
            naturaleza = rnd.choice(["bienes", "servicios"])
        if variante == "inversion":
            contrapartida = INVERSION[0][0]
        signo = -1 if variante == "rectificativa" else 1

        # Líneas de IVA
        repetir = previas.get(emitida) if (variante == "normal" and rnd.random() < 0.15) else None
        if variante in ("exenta", "no_sujeta") or (emitida and variante == "intracomunitaria"):
            esquema = [(0, rnd.randint(100, 500_000))]
            clave_iva = variante
        else:
            esquema = repetir or [(t, rnd.randint(100, 500_000)) for t in rnd.sample(TIPOS_IVA, rnd.randint(1, 2))]
            clave_iva = variante if variante in ("isp", "intracomunitaria") else "sujeta"
        if variante == "normal":
            previas[emitida] = esquema
        deducible = variante != "no_deducible"
        lineas_param, lineas = [], []
        base_total = cuota_total = 0
        for tipo, base in esquema:
            base *= signo
            c = cuota(base, tipo)
            linea = {"clave": clave_iva, "base": texto(base), "tipo_iva": str(tipo), "cuota": texto(c)}
            if not deducible:
                linea["deducible"] = "no"
            if naturaleza:
                linea["naturaleza"] = naturaleza
            lineas_param.append(linea)
            lineas.append((clave_iva, tipo, base, c, deducible))
            base_total += base
            cuota_total += c

        # Retenciones (solo facturas recibidas normales o de bienes corrientes)
        retenciones_param, retenciones, ret = [], [], 0
        if not emitida and variante == "normal" and not repetir and rnd.random() < 0.25:
            tipo_ret = rnd.choice((7, 15, 19))
            ret = cuota(base_total, tipo_ret)
            clave_ret = "arrendamiento" if tipo_ret == 19 else "actividades_economicas"
            retenciones_param.append({"clave": clave_ret, "base": texto(base_total), "tipo": str(tipo_ret), "cuota": texto(ret)})
            retenciones.append((clave_ret, base_total, ret))

        autoliquidada = clave_iva in ("isp", "intracomunitaria")
        en_factura = 0 if (autoliquidada or clave_iva in ("exenta", "no_sujeta")) else cuota_total
        total = base_total + en_factura - ret

        # Asiento esperado
        if emitida:
            num_emitida += 1
            movs = {"TERCERO": total, IVA_REPERCUTIDO: -en_factura, contrapartida: -base_total}
            params = {"tipo": "emitida", "serie": "A", "numero": str(num_emitida)}
        else:
            movs = {contrapartida: base_total, IVA_SOPORTADO: 0, IVA_REPERCUTIDO: 0, RET_PRACTICADAS: -ret, "TERCERO": -total}
            if deducible:
                movs[IVA_SOPORTADO] += cuota_total
            else:
                movs[contrapartida] += cuota_total
            if autoliquidada:
                movs[IVA_REPERCUTIDO] -= cuota_total
            params = {"tipo": "recibida", "numero": f"F{k + 1}"}
        if pais != "ES":
            params["pais"] = pais
        params.update({"nif": nif, "nombre": nombre, "fecha": fecha.isoformat(), "total": texto(total),
                       "lineas_iva": lineas_param, "retenciones": retenciones_param, "contrapartida": contrapartida})
        if variante == "rectificativa":
            params["rectificativa"] = True
        f = FacturaSintetica(params, "contabilizar", "", _asiento(movs), f"{params['tipo']}:{pais}:{nif}", variante,
                             lineas, retenciones, naturaleza)
        if variante == "no_deducible":
            f.esperado, f.motivo = "revisar", "IVA no deducible (debe revisarlo una persona)"

        # Errores a propósito
        error = rnd.random()
        if error < 0.04:
            params["total"] = texto(total + 1)
            f.esperado, f.motivo = "revisar", "total con 1 céntimo de más"
        elif error < 0.07:
            lineas_param[0]["cuota"] = texto(centimos(lineas_param[0]["cuota"]) + 2)
            params["total"] = texto(total + (0 if autoliquidada else 2))
            f.esperado, f.motivo = "revisar", "cuota que no corresponde al tipo"
        elif error < 0.09 and clave_iva == "sujeta":
            base = centimos(lineas_param[0]["base"])
            lineas_param[0].update(tipo_iva="7", cuota=texto(cuota(base, 7)))
            f.esperado, f.motivo = "revisar", "tipo de IVA inexistente"
        elif error < 0.11:
            malo = cif_aleatorio(rnd)
            malo = malo[:-1] + str((int(malo[-1]) + 1) % 10)
            params.pop("pais", None)
            params.update(nif=malo, nombre=f"Desconocido {k}")
            f.esperado, f.motivo, f.clave_tercero = "revisar", "NIF no válido", ""
        elif error < 0.13:
            params.pop("pais", None)
            params.update(nif=cif_aleatorio(rnd), nombre=f"Nuevo {k} SL", contrapartida=None)
            f.esperado, f.motivo, f.clave_tercero = "revisar", "sin cuenta de gasto/ingreso", ""
        if f.esperado == "revisar":
            f.asiento = []
        facturas.append(f)
    return facturas
