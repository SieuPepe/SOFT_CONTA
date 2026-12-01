"""Agente «usuario simulado del chat» (SPEC §13).

Hace preguntas y da órdenes en español, con frases variadas, cuyas respuestas
conoce de antemano (las calcula él mismo con las facturas que ha generado).

* cifras_chat: la cifra, el periodo o el filtro de la respuesta no son los correctos.
* acciones_chat: el chat propone otra acción u otros datos, cambia algo sin
  confirmación, o no da el mismo resultado que el menú.
"""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

from ai.chat.asistente import Asistente
from core.actions import Servicio, instalar
from core.db import conectar
from core.errores import ErrorUsuario
from tests.agents import calculador_declaraciones, generador_facturas
from tests.agents.generador_empresas import cif_aleatorio

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
NUM = {1: "un", 2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete", 8: "ocho", 9: "nueve",
       10: "diez", 11: "once", 12: "doce"}
TRIM = {1: ["primer trimestre", "1T", "primer trimestre de {a}"], 2: ["segundo trimestre", "2T", "2T de {a}"],
        3: ["tercer trimestre", "3T", "tercer trimestre de {a}"], 4: ["cuarto trimestre", "4T", "4T de {a}"]}


def _fin_mes(a, m):
    return date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def _periodo_aleatorio(rnd, hoy: date):
    """Devuelve (texto, desde, hasta, codigo, ejercicio) con el criterio propio del agente."""
    tipo = rnd.choice(["mes", "mes_anio", "trimestre", "ultimos", "rango", "anio"])
    a = 2026
    if tipo == "mes":
        m = rnd.randint(1, 12)
        anio = hoy.year if m <= hoy.month else hoy.year - 1
        return rnd.choice(["de {}", "en {}", "del mes de {}"]).format(MESES[m - 1]), date(anio, m, 1), _fin_mes(anio, m), f"{m:02d}", anio
    if tipo == "mes_anio":
        m = rnd.randint(1, 12)
        return f"de {MESES[m - 1]} de {a}", date(a, m, 1), _fin_mes(a, m), f"{m:02d}", a
    if tipo == "trimestre":
        t = rnd.randint(1, 4)
        texto = rnd.choice(TRIM[t]).format(a=a)
        anio = a if "{a}" in "".join(TRIM[t]) and str(a) in texto else hoy.year
        return f"del {texto}", date(anio, 3 * t - 2, 1), _fin_mes(anio, 3 * t), f"{t}T", anio
    if tipo == "ultimos":
        n = rnd.randint(1, 12)
        fin_m = hoy.month - 1 or 12
        fin_a = hoy.year if hoy.month > 1 else hoy.year - 1
        ini_m, ini_a = fin_m - n + 1, fin_a
        while ini_m <= 0:
            ini_m += 12
            ini_a -= 1
        numero = rnd.choice([NUM[n], str(n)])
        palabra = "mes" if n == 1 else "meses"
        texto = f"de los últimos {numero} {palabra}" if n > 1 else "del último mes"
        return texto, date(ini_a, ini_m, 1), _fin_mes(fin_a, fin_m), (f"{fin_m:02d}" if n == 1 else None), fin_a
    if tipo == "rango":
        m1 = rnd.randint(1, 11)
        m2 = rnd.randint(m1 + 1, 12)
        return f"de {MESES[m1 - 1]} a {MESES[m2 - 1]} de {a}", date(a, m1, 1), _fin_mes(a, m2), None, a
    return f"de {a}", date(a, 1, 1), date(a, 12, 31), "anual", a


def _cifra(texto: str, etiqueta: str):
    m = re.search(rf"{etiqueta}[^:\n]*: (?P<cifra>-?[\d.]+,\d\d) €", texto)
    if not m:
        return None
    t = m.group("cifra")
    signo = -1 if t.startswith("-") else 1
    entero, dec = t.lstrip("-").replace(".", "").split(",")
    return signo * (int(entero) * 100 + int(dec))


def _esperado_ig(facturas, tipo, desde, hasta):
    ingresos = gastos = 0
    for f in facturas:
        if f.esperado != "contabilizar" or not (desde <= f.fecha <= hasta):
            continue
        base = sum(l[2] for l in f.lineas)
        if f.tipo == "emitida":
            ingresos += base
        elif not f.inversion:
            gastos += base
    return {"ingresos": ingresos, "gastos": gastos, "resultado": ingresos - gastos}[tipo]


