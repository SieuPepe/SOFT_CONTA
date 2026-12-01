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


def pdf_con_formularios(etiquetas: list[tuple[float, float, str]], valores: list[tuple[float, float, str]]) -> bytes:
    """Como los PDF de algunos programas de TicketBAI: las etiquetas en la página y cada dato en un
    formulario interno (Form XObject) con su propia fuente, colocado con «cm» y precedido de un Tm
    que no le corresponde (así lo hacen; pypdf colocaba mal esos datos, R010)."""
    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    pagina = ("BT /F1 8 Tf " + " ".join(f"1 0 0 1 {x:.1f} {y:.1f} Tm ({esc(t)}) Tj" for x, y, t in etiquetas) + " ET ")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        None,  # página
        None,  # contenido
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    xobjs = []
    for k, (x, y, t) in enumerate(valores):
        cuerpo = f"q BT 1 0 0 1 2 2 Tm /F1 9 Tf ({esc(t)}) Tj ET Q".encode("cp1252", errors="replace")
        objetos.append(b"<< /Type /XObject /Subtype /Form /BBox [0 0 300 12] /Matrix [1 0 0 1 0 0] "
                       b"/Resources << /Font << /F1 5 0 R >> >> /Length %d >>\nstream\n" % len(cuerpo) + cuerpo +
                       b"\nendstream")
        xobjs.append(f"/X{k} {len(objetos)} 0 R")
        pagina += f"BT 1 0 0 1 90 195 Tm ET q 1 0 0 1 {x:.1f} {y:.1f} cm /X{k} Do Q "
    contenido = pagina.encode("cp1252", errors="replace")
    objetos[2] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> "
                  b"/XObject << " + " ".join(xobjs).encode() + b" >> >> /Contents 4 0 R >>")
    objetos[3] = b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream"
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
