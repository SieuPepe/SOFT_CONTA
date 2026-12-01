"""Paquetes normativos por territorio y ejercicio (SPEC §4 «Paquetes normativos»).

Estructura en disco::

    rules/territories/<territorio>/<ejercicio>/
        paquete.json   # modelos, plazos, tablas, índice normativo (con fuentes)
        sello.json     # huellas SHA-256 de los ficheros + firma

Antes de usar un paquete se comprueba su sello. La firma digital real de los
paquetes publicados se hará con la clave del entorno administrador (Fase 3);
hasta entonces solo se admiten paquetes «desarrollo» con huellas correctas.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from rules.common import borradores, condiciones

CAMPOS_PERFIL = {
    "territorio", "ejercicio", "empresa_id", "forma_juridica", "regimen_iva",
    "tiene_empleados", "paga_profesionales", "tiene_alquileres", "sii", "gran_empresa",
    "operaciones_intracomunitarias", "intracomunitarias_mensual",
}
ESTADOS_VERIFICACION = ("verificado", "por_verificar")


class PaqueteInvalido(Exception):
    pass


class PaqueteNoEncontrado(LookupError):
    pass


class VerificadorFirma(Protocol):
    def verificar(self, contenido: bytes, firma: dict[str, Any], estado: str) -> None:
        """Lanza PaqueteInvalido si la firma no es válida."""


class VerificadorDesarrollo:
    """Solo acepta paquetes en estado «desarrollo» (sin firma criptográfica).

    PENDIENTE (Fase 3): verificador con clave pública del entorno administrador.
    """

    def verificar(self, contenido: bytes, firma: dict[str, Any], estado: str) -> None:
        if estado != "desarrollo":
            raise PaqueteInvalido(
                "Paquete publicado sin verificador de firma disponible: no se puede usar"
            )
        if firma.get("tipo") != "ninguna":
            raise PaqueteInvalido("Tipo de firma no admitido por el verificador de desarrollo")


@dataclass(frozen=True)
class Fuente:
    referencia: str
    verificacion: str  # verificado | por_verificar
    nota: str = ""


@dataclass(frozen=True)
class Modelo:
    codigo: str
    nombre: str
    aplica_si: dict[str, Any]
    periodicidad: list[dict[str, Any]]
    fuente: Fuente
    borrador: dict[str, Any] | None = None
    categoria: str | None = None   # p. ej. iva_periodico: permite al chat y a los informes ser independientes del código


@dataclass(frozen=True)
class Paquete:
    territorio: str
    ejercicio: int
    version: str
    estado: str
    modelos: tuple[Modelo, ...]
    plazos: tuple[dict[str, Any], ...]
    tablas: dict[str, Any]
    indice_normativo: tuple[dict[str, Any], ...]
    pendientes: tuple[dict[str, Any], ...]
    ruta: Path = field(compare=False)
    sin_plazo: tuple[dict[str, Any], ...] = ()   # periodos que aplican y aún no tienen fecha oficial publicada


def huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def sellar(directorio: Path) -> dict[str, Any]:
    """Genera ``sello.json`` (lo usa el entorno administrador)."""
    ficheros = sorted(p for p in directorio.iterdir() if p.is_file() and p.name != "sello.json")
    sello = {
        "ficheros": {p.name: huella(p) for p in ficheros},
        "firma": {"tipo": "ninguna"},
    }
    (directorio / "sello.json").write_text(json.dumps(sello, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return sello


def _fuente(d: dict[str, Any], donde: str) -> Fuente:
    if not isinstance(d, dict) or not d.get("referencia"):
        raise PaqueteInvalido(f"{donde}: todo dato normativo necesita su fuente")
    if d.get("verificacion") not in ESTADOS_VERIFICACION:
        raise PaqueteInvalido(f"{donde}: «verificacion» debe ser {ESTADOS_VERIFICACION}")
    return Fuente(d["referencia"], d["verificacion"], d.get("nota", ""))


PERIODOS = {
    "mensual": tuple(f"{m:02d}" for m in range(1, 13)),
    "trimestral": ("1T", "2T", "3T", "4T"),
    "anual": ("anual",),
}


def _validar_plazo(plazo: dict[str, Any], modelos: set[str], n: int) -> None:
    """Un plazo: {"modelo", "periodicidad", "periodo", "vence": "AAAA-MM-DD", "fuente"}."""
    from datetime import date

    _fuente(plazo.get("fuente"), f"Plazo {n}")
    if plazo.get("modelo") not in modelos:
        raise PaqueteInvalido(f"Plazo {n}: modelo desconocido {plazo.get('modelo')!r}")
    if plazo.get("periodicidad") not in PERIODOS:
        raise PaqueteInvalido(f"Plazo {n}: periodicidad no válida {plazo.get('periodicidad')!r}")
    if plazo.get("periodo") not in PERIODOS[plazo["periodicidad"]]:
        raise PaqueteInvalido(f"Plazo {n}: periodo {plazo.get('periodo')!r} no válido para {plazo['periodicidad']}")
    try:
        date.fromisoformat(plazo.get("vence", ""))
    except (TypeError, ValueError):
        raise PaqueteInvalido(f"Plazo {n}: fecha de vencimiento no válida {plazo.get('vence')!r}") from None


def cargar(directorio: Path, verificador: VerificadorFirma | None = None) -> Paquete:
    verificador = verificador or VerificadorDesarrollo()
    ruta_paquete = directorio / "paquete.json"
    ruta_sello = directorio / "sello.json"
    if not ruta_paquete.exists():
        raise PaqueteNoEncontrado(str(directorio))
    if not ruta_sello.exists():
        raise PaqueteInvalido(f"Paquete sin sello: {directorio}")
    sello = json.loads(ruta_sello.read_text("utf-8"))
    presentes = {p.name for p in directorio.iterdir() if p.is_file() and p.name != "sello.json"}
    if presentes != set(sello.get("ficheros", {})):
        raise PaqueteInvalido(f"Los ficheros del paquete no coinciden con el sello: {directorio}")
    for nombre, esperada in sello["ficheros"].items():
        if huella(directorio / nombre) != esperada:
            raise PaqueteInvalido(f"El fichero {nombre} ha sido modificado tras sellar el paquete")
    contenido = ruta_paquete.read_bytes()
    datos = json.loads(contenido.decode("utf-8"))
    verificador.verificar(contenido, sello.get("firma", {}), datos.get("estado", ""))

    for clave in ("territorio", "ejercicio", "version", "estado", "modelos"):
        if clave not in datos:
            raise PaqueteInvalido(f"Falta «{clave}» en {ruta_paquete}")
    if datos["territorio"] != directorio.parent.name or str(datos["ejercicio"]) != directorio.name:
        raise PaqueteInvalido("El territorio/ejercicio del paquete no coincide con su carpeta")

    modelos = []
    for m in datos["modelos"]:
        donde = f"Modelo {m.get('codigo')}"
        condiciones.validar(m["aplica_si"], CAMPOS_PERFIL)
        for p in m.get("periodicidad", []):
            if "si" in p:
                condiciones.validar(p["si"], CAMPOS_PERFIL)
        for p in m.get("periodicidad", []):
            if p.get("valor") not in PERIODOS:
                raise PaqueteInvalido(f"{donde}: periodicidad no válida {p.get('valor')!r}")
        borrador = m.get("borrador")
        if borrador is not None:
            try:
                borradores.validar(borrador)
            except borradores.BorradorInvalido as exc:
                raise PaqueteInvalido(f"{donde}: {exc}") from exc
            for p in borrador.get("liquida_periodo", []):
                if "si" in p:
                    condiciones.validar(p["si"], CAMPOS_PERFIL)
                if p.get("valor") not in PERIODOS["mensual"] + PERIODOS["trimestral"]:
                    raise PaqueteInvalido(f"{donde}: periodo de liquidación no válido {p.get('valor')!r}")
            _fuente(borrador.get("fuente"), f"{donde} (borrador)")
        modelos.append(
            Modelo(
                codigo=str(m["codigo"]),
                nombre=m["nombre"],
                aplica_si=m["aplica_si"],
                periodicidad=list(m.get("periodicidad", [])),
                fuente=_fuente(m.get("fuente"), donde),
                borrador=borrador,
                categoria=m.get("categoria"),
            )
        )
    codigos = [m.codigo for m in modelos]
    if len(codigos) != len(set(codigos)):
        raise PaqueteInvalido("Hay modelos repetidos en el paquete")
    for nombre, tabla in datos.get("tablas", {}).items():
        _fuente(tabla.get("fuente") if isinstance(tabla, dict) else None, f"Tabla {nombre}")
    vistos_plazos: set[tuple] = set()
    for n, plazo in enumerate(datos.get("plazos", [])):
        _validar_plazo(plazo, set(codigos), n + 1)
        clave = (plazo["modelo"], plazo["periodicidad"], plazo["periodo"])
        if clave in vistos_plazos:
            raise PaqueteInvalido(f"Plazo {n + 1}: repetido para {clave}")
        vistos_plazos.add(clave)

    return Paquete(
        territorio=datos["territorio"],
        ejercicio=int(datos["ejercicio"]),
        version=str(datos["version"]),
        estado=datos["estado"],
        modelos=tuple(modelos),
        plazos=tuple(datos.get("plazos", [])),
        tablas=dict(datos.get("tablas", {})),
        indice_normativo=tuple(datos.get("indice_normativo", [])),
        pendientes=tuple(datos.get("pendientes", [])),
        ruta=directorio,
        sin_plazo=tuple(datos.get("plazos_sin_publicar", [])),
    )
