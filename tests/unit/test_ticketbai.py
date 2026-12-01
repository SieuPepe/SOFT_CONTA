"""Importación de ficheros TicketBAI (esquema oficial 1.2)."""

import zipfile
from datetime import date
from pathlib import Path

import pytest

from core.errores import ErrorUsuario
from core.invoices import ticketbai

EJEMPLO = Path("tests/fixtures/ticketbai/ejemplo_oficial_alta_01.xml")
EMPRESA = "B12345674"


def test_ejemplo_oficial():
    f = ticketbai.leer(EJEMPLO.read_bytes(), "99999974E", EJEMPLO.name)
    d = f.datos
    assert (d.tipo, d.serie, d.numero, d.fecha_expedicion) == ("emitida", "TB-2024-S", "1", date(2024, 2, 29))
    assert d.simplificada and d.nif == ticketbai.SIN_NIF
    assert [(l.clave, l.base, l.tipo_iva, l.cuota) for l in d.lineas] == [("sujeta", 88000, 2100, 18480)]
    assert d.total == 106480 and f.motivos == []


def xml(emisor=EMPRESA, emisor_nombre="Pruebas SL", destinatario='<NIF>A58818501</NIF>', nombre_dest="Cliente SA",
        numero="1", fecha="15-03-2026", total="121.00", desglose=None, extra_cab="", claves="01", retencion=""):
    desglose = desglose or """<DesgloseFactura><Sujeta><NoExenta><DetalleNoExenta><TipoNoExenta>S1</TipoNoExenta>
        <DesgloseIVA><DetalleIVA><BaseImponible>100.00</BaseImponible><TipoImpositivo>21.00</TipoImpositivo>
        <CuotaImpuesto>21.00</CuotaImpuesto></DetalleIVA></DesgloseIVA></DetalleNoExenta></NoExenta></Sujeta></DesgloseFactura>"""
    dest = f"<Destinatarios><IDDestinatario>{destinatario}<ApellidosNombreRazonSocial>{nombre_dest}" \
           "</ApellidosNombreRazonSocial></IDDestinatario></Destinatarios>" if destinatario else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<T:TicketBai xmlns:T="urn:ticketbai:emision"><Cabecera><IDVersionTBAI>1.2</IDVersionTBAI></Cabecera>
