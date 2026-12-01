"""Calculador independiente de los modelos 303, 111 y 115 (SPEC §13).

No usa el código de producción ni el paquete normativo: calcula cada línea
con su propio criterio a partir de las facturas generadas. Una diferencia de
un céntimo en cualquier línea = fallo.
"""

from __future__ import annotations

from datetime import date

PERIODOS = {"1T": (1, 3), "2T": (4, 6), "3T": (7, 9), "4T": (10, 12), **{f"{m:02d}": (m, m) for m in range(1, 13)}}


def _en_periodo(f, anio: int, periodo: str) -> bool:
    m1, m2 = PERIODOS[periodo]
    return f.fecha.year == anio and m1 <= f.fecha.month <= m2


def modelo_iva(facturas, anio: int, periodo: str) -> dict[str, int]:
    v: dict[str, int] = {}

    def suma(clave_linea: str, importe: int) -> None:
        v[clave_linea] = v.get(clave_linea, 0) + importe

    for f in facturas:
        if f.esperado != "contabilizar" or not _en_periodo(f, anio, periodo):
            continue
        for clave, tipo, base, cuota, deducible in f.lineas:
            if f.tipo == "emitida":
                if clave == "sujeta":
                    if f.rectificativa:
                        suma("modificaciones_base", base)
                        suma("modificaciones_cuota", cuota)
                    else:
                        suma(f"devengado_{tipo}_base", base)
                        suma(f"devengado_{tipo}_cuota", cuota)
                elif clave == "intracomunitaria":
                    suma("info_entregas_intra", base)
                elif clave == "exenta":
                    suma("info_exentas", base)
                else:  # no sujeta o con inversión del sujeto pasivo
                    suma("info_no_sujetas_isp", base)
                continue
            # Recibidas
            if clave == "intracomunitaria" and not f.rectificativa:
                suma("adq_intra_base", base)
                suma("adq_intra_cuota", cuota)
            if clave == "isp" and not f.rectificativa:
                suma("isp_base", base)
                suma("isp_cuota", cuota)
            if not deducible:
                continue
            if f.rectificativa:
                suma("rectificacion_deducciones_base", base)
                suma("rectificacion_deducciones_cuota", cuota)
            elif clave in ("sujeta", "isp"):
                destino = "interiores_inversion" if f.inversion else "interiores_corrientes"
                suma(f"{destino}_base", base)
                suma(f"{destino}_cuota", cuota)
            elif clave == "intracomunitaria":
                destino = "intra_inversion" if f.inversion else "intra_corrientes"
                suma(f"{destino}_base", base)
                suma(f"{destino}_cuota", cuota)
    devengado = sum(v.get(k, 0) for k in ("devengado_4_cuota", "devengado_10_cuota", "devengado_21_cuota",
                                          "adq_intra_cuota", "isp_cuota", "modificaciones_cuota"))
    deducir = sum(v.get(k, 0) for k in ("interiores_corrientes_cuota", "interiores_inversion_cuota",
                                        "intra_corrientes_cuota", "intra_inversion_cuota",
                                        "rectificacion_deducciones_cuota"))
    v.update(total_devengado=devengado, total_deducir=deducir, resultado=devengado - deducir)
    return v


def _retenciones(facturas, anio, periodo, clave_ret, prefijo):
    perceptores, base, cuota = set(), 0, 0
    for f in facturas:
        if f.esperado != "contabilizar" or f.tipo != "recibida" or not _en_periodo(f, anio, periodo):
            continue
        for clave, b, c in f.retenciones:
            if clave == clave_ret:
                perceptores.add(f.parametros["nif"])
                base += b
                cuota += c
    return {f"{prefijo}_perceptores": len(perceptores), f"{prefijo}_base": base, f"{prefijo}_retenciones": cuota}


def modelo_111(facturas, anio, periodo):
    v = _retenciones(facturas, anio, periodo, "actividades_economicas", "actividades")
    v["trabajo_retenciones"] = None  # sin nóminas en Fase 1
    v["resultado"] = v["actividades_retenciones"]
    return v


def modelo_115(facturas, anio, periodo):
    v = _retenciones(facturas, anio, periodo, "arrendamiento", "arrendamientos")
    v["resultado"] = v["arrendamientos_retenciones"]
    return v


def modelo_iva_anual(facturas, anio, periodo):
    """Gipuzkoa 2026: el 390 liquida el último trimestre (empresas sin perfil de gran empresa)."""
    return modelo_iva(facturas, anio, "4T")


CLAVES_349 = {("emitida", "bienes"): "E", ("recibida", "bienes"): "A", ("emitida", "servicios"): "S",
              ("recibida", "servicios"): "I"}


def modelo_349(facturas, anio, periodo):
    """Relación de operadores: suma de bases por (clave, NIF-IVA); rectificativas aparte."""
    v: dict[str, int] = {}
    totales = {c: 0 for c in CLAVES_349.values()}
    for f in facturas:
        if f.esperado != "contabilizar" or not _en_periodo(f, anio, periodo):
            continue
        pais = f.parametros.get("pais", "ES")
        nif = f.parametros["nif"]
        prefijo = "EL" if pais == "GR" else pais  # Grecia usa EL en el NIF-IVA (VIES)
        nif_iva = nif if nif.startswith(prefijo) else prefijo + nif
        for clave, tipo, base, cuota, deducible in f.lineas:
            if clave != "intracomunitaria":
                continue
            naturaleza = f.naturaleza
            letra = CLAVES_349[(f.tipo, naturaleza)]
            ident = f"{'R:' if f.rectificativa else ''}{letra}:{nif_iva}"
            v[ident] = v.get(ident, 0) + base
            if not f.rectificativa:
                totales[letra] += base
    for letra, total in totales.items():
        v[f"total_{letra}"] = total
    v["resultado"] = sum(totales.values())
    return v


# Por concepto (categoría del paquete), no por código: el código cambia con el territorio y el año.
CALCULADORES = {"iva_periodico": modelo_iva, "iva_anual": modelo_iva_anual,
                "retenciones_trabajo_actividades": modelo_111, "retenciones_arrendamientos": modelo_115,
                "intracomunitarias": modelo_349}
PERIODOS_DE = {"trimestral": ["1T", "2T", "3T", "4T"], "mensual": [f"{m:02d}" for m in range(1, 13)], "anual": ["anual"]}


def modelos_a_verificar(paquete):
    """(código, categoría, periodos) de los modelos con borrador del paquete."""
    resultado = []
    for m in paquete.modelos:
        if m.borrador and m.categoria in CALCULADORES:
            periodos = [p for per in sorted({x["valor"] for x in m.periodicidad}) for p in PERIODOS_DE[per]]
            resultado.append((m.codigo, m.categoria, periodos))
    return resultado
