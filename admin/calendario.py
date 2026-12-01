"""Calendario fiscal oficial → plazos del paquete normativo (entorno administrador, SPEC §9.2).

Genérico para cualquier territorio que publique su calendario en iCalendar
(RFC 5545). Lo específico de cada territorio (URL del calendario y excepciones)
está en ``rules/territories/<territorio>/calendario.json``.

Cómo se asigna cada fecha a un periodo
--------------------------------------
El calendario oficial trae, para cada día, los modelos cuyo plazo TERMINA ese
día (ya trasladado al siguiente hábil si cae en festivo o fin de semana), pero
no dice de qué periodo son. Para cada modelo del paquete y cada periodo
(mes, trimestre o año) se toma la PRIMERA fecha del calendario en la que
aparece ese modelo que caiga entre ``min_dias`` y ``max_dias`` después del fin
del periodo. Ejemplos (Gipuzkoa 2026): el 1T (termina el 31-3) → 27-4; julio y
agosto → 25-9 los dos; diciembre → 1-2 del año siguiente.
Lo que no tiene fecha publicada se informa como «sin plazo publicado».
"""

from __future__ import annotations

import calendar as cal
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PERIODOS = {
    "mensual": [f"{m:02d}" for m in range(1, 13)],
    "trimestral": ["1T", "2T", "3T", "4T"],
    "anual": ["anual"],
}
DEFECTO = {"min_dias": 15, "max_dias": {"mensual": 62, "trimestral": 62, "anual": 240}}


class ErrorCalendario(ValueError):
    pass


@dataclass(frozen=True)
class Evento:
    fecha: date
    resumen: str
    modelos: frozenset[str]


@dataclass(frozen=True)
class Asignacion:
    modelo: str
    periodicidad: str
    periodo: str
    vence: date | None          # None = sin plazo publicado
    evento: str = ""
    motivo: str = ""            # por qué no se asigna (excluido, sin plazo…)


# ---------------------------------------------------------------- iCalendar
def leer_ics(texto: str) -> list[Evento]:
    """Lector mínimo de iCalendar: DTSTART (fecha), SUMMARY y DESCRIPTION («Modelos: 300 308 …»)."""
    if not texto.strip():
        return []  # la web oficial devuelve una respuesta vacía para los periodos sin plazos
    if "BEGIN:VCALENDAR" not in texto:
        raise ErrorCalendario("El fichero no es un calendario iCalendar")
    desplegado = re.sub(r"\r?\n[ \t]", "", texto)  # líneas plegadas (RFC 5545 §3.1)
    eventos = []
    for bloque in re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", desplegado, re.S):
        campos: dict[str, str] = {}
        for linea in bloque.splitlines():
            if ":" in linea:
                clave, valor = linea.split(":", 1)
                campos[clave.split(";")[0].upper()] = valor.strip()
        fecha = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T.*)?", campos.get("DTSTART", ""))
        if not fecha:
            raise ErrorCalendario(f"Evento sin fecha válida: {campos.get('SUMMARY', '?')}")
        resumen = campos.get("SUMMARY", "").replace("\\,", ",").replace("\\;", ";")
        m = re.search(r"Modelos?:\s*(.*)", campos.get("DESCRIPTION", "").replace("\\n", " "), re.I)
        modelos = frozenset(m.group(1).split()) if m else frozenset()
        eventos.append(Evento(date(*map(int, fecha.groups())), resumen, modelos))
    return eventos


def descargar(url: str, timeout: int = 60) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - URL de la configuración del territorio
        return r.read().decode("utf-8")


def url_calendario(config: dict, desde: date, hasta: date) -> str:
    return config["fuente_ics"]["url"].format(desde=desde.isoformat(), hasta=hasta.isoformat())


# ---------------------------------------------------------------- Asignación
def fin_periodo(ejercicio: int, periodicidad: str, periodo: str) -> date:
    if periodicidad == "anual":
        return date(ejercicio, 12, 31)
    mes = int(periodo[0]) * 3 if periodicidad == "trimestral" else int(periodo)
    return date(ejercicio, mes, cal.monthrange(ejercicio, mes)[1])


def periodicidades(modelo: dict) -> list[str]:
    """Todas las periodicidades que puede tener un modelo (pueden depender del perfil)."""
    return sorted({p["valor"] for p in modelo.get("periodicidad", [])})


def asignar(eventos: list[Evento], modelos: list[dict], ejercicio: int, config: dict) -> list[Asignacion]:
    reglas = config.get("reglas", {})
    defecto = {**DEFECTO, **config.get("defecto", {})}
    resultado = []
    for m in modelos:
        codigo = m["codigo"]
        regla = reglas.get(codigo, {})
        fechas = sorted({e.fecha: e for e in eventos if codigo in e.modelos}.items())
        if not periodicidades(m):
            resultado.append(Asignacion(codigo, "—", "—", None, motivo="periodicidad sin definir en el paquete"))
            continue
        for per in periodicidades(m):
            for periodo in PERIODOS[per]:
                if periodo in regla.get("excluir_periodos", []):
                    resultado.append(Asignacion(codigo, per, periodo, None,
                                                motivo=regla.get("motivo_exclusion", "excluido por regla")))
                    continue
                fin = fin_periodo(ejercicio, per, periodo)
                minimo = regla.get("min_dias", defecto["min_dias"])
                maximo = regla.get("max_dias", defecto["max_dias"][per])
                elegida = next(((f, e) for f, e in fechas if minimo <= (f - fin).days <= maximo), None)
                if elegida is None:
                    resultado.append(Asignacion(codigo, per, periodo, None, motivo="sin plazo publicado todavía"))
                else:
                    resultado.append(Asignacion(codigo, per, periodo, elegida[0], elegida[1].resumen))
    return resultado


