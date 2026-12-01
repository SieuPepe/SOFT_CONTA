"""Importación de ficheros TicketBAI (XML de alta, esquema oficial 1.2, «urn:ticketbai:emision»).

Formato común a los tres territorios de la CAPV: sirve para las facturas emitidas
(la empresa es el emisor) y para las recibidas de proveedores con TicketBAI (la
empresa es un destinatario). Fuentes: XSD ticketbaiv1-2-2.xsd y «Anexo I:
Estructura y validaciones del fichero de alta TicketBAI» (Hacienda Foral de
Gipuzkoa), leídos el 2026-12-01.

Traducción al modelo de facturas del programa (lo no soportado va a revisión):
* Sujeta / NoExenta / S1 → «sujeta» (base, tipo, cuota de cada DetalleIVA).
* Sujeta / NoExenta / S2 (con inversión del sujeto pasivo) → «isp».
* Sujeta / Exenta / E5 (art. 25, entregas intracomunitarias) → «intracomunitaria» de bienes.
* Sujeta / Exenta / E1–E4, E6 → «exenta».
* NoSujeta / RL (reglas de localización) en PrestacionServicios a un destinatario de otro
  Estado de la UE → «intracomunitaria» de servicios (modelo 349); en otro caso → «no_sujeta».
* NoSujeta / OT, VT, IE → «no_sujeta» (VT: ventas por cuenta de terceros, a revisión).
* Naturaleza: DesgloseTipoOperacion/Entrega → bienes; PrestacionServicios → servicios.

No se comprueba la firma electrónica (XAdES) del fichero: se confía en su origen.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import replace
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

from core import nif as nif_mod
from core.invoices import SIN_NIF, DatosFactura, ErrorFactura, LineaIVA, Retencion, porcentaje_a_centesimas
from core.money import a_centimos
from rules.common.ue import ESTADOS_MIEMBROS

NAMESPACE = "urn:ticketbai:emision"
# Anexo I, L9: régimen general, exportación, criterio de caja y arrendamientos de local
# (11 sujeto a retención, 12 no sujeto, 13 ambos). El resto (regímenes especiales) va a revisión.
CLAVES_SOPORTADAS = {"01", "02", "07", "11", "12", "13"}


class FicheroTicketBAI:
    """Una factura TicketBAI ya traducida, con los motivos para revisarla."""

    def __init__(self, nombre: str, datos: DatosFactura, motivos: list[str]):
        self.nombre, self.datos, self.motivos = nombre, datos, motivos


def _local(etiqueta: str) -> str:
    return etiqueta.rsplit("}", 1)[-1]


def _hijo(nodo, nombre):
    if nodo is None:
        return None
    for h in nodo:
        if _local(h.tag) == nombre:
            return h
    return None


def _hijos(nodo, nombre):
    return [h for h in (nodo if nodo is not None else []) if _local(h.tag) == nombre]


def _texto(nodo, *ruta, defecto=None):
    for nombre in ruta:
        nodo = _hijo(nodo, nombre)
        if nodo is None:
            return defecto
    return (nodo.text or "").strip() if nodo is not None else defecto


def _fecha(texto: str) -> date:
    m = re.fullmatch(r"(\d{2})-(\d{2})-(\d{4})", texto or "")
    if not m:
        raise ErrorFactura(f"Fecha TicketBAI no válida: {texto!r} (se espera DD-MM-AAAA)")
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))


def _seguro(contenido: bytes) -> bytes:
    """El XML viene de fuera: se rechazan DTD y entidades (ataques de expansión)."""
    cabecera = contenido[:4096].upper()
    if b"<!DOCTYPE" in cabecera or b"<!ENTITY" in contenido.upper():
        raise ErrorFactura("El fichero XML contiene declaraciones DTD/ENTITY: no se procesa por seguridad")
    return contenido


def leer(contenido: bytes, nif_empresa: str, nombre: str = "fichero") -> FicheroTicketBAI:
    try:
        raiz = ET.fromstring(_seguro(contenido))
    except ET.ParseError as exc:
        raise ErrorFactura(f"{nombre}: no es un XML válido ({exc})") from exc
    if _local(raiz.tag) != "TicketBai" or not raiz.tag.startswith("{" + NAMESPACE):
        raise ErrorFactura(f"{nombre}: no es un fichero de alta TicketBAI (urn:ticketbai:emision)")
    version = _texto(raiz, "Cabecera", "IDVersionTBAI")
    motivos: list[str] = []
    if version != "1.2":
        motivos.append(f"Versión TicketBAI {version!r} no comprobada (se esperaba 1.2)")

    sujetos = _hijo(raiz, "Sujetos")
    emisor_nif = nif_mod.normalizar(_texto(sujetos, "Emisor", "NIF", defecto=""))
    emisor_nombre = _texto(sujetos, "Emisor", "ApellidosNombreRazonSocial", defecto="")
    destinatarios = _hijos(_hijo(sujetos, "Destinatarios"), "IDDestinatario")
    empresa = nif_mod.normalizar(nif_empresa)

    def identificar(d):
        nif = _texto(d, "NIF")
        if nif:
            return "ES", nif_mod.normalizar(nif)
        otro = _hijo(d, "IDOtro")
        pais = _texto(otro, "CodigoPais") or "ES"
        tipo_id = _texto(otro, "IDType")
        ident = (_texto(otro, "ID") or "").replace(" ", "").upper()
        if tipo_id != "02":
            motivos.append(f"Destinatario identificado con documento tipo {tipo_id} (no NIF-IVA): revisar")
        return pais, ident

    if emisor_nif == empresa:
        tipo = "emitida"
        if len(destinatarios) > 1 or _texto(sujetos, "VariosDestinatarios") == "S":
            motivos.append("Factura con varios destinatarios: se registra a nombre del primero")
        if destinatarios:
            pais, nif = identificar(destinatarios[0])
            nombre_tercero = _texto(destinatarios[0], "ApellidosNombreRazonSocial") or nif
        else:
            pais, nif, nombre_tercero = "ES", SIN_NIF, "Clientes sin identificar (facturas simplificadas)"
    elif any(_texto(d, "NIF") and nif_mod.normalizar(_texto(d, "NIF")) == empresa for d in destinatarios):
        tipo = "recibida"
        pais, nif, nombre_tercero = "ES", emisor_nif, emisor_nombre
    else:
        raise ErrorFactura(f"{nombre}: la empresa ({empresa}) no es ni el emisor ({emisor_nif}) ni un destinatario")
    if _texto(sujetos, "EmitidaPorTercerosODestinatario") in ("T", "D"):
        motivos.append("Factura emitida por un tercero o por el destinatario: revisar")

    factura = _hijo(raiz, "Factura")
    cab = _hijo(factura, "CabeceraFactura")
    datos = _hijo(factura, "DatosFactura")
    simplificada = _texto(cab, "FacturaSimplificada") == "S"
    rect = _hijo(cab, "FacturaRectificativa")
    rectificativa = rect is not None
    if rectificativa and _texto(rect, "Tipo") == "S":
        motivos.append("Rectificativa por sustitución: comprobar los importes a mano")

    for clave in _hijos(_hijo(datos, "Claves"), "IDClave"):
        valor = _texto(clave, "ClaveRegimenIvaOpTrascendencia")
        if valor not in CLAVES_SOPORTADAS:
            motivos.append(f"Clave de régimen {valor} (régimen especial u operación no soportada): revisar")

    destinatario_ue = tipo == "emitida" and pais != "ES" and pais in ESTADOS_MIEMBROS
    lineas: list[LineaIVA] = []
    desglose = _hijo(factura, "TipoDesglose")
    bloques = []
    por_factura = _hijo(desglose, "DesgloseFactura")
    if por_factura is not None:
        bloques.append((por_factura, None))
    por_operacion = _hijo(desglose, "DesgloseTipoOperacion")
    if por_operacion is not None:
        for nombre_bloque, naturaleza in (("PrestacionServicios", "servicios"), ("Entrega", "bienes")):
            b = _hijo(por_operacion, nombre_bloque)
            if b is not None:
                bloques.append((b, naturaleza))
    for bloque, naturaleza in bloques:
        sujeta = _hijo(bloque, "Sujeta")
        for det in _hijos(_hijo(sujeta, "Exenta"), "DetalleExenta"):
            causa = _texto(det, "CausaExencion")
            base = a_centimos(_texto(det, "BaseImponible"))
            if causa == "E5":
                lineas.append(LineaIVA("intracomunitaria", base, 0, 0, True, naturaleza or "bienes"))
            else:
                lineas.append(LineaIVA("exenta", base, 0, 0, True, naturaleza))
        for det in _hijos(_hijo(sujeta, "NoExenta"), "DetalleNoExenta"):
            tipo_no_exenta = _texto(det, "TipoNoExenta")
            for iva in _hijos(_hijo(det, "DesgloseIVA"), "DetalleIVA"):
                base = a_centimos(_texto(iva, "BaseImponible"))
                tipo_iva = porcentaje_a_centesimas(_texto(iva, "TipoImpositivo") or "0")
                cuota = a_centimos(_texto(iva, "CuotaImpuesto") or "0")
                if _texto(iva, "CuotaRecargoEquivalencia") or _texto(iva, "TipoRecargoEquivalencia"):
                    motivos.append("Factura con recargo de equivalencia: no soportado, revisar")
                if tipo_no_exenta == "S2":
                    if tipo == "emitida":
                        lineas.append(LineaIVA("isp", base, 0, 0, True, naturaleza))
                    else:
                        if not tipo_iva:
                            motivos.append("Inversión del sujeto pasivo sin tipo de IVA: indícalo para autoliquidarlo")
                        lineas.append(LineaIVA("isp", base, tipo_iva, cuota, True, naturaleza))
                else:
                    lineas.append(LineaIVA("sujeta", base, tipo_iva, cuota, True, naturaleza))
        for det in _hijos(_hijo(bloque, "NoSujeta"), "DetalleNoSujeta"):
            causa = _texto(det, "Causa")
            importe = a_centimos(_texto(det, "Importe"))
            if causa == "RL" and naturaleza == "servicios" and destinatario_ue:
                lineas.append(LineaIVA("intracomunitaria", importe, 0, 0, True, "servicios"))
            else:
                if causa == "VT":
                    motivos.append("Ventas por cuenta de terceros (no computables a efectos de IVA): revisar")
                lineas.append(LineaIVA("no_sujeta", importe, 0, 0, True, naturaleza))

    retenciones = []
    retencion = _texto(datos, "RetencionSoportada")
    if retencion and a_centimos(retencion):
        cuota_ret = a_centimos(retencion)
        base_ret = sum(l.base for l in lineas)
        tipo_ret = round(cuota_ret * 10000 / base_ret) if base_ret else 0
        arrendamiento = any(_texto(c, "ClaveRegimenIvaOpTrascendencia") in ("11", "13")
                            for c in _hijos(_hijo(datos, "Claves"), "IDClave"))
        retenciones.append(Retencion("arrendamiento" if arrendamiento else "actividades_economicas",
                                     base_ret, tipo_ret, cuota_ret))

    fecha_op = _texto(datos, "FechaOperacion")
    d = DatosFactura(
        tipo=tipo, nif=nif, nombre=nombre_tercero, pais=pais,
        serie=_texto(cab, "SerieFactura") or "", numero=_texto(cab, "NumFactura") or "",
        fecha_expedicion=_fecha(_texto(cab, "FechaExpedicionFactura")),
        fecha_operacion=_fecha(fecha_op) if fecha_op else None,
        total=a_centimos(_texto(datos, "ImporteTotalFactura")),
        lineas=tuple(lineas), retenciones=tuple(retenciones), rectificativa=rectificativa,
        origen="ticketbai", simplificada=simplificada,
    )
    if not lineas:
        motivos.append("El fichero no trae desglose de IVA")
    return FicheroTicketBAI(nombre, d, motivos)


def leer_fichero(ruta: str, nif_empresa: str) -> list[FicheroTicketBAI]:
    """Un .xml o un .zip con varios .xml."""
    p = Path(ruta)
    if p.suffix.lower() == ".zip":
        resultado = []
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                if info.filename.lower().endswith(".xml") and not info.is_dir():
                    if info.file_size > 5_000_000:
                        raise ErrorFactura(f"{info.filename}: demasiado grande para ser una factura")
                    resultado.append(leer(z.read(info), nif_empresa, info.filename))
        if not resultado:
            raise ErrorFactura("El ZIP no contiene ficheros XML")
        return resultado
    return [leer(p.read_bytes(), nif_empresa, p.name)]


def con_origen(f: FicheroTicketBAI, huella: str) -> DatosFactura:
    return replace(f.datos, origen=f"ticketbai:{huella}")
