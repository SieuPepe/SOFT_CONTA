import pytest

from core import nif
from core.money import ImporteInvalido, a_centimos, formatear


@pytest.mark.parametrize("texto,esperado", [
    ("1234,56", 123456), ("1234.56", 123456), ("1.234,56", 123456), ("1,234.56", 123456),
    ("0,01", 1), ("-5", -500), ("", 0), (None, 0), ("1 000,00 €", 100000), (7, 700),
])
def test_a_centimos(texto, esperado):
    assert a_centimos(texto) == esperado


@pytest.mark.parametrize("texto", ["1.234", "1,234,5", "abc", "0,001", "1.2.3", "NaN", "Infinity", True])
def test_a_centimos_rechaza_ambiguos(texto):
    with pytest.raises(ImporteInvalido):
        a_centimos(texto)


def test_formatear():
    assert formatear(123456789) == "1.234.567,89"
    assert formatear(-5) == "-0,05"
    assert formatear(0) == "0,00"


@pytest.mark.parametrize("valor", ["B12345674", "A58818501", "12345678Z", "X1234567L", "b-12345674"])
def test_nif_validos(valor):
    assert nif.validar(valor)


@pytest.mark.parametrize("valor", ["B12345675", "12345678A", "", "Q1234567", "B1234567A"])
def test_nif_no_validos(valor):
    assert not nif.validar(valor)


def test_persona_juridica():
    assert nif.es_persona_juridica("B12345674")
    assert not nif.es_persona_juridica("12345678Z")
