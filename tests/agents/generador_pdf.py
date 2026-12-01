"""Agente: facturas recibidas en PDF de muchos formatos, con ruido y errores a propósito (SPEC §13).

Independiente del código de producción: escribe los PDF con tests/pdf_util.py y calcula él
mismo la verdad de cada factura.

* contabilizacion_facturas_pdf (0 fallos): ninguna factura llega a «lista para contabilizar»
  con un dato distinto del real (NIF, número, fecha, total, bases, tipos, cuotas, retención).
* lectura_campos_pdf (métrica, objetivo ≥ 99 %): campos bien leídos en las facturas registradas.
"""

from __future__ import annotations

import hashlib
import io
import random
import tempfile
import zipfile
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from core.actions import Servicio, instalar
from core.db import conectar
from core.errores import ErrorUsuario
from tests.agents.generador_empresas import cif_aleatorio
from tests.pdf_util import pdf

FORMATOS = ("tabla", "etiquetas", "euskera", "ingles", "tbai")
ERRORES = ("total_erroneo", "cuota_erronea", "ilegible", "otra_empresa", "numero_raro", "nif_erroneo")
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _cuota(base: int, pct: int) -> int:
    return int((Decimal(base) * pct / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _es(c: int) -> str:
    entero, dec = divmod(abs(c), 100)
    return f"{'-' if c < 0 else ''}{entero:,}".replace(",", ".") + f",{dec:02d}"


class Proveedor:
    def __init__(self, rnd: random.Random, i: int):
        self.nif = cif_aleatorio(rnd)
        self.nombre = rnd.choice(["Talleres", "Suministros", "Asesoría", "Transportes", "Gráficas", "Iturria"]) + \
            f" {rnd.choice(['Norte', 'Bidasoa', 'Urola', 'Goierri', 'Txingudi'])} {i} S.L."
        self.formato = rnd.choice(FORMATOS)
        self.estilo_numero = rnd.choice(["A-{a}/{n:04d}", "F{a2}-{n:03d}", "{a}{n:06d}", "FV {n}"])
        self.retencion = rnd.choice([None, None, None, ("actividades_economicas", 15), ("arrendamiento", 19)])
        self.contador = rnd.randint(1, 500)

    def numero(self, fecha: date) -> str:
        self.contador += 1
        return self.estilo_numero.format(a=fecha.year, a2=str(fecha.year)[2:], n=self.contador)


class FacturaPDF:
    def __init__(self, proveedor, numero, fecha, lineas, retencion, total, error=None):
        self.proveedor, self.numero, self.fecha = proveedor, numero, fecha
        self.lineas, self.retencion, self.total, self.error = lineas, retencion, total, error


def generar(rnd: random.Random, proveedores, n: int, anio: int = 2026) -> list[FacturaPDF]:
    facturas = []
    for _ in range(n):
        p = rnd.choice(proveedores)
        fecha = date(anio, 1, 1) + timedelta(days=rnd.randint(0, 360))
        lineas = []
        for pct in rnd.sample([4, 10, 21], rnd.choice([1, 1, 1, 2])):
            base = rnd.randint(1_000, 900_000)
            lineas.append((base, pct * 100, _cuota(base, pct)))
        retencion = None
        if p.retencion:
            base_ret = sum(b for b, _, _ in lineas)
            retencion = (p.retencion[0], base_ret, p.retencion[1] * 100, _cuota(base_ret, p.retencion[1]))
        total = sum(b + c for b, _, c in lineas) - (retencion[3] if retencion else 0)
        facturas.append(FacturaPDF(p, p.numero(fecha), fecha, lineas, retencion, total))
    return sorted(facturas, key=lambda f: f.fecha)


def _fecha_txt(f: date, formato: str, rnd: random.Random) -> str:
    if formato == "euskera":
        return f.strftime("%Y/%m/%d")
    return rnd.choice([f.strftime("%d/%m/%Y"), f.strftime("%d-%m-%Y"), f"{f.day} de {MESES[f.month - 1]} de {f.year}"])


def renderizar(f: FacturaPDF, nif_empresa: str, rnd: random.Random) -> bytes:
    p = f.proveedor
    if f.error == "ilegible":
        return pdf([(50, 800, "")])
    nif_prov = p.nif if f.error != "nif_erroneo" else p.nif[:-1] + str((int(p.nif[-1]) + 1) % 10)
    cliente = nif_empresa if f.error != "otra_empresa" else cif_aleatorio(rnd)
    numero = f.numero if f.error != "numero_raro" else f"X{f.numero}-B"
    lineas = list(f.lineas)
    total = f.total + (rnd.randint(1, 500) if f.error == "total_erroneo" else 0)
    if f.error == "cuota_erronea":
        b, t, c = lineas[0]
        lineas[0] = (b, t, c + rnd.randint(3, 900))
    y = 800
    salida = []

    def linea(texto, x=50):
        nonlocal y
        salida.append((x, y, texto))
        y -= 15

    fecha = _fecha_txt(f.fecha, p.formato, rnd)
    eus = p.formato == "euskera"
    eng = p.formato == "ingles"
    linea(f"{p.nombre.upper()}   " + ("IFZ / CIF: " if eus else "VAT ID: " if eng else "CIF: ") +
          rnd.choice([nif_prov, f"{nif_prov[0]}-{nif_prov[1:]}", f"ES{nif_prov}"]))
    linea(f"Pol. Ind. {rnd.randint(1, 40)} - 20{rnd.randint(100, 999)} Gipuzkoa   Tel. 943 {rnd.randint(100000, 999999)}")
    linea(("Bezeroa / Cliente: " if eus else "Customer: " if eng else "Cliente: ") + f"Empresa cliente - NIF {cliente}")
    etiqueta_num = {"euskera": "Faktura zk. / Factura nº: ", "ingles": "Invoice No.: "}.get(
        p.formato, rnd.choice(["Factura nº: ", "Nº factura: ", "Número de factura: ", "FACTURA Nº "]))
    etiqueta_fecha = {"euskera": "Data / Fecha: ", "ingles": "Date: "}.get(p.formato, rnd.choice(["Fecha: ", "Fecha factura: "]))
    linea(etiqueta_num + numero)
    linea(etiqueta_fecha + fecha)
    if rnd.random() < 0.5:
        otra = f.fecha - timedelta(days=rnd.randint(1, 20))
        linea(f"Pedido nº P-{rnd.randint(100, 9999)} del {otra.strftime('%d/%m/%Y')}")
    linea(("Concepto" if not eng else "Description") + "                         Importe")
    for b, t, c in lineas:
        cantidad = rnd.randint(1, 5)
        linea(f"Artículo {rnd.randint(1, 999)}   {cantidad} ud   {_es(b)}")
    if p.formato in ("tabla", "tbai", "euskera"):
        cab = "Zerga-oinarria / Base   BEZ / IVA   Kuota" if eus else "Base imponible      IVA %      Cuota"
        linea(cab)
        for b, t, c in lineas:
            linea(f"{_es(b)}            {t // 100},00 %          {_es(c)}")
    else:
        for b, t, c in lineas:
            if eng:
                linea(f"Taxable base: {_es(b)}    VAT {t // 100}%: {_es(c)}")
            else:
                linea(f"Base imponible: {_es(b)}")
                linea(f"IVA ({t // 100} %): {_es(c)}")
    if f.retencion:
        clave, base_r, t_r, c_r = f.retencion
        etiqueta = "Atxikipena / Retención IRPF" if eus else "Withholding tax" if eng else "Retención IRPF"
        linea(f"{etiqueta} {t_r // 100} %:   -{_es(c_r)}")
    etiqueta_total = {"euskera": "GUZTIRA / TOTAL: ", "ingles": "TOTAL AMOUNT DUE: "}.get(
        p.formato, rnd.choice(["TOTAL FACTURA: ", "Total a pagar: ", "TOTAL: "]))
    linea(etiqueta_total + _es(total) + " €")
    if rnd.random() < 0.6:
        linea(("Vencimiento: " if not eng else "Due date: ") + (f.fecha + timedelta(days=30)).strftime("%d/%m/%Y"))
    linea(f"IBAN ES91 2100 0418 {rnd.randint(1000, 9999)} {rnd.randint(1000, 9999)} {rnd.randint(1000, 9999)}")
    if p.formato == "tbai":
        linea(f"TBAI-{nif_prov}-{f.fecha.strftime('%d%m%y')}-{rnd.randrange(10**12):013d}-{rnd.randint(100, 999)}")
    return pdf(salida, comprimir=rnd.random() < 0.7)


def _correcta(fila, lineas, rets, f: FacturaPDF) -> dict[str, bool]:
    return {
        "nif": fila["nif"] == f.proveedor.nif,
        "numero": fila["numero"] == f.numero,
        "fecha": fila["fecha_expedicion"] == f.fecha.isoformat(),
        "total": fila["total"] == f.total,
        "iva": sorted(lineas) == sorted(f.lineas),
        # El tipo de retención (actividades/arrendamiento) no figura en el PDF: se mide el importe.
        "retencion": [r[1:] for r in rets] == ([(f.retencion[1], f.retencion[3])] if f.retencion else []),
    }


def _documento(f, nif_empresa, rnd, ocr: bool) -> bytes:
    """PDF con texto o, en modo OCR, foto (JPEG) o PDF escaneado de esa misma factura."""
    contenido = renderizar(f, nif_empresa, rnd)
    if not ocr:
        return contenido
    from tests import ocr_util

    if f.error == "ilegible":
        contenido = renderizar(FacturaPDF(f.proveedor, f.numero, f.fecha, f.lineas, f.retencion, f.total), nif_empresa, rnd)
    imagen = ocr_util.foto(ocr_util.rasterizar(contenido), rnd, "mala" if f.error == "ilegible" else "normal")
    return imagen if rnd.random() < 0.5 else ocr_util.pdf_escaneado(imagen)


def _leer(s, u, e, facturas, nif_empresa, rnd, ocr=False):
    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / "pdf.zip"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            for k, f in enumerate(facturas):
                contenido = _documento(f, nif_empresa, rnd, ocr)
                f.huella = hashlib.sha256(contenido).hexdigest()[:16]  # para localizar lo registrado desde este PDF
                extension = "jpg" if contenido[:2] == b"\xff\xd8" else "pdf"
                z.writestr(f"f{k}.{extension}", contenido)
        ruta.write_bytes(buffer.getvalue())
        try:
            s.ejecutar_confirmado(u, "leer_facturas", {"empresa": e, "fichero": str(ruta), "contrapartida": "6000001"})
        except ErrorUsuario:
            pass  # ninguna legible


def _registrada(conn, f: FacturaPDF):
    """La factura registrada a partir de este PDF (por la huella del documento, sea cual sea lo leído)."""
    return conn.execute(
        """SELECT f.id, f.estado, f.numero, f.fecha_expedicion, f.total, t.nif FROM facturas f
           JOIN terceros t ON t.id = f.tercero_id WHERE f.documento = ?""", (f.huella,)).fetchone()


def verificar(semilla: int, areas, metricas: dict, n_facturas: int = 60, ocr: bool = False) -> None:
    """``ocr``: las facturas se envían como fotos o PDF escaneados (más lento: menos facturas)."""
    rnd = random.Random(semilla)
    conn = conectar(":memory:")
    s = Servicio(conn)
    u = instalar(conn, "agente")
    nif_empresa = cif_aleatorio(random.Random(semilla * 11 + 3))
    e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": nif_empresa, "razon_social": f"PDF {semilla}",
                                                  "domicilio_social": "x", "territorio": "gipuzkoa"}).valor
    s.ejecutar_confirmado(u, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    s.ejecutar_confirmado(u, "crear_subcuenta", {"empresa": e, "codigo": "6000001", "nombre": "Compras"})
    proveedores = [Proveedor(rnd, i) for i in range(rnd.randint(3, 7))]
    facturas = generar(rnd, proveedores, n_facturas)
    primeras = {}
    for f in facturas:
        primeras.setdefault(f.proveedor.nif, f)
    resto = [f for f in facturas if f not in primeras.values()]
    for f in resto:
        if rnd.random() < 0.15:
            f.error = rnd.choice(ERRORES)
    area = areas["contabilizacion_facturas_ocr" if ocr else "contabilizacion_facturas_pdf"]
    clave_metrica = "ocr" if ocr else "pdf"

    # 1) Primeras facturas de cada proveedor: deben quedar para revisar; la persona las revisa.
    _leer(s, u, e, list(primeras.values()), nif_empresa, rnd, ocr)
    for f in primeras.values():
        fila = _registrada(conn, f)
        if fila is None:
            continue  # no leída: la persona la registra a mano (no afecta al área)
        area.caso(fila["estado"] == "revisar", f"[{semilla}] primera factura de {f.proveedor.nombre} no quedó para revisar")
        ok = _comprobar(conn, fila, f, metricas, clave_metrica)
        if all(ok.values()):
            s.ejecutar_confirmado(u, "revisar_factura", {"empresa": e, "factura": fila["id"]})
        else:  # la persona corrige: elimina la lectura y la registra bien a mano
            s.ejecutar_confirmado(u, "anular_factura", {"empresa": e, "factura": fila["id"]})
            _registrar_a_mano(s, u, e, f)

    # 2) Resto, con errores a propósito: nada erróneo puede quedar «lista».
    _leer(s, u, e, resto, nif_empresa, rnd, ocr)
    for f in resto:
        fila = _registrada(conn, f)
        if fila is None:
            area.caso(True, "")  # no leída: nunca llega a contabilidad
            continue
        ok = _comprobar(conn, fila, f, metricas, clave_metrica)
        if ocr:  # lo leído por OCR nunca queda listo sin revisión
            area.caso(fila["estado"] == "revisar", f"[{semilla}] {f.proveedor.nombre} {f.numero} leída por OCR "
                                                   f"quedó en estado {fila['estado']}")
        elif fila["estado"] == "lista":
            area.caso(all(ok.values()) and f.error is None,
                      f"[{semilla}] {f.proveedor.nombre} {f.numero} ({f.error or 'correcta'}, formato "
                      f"{f.proveedor.formato}): lista con datos distintos: {[k for k, v in ok.items() if not v]}")
        else:
            area.caso(True, "")
    conn.close()


def _comprobar(conn, fila, f, metricas, clave: str = "pdf") -> dict[str, bool]:
    lineas = [tuple(l) for l in conn.execute("SELECT base, tipo_iva, cuota FROM lineas_iva WHERE factura_id = ?",
                                             (fila["id"],))]
    rets = [tuple(r) for r in conn.execute("SELECT clave, base, cuota FROM retenciones WHERE factura_id = ?",
                                           (fila["id"],))]
    ok = _correcta(fila, lineas, rets, f)
    ok_clave = rets[:1] == ([(f.retencion[0], f.retencion[1], f.retencion[3])] if f.retencion else [])
    if f.error is None:  # métrica de lectura: solo datos que están en el documento
        metricas[f"campos_{clave}"] = metricas.get(f"campos_{clave}", 0) + len(ok)
        metricas[f"aciertos_{clave}"] = metricas.get(f"aciertos_{clave}", 0) + sum(ok.values())
    return {**ok, "clave_retencion": ok_clave}


def _registrar_a_mano(s, u, e, f: FacturaPDF) -> None:
    params = {"empresa": e, "tipo": "recibida", "nif": f.proveedor.nif, "nombre": f.proveedor.nombre,
              "numero": f.numero, "fecha": f.fecha.isoformat(), "total": _es(f.total), "contrapartida": "6000001",
              "lineas_iva": [{"clave": "sujeta", "base": _es(b), "tipo_iva": str(t // 100), "cuota": _es(c)}
                             for b, t, c in f.lineas]}
    if f.retencion:
        clave, base, tipo, cuota = f.retencion
        params["retenciones"] = [{"clave": clave, "base": _es(base), "tipo": str(tipo // 100), "cuota": _es(cuota)}]
    try:
        r = s.ejecutar_confirmado(u, "registrar_factura", params)
        if s.conn.execute("SELECT estado FROM facturas WHERE id = ?", (r.valor,)).fetchone()[0] == "revisar":
            s.ejecutar_confirmado(u, "revisar_factura", {"empresa": e, "factura": r.valor})
    except ErrorUsuario:
        pass
