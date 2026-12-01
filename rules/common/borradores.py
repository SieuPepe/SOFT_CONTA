"""Motor genérico de borradores de modelos (casilla a casilla), SPEC §6.5 y P4.

La definición de cada modelo (qué líneas tiene, de qué datos sale cada una y
cómo se combinan) está en el paquete normativo del territorio. Aquí solo se
evalúa, de forma determinista y sin IA:

    {"id", "descripcion", "casilla", "suma": {"origen", "campo", "filtro"}}
    {"id", "descripcion", "casilla", "formula": {"sumar": [ids], "restar": [ids]}}

Orígenes: «iva» (líneas de los libros registro), «retenciones» (retenciones de
facturas recibidas) y otros que aún no existen (p. ej. «nominas», Fase 2): sus
líneas salen como «no disponible» y el borrador queda marcado como incompleto.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ORIGENES = {
    "iva": ({"libro", "clave", "tipo_iva", "deducible", "inversion", "rectificativa"}, {"base", "cuota"}),
    "retenciones": ({"clave"}, {"base", "cuota", "perceptores"}),
    "nominas": (set(), {"base", "cuota", "perceptores"}),
}


class BorradorInvalido(ValueError):
    pass


@dataclass(frozen=True)
class LineaBorrador:
    id: str
    descripcion: str
    casilla: str | None
    valor: int | None              # céntimos (o número de perceptores); None = dato no disponible
    tipo: str                      # importe | numero
    origen: str                    # explicación de dónde sale la cifra
    documentos: tuple[int, ...] = field(default_factory=tuple)  # facturas de origen


def validar(definicion: dict[str, Any]) -> None:
    if definicion.get("tipo") == "relacion_operadores":
        _validar_relacion(definicion)
        return
    lineas = definicion.get("lineas")
    if not isinstance(lineas, list) or not lineas:
        raise BorradorInvalido("El borrador no tiene líneas")
    vistos: set[str] = set()
    for l in lineas:
        ident = l.get("id")
        if not ident or ident in vistos:
            raise BorradorInvalido(f"Identificador de línea vacío o repetido: {ident!r}")
        if not l.get("descripcion"):
            raise BorradorInvalido(f"Línea {ident} sin descripción")
        if ("suma" in l) == ("formula" in l):
            raise BorradorInvalido(f"Línea {ident}: debe tener «suma» o «formula» (solo una)")
        if "suma" in l:
            s = l["suma"]
            if s.get("origen") not in ORIGENES:
                raise BorradorInvalido(f"Línea {ident}: origen desconocido {s.get('origen')!r}")
            filtros, campos = ORIGENES[s["origen"]]
            if s.get("campo") not in campos:
                raise BorradorInvalido(f"Línea {ident}: campo no válido {s.get('campo')!r}")
            sobran = set(s.get("filtro", {})) - filtros
            if sobran:
                raise BorradorInvalido(f"Línea {ident}: filtros no válidos {sorted(sobran)}")
        else:
            f = l["formula"]
            for ref in f.get("sumar", []) + f.get("restar", []):
                if ref not in vistos:
                    raise BorradorInvalido(f"Línea {ident}: la fórmula usa {ref!r}, que no está definida antes")
        vistos.add(ident)


def _cumple(fila: dict[str, Any], filtro: dict[str, Any]) -> bool:
    for campo, esperado in filtro.items():
        valor = fila[campo]
        if isinstance(esperado, list):
            if valor not in esperado:
                return False
        elif valor != esperado:
            return False
    return True


def _describir_filtro(origen: str, campo: str, filtro: dict[str, Any]) -> str:
    partes = []
    for k, v in filtro.items():
        if isinstance(v, bool):
            partes.append(f"{k}={'sí' if v else 'no'}")
        elif isinstance(v, list):
            partes.append(f"{k} en {', '.join(map(str, v))}")
        else:
            partes.append(f"{k}={v}")
    que = {"perceptores": "número de perceptores distintos", "base": "suma de bases", "cuota": "suma de cuotas"}[campo]
    return f"{que} de {origen}" + (f" ({'; '.join(partes)})" if partes else "")


# ---------------------------------------------------------------- Relación de operadores (p. ej. modelo 349)
#   {"tipo": "relacion_operadores",
#    "operaciones": [{"clave": "E", "descripcion": "…", "libro": "emitida", "naturaleza": "bienes"}, …]}
# Una línea por (clave, operador) con la suma de bases de las operaciones intracomunitarias del periodo.
# Las rectificativas van aparte: la persona debe indicar el periodo y la base rectificados.

def _validar_relacion(definicion: dict[str, Any]) -> None:
    operaciones = definicion.get("operaciones")
    if not isinstance(operaciones, list) or not operaciones:
        raise BorradorInvalido("La relación de operadores no define operaciones")
    vistas = set()
    for o in operaciones:
        if not o.get("clave") or not o.get("descripcion"):
            raise BorradorInvalido(f"Operación sin clave o descripción: {o!r}")
        if o.get("libro") not in ("emitida", "recibida") or o.get("naturaleza") not in ("bienes", "servicios"):
            raise BorradorInvalido(f"Operación {o.get('clave')}: libro o naturaleza no válidos")
        if (o["libro"], o["naturaleza"]) in vistas:
            raise BorradorInvalido(f"Operación repetida: {o['libro']} de {o['naturaleza']}")
        vistas.add((o["libro"], o["naturaleza"]))
    regla = definicion.get("periodicidad_por_importe")
    if regla is not None:
        if not isinstance(regla.get("umbral"), int) or regla.get("libro") not in ("emitida", "recibida") \
                or not regla.get("campo_perfil") or not isinstance(regla.get("trimestres_anteriores"), int):
            raise BorradorInvalido("«periodicidad_por_importe» incompleta (umbral, libro, campo_perfil, trimestres_anteriores)")


def _calcular_relacion(definicion, datos) -> tuple[list[LineaBorrador], list[str]]:
    from rules.common.ue import nif_iva

    grupos: dict[tuple, dict] = {}
    for o in definicion["operaciones"]:
        for f in datos.get("iva", []):
            if f["clave"] != "intracomunitaria" or f["libro"] != o["libro"] or f.get("naturaleza") != o["naturaleza"]:
                continue
            rect = bool(f["rectificativa"])
            clave = (rect, o["clave"], nif_iva(f["pais"], f["nif"]))
            g = grupos.setdefault(clave, {"nombre": f["nombre"], "pais": f["pais"], "base": 0, "docs": set(),
                                          "descripcion": o["descripcion"]})
            g["base"] += f["base"]
            g["docs"].add(f["factura_id"])
    lineas: list[LineaBorrador] = []
    totales: dict[str, int] = {}
    for (rect, clave, nif), g in sorted(grupos.items(), key=lambda x: (x[0][0], x[0][1], x[0][2])):
        prefijo = "Rectificación — " if rect else ""
        ident = f"{'R:' if rect else ''}{clave}:{nif}"
        lineas.append(LineaBorrador(
            ident, f"{prefijo}{clave} {g['descripcion']}: {g['nombre']} ({nif})", None, g["base"], "importe",
            f"suma de bases de las facturas intracomunitarias de {g['nombre']} ({g['pais']})" +
            (" que son rectificativas: indica en la declaración el periodo y la base rectificados" if rect else ""),
            tuple(sorted(g["docs"]))))
        if not rect:
            totales[clave] = totales.get(clave, 0) + g["base"]
    for o in definicion["operaciones"]:
        lineas.append(LineaBorrador(f"total_{o['clave']}", f"Total {o['clave']} {o['descripcion']}", None,
                                    totales.get(o["clave"], 0), "importe", f"suma de las líneas de clave {o['clave']}"))
    lineas.append(LineaBorrador("resultado", "Importe total declarado (declaración informativa, no se ingresa)", None,
                                sum(totales.values()), "importe", "suma de todos los totales"))
    return lineas, []


def calcular(definicion: dict[str, Any], datos: dict[str, list[dict[str, Any]]]) -> tuple[list[LineaBorrador], list[str]]:
    """Devuelve las líneas calculadas y la lista de líneas no disponibles."""
    if definicion.get("tipo") == "relacion_operadores":
        return _calcular_relacion(definicion, datos)
    resultado: list[LineaBorrador] = []
    valores: dict[str, int | None] = {}
    no_disponibles: list[str] = []
    for l in definicion["lineas"]:
        if "suma" in l:
            s = l["suma"]
            filtro = s.get("filtro", {})
            if s["origen"] not in datos:
                valor = None
                no_disponibles.append(l["descripcion"])
                docs: tuple[int, ...] = ()
            else:
                filas = [f for f in datos[s["origen"]] if _cumple(f, filtro)]
                if s["campo"] == "perceptores":
                    valor = len({f["tercero_id"] for f in filas})
                else:
                    valor = sum(f[s["campo"]] for f in filas)
                docs = tuple(sorted({f["factura_id"] for f in filas if f.get("factura_id")}))
            linea = LineaBorrador(l["id"], l["descripcion"], l.get("casilla"), valor,
                                  "numero" if s["campo"] == "perceptores" else "importe",
                                  _describir_filtro(s["origen"], s["campo"], filtro), docs)
        else:
            f = l["formula"]
            valor = sum(valores[r] or 0 for r in f.get("sumar", [])) - sum(valores[r] or 0 for r in f.get("restar", []))
            texto = " + ".join(f.get("sumar", []))
            if f.get("restar"):
                texto += " − " + " − ".join(f["restar"])
            linea = LineaBorrador(l["id"], l["descripcion"], l.get("casilla"), valor, "importe", texto)
        valores[l["id"]] = linea.valor
        resultado.append(linea)
    return resultado, no_disponibles
