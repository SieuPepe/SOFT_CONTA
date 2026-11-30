"""Análisis determinista de texto en español para el intérprete del chat.

Solo extrae datos (periodos, números, códigos). No calcula cifras (P4/P5).
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
NOMBRE_MES = {v: k for k, v in MESES.items() if k != "setiembre"}
NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
           "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12}
ORDINALES = {"primer": 1, "primero": 1, "1er": 1, "1": 1, "segundo": 2, "2": 2, "tercer": 3, "tercero": 3, "3": 3,
             "cuarto": 4, "4": 4}
_MES = "|".join(MESES)


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos ni signos (salvo - / . de fechas y números)."""
    t = "".join(c for c in unicodedata.normalize("NFD", (texto or "").lower()) if unicodedata.category(c) != "Mn")
    t = re.sub(r"[¿?¡!,;:()\"'«»]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


@dataclass(frozen=True)
class Periodo:
    desde: date
    hasta: date
    codigo: str | None      # 1T…4T, 01…12 o anual cuando el periodo es exactamente uno de ellos
    ejercicio: int
    descripcion: str


def _fin_mes(anio: int, mes: int) -> date:
    return date(anio, mes, calendar.monthrange(anio, mes)[1])


def _mes(anio: int, mes: int, descripcion: str | None = None) -> Periodo:
    return Periodo(date(anio, mes, 1), _fin_mes(anio, mes), f"{mes:02d}", anio,
                   descripcion or f"{NOMBRE_MES[mes]} de {anio}")


def _trimestre(anio: int, t: int) -> Periodo:
    nombres = {1: "primer", 2: "segundo", 3: "tercer", 4: "cuarto"}
    return Periodo(date(anio, 3 * t - 2, 1), _fin_mes(anio, 3 * t), f"{t}T", anio, f"{nombres[t]} trimestre de {anio}")


def _anio(t: str) -> int | None:
    m = re.search(r"\b(20[0-9]{2})\b", t)
    return int(m.group(1)) if m else None


def _mes_anterior(d: date) -> tuple[int, int]:
    return (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)


def detectar_periodo(texto: str, hoy: date) -> Periodo | None:
    t = normalizar(texto)
    anio = _anio(t)

    # Fechas explícitas: «desde 2026-01-01 hasta 2026-03-31» o «del 2026-01-01 al 2026-03-31»
    fechas = re.findall(r"\b(20[0-9]{2}-[01][0-9]-[0-3][0-9])\b", t)
    if len(fechas) >= 2:
        try:
            d1, d2 = sorted(date.fromisoformat(f) for f in fechas[:2])
            return Periodo(d1, d2, None, d1.year, f"del {d1.isoformat()} al {d2.isoformat()}")
        except ValueError:
            pass

    # Últimos N meses (completos, terminando en el mes anterior al actual)
    m = re.search(r"\bultim[oa]s? (\d{1,2}|" + "|".join(NUMEROS) + r") meses\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMEROS[m.group(1)]
        if 1 <= n <= 36:
            a, mes = _mes_anterior(hoy)
            fin = _fin_mes(a, mes)
            inicio_mes = mes - (n - 1)
            inicio_anio = a
            while inicio_mes <= 0:
                inicio_mes += 12
                inicio_anio -= 1
            inicio = date(inicio_anio, inicio_mes, 1)
            return Periodo(inicio, fin, None, fin.year,
                           f"últimos {n} meses completos ({NOMBRE_MES[inicio.month]} {inicio.year} – "
                           f"{NOMBRE_MES[fin.month]} {fin.year})")

    # Trimestres
    if re.search(r"\b(este|actual) trimestre\b|\btrimestre actual\b", t):
        return _trimestre(hoy.year, (hoy.month - 1) // 3 + 1)
    if re.search(r"\btrimestre (pasado|anterior)\b|\bultimo trimestre\b", t):
        tri = (hoy.month - 1) // 3
        return _trimestre(hoy.year, tri) if tri else _trimestre(hoy.year - 1, 4)
    m = re.search(r"\b(primer|primero|1er|segundo|tercer|tercero|cuarto|[1-4]) ?(?:o |er |º )?trimestre\b", t) \
        or re.search(r"\b([1-4]) ?t\b", t)
    if m:
        return _trimestre(anio or hoy.year, ORDINALES[m.group(1)])

    # Rango de meses: «de enero a marzo», «entre abril y junio»
    m = re.search(rf"\b(?:de|desde|entre) ({_MES})(?: de (20[0-9]{{2}}))? (?:a|al|hasta|y) ({_MES})\b", t)
    if m:
        a = anio or hoy.year
        m1, m2 = MESES[m.group(1)], MESES[m.group(3)]
        a1 = int(m.group(2)) if m.group(2) else (a - 1 if m1 > m2 else a)
        inicio, fin = date(a1, m1, 1), _fin_mes(a, m2)
        return Periodo(inicio, fin, None, fin.year, f"de {NOMBRE_MES[m1]} {a1} a {NOMBRE_MES[m2]} {a}")

    # Mes concreto
    if re.search(r"\b(este|actual) mes\b|\bmes actual\b", t):
        return _mes(hoy.year, hoy.month)
    if re.search(r"\bmes (pasado|anterior)\b|\bultimo mes\b", t):
        return _mes(*_mes_anterior(hoy))
    m = re.search(rf"\b({_MES})\b", t)
    if m:
        mes = MESES[m.group(1)]
        # sin año: el último mes con ese nombre que ya ha empezado
        a = anio or (hoy.year if mes <= hoy.month else hoy.year - 1)
        return _mes(a, mes)

    # Años
    if re.search(r"\b(este|actual) (ano|ejercicio)\b|\b(ano|ejercicio) actual\b", t):
        return Periodo(date(hoy.year, 1, 1), date(hoy.year, 12, 31), "anual", hoy.year, f"el año {hoy.year}")
    if re.search(r"\b(ano|ejercicio) (pasado|anterior)\b", t):
        a = hoy.year - 1
        return Periodo(date(a, 1, 1), date(a, 12, 31), "anual", a, f"el año {a}")
    if anio:
        return Periodo(date(anio, 1, 1), date(anio, 12, 31), "anual", anio, f"el año {anio}")
    return None


def detectar_modelo(texto: str) -> str | None:
    m = re.search(r"\b([0-9]{3})\b", normalizar(texto))
    return m.group(1) if m else None


def es_afirmacion(texto: str) -> bool:
    return normalizar(texto) in {"si", "s", "vale", "ok", "de acuerdo", "confirmo", "confirmar", "adelante",
                                 "si confirmo", "si adelante", "hazlo", "si hazlo", "correcto", "si por favor"}


def es_negacion(texto: str) -> bool:
    return normalizar(texto) in {"no", "n", "cancela", "cancelar", "no gracias", "dejalo", "olvidalo", "mejor no"}


def contiene(t: str, *palabras: str) -> bool:
    """¿Aparece alguna de las palabras (o raíces terminadas en *)?"""
    for p in palabras:
        patron = re.escape(p[:-1]) + r"\w*" if p.endswith("*") else re.escape(p)
        if re.search(rf"\b{patron}\b", t):
            return True
    return False