# Modelos de Gipuzkoa 2026 que usa el agente (los lee del paquete por su categoría).
def _modelos_2026():
    from rules import MotorReglas

    paquete = MotorReglas().paquete("gipuzkoa", 2026)
    categoria = {m.codigo: m.categoria for m in paquete.modelos}
    trimestrales = [m.codigo for m in paquete.modelos if m.borrador and m.categoria != "iva_anual"
                    and {"trimestral"} <= {p["valor"] for p in m.periodicidad}]
    anual = next(m.codigo for m in paquete.modelos if m.categoria == "iva_anual")
    return categoria, trimestrales, anual


CATEGORIA, MODELOS_TRIMESTRALES, MODELO_ANUAL = _modelos_2026()


def verificar(semilla: int, areas, preguntas: int = 30, ordenes: int = 30) -> None:
    rnd = random.Random(semilla)
    hoy = date(2027, rnd.randint(1, 3), rnd.randint(1, 28))
    conn = conectar(":memory:")
    s = Servicio(conn)
    u = instalar(conn, "agente")
    e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": cif_aleatorio(random.Random(semilla + 1)),
                                                  "razon_social": f"Chat {semilla}", "domicilio_social": "x",
                                                  "territorio": "gipuzkoa"}).valor
    s.ejecutar_confirmado(u, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    for codigo, nombre in generador_facturas.GASTOS + generador_facturas.INGRESOS + generador_facturas.INVERSION:
        s.ejecutar_confirmado(u, "crear_subcuenta", {"empresa": e, "codigo": codigo, "nombre": nombre})
    facturas = generador_facturas.generar(semilla, rnd.randint(40, 100))
    for f in facturas:
        s.ejecutar_confirmado(u, "registrar_factura", {"empresa": e, **f.parametros})
    s.ejecutar_confirmado(u, "contabilizar_facturas", {"empresa": e})
    chat = Asistente(s, u, hoy=hoy)

    cifras = areas["cifras_chat"]
    for _ in range(preguntas):
        clase = rnd.random()
        if clase < 0.6:
            tipo = rnd.choice(["ingresos", "gastos", "resultado"])
            palabra = {"ingresos": rnd.choice(["ingresos", "ventas"]), "gastos": rnd.choice(["gastos", "compras"]),
                       "resultado": rnd.choice(["resultado", "beneficio"])}[tipo]
            texto_p, desde, hasta, _, _ = _periodo_aleatorio(rnd, hoy)
            pregunta = rnd.choice(["dame los {p} {t}", "¿cuáles son los {p} {t}?", "{p} {t}", "quiero ver el {p} {t}",
                                   "¿cuánto ha sido el {p} {t}?"]).format(p=palabra, t=texto_p)
            r = chat.responder(pregunta)
            esperado = _esperado_ig(facturas, tipo, desde, hasta)
            obtenido = _cifra(r.texto, tipo.capitalize())
            ok = (r.accion == "ingresos_gastos" and r.parametros.get("tipo") == tipo
                  and r.parametros.get("desde") == desde.isoformat() and r.parametros.get("hasta") == hasta.isoformat()
                  and obtenido == esperado)
            cifras.caso(ok, f"[{semilla}] «{pregunta}» (hoy {hoy}): esperado {tipo} {desde}–{hasta} = {esperado}; "
                            f"obtenido {r.accion} {r.parametros} = {obtenido}")
        elif clase < 0.85:
            modelo = rnd.choice(MODELOS_TRIMESTRALES)
            t = rnd.randint(1, 4)
            texto_t = rnd.choice(TRIM[t]).format(a=2026)
            if "2026" not in texto_t:
                texto_t += " de 2026"
            pregunta = rnd.choice(["prepara el {m} del {t}", "borrador del modelo {m} del {t}", "¿cuánto sale el {m} del {t}?",
                                   "dame el {m} del {t}"]).format(m=modelo, t=texto_t)
            r = chat.responder(pregunta)
            esperado = calculador_declaraciones.CALCULADORES[CATEGORIA[modelo]](facturas, 2026, f"{t}T")["resultado"]
            obtenido = _cifra(r.texto, "(Resultado|Total a ingresar)")
            ok = (r.accion == "borrador_modelo" and r.parametros.get("modelo") == modelo
                  and r.parametros.get("periodo") == f"{t}T" and r.parametros.get("ejercicio") == 2026 and obtenido == esperado)
            cifras.caso(ok, f"[{semilla}] «{pregunta}»: esperado {esperado}, obtenido {obtenido} ({r.accion} {r.parametros})")
        else:
            f = rnd.choice([f for f in facturas if f.clave_tercero and f.tipo == "recibida"] or facturas)
            nombre = f.parametros["nombre"]
            nif = f.parametros["nif"]
            pregunta = rnd.choice(["¿qué facturas tengo del proveedor {n}?", "facturas del proveedor {n}",
                                   "enséñame las facturas de {n}"]).format(n=nombre)
            r = chat.responder(pregunta)
            if r.opciones and r.tabla is None:  # el chat pregunta cuál: se elige el correcto
                elegido = next((o for o in r.opciones if nif in o), None)
                r = chat.responder(elegido or "no")
            # «del proveedor X» → solo recibidas; «facturas de X» → todas las de ese tercero (puede ser también cliente)
            solo_recibidas = "proveedor" in pregunta
            esperado = sum(1 for g in facturas if g.parametros["nif"] == nif
                           and (g.tipo == "recibida" or not solo_recibidas))
            obtenido = len(r.tabla.filas) if r.tabla is not None else None
            ok = r.accion == "listar_facturas" and r.parametros.get("tercero") == nif and obtenido == esperado
            cifras.caso(ok, f"[{semilla}] «{pregunta}»: esperadas {esperado} facturas de {nif}, obtenidas {obtenido} "
                            f"({r.accion} {r.parametros})")

    acciones = areas["acciones_chat"]
    for _ in range(ordenes):
        clase = rnd.random()
        if clase < 0.5:
            modelo = rnd.choice(MODELOS_TRIMESTRALES + [MODELO_ANUAL])
            if modelo == MODELO_ANUAL:
                periodo, texto_t = "anual", "anual de 2026"
            else:
                t = rnd.randint(1, 4)
                periodo, texto_t = f"{t}T", rnd.choice(TRIM[t]).format(a=2026)
                if "2026" not in texto_t:
                    texto_t += " de 2026"
            orden = rnd.choice(["marca el {m} del {t} como presentado", "he presentado el modelo {m} del {t}, márcalo como presentado",
                                "el {m} del {t} ya está presentado"]).format(m=modelo, t=texto_t)
            esperado = ("marcar_presentada", {"empresa": e, "modelo": modelo, "periodo": periodo, "ejercicio": 2026,
                                              "fecha": hoy.isoformat()})
        else:
            m = rnd.randint(1, 12)
            texto_p = f"{MESES[m - 1]} de 2026"
            orden = rnd.choice(["contabiliza las facturas de {p}", "pasa a contabilidad las facturas de {p}"]).format(p=texto_p)
            esperado = ("contabilizar_facturas", {"empresa": e, "desde": date(2026, m, 1).isoformat(),
                                                  "hasta": _fin_mes(2026, m).isoformat()})
        antes = conn.total_changes
        r = chat.responder(orden)
        sin_cambios = conn.total_changes == antes
        accion_ok = r.accion == esperado[0] and r.parametros == esperado[1]
        # Mismo resultado que desde el menú (misma propuesta o mismo error).
        try:
            menu = s.proponer(u, esperado[0], esperado[1])
            s.descartar(menu.token)
            igual = r.propuesta is not None and r.propuesta.resumen == menu.resumen
        except ErrorUsuario as exc:
            igual = r.propuesta is None and str(exc) in r.texto
        confirmado_ok = True
        if r.propuesta is not None:
            ops = conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0]
            if rnd.random() < 0.5:
                rr = chat.responder(rnd.choice(["sí", "vale", "confirmo"]))
                confirmado_ok = rr.operacion_id is not None and \
                    conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0] == ops + 1
            else:
                chat.responder(rnd.choice(["no", "cancela", "mejor no"]))
                confirmado_ok = conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0] == ops
        acciones.caso(sin_cambios and accion_ok and igual and confirmado_ok,
                      f"[{semilla}] «{orden}»: acción {r.accion} {r.parametros} (esperado {esperado}); "
                      f"sin cambios antes de confirmar: {sin_cambios}; igual que el menú: {igual}; "
                      f"confirmación correcta: {confirmado_ok}")
    conn.close()
