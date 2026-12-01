"""Agente: escribe facturas sintéticas como ficheros Facturae 3.2.2 (XSD oficial) y comprueba la
importación (SPEC §13). Independiente del código de producción.

Facturae no dice si una operación al 0 % es intracomunitaria (bienes o servicios) o con
inversión del sujeto pasivo: esas facturas DEBEN quedar para revisión.
"""

from __future__ import annotations

import random
import tempfile
from pathlib import Path

from core.actions import Servicio, instalar
from core.db import conectar
from core.errores import ErrorUsuario
from tests.agents import generador_facturas
from tests.agents.generador_empresas import cif_aleatorio

NS = "http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml"
ALFA3 = {"FR": "FRA", "DE": "DEU", "IT": "ITA", "PT": "PRT", "NL": "NLD", "GR": "GRC"}


def _imp(c: int) -> str:
    return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"


def _parte(nif, nombre, pais):
    if pais == "ES":
        ident = f"<TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>R</ResidenceTypeCode>" \
                f"<TaxIdentificationNumber>{nif}</TaxIdentificationNumber></TaxIdentification>"
        direccion = "<AddressInSpain><Address>Calle 1</Address><PostCode>20001</PostCode><Town>Donostia</Town>" \
                    "<Province>Gipuzkoa</Province><CountryCode>ESP</CountryCode></AddressInSpain>"
    else:
        ident = f"<TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>U</ResidenceTypeCode>" \
                f"<TaxIdentificationNumber>{nif}</TaxIdentificationNumber></TaxIdentification>"
        direccion = f"<OverseasAddress><Address>Rue 1</Address><PostCodeAndTown>X</PostCodeAndTown><Province>X</Province>" \
                    f"<CountryCode>{ALFA3[pais]}</CountryCode></OverseasAddress>"
    return f"{ident}<LegalEntity><CorporateName>{nombre}</CorporateName>{direccion}</LegalEntity>"


def xml_facturae(f, nif_empresa: str) -> bytes:
    p = f.parametros
    pais = p.get("pais", "ES")
    yo = _parte(nif_empresa, "Empresa del agente", "ES")
    otro = _parte(p["nif"], p["nombre"], pais)
    vendedor, comprador = (yo, otro) if f.tipo == "emitida" else (otro, yo)
    taxes, evento = "", ""
    base_total = cuota_total = 0
    for clave, tipo, base, cuota, deducible in f.lineas:
        tipo_txt, cuota_txt = (f"{tipo}.00", _imp(cuota)) if clave == "sujeta" else ("0.00", "0.00")
        if clave == "sujeta":
            cuota_total += cuota
        taxes += f"<Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>{tipo_txt}</TaxRate><TaxableBase><TotalAmount>{_imp(base)}" \
                 f"</TotalAmount></TaxableBase><TaxAmount><TotalAmount>{cuota_txt}</TotalAmount></TaxAmount></Tax>"
        base_total += base
        if clave == "exenta":
            evento = "<SpecialTaxableEvent><SpecialTaxableEventCode>01</SpecialTaxableEventCode>" \
                     "<SpecialTaxableEventReason>Exenta</SpecialTaxableEventReason></SpecialTaxableEvent>"
        elif clave == "no_sujeta":
            evento = "<SpecialTaxableEvent><SpecialTaxableEventCode>02</SpecialTaxableEventCode>" \
                     "<SpecialTaxableEventReason>No sujeta</SpecialTaxableEventReason></SpecialTaxableEvent>"
    retenido = sum(r[2] for r in f.retenciones)
    retenciones = "".join(
        f"<Tax><TaxTypeCode>04</TaxTypeCode><TaxRate>{round(r[2] * 10000 / r[1]) / 100 if r[1] else 0:.2f}</TaxRate>"
        f"<TaxableBase><TotalAmount>{_imp(r[1])}</TotalAmount></TaxableBase>"
        f"<TaxAmount><TotalAmount>{_imp(r[2])}</TotalAmount></TaxAmount></Tax>" for r in f.retenciones)
    total = generador_facturas.centimos(p["total"])
    clase = "OR" if f.rectificativa else "OO"
    correctiva = ("<Corrective><ReasonCode>01</ReasonCode><ReasonDescription>Número de la factura</ReasonDescription>"
                  "<TaxPeriod><StartDate>2026-01-01</StartDate><EndDate>2026-12-31</EndDate></TaxPeriod>"
                  "<CorrectionMethod>02</CorrectionMethod><CorrectionMethodDescription>Rectificación por diferencias"
                  "</CorrectionMethodDescription></Corrective>") if f.rectificativa else ""
    serie = f"<InvoiceSeriesCode>{p['serie']}</InvoiceSeriesCode>" if p.get("serie") else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<fe:Facturae xmlns:fe="{NS}"><FileHeader><SchemaVersion>3.2.2</SchemaVersion><Modality>I</Modality>
