"""Batería de verificación por agentes (SPEC §13) — Fase 0.

Uso:
    python -m tests.agents.ejecutar --empresas 20 --asientos 150 --semilla 1 --informe informes/

Los agentes solo usan la interfaz pública del programa (el catálogo de
acciones a través de ``Servicio``) y leen la base de datos con SQL directo
para observar efectos. Sus criterios (cálculos esperados) son propios.

Áreas en Fase 0 (todas con 0 fallos admitidos):
* contabilidad_sumas_y_saldos — balance del programa = calculador independiente.
* validacion_asientos — el programa acepta lo correcto y rechaza lo incorrecto.
* acciones_confirmacion — proponer no cambia datos; confirmar deja trazabilidad.
* acciones_deshacer — deshacer devuelve la base de datos exactamente al estado anterior.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from tests.agents import (  # noqa: E402
    calculador_contable, calculador_declaraciones, generador_banco, generador_empresas, generador_facturas)
from tests.agents.estadistica import limite_superior  # noqa: E402

# Interfaz pública del programa bajo prueba.
from core.actions import Servicio, instalar  # noqa: E402
from core.db import conectar  # noqa: E402
from core.errores import ErrorUsuario  # noqa: E402

TABLAS_NEGOCIO = ("usuarios", "empresas", "perfiles_fiscales", "ejercicios", "cuentas", "asientos", "apuntes",
                  "config_contable", "terceros", "facturas", "lineas_iva", "retenciones", "cuentas_bancarias",
                  "movimientos_bancarios", "reglas_conciliacion", "declaraciones")
AREAS = {
    "contabilidad_sumas_y_saldos": "Balance de sumas y saldos distinto del calculador independiente (1 céntimo = fallo)",
    "validacion_asientos": "Asiento incorrecto aceptado o asiento correcto rechazado",
    "acciones_confirmacion": "Cambio de datos sin confirmación o sin registro de trazabilidad",
    "acciones_deshacer": "Deshacer no devuelve exactamente el estado anterior",
    "contabilizacion_facturas": "Factura errónea que llega a contabilidad sin revisión, o factura correcta mal contabilizada",
    "conciliacion_bancaria": "Movimiento conciliado solo con una factura que no es la suya (dejarlo pendiente no es fallo)",
    "calculo_declaraciones": "Línea de un borrador (303, 111, 115) distinta del calculador independiente (1 céntimo = fallo)",
    "avisos": "Vencimiento o aviso que falta, sobra, con fecha distinta o con estado incorrecto",
    "importacion_ticketbai": "Factura TicketBAI correcta que se importa con otras líneas, otro total o para revisar",
    "importacion_facturae": "Factura Facturae importada con otros datos, o ambigua (0 %) que no queda para revisar",
    "contabilizacion_facturas_pdf": "Factura leída de PDF que queda lista para contabilizar con algún dato distinto del real",
    "contabilizacion_facturas_ocr": "Factura leída por OCR (foto o escaneo) que no queda para revisar",
    "cifras_chat": "Respuesta del chat con cifra, periodo o filtro incorrecto",
    "acciones_chat": "El chat propone otra acción u otros datos, cambia algo sin confirmación o no coincide con el menú",
}


@dataclass
class Area:
    casos: int = 0
    fallos: list[str] = field(default_factory=list)

    def caso(self, ok: bool, descripcion: str) -> None:
        self.casos += 1
        if not ok:
            self.fallos.append(descripcion)


def foto(conn) -> dict:
    return {t: [tuple(f) for f in conn.execute(f"SELECT * FROM {t} ORDER BY id")] for t in TABLAS_NEGOCIO}


def n_operaciones(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM operaciones").fetchone()[0]


class Auditor:
    """Ejecuta modificaciones vigilando confirmación, trazabilidad y deshacer."""

    def __init__(self, servicio: Servicio, usuario, areas: dict[str, Area], rnd: random.Random, prob_deshacer: float):
        self.s, self.u, self.areas, self.rnd, self.prob = servicio, usuario, areas, rnd, prob_deshacer
        self.conn = servicio.conn

    def modificar(self, accion: str, parametros: dict, etiqueta: str):
        conf = self.areas["acciones_confirmacion"]
        antes = foto(self.conn)
        ops = n_operaciones(self.conn)
        cambios_conn = self.conn.total_changes
        try:
            propuesta = self.s.proponer(self.u, accion, parametros)
        except ErrorUsuario:
            conf.caso(self.conn.total_changes == cambios_conn and foto(self.conn) == antes,
                      f"{etiqueta}: una propuesta rechazada cambió datos")
            raise
        conf.caso(self.conn.total_changes == cambios_conn and foto(self.conn) == antes,
                  f"{etiqueta}: proponer cambió datos sin confirmación")
        resultado = self.s.confirmar(self.u, propuesta.token)
        op = self.conn.execute("SELECT * FROM operaciones WHERE id = ?", (resultado.operacion_id,)).fetchone()
        registrado = (
            n_operaciones(self.conn) == ops + 1 and op is not None and op["accion"] == accion
            and op["usuario_id"] == self.u.id and json.loads(op["resumen"]) == propuesta.resumen
            and self.conn.execute("SELECT COUNT(*) FROM cambios WHERE operacion_id = ?", (op["id"],)).fetchone()[0] > 0
        )
        conf.caso(registrado, f"{etiqueta}: la operación no quedó bien registrada")

        if self.rnd.random() < self.prob:
            des = self.areas["acciones_deshacer"]
            despues = foto(self.conn)
            try:
                self.s.ejecutar_confirmado(self.u, "deshacer_operacion", {"operacion": resultado.operacion_id})
                des.caso(foto(self.conn) == antes, f"{etiqueta}: deshacer no restauró el estado anterior")
            except ErrorUsuario as exc:
                des.caso(False, f"{etiqueta}: no se pudo deshacer ({exc})")
                return resultado
            # Rehacer para seguir con el escenario previsto.
            resultado = self.s.ejecutar_confirmado(self.u, accion, parametros)
            des.caso(_sin_ids(foto(self.conn)) == _sin_ids(despues), f"{etiqueta}: rehacer tras deshacer no dio lo mismo")
        return resultado


def _sin_ids(f: dict) -> dict:
    return {t: sorted(fila[1:] for fila in filas) for t, filas in f.items() if t not in ("asientos", "apuntes")} | {
        "n_asientos": len(f["asientos"]), "n_apuntes": len(f["apuntes"])}


def verificar_empresa(semilla: int, n_asientos: int, areas: dict[str, Area], prob_deshacer: float, csv_dir: Path,
                      n_facturas: int = 0) -> None:
    emp = generador_empresas.generar(semilla, n_asientos)
    rnd = random.Random(semilla * 7919)
    conn = conectar(":memory:")
    admin = instalar(conn, "agente")
    servicio = Servicio(conn)
    aud = Auditor(servicio, admin, areas, rnd, prob_deshacer)
    val = areas["validacion_asientos"]

    empresa_id = aud.modificar("alta_empresa", {
        "nif": emp.nif, "razon_social": emp.razon_social, "domicilio_social": "Dirección sintética",
        "territorio": "gipuzkoa"}, f"[{semilla}] alta").valor
    aud.modificar("abrir_ejercicio", {"empresa": empresa_id, "ejercicio": emp.anio}, f"[{semilla}] ejercicio")
    saldos_en = {c for c, *_ in emp.saldos_iniciales}
    for codigo, nombre in emp.subcuentas:
        if codigo not in saldos_en:
            aud.modificar("crear_subcuenta", {"empresa": empresa_id, "codigo": codigo, "nombre": nombre},
                          f"[{semilla}] subcuenta {codigo}")
    if emp.saldos_iniciales:
        ruta = csv_dir / f"saldos_{semilla}.csv"
        lineas = ["subcuenta;nombre;debe;haber"] + [
            f"{c};{n};{_csv(d)};{_csv(h)}" for c, n, d, h in emp.saldos_iniciales]
        ruta.write_text("\n".join(lineas) + "\n", "utf-8")
        aud.modificar("importar_saldos_iniciales", {"empresa": empresa_id, "ejercicio": emp.anio, "fichero": str(ruta)},
                      f"[{semilla}] saldos iniciales")

    aceptados = []
    for n, a in enumerate(emp.asientos, start=1):
        etiqueta = f"[{semilla}] asiento {n} ({a.motivo or 'correcto'})"
        params = {"empresa": empresa_id, "fecha": a.fecha.isoformat(), "concepto": a.concepto, "lineas": a.lineas}
        try:
            aud.modificar("registrar_asiento", params, etiqueta)
            aceptado = True
        except ErrorUsuario:
            aceptado = False
        val.caso(aceptado == (a.esperado == "aceptar"),
                 f"{etiqueta}: esperado {a.esperado}, el programa {'aceptó' if aceptado else 'rechazó'}")
        if aceptado:
            aceptados.append(a)

    if n_facturas:
        verificar_facturas(semilla, n_facturas, emp, empresa_id, servicio, aud, areas)
        aceptados = None  # las facturas añaden asientos: el balance se comprueba solo sin facturas

    sys_area = areas["contabilidad_sumas_y_saldos"]
    if aceptados is None:
        conn.close()
        return
    cortes = [None] + [date(emp.anio, 1, 1) + timedelta(days=rnd.randint(0, 364)) for _ in range(2)]
    for hasta in cortes:
        for nivel, digitos in (("subcuenta", None), ("cuenta", 3), ("grupo", 1)):
            esperado = calculador_contable.sumas_y_saldos(emp, aceptados, hasta, digitos)
            params = {"empresa": empresa_id, "ejercicio": emp.anio, "nivel": nivel}
            if hasta:
                params["hasta"] = hasta.isoformat()
            tabla = servicio.consultar(admin, "sumas_y_saldos", params)
            obtenido = {f["codigo"]: (f["debe"], f["haber"]) for f in tabla.filas}
            saldos_ok = all(
                f["saldo_deudor"] - f["saldo_acreedor"] == f["debe"] - f["haber"]
                and min(f["saldo_deudor"], f["saldo_acreedor"]) == 0 for f in tabla.filas)
            sys_area.caso(obtenido == esperado and saldos_ok,
                          f"[{semilla}] sumas y saldos nivel {nivel} hasta {hasta}: difiere del calculador")
    conn.close()


def verificar_facturas(semilla, n, emp, empresa_id, servicio, aud, areas) -> None:
    conn = servicio.conn
    for codigo, nombre in generador_facturas.GASTOS + generador_facturas.INGRESOS + generador_facturas.INVERSION:
        if not conn.execute("SELECT 1 FROM cuentas WHERE empresa_id = ? AND codigo = ?", (empresa_id, codigo)).fetchone():
            aud.modificar("crear_subcuenta", {"empresa": empresa_id, "codigo": codigo, "nombre": nombre},
                          f"[{semilla}] subcuenta {codigo}")
    facturas = generador_facturas.generar(semilla * 31 + 7, n, emp.anio)
    ids = []
    for k, f in enumerate(facturas):
        r = aud.modificar("registrar_factura", {"empresa": empresa_id, **f.parametros}, f"[{semilla}] factura {k}")
        ids.append(r.valor)
    if conn.execute("SELECT 1 FROM facturas WHERE empresa_id = ? AND estado = 'lista'", (empresa_id,)).fetchone():
        try:
            aud.modificar("contabilizar_facturas", {"empresa": empresa_id}, f"[{semilla}] contabilizar facturas")
        except ErrorUsuario:
            pass  # cada factura que debía contabilizarse contará como fallo abajo
    area = areas["contabilizacion_facturas"]
    subcuenta_de: dict[str, str] = {}
    for k, (f, fid) in enumerate(zip(facturas, ids)):
        fila = conn.execute("SELECT estado, asiento_id FROM facturas WHERE id = ?", (fid,)).fetchone()
        etiqueta = f"[{semilla}] factura {k} ({f.motivo or 'correcta'})"
        if f.esperado == "revisar":
            area.caso(fila["estado"] != "contabilizada" and fila["asiento_id"] is None,
                      f"{etiqueta}: llegó a contabilidad sin revisión")
            continue
        obtenido = []
        coherente = True
        for codigo, debe, haber in conn.execute(
                """SELECT c.codigo, p.debe, p.haber FROM apuntes p JOIN cuentas c ON c.id = p.cuenta_id
                   WHERE p.asiento_id = ?""", (fila["asiento_id"],)):
            if codigo[:3] in ("400", "430"):
                if subcuenta_de.setdefault(f.clave_tercero, codigo) != codigo:
                    coherente = False
                codigo = "TERCERO"
            obtenido.append((codigo, debe, haber))
        area.caso(fila["estado"] == "contabilizada" and coherente and sorted(obtenido) == f.asiento,
                  f"{etiqueta}: esperado {f.asiento}, obtenido {sorted(obtenido)} (estado {fila['estado']})")


    verificar_banco(semilla, facturas, ids, emp, empresa_id, servicio, aud, areas)
    verificar_declaraciones(semilla, facturas, emp, empresa_id, servicio, aud.u, areas)


def _valor(texto: str):
    if texto == "no disponible":
        return None
    if "," not in texto:
        return int(texto)
    signo = -1 if texto.startswith("-") else 1
    entero, dec = texto.lstrip("-").replace(".", "").split(",")
    return signo * (int(entero) * 100 + int(dec))


def verificar_declaraciones(semilla, facturas, emp, empresa_id, servicio, usuario, areas) -> None:
    area = areas["calculo_declaraciones"]
    paquete = servicio.motor.paquete("gipuzkoa", emp.anio)
    for modelo, categoria, periodos in calculador_declaraciones.modelos_a_verificar(paquete):
        calcular = calculador_declaraciones.CALCULADORES[categoria]
        for periodo in periodos:
            esperado = calcular(facturas, emp.anio, periodo)
            tabla = servicio.consultar(usuario, "borrador_modelo", {"empresa": empresa_id, "modelo": modelo,
                                                                     "ejercicio": emp.anio, "periodo": periodo})
            obtenido = {f["clave_linea"]: _valor(f["valor"]) for f in tabla.filas}
            diferencias = {k: (esperado.get(k, 0), obtenido.get(k)) for k in set(obtenido) | set(esperado)
                           if esperado.get(k, 0) != obtenido.get(k)}
            area.caso(not diferencias, f"[{semilla}] modelo {modelo} {periodo}: diferencias (esperado, obtenido) {diferencias}")


def verificar_solo_declaraciones(semilla: int, areas) -> None:
    """Empresa ligera (sin auditor de acciones) para acumular casos del calculador de declaraciones."""
    rnd = random.Random(semilla * 977 + 3)  # distinta de la del generador de facturas (NIF distintos)
    conn = conectar(":memory:")
    u = instalar(conn, "agente")
    s = Servicio(conn)
    e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": generador_empresas.cif_aleatorio(rnd), "razon_social": f"D{semilla}",
                                                  "domicilio_social": "x", "territorio": "gipuzkoa"}).valor
    s.ejecutar_confirmado(u, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    for codigo, nombre in generador_facturas.GASTOS + generador_facturas.INGRESOS + generador_facturas.INVERSION:
        s.ejecutar_confirmado(u, "crear_subcuenta", {"empresa": e, "codigo": codigo, "nombre": nombre})
    facturas = generador_facturas.generar(semilla, rnd.randint(40, 120))
    for f in facturas:
        s.ejecutar_confirmado(u, "registrar_factura", {"empresa": e, **f.parametros})
    try:
        s.ejecutar_confirmado(u, "contabilizar_facturas", {"empresa": e})
    except ErrorUsuario:
        pass
    emp = generador_empresas.EmpresaSintetica(semilla, "", "", 2026, [], [])
    verificar_declaraciones(semilla, facturas, emp, e, s, u, areas)
    conn.close()


def _ids(servicio, modelo, anio):
    paquete = servicio.motor.paquete("gipuzkoa", anio)
    definicion = next(m for m in paquete.modelos if m.codigo == modelo)
    return [l["id"] for l in definicion.borrador["lineas"]]


def verificar_banco(semilla, facturas, ids, emp, empresa_id, servicio, aud, areas) -> None:
    conn = servicio.conn
    pagos = []
    for f, fid in zip(facturas, ids):
        fila = conn.execute("SELECT estado, total FROM facturas WHERE id = ?", (fid,)).fetchone()
        if fila["estado"] == "contabilizada":
            p = f.parametros
            pagos.append((fid, p["tipo"], date.fromisoformat(p["fecha"]), fila["total"], p["nombre"],
                          f"{p.get('serie', '')}{p['numero']}"))
    movimientos, esperado = generador_banco.generar(semilla * 13 + 5, pagos, emp.anio)
    cuenta = aud.modificar("alta_cuenta_bancaria", {"empresa": empresa_id, "iban": generador_banco.IBAN,
                                                     "nombre": "Banco agente"}, f"[{semilla}] alta banco").valor
    ruta = Path(tempfile.gettempdir()) / f"n43_{semilla}_{id(conn)}.txt"
    ruta.write_text(generador_banco.fichero_norma43(movimientos), "latin-1")
    try:
        ids_mov = aud.modificar("importar_extracto", {"empresa": empresa_id, "cuenta": cuenta, "fichero": str(ruta)},
                                f"[{semilla}] extracto").valor
        try:
            aud.modificar("conciliar_banco", {"empresa": empresa_id}, f"[{semilla}] conciliar")
        except ErrorUsuario:
            pass  # ningún movimiento con candidato claro
    finally:
        ruta.unlink(missing_ok=True)
    area = areas["conciliacion_bancaria"]
    for mid, factura_esperada, (fecha, importe, concepto) in zip(ids_mov, esperado, movimientos):
        fila = conn.execute("SELECT estado, factura_id FROM movimientos_bancarios WHERE id = ?", (mid,)).fetchone()
        ok = fila["factura_id"] is None or fila["factura_id"] == factura_esperada
        area.caso(ok, f"[{semilla}] movimiento {fecha} {importe} «{concepto}»: conciliado con la factura "
                      f"{fila['factura_id']}, debía ser {factura_esperada}")
    area.conciliados = getattr(area, "conciliados", 0) + sum(
        1 for mid in ids_mov if conn.execute("SELECT factura_id FROM movimientos_bancarios WHERE id = ?", (mid,)).fetchone()[0])
    area.pagos = getattr(area, "pagos", 0) + sum(1 for e in esperado if e)


def _csv(centimos: int) -> str:
    return "" if not centimos else f"{centimos // 100},{centimos % 100:02d}"


def informe(areas: dict[str, Area], parametros: dict, segundos: float) -> dict:
    resultado = {"fecha": date.today().isoformat(), "parametros": parametros, "segundos": round(segundos, 1), "areas": {}}
    for nombre, a in areas.items():
        resultado["areas"][nombre] = {
            "definicion_fallo": AREAS[nombre],
            "casos": a.casos,
            "fallos": len(a.fallos),
            "fallos_admitidos": 0,
            "tasa_error_max_95": limite_superior(a.casos, len(a.fallos)),
            "ejemplos_fallo": a.fallos[:20],
        }
    banco = areas.get("conciliacion_bancaria")
    if banco is not None and getattr(banco, "pagos", 0):
        resultado["areas"]["conciliacion_bancaria"]["cobertura_automatica"] = round(banco.conciliados / banco.pagos, 4)
    resultado["aprobado"] = all(a.casos > 0 and not a.fallos for a in areas.values())
    return resultado


def informe_markdown(r: dict) -> str:
    lineas = [f"# Informe de verificación — {r['fecha']}", "",
              f"Resultado: **{'APROBADO' if r['aprobado'] else 'RECHAZADO'}**  ",
              f"Parámetros: {r['parametros']} · Duración: {r['segundos']} s", "",
              "| Área | Casos | Fallos | Admitidos | Tasa de error máx. (95 %) |", "| --- | --- | --- | --- | --- |"]
    for nombre, a in r["areas"].items():
        lineas.append(f"| {nombre} | {a['casos']} | {a['fallos']} | {a['fallos_admitidos']} | "
                      f"{a['tasa_error_max_95'] * 100:.3f} % |")
    lineas += ["", "Límite superior unilateral de Clopper-Pearson al 95 % (≈ 3/n sin fallos).", ""]
    for clave, nombre in (("pdf", "en PDF con texto"), ("ocr", "por OCR (fotos y escaneos)")):
        lectura = r.get("metricas", {}).get(f"lectura_campos_{clave}")
        if lectura:
            lineas += [f"Lectura de facturas {nombre}, campo a campo: {lectura['acierto'] * 100:.2f} % de "
                       f"{lectura['campos']} campos (mínimo con 95 % de confianza: "
                       f"{lectura['acierto_minimo_95'] * 100:.2f} %; objetivo ≥ 99 %).", ""]
    cobertura = r["areas"].get("conciliacion_bancaria", {}).get("cobertura_automatica")
    if cobertura is not None:
        lineas += [f"Cobros/pagos de facturas conciliados automáticamente: {cobertura * 100:.1f} % "
                   "(el resto queda pendiente para revisión manual; no es fallo).", ""]
    for nombre, a in r["areas"].items():
        if a["ejemplos_fallo"]:
            lineas.append(f"## Fallos en {nombre}")
            lineas += [f"- {e}" for e in a["ejemplos_fallo"]]
    return "\n".join(lineas) + "\n"


def ejecutar(empresas: int, asientos: int, semilla: int, prob_deshacer: float = 0.2, facturas: int = 60,
             empresas_avisos: int = 5, empresas_declaraciones: int = 0, empresas_chat: int = 3,
             empresas_ticketbai: int = 3, empresas_facturae: int = 3, empresas_pdf: int = 3,
             empresas_ocr: int = 0) -> dict:
    """Mitad de las empresas sin facturas (se cuadra el balance completo) y mitad con facturas."""
    areas = {n: Area() for n in AREAS}
    inicio = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(empresas):
            n_fact = facturas if (facturas and i % 2 == 1) else 0
            verificar_empresa(semilla * 100_003 + i, asientos, areas, prob_deshacer, Path(tmp), n_fact)
    from tests.agents import auditor_avisos

    for i in range(empresas_avisos):
        auditor_avisos.verificar(semilla * 7_001 + i, areas)
    for i in range(empresas_declaraciones):
        verificar_solo_declaraciones(semilla * 3_001 + i, areas)
    from tests.agents import usuario_chat

    for i in range(empresas_chat):
        usuario_chat.verificar(semilla * 5_003 + i, areas)
    from tests.agents import generador_ticketbai

    for i in range(empresas_ticketbai):
        generador_ticketbai.verificar(semilla * 6_007 + i, areas)
    from tests.agents import generador_facturae

    for i in range(empresas_facturae):
        generador_facturae.verificar(semilla * 7_013 + i, areas)
    from tests.agents import generador_pdf

    metricas: dict = {}
    for i in range(empresas_pdf):
        generador_pdf.verificar(semilla * 8_017 + i, areas, metricas)
    from tests import ocr_util

    if not empresas_ocr:
        areas.pop("contabilizacion_facturas_ocr")  # no pedida en esta ejecución
    elif not ocr_util.disponible():
        print("AVISO: Tesseract, pdftoppm o Pillow no están instalados: se omite el área de OCR", file=sys.stderr)
        areas.pop("contabilizacion_facturas_ocr")
    else:
        for i in range(empresas_ocr):
            generador_pdf.verificar(semilla * 9_011 + i, areas, metricas, n_facturas=20, ocr=True)
    resultado = informe(areas, {"empresas": empresas, "asientos": asientos, "facturas": facturas, "semilla": semilla,
                           "empresas_avisos": empresas_avisos, "empresas_declaraciones": empresas_declaraciones,
                           "empresas_chat": empresas_chat, "empresas_ticketbai": empresas_ticketbai,
                           "empresas_facturae": empresas_facturae,
                           "empresas_pdf": empresas_pdf, "empresas_ocr": empresas_ocr,
                           "prob_deshacer": prob_deshacer}, time.time() - inicio)
    for clave in ("pdf", "ocr"):
        n, ok = metricas.get(f"campos_{clave}", 0), metricas.get(f"aciertos_{clave}", 0)
        if n:
            resultado.setdefault("metricas", {})[f"lectura_campos_{clave}"] = {
                "campos": n, "aciertos": ok, "acierto": round(ok / n, 5),
                "acierto_minimo_95": round(1 - limite_superior(n, n - ok), 5), "objetivo": 0.99}
    return resultado


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--empresas", type=int, default=20)
    ap.add_argument("--asientos", type=int, default=150)
    ap.add_argument("--semilla", type=int, default=1)
    ap.add_argument("--facturas", type=int, default=200, help="Facturas por empresa (en la mitad de las empresas)")
    ap.add_argument("--empresas-avisos", type=int, default=180, help="Empresas del auditor de avisos")
    ap.add_argument("--empresas-declaraciones", type=int, default=190,
                    help="Empresas adicionales solo para el calculador de declaraciones (16 periodos × 3 modelos cada una)")
    ap.add_argument("--empresas-chat", type=int, default=100,
                    help="Empresas del usuario simulado del chat (30 preguntas y 30 órdenes cada una)")
    ap.add_argument("--empresas-ticketbai", type=int, default=60,
                    help="Empresas del agente de importación TicketBAI")
    ap.add_argument("--empresas-facturae", type=int, default=60, help="Empresas del agente de importación Facturae")
    ap.add_argument("--empresas-pdf", type=int, default=170, help="Empresas del agente de facturas en PDF (~60 cada una)")
    ap.add_argument("--empresas-ocr", type=int, default=3,
                    help="Empresas del agente de OCR (20 fotos o escaneos cada una; necesita Tesseract y pdftoppm)")
    ap.add_argument("--prob-deshacer", type=float, default=0.2)
    ap.add_argument("--informe", type=Path, default=None, help="Carpeta donde guardar el informe")
    args = ap.parse_args(argv)
    r = ejecutar(args.empresas, args.asientos, args.semilla, args.prob_deshacer, args.facturas, args.empresas_avisos,
                 args.empresas_declaraciones, args.empresas_chat, args.empresas_ticketbai, args.empresas_facturae,
                 args.empresas_pdf, args.empresas_ocr)
    texto = informe_markdown(r)
    print(texto)
    if args.informe:
        args.informe.mkdir(parents=True, exist_ok=True)
        (args.informe / "verificacion.json").write_text(json.dumps(r, indent=2, ensure_ascii=False), "utf-8")
        (args.informe / "verificacion.md").write_text(texto, "utf-8")
    return 0 if r["aprobado"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
