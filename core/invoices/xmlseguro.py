"""Lectura segura de XML de facturas recibidas de fuera (TicketBAI, Facturae…)."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from core.invoices import ErrorFactura


def parsear(contenido: bytes, nombre: str):
    """Rechaza DTD y entidades (ataques de expansión) antes de parsear."""
    if b"<!DOCTYPE" in contenido[:4096].upper() or b"<!ENTITY" in contenido.upper():
        raise ErrorFactura(f"{nombre}: el XML contiene declaraciones DTD/ENTITY; no se procesa por seguridad")
    try:
        return ET.fromstring(contenido)
    except ET.ParseError as exc:
        raise ErrorFactura(f"{nombre}: no es un XML válido ({exc})") from exc


def local(etiqueta: str) -> str:
    return etiqueta.rsplit("}", 1)[-1]


def espacio(etiqueta: str) -> str:
    return etiqueta[1:].split("}", 1)[0] if etiqueta.startswith("{") else ""


def hijo(nodo, nombre):
    if nodo is None:
        return None
    for h in nodo:
        if local(h.tag) == nombre:
            return h
    return None


def hijos(nodo, nombre):
    return [h for h in (nodo if nodo is not None else []) if local(h.tag) == nombre]


def texto(nodo, *ruta, defecto=None):
    for nombre in ruta:
        nodo = hijo(nodo, nombre)
        if nodo is None:
            return defecto
    return (nodo.text or "").strip() if nodo is not None else defecto


def todos(nodo, nombre):
    """Todos los descendientes con ese nombre local."""
    return [n for n in nodo.iter() if local(n.tag) == nombre]


def es_xml(contenido: bytes) -> bool:
    return bool(re.match(rb"\s*(<\?xml|<)", contenido[:200].lstrip(b"\xef\xbb\xbf")))
