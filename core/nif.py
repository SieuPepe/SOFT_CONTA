"""Validación del NIF español (común a todos los territorios).

Algoritmo de dígito de control: Orden EHA/451/2008 (personas jurídicas) y
Real Decreto 1065/2007 (personas físicas / NIE).
"""

from __future__ import annotations

import re

_LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"
_LETRAS_CONTROL_CIF = "JABCDEFGHI"
_ENTIDADES = "ABCDEFGHJNPQRSUVW"


def normalizar(nif: str) -> str:
    return re.sub(r"[\s\-.]", "", nif or "").upper()


def es_persona_juridica(nif: str) -> bool:
    nif = normalizar(nif)
    return bool(nif) and nif[0] in _ENTIDADES


def validar(nif: str) -> bool:
    nif = normalizar(nif)
    if re.fullmatch(r"[0-9]{8}[A-Z]", nif):
        return _LETRAS_DNI[int(nif[:8]) % 23] == nif[8]
    if re.fullmatch(r"[XYZ][0-9]{7}[A-Z]", nif):
        numero = "XYZ".index(nif[0])
        return _LETRAS_DNI[int(f"{numero}{nif[1:8]}") % 23] == nif[8]
    if re.fullmatch(r"[KLM][0-9]{7}[A-Z]", nif):
        return _LETRAS_DNI[int(nif[1:8]) % 23] == nif[8]
    if re.fullmatch(rf"[{_ENTIDADES}][0-9]{{7}}[0-9A-J]", nif):
        digitos = nif[1:8]
        pares = sum(int(digitos[i]) for i in (1, 3, 5))
        impares = 0
        for i in (0, 2, 4, 6):
            doble = int(digitos[i]) * 2
            impares += doble // 10 + doble % 10
        control = (10 - (pares + impares) % 10) % 10
        letra = _LETRAS_CONTROL_CIF[control]
        ultimo = nif[8]
        if nif[0] in "NPQRSW":
            return ultimo == letra
        if nif[0] in "ABEH":
            return ultimo == str(control)
        return ultimo in (str(control), letra)
    return False
