"""Importación de facturas Facturae 3.2.x (esquemas oficiales de facturae.gob.es)."""

import pytest

from core.errores import ErrorUsuario
from core.invoices import electronicas, facturae

EMPRESA = "B12345674"
NS322 = "http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml"
NS321 = "http://www.facturae.es/Facturae/2014/v3.2.1/Facturae"


def parte(nif, nombre="Otra SA", residencia="R", pais="ESP"):
    direccion = (f"<AddressInSpain><Address>C/ 1</Address><PostCode>20001</PostCode><Town>D</Town><Province>G</Province>"
                 f"<CountryCode>ESP</CountryCode></AddressInSpain>" if residencia == "R" else
                 f"<OverseasAddress><Address>R</Address><PostCodeAndTown>X</PostCodeAndTown><Province>X</Province>"
                 f"<CountryCode>{pais}</CountryCode></OverseasAddress>")
    return (f"<TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>{residencia}</ResidenceTypeCode>"
            f"<TaxIdentificationNumber>{nif}</TaxIdentificationNumber></TaxIdentification>"
            f"<LegalEntity><CorporateName>{nombre}</CorporateName>{direccion}</LegalEntity>")


def fe(vendedor=parte(EMPRESA, "Pruebas SL"), comprador=parte("A58818501"), ns=NS322, taxes=None, retencion="",
       total="121.00", clase="OO", facturas=1, moneda="EUR", evento=""):
    taxes = taxes or ("<Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>100.00"
                      "</TotalAmount></TaxableBase><TaxAmount><TotalAmount>21.00</TotalAmount></TaxAmount></Tax>")
    inv = "".join(f"""<Invoice><InvoiceHeader><InvoiceNumber>{n}</InvoiceNumber><InvoiceSeriesCode>F</InvoiceSeriesCode>
<InvoiceDocumentType>FC</InvoiceDocumentType><InvoiceClass>{clase}</InvoiceClass></InvoiceHeader>
<InvoiceIssueData><IssueDate>2026-03-1{n}</IssueDate><InvoiceCurrencyCode>{moneda}</InvoiceCurrencyCode>
<TaxCurrencyCode>EUR</TaxCurrencyCode><LanguageName>es</LanguageName></InvoiceIssueData>
<TaxesOutputs>{taxes}</TaxesOutputs>{retencion}<InvoiceTotals><InvoiceTotal>{total}</InvoiceTotal></InvoiceTotals>
<Items><InvoiceLine><ItemDescription>x</ItemDescription>{evento}</InvoiceLine></Items></Invoice>"""
                  for n in range(1, facturas + 1))
    return f"""<fe:Facturae xmlns:fe="{ns}"><FileHeader><SchemaVersion>3.2.2</SchemaVersion><Modality>I</Modality>
<InvoiceIssuerType>EM</InvoiceIssuerType></FileHeader><Parties><SellerParty>{vendedor}</SellerParty>
<BuyerParty>{comprador}</BuyerParty></Parties><Invoices>{inv}</Invoices></fe:Facturae>""".encode()


def test_emitida_y_recibida_y_versiones():
    [f] = facturae.leer(fe(), EMPRESA)
    d = f.datos
    assert (d.tipo, d.nif, d.serie, d.numero, d.total) == ("emitida", "A58818501", "F", "1", 12100)
    assert [(l.clave, l.base, l.tipo_iva, l.cuota) for l in d.lineas] == [("sujeta", 10000, 2100, 2100)]
    [f] = facturae.leer(fe(vendedor=parte("A58818501", "Proveedor SA"), comprador=parte("ES" + EMPRESA), ns=NS321), EMPRESA)
    assert (f.datos.tipo, f.datos.nif, f.datos.nombre) == ("recibida", "A58818501", "Proveedor SA")
    with pytest.raises(ErrorUsuario, match="ni el vendedor"):
        facturae.leer(fe(vendedor=parte("A08000143")), EMPRESA)


