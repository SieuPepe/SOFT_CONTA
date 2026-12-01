"""Utilidades de pruebas para OCR: convertir un PDF en «foto» o en «PDF escaneado».
Necesitan pdftoppm (poppler) y Pillow; si no están, las pruebas de OCR se omiten."""

from __future__ import annotations

import io
import random
import shutil
import subprocess
import tempfile
from pathlib import Path


def disponible() -> bool:
    try:
        from core.invoices import ocr

        ocr.tesseract()
        ocr.idiomas()
        import PIL  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return shutil.which("pdftoppm") is not None


def rasterizar(pdf_bytes: bytes, ppp: int = 200) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "f.pdf").write_bytes(pdf_bytes)
        subprocess.run(["pdftoppm", "-r", str(ppp), "-png", "-singlefile", "f.pdf", "pag"], cwd=tmp, check=True,
                       capture_output=True)
        return (Path(tmp) / "pag.png").read_bytes()


def foto(png: bytes, rnd: random.Random, calidad: str = "normal") -> bytes:
    """Simula una foto o un escaneo: leve giro, desenfoque y compresión JPEG."""
    from PIL import Image, ImageFilter

    with Image.open(io.BytesIO(png)) as im:
        im = im.convert("L")
        if calidad == "mala":
            im = im.resize((im.width // 3, im.height // 3)).filter(ImageFilter.GaussianBlur(1.5))
        else:
            im = im.rotate(rnd.uniform(-0.8, 0.8), expand=True, fillcolor=255)
            if rnd.random() < 0.5:
                im = im.filter(ImageFilter.GaussianBlur(0.6))
        salida = io.BytesIO()
        im.save(salida, format="JPEG", quality=rnd.randint(60, 90) if calidad != "mala" else 20)
        return salida.getvalue()


def pdf_escaneado(imagen: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(imagen)) as im:
        salida = io.BytesIO()
        im.convert("RGB").save(salida, format="PDF", resolution=200)
        return salida.getvalue()
