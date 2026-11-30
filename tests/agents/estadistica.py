"""Garantía estadística de la batería (SPEC §13): límite superior de Clopper-Pearson."""

from __future__ import annotations

import math


def _cdf_binomial(k: int, n: int, p: float) -> float:
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    total = 0.0
    for i in range(k + 1):
        log = math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log1p(-p)
        total += math.exp(log)
    return min(total, 1.0)


def limite_superior(n: int, fallos: int, confianza: float = 0.95) -> float:
    """Tasa de error máxima compatible con ``fallos`` en ``n`` casos (unilateral).

    Con 0 fallos es exactamente 1 − (1 − confianza)^(1/n) ≈ 3/n.
    """
    if n <= 0:
        return 1.0
    if fallos >= n:
        return 1.0
    alfa = 1 - confianza
    if fallos == 0:
        return 1 - alfa ** (1 / n)
    bajo, alto = fallos / n, 1.0
    for _ in range(100):
        medio = (bajo + alto) / 2
        if _cdf_binomial(fallos, n, medio) > alfa:
            bajo = medio
        else:
            alto = medio
    return alto
