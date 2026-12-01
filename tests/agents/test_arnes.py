"""El arnés debe aprobar el programa correcto y SUSPENDER versiones con fallos inyectados."""

import pytest

from core import accounting
from tests.agents import ejecutar
from tests.agents.estadistica import limite_superior


def test_estadistica():
    assert abs(limite_superior(3000, 0) - 0.000998) < 1e-5  # ≈ 3/n
    assert limite_superior(100, 0) < limite_superior(100, 1) < limite_superior(100, 5)
    assert abs(limite_superior(10, 1) - 0.3942) < 1e-3     # valor de tabla Clopper-Pearson


def test_programa_correcto_aprueba():
    r = ejecutar.ejecutar(empresas=4, asientos=80, semilla=7)
    assert r["aprobado"], r


def test_detecta_error_de_un_centimo(monkeypatch):
    original = accounting.sumas_y_saldos

    def erroneo(*a, **k):
        filas = original(*a, **k)
        if filas:
            filas[-1]["haber"] += 1
        return filas

    monkeypatch.setattr(accounting, "sumas_y_saldos", erroneo)
    r = ejecutar.ejecutar(empresas=2, asientos=30, semilla=3)
    assert not r["aprobado"]
    assert r["areas"]["contabilidad_sumas_y_saldos"]["fallos"] > 0


def test_detecta_asiento_descuadrado_aceptado(monkeypatch):
    original = accounting.validar_asiento

    def permisivo(conn, empresa_id, fecha, concepto, lineas, *a, **k):
        debe = sum(l.debe for l in lineas)
        haber = sum(l.haber for l in lineas)
        if debe != haber and len(lineas) >= 2:
            ultimo = lineas[-1]
            lado = "debe" if ultimo.debe else "haber"
            ajuste = haber - debe if lado == "debe" else debe - haber
            nuevo = accounting.Linea(ultimo.subcuenta, ultimo.debe + (ajuste if lado == "debe" else 0),
                                     ultimo.haber + (ajuste if lado == "haber" else 0), ultimo.concepto)
            if nuevo.debe > 0 or nuevo.haber > 0:
                lineas = lineas[:-1] + [nuevo]
        return original(conn, empresa_id, fecha, concepto, lineas, *a, **k)

    monkeypatch.setattr(accounting, "validar_asiento", permisivo)
    r = ejecutar.ejecutar(empresas=3, asientos=60, semilla=5)
    assert r["areas"]["validacion_asientos"]["fallos"] > 0


def test_detecta_cambio_sin_confirmacion():
    from core.actions import catalogo

    accion = catalogo.CATALOGO.obtener("crear_subcuenta")
    original = accion.validar

    def validar_con_escritura(ctx, p):
        plan = original(ctx, p)
        # Un fallo grave: escribir durante la propuesta. Los disparadores lo impiden.
        ctx.conn.execute("UPDATE usuarios SET activo = 1")
        return plan

    object.__setattr__(accion, "validar", validar_con_escritura)
    try:
        with pytest.raises(Exception, match="acción confirmada"):
            ejecutar.ejecutar(empresas=1, asientos=5, semilla=1)
    finally:
        object.__setattr__(accion, "validar", original)


def test_detecta_factura_dudosa_contabilizada(monkeypatch):
    from core import invoices

    original = invoices.validar_factura

    def sin_control_nif(*a, **k):
        fv = original(*a, **k)
        motivos = tuple(m for m in fv.motivos if "NIF" not in m)
        return invoices.FacturaValidada(fv.datos, fv.nif, fv.tercero_id, fv.contrapartida, motivos)

    monkeypatch.setattr(invoices, "validar_factura", sin_control_nif)
    r = ejecutar.ejecutar(empresas=4, asientos=10, semilla=2, facturas=150)
    assert r["areas"]["contabilizacion_facturas"]["fallos"] > 0
    assert any("NIF" in e for e in r["areas"]["contabilizacion_facturas"]["ejemplos_fallo"])


def test_detecta_conciliacion_con_factura_equivocada(monkeypatch):
    from core import banking

    def temeraria(conn, empresa_id, mov, cuenta, reglas, excluidas):
        posibles = [f for f in banking.facturas_candidatas(conn, empresa_id, mov) if f["id"] not in excluidas]
        if not posibles:
            return None
        f = posibles[-1]  # elige sin comprobar que sea la única ni mirar el concepto
        columna = "subcuenta_cliente" if f["tipo"] == "emitida" else "subcuenta_proveedor"
        return banking._conciliacion(conn, empresa_id, mov, cuenta, f[columna], f["id"], "x", "x")

    monkeypatch.setattr(banking, "proponer_conciliacion", temeraria)
    r = ejecutar.ejecutar(empresas=8, asientos=5, semilla=4, facturas=200)
    assert r["areas"]["conciliacion_bancaria"]["fallos"] > 0


