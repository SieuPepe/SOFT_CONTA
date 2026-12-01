"""Acciones de facturas, terceros y libros registro de IVA (M1, M2)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from core import accounting as cont
from core import invoices as fac
from core.actions.base import (
    ESCRITURA,
    Accion,
    Columna,
    Contexto,
    ErrorAccion,
    Parametro,
    Plan,
    Tabla,
    huella_fichero,
)
from core.actions.catalogo import CATALOGO, P_DESDE, P_EMPRESA, P_HASTA, _leer_fichero, _nombre_empresa, _periodo, _resumen_asiento
from core.money import ImporteInvalido, a_centimos, formatear

registrar = CATALOGO.registrar

P_TIPO = Parametro("tipo", "opcion", "recibida o emitida", opciones=fac.TIPOS)
P_FACTURA = Parametro("factura", "entero", "Número interno de la factura (ver listar_facturas)")


def _texto_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in ("no", "n", "0", "false")


def _datos_desde_parametros(p: dict) -> fac.DatosFactura:
    try:
        lineas = tuple(
            fac.LineaIVA(
                clave=str(l.get("clave") or "sujeta"),
                base=a_centimos(l.get("base")),
                tipo_iva=fac.porcentaje_a_centesimas(l.get("tipo_iva") or "0"),
                cuota=a_centimos(l.get("cuota")),
                deducible=_texto_bool(l.get("deducible", True)),
                naturaleza=(str(l.get("naturaleza")).strip().lower() if l.get("naturaleza") else None),
            ) for l in p["lineas_iva"])
        retenciones = tuple(
            fac.Retencion(str(r.get("clave")), a_centimos(r.get("base")),
                          fac.porcentaje_a_centesimas(r.get("tipo") or "0"), a_centimos(r.get("cuota")))
            for r in (p.get("retenciones") or []))
    except ImporteInvalido as exc:
        raise ErrorAccion(str(exc)) from exc
    return fac.DatosFactura(
        tipo=p["tipo"], nif=p["nif"], nombre=p["nombre"], pais=(p.get("pais") or "ES").upper(),
        serie=p.get("serie") or "", numero=p["numero"], fecha_expedicion=p["fecha"],
        fecha_operacion=p.get("fecha_operacion"), fecha_vencimiento=p.get("vencimiento"),
        total=p["total"], lineas=lineas, retenciones=retenciones,
        rectificativa=bool(p.get("rectificativa")), contrapartida=p.get("contrapartida") or None,
        origen="manual", documento=huella_fichero(p["documento"]) if p.get("documento") else None,
    )


def _resumen_factura(fv: fac.FacturaValidada) -> list[str]:
    d = fv.datos
    quien = "proveedor" if d.tipo == "recibida" else "cliente"
    lineas = [f"Registrar factura {d.tipo} {d.referencia} del {d.fecha_expedicion.isoformat()}, "
              f"{quien} {d.nombre} ({fv.nif}), total {formatear(d.total)}"]
    if fv.tercero_id is None:
        lineas.append(f"  Dar de alta al {quien} {d.nombre} ({d.pais} {fv.nif})")
    for l in d.lineas:
        texto = f"  {l.clave}: base {formatear(l.base)}"
        if l.clave not in ("exenta", "no_sujeta"):
            texto += f" × {formatear(l.tipo_iva)} % = cuota {formatear(l.cuota)}"
        if not l.deducible:
            texto += " (no deducible)"
        if l.naturaleza:
            texto += f" [{l.naturaleza}]"
        lineas.append(texto)
    for r in d.retenciones:
        lineas.append(f"  Retención {r.clave}: {formatear(r.tipo)} % de {formatear(r.base)} = {formatear(r.cuota)}")
    lineas.append(f"  Cuenta de {'gasto' if d.tipo == 'recibida' else 'ingreso'}: {fv.contrapartida or '(falta)'}")
    if fv.motivos:
        lineas.append("  QUEDARÁ PENDIENTE DE REVISIÓN:")
        lineas += [f"    - {m}" for m in fv.motivos]
    else:
        lineas.append("  Quedará lista para contabilizar")
    return lineas


# ================================================================ Modificaciones
def _aviso_perfil_intracomunitarias(ctx: Contexto, empresa_id: int, facturas: list) -> list[str]:
    """Si hay operaciones intracomunitarias y el perfil fiscal no lo dice, el 349 no saldría en el calendario."""
    from core.calendar import perfil as perfil_mod

    anios = sorted({fv.datos.fecha_expedicion.year for fv in facturas
                    if any(l.clave == "intracomunitaria" for l in fv.datos.lineas)})
    avisos = []
    for anio in anios:
        perfil = perfil_mod.perfil(ctx.conn, empresa_id, anio)
        if perfil is None or not perfil["operaciones_intracomunitarias"]:
            avisos.append(f"  AVISO: operación intracomunitaria en {anio}: marca «operaciones intracomunitarias» en el "
                          "perfil fiscal para que el calendario incluya el modelo 349")
    return avisos


def _v_registrar_factura(ctx: Contexto, p: dict) -> Plan:
    fv = fac.validar_factura(ctx.conn, ctx.motor, p["empresa"], _datos_desde_parametros(p))
    return Plan(_resumen_factura(fv) + _aviso_perfil_intracomunitarias(ctx, p["empresa"], [fv]), fv, p["empresa"])


registrar(Accion(
    "registrar_factura", "Registrar factura",
    "Registra una factura recibida o emitida. Lo dudoso queda pendiente de revisión.",
    "modificacion", "Facturas",
    (P_EMPRESA, P_TIPO,
     Parametro("nif", "texto", "NIF del proveedor o cliente"),
     Parametro("nombre", "texto", "Nombre o razón social del proveedor o cliente"),
     Parametro("pais", "texto", "País (código de dos letras)", obligatorio=False, por_defecto="ES"),
     Parametro("serie", "texto", "Serie", obligatorio=False, por_defecto=""),
     Parametro("numero", "texto", "Número de factura"),
     Parametro("fecha", "fecha", "Fecha de expedición"),
     Parametro("total", "importe", "Total de la factura"),
     Parametro("lineas_iva", "lineas", "Lista de {clave, base, tipo_iva (%), cuota, deducible, naturaleza "
               "(bienes/servicios, obligatoria si es intracomunitaria)}"),
     Parametro("retenciones", "lineas", "Lista de {clave, base, tipo (%), cuota}", obligatorio=False, por_defecto=[]),
     Parametro("contrapartida", "texto", "Subcuenta de gasto o ingreso", obligatorio=False),
     Parametro("fecha_operacion", "fecha", "Fecha de la operación si es distinta", obligatorio=False),
     Parametro("vencimiento", "fecha", "Fecha de vencimiento (cobro o pago)", obligatorio=False),
     Parametro("rectificativa", "booleano", "¿Es rectificativa?", obligatorio=False, por_defecto=False),
     Parametro("documento", "fichero", "PDF o imagen de la factura (se guarda su huella)", obligatorio=False)),
    roles=ESCRITURA, validar=_v_registrar_factura,
    aplicar=lambda ctx, p, plan: fac.registrar(ctx.conn, p["empresa"], plan.datos)))


def _v_importar_facturas(ctx: Contexto, p: dict) -> Plan:
    origen = f"importacion_csv:{huella_fichero(p['fichero'])}"
    todas = fac.leer_csv(_leer_fichero(p["fichero"]), p["tipo"], origen)
    nuevas: list[fac.FacturaValidada] = []
    duplicadas: list[str] = []
    vistas: set[tuple] = set()
    for d in todas:
        clave = (d.pais, d.nif.upper(), d.serie, d.numero, d.fecha_expedicion.year) if d.tipo == "recibida" else (d.serie, d.numero)
        if clave in vistas:
            raise ErrorAccion(f"La factura {d.referencia} aparece dos veces en el fichero")
        vistas.add(clave)
        try:
            nuevas.append(fac.validar_factura(ctx.conn, ctx.motor, p["empresa"], d))
        except fac.FacturaDuplicada:
            duplicadas.append(d.referencia)
        except fac.ErrorFactura as exc:
            raise ErrorAccion(f"Factura {d.referencia}: {exc}") from exc
    revisar = [fv for fv in nuevas if fv.motivos]
    resumen = [
        f"Importar facturas {p['tipo']}s de {Path(p['fichero']).name} (huella {huella_fichero(p['fichero'])})",
        f"  {len(nuevas)} nuevas: {len(nuevas) - len(revisar)} listas para contabilizar y {len(revisar)} para revisar",
        f"  Total importado: {formatear(sum(fv.datos.total for fv in nuevas))}",
    ]
    if duplicadas:
        resumen.append(f"  {len(duplicadas)} ya estaban registradas y se omiten: {', '.join(duplicadas[:20])}"
                       + (" …" if len(duplicadas) > 20 else ""))
    resumen += _aviso_perfil_intracomunitarias(ctx, p["empresa"], nuevas)
    for fv in revisar:
        resumen.append(f"  Revisar {fv.datos.referencia} ({fv.datos.nombre}): {'; '.join(fv.motivos)}")
    return Plan(resumen, nuevas, p["empresa"])


def _a_importar_facturas(ctx: Contexto, p: dict, plan: Plan) -> list[int]:
    return [fac.registrar(ctx.conn, p["empresa"], fv) for fv in plan.datos]


registrar(Accion(
    "importar_facturas", "Importar facturas",
    "Importa facturas desde CSV (formato en docs/FORMATOS_IMPORTACION.md). Omite las ya registradas.",
    "modificacion", "Facturas",
    (P_EMPRESA, P_TIPO, Parametro("fichero", "fichero", "Ruta del fichero CSV")),
    roles=ESCRITURA, validar=_v_importar_facturas, aplicar=_a_importar_facturas))


def _v_importar_electronicas(ctx: Contexto, p: dict) -> Plan:
    from dataclasses import replace

    from core.invoices import electronicas, ticketbai

    empresa = cont.empresa(ctx.conn, p["empresa"])
    huella = huella_fichero(p["fichero"])
    leidas = electronicas.leer_fichero(p["fichero"], empresa["nif"], p.get("clave_retencion") or "actividades_economicas")
    nuevas: list[fac.FacturaValidada] = []
    duplicadas: list[str] = []
    for f in leidas:
        d = ticketbai.con_origen(f, huella)
        if p.get("contrapartida") and d.contrapartida is None:
            d = replace(d, contrapartida=p["contrapartida"])
        try:
            fv = fac.validar_factura(ctx.conn, ctx.motor, p["empresa"], d)
        except fac.FacturaDuplicada:
            duplicadas.append(d.referencia)
            continue
        except fac.ErrorFactura as exc:
            raise ErrorAccion(f"{f.nombre}: {exc}") from exc
        nuevas.append(fac.FacturaValidada(fv.datos, fv.nif, fv.tercero_id, fv.contrapartida,
                                          tuple(fv.motivos) + tuple(f.motivos)))
    revisar = [fv for fv in nuevas if fv.motivos]
    emitidas = sum(1 for fv in nuevas if fv.datos.tipo == "emitida")
    resumen = [
        f"Importar facturas electrónicas de {Path(p['fichero']).name} (huella {huella})",
        f"  {len(nuevas)} facturas nuevas ({emitidas} emitidas, {len(nuevas) - emitidas} recibidas): "
        f"{len(nuevas) - len(revisar)} listas para contabilizar y {len(revisar)} para revisar",
        f"  Total importado: {formatear(sum(fv.datos.total for fv in nuevas))}",
    ]
    if any(r.clave for fv in nuevas for r in fv.datos.retenciones) and any(
            fv.datos.origen.startswith("facturae") for fv in nuevas):
        resumen.append(f"  Retenciones de IRPF de Facturae tratadas como: {p.get('clave_retencion')}")
    if duplicadas:
        resumen.append(f"  {len(duplicadas)} ya estaban registradas y se omiten: {', '.join(duplicadas[:20])}"
                       + (" …" if len(duplicadas) > 20 else ""))
    resumen += _aviso_perfil_intracomunitarias(ctx, p["empresa"], nuevas)
    for fv in revisar:
        resumen.append(f"  Revisar {fv.datos.referencia} ({fv.datos.nombre}): {'; '.join(fv.motivos)}")
    return Plan(resumen, nuevas, p["empresa"])


registrar(Accion(
    "importar_facturas_electronicas", "Importar facturas electrónicas (TicketBAI, Facturae)",
    "Importa ficheros XML TicketBAI o Facturae (uno o un ZIP con varios): emitidas si la empresa es el emisor, "
    "recibidas si es el destinatario. Omite las ya registradas; lo no soportado queda para revisar.",
    "modificacion", "Facturas",
    (P_EMPRESA, Parametro("fichero", "fichero", "Fichero .xml o .zip"),
     Parametro("contrapartida", "texto", "Subcuenta de ingreso/gasto si el cliente o proveedor no tiene una habitual",
               obligatorio=False),
     Parametro("clave_retencion", "opcion", "Si hay retención de IRPF en ficheros Facturae: de qué tipo es",
               obligatorio=False, opciones=fac.CLAVES_RETENCION, por_defecto="actividades_economicas")),
    roles=ESCRITURA, validar=_v_importar_electronicas, aplicar=_a_importar_facturas))


def _ficheros_pdf(ruta: str) -> list[tuple[str, bytes]]:
    import zipfile

    if Path(ruta).suffix.lower() == ".zip":
        with zipfile.ZipFile(ruta) as z:
            return [(i.filename, z.read(i)) for i in z.infolist()
                    if not i.is_dir() and i.file_size < 30_000_000 and not i.filename.startswith("__MACOSX")]
    return [(Path(ruta).name, Path(ruta).read_bytes())]


def _v_leer_pdf(ctx: Contexto, p: dict) -> Plan:
    import hashlib
    from dataclasses import replace

    from core.invoices import lector_pdf

    empresa = cont.empresa(ctx.conn, p["empresa"])
    tipos: set[int] = set()
    for anio in (date.today().year - 1, date.today().year, date.today().year + 1):
        try:
            tipos |= set(ctx.motor.paquete(empresa["territorio"], anio).tablas.get("iva", {}).get("tipos_impositivos", []))
        except LookupError:
            continue
    terceros = {f["nif"]: {"nombre": f["nombre"], "contrapartida": f["contrapartida_gasto"],
                           "contrapartida_ingreso": f["contrapartida_ingreso"],
                           "clave_retencion": f["clave_retencion"]} for f in ctx.conn.execute(
        """SELECT t.nif, t.nombre, t.contrapartida_gasto, t.contrapartida_ingreso,
                  (SELECT r.clave FROM retenciones r JOIN facturas f ON f.id = r.factura_id
                   WHERE f.tercero_id = t.id AND f.estado != 'revisar' ORDER BY f.id DESC LIMIT 1) AS clave_retencion
           FROM terceros t WHERE t.empresa_id = ? AND t.pais = 'ES'""", (p["empresa"],))}
    formas: dict[str, set[str]] = {}
    for f in ctx.conn.execute(
            """SELECT t.nif, f.tipo, f.numero FROM facturas f JOIN terceros t ON t.id = f.tercero_id
               WHERE f.empresa_id = ? AND f.estado != 'revisar'""", (p["empresa"],)):
        # las emitidas, con el NIF de la empresa: su numeración es la misma para todos los clientes
        clave = empresa["nif"] if f["tipo"] == "emitida" else f["nif"]
        formas.setdefault(clave, set()).add(lector_pdf.forma(f["numero"]))
    nuevas, no_leidas, duplicadas = [], [], []
    for nombre, contenido in _ficheros_pdf(p["fichero"]):
        huella = hashlib.sha256(contenido).hexdigest()[:16]
        try:
            texto, por_ocr = lector_pdf.extraer(contenido)
            lectura = lector_pdf.interpretar(texto, empresa["nif"], tipos, terceros, formas, por_ocr)
        except fac.ErrorFactura as exc:
            no_leidas.append(f"{nombre}: {exc}")
            continue
        d = replace(lectura.datos, origen=f"pdf:{huella}", documento=huella)
        if d.contrapartida is None and p.get("contrapartida"):
            d = replace(d, contrapartida=p["contrapartida"])
        try:
            fv = fac.validar_factura(ctx.conn, ctx.motor, p["empresa"], d)
        except fac.FacturaDuplicada:
            duplicadas.append(f"{nombre} ({d.referencia})")
            continue
        except fac.ErrorFactura as exc:
            no_leidas.append(f"{nombre}: {exc}")
            continue
        motivos = tuple(fv.motivos) + tuple(m for m in lectura.motivos if m not in fv.motivos)
        nuevas.append(fac.FacturaValidada(fv.datos, fv.nif, fv.tercero_id, fv.contrapartida, motivos))
    if not nuevas and not duplicadas:
        raise ErrorAccion("No se ha podido leer ninguna factura:\n  " + "\n  ".join(no_leidas))
    revisar = [fv for fv in nuevas if fv.motivos]
    resumen = [f"Leer facturas (PDF o foto) de {Path(p['fichero']).name}",
               f"  {len(nuevas)} leídas: {len(nuevas) - len(revisar)} listas para contabilizar y {len(revisar)} para revisar",
               f"  Total leído: {formatear(sum(fv.datos.total for fv in nuevas))}"]
    for fv in nuevas:
        resumen.append(f"  {fv.datos.referencia} de {fv.datos.nombre} ({fv.nif}), {fv.datos.fecha_expedicion.isoformat()}, "
                       f"total {formatear(fv.datos.total)}" + (f" — REVISAR: {'; '.join(fv.motivos)}" if fv.motivos else ""))
    if duplicadas:
        resumen.append(f"  {len(duplicadas)} ya estaban registradas y se omiten: {', '.join(duplicadas[:10])}")
    if no_leidas:
        resumen.append(f"  {len(no_leidas)} no se han podido leer (regístralas a mano):")
        resumen += [f"    - {x}" for x in no_leidas]
    return Plan(resumen, nuevas, p["empresa"])


registrar(Accion(
    "leer_facturas", "Leer facturas (PDF o foto)",
    "Lee facturas en PDF, PDF escaneado o foto (una o un ZIP con varias) con el lector propio del programa "
    "y OCR local, sin servicios externos. Son recibidas, salvo las que llevan el código TicketBAI de la propia "
    "empresa (el PDF de su programa de facturación), que se registran como emitidas. Lo dudoso, lo leído por OCR "
    "y la primera factura de cada proveedor o cliente quedan para revisar.",
    "modificacion", "Facturas",
    (P_EMPRESA, Parametro("fichero", "fichero", "Fichero .pdf, .jpg, .png, .tif o .zip"),
     Parametro("contrapartida", "texto", "Subcuenta de gasto (o de ingreso, en las emitidas) si el proveedor o "
               "cliente no tiene una habitual", obligatorio=False)),
    roles=ESCRITURA, validar=_v_leer_pdf, aplicar=_a_importar_facturas))


def _v_revisar(ctx: Contexto, p: dict) -> Plan:
    fac.factura(ctx.conn, p["factura"], p["empresa"])
    f, contrapartida = fac.validar_revision(ctx.conn, p["factura"], p.get("contrapartida"))
    motivos = json.loads(f["motivos_revision"])
    return Plan([f"Dar por revisada la factura {f['serie']}{f['numero']} de {f['nombre']} "
                 f"(total {formatear(f['total'])}) con cuenta {contrapartida}",
                 "  Motivos que se dan por revisados:"] + [f"    - {m}" for m in motivos],
                contrapartida, p["empresa"])


registrar(Accion(
    "revisar_factura", "Revisar factura",
    "Da por buena una factura pendiente de revisión, tras comprobarla, e indica su cuenta.",
    "modificacion", "Facturas",
    (P_EMPRESA, P_FACTURA, Parametro("contrapartida", "texto", "Subcuenta de gasto o ingreso", obligatorio=False)),
    roles=ESCRITURA, validar=_v_revisar,
    aplicar=lambda ctx, p, plan: fac.marcar_revisada(ctx.conn, p["factura"], plan.datos, ctx.usuario.id)))


def _v_anular(ctx: Contexto, p: dict) -> Plan:
    fac.factura(ctx.conn, p["factura"], p["empresa"])
    f = fac.validar_anulacion(ctx.conn, p["factura"])
    return Plan([f"Eliminar la factura {f['tipo']} {f['serie']}{f['numero']} de {f['nombre']} "
                 f"(total {formatear(f['total'])}). Se puede deshacer."], None, p["empresa"])


registrar(Accion("anular_factura", "Eliminar factura", "Elimina una factura no contabilizada (p. ej. para corregirla).",
                 "modificacion", "Facturas", (P_EMPRESA, P_FACTURA),
                 roles=ESCRITURA, validar=_v_anular, aplicar=lambda ctx, p, plan: fac.anular(ctx.conn, p["factura"])))


def _v_contabilizar(ctx: Contexto, p: dict) -> Plan:
    sql = "SELECT id FROM facturas WHERE empresa_id = ? AND estado = 'lista'"
    args: list = [p["empresa"]]
    if p.get("tipo"):
        sql += " AND tipo = ?"
        args.append(p["tipo"])
    if p.get("desde"):
        sql += " AND fecha_expedicion >= ?"
        args.append(p["desde"].isoformat())
    if p.get("hasta"):
        sql += " AND fecha_expedicion <= ?"
        args.append(p["hasta"].isoformat())
    ids = [f[0] for f in ctx.conn.execute(sql + " ORDER BY fecha_expedicion, id", args)]
    if not ids:
        raise ErrorAccion("No hay facturas listas para contabilizar en ese periodo")
    lote = fac.Lote()
    previstas = []
    for i in ids:
        try:
            previstas.append(fac.preparar_contabilizacion(ctx.conn, i, lote))
        except cont.ErrorContable as exc:
            raise ErrorAccion(f"Factura nº {i}: {exc}") from exc
    pendientes = ctx.conn.execute(
        "SELECT COUNT(*) FROM facturas WHERE empresa_id = ? AND estado = 'revisar'", (p["empresa"],)).fetchone()[0]
    resumen = [f"Contabilizar {len(previstas)} facturas{_periodo(p)} de {_nombre_empresa(ctx, p['empresa'])}"]
    if pendientes:
        resumen.append(f"  ({pendientes} facturas pendientes de revisión NO se contabilizan)")
    for prev in previstas:
        resumen += _resumen_asiento(prev.asiento)
    return Plan(resumen, previstas, p["empresa"])


registrar(Accion(
    "contabilizar_facturas", "Contabilizar facturas",
    "Genera los asientos de las facturas revisadas (las pendientes de revisión no se contabilizan).",
    "modificacion", "Facturas",
    (P_EMPRESA, Parametro("tipo", "opcion", "recibida o emitida", obligatorio=False, opciones=fac.TIPOS), P_DESDE, P_HASTA),
    roles=ESCRITURA, validar=_v_contabilizar,
    aplicar=lambda ctx, p, plan: [fac.contabilizar(ctx.conn, p["empresa"], prev) for prev in plan.datos]))


def _v_configurar(ctx: Contexto, p: dict) -> Plan:
    cont.empresa(ctx.conn, p["empresa"])
    valor = p["valor"].strip()
    clave = p["clave"]
    if clave == "longitud_subcuentas":
        if not valor.isdigit() or not 4 <= int(valor) <= 12:
            raise ErrorAccion("La longitud debe estar entre 4 y 12")
    elif clave.startswith("prefijo_"):
        if not ctx.conn.execute("SELECT 1 FROM cuentas WHERE empresa_id = ? AND codigo = ? AND nivel = 'cuenta'",
                                (p["empresa"], valor)).fetchone():
            raise ErrorAccion(f"{valor} no es una cuenta de tres dígitos del plan")
    elif cont.subcuenta(ctx.conn, p["empresa"], valor) is None:
        raise ErrorAccion(f"La subcuenta {valor} no existe: créala antes")
    anterior = fac.config(ctx.conn, p["empresa"], clave)
    return Plan([f"Usar {valor} para «{clave}» (antes: {anterior})"], valor, p["empresa"])


def _a_configurar(ctx: Contexto, p: dict, plan: Plan) -> None:
    ctx.conn.execute(
        """INSERT INTO config_contable (empresa_id, clave, subcuenta) VALUES (?, ?, ?)
           ON CONFLICT (empresa_id, clave) DO UPDATE SET subcuenta = excluded.subcuenta""",
        (p["empresa"], p["clave"], plan.datos))


registrar(Accion(
    "configurar_cuenta", "Cuentas de la contabilización automática",
    "Cambia la subcuenta de IVA, retenciones, o el prefijo de proveedores y clientes.",
    "modificacion", "Herramientas",
    (P_EMPRESA, Parametro("clave", "opcion", "Qué se configura", opciones=tuple(fac.CONFIG_POR_DEFECTO)),
     Parametro("valor", "texto", "Subcuenta, prefijo o longitud")),
    roles=ESCRITURA, validar=_v_configurar, aplicar=_a_configurar))


# ================================================================ Consultas
def _listar_facturas(ctx: Contexto, p: dict) -> Tabla:
    sql = """SELECT f.id, f.tipo, f.fecha_expedicion AS fecha, f.serie || f.numero AS numero, t.nif, t.nombre,
                    f.total, f.estado, f.fecha_vencimiento AS vencimiento, f.motivos_revision
             FROM facturas f JOIN terceros t ON t.id = f.tercero_id WHERE f.empresa_id = ?"""
    args: list = [p["empresa"]]
    for campo, columna in (("tipo", "f.tipo"), ("estado", "f.estado")):
        if p.get(campo):
            sql += f" AND {columna} = ?"
            args.append(p[campo])
    if p.get("desde"):
        sql += " AND f.fecha_expedicion >= ?"
        args.append(p["desde"].isoformat())
    if p.get("hasta"):
        sql += " AND f.fecha_expedicion <= ?"
        args.append(p["hasta"].isoformat())
    if p.get("tercero"):
        sql += " AND (t.nombre LIKE '%' || ? || '%' OR t.nif = upper(?))"
        args += [p["tercero"], p["tercero"]]
    sql += " ORDER BY f.fecha_expedicion, f.id"
    filas = []
    for f in ctx.conn.execute(sql, args):
        d = dict(f)
        d["motivos"] = "; ".join(json.loads(d.pop("motivos_revision")))
        filas.append(d)
    filtros = ", ".join(f"{k} = {p[k]}" for k in ("tipo", "estado", "tercero") if p.get(k))
    return Tabla(
        (Columna("id", "Nº", "entero"), Columna("tipo", "Tipo"), Columna("fecha", "Fecha", "fecha"),
         Columna("numero", "Factura"), Columna("nif", "NIF"), Columna("nombre", "Nombre"),
         Columna("total", "Total", "importe"), Columna("estado", "Estado"), Columna("motivos", "Revisar por")),
        filas, f"Facturas registradas{_periodo(p)}" + (f" ({filtros})" if filtros else ""),
    )


registrar(Accion(
    "listar_facturas", "Facturas", "Lista facturas con filtros por tipo, estado, periodo o proveedor/cliente.",
    "consulta", "Facturas",
    (P_EMPRESA, Parametro("tipo", "opcion", "recibida o emitida", obligatorio=False, opciones=fac.TIPOS),
     Parametro("estado", "opcion", "Estado", obligatorio=False, opciones=("revisar", "lista", "contabilizada")),
     Parametro("tercero", "texto", "Nombre (o parte) o NIF del proveedor/cliente", obligatorio=False),
     P_DESDE, P_HASTA),
    consultar=_listar_facturas))


def _libro_iva(ctx: Contexto, p: dict) -> Tabla:
    filas = fac.libro_registro(ctx.conn, p["empresa"], p["tipo"], p.get("desde"), p.get("hasta"))
    for f in filas:
        f["numero"] = f"{f['serie']}{f['numero']}"
        f["tipo_iva"] = formatear(f["tipo_iva"])
        f["deducible"] = "sí" if f["deducible"] else "no"
    libro = "facturas expedidas" if p["tipo"] == "emitida" else "facturas recibidas"
    cols = [Columna("fecha", "Fecha", "fecha"), Columna("numero", "Factura"), Columna("nif", "NIF"),
            Columna("nombre", "Nombre"), Columna("clave", "Operación"), Columna("base", "Base", "importe"),
            Columna("tipo_iva", "Tipo %"), Columna("cuota", "Cuota", "importe")]
    if p["tipo"] == "recibida":
        cols.append(Columna("deducible", "Deducible"))
    cols += [Columna("total", "Total factura", "importe"), Columna("estado", "Estado")]
    return Tabla(tuple(cols), filas,
                 f"Libro registro de {libro}{_periodo(p)}: una línea por tipo de IVA de cada factura, "
                 "por fecha de expedición")


registrar(Accion(
    "libro_iva", "Libro registro de IVA", "Libro de facturas expedidas o recibidas de un periodo.",
    "consulta", "Fiscal", (P_EMPRESA, P_TIPO, P_DESDE, P_HASTA), consultar=_libro_iva))


def _terceros(ctx: Contexto, p: dict) -> Tabla:
    sql = """SELECT id, pais, nif, nombre, subcuenta_proveedor, subcuenta_cliente, contrapartida_gasto,
                    contrapartida_ingreso FROM terceros WHERE empresa_id = ?"""
    args: list = [p["empresa"]]
    if p.get("buscar"):
        sql += " AND (nombre LIKE '%' || ? || '%' OR nif = upper(?))"
        args += [p["buscar"], p["buscar"]]
    filas = [dict(f) for f in ctx.conn.execute(sql + " ORDER BY nombre", args)]
    return Tabla(
        (Columna("id", "Nº", "entero"), Columna("nif", "NIF"), Columna("nombre", "Nombre"),
         Columna("subcuenta_proveedor", "Subcuenta proveedor"), Columna("subcuenta_cliente", "Subcuenta cliente"),
         Columna("contrapartida_gasto", "Gasto habitual"), Columna("contrapartida_ingreso", "Ingreso habitual")),
        filas, "Proveedores y clientes registrados",
    )


registrar(Accion("terceros", "Proveedores y clientes", "Busca proveedores y clientes.", "consulta", "Facturas",
                 (P_EMPRESA, Parametro("buscar", "texto", "Nombre (o parte) o NIF", obligatorio=False)),
                 consultar=_terceros))
