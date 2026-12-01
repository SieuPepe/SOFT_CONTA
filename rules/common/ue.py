"""Estados miembros de la Unión Europea (común a todos los territorios).

Códigos ISO 3166-1 alfa-2; Grecia usa «EL» como prefijo del NIF-IVA (VIES).
Fuente: lista de Estados miembros de la UE (27 desde el 1-2-2020). Revisar si cambia la composición de la UE.
"""

ESTADOS_MIEMBROS = frozenset({
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "GR", "ES", "FI", "FR", "HR", "HU", "IE", "IT",
    "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
})
PREFIJO_IVA = {"GR": "EL"}


def nif_iva(pais: str, nif: str) -> str:
    """NIF-IVA comunitario: prefijo del país + número (si el número no lo trae ya)."""
    prefijo = PREFIJO_IVA.get(pais, pais)
    nif = nif.replace(" ", "").upper()
    return nif if nif.startswith(prefijo) else f"{prefijo}{nif}"
