"""Agente auditor de avisos (SPEC §13): ni falta, ni sobra, ni fuera de plazo.

Crea un territorio sintético (paquete normativo con modelos, condiciones y
plazos aleatorios, en el formato público de paquetes), perfiles fiscales y
declaraciones presentadas al azar, y calcula por su cuenta qué vencimientos y
avisos deben aparecer en cada fecha.
"""

from __future__ import annotations

import hashlib
import json
import random
import tempfile
from datetime import date, timedelta
from pathlib import Path

from core.actions import Servicio, instalar
from core.db import conectar
from rules import MotorReglas
from tests.agents.generador_empresas import cif_aleatorio

FLAGS = ("tiene_empleados", "paga_profesionales", "tiene_alquileres", "sii")
REGIMENES = ("general", "criterio_caja", "exento", "otro")
PERIODOS = {"mensual": [f"{m:02d}" for m in range(1, 13)], "trimestral": ["1T", "2T", "3T", "4T"], "anual": ["anual"]}


def _fin_periodo(anio: int, periodo: str) -> date:
    if periodo == "anual":
        mes = 12
    elif periodo.endswith("T"):
        mes = int(periodo[0]) * 3
    else:
        mes = int(periodo)
    siguiente = date(anio + (mes == 12), mes % 12 + 1, 1)
    return siguiente - timedelta(days=1)


def _condicion(rnd):
    tipo = rnd.random()
    if tipo < 0.2:
        return {"siempre": True}, lambda p: True
    if tipo < 0.7:
        flag, valor = rnd.choice(FLAGS), rnd.random() < 0.7
        return {"campo": flag, "es": valor}, lambda p, f=flag, v=valor: p[f] is v
    opciones = rnd.sample(REGIMENES, rnd.randint(1, 3))
    return {"campo": "regimen_iva", "en": opciones}, lambda p, o=tuple(opciones): p["regimen_iva"] in o


def crear_territorio(rnd, directorio: Path, anio: int):
    modelos, plazos, reglas = [], [], []
    for i in range(rnd.randint(4, 9)):
        codigo = f"M{i:02d}"
        cond, evalua = _condicion(rnd)
        periodicidad = rnd.choice(["mensual", "trimestral", "anual", None])
        modelos.append({"codigo": codigo, "nombre": f"Modelo sintético {codigo}", "aplica_si": cond,
                        "periodicidad": [{"valor": periodicidad}] if periodicidad else [],
                        "fuente": {"referencia": "agente", "verificacion": "verificado"}})
        for per, periodos in PERIODOS.items():
            if per != periodicidad and rnd.random() < 0.6:
                continue  # a veces hay plazos de otras periodicidades (distractores)
            for periodo in periodos:
                if rnd.random() < 0.1:
                    continue  # periodo sin plazo publicado
                vence = _fin_periodo(anio, periodo) + timedelta(days=rnd.randint(1, 60))
                plazos.append({"modelo": codigo, "periodicidad": per, "periodo": periodo, "vence": vence.isoformat(),
                               "fuente": {"referencia": "agente", "verificacion": "verificado"}})
        reglas.append((codigo, evalua, periodicidad))
    carpeta = directorio / "agentes" / str(anio)
    carpeta.mkdir(parents=True)
    contenido = json.dumps({"territorio": "agentes", "ejercicio": anio, "version": "1", "estado": "desarrollo",
                            "modelos": modelos, "plazos": plazos}, ensure_ascii=False).encode("utf-8")
    (carpeta / "paquete.json").write_bytes(contenido)
    sello = {"ficheros": {"paquete.json": hashlib.sha256(contenido).hexdigest()}, "firma": {"tipo": "ninguna"}}
    (carpeta / "sello.json").write_text(json.dumps(sello), "utf-8")
    return reglas, plazos


def verificar(semilla: int, areas, anio: int = 2026, fechas: int = 12) -> None:
    rnd = random.Random(semilla)
    area = areas["avisos"]
    with tempfile.TemporaryDirectory() as tmp:
        reglas, plazos = crear_territorio(rnd, Path(tmp), anio)
        conn = conectar(":memory:")
        s = Servicio(conn, motor=MotorReglas(Path(tmp)))
        u = instalar(conn, "agente")
        e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": cif_aleatorio(rnd), "razon_social": f"Avisos {semilla}",
                                                      "domicilio_social": "x", "territorio": "agentes"}).valor
        perfil = {f: rnd.random() < 0.5 for f in FLAGS}
        perfil["regimen_iva"] = rnd.choice(REGIMENES)
        s.ejecutar_confirmado(u, "guardar_perfil_fiscal", {"empresa": e, "ejercicio": anio, "forma_juridica": "SL", **perfil})
        dias = rnd.randint(1, 60)
        s.ejecutar_confirmado(u, "configurar_avisos", {"empresa": e, "dias": dias})

        # Vencimientos esperados según el criterio del agente.
        esperados = {}
        for codigo, evalua, periodicidad in reglas:
            if periodicidad is None or not evalua(perfil):
                continue
            for p in plazos:
                if p["modelo"] == codigo and p["periodicidad"] == periodicidad:
                    esperados[(codigo, p["periodo"])] = date.fromisoformat(p["vence"])
        presentadas = set()
        for clave in esperados:
            if rnd.random() < 0.3:
                s.ejecutar_confirmado(u, "marcar_presentada", {"empresa": e, "modelo": clave[0], "ejercicio": anio,
                                                               "periodo": clave[1], "fecha": esperados[clave].isoformat()})
                presentadas.add(clave)

        for _ in range(fechas):
            hoy = date(anio, 1, 1) + timedelta(days=rnd.randint(0, 450))
            cal = s.consultar(u, "calendario_fiscal", {"empresa": e, "ejercicio": anio, "hoy": hoy.isoformat()})
            obtenido_cal = {(f["modelo"], f["periodo"]): (f["vence"], f["estado"]) for f in cal.filas}
            avisos = s.consultar(u, "avisos", {"empresa": e, "hoy": hoy.isoformat()})
            obtenido_av = {(f["modelo"], f["periodo"].split("/")[0]): f["vence"] for f in avisos.filas}
            for clave in set(esperados) | set(obtenido_cal) | set(obtenido_av):
                vence = esperados.get(clave)
                if vence is None:
                    area.caso(False, f"[{semilla}] {hoy}: {clave} aparece y no corresponde a la empresa")
                    continue
                estado = "presentada" if clave in presentadas else ("vencida" if hoy > vence else "pendiente")
                debe_avisar = clave not in presentadas and (vence - hoy).days <= dias
                ok_cal = obtenido_cal.get(clave) == (vence.isoformat(), estado)
                ok_av = (obtenido_av.get(clave) == vence.isoformat()) if debe_avisar else (clave not in obtenido_av)
                area.caso(ok_cal and ok_av,
                          f"[{semilla}] {hoy} (antelación {dias}): {clave} vence {vence}, estado {estado}, "
                          f"aviso {'sí' if debe_avisar else 'no'}; obtenido calendario {obtenido_cal.get(clave)}, "
                          f"aviso {obtenido_av.get(clave)}")
        conn.close()