<InvoiceIssuerType>EM</InvoiceIssuerType><Batch><BatchIdentifier>{p['nif']}{p['numero']}</BatchIdentifier>
<InvoicesCount>1</InvoicesCount><TotalInvoicesAmount><TotalAmount>{_imp(total)}</TotalAmount></TotalInvoicesAmount>
<TotalOutstandingAmount><TotalAmount>{_imp(total)}</TotalAmount></TotalOutstandingAmount>
<TotalExecutableAmount><TotalAmount>{_imp(total)}</TotalAmount></TotalExecutableAmount>
<InvoiceCurrencyCode>EUR</InvoiceCurrencyCode></Batch></FileHeader>
<Parties><SellerParty>{vendedor}</SellerParty><BuyerParty>{comprador}</BuyerParty></Parties>
<Invoices><Invoice><InvoiceHeader><InvoiceNumber>{p['numero']}</InvoiceNumber>{serie}
<InvoiceDocumentType>FC</InvoiceDocumentType><InvoiceClass>{clase}</InvoiceClass>{correctiva}</InvoiceHeader>
<InvoiceIssueData><IssueDate>{p['fecha']}</IssueDate><InvoiceCurrencyCode>EUR</InvoiceCurrencyCode>
<TaxCurrencyCode>EUR</TaxCurrencyCode><LanguageName>es</LanguageName></InvoiceIssueData>
<TaxesOutputs>{taxes}</TaxesOutputs>{"<TaxesWithheld>" + retenciones + "</TaxesWithheld>" if retenciones else ""}
<InvoiceTotals><TotalGrossAmount>{_imp(base_total)}</TotalGrossAmount><TotalGrossAmountBeforeTaxes>{_imp(base_total)}
</TotalGrossAmountBeforeTaxes><TotalTaxOutputs>{_imp(cuota_total)}</TotalTaxOutputs><TotalTaxesWithheld>{_imp(retenido)}
</TotalTaxesWithheld><InvoiceTotal>{_imp(total)}</InvoiceTotal><TotalOutstandingAmount>{_imp(total)}</TotalOutstandingAmount>
<TotalExecutableAmount>{_imp(total)}</TotalExecutableAmount></InvoiceTotals>
<Items><InvoiceLine><ItemDescription>Agente</ItemDescription><Quantity>1</Quantity><UnitPriceWithoutTax>{_imp(base_total)}
</UnitPriceWithoutTax><TotalCost>{_imp(base_total)}</TotalCost><GrossAmount>{_imp(base_total)}</GrossAmount>
<TaxesOutputs>{taxes}</TaxesOutputs>{evento}</InvoiceLine></Items></Invoice></Invoices></fe:Facturae>""".encode()


def verificar(semilla: int, areas) -> None:
    rnd = random.Random(semilla)
    conn = conectar(":memory:")
    s = Servicio(conn)
    u = instalar(conn, "agente")
    nif_empresa = cif_aleatorio(random.Random(semilla * 5 + 2))
    e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": nif_empresa, "razon_social": f"FE {semilla}",
                                                  "domicilio_social": "x", "territorio": "gipuzkoa"}).valor
    s.ejecutar_confirmado(u, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    for codigo in ("6000001", "7000001"):
        s.ejecutar_confirmado(u, "crear_subcuenta", {"empresa": e, "codigo": codigo, "nombre": "x"})
    facturas = [f for f in generador_facturas.generar(semilla, rnd.randint(30, 80))
                if f.esperado == "contabilizar" and f.parametros["nif"] != nif_empresa]
    area = areas["importacion_facturae"]
    lotes: dict[tuple, list] = {}
    for f in facturas:
        clave_ret = f.retenciones[0][0] if f.retenciones else "actividades_economicas"
        lotes.setdefault((f.tipo, clave_ret), []).append(f)
    for (tipo, clave_ret), lote in lotes.items():
        with tempfile.TemporaryDirectory() as tmp:
            import zipfile

            ruta = Path(tmp) / "fe.zip"
            with zipfile.ZipFile(ruta, "w") as z:
                for k, f in enumerate(lote):
                    z.writestr(f"{k}.xml", xml_facturae(f, nif_empresa))
            try:
                s.ejecutar_confirmado(u, "importar_facturas_electronicas", {
                    "empresa": e, "fichero": str(ruta), "clave_retencion": clave_ret,
                    "contrapartida": "7000001" if tipo == "emitida" else "6000001"})
            except ErrorUsuario as exc:
                for f in lote:
                    area.caso(False, f"[{semilla}] {f.parametros['numero']}: la importación falló ({exc})")
                continue
        for f in lote:
            p = f.parametros
            fila = conn.execute(
                """SELECT f.id, f.estado, f.total FROM facturas f JOIN terceros t ON t.id = f.tercero_id
                   WHERE f.tipo = ? AND f.serie = ? AND f.numero = ? AND t.nif = ?""",
                (tipo, p.get("serie", ""), p["numero"], p["nif"].upper())).fetchone()
            etiqueta = f"[{semilla}] {tipo} {p['numero']} ({f.variante})"
            if fila is None:
                area.caso(False, f"{etiqueta}: no se importó")
                continue
            ambigua = f.variante in ("intracomunitaria", "isp")
            if ambigua:
                area.caso(fila["estado"] == "revisar", f"{etiqueta}: operación al 0 % ambigua que no quedó para revisar")
                continue
            obtenidas = sorted((l[0], l[1], l[2], l[3]) for l in conn.execute(
                "SELECT clave, base, tipo_iva, cuota FROM lineas_iva WHERE factura_id = ?", (fila["id"],)))
            esperadas = sorted((c, b, t * 100 if c == "sujeta" else 0, q if c == "sujeta" else 0)
                               for c, t, b, q, d in f.lineas)
            rets = sorted((r[0], r[1], r[2]) for r in conn.execute(
                "SELECT clave, base, cuota FROM retenciones WHERE factura_id = ?", (fila["id"],)))
            ok = (fila["estado"] == "lista" and fila["total"] == generador_facturas.centimos(p["total"])
                  and obtenidas == esperadas and rets == sorted(f.retenciones))
            area.caso(ok, f"{etiqueta}: estado {fila['estado']}, líneas {obtenidas} (esperadas {esperadas}), "
                          f"retenciones {rets} (esperadas {sorted(f.retenciones)})")
    conn.close()
