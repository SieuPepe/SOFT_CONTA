"""Acciones de la Fase 0. Cada función de usuario se publica aquí (SPEC §8.1)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from core import accounting as cont
from core import audit
from core.actions.base import (
    ADMIN,
    ESCRITURA,
    ROLES,
    TODOS,
    Accion,
    AccionDenegada,
    Catalogo,
    Columna,
    Contexto,
    ErrorAccion,
    Parametro,
    Plan,
    Tabla,
    huella_fichero,
)
from core.calendar import perfil as perfil_mod
from core.money import formatear

CATALOGO = Catalogo()
registrar = CATALOGO.registrar

P_EMPRESA = Parametro("empresa", "empresa", "Número o NIF de la empresa")
P_EJERCICIO = Parametro("ejercicio", "entero", "Año del ejercicio")
P_DESDE = Parametro("desde", "fecha", "Fecha inicial (AAAA-MM-DD)", obligatorio=False)
P_HASTA = Parametro("hasta", "fecha", "Fecha final (AAAA-MM-DD)", obligatorio=False)

COLS_IMPORTES = (Columna("debe", "Debe", "importe"), Columna("haber", "Haber", "importe"))


def _periodo(p: dict) -> str:
    if p.get("desde") and p.get("hasta"):
        return f" del {p['desde'].isoformat()} al {p['hasta'].isoformat()}"
    if p.get("desde"):
        return f" desde el {p['desde'].isoformat()}"
    if p.get("hasta"):
        return f" hasta el {p['hasta'].isoformat()}"
    return ""


def _nombre_empresa(ctx: Contexto, empresa_id: int) -> str:
    e = cont.empresa(ctx.conn, empresa_id)
    return f"{e['razon_social']} ({e['nif']})"


# ================================================================ Consultas
def _listar_empresas(ctx: Contexto, p: dict) -> Tabla:
    filas = [dict(f) for f in ctx.conn.execute(
        "SELECT id, nif, razon_social, domicilio_social, territorio FROM empresas ORDER BY id")]
    return Tabla(
        (Columna("id", "Nº", "entero"), Columna("nif", "NIF"), Columna("razon_social", "Razón social"),
         Columna("domicilio_social", "Domicilio social"), Columna("territorio", "Territorio")),
        filas, "Empresas dadas de alta en este equipo",
    )


registrar(Accion("listar_empresas", "Empresas", "Lista las empresas de esta instalación.",
                 "consulta", "Empresa", consultar=_listar_empresas))


def _listar_ejercicios(ctx: Contexto, p: dict) -> Tabla:
    filas = [dict(f) for f in ctx.conn.execute(
        "SELECT anio, fecha_inicio, fecha_fin, estado FROM ejercicios WHERE empresa_id = ? ORDER BY anio",
        (p["empresa"],))]
    return Tabla(
        (Columna("anio", "Ejercicio", "entero"), Columna("fecha_inicio", "Inicio", "fecha"),
         Columna("fecha_fin", "Fin", "fecha"), Columna("estado", "Estado")),
        filas, f"Ejercicios de {_nombre_empresa(ctx, p['empresa'])}",
    )


registrar(Accion("listar_ejercicios", "Ejercicios", "Lista los ejercicios contables de una empresa.",
                 "consulta", "Contabilidad", (P_EMPRESA,), consultar=_listar_ejercicios))


def _plan_de_cuentas(ctx: Contexto, p: dict) -> Tabla:
    sql = "SELECT codigo, nombre, nivel FROM cuentas WHERE empresa_id = ?"
    args: list = [p["empresa"]]
    if p.get("prefijo"):
        sql += " AND codigo LIKE ? || '%'"
        args.append(p["prefijo"])
    if p.get("solo_subcuentas"):
        sql += " AND nivel = 'subcuenta'"
    sql += " ORDER BY codigo"
    filas = [dict(f) for f in ctx.conn.execute(sql, args)]
    return Tabla((Columna("codigo", "Código"), Columna("nombre", "Nombre"), Columna("nivel", "Nivel")),
                 filas, f"Plan de cuentas (PGC PyMEs) de {_nombre_empresa(ctx, p['empresa'])}")


registrar(Accion(
    "plan_de_cuentas", "Plan de cuentas", "Muestra el plan de cuentas y las subcuentas de la empresa.",
    "consulta", "Contabilidad",
    (P_EMPRESA, Parametro("prefijo", "texto", "Solo cuentas que empiezan por…", obligatorio=False),
     Parametro("solo_subcuentas", "booleano", "Solo subcuentas", obligatorio=False, por_defecto=False)),
    consultar=_plan_de_cuentas))


def _libro_diario(ctx: Contexto, p: dict) -> Tabla:
    cont.ejercicio(ctx.conn, p["empresa"], p["ejercicio"])
    filas = cont.libro_diario(ctx.conn, p["empresa"], p["ejercicio"], p.get("desde"), p.get("hasta"))
    return Tabla(
        (Columna("asiento", "Asiento", "entero"), Columna("fecha", "Fecha", "fecha"),
         Columna("subcuenta", "Subcuenta"), Columna("nombre_subcuenta", "Nombre"),
         Columna("concepto", "Concepto")) + COLS_IMPORTES,
        filas, f"Libro diario {p['ejercicio']}{_periodo(p)} de {_nombre_empresa(ctx, p['empresa'])}",
    )


registrar(Accion("libro_diario", "Libro diario", "Asientos del ejercicio en orden.",
                 "consulta", "Contabilidad", (P_EMPRESA, P_EJERCICIO, P_DESDE, P_HASTA), consultar=_libro_diario))


def _libro_mayor(ctx: Contexto, p: dict) -> Tabla:
    cont.ejercicio(ctx.conn, p["empresa"], p["ejercicio"])
    filas = cont.libro_mayor(ctx.conn, p["empresa"], p["ejercicio"], p["cuenta"], p.get("desde"), p.get("hasta"))
    return Tabla(
        (Columna("fecha", "Fecha", "fecha"), Columna("asiento", "Asiento", "entero"),
         Columna("subcuenta", "Subcuenta"), Columna("concepto", "Concepto")) + COLS_IMPORTES
        + (Columna("saldo", "Saldo", "importe"),),
        filas,
        f"Libro mayor de las subcuentas que empiezan por {p['cuenta']}, ejercicio {p['ejercicio']}{_periodo(p)}; "
        "saldo = debe − haber acumulado desde el inicio del ejercicio",
    )


registrar(Accion("libro_mayor", "Libro mayor", "Movimientos y saldo de una cuenta o subcuenta.",
                 "consulta", "Contabilidad",
                 (P_EMPRESA, P_EJERCICIO, Parametro("cuenta", "texto", "Código de cuenta o subcuenta"), P_DESDE, P_HASTA),
                 consultar=_libro_mayor))


def _sumas_y_saldos(ctx: Contexto, p: dict) -> Tabla:
    cont.ejercicio(ctx.conn, p["empresa"], p["ejercicio"])
    filas = cont.sumas_y_saldos(ctx.conn, p["empresa"], p["ejercicio"], p.get("hasta"), p["nivel"])
    return Tabla(
        (Columna("codigo", "Cuenta"), Columna("nombre", "Nombre")) + COLS_IMPORTES
        + (Columna("saldo_deudor", "Saldo deudor", "importe"), Columna("saldo_acreedor", "Saldo acreedor", "importe")),
        filas,
        f"Balance de sumas y saldos {p['ejercicio']}{_periodo(p)} a nivel de {p['nivel']}: "
        "suma de apuntes del libro diario agrupados por cuenta",
    )


registrar(Accion("sumas_y_saldos", "Balance de sumas y saldos", "Sumas del debe y del haber y saldo por cuenta.",
                 "consulta", "Contabilidad",
                 (P_EMPRESA, P_EJERCICIO, P_HASTA,
                  Parametro("nivel", "opcion", "Nivel de detalle", obligatorio=False,
                            opciones=("grupo", "subgrupo", "cuenta", "subcuenta"), por_defecto="subcuenta")),
                 consultar=_sumas_y_saldos))


def _ver_perfil(ctx: Contexto, p: dict) -> dict:
    d = perfil_mod.perfil(ctx.conn, p["empresa"], p["ejercicio"])
    if d is None:
        raise ErrorAccion(f"No hay perfil fiscal para el ejercicio {p['ejercicio']}")
    return d


registrar(Accion("ver_perfil_fiscal", "Perfil fiscal", "Datos que deciden qué declaraciones presenta la empresa.",
                 "consulta", "Fiscal", (P_EMPRESA, P_EJERCICIO), consultar=_ver_perfil))


def _modelos_aplicables(ctx: Contexto, p: dict) -> Tabla:
    d = _ver_perfil(ctx, p)
    paquete = ctx.motor.paquete(d["territorio"], d["ejercicio"])
    filas = [
        {"codigo": m.codigo, "nombre": m.nombre, "periodicidad": m.periodicidad or "pendiente",
         "verificacion": m.fuente.verificacion, "fuente": m.fuente.referencia}
        for m in ctx.motor.modelos_aplicables(d)
    ]
    return Tabla(
        (Columna("codigo", "Modelo"), Columna("nombre", "Nombre"), Columna("periodicidad", "Periodicidad"),
         Columna("verificacion", "Verificación"), Columna("fuente", "Fuente")),
        filas,
        f"Paquete normativo {paquete.territorio}/{paquete.ejercicio} v{paquete.version} ({paquete.estado}) "
        f"aplicado al perfil fiscal",
    )


registrar(Accion("modelos_aplicables", "Declaraciones que aplican",
                 "Modelos que corresponden a la empresa según su perfil y el paquete normativo de su territorio.",
                 "consulta", "Fiscal", (P_EMPRESA, P_EJERCICIO), consultar=_modelos_aplicables))


def _historial(ctx: Contexto, p: dict) -> Tabla:
    sql = """SELECT o.id, o.momento, COALESCE(u.nombre, 'sistema') AS usuario, o.accion, o.estado,
                    o.deshace_a, o.resumen
             FROM operaciones o LEFT JOIN usuarios u ON u.id = o.usuario_id"""
    args: list = []
    if p.get("empresa"):
        sql += " WHERE o.empresa_id = ?"
        args.append(p["empresa"])
    sql += " ORDER BY o.id DESC LIMIT ?"
    args.append(p["limite"])
    filas = []
    for f in ctx.conn.execute(sql, args):
        d = dict(f)
        lineas = json.loads(d["resumen"])
        d["resumen"] = (lineas[0] if lineas else "") + (f" (+{len(lineas) - 1} líneas)" if len(lineas) > 1 else "")
        filas.append(d)
    return Tabla(
        (Columna("id", "Operación", "entero"), Columna("momento", "Momento"), Columna("usuario", "Usuario"),
         Columna("accion", "Acción"), Columna("estado", "Estado"), Columna("resumen", "Qué se hizo")),
        filas, "Registro de trazabilidad (operaciones confirmadas)",
    )


registrar(Accion("historial_operaciones", "Historial de cambios", "Quién cambió qué y cuándo.",
                 "consulta", "Herramientas",
                 (Parametro("empresa", "empresa", "Número o NIF de la empresa", obligatorio=False),
                  Parametro("limite", "entero", "Número máximo de operaciones", obligatorio=False, por_defecto=50)),
                 consultar=_historial))


def _listar_usuarios(ctx: Contexto, p: dict) -> Tabla:
    filas = [dict(f) for f in ctx.conn.execute("SELECT id, nombre, rol, activo FROM usuarios ORDER BY id")]
    return Tabla((Columna("id", "Nº", "entero"), Columna("nombre", "Usuario"), Columna("rol", "Rol")),
                 filas, "Usuarios de esta instalación")


registrar(Accion("listar_usuarios", "Usuarios", "Usuarios y roles.", "consulta", "Herramientas",
                 roles=ADMIN, consultar=_listar_usuarios))


# ================================================================ Modificaciones
# -- Empresa
def _v_alta_empresa(ctx: Contexto, p: dict) -> Plan:
    nif = cont.validar_empresa(ctx.conn, p["nif"], p["razon_social"], p["domicilio_social"], p["territorio"])
    if p["territorio"] not in ctx.motor.territorios():
        raise ErrorAccion(f"No hay paquete normativo para el territorio «{p['territorio']}»")
    return Plan([
        f"Dar de alta la empresa {p['razon_social'].strip()} (NIF {nif})",
        f"Domicilio social: {p['domicilio_social'].strip()}",
        f"Territorio fiscal: {p['territorio']}",
        "Crear su plan de cuentas PGC PyMEs",
        "Estos datos no se podrán modificar desde el programa (vendrán de la licencia).",
    ])


def _a_alta_empresa(ctx: Contexto, p: dict, plan: Plan) -> int:
    # PENDIENTE (Fase 3): los datos vendrán del fichero de licencia firmado (SPEC §11.2).
    return cont.crear_empresa(ctx.conn, p["nif"], p["razon_social"], p["domicilio_social"], p["territorio"],
                              "licencia_piloto")


registrar(Accion(
    "alta_empresa", "Alta de empresa",
    "Da de alta una empresa piloto. En la versión comercial los datos vendrán de la licencia firmada.",
    "modificacion", "Empresa",
    (Parametro("nif", "texto", "NIF de la sociedad"),
     Parametro("razon_social", "texto", "Razón social"),
     Parametro("domicilio_social", "texto", "Domicilio social"),
     Parametro("territorio", "texto", "Territorio fiscal (p. ej. gipuzkoa)")),
    roles=ADMIN, validar=_v_alta_empresa, aplicar=_a_alta_empresa))


# -- Usuarios
def _v_crear_usuario(ctx: Contexto, p: dict) -> Plan:
    if not p["nombre"]:
        raise ErrorAccion("Falta el nombre de usuario")
    if ctx.conn.execute("SELECT 1 FROM usuarios WHERE nombre = ?", (p["nombre"],)).fetchone():
        raise ErrorAccion(f"Ya existe el usuario {p['nombre']}")
    return Plan([f"Crear el usuario {p['nombre']} con rol {p['rol']}"])


def _a_crear_usuario(ctx: Contexto, p: dict, plan: Plan) -> int:
    return int(ctx.conn.execute("INSERT INTO usuarios (nombre, rol) VALUES (?, ?)", (p["nombre"], p["rol"])).lastrowid)


registrar(Accion("crear_usuario", "Crear usuario", "Da de alta un usuario con su rol.",
                 "modificacion", "Herramientas",
                 (Parametro("nombre", "texto", "Nombre de usuario"),
                  Parametro("rol", "opcion", "Rol", opciones=ROLES)),
                 roles=ADMIN, validar=_v_crear_usuario, aplicar=_a_crear_usuario))


# -- Ejercicios
def _v_abrir_ejercicio(ctx: Contexto, p: dict) -> Plan:
    inicio, fin = cont.validar_ejercicio_nuevo(ctx.conn, p["empresa"], p["ejercicio"], p.get("inicio"), p.get("fin"))
    return Plan([f"Abrir el ejercicio {p['ejercicio']} ({inicio.isoformat()} a {fin.isoformat()}) "
                 f"de {_nombre_empresa(ctx, p['empresa'])}"], (inicio, fin), p["empresa"])


def _a_abrir_ejercicio(ctx: Contexto, p: dict, plan: Plan) -> int:
    inicio, fin = plan.datos
    return cont.abrir_ejercicio(ctx.conn, p["empresa"], p["ejercicio"], inicio, fin)


registrar(Accion("abrir_ejercicio", "Abrir ejercicio", "Crea un ejercicio contable (por defecto, el año natural).",
                 "modificacion", "Contabilidad",
                 (P_EMPRESA, P_EJERCICIO,
                  Parametro("inicio", "fecha", "Fecha de inicio si no es el 1 de enero", obligatorio=False),
                  Parametro("fin", "fecha", "Fecha de fin si no es el 31 de diciembre", obligatorio=False)),
                 roles=ESCRITURA, validar=_v_abrir_ejercicio, aplicar=_a_abrir_ejercicio))


# -- Subcuentas
def _v_crear_subcuenta(ctx: Contexto, p: dict) -> Plan:
    codigo = cont.validar_subcuenta_nueva(ctx.conn, p["empresa"], p["codigo"], p["nombre"])
    return Plan([f"Crear la subcuenta {codigo} «{p['nombre']}» en {_nombre_empresa(ctx, p['empresa'])}"],
                empresa_id=p["empresa"])


def _a_crear_subcuenta(ctx: Contexto, p: dict, plan: Plan) -> int:
    return cont.crear_subcuenta(ctx.conn, p["empresa"], p["codigo"], p["nombre"])


registrar(Accion("crear_subcuenta", "Crear subcuenta", "Crea una subcuenta bajo una cuenta del PGC.",
                 "modificacion", "Contabilidad",
                 (P_EMPRESA, Parametro("codigo", "texto", "Código (4 a 12 dígitos, empieza por una cuenta del PGC)"),
                  Parametro("nombre", "texto", "Nombre de la subcuenta")),
                 roles=ESCRITURA, validar=_v_crear_subcuenta, aplicar=_a_crear_subcuenta))


# -- Asientos
def _resumen_asiento(v: cont.AsientoValidado) -> list[str]:
    lineas = [f"Asiento {v.tipo} del {v.fecha.isoformat()} (ejercicio {v.anio}): {v.concepto}"]
    for codigo, nombre in v.subcuentas_nuevas:
        lineas.append(f"  Crear subcuenta {codigo} «{nombre}»")
    for l in v.lineas:
        importe = f"Debe {formatear(l.debe)}" if l.debe else f"Haber {formatear(l.haber)}"
        lineas.append(f"  {l.subcuenta}  {importe}" + (f"  ({l.concepto})" if l.concepto else ""))
    lineas.append(f"  Total: {formatear(v.total)}")
    return lineas


def _v_registrar_asiento(ctx: Contexto, p: dict) -> Plan:
    lineas = [cont.linea_desde_dict(d) for d in p["lineas"]]
    v = cont.validar_asiento(ctx.conn, p["empresa"], p["fecha"], p["concepto"], lineas, "normal", p.get("documento"))
    return Plan(_resumen_asiento(v), v, p["empresa"])


def _a_registrar_asiento(ctx: Contexto, p: dict, plan: Plan) -> dict:
    asiento_id, numero = cont.registrar_asiento(ctx.conn, p["empresa"], plan.datos)
    return {"asiento_id": asiento_id, "numero": numero}


registrar(Accion(
    "registrar_asiento", "Nuevo asiento", "Registra un asiento en el libro diario (debe = haber).",
    "modificacion", "Contabilidad",
    (P_EMPRESA, Parametro("fecha", "fecha", "Fecha del asiento"),
     Parametro("concepto", "texto", "Concepto"),
     Parametro("lineas", "lineas", "Apuntes: lista de {subcuenta, debe, haber, concepto}"),
     Parametro("documento", "texto", "Documento de origen", obligatorio=False)),
    roles=ESCRITURA, validar=_v_registrar_asiento, aplicar=_a_registrar_asiento))


def _leer_fichero(ruta: str) -> str:
    datos = Path(ruta).read_bytes()
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(codificacion)
        except UnicodeDecodeError:
            continue
    raise ErrorAccion("No se puede leer el fichero (codificación desconocida)")


def _v_saldos_iniciales(ctx: Contexto, p: dict) -> Plan:
    v = cont.preparar_saldos_iniciales(ctx.conn, p["empresa"], p["ejercicio"], _leer_fichero(p["fichero"]))
    cabecera = [f"Importar saldos iniciales de {Path(p['fichero']).name} (huella {huella_fichero(p['fichero'])})"]
    return Plan(cabecera + _resumen_asiento(v), v, p["empresa"])


registrar(Accion(
    "importar_saldos_iniciales", "Importar saldos iniciales",
    "Crea el asiento de apertura desde un CSV «subcuenta;nombre;debe;haber».",
    "modificacion", "Contabilidad",
    (P_EMPRESA, P_EJERCICIO, Parametro("fichero", "fichero", "Ruta del fichero CSV")),
    roles=ESCRITURA, validar=_v_saldos_iniciales, aplicar=_a_registrar_asiento))


def _v_importar_asientos(ctx: Contexto, p: dict) -> Plan:
    asientos = cont.preparar_asientos(ctx.conn, p["empresa"], _leer_fichero(p["fichero"]))
    total = sum(v.total for v in asientos)
    resumen = [f"Importar {len(asientos)} asientos de {Path(p['fichero']).name} "
               f"(huella {huella_fichero(p['fichero'])}), total {formatear(total)}"]
    for v in asientos:
        resumen.extend(_resumen_asiento(v))
    return Plan(resumen, asientos, p["empresa"])


def _a_importar_asientos(ctx: Contexto, p: dict, plan: Plan) -> list[dict]:
    resultado = []
    for v in plan.datos:
        asiento_id, numero = cont.registrar_asiento(ctx.conn, p["empresa"], v)
        resultado.append({"asiento_id": asiento_id, "numero": numero})
    return resultado


registrar(Accion(
    "importar_asientos", "Importar asientos",
    "Importa asientos desde un CSV «asiento;fecha;subcuenta;nombre_subcuenta;concepto;debe;haber;documento».",
    "modificacion", "Contabilidad",
    (P_EMPRESA, Parametro("fichero", "fichero", "Ruta del fichero CSV")),
    roles=ESCRITURA, validar=_v_importar_asientos, aplicar=_a_importar_asientos))


# -- Perfil fiscal
_P_PERFIL = (
    P_EMPRESA, P_EJERCICIO,
    Parametro("forma_juridica", "opcion", "Forma jurídica", opciones=perfil_mod.FORMAS_JURIDICAS),
    Parametro("regimen_iva", "opcion", "Régimen de IVA", opciones=perfil_mod.REGIMENES_IVA),
    Parametro("tiene_empleados", "booleano", "¿Tiene trabajadores por cuenta ajena?"),
    Parametro("paga_profesionales", "booleano", "¿Paga a profesionales con retención?"),
    Parametro("tiene_alquileres", "booleano", "¿Paga alquileres de locales con retención?"),
    Parametro("sii", "booleano", "¿Está en el SII?"),
    Parametro("gran_empresa", "booleano", "Solo para comprobar el alcance (si es «sí», el programa no es para esta "
              "empresa). ¿Volumen de operaciones del año anterior por encima del umbral de "
              "«gran empresa» de su territorio? (en Gipuzkoa, 6.010.121,04 €)", obligatorio=False, por_defecto=False),
    Parametro("operaciones_intracomunitarias", "booleano", "¿Compra o vende bienes o servicios a empresas de otros "
              "países de la UE? (modelo 349)", obligatorio=False, por_defecto=False),
    Parametro("intracomunitarias_mensual", "booleano", "¿Supera el umbral para declarar el 349 cada mes? (en "
              "Gipuzkoa, más de 50.000 € de entregas y servicios intracomunitarios en el trimestre o en alguno de los "
              "cuatro anteriores)", obligatorio=False, por_defecto=False),
)


def _fuera_de_alcance(ctx: Contexto, empresa_id: int, ejercicio: int) -> str:
    """Mensaje de alcance (SPEC §1 y §3): el umbral lo da el paquete normativo del territorio."""
    territorio = cont.empresa(ctx.conn, empresa_id)["territorio"]
    umbral = ""
    try:
        alcance = ctx.motor.paquete(territorio, ejercicio).tablas.get("alcance", {})
        if "volumen_operaciones_maximo" in alcance:
            umbral = f" ({formatear(alcance['volumen_operaciones_maximo'])} € en {territorio})"
    except LookupError:
        pass
    return ("Este programa es para pymes cuyo volumen de operaciones no supera el umbral de «gran empresa» de su "
            f"territorio{umbral} y que tributan solo a su Hacienda Foral. Las grandes empresas quedan fuera de su alcance.")


def _v_perfil(ctx: Contexto, p: dict) -> Plan:
    datos = {k: v for k, v in p.items() if k not in ("empresa", "ejercicio")}
    limpio = perfil_mod.validar_perfil(ctx.conn, p["empresa"], p["ejercicio"], datos)
    if limpio["gran_empresa"]:
        raise ErrorAccion(_fuera_de_alcance(ctx, p["empresa"], p["ejercicio"]))
    anterior = perfil_mod.perfil(ctx.conn, p["empresa"], p["ejercicio"])
    verbo = "Modificar" if anterior else "Guardar"
    resumen = [f"{verbo} el perfil fiscal {p['ejercicio']} de {_nombre_empresa(ctx, p['empresa'])}:"]
    for k, v in limpio.items():
        texto = ("sí" if v else "no") if isinstance(v, bool) else v
        cambio = ""
        if anterior and anterior[k] != v:
            antes = ("sí" if anterior[k] else "no") if isinstance(anterior[k], bool) else anterior[k]
            cambio = f" (antes: {antes})"
        resumen.append(f"  {k}: {texto}{cambio}")
    resumen.append("  Condiciones de uso: pyme por debajo del umbral de «gran empresa», que tributa solo a su Hacienda "
                   "Foral y no obligada a presentar el modelo 347 (el programa no lo genera)")
    return Plan(resumen, limpio, p["empresa"])


def _a_perfil(ctx: Contexto, p: dict, plan: Plan) -> int:
    return perfil_mod.guardar_perfil(ctx.conn, p["empresa"], p["ejercicio"], plan.datos)


registrar(Accion("guardar_perfil_fiscal", "Perfil fiscal: guardar",
                 "Guarda el perfil fiscal del ejercicio, que decide qué declaraciones aplican.",
                 "modificacion", "Fiscal", _P_PERFIL,
                 roles=ESCRITURA, validar=_v_perfil, aplicar=_a_perfil))


# -- Deshacer
def _v_deshacer(ctx: Contexto, p: dict) -> Plan:
    op = audit.comprobar_deshacer(ctx.conn, p["operacion"])
    if ctx.usuario.rol != "administrador" and op["usuario_id"] != ctx.usuario.id:
        raise AccionDenegada("Solo el administrador puede deshacer operaciones de otra persona")
    original = json.loads(op["resumen"])
    return Plan([f"Deshacer la operación {op['id']} ({op['accion']}, {op['momento']}):"]
                + [f"  {l}" for l in original], None, op["empresa_id"], op["id"])


def _a_deshacer(ctx: Contexto, p: dict, plan: Plan) -> int:
    return audit.aplicar_deshacer(ctx.conn, p["operacion"])


registrar(Accion("deshacer_operacion", "Deshacer", "Revierte una operación confirmada.",
                 "modificacion", "Herramientas",
                 (Parametro("operacion", "entero", "Número de operación (ver historial)"),),
                 roles=ESCRITURA, validar=_v_deshacer, aplicar=_a_deshacer))


# Acciones de otros módulos (se registran al importarse).
from core.actions import catalogo_bancos, catalogo_calendario, catalogo_facturas, catalogo_fiscal  # noqa: E402,F401
