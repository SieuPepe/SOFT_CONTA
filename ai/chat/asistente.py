"""Asistente conversacional: une el intérprete con el catálogo de acciones.

Garantías (SPEC §2 P5–P6, §8):
* Las cifras salen SIEMPRE de una acción de consulta del catálogo, con su origen.
  El asistente nunca calcula ni redacta cifras por su cuenta.
* Una acción que cambia datos solo se ejecuta tras mostrar el resumen y recibir
  un «sí» explícito a ESA propuesta. Cualquier otra respuesta la descarta.
* Usa los permisos del usuario (los aplica el Servicio).
* Avisa de que es un asistente automático (Reglamento europeo de IA).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ai.chat import Intencion, Interprete, Pregunta
from ai.chat.interprete import PERIODO_LIBRE, PERIODO_MODELO, InterpreteReglas
from ai.chat.texto import detectar_periodo, es_afirmacion, es_negacion, normalizar
from core.actions import Propuesta, Servicio, Tabla, Usuario
from core.errores import ErrorUsuario
from core.money import formatear

PRESENTACION = ("Hola. Soy el asistente automático del programa: no soy una persona. "
                "Las cifras que te doy salen de tus datos y te digo de dónde; antes de cambiar nada te pediré "
                "confirmación. Escribe «ayuda» para ver ejemplos.")


@dataclass
class Respuesta:
    texto: str
    tabla: Tabla | None = None
    accion: str | None = None
    parametros: dict[str, Any] = field(default_factory=dict)
    propuesta: Propuesta | None = None          # pendiente de confirmar
    operacion_id: int | None = None             # si se ha ejecutado un cambio
    opciones: list[str] = field(default_factory=list)


class ContextoChat:
    """Lo que el intérprete puede consultar (solo lectura, con los permisos del usuario)."""

    def __init__(self, servicio: Servicio, usuario: Usuario, empresa_id: int | None, hoy: date):
        self.servicio, self.usuario, self.empresa_id, self.hoy = servicio, usuario, empresa_id, hoy

    def _consultar(self, accion: str, params: dict) -> list[dict]:
        if self.empresa_id is None:
            return []
        try:
            return self.servicio.consultar(self.usuario, accion, {"empresa": self.empresa_id, **params}).filas
        except ErrorUsuario:
            return []

    def terceros(self, buscar: str) -> list[dict]:
        return self._consultar("terceros", {"buscar": buscar})

    def cuentas_bancarias(self) -> list[dict]:
        return self._consultar("cuentas_bancarias", {})

    def periodos_pendientes(self, modelo: str) -> list[tuple[str, int]]:
        resultado = []
        for ejercicio in (self.hoy.year - 1, self.hoy.year):
            for f in self._consultar("calendario_fiscal", {"ejercicio": ejercicio, "hoy": self.hoy.isoformat()}):
                if f["modelo"] == modelo and f["estado"] != "presentada" and f["vence"] <= \
                        date(self.hoy.year, self.hoy.month, 1).replace(year=self.hoy.year + 1).isoformat():
                    resultado.append((f["periodo"], ejercicio))
        return resultado[:6]

    def modelos(self) -> set[str]:
        if self.empresa_id is None:
            return set()
        try:
            territorio = self.servicio.conn.execute("SELECT territorio FROM empresas WHERE id = ?",
                                                    (self.empresa_id,)).fetchone()[0]
            anios = (self.hoy.year, self.hoy.year - 1)
            codigos: set[str] = set()
            for a in anios:
                try:
                    codigos |= {m.codigo for m in self.servicio.motor.paquete(territorio, a).modelos}
                except LookupError:
                    continue
            return codigos
        except Exception:  # noqa: BLE001
            return set()

    def modelos_de(self, categoria: str, ejercicio: int) -> list[dict]:
        """Modelos del paquete de ese ejercicio con esa categoría; si hay perfil fiscal, solo los que aplican."""
        if self.empresa_id is None:
            return []
        territorio = self.servicio.conn.execute("SELECT territorio FROM empresas WHERE id = ?",
                                                (self.empresa_id,)).fetchone()[0]
        try:
            paquete = self.servicio.motor.paquete(territorio, ejercicio)
        except LookupError:
            return []
        modelos = [{"codigo": m.codigo, "nombre": m.nombre, "periodicidades": {p["valor"] for p in m.periodicidad}}
                   for m in paquete.modelos if m.categoria == categoria and m.borrador]
        aplicables = {f["codigo"] for f in self._consultar("modelos_aplicables", {"ejercicio": ejercicio})}
        if not aplicables:
            # Sin perfil fiscal: se supone una pyme dentro del alcance del producto (SPEC §1), con todas las
            # obligaciones posibles salvo las de gran empresa.
            supuesto = {"territorio": territorio, "ejercicio": ejercicio, "empresa_id": self.empresa_id,
                        "forma_juridica": "SL", "regimen_iva": "general", "tiene_empleados": True,
                        "paga_profesionales": True, "tiene_alquileres": True, "sii": False, "gran_empresa": False,
                        "operaciones_intracomunitarias": True, "intracomunitarias_mensual": False}
            aplicables = {m.codigo for m in self.servicio.motor.modelos_aplicables(supuesto)}
        filtrados = [m for m in modelos if m["codigo"] in aplicables]
        return filtrados or modelos  # si el perfil no lo incluye, el borrador lo advertirá

    def ultima_operacion(self) -> tuple[int, str] | None:
        fila = self.servicio.conn.execute(
            """SELECT id, accion FROM operaciones WHERE usuario_id = ? AND estado = 'aplicada' AND deshace_a IS NULL
               AND accion != 'deshacer_operacion' ORDER BY id DESC LIMIT 1""", (self.usuario.id,)).fetchone()
        return (fila[0], fila[1]) if fila else None


class Asistente:
    def __init__(self, servicio: Servicio, usuario: Usuario, empresa_id: int | None = None,
                 interprete: Interprete | None = None, hoy: date | None = None):
        self.servicio = servicio
        self.usuario = usuario
        self.interprete = interprete or InterpreteReglas()
        self.hoy = hoy or date.today()
        self.empresa_id = empresa_id if empresa_id is not None else self._unica_empresa()
        self.propuesta: Propuesta | None = None
        self.pendiente: Intencion | None = None

    def _unica_empresa(self) -> int | None:
        filas = self.servicio.consultar(self.usuario, "listar_empresas").filas
        return filas[0]["id"] if len(filas) == 1 else None

    def presentacion(self) -> str:
        return PRESENTACION

    # ------------------------------------------------------------ bucle
    def responder(self, texto: str) -> Respuesta:
        aviso_descarte = ""
        if self.propuesta is not None:
            propuesta, self.propuesta = self.propuesta, None
            if es_afirmacion(texto):
                return self._confirmar(propuesta)
            self.servicio.descartar(propuesta.token)
            if es_negacion(texto):
                return Respuesta("De acuerdo, no he cambiado nada.")
            aviso_descarte = "(He descartado la propuesta anterior sin hacer nada.)\n"
        if self.pendiente is not None:
            if es_negacion(texto):
                self.pendiente = None
                return Respuesta("De acuerdo, lo dejamos.")
            r = self._contestar_pregunta(texto)
        else:
            ctx = ContextoChat(self.servicio, self.usuario, self.empresa_id, self.hoy)
            intencion = self.interprete.interpretar(texto, ctx)
            r = self._avanzar(intencion)
        if aviso_descarte:
            r.texto = aviso_descarte + r.texto
        return r

    def _avanzar(self, intencion: Intencion) -> Respuesta:
        if intencion.accion is None:
            return Respuesta(intencion.mensaje or "No te he entendido.")
        try:
            accion = self.servicio.catalogo.obtener(intencion.accion)
        except ErrorUsuario as exc:
            return Respuesta(str(exc))
        if any(p.nombre == "empresa" for p in accion.parametros) and "empresa" not in intencion.parametros:
            if self.empresa_id is None:
                empresas = self.servicio.consultar(self.usuario, "listar_empresas").filas
                if not empresas:
                    return Respuesta("Aún no hay ninguna empresa dada de alta.")
                if not any(p.parametro == "empresa" for p in intencion.preguntas):
                    intencion.preguntas.insert(0, Pregunta(
                        "empresa", "¿De qué empresa?", [(f"{e['razon_social']} ({e['nif']})", e["id"]) for e in empresas],
                        "opcion"))
            else:
                intencion.parametros["empresa"] = self.empresa_id
        if intencion.preguntas:
            self.pendiente = intencion
            return self._preguntar(intencion.preguntas[0])
        self.pendiente = None
        return self._ejecutar(intencion)

    def _preguntar(self, p: Pregunta) -> Respuesta:
        texto = p.texto
        if p.opciones:
            texto += "\n" + "\n".join(f"  {n}. {etiqueta}" for n, (etiqueta, _) in enumerate(p.opciones, start=1))
        return Respuesta(texto, opciones=[e for e, _ in p.opciones])

    def _contestar_pregunta(self, texto: str) -> Respuesta:
        intencion = self.pendiente
        p = intencion.preguntas[0]
        valor = self._valor(p, texto)
        if valor is None:
            r = self._preguntar(p)
            r.texto = "No he entendido la respuesta. " + r.texto
            return r
        intencion.preguntas.pop(0)
        if p.parametro == PERIODO_LIBRE:
            intencion.parametros.update(desde=valor.desde.isoformat(), hasta=valor.hasta.isoformat())
            intencion.explicacion += f" · periodo: {valor.descripcion}"
        elif p.parametro == PERIODO_MODELO:
            intencion.parametros.update(periodo=valor[0], ejercicio=valor[1])
            intencion.explicacion += f" · periodo: {valor[0]}/{valor[1]}"
        else:
            intencion.parametros[p.parametro] = valor
            etiqueta = next((e for e, v in p.opciones if v == valor), None)
            if p.parametro == "empresa":
                self.empresa_id = valor
            elif etiqueta:
                intencion.explicacion += f" · {etiqueta}"
        return self._avanzar(intencion)

    def _valor(self, p: Pregunta, texto: str):
        t = normalizar(texto)
        if p.opciones:
            if t.isdigit() and 1 <= int(t) <= len(p.opciones):
                elegido = p.opciones[int(t) - 1][1]
                return detectar_periodo(elegido, self.hoy) if p.tipo == "periodo" else elegido
            coinciden = [v for etiqueta, v in p.opciones if t and (t == normalizar(etiqueta) or t in normalizar(etiqueta))]
            if len(coinciden) == 1:
                elegido = coinciden[0]
                if p.tipo == "periodo":
                    return detectar_periodo(elegido, self.hoy)
                return elegido
            if p.tipo == "opcion":
                return None
        if p.tipo == "periodo":
            return detectar_periodo(texto, self.hoy)
        if p.tipo == "periodo_modelo":
            m = re.fullmatch(r"([1-4]t|0[1-9]|1[0-2]|anual)/(20\d\d)", t)
            if m:
                return (m.group(1).upper() if m.group(1) != "anual" else "anual", int(m.group(2)))
            per = detectar_periodo(texto, self.hoy)
            if per and per.codigo:
                return (per.codigo, per.ejercicio)
            return None
        if p.tipo == "fichero":
            limpio = texto.strip().strip('"').strip("'")
            return limpio or None
        if p.tipo == "entero":
            return int(t) if t.isdigit() else None
        return texto.strip() or None

    # ------------------------------------------------------------ ejecución
    def _ejecutar(self, intencion: Intencion) -> Respuesta:
        accion = self.servicio.catalogo.obtener(intencion.accion)
        params = intencion.parametros
        try:
            if accion.tipo == "consulta":
                resultado = self.servicio.consultar(self.usuario, accion.nombre, params)
                return self._respuesta_consulta(accion, intencion, resultado)
            propuesta = self.servicio.proponer(self.usuario, accion.nombre, params)
        except ErrorUsuario as exc:
            return Respuesta(f"{intencion.explicacion}\nNo se puede: {exc}", accion=accion.nombre, parametros=params)
        self.propuesta = propuesta
        texto = (f"{intencion.explicacion}\nSi confirmas, haré lo siguiente:\n"
                 + "\n".join(f"  {l}" for l in propuesta.resumen)
                 + "\n¿Lo confirmas? (sí / no)")
        return Respuesta(texto, accion=accion.nombre, parametros=params, propuesta=propuesta, opciones=["sí", "no"])

    def _confirmar(self, propuesta: Propuesta) -> Respuesta:
        try:
            r = self.servicio.confirmar(self.usuario, propuesta.token)
        except ErrorUsuario as exc:
            return Respuesta(f"No se ha podido hacer: {exc}")
        return Respuesta(f"Hecho. Ha quedado registrado como operación nº {r.operacion_id}; "
                         "si te has equivocado, dime «deshaz la última operación».",
                         accion=propuesta.accion, parametros=propuesta.parametros, operacion_id=r.operacion_id)

    def _respuesta_consulta(self, accion, intencion: Intencion, resultado) -> Respuesta:
        base = Respuesta("", accion=accion.nombre, parametros=intencion.parametros)
        if not isinstance(resultado, Tabla):
            base.texto = f"{intencion.explicacion}\n" + "\n".join(f"  {k}: {v}" for k, v in resultado.items())
            return base
        base.tabla = resultado
        filas = resultado.filas
        lineas = [intencion.explicacion]
        if accion.nombre == "ingresos_gastos":
            total = filas[-1]
            clave = intencion.parametros["tipo"]
            lineas.append(f"{clave.capitalize()}: {formatear(total[clave])} €.")
        elif accion.nombre == "borrador_modelo":
            res = next((f for f in filas if f.get("clave_linea") == "resultado"), None)
            if res:
                desc = res["descripcion"]
                desc = desc if desc.startswith("Resultado") else f"Resultado — {desc}"
                lineas.append(f"{desc}: {res['valor']} € (borrador).")
        elif not filas:
            lineas.append("No hay datos para lo que pides.")
        else:
            lineas.append(f"{len(filas)} resultado{'s' if len(filas) != 1 else ''}.")
        lineas.append(f"De dónde sale: {resultado.origen}")
        lineas += [f"AVISO: {a}" for a in resultado.avisos]
        base.texto = "\n".join(l for l in lineas if l)
        return base
