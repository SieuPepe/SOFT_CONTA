"""Escritor mínimo de PDF con texto (solo para pruebas y agentes; independiente del programa)."""

from __future__ import annotations

import io
import zlib


def pdf(lineas: list[tuple[float, float, str]], comprimir: bool = True, tamano: int = 10) -> bytes:
    """Una página A4 con textos en Helvetica: lista de (x, y, texto)."""
    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    contenido = (f"BT /F1 {tamano} Tf " + " ".join(f"1 0 0 1 {x:.1f} {y:.1f} Tm ({esc(t)}) Tj" for x, y, t in lineas)
                 + " ET").encode("cp1252", errors="replace")
    filtro = b""
    if comprimir:
        contenido = zlib.compress(contenido)
        filtro = b" /Filter /FlateDecode"
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d%s >>\nstream\n" % (len(contenido), filtro) + contenido + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    salida = io.BytesIO()
    salida.write(b"%PDF-1.4\n")
    posiciones = []
    for n, obj in enumerate(objetos, start=1):
        posiciones.append(salida.tell())
        salida.write(b"%d 0 obj\n" % n + obj + b"\nendobj\n")
    xref = salida.tell()
    salida.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1))
    for p in posiciones:
        salida.write(b"%010d 00000 n \n" % p)
    salida.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref))
    return salida.getvalue()