def avisos_revision(asignaciones: list[Asignacion]) -> list[str]:
    """Cosas que una persona debe mirar con especial atención."""
    avisos = []
    for a in asignaciones:
        if a.vence and a.vence.weekday() >= 5:
            avisos.append(f"{a.modelo} {a.periodo}: vence en fin de semana ({a.vence.isoformat()}), ¿es correcto?")
    vistos: dict[tuple, list[str]] = {}
    for a in asignaciones:
        if a.vence:
            vistos.setdefault((a.modelo, a.periodicidad, a.vence), []).append(a.periodo)
    for (modelo, per, vence), periodos in vistos.items():
        if len(periodos) > 1:
            avisos.append(f"{modelo} ({per}): los periodos {', '.join(periodos)} vencen el mismo día "
                          f"({vence.isoformat()}); comprobar que es correcto (p. ej. julio y agosto)")
    return avisos


def _clave(p) -> tuple:
    return (p["modelo"], p["periodicidad"], p["periodo"])


def plazos_para_paquete(asignaciones: list[Asignacion], referencia: str, revisado_por: str | None,
                        anteriores: list[dict] | None = None) -> list[dict]:
    """Plazos con su fuente. Sin revisión humana quedan «por_verificar» (SPEC §9.2), salvo los que no
    cambian respecto a los ya verificados, que conservan su firma."""
    revision = f"revisado por {revisado_por}" if revisado_por else "PENDIENTE de revisión humana"
    previos = {_clave(p): p for p in (anteriores or [])}
    resultado = []
    for a in asignaciones:
        if a.vence is None:
            continue
        nuevo = {"modelo": a.modelo, "periodicidad": a.periodicidad, "periodo": a.periodo, "vence": a.vence.isoformat()}
        previo = previos.get(_clave(nuevo))
        if not revisado_por and previo and previo["vence"] == nuevo["vence"] and \
                previo["fuente"].get("verificacion") == "verificado":
            resultado.append(previo)  # sin cambios: conserva la revisión anterior
            continue
        nuevo["fuente"] = {"referencia": referencia, "verificacion": "verificado" if revisado_por else "por_verificar",
                           "nota": f"Fecha oficial del calendario («{a.evento}»); periodo asignado por regla; {revision}"}
        resultado.append(nuevo)
    return resultado


def diferencias(anteriores: list[dict], asignaciones: list[Asignacion]) -> dict[str, list]:
    """Qué cambia entre los plazos del paquete y lo publicado ahora en el calendario oficial."""
    previos = {_clave(p): p["vence"] for p in anteriores}
    actuales = {(a.modelo, a.periodicidad, a.periodo): a.vence.isoformat() for a in asignaciones if a.vence}
    return {
        "nuevos": sorted((k, v) for k, v in actuales.items() if k not in previos),
        "cambiados": sorted((k, previos[k], v) for k, v in actuales.items() if k in previos and previos[k] != v),
        "retirados": sorted((k, v) for k, v in previos.items() if k not in actuales),
    }


def descargar_anio(config: dict, anio: int, descargar_url=None) -> str:
    """Calendario oficial de un año completo, pedido mes a mes (la web corta en 200 resultados)."""
    descargar_url = descargar_url or descargar
    partes = []
    for mes in range(1, 13):
        desde, hasta = date(anio, mes, 1), date(anio + (mes == 12), mes % 12 + 1, 1)
        texto = descargar_url(url_calendario(config, desde, hasta))
        if len(leer_ics(texto)) >= TOPE_EVENTOS:
            raise ErrorCalendario(f"El mes {desde.isoformat()[:7]} devuelve el tope de {TOPE_EVENTOS} eventos: "
                                  "la descarga puede estar incompleta")
        partes.append(texto)
    return unir_ics(partes)


def sin_publicar(asignaciones: list[Asignacion]) -> list[dict]:
    """Periodos que aplican y aún no tienen fecha oficial publicada (el calendario lo avisará)."""
    return [{"modelo": a.modelo, "periodicidad": a.periodicidad, "periodo": a.periodo}
            for a in asignaciones if a.vence is None and a.motivo.startswith("sin plazo")]


def cargar_config(directorio_territorio: Path) -> dict:
    ruta = directorio_territorio / "calendario.json"
    if not ruta.exists():
        raise ErrorCalendario(f"Falta {ruta}: indica allí la URL del calendario oficial del territorio")
    return json.loads(ruta.read_text("utf-8"))


# La web oficial devuelve como máximo este número de eventos por búsqueda: por eso se descarga mes a mes.
TOPE_EVENTOS = 200


def rango_descarga(ejercicio: int) -> list[tuple[date, date]]:
    """Plazos del ejercicio: se presentan durante el año y el siguiente (4T, diciembre, anuales).
    Se piden mes a mes (24 meses) para no chocar con el tope de resultados de la web."""
    tramos = []
    for anio in (ejercicio, ejercicio + 1):
        for mes in range(1, 13):
            fin = date(anio + (mes == 12), mes % 12 + 1, 1)
            tramos.append((date(anio, mes, 1), fin))
    return tramos


def unir_ics(textos: list[str]) -> str:
    """Une varios calendarios en uno (para guardarlo en el paquete como fuente)."""
    eventos = []
    for t in textos:
        eventos += re.findall(r"BEGIN:VEVENT\r?\n.*?END:VEVENT", re.sub(r"\r?\n[ \t]", "", t), re.S)
    return "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:soft-conta (unión de descargas oficiales)\n" + \
        "\n".join(eventos) + "\nEND:VCALENDAR\n"


def hoy() -> date:
    return date.today()
