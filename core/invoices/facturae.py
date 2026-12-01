"""Importación de facturas electrónicas Facturae (versiones 3.2, 3.2.1 y 3.2.2).

Formato estatal de factura electrónica (facturae.gob.es). Fuente: esquemas XSD
oficiales Facturaev3_2.xml, Facturaev3_2_1.xml y Facturaev3_2_2.xml, leídos el
2026-12-01 (misma estructura en lo que aquí se usa; cambia el namespace).

* Emitida si el vendedor (SellerParty) es la empresa; recibida si lo es el comprador.
* Un fichero puede traer varias facturas (lote).
* IVA (TaxTypeCode 01): una línea por cada Tax de TaxesOutputs.
* Retenciones (TaxesWithheld, TaxTypeCode 04 IRPF): el formato no distingue si son de
  actividades económicas o de arrendamiento; lo indica quien importa (por defecto,
  actividades económicas).
* IVA al 0 %: el formato no dice si es exenta, no sujeta, intracomunitaria o con
  inversión del sujeto pasivo; se deduce solo en casos claros y, si no, va a revisión.
Lo no soportado (otros impuestos, recargo de equivalencia, otra moneda, rectificación
íntegra) va a revisión. No se comprueba la firma electrónica.
"""

from __future__ import annotations

from datetime import date

from core import nif as nif_mod
from core.invoices import SIN_NIF, DatosFactura, ErrorFactura, LineaIVA, Retencion, porcentaje_a_centesimas
from core.invoices.xmlseguro import espacio, hijo, hijos, local, parsear, texto, todos
from core.money import a_centimos
from rules.common.ue import ESTADOS_MIEMBROS

NAMESPACES = {
    "http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml": "3.2.2",
    "http://www.facturae.es/Facturae/2014/v3.2.1/Facturae": "3.2.1",
    "http://www.facturae.es/Facturae/2009/v3.2/Facturae": "3.2",
}
IVA, IRPF = "01", "04"

# ISO 3166-1 alfa-3 (Facturae) → alfa-2. Estados de la UE y otros habituales; el resto va a revisión.
ALFA3 = {
    "ESP": "ES", "AUT": "AT", "BEL": "BE", "BGR": "BG", "CYP": "CY", "CZE": "CZ", "DEU": "DE", "DNK": "DK",
    "EST": "EE", "GRC": "GR", "FIN": "FI", "FRA": "FR", "HRV": "HR", "HUN": "HU", "IRL": "IE", "ITA": "IT",
    "LTU": "LT", "LUX": "LU", "LVA": "LV", "MLT": "MT", "NLD": "NL", "POL": "PL", "PRT": "PT", "ROU": "RO",
    "SWE": "SE", "SVN": "SI", "SVK": "SK", "GBR": "GB", "USA": "US", "CHE": "CH", "NOR": "NO", "AND": "AD",
}


class FacturaElectronica:
    def __init__(self, nombre: str, datos: DatosFactura, motivos: list[str]):
        self.nombre, self.datos, self.motivos = nombre, datos, motivos


def es_facturae(raiz) -> bool:
    return local(raiz.tag) == "Facturae" and espacio(raiz.tag) in NAMESPACES


