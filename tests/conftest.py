import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from core.actions import Servicio, instalar  # noqa: E402
from core.db import conectar  # noqa: E402

NIF_PRUEBA = "B12345674"
NIF_PRUEBA_2 = "A58818501"


@pytest.fixture
def conn():
    c = conectar(":memory:")
    yield c
    c.close()


@pytest.fixture
def servicio(conn):
    return Servicio(conn)


@pytest.fixture
def admin(conn):
    return instalar(conn, "admin")


@pytest.fixture
def empresa(servicio, admin):
    """Empresa con ejercicio 2026 abierto y algunas subcuentas."""
    r = servicio.ejecutar_confirmado(admin, "alta_empresa", {
        "nif": NIF_PRUEBA, "razon_social": "Pruebas SL",
        "domicilio_social": "Calle Mayor 1, Donostia", "territorio": "gipuzkoa"})
    empresa_id = r.valor
    servicio.ejecutar_confirmado(admin, "abrir_ejercicio", {"empresa": empresa_id, "ejercicio": 2026})
    for codigo, nombre in [("5720001", "Banco principal"), ("4300001", "Cliente Uno"),
                           ("7000001", "Ventas"), ("4770001", "IVA repercutido 21%"),
                           ("1000001", "Capital social")]:
        servicio.ejecutar_confirmado(admin, "crear_subcuenta",
                                     {"empresa": empresa_id, "codigo": codigo, "nombre": nombre})
    return empresa_id
