"""Intérprete determinista (sin IA) de peticiones en español → acción del catálogo.

Reglas por palabras clave, en orden de prioridad. Si falta un dato o hay
varias posibilidades, en lugar de suponer, devuelve preguntas (SPEC §8.1:
«peticiones ambiguas → el asistente pregunta antes de actuar»).
"""

from __future__ import annotations

import re

from ai.chat import Intencion, Pregunta
from ai.chat.texto import MESES, contiene, detectar_periodo, normalizar

PERIODO_LIBRE = "__periodo__"           # rellena desde/hasta
PERIODO_MODELO = "__periodo_modelo__"   # rellena periodo (1T, 01, anual) y ejercicio

OPCIONES_PERIODO = [("este mes", "este mes"), ("el mes pasado", "el mes pasado"), ("este trimestre", "este trimestre"),
                    ("el trimestre pasado", "el trimestre pasado"), ("este año", "este año")]

AYUDA = """Puedo ayudarte con, por ejemplo:
  · «dame los ingresos de los últimos cuatro meses» · «gastos del tercer trimestre» · «resultado de este año»
  · «¿qué facturas tengo del proveedor Marcos?» · «facturas pendientes de revisar»
  · «quiero cargar facturas» · «importa el extracto del banco» · «concilia el banco de septiembre»
  · «contabiliza las facturas de octubre» · «prepara el 303 del tercer trimestre» · «marca el 111 como presentado»
  · «¿qué tengo que presentar?» · «saldo del banco» · «previsión de tesorería» · «cuadro de mando»
  · «mayor de la cuenta 4000001» · «sumas y saldos» · «deshaz la última operación»
Antes de cambiar cualquier dato te enseñaré lo que voy a hacer y te pediré confirmación."""

_PARADA = {"de", "del", "en", "este", "esta", "estos", "ultimo", "ultimos", "ultima", "ultimas", "desde", "entre",
           "durante", "que", "pendientes", "pendiente", "por", "sin", "trimestre", "mes", "meses", "ano", "y", "con",
           "a", "al", "hasta", "para", "primer", "segundo", "tercer", "cuarto", *MESES}


_GENERICOS = {"", "proveedor", "proveedores", "cliente", "clientes", "compra", "compras", "venta", "ventas",
              "gasto", "gastos", "ingreso", "ingresos", "recibidas", "emitidas", "acreedor", "acreedores"}


def _nombres_tercero(t: str) -> tuple[bool, list[str]]:
    """Variantes del nombre a buscar: tal cual y sin «proveedor»/«cliente» delante
    (que puede ser una palabra de la frase o parte del propio nombre, p. ej. «Proveedor 4 SL»)."""
    mencionado, nombre = _nombre_tercero(t)
    if not nombre:
        return mencionado, []
    variantes = [nombre]
    palabras = nombre.split()
    while len(palabras) > 1 and palabras[0] in ("proveedor", "proveedora", "cliente", "acreedor"):
        palabras = palabras[1:]
        variantes.append(" ".join(palabras))
    return True, variantes


def _nombre_tercero(t: str) -> tuple[bool, str | None]:
    """(¿se menciona un proveedor/cliente concreto?, nombre). Si se menciona pero no se puede
    extraer el nombre, devuelve (True, None) para PREGUNTAR en lugar de quitar el filtro."""
    candidatos = [m for m in (
        re.search(r"\b(?:proveedor(?:a|es)?|clientes?|acreedor(?:es)?) (?:llamad[oa] )?(.+)", t),
        re.search(r"\bfacturas? (?:de la |del |de )(.+)", t)) if m]
    if not candidatos:
        return False, None
    m = min(candidatos, key=lambda x: x.start())
    palabras = []
    for p in m.group(1).split():
        # Los números forman parte de los nombres («Talleres 2000»); solo cortan los periodos («3t», «2026»).
        if p in _PARADA or re.fullmatch(r"[1-4]t|20\d\d", p):
            break
        palabras.append(p)
    while palabras and palabras[0] in ("el", "la", "los", "las"):
        palabras.pop(0)
    nombre = " ".join(palabras).strip()
    if nombre in _GENERICOS:
        # «facturas de proveedores», «facturas de septiembre»: no hay un tercero concreto.
        concreto = bool(palabras) and palabras[0] in ("proveedor", "cliente", "acreedor") and len(palabras) > 1
        return concreto, None
    return True, nombre


def _tipo_factura(t: str) -> str | None:
    if contiene(t, "proveedor*", "recibid*", "compra*", "acreedor*", "soportad*", "gasto*"):
        return "recibida"
    if contiene(t, "cliente*", "emitid*", "expedid*", "venta*", "repercutid*", "ingreso*"):
        return "emitida"
    return None