def _importe(nodo) -> int:
    """AmountType: <TotalAmount> con hasta 8 decimales → céntimos (redondeo comercial)."""
    from decimal import ROUND_HALF_UP, Decimal

    valor = texto(nodo, "TotalAmount") if hijo(nodo, "TotalAmount") is not None else (nodo.text or "").strip()
    return int((Decimal(valor) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _parte(parte, motivos: list[str]) -> tuple[str, str, str]:
    """(país alfa-2, NIF, nombre) de SellerParty o BuyerParty."""
    ident = hijo(parte, "TaxIdentification")
    residencia = texto(ident, "ResidenceTypeCode")
    numero = (texto(ident, "TaxIdentificationNumber") or "").replace(" ", "").upper()
    entidad = hijo(parte, "LegalEntity")
    persona = hijo(parte, "Individual")
    titular = entidad if entidad is not None else persona
    if entidad is not None:
        nombre = texto(entidad, "CorporateName") or numero
    else:
        nombre = " ".join(x for x in (texto(persona, "Name"), texto(persona, "FirstSurname"),
                                      texto(persona, "SecondSurname")) if x) or numero
    if residencia == "R":
        pais = "ES"
        if numero.startswith("ES") and len(numero) == 11:
            numero = numero[2:]
    else:
        alfa3 = texto(titular, "OverseasAddress", "CountryCode") or texto(titular, "AddressInSpain", "CountryCode")
        pais = ALFA3.get(alfa3 or "")
        if pais is None:
            motivos.append(f"País {alfa3!r} del tercero no reconocido: revisar")
            pais = "ZZ"
        if residencia == "U" and pais not in ESTADOS_MIEMBROS:
            motivos.append(f"Tercero «residente en la UE» con país {pais}: revisar")
    return pais, nif_mod.normalizar(numero) if pais == "ES" else numero, nombre


def _fecha(valor: str | None, nombre: str) -> date:
    try:
        return date.fromisoformat(valor or "")
    except ValueError as exc:
        raise ErrorFactura(f"{nombre}: fecha no válida {valor!r} (se espera AAAA-MM-DD)") from exc


def leer(contenido: bytes, nif_empresa: str, nombre: str = "fichero",
         clave_retencion: str = "actividades_economicas") -> list[FacturaElectronica]:
    raiz = parsear(contenido, nombre)
    if not es_facturae(raiz):
        raise ErrorFactura(f"{nombre}: no es un fichero Facturae 3.2.x")
    empresa = nif_mod.normalizar(nif_empresa)
    partes = hijo(raiz, "Parties")
    comunes: list[str] = []
    vendedor = _parte(hijo(partes, "SellerParty"), comunes)
    comprador = _parte(hijo(partes, "BuyerParty"), comunes)
    if vendedor[0] == "ES" and vendedor[1] == empresa:
        tipo, tercero = "emitida", comprador
    elif comprador[0] == "ES" and comprador[1] == empresa:
        tipo, tercero = "recibida", vendedor
    else:
        raise ErrorFactura(f"{nombre}: la empresa ({empresa}) no es ni el vendedor ({vendedor[1]}) ni el comprador "
                           f"({comprador[1]})")
    if texto(raiz, "FileHeader", "InvoiceIssuerType") in ("RE", "TE"):
        comunes.append("Factura expedida por el destinatario o por un tercero: revisar")

    resultado = []
    for n, factura in enumerate(hijos(hijo(raiz, "Invoices"), "Invoice"), start=1):
        motivos = list(comunes)
        cab = hijo(factura, "InvoiceHeader")
        emision = hijo(factura, "InvoiceIssueData")
        etiqueta = f"{nombre} (factura {n})"
        moneda = texto(emision, "InvoiceCurrencyCode")
        if moneda != "EUR":
            motivos.append(f"Factura en {moneda}: los importes deben pasarse a euros a mano")
        clase = texto(cab, "InvoiceClass")
        rectificativa = clase in ("OR", "CR")
        if clase in ("CO", "CR", "CC"):
            motivos.append(f"Es una copia (clase {clase}), no el original: comprobar que no está ya registrada")
        if clase in ("OC", "CC"):
            motivos.append("Factura recapitulativa: revisar")
        if rectificativa and texto(cab, "Corrective", "CorrectionMethod") == "01":
            motivos.append("Rectificación íntegra (sustitución): comprobar los importes a mano")

        # Motivo de las operaciones al 0 % según las líneas (01 sujeta y exenta, 02 no sujeta)
        eventos = {texto(ev, "SpecialTaxableEventCode") for ev in todos(factura, "SpecialTaxableEvent")}
        pais = tercero[0]
        ue = pais != "ES" and pais in ESTADOS_MIEMBROS

        lineas = []
        for tax in hijos(hijo(factura, "TaxesOutputs"), "Tax"):
            codigo = texto(tax, "TaxTypeCode")
            if codigo != IVA:
                motivos.append(f"Impuesto de código {codigo} distinto del IVA (IGIC, IPSI…): no soportado, revisar")
                continue
            base = _importe(hijo(tax, "TaxableBase"))
            tipo_iva = porcentaje_a_centesimas(texto(tax, "TaxRate") or "0")
            cuota = _importe(hijo(tax, "TaxAmount")) if hijo(tax, "TaxAmount") is not None else 0
            recargo = texto(tax, "EquivalenceSurcharge")
            if recargo and a_centimos(recargo):
                motivos.append("Factura con recargo de equivalencia: no soportado, revisar")
            if tipo_iva:
                lineas.append(LineaIVA("sujeta", base, tipo_iva, cuota))
            elif ue:
                # Operación intracomunitaria: falta saber si son bienes o servicios (lo pedirá la revisión)
                lineas.append(LineaIVA("intracomunitaria", base, 0, 0))
            elif eventos == {"01"}:
                lineas.append(LineaIVA("exenta", base))
            elif eventos == {"02"}:
                lineas.append(LineaIVA("no_sujeta", base))
            else:
                motivos.append("IVA al 0 %: indica si es exenta, no sujeta o con inversión del sujeto pasivo")
                lineas.append(LineaIVA("exenta", base))

        retenciones = []
        for tax in hijos(hijo(factura, "TaxesWithheld"), "Tax"):
            if texto(tax, "TaxTypeCode") != IRPF:
                motivos.append(f"Retención de código {texto(tax, 'TaxTypeCode')} distinta del IRPF: revisar")
                continue
            retenciones.append(Retencion(clave_retencion, _importe(hijo(tax, "TaxableBase")),
                                         porcentaje_a_centesimas(texto(tax, "TaxRate") or "0"),
                                         _importe(hijo(tax, "TaxAmount")) if hijo(tax, "TaxAmount") is not None else 0))
        if len({r.clave for r in retenciones}) < len(retenciones):
            motivos.append("Varias retenciones de IRPF en la misma factura: revisar")
            retenciones = retenciones[:1]

        simplificada = texto(cab, "InvoiceDocumentType") == "FA"
        nif_tercero, nombre_tercero = tercero[1], tercero[2]
        if not nif_tercero and simplificada and tipo == "emitida":
            nif_tercero, nombre_tercero = SIN_NIF, "Clientes sin identificar (facturas simplificadas)"
        operacion = texto(emision, "OperationDate")
        datos = DatosFactura(
            tipo=tipo, nif=nif_tercero, nombre=nombre_tercero, pais=pais,
            serie=texto(cab, "InvoiceSeriesCode") or "", numero=texto(cab, "InvoiceNumber") or "",
            fecha_expedicion=_fecha(texto(emision, "IssueDate"), etiqueta),
            fecha_operacion=_fecha(operacion, etiqueta) if operacion else None,
            total=_importe(hijo(hijo(factura, "InvoiceTotals"), "InvoiceTotal")),
            lineas=tuple(lineas), retenciones=tuple(retenciones), rectificativa=rectificativa,
            origen="facturae", simplificada=simplificada,
        )
        resultado.append(FacturaElectronica(etiqueta, datos, motivos))
    if not resultado:
        raise ErrorFactura(f"{nombre}: el fichero Facturae no contiene facturas")
    return resultado
