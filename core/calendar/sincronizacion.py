"""Datos que se podrán enviar al servidor central al validar la licencia (SPEC §6.4, P3).

Fase 0/1: no se envía nada (el servidor es de Fase 3). Esta función define y
limita QUÉ se enviaría: solo datos públicos de la empresa, su territorio y la
lista de declaraciones obligatorias con su estado. Nunca importes, facturas,
contabilidad ni empleados. Las pruebas comprueban que no se cuela nada más.
"""

from __future__ import annotations

from datetime import date

from core import accounting as cont
from core.calendar import vencimientos

CAMPOS_EMPRESA = ("nif", "razon_social", "domicilio_social", "territorio")
CAMPOS_VENCIMIENTO = ("modelo", "ejercicio", "periodo", "vence", "estado")


def datos_para_servidor(conn, motor, empresa_id: int, ejercicio: int, hoy: date) -> dict:
    e = cont.empresa(conn, empresa_id)
    lista, _ = vencimientos(conn, motor, empresa_id, ejercicio, hoy)
    return {
        "empresa": {c: e[c] for c in CAMPOS_EMPRESA},
        "declaraciones": [
            {"modelo": v.modelo, "ejercicio": v.ejercicio, "periodo": v.periodo,
             "vence": v.vence.isoformat() if v.vence else None,
             "estado": "presentada" if v.estado == "presentada" else "pendiente"}
            for v in lista
        ],
    }