def _pregunta_tipo_factura() -> Pregunta:
    return Pregunta("tipo", "¿Facturas recibidas (de proveedores) o emitidas (a clientes)?",
                    [("recibidas", "recibida"), ("emitidas", "emitida")], "opcion")


def _periodo(intencion: Intencion, t: str, ctx, obligatorio: bool, pregunta: str) -> None:
    p = detectar_periodo(t, ctx.hoy)
    if p:
        intencion.parametros.update(desde=p.desde.isoformat(), hasta=p.hasta.isoformat())
        intencion.explicacion += f" · periodo: {p.descripcion}"
    elif obligatorio:
        intencion.preguntas.append(Pregunta(PERIODO_LIBRE, pregunta, list(OPCIONES_PERIODO), "periodo"))


def _periodo_modelo(intencion: Intencion, t: str, ctx, modelo: str | None) -> None:
    p = detectar_periodo(t, ctx.hoy)
    if p and p.codigo:
        intencion.parametros.update(periodo=p.codigo, ejercicio=p.ejercicio)
        intencion.explicacion += f" · periodo: {p.descripcion}"
        return
    opciones = []
    if modelo:
        opciones = [(f"{per}/{ej}", (per, ej)) for per, ej in ctx.periodos_pendientes(modelo)]
    intencion.preguntas.append(Pregunta(
        PERIODO_MODELO, "¿De qué periodo? (por ejemplo «3T», «septiembre» o «anual»)", opciones, "periodo_modelo"))


def _modelo_conocido(t: str, ctx) -> str | None:
    """Número de tres cifras que sea un modelo del paquete normativo (no una cuenta ni un importe)."""
    for m in re.findall(r"\b([0-9]{3})\b", t):
        if m in ctx.modelos():
            return m
    return None


def _categoria_retenciones(t: str) -> str | None:
    if contiene(t, "alquiler*", "arrendamiento*", "local*"):
        return "retenciones_arrendamientos"
    if contiene(t, "profesional*", "trabajador*", "nomina*", "asesor*", "autonomo*"):
        return "retenciones_trabajo_actividades"
    return None


