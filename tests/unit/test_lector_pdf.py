"""Lector propio de facturas en PDF (sin servicios externos)."""

import zipfile
from datetime import date

import pytest

from core.invoices import lector_pdf
from core.invoices.lector_pdf import ErrorLectura
from tests.pdf_util import pdf

EMPRESA = "B12345674"
TIPOS = {400, 1000, 2100}


def factura(*lineas):
    y = 800
    salida = []
    for l in lineas:
        salida.append((50, y, l))
        y -= 15
    return pdf(salida)


BASICA = ("TALLERES GÓMEZ, S.L.   CIF: B-95758389", f"Cliente: Pruebas SL  NIF {EMPRESA}",
          "Factura nº: A-2026/0153", "Fecha: 15/03/2026", "Pedido nº 4567 del 01/03/2026",
          "Base imponible      IVA %      Cuota", "1.000,00      21,00 %      210,00",
          "TOTAL FACTURA: 1.210,00 €", "Vencimiento: 15/04/2026", "Tel. 943 123 456")


def leer(contenido, terceros=None, formas=None):
    return lector_pdf.interpretar(lector_pdf.extraer_texto(contenido), EMPRESA, TIPOS, terceros or {}, formas or {})


def test_lectura_basica():
    l = leer(factura(*BASICA))
    d = l.datos
    assert (d.nif, d.numero, d.fecha_expedicion, d.total) == ("B95758389", "A-2026/0153", date(2026, 3, 15), 121000)
    assert [(x.base, x.tipo_iva, x.cuota) for x in d.lineas] == [(100000, 2100, 21000)]
    assert d.fecha_vencimiento == date(2026, 4, 15)
    assert any("Primera factura" in m for m in l.motivos)


def test_proveedor_conocido_y_forma_del_numero():
    conocido = {"B95758389": {"nombre": "Talleres Gómez SL", "contrapartida": "6000001", "clave_retencion": None}}
    l = leer(factura(*BASICA), conocido, {"B95758389": {"A-9999/9999"}})
    assert l.motivos == [] and l.datos.nombre == "Talleres Gómez SL" and l.datos.contrapartida == "6000001"
    l = leer(factura(*BASICA), conocido, {"B95758389": {"F99-999"}})
    assert any("forma habitual" in m for m in l.motivos)


def test_varios_tipos_y_retencion_en_euskera():
    l = leer(factura("ITURRIA S.L.  IFZ / CIF: B-95758389", f"Bezeroa: {EMPRESA}", "Faktura zk. / Factura nº: FV 306",
                     "Data / Fecha: 2026/03/15", "Zerga-oinarria   BEZ   Kuota", "500,00   21 %   105,00",
                     "200,00   10 %   20,00", "Atxikipena / Retención IRPF 15 %   -105,00", "GUZTIRA / TOTAL: 720,00 €"))
    d = l.datos
    assert d.numero == "FV 306" and d.total == 72000
    assert sorted((x.base, x.tipo_iva) for x in d.lineas) == [(20000, 1000), (50000, 2100)]
    assert [(r.tipo, r.cuota) for r in d.retenciones] == [(1500, 10500)]


def test_codigo_ticketbai_contrasta_nif_y_fecha():
    l = leer(factura(*BASICA, "TBAI-B95758389-150326-1234567890123-123"))
    assert not any("TicketBAI" in m for m in l.motivos)
    l = leer(factura(*BASICA, "TBAI-B95758389-160326-1234567890123-123"))
    assert any("TicketBAI" in m and "no coincide" in m for m in l.motivos)


@pytest.mark.parametrize("cambio,mensaje", [
    (("TOTAL FACTURA: 1.210,00 €", "TOTAL FACTURA: 1.210,50 €"), "cuadren"),
    (("1.000,00      21,00 %      210,00", "1.000,00      21,00 %      211,00"), "cuadren"),
    (("TALLERES GÓMEZ, S.L.   CIF: B-95758389", "TALLERES GÓMEZ, S.L.   CIF: B-95758388"), "NIF del proveedor"),
    (("Factura nº: A-2026/0153", "Documento"), "número de factura"),
])
def test_lo_que_no_cuadra_no_se_lee(cambio, mensaje):
    lineas = [l.replace(*cambio) for l in BASICA]
    with pytest.raises(ErrorLectura, match=mensaje):
        leer(factura(*lineas))


