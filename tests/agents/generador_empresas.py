"""Agente generador de empresas sintéticas (SPEC §13).

No importa nada del código de producción: genera datos «como los traería un
usuario» (alta, subcuentas, saldos iniciales y un año de asientos), incluidos
casos adversarios que el programa DEBE rechazar.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

LETRAS_CONTROL = "JABCDEFGHI"

# Subcuentas de trabajo (código, nombre). Elegidas a mano, no del programa.
SUBCUENTAS = [
    ("1000001", "Capital social"), ("1130001", "Reservas voluntarias"), ("1700001", "Préstamo banco"),
    ("2130001", "Maquinaria"), ("2170001", "Equipos informáticos"), ("2810001", "Amort. acum. inmov. material"),
    ("3000001", "Mercaderías"), ("4000001", "Proveedor A"), ("4000002", "Proveedor B"),
    ("4100001", "Acreedor servicios"), ("4300001", "Cliente A"), ("4300002", "Cliente B"),
    ("4650001", "Remuneraciones pendientes"), ("4720001", "IVA soportado"), ("4751001", "HP acreedora retenciones"),
    ("4760001", "Seguridad Social acreedora"), ("4770001", "IVA repercutido"), ("5200001", "Póliza crédito"),
    ("5700001", "Caja"), ("5720001", "Banco 1"), ("5720002", "Banco 2"),
    ("6000001", "Compras mercaderías"), ("6210001", "Alquiler local"), ("6230001", "Asesoría"),
    ("6280001", "Electricidad"), ("6400001", "Sueldos"), ("6420001", "SS empresa"),
    ("6620001", "Intereses préstamo"), ("6810001", "Amortización inmov. material"),
    ("7000001", "Ventas mercaderías"), ("7050001", "Prestación servicios"), ("7690001", "Otros ingresos financieros"),
]
# Cuentas de 3 dígitos que no existen en el PGC PyMEs (grupos 8/9 y huecos).
INEXISTENTES = ["8000001", "9000001", "1990001"]


def cif_aleatorio(rnd: random.Random) -> str:
    letra = rnd.choice("AB")
    digitos = f"{rnd.randrange(0, 10**7):07d}"
    pares = sum(int(digitos[i]) for i in (1, 3, 5))
    impares = sum(sum(divmod(int(digitos[i]) * 2, 10)) for i in (0, 2, 4, 6))
    control = (10 - (pares + impares) % 10) % 10
    return f"{letra}{digitos}{control}"


@dataclass
class AsientoSintetico:
    fecha: date
    concepto: str
    lineas: list[dict]          # {"subcuenta", "debe" o "haber" como texto}
    esperado: str               # "aceptar" o "rechazar"
    motivo: str = ""


@dataclass
class EmpresaSintetica:
    semilla: int
    nif: str
    razon_social: str
    anio: int
    subcuentas: list[tuple[str, str]]
    saldos_iniciales: list[tuple[str, str, int, int]]  # subcuenta, nombre, debe, haber (céntimos)
    asientos: list[AsientoSintetico] = field(default_factory=list)


def _texto_importe(rnd: random.Random, centimos: int) -> str:
    entero, cent = divmod(centimos, 100)
    estilo = rnd.randrange(3)
    if estilo == 0:
        return f"{entero},{cent:02d}"
    if estilo == 1:
        return f"{entero}.{cent:02d}"
    return f"{entero:,}".replace(",", ".") + f",{cent:02d}"


def _reparto(rnd: random.Random, total: int, partes: int) -> list[int]:
    if partes == 1:
        return [total]
    cortes = sorted(rnd.sample(range(1, total), partes - 1))
    return [b - a for a, b in zip([0] + cortes, cortes + [total])]


def generar(semilla: int, asientos: int = 150, anio: int = 2026) -> EmpresaSintetica:
    rnd = random.Random(semilla)
    subcuentas = rnd.sample(SUBCUENTAS, k=rnd.randint(12, len(SUBCUENTAS)))
    codigos = [c for c, _ in subcuentas]
    nombres = dict(subcuentas)

    # Saldos iniciales cuadrados: activo contra capital/reservas/deudas.
    deudoras = [c for c in codigos if c[0] in "2345" and c not in ("2810001",)]
    acreedoras = [c for c in codigos if c[0] == "1"] or []
    saldos = []
    if deudoras and acreedoras:
        total = rnd.randint(100_000, 50_000_000)
        partes_d = rnd.sample(deudoras, k=min(len(deudoras), rnd.randint(1, 4)))
        partes_a = rnd.sample(acreedoras, k=min(len(acreedoras), rnd.randint(1, 2)))
        if total >= max(len(partes_d), len(partes_a)) + 1:
            for c, imp in zip(partes_d, _reparto(rnd, total, len(partes_d))):
                saldos.append((c, nombres[c], imp, 0))
            for c, imp in zip(partes_a, _reparto(rnd, total, len(partes_a))):
                saldos.append((c, nombres[c], 0, imp))

    empresa = EmpresaSintetica(semilla, cif_aleatorio(rnd), f"Sintética {semilla} SL", anio, subcuentas, saldos)
    inicio, fin = date(anio, 1, 1), date(anio, 12, 31)
    for n in range(asientos):
        tipo = rnd.random()
        fecha = inicio + timedelta(days=rnd.randint(0, (fin - inicio).days))
        if rnd.random() < 0.05:  # bordes del ejercicio
            fecha = rnd.choice([inicio, fin])
        nl = rnd.randint(2, 6)
        total = rnd.randint(nl, 2_000_000)
        n_debe = rnd.randint(1, nl - 1)
        cuentas = [rnd.choice(codigos) for _ in range(nl)]
        importes = _reparto(rnd, total, n_debe) + _reparto(rnd, total, nl - n_debe)
        lineas = []
        for i, (c, imp) in enumerate(zip(cuentas, importes)):
            lado = "debe" if i < n_debe else "haber"
            lineas.append({"subcuenta": c, lado: _texto_importe(rnd, imp)})
        rnd.shuffle(lineas)
        asiento = AsientoSintetico(fecha, f"Operación {n + 1}", lineas, "aceptar")

        if tipo < 0.04:  # descuadre de un céntimo
            l = next(x for x in asiento.lineas if "haber" in x)
            l["haber"] = _texto_importe(rnd, _centimos_texto(l["haber"]) + 1)
            asiento.esperado, asiento.motivo = "rechazar", "descuadre de 1 céntimo"
        elif tipo < 0.07:  # fuera del ejercicio
            asiento.fecha = rnd.choice([inicio - timedelta(days=1), fin + timedelta(days=1)])
            asiento.esperado, asiento.motivo = "rechazar", "fecha fuera del ejercicio"
        elif tipo < 0.09:  # subcuenta inexistente
            asiento.lineas[0]["subcuenta"] = rnd.choice(INEXISTENTES)
            asiento.esperado, asiento.motivo = "rechazar", "subcuenta inexistente"
        elif tipo < 0.10:  # un solo apunte
            asiento.lineas = asiento.lineas[:1]
            asiento.esperado, asiento.motivo = "rechazar", "un solo apunte"
        elif tipo < 0.11:  # importe con tres decimales
            asiento.lineas[0][next(k for k in ("debe", "haber") if k in asiento.lineas[0])] = "1,005"
            asiento.esperado, asiento.motivo = "rechazar", "tres decimales"
        empresa.asientos.append(asiento)
    return empresa


def _centimos_texto(texto: str) -> int:
    limpio = texto.replace(".", "").replace(",", "") if "," in texto else texto.replace(".", "")
    return int(limpio)