class InterpreteReglas:
    """Intérprete por reglas. ``contexto`` ofrece hoy y búsquedas de solo lectura."""

    def interpretar(self, texto: str, ctx) -> Intencion:
        t = normalizar(texto)
        if not t:
            return Intencion(None, mensaje="¿En qué te ayudo? Escribe «ayuda» para ver ejemplos.")
        for regla in (self._ayuda, self._deshacer, self._presentada, self._importar_facturas, self._importar_extracto,
                      self._conciliar, self._contabilizar, self._libro_iva, self._modelo, self._facturas,
                      self._ingresos_gastos, self._tesoreria, self._avisos, self._cuadro, self._mayor, self._diario,
                      self._sumas, self._historial, self._terceros, self._perfil):
            intencion = regla(t, ctx)
            if intencion is not None:
                return intencion
        return Intencion(None, mensaje="No te he entendido. Escribe «ayuda» para ver lo que puedo hacer.")

    # ------------------------------------------------------------ reglas
    def _ayuda(self, t, ctx):
        if t in ("ayuda", "help", "menu") or contiene(t, "que puedes hacer", "que sabes hacer", "como funcionas"):
            return Intencion(None, mensaje=AYUDA)

    def _deshacer(self, t, ctx):
        if not contiene(t, "deshaz", "deshacer", "deshazlo", "revierte", "revertir"):
            return None
        m = re.search(r"\boperacion (\d+)\b", t)
        if m:
            return Intencion("deshacer_operacion", {"operacion": int(m.group(1))},
                             explicacion=f"Entiendo: deshacer la operación {m.group(1)}")
        ultima = ctx.ultima_operacion()
        if ultima is None:
            return Intencion(None, mensaje="No encuentro ninguna operación tuya que se pueda deshacer.")
        return Intencion("deshacer_operacion", {"operacion": ultima[0]},
                         explicacion=f"Entiendo: deshacer tu última operación (nº {ultima[0]}, {ultima[1]})")

    def _presentada(self, t, ctx):
        if not contiene(t, "presentad*") or contiene(t, "que tengo que", "pendientes de presentar", "por presentar"):
            return None
        modelo = _modelo_conocido(t, ctx)
        i = Intencion("marcar_presentada", {"fecha": ctx.hoy.isoformat()},
                      explicacion=f"Entiendo: marcar como presentado el modelo {modelo or '?'}, con fecha de hoy")
        if modelo:
            i.parametros["modelo"] = modelo
        else:
            i.preguntas.append(Pregunta("modelo", "¿Qué modelo has presentado? (por ejemplo 111 o 115)"))
        _periodo_modelo(i, t, ctx, modelo)
        return i

    def _importar_facturas(self, t, ctx):
        if not (contiene(t, "carg*", "sub*", "import*", "met*", "registr*") and contiene(t, "factura", "facturas")):
            return None
        i = Intencion("importar_facturas", explicacion="Entiendo: importar facturas desde un fichero CSV")
        tipo = _tipo_factura(t)
        if tipo:
            i.parametros["tipo"] = tipo
        else:
            i.preguntas.append(_pregunta_tipo_factura())
        i.preguntas.append(Pregunta("fichero", "¿Qué fichero? Escribe su ruta completa (formato en docs/FORMATOS_IMPORTACION.md).",
                                    tipo="fichero"))
        return i

    def _importar_extracto(self, t, ctx):
        if not (contiene(t, "carg*", "sub*", "import*") and contiene(t, "extracto*", "banco*", "movimiento*", "norma")):
            return None
        i = Intencion("importar_extracto", {"formato": "csv" if contiene(t, "csv") else "norma43"},
                      explicacion="Entiendo: importar un extracto bancario")
        self._cuenta(i, ctx)
        i.preguntas.append(Pregunta("fichero", "¿Qué fichero? Escribe su ruta completa.", tipo="fichero"))
        return i

    def _cuenta(self, i: Intencion, ctx) -> None:
        cuentas = ctx.cuentas_bancarias()
        if len(cuentas) == 1:
            i.parametros["cuenta"] = cuentas[0]["id"]
        elif cuentas:
            i.preguntas.append(Pregunta("cuenta", "¿De qué cuenta?",
                                        [(f"{c['nombre']} ({c['iban'][-4:]})", c["id"]) for c in cuentas], "opcion"))
        else:
            i.preguntas.clear()
            i.accion = None
            i.mensaje = "Aún no hay cuentas bancarias dadas de alta (acción alta_cuenta_bancaria)."

    def _conciliar(self, t, ctx):
        if not contiene(t, "concilia*"):
            return None
        i = Intencion("conciliar_banco", explicacion="Entiendo: conciliar automáticamente los movimientos del banco")
        _periodo(i, t, ctx, obligatorio=False, pregunta="")
        return i

    def _contabilizar(self, t, ctx):
        if not contiene(t, "contabiliz*", "pasa a contabilidad"):
            return None
        i = Intencion("contabilizar_facturas", explicacion="Entiendo: contabilizar las facturas revisadas")
        tipo = _tipo_factura(t)
        if tipo:
            i.parametros["tipo"] = tipo
            i.explicacion += f" ({tipo}s)"
        _periodo(i, t, ctx, obligatorio=False, pregunta="")
        return i

    def _libro_iva(self, t, ctx):
        if not (contiene(t, "libro*") and contiene(t, "iva", "registro")):
            return None
        i = Intencion("libro_iva", explicacion="Entiendo: libro registro de IVA")
        tipo = _tipo_factura(t)
        if tipo:
            i.parametros["tipo"] = tipo
        else:
            i.preguntas.append(_pregunta_tipo_factura())
        _periodo(i, t, ctx, obligatorio=True, pregunta="¿De qué periodo?")
        return i

    def _modelo(self, t, ctx):
        modelo = _modelo_conocido(t, ctx)
        es_iva = contiene(t, "iva") and contiene(t, "trimestre", "liquidacion", "declaracion", "pagar", "sale",
                                                 "cuanto", "prepara*", "borrador", "1t", "2t", "3t", "4t", "anual",
                                                 *MESES)
        es_ret = contiene(t, "retencion*")
        es_intra = contiene(t, "intracomunitari*", "recapitulativa") and not contiene(t, "factura", "facturas")
        if not (modelo and contiene(t, "prepara*", "borrador", "calcula*", "modelo", "sale", "dame", "ver", "ensena*",
                                    "como va", "cuanto", "haz")) and not es_iva and not es_ret and not es_intra:
            return None
        i = Intencion("borrador_modelo", explicacion="")
        if not modelo:
            # El código del modelo depende del territorio, del año y del perfil: se busca en el paquete normativo.
            p = detectar_periodo(t, ctx.hoy)
            ejercicio = p.ejercicio if p else ctx.hoy.year
            periodicidad = None if not (p and p.codigo) else (
                "anual" if p.codigo == "anual" else "trimestral" if p.codigo.endswith("T") else "mensual")
            if es_intra:
                categorias = ["intracomunitarias"]
            elif es_iva:
                categorias = ["iva_anual"] if (periodicidad == "anual" or contiene(t, "anual", "resumen")) else ["iva_periodico"]
            else:
                categoria = _categoria_retenciones(t)
                categorias = [categoria] if categoria else ["retenciones_trabajo_actividades", "retenciones_arrendamientos"]
            candidatos = [c for cat in categorias for c in ctx.modelos_de(cat, ejercicio)]
            if periodicidad and len(candidatos) > 1:
                encajan = [c for c in candidatos if periodicidad in c["periodicidades"]]
                candidatos = encajan or candidatos
            if not candidatos:
                return Intencion(None, mensaje="No encuentro ese modelo en el paquete normativo de tu territorio para "
                                               f"{ejercicio}.")
            if len(candidatos) == 1:
                modelo = candidatos[0]["codigo"]
            else:
                i.preguntas.append(Pregunta("modelo", "¿Qué modelo?",
                                            [(f"{c['codigo']} — {c['nombre']}", c["codigo"]) for c in candidatos], "opcion"))
        i.explicacion = f"Entiendo: borrador del modelo {modelo or '?'}"
        if modelo:
            i.parametros["modelo"] = modelo
        _periodo_modelo(i, t, ctx, modelo)
        return i

    def _facturas(self, t, ctx):
        if not contiene(t, "factura", "facturas"):
            return None
        i = Intencion("listar_facturas", explicacion="Entiendo: buscar facturas")
        if contiene(t, "revis*"):
            i.parametros["estado"] = "revisar"
            i.explicacion += " pendientes de revisión"
        elif contiene(t, "sin contabilizar", "pendientes de contabilizar", "por contabilizar"):
            i.parametros["estado"] = "lista"
            i.explicacion += " sin contabilizar"
        tipo = _tipo_factura(t)
        if tipo:
            i.parametros["tipo"] = tipo
            i.explicacion += f" {tipo}s"
        mencionado, variantes = _nombres_tercero(t)
        if mencionado and not variantes:
            return Intencion(None, mensaje="¿De qué proveedor o cliente? Dime su nombre o su NIF.")
        if variantes:
            nombre, candidatos = variantes[-1], []
            for variante in variantes:
                candidatos = ctx.terceros(variante)
                if candidatos:
                    nombre = variante
                    break
            if not candidatos:
                return Intencion(None, mensaje=f"No encuentro ningún proveedor ni cliente que se llame «{nombre}».")
            # Las palabras del nombre no cuentan para el periodo («Talleres 2000» no es el año 2000).
            del_nombre = set(nombre.split())
            for c in candidatos:
                del_nombre |= set(normalizar(c["nombre"]).split())
            t = " ".join(w for w in t.split() if w not in del_nombre)
            if len(candidatos) == 1:
                i.parametros["tercero"] = candidatos[0]["nif"]
                i.explicacion += f" de {candidatos[0]['nombre']} ({candidatos[0]['nif']})"
            else:
                i.preguntas.append(Pregunta(
                    "tercero", f"Hay varios que coinciden con «{nombre}». ¿Cuál?",
                    [(f"{c['nombre']} ({c['nif']})", c["nif"]) for c in candidatos], "opcion"))
        _periodo(i, t, ctx, obligatorio=False, pregunta="")
        return i

    def _ingresos_gastos(self, t, ctx):
        ingresos = contiene(t, "ingreso*", "venta*", "facturado", "facturacion", "he vendido", "vendido")
        gastos = contiene(t, "gasto*", "compra*", "gastado")
        resultado = contiene(t, "resultado*", "beneficio*", "perdida*", "ganado", "ganancia*")
        if not (ingresos or gastos or resultado):
            return None
        tipo = "resultado" if resultado or (ingresos and gastos) else ("ingresos" if ingresos else "gastos")
        i = Intencion("ingresos_gastos", {"tipo": tipo}, explicacion=f"Entiendo: {tipo}")
        _periodo(i, t, ctx, obligatorio=True, pregunta=f"¿De qué periodo quieres los {tipo}?")
        return i

    def _tesoreria(self, t, ctx):
        if contiene(t, "prevision*", "previsto", "cobro*", "pago*", "me deben", "debo", "por cobrar", "por pagar",
                    "tesoreria"):
            i = Intencion("tesoreria", explicacion="Entiendo: previsión de tesorería (saldo, cobros y pagos pendientes)")
            p = detectar_periodo(t, ctx.hoy)
            if p and p.hasta >= ctx.hoy:
                i.parametros["hasta"] = p.hasta.isoformat()
                i.explicacion += f" hasta {p.hasta.isoformat()}"
            return i
        if contiene(t, "movimiento*") and contiene(t, "banco*", "bancario*", "concilia*", "cuenta*"):
            i = Intencion("movimientos_bancarios", explicacion="Entiendo: movimientos bancarios")
            if contiene(t, "sin conciliar", "pendiente*", "no conciliado*"):
                i.parametros["estado"] = "pendiente"
                i.explicacion += " sin conciliar"
            _periodo(i, t, ctx, obligatorio=False, pregunta="")
            return i
        if contiene(t, "saldo*", "dinero", "banco*", "cuentas bancarias", "cuenta bancaria"):
            return Intencion("cuentas_bancarias", explicacion="Entiendo: saldos de las cuentas bancarias")

    def _avisos(self, t, ctx):
        if contiene(t, "calendario", "vencimientos"):
            p = detectar_periodo(t, ctx.hoy)
            anio = p.ejercicio if p else ctx.hoy.year
            return Intencion("calendario_fiscal", {"ejercicio": anio}, explicacion=f"Entiendo: calendario fiscal {anio}")
        if contiene(t, "aviso*", "presentar", "declaraciones", "plazo*", "vence*", "pendiente de presentar"):
            return Intencion("avisos", explicacion="Entiendo: declaraciones próximas o vencidas sin presentar")

    def _cuadro(self, t, ctx):
        if contiene(t, "cuadro de mando", "resumen", "como vamos", "como va la empresa", "inicio", "panel"):
            return Intencion("cuadro_de_mando", explicacion="Entiendo: cuadro de mando")

    def _mayor(self, t, ctx):
        m = re.search(r"\bcuenta (\d{1,12})\b|\bsubcuenta (\d{1,12})\b|\bmayor (?:de (?:la )?)?(\d{1,12})\b", t)
        if not (contiene(t, "mayor") or m):
            return None
        i = Intencion("libro_mayor", explicacion="Entiendo: libro mayor")
        p = detectar_periodo(t, ctx.hoy)
        i.parametros["ejercicio"] = p.ejercicio if p else ctx.hoy.year
        if p and p.codigo != "anual":
            i.parametros.update(desde=p.desde.isoformat(), hasta=p.hasta.isoformat())
        if m:
            cuenta = next(g for g in m.groups() if g)
            i.parametros["cuenta"] = cuenta
            i.explicacion += f" de la cuenta {cuenta}"
        else:
            i.preguntas.append(Pregunta("cuenta", "¿De qué cuenta o subcuenta? (por ejemplo 572 o 4000001)"))
        return i

    def _diario(self, t, ctx):
        if not contiene(t, "diario", "asientos"):
            return None
        p = detectar_periodo(t, ctx.hoy)
        i = Intencion("libro_diario", {"ejercicio": p.ejercicio if p else ctx.hoy.year}, explicacion="Entiendo: libro diario")
        if p and p.codigo != "anual":
            i.parametros.update(desde=p.desde.isoformat(), hasta=p.hasta.isoformat())
        return i

    def _sumas(self, t, ctx):
        if not contiene(t, "sumas y saldos", "balance*"):
            return None
        p = detectar_periodo(t, ctx.hoy)
        i = Intencion("sumas_y_saldos", {"ejercicio": p.ejercicio if p else ctx.hoy.year},
                      explicacion="Entiendo: balance de sumas y saldos")
        if p and p.codigo != "anual":
            i.parametros["hasta"] = p.hasta.isoformat()
        for nivel in ("grupo", "subgrupo", "cuenta"):
            if contiene(t, f"por {nivel}", f"a nivel de {nivel}", f"nivel {nivel}"):
                i.parametros["nivel"] = nivel
        return i

    def _historial(self, t, ctx):
        if contiene(t, "historial", "quien ha cambiado", "ultimos cambios", "trazabilidad", "operaciones"):
            return Intencion("historial_operaciones", explicacion="Entiendo: historial de cambios")

    def _terceros(self, t, ctx):
        if contiene(t, "proveedores", "clientes"):
            return Intencion("terceros", explicacion="Entiendo: lista de proveedores y clientes")

    def _perfil(self, t, ctx):
        if contiene(t, "que modelos", "que declaraciones", "modelos me tocan", "me corresponden"):
            return Intencion("modelos_aplicables", {"ejercicio": ctx.hoy.year},
                             explicacion=f"Entiendo: declaraciones que te corresponden en {ctx.hoy.year}")
        if contiene(t, "perfil fiscal"):
            return Intencion("ver_perfil_fiscal", {"ejercicio": ctx.hoy.year}, explicacion="Entiendo: perfil fiscal")