def test_sin_texto_y_no_pdf():
    with pytest.raises(ErrorLectura, match="escaneado"):
        lector_pdf.extraer_texto(pdf([(50, 800, "")]))
    with pytest.raises(ErrorLectura, match="ni imágenes"):
        lector_pdf.extraer(pdf([(50, 800, "")]))
    with pytest.raises(ErrorLectura, match="ni una imagen"):
        lector_pdf.extraer(b"GIF89a....")


def test_accion_leer_facturas(tmp_path, conn, servicio, admin, empresa):
    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "6000001", "nombre": "x"})
    ruta = tmp_path / "f.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("buena.pdf", factura(*BASICA))
        z.writestr("escaneada.pdf", pdf([(50, 800, "")]))
    p = servicio.proponer(admin, "leer_facturas", {"empresa": empresa, "fichero": str(ruta), "contrapartida": "6000001"})
    texto = "\n".join(p.resumen)
    assert "1 leídas: 0 listas para contabilizar y 1 para revisar" in texto and "escaneada.pdf" in texto
    servicio.confirmar(admin, p.token)
    f = conn.execute("SELECT estado, origen, documento FROM facturas").fetchone()
    assert f["estado"] == "revisar" and f["origen"].startswith("pdf:") and f["documento"]


import random as _random

from tests import ocr_util

necesita_ocr = pytest.mark.skipif(not ocr_util.disponible(), reason="Tesseract (con español), pdftoppm (Poppler) o Pillow no instalados")


@necesita_ocr
def test_foto_y_pdf_escaneado_por_ocr():
    rnd = _random.Random(1)
    imagen = ocr_util.foto(ocr_util.rasterizar(factura(*BASICA)), rnd)
    for contenido in (imagen, ocr_util.pdf_escaneado(imagen)):
        texto, por_ocr = lector_pdf.extraer(contenido)
        assert por_ocr
        l = lector_pdf.interpretar(texto, EMPRESA, TIPOS, {}, {}, por_ocr)
        assert (l.datos.nif, l.datos.numero, l.datos.total) == ("B95758389", "A-2026/0153", 121000)
        assert any("OCR" in m for m in l.motivos)  # siempre a revisión


@necesita_ocr
def test_foto_ilegible_no_se_lee():
    rnd = _random.Random(2)
    imagen = ocr_util.foto(ocr_util.rasterizar(factura(*BASICA)), rnd, calidad="mala")
    texto, _ = lector_pdf.extraer(imagen)
    with pytest.raises(ErrorLectura):
        lector_pdf.interpretar(texto, EMPRESA, TIPOS, {}, {}, True)


def test_accion_leer_facturas_emitida_pdf_ticketbai(tmp_path, conn, servicio, admin, empresa):
    """El PDF de TicketBAI de la propia empresa se registra como EMITIDA, se revisa y se contabiliza."""
    from tests.regression.test_regresiones import _factura_ticketbai_con_formularios

    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "7050001", "nombre": "Servicios"})
    ruta = tmp_path / "emitidas.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("TB-2026-F_6.pdf", _factura_ticketbai_con_formularios(emisor=EMPRESA))
    p = servicio.proponer(admin, "leer_facturas", {"empresa": empresa, "fichero": str(ruta)})
    assert "TB-2026-F 6 de Clienta Pruebas Sa (B95758389)" in "\n".join(p.resumen)
    servicio.confirmar(admin, p.token)
    f = conn.execute("SELECT id, tipo, estado, total FROM facturas").fetchone()
    assert (f["tipo"], f["estado"], f["total"]) == ("emitida", "revisar", 2178000)
    servicio.ejecutar_confirmado(admin, "revisar_factura", {"empresa": empresa, "factura": f["id"], "contrapartida": "7050001"})
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    assert conn.execute("SELECT estado FROM facturas").fetchone()["estado"] == "contabilizada"
    # repetir la carga no la duplica
    p = servicio.proponer(admin, "leer_facturas", {"empresa": empresa, "fichero": str(ruta)})
    assert "ya estaban registradas" in "\n".join(p.resumen)