def test_lote_con_varias_facturas_y_retencion():
    ret = ("<TaxesWithheld><Tax><TaxTypeCode>04</TaxTypeCode><TaxRate>15.00</TaxRate><TaxableBase><TotalAmount>100.00"
           "</TotalAmount></TaxableBase><TaxAmount><TotalAmount>15.00</TotalAmount></TaxAmount></Tax></TaxesWithheld>")
    facturas = facturae.leer(fe(retencion=ret, total="106.00", facturas=3), EMPRESA, clave_retencion="arrendamiento")
    assert [f.datos.numero for f in facturas] == ["1", "2", "3"]
    assert [(r.clave, r.base, r.tipo, r.cuota) for r in facturas[0].datos.retenciones] == [("arrendamiento", 10000, 1500, 1500)]


def cero(evento_codigo=None):
    taxes = ("<Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>0.00</TaxRate><TaxableBase><TotalAmount>100.00</TotalAmount>"
             "</TaxableBase><TaxAmount><TotalAmount>0.00</TotalAmount></TaxAmount></Tax>")
    evento = (f"<SpecialTaxableEvent><SpecialTaxableEventCode>{evento_codigo}</SpecialTaxableEventCode>"
              "<SpecialTaxableEventReason>x</SpecialTaxableEventReason></SpecialTaxableEvent>") if evento_codigo else ""
    return taxes, evento


def test_operaciones_al_cero_por_ciento():
    taxes, evento = cero("01")
    [f] = facturae.leer(fe(taxes=taxes, evento=evento, total="100.00"), EMPRESA)
    assert f.datos.lineas[0].clave == "exenta" and f.motivos == []
    taxes, evento = cero("02")
    assert facturae.leer(fe(taxes=taxes, evento=evento, total="100.00"), EMPRESA)[0].datos.lineas[0].clave == "no_sujeta"
    taxes, _ = cero()
    [f] = facturae.leer(fe(taxes=taxes, total="100.00"), EMPRESA)
    assert any("IVA al 0 %" in m for m in f.motivos)
    [f] = facturae.leer(fe(comprador=parte("40303265045", "Client SARL", "U", "FRA"), taxes=taxes, total="100.00"), EMPRESA)
    assert (f.datos.pais, f.datos.lineas[0].clave, f.datos.lineas[0].naturaleza) == ("FR", "intracomunitaria", None)


@pytest.mark.parametrize("cambios,motivo", [
    ({"moneda": "USD"}, "USD"),
    ({"clase": "CO"}, "copia"),
    ({"taxes": "<Tax><TaxTypeCode>03</TaxTypeCode><TaxRate>7.00</TaxRate><TaxableBase><TotalAmount>100.00</TotalAmount>"
               "</TaxableBase><TaxAmount><TotalAmount>7.00</TotalAmount></TaxAmount></Tax>"}, "distinto del IVA"),
])
def test_lo_no_soportado_va_a_revision(cambios, motivo):
    assert any(motivo in m for m in facturae.leer(fe(**cambios), EMPRESA)[0].motivos)


def test_deteccion_de_formato():
    assert electronicas.leer(fe(), EMPRESA, "x.xml", "actividades_economicas")[0].datos.origen == "facturae"
    with pytest.raises(ErrorUsuario, match="no reconocido"):
        electronicas.leer(b"<Factura/>", EMPRESA, "x.xml", "actividades_economicas")


def test_importar_por_la_accion(tmp_path, conn, servicio, admin, empresa):
    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "7050001", "nombre": "x"})
    ruta = tmp_path / "f.xml"
    ruta.write_bytes(fe(facturas=2))
    p = servicio.proponer(admin, "importar_facturas_electronicas", {"empresa": empresa, "fichero": str(ruta),
                                                                    "contrapartida": "7050001"})
    assert "2 facturas nuevas (2 emitidas, 0 recibidas)" in p.resumen[1]
    servicio.confirmar(admin, p.token)
    assert [f[0] for f in conn.execute("SELECT estado FROM facturas")] == ["lista", "lista"]