<Sujetos><Emisor><NIF>{emisor}</NIF><ApellidosNombreRazonSocial>{emisor_nombre}</ApellidosNombreRazonSocial></Emisor>{dest}
</Sujetos><Factura><CabeceraFactura><SerieFactura>A</SerieFactura><NumFactura>{numero}</NumFactura>
<FechaExpedicionFactura>{fecha}</FechaExpedicionFactura><HoraExpedicionFactura>10:00:00</HoraExpedicionFactura>{extra_cab}
</CabeceraFactura><DatosFactura><DescripcionFactura>x</DescripcionFactura><ImporteTotalFactura>{total}</ImporteTotalFactura>
{retencion}<Claves><IDClave><ClaveRegimenIvaOpTrascendencia>{claves}</ClaveRegimenIvaOpTrascendencia></IDClave></Claves>
</DatosFactura><TipoDesglose>{desglose}</TipoDesglose></Factura></T:TicketBai>""".encode()


def lineas(d):
    return [(l.clave, l.base, l.tipo_iva, l.cuota, l.naturaleza) for l in d.lineas]


def test_emitida_y_recibida_segun_quien_es_la_empresa():
    assert ticketbai.leer(xml(), EMPRESA).datos.tipo == "emitida"
    f = ticketbai.leer(xml(emisor="A58818501", emisor_nombre="Proveedor SA", destinatario=f"<NIF>{EMPRESA}</NIF>"), EMPRESA)
    assert (f.datos.tipo, f.datos.nif, f.datos.nombre) == ("recibida", "A58818501", "Proveedor SA")
    with pytest.raises(ErrorUsuario, match="ni el emisor"):
        ticketbai.leer(xml(emisor="A58818501"), EMPRESA)


def test_entrega_intracomunitaria_e5_y_servicios_rl_a_la_ue():
    desglose = """<DesgloseTipoOperacion>
      <PrestacionServicios><NoSujeta><DetalleNoSujeta><Causa>RL</Causa><Importe>300.00</Importe></DetalleNoSujeta></NoSujeta></PrestacionServicios>
      <Entrega><Sujeta><Exenta><DetalleExenta><CausaExencion>E5</CausaExencion><BaseImponible>1000.00</BaseImponible></DetalleExenta></Exenta></Sujeta></Entrega>
    </DesgloseTipoOperacion>"""
    dest = "<IDOtro><CodigoPais>FR</CodigoPais><IDType>02</IDType><ID>FR40303265045</ID></IDOtro>"
    f = ticketbai.leer(xml(destinatario=dest, desglose=desglose, total="1300.00"), EMPRESA)
    assert (f.datos.pais, f.datos.nif) == ("FR", "FR40303265045")
    assert lineas(f.datos) == [("intracomunitaria", 30000, 0, 0, "servicios"), ("intracomunitaria", 100000, 0, 0, "bienes")]


def test_isp_exenta_no_sujeta_y_retencion():
    desglose = """<DesgloseFactura><Sujeta>
      <Exenta><DetalleExenta><CausaExencion>E1</CausaExencion><BaseImponible>50.00</BaseImponible></DetalleExenta></Exenta>
      <NoExenta><DetalleNoExenta><TipoNoExenta>S2</TipoNoExenta><DesgloseIVA><DetalleIVA><BaseImponible>200.00</BaseImponible>
      </DetalleIVA></DesgloseIVA></DetalleNoExenta></NoExenta></Sujeta>
      <NoSujeta><DetalleNoSujeta><Causa>OT</Causa><Importe>10.00</Importe></DetalleNoSujeta></NoSujeta></DesgloseFactura>"""
    f = ticketbai.leer(xml(desglose=desglose, total="245.00", retencion="<RetencionSoportada>15.00</RetencionSoportada>"), EMPRESA)
    assert lineas(f.datos) == [("exenta", 5000, 0, 0, None), ("isp", 20000, 0, 0, None), ("no_sujeta", 1000, 0, 0, None)]
    assert [(r.clave, r.cuota) for r in f.datos.retenciones] == [("actividades_economicas", 1500)]


@pytest.mark.parametrize("cambios,motivo", [
    ({"claves": "51"}, "Clave de régimen 51"),
    ({"extra_cab": "<FacturaRectificativa><Codigo>R1</Codigo><Tipo>S</Tipo></FacturaRectificativa>"}, "sustitución"),
    ({"desglose": """<DesgloseFactura><Sujeta><NoExenta><DetalleNoExenta><TipoNoExenta>S1</TipoNoExenta><DesgloseIVA>
       <DetalleIVA><BaseImponible>100.00</BaseImponible><TipoImpositivo>21.00</TipoImpositivo><CuotaImpuesto>21.00</CuotaImpuesto>
       <TipoRecargoEquivalencia>5.20</TipoRecargoEquivalencia><CuotaRecargoEquivalencia>5.20</CuotaRecargoEquivalencia>
       </DetalleIVA></DesgloseIVA></DetalleNoExenta></NoExenta></Sujeta></DesgloseFactura>"""}, "recargo de equivalencia"),
])
def test_lo_no_soportado_va_a_revision(cambios, motivo):
    f = ticketbai.leer(xml(**cambios), EMPRESA)
    assert any(motivo in m for m in f.motivos), f.motivos


def test_rechaza_dtd_y_xml_ajeno():
    with pytest.raises(ErrorUsuario, match="DTD"):
        ticketbai.leer(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>', EMPRESA)
    with pytest.raises(ErrorUsuario, match="no es un fichero de alta"):
        ticketbai.leer(b"<factura/>", EMPRESA)


@pytest.fixture
def emp(servicio, admin, empresa):
    for codigo in ("7050001", "6000001"):
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": "x"})
    return empresa


def test_importar_zip_y_omitir_duplicadas(tmp_path, conn, servicio, admin, emp):
    ruta = tmp_path / "tbai.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("f1.xml", xml(numero="1"))
        z.writestr("f2.xml", xml(numero="2", fecha="20-03-2026"))
        z.writestr("compra.xml", xml(emisor="A58818501", emisor_nombre="Proveedor SA",
                                     destinatario=f"<NIF>{EMPRESA}</NIF>", numero="P-7"))
        z.writestr("leeme.txt", "no es xml")
    p = servicio.proponer(admin, "importar_facturas_electronicas", {"empresa": emp, "fichero": str(ruta), "contrapartida": "7050001"})
    assert "3 facturas nuevas (2 emitidas, 1 recibidas)" in p.resumen[1]
    servicio.confirmar(admin, p.token)
    p2 = servicio.proponer(admin, "importar_facturas_electronicas", {"empresa": emp, "fichero": str(ruta)})
    assert "0 facturas nuevas" in p2.resumen[1] and "3 ya estaban registradas" in p2.resumen[3]
    filas = conn.execute("SELECT tipo, serie || numero, estado, origen FROM facturas ORDER BY id").fetchall()
    assert [(f[0], f[1]) for f in filas] == [("emitida", "A1"), ("emitida", "A2"), ("recibida", "AP-7")]
    assert all(f[3].startswith("ticketbai:") for f in filas)
    # la recibida recibió la contrapartida 7050001 (de ingreso): queda para revisar, no se contabiliza como gasto
    assert filas[2][2] == "revisar" and filas[0][2] == "lista"


def test_simplificada_sin_destinatario(tmp_path, conn, servicio, admin, emp):
    ruta = tmp_path / "s.xml"
    ruta.write_bytes(xml(destinatario="", extra_cab="<FacturaSimplificada>S</FacturaSimplificada>"))
    servicio.ejecutar_confirmado(admin, "importar_facturas_electronicas", {"empresa": emp, "fichero": str(ruta), "contrapartida": "7050001"})
    f = conn.execute("SELECT f.estado, t.nif FROM facturas f JOIN terceros t ON t.id = f.tercero_id").fetchone()
    assert tuple(f) == ("lista", ticketbai.SIN_NIF)
