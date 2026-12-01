"""OCR local con Tesseract para fotos y PDF escaneados (M1). Sin servicios externos (P1).

* Tesseract es un programa libre que se instala en el equipo (Windows: instalador de
  Tesseract; Linux: paquete tesseract-ocr) con los idiomas spa, eus y eng. Se busca en
  la variable SOFT_CONTA_TESSERACT, en el PATH o en la ruta habitual de Windows.
  Los idiomas pueden estar en otra carpeta (sin permisos de administrador): variable
  SOFT_CONTA_TESSDATA (la prepara installer/preparar_pc.ps1).
* Las páginas de un PDF escaneado se extraen con pypdf y Pillow.
* Todo lo leído por OCR va a revisión (lo decide el lector): una cifra mal reconocida
  puede pasar desapercibida.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from core.invoices import ErrorFactura

RUTAS_WINDOWS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")
IDIOMAS_PREFERIDOS = ("spa", "eus", "eng")
MAX_PAGINAS = 5


class OCRNoDisponible(ErrorFactura):
    pass


def es_imagen(contenido: bytes) -> str | None:
    if contenido[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if contenido[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if contenido[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tif"
    return None


@lru_cache(maxsize=1)
def tesseract() -> str:
    candidatos = [os.environ.get("SOFT_CONTA_TESSERACT"), shutil.which("tesseract"), *RUTAS_WINDOWS]
    for c in candidatos:
        if c and Path(c).exists():
            return c
    raise OCRNoDisponible("Para leer fotos y PDF escaneados hay que instalar Tesseract OCR (gratuito y local) "
                          "con los idiomas español, euskera e inglés")


def carpeta_idiomas() -> str | None:
    """Carpeta de idiomas del programa: SOFT_CONTA_TESSDATA o, si no está, la que deja installer/preparar_pc.ps1
    (%LOCALAPPDATA%\\SOFT_CONTA\\tessdata), para no depender de abrir una ventana nueva tras instalar."""
    candidatos = [os.environ.get("SOFT_CONTA_TESSDATA")]
    if os.environ.get("LOCALAPPDATA"):
        candidatos.append(str(Path(os.environ["LOCALAPPDATA"]) / "SOFT_CONTA" / "tessdata"))
    return next((c for c in candidatos if c and (Path(c) / "spa.traineddata").is_file()), None)


def _orden() -> list[str]:
    """Tesseract y, si existe, la carpeta de idiomas del programa."""
    carpeta = carpeta_idiomas()
    return [tesseract(), "--tessdata-dir", carpeta] if carpeta else [tesseract()]


@lru_cache(maxsize=1)
def idiomas() -> str:
    try:
        salida = subprocess.run([*_orden(), "--list-langs"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise OCRNoDisponible(f"Tesseract no responde ({exc})") from exc
    disponibles = {l.strip() for l in salida.splitlines()[1:]}
    elegidos = [i for i in IDIOMAS_PREFERIDOS if i in disponibles]
    if "spa" not in elegidos:
        raise OCRNoDisponible("Falta el idioma español (spa) de Tesseract")
    return "+".join(elegidos)


def _preparar(imagen_bytes: bytes) -> bytes:
    """Escala de grises y, si la imagen es pequeña, ampliación (Tesseract rinde mejor a ~300 ppp)."""
    try:
        from PIL import Image
    except ImportError:
        return imagen_bytes  # sin Pillow, se pasa tal cual a Tesseract
    with Image.open(io.BytesIO(imagen_bytes)) as im:
        im = im.convert("L")
        if im.width < 1600:
            factor = 1600 / im.width
            im = im.resize((round(im.width * factor), round(im.height * factor)))
        salida = io.BytesIO()
        im.save(salida, format="PNG")
        return salida.getvalue()


def reconocer(imagen_bytes: bytes) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / "pagina.png"
        ruta.write_bytes(_preparar(imagen_bytes))
        try:
            r = subprocess.run([*_orden(), str(ruta), "stdout", "-l", idiomas(), "--psm", "6"],
                               capture_output=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise ErrorFactura("El OCR ha tardado demasiado") from exc
        except OSError as exc:
            raise OCRNoDisponible(f"No se puede ejecutar Tesseract ({exc})") from exc
        if r.returncode != 0:
            raise ErrorFactura(f"El OCR ha fallado: {r.stderr.decode('utf-8', 'replace')[:200]}")
        # En Windows Tesseract devuelve finales de línea \r\n: se unifican para que el lector sea igual en todos los equipos
        return r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


def imagenes_de_pdf(contenido: bytes) -> list[bytes]:
    """Imágenes de las páginas de un PDF escaneado (la mayor de cada página)."""
    from pypdf import PdfReader

    try:
        from PIL import Image  # noqa: F401 - pypdf la necesita para decodificar las imágenes
    except ImportError as exc:
        raise OCRNoDisponible("Para leer PDF escaneados hace falta la biblioteca Pillow") from exc
    resultado = []
    for pagina in PdfReader(io.BytesIO(contenido)).pages[:MAX_PAGINAS]:
        imagenes = list(pagina.images)
        if not imagenes:
            continue
        mayor = max(imagenes, key=lambda i: len(i.data))
        salida = io.BytesIO()
        mayor.image.save(salida, format="PNG")
        resultado.append(salida.getvalue())
    return resultado
