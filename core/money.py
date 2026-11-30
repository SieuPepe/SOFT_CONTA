"""Importes monetarios.

Todos los importes se guardan como enteros en céntimos de euro para que los
cálculos sean exactos (P4). Nunca se usa ``float`` para dinero.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


class ImporteInvalido(ValueError):
    pass


def a_centimos(valor: str | int | Decimal | None) -> int:
    """Convierte un importe escrito por una persona o un fichero a céntimos.

    Acepta ``1234,56``, ``1234.56``, ``1.234,56`` y ``1,234.56``. Si aparecen
    los dos separadores, el último es el decimal. Se rechaza cualquier valor
    con más de dos decimales (por ejemplo ``1.234`` sin más contexto), para no
    adivinar nunca una cifra.
    """
    if valor is None:
        return 0
    if isinstance(valor, bool):
        raise ImporteInvalido(f"Importe no válido: {valor!r}")
    if isinstance(valor, int):
        return valor * 100
    if isinstance(valor, Decimal):
        texto = format(valor, "f")
    else:
        texto = str(valor).strip().replace(" ", "").replace("€", "")
    if texto in ("", "-"):
        return 0
    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif "," in texto:
        if texto.count(",") > 1:
            raise ImporteInvalido(f"Importe ambiguo: {valor!r}")
        texto = texto.replace(",", ".")
    elif texto.count(".") > 1:
        raise ImporteInvalido(f"Importe ambiguo: {valor!r}")
    try:
        numero = Decimal(texto)
    except InvalidOperation as exc:
        raise ImporteInvalido(f"Importe no válido: {valor!r}") from exc
    if not numero.is_finite():
        raise ImporteInvalido(f"Importe no válido: {valor!r}")
    centimos = numero * 100
    if centimos != centimos.to_integral_value():
        raise ImporteInvalido(f"Importe con más de dos decimales: {valor!r}")
    return int(centimos)


def formatear(centimos: int) -> str:
    """Formato español: ``-1.234,56``."""
    signo = "-" if centimos < 0 else ""
    entero, cent = divmod(abs(centimos), 100)
    miles = f"{entero:,}".replace(",", ".")
    return f"{signo}{miles},{cent:02d}"