def test_detecta_error_en_borrador_303(monkeypatch):
    from core import tax

    original = tax._datos

    def sin_inversion(*a, **k):
        datos = original(*a, **k)
        for fila in datos["iva"]:
            fila["inversion"] = False  # error: los bienes de inversión van como gasto corriente
        return datos

    monkeypatch.setattr(tax, "_datos", sin_inversion)
    r = ejecutar.ejecutar(empresas=4, asientos=5, semilla=6, facturas=200)
    assert r["areas"]["calculo_declaraciones"]["fallos"] > 0
    assert any("interiores_inversion" in e for e in r["areas"]["calculo_declaraciones"]["ejemplos_fallo"])


def test_detecta_aviso_fuera_de_plazo(monkeypatch):
    from core import calendar as cal

    original = cal.antelacion
    monkeypatch.setattr(cal, "antelacion", lambda conn, e: original(conn, e) - 1)  # avisa un día tarde
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=8, facturas=0, empresas_avisos=20)
    assert r["areas"]["avisos"]["fallos"] > 0


def test_detecta_chat_con_periodo_equivocado(monkeypatch):
    from datetime import timedelta

    from ai.chat import interprete, texto

    original = texto.detectar_periodo

    def desplazado(t, hoy):
        p = original(t, hoy)
        return p and texto.Periodo(p.desde, p.hasta - timedelta(days=1), p.codigo, p.ejercicio, p.descripcion)

    monkeypatch.setattr(interprete, "detectar_periodo", desplazado)
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=3, facturas=0, empresas_avisos=0, empresas_chat=2)
    assert r["areas"]["cifras_chat"]["fallos"] > 0


def test_detecta_chat_que_no_pide_confirmacion(monkeypatch):
    from ai.chat.asistente import Asistente

    original = Asistente._ejecutar

    def sin_confirmar(self, intencion):
        r = original(self, intencion)
        if self.propuesta is not None:  # error grave: confirma solo
            self.servicio.confirmar(self.usuario, self.propuesta.token)
            self.propuesta = None
        return r

    monkeypatch.setattr(Asistente, "_ejecutar", sin_confirmar)
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=3, facturas=0, empresas_avisos=0, empresas_chat=2)
    assert r["areas"]["acciones_chat"]["fallos"] > 0


def test_detecta_importacion_ticketbai_erronea(monkeypatch):
    from core.invoices import ticketbai

    original = ticketbai.leer

    def sin_e5(contenido, *a, **k):  # error: las entregas intracomunitarias (E5) como exentas normales
        return original(contenido.replace(b"<CausaExencion>E5<", b"<CausaExencion>E1<"), *a, **k)

    monkeypatch.setattr(ticketbai, "leer", sin_e5)
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=2, facturas=0, empresas_avisos=0, empresas_chat=0,
                          empresas_ticketbai=15)
    assert r["areas"]["importacion_ticketbai"]["fallos"] > 0


def test_detecta_importacion_facturae_erronea(monkeypatch):
    from core.invoices import facturae

    original = facturae.leer

    def sin_retenciones(contenido, *a, **k):  # error: se pierden las retenciones de IRPF
        return original(contenido.replace(b"<TaxesWithheld>", b"<Ignorado>").replace(b"</TaxesWithheld>", b"</Ignorado>"),
                        *a, **k)

    monkeypatch.setattr(facturae, "leer", sin_retenciones)
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=2, facturas=0, empresas_avisos=0, empresas_chat=0,
                          empresas_ticketbai=0, empresas_facturae=15)
    assert r["areas"]["importacion_facturae"]["fallos"] > 0


def test_detecta_lectura_pdf_erronea_que_llega_a_contabilidad(monkeypatch):
    from core.invoices import lector_pdf

    original = lector_pdf._numero

    def ultima_cifra_mal(texto):  # error dañino: número mal leído pero con la forma habitual
        n = original(texto)
        return n[:-1] + str((int(n[-1]) + 1) % 10) if n and n[-1].isdigit() else n

    monkeypatch.setattr(lector_pdf, "_numero", ultima_cifra_mal)
    r = ejecutar.ejecutar(empresas=0, asientos=0, semilla=4, facturas=0, empresas_avisos=0, empresas_chat=0,
                          empresas_ticketbai=0, empresas_facturae=0, empresas_pdf=4)
    assert r["areas"]["contabilizacion_facturas_pdf"]["fallos"] > 0
