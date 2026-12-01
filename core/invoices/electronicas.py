"""Facturas electrónicas en XML: detecta el formato de cada fichero (TicketBAI o Facturae)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from core.invoices import ErrorFactura, facturae, ticketbai
from core.invoices.xmlseguro import parsear

FORMATOS = "TicketBAI (1.2) y Facturae (3.2, 3.2.1, 3.2.2)"


def leer(contenido: bytes, nif_empresa: str, nombre: str, clave_retencion: str) -> list:
    raiz = parsear(contenido, nombre)
    if facturae.es_facturae(raiz):
        return facturae.leer(contenido, nif_empresa, nombre, clave_retencion)
    if raiz.tag.startswith("{" + ticketbai.NAMESPACE):
        return [ticketbai.leer(contenido, nif_empresa, nombre)]
    raise ErrorFactura(f"{nombre}: formato XML no reconocido (se admiten {FORMATOS})")


def leer_fichero(ruta: str, nif_empresa: str, clave_retencion: str = "actividades_economicas") -> list:
    """Un .xml o un .zip con varios .xml (pueden mezclarse formatos)."""
    p = Path(ruta)
    if p.suffix.lower() == ".zip":
        resultado = []
        with zipfile.ZipFile(p) as z:
            for info in z.infolist():
                if info.filename.lower().endswith(".xml") and not info.is_dir():
                    if info.file_size > 20_000_000:
                        raise ErrorFactura(f"{info.filename}: demasiado grande")
                    resultado += leer(z.read(info), nif_empresa, info.filename, clave_retencion)
        if not resultado:
            raise ErrorFactura("El ZIP no contiene ficheros XML")
        return resultado
    return leer(p.read_bytes(), nif_empresa, p.name, clave_retencion)
