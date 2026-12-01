"""Comprobación del equipo (python -m app comprobar)."""

from core import diagnostico as d
from core.invoices import ocr


def test_informe_codigos():
    ok = d.Comprobacion("a", True, "", True)
    opcional = d.Comprobacion("b", False, "", False)
    obligatoria = d.Comprobacion("c", False, "", True)
    assert d.informe([ok])[1] == 0
    lineas, codigo = d.informe([ok, opcional])
    assert codigo == 1 and any(l.startswith("[AVISO] b") for l in lineas)
    lineas, codigo = d.informe([ok, opcional, obligatoria])
    assert codigo == 2 and any(l.startswith("[FALTA] c") for l in lineas)


def test_sin_tesseract_solo_avisa(monkeypatch):
    def falta():
        raise ocr.OCRNoDisponible("no instalado")
    monkeypatch.setattr(ocr, "tesseract", falta)
    r = {c.nombre: c for c in d.comprobar_equipo()}
    t = r["Tesseract OCR (fotos y PDF escaneados)"]
    assert not t.correcto and not t.obligatoria and "no instalado" in t.detalle
    assert r["Paquetes normativos"].correcto


def test_carpeta_de_idiomas_propia(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "tesseract", lambda: "tesseract")
    monkeypatch.delenv("SOFT_CONTA_TESSDATA", raising=False)
    assert ocr._orden() == ["tesseract"]
    monkeypatch.setenv("SOFT_CONTA_TESSDATA", str(tmp_path))
    assert ocr._orden() == ["tesseract", "--tessdata-dir", str(tmp_path)]
    monkeypatch.setenv("SOFT_CONTA_TESSDATA", str(tmp_path / "no_existe"))
    assert ocr._orden() == ["tesseract"]


def test_orden_comprobar_no_crea_base_de_datos(tmp_path, monkeypatch, capsys):
    from app.__main__ import main
    monkeypatch.chdir(tmp_path)
    assert main(["comprobar"]) in (0, 1)
    assert "Comprobación del equipo" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
