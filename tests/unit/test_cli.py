from app.__main__ import main


def test_cli_flujo_completo(tmp_path, monkeypatch, capsys):
    bd = str(tmp_path / "bd.sqlite3")
    assert main(["--bd", bd, "instalar", "--admin", "ana"]) == 0
    monkeypatch.setattr("builtins.input", lambda *_: "s")
    assert main(["--bd", bd, "--usuario", "ana", "alta_empresa", "nif=B12345674",
                 "razon_social=Mi Empresa SL", "domicilio_social=C/ 1", "territorio=gipuzkoa"]) == 0
    assert main(["--bd", bd, "--usuario", "ana", "abrir_ejercicio", "empresa=B12345674", "ejercicio=2026"]) == 0
    for codigo in ("5720001", "1000001"):
        assert main(["--bd", bd, "--usuario", "ana", "crear_subcuenta", "empresa=1",
                     f"codigo={codigo}", f"nombre=Sub {codigo}"]) == 0
    assert main(["--bd", bd, "--usuario", "ana", "registrar_asiento", "empresa=1", "fecha=2026-01-02",
                 "concepto=Aportación", 'lineas=[{"subcuenta":"5720001","debe":"3000"},'
                 '{"subcuenta":"1000001","haber":"3000"}]']) == 0
    capsys.readouterr()
    assert main(["--bd", bd, "--usuario", "ana", "sumas_y_saldos", "empresa=1", "ejercicio=2026"]) == 0
    salida = capsys.readouterr().out
    assert "3.000,00" in salida and "Origen:" in salida

    monkeypatch.setattr("builtins.input", lambda *_: "n")
    assert main(["--bd", bd, "--usuario", "ana", "crear_subcuenta", "empresa=1",
                 "codigo=4300001", "nombre=X"]) == 1
    assert "No se ha cambiado nada" in capsys.readouterr().out
    assert main(["--bd", bd, "--usuario", "nadie", "acciones"]) == 2
