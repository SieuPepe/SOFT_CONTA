"""Catálogo de acciones: tipos y servicio de ejecución (SPEC §8.1).

Toda función de usuario es una ``Accion`` con nombre y parámetros. Menús y
chat llaman al mismo ``Servicio`` y obtienen el mismo resultado.

* Consultas: se ejecutan directamente (``Servicio.consultar``).
* Modificaciones: ``proponer`` (valida y devuelve un resumen, sin tocar
  datos) → ``confirmar`` (graba con trazabilidad) → se pueden deshacer con la
  acción ``deshacer_operacion``.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Literal

from core import audit
from core.db import transaccion
from core.errores import ErrorUsuario
from core.money import ImporteInvalido, a_centimos

ROLES = ("administrador", "administrativo", "asesor_externo")
TODOS = frozenset(ROLES)
ESCRITURA = frozenset({"administrador", "administrativo"})
ADMIN = frozenset({"administrador"})

TIPOS_PARAMETRO = ("texto", "entero", "fecha", "importe", "booleano", "opcion", "fichero", "lineas", "empresa")


class ErrorAccion(ErrorUsuario):
    pass


class AccionDenegada(ErrorAccion):
    pass


class PropuestaCaducada(ErrorAccion):
    pass


@dataclass(frozen=True)
class Usuario:
    id: int
    nombre: str
    rol: str


@dataclass(frozen=True)
class Parametro:
    nombre: str
    tipo: str
    descripcion: str
    obligatorio: bool = True
    opciones: tuple[str, ...] = ()
    por_defecto: Any = None

    def __post_init__(self):
        if self.tipo not in TIPOS_PARAMETRO:
            raise ValueError(f"Tipo de parámetro desconocido: {self.tipo}")


@dataclass(frozen=True)
class Columna:
    clave: str
    titulo: str
    tipo: Literal["texto", "importe", "entero", "fecha"] = "texto"


@dataclass(frozen=True)
class Tabla:
    """Resultado de una consulta. ``origen`` explica de dónde sale cada cifra (P5)."""

    columnas: tuple[Columna, ...]
    filas: list[dict[str, Any]]
    origen: str
    avisos: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    resumen: list[str]
    datos: Any = None
    empresa_id: int | None = None
    deshace_a: int | None = None


@dataclass
class Contexto:
    conn: sqlite3.Connection
    usuario: Usuario
    motor: Any  # rules.MotorReglas


@dataclass(frozen=True)
class Accion:
    nombre: str
    titulo: str
    descripcion: str
    tipo: Literal["consulta", "modificacion"]
    menu: str
    parametros: tuple[Parametro, ...] = ()
    roles: frozenset[str] = TODOS
    consultar: Callable[[Contexto, dict], Tabla | dict] | None = None
    validar: Callable[[Contexto, dict], Plan] | None = None
    aplicar: Callable[[Contexto, dict, Plan], Any] | None = None

    def __post_init__(self):
        if self.tipo == "consulta" and (self.consultar is None or self.validar or self.aplicar):
            raise ValueError(f"{self.nombre}: una consulta solo define «consultar»")
        if self.tipo == "modificacion" and (self.validar is None or self.aplicar is None or self.consultar):
            raise ValueError(f"{self.nombre}: una modificación define «validar» y «aplicar»")
        if self.tipo == "modificacion" and "asesor_externo" in self.roles:
            raise ValueError(f"{self.nombre}: el asesor externo es de solo lectura")


@dataclass(frozen=True)
class Propuesta:
    token: str
    accion: str
    titulo: str
    parametros: dict[str, Any]
    resumen: list[str]
    usuario_id: int


@dataclass(frozen=True)
class Resultado:
    operacion_id: int
    valor: Any


class Catalogo:
    def __init__(self) -> None:
        self._acciones: dict[str, Accion] = {}

    def registrar(self, accion: Accion) -> Accion:
        if accion.nombre in self._acciones:
            raise ValueError(f"Acción repetida: {accion.nombre}")
        self._acciones[accion.nombre] = accion
        return accion

    def obtener(self, nombre: str) -> Accion:
        try:
            return self._acciones[nombre]
        except KeyError:
            raise ErrorAccion(f"No existe la acción «{nombre}»") from None

    def todas(self) -> list[Accion]:
        return sorted(self._acciones.values(), key=lambda a: (a.menu, a.nombre))

    def visibles(self, usuario: Usuario) -> list[Accion]:
        return [a for a in self.todas() if usuario.rol in a.roles]


# ---------------------------------------------------------------- Parámetros
def _coercer(conn: sqlite3.Connection, p: Parametro, valor: Any) -> Any:
    try:
        if p.tipo == "texto":
            return str(valor).strip()
        if p.tipo == "entero":
            if isinstance(valor, bool):
                raise ValueError
            return int(valor)
        if p.tipo == "fecha":
            return valor if isinstance(valor, date) else date.fromisoformat(str(valor).strip())
        if p.tipo == "importe":
            return a_centimos(valor)
        if p.tipo == "booleano":
            if isinstance(valor, bool):
                return valor
            texto = str(valor).strip().lower()
            if texto in ("si", "sí", "s", "true", "1", "yes"):
                return True
            if texto in ("no", "n", "false", "0"):
                return False
            raise ValueError
        if p.tipo == "opcion":
            texto = str(valor).strip()
            if texto not in p.opciones:
                raise ErrorAccion(f"«{p.nombre}» debe ser uno de: {', '.join(p.opciones)}")
            return texto
        if p.tipo == "fichero":
            ruta = Path(str(valor)).expanduser()
            if not ruta.is_file():
                raise ErrorAccion(f"No se encuentra el fichero {ruta}")
            return str(ruta.resolve())
        if p.tipo == "lineas":
            lineas = json.loads(valor) if isinstance(valor, str) else valor
            if not isinstance(lineas, list) or not all(isinstance(l, dict) for l in lineas):
                raise ValueError
            return lineas
        if p.tipo == "empresa":
            texto = str(valor).strip().upper()
            if texto.isdigit():
                fila = conn.execute("SELECT id FROM empresas WHERE id = ?", (int(texto),)).fetchone()
            else:
                fila = conn.execute("SELECT id FROM empresas WHERE nif = ?", (texto,)).fetchone()
            if fila is None:
                raise ErrorAccion(f"No existe la empresa «{valor}» (indica su número o su NIF)")
            return int(fila[0])
    except ErrorAccion:
        raise
    except (ValueError, TypeError, ImporteInvalido, json.JSONDecodeError):
        raise ErrorAccion(f"Valor no válido para «{p.nombre}» ({p.tipo}): {valor!r}") from None
    raise AssertionError(p.tipo)


def preparar_parametros(conn: sqlite3.Connection, accion: Accion, valores: dict[str, Any]) -> dict[str, Any]:
    conocidos = {p.nombre for p in accion.parametros}
    sobran = set(valores) - conocidos
    if sobran:
        raise ErrorAccion(f"Parámetros no reconocidos para «{accion.nombre}»: {', '.join(sorted(sobran))}")
    resultado = {}
    for p in accion.parametros:
        valor = valores.get(p.nombre)
        if valor is None or (isinstance(valor, str) and valor.strip() == ""):
            if p.obligatorio:
                raise ErrorAccion(f"Falta el parámetro «{p.nombre}»: {p.descripcion}")
            resultado[p.nombre] = p.por_defecto
            continue
        resultado[p.nombre] = _coercer(conn, p, valor)
    return resultado


def huella_fichero(ruta: str) -> str:
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()[:16]


# ---------------------------------------------------------------- Servicio
class Servicio:
    """Punto único de entrada para menús, chat y pruebas."""

    def __init__(self, conn: sqlite3.Connection, catalogo: Catalogo | None = None, motor: Any = None):
        from core.actions.catalogo import CATALOGO
        from rules import MotorReglas

        self.conn = conn
        self.catalogo = catalogo or CATALOGO
        self.motor = motor or MotorReglas()
        self._propuestas: dict[str, Propuesta] = {}

    # -- usuarios
    def usuario(self, nombre: str) -> Usuario:
        fila = self.conn.execute(
            "SELECT id, nombre, rol FROM usuarios WHERE nombre = ? AND activo = 1", (nombre,)
        ).fetchone()
        if fila is None:
            raise AccionDenegada(f"Usuario desconocido o inactivo: {nombre}")
        return Usuario(fila["id"], fila["nombre"], fila["rol"])

    def _permitir(self, usuario: Usuario, accion: Accion) -> None:
        if usuario.rol not in accion.roles:
            raise AccionDenegada(f"Tu rol ({usuario.rol}) no permite «{accion.titulo}»")

    def _ctx(self, usuario: Usuario) -> Contexto:
        return Contexto(self.conn, usuario, self.motor)

    # -- consultas
    def consultar(self, usuario: Usuario, nombre: str, parametros: dict[str, Any] | None = None):
        accion = self.catalogo.obtener(nombre)
        if accion.tipo != "consulta":
            raise ErrorAccion(f"«{accion.titulo}» cambia datos: usa proponer y confirmar")
        self._permitir(usuario, accion)
        valores = preparar_parametros(self.conn, accion, parametros or {})
        return accion.consultar(self._ctx(usuario), valores)

    # -- modificaciones
    def proponer(self, usuario: Usuario, nombre: str, parametros: dict[str, Any] | None = None) -> Propuesta:
        accion = self.catalogo.obtener(nombre)
        if accion.tipo != "modificacion":
            raise ErrorAccion(f"«{accion.titulo}» es una consulta: usa consultar")
        self._permitir(usuario, accion)
        valores = preparar_parametros(self.conn, accion, parametros or {})
        # validar es de solo lectura: sin operación en curso, cualquier escritura se rechaza.
        plan = accion.validar(self._ctx(usuario), valores)
        propuesta = Propuesta(
            token=secrets.token_hex(16),
            accion=nombre,
            titulo=accion.titulo,
            parametros=valores,
            resumen=list(plan.resumen),
            usuario_id=usuario.id,
        )
        self._propuestas[propuesta.token] = propuesta
        return propuesta

    def descartar(self, token: str) -> None:
        self._propuestas.pop(token, None)

    def confirmar(self, usuario: Usuario, token: str) -> Resultado:
        propuesta = self._propuestas.get(token)
        if propuesta is None:
            raise PropuestaCaducada("La propuesta no existe o ya se usó")
        if propuesta.usuario_id != usuario.id:
            raise AccionDenegada("Solo quien preparó la propuesta puede confirmarla")
        del self._propuestas[token]  # una propuesta se usa una sola vez, salga bien o mal
        accion = self.catalogo.obtener(propuesta.accion)
        self._permitir(usuario, accion)
        ctx = self._ctx(usuario)
        try:
            with transaccion(self.conn):
                plan = accion.validar(ctx, propuesta.parametros)
                if list(plan.resumen) != propuesta.resumen:
                    raise PropuestaCaducada(
                        "Los datos han cambiado desde que se preparó la propuesta. Revísala de nuevo."
                    )
                operacion_id = audit.iniciar_operacion(
                    self.conn, accion.nombre, propuesta.parametros, propuesta.resumen,
                    usuario.id, plan.empresa_id, plan.deshace_a,
                )
                valor = accion.aplicar(ctx, propuesta.parametros, plan)
                audit.terminar_operacion(self.conn)
        except sqlite3.IntegrityError as exc:
            raise ErrorAccion(f"Los datos no son coherentes: {exc}") from exc
        finally:
            audit.limpiar_contexto(self.conn)
        return Resultado(operacion_id, valor)

    def ejecutar_confirmado(self, usuario: Usuario, nombre: str, parametros: dict[str, Any] | None = None) -> Resultado:
        """Atajo para importaciones por lotes y pruebas: propone y confirma seguidos."""
        return self.confirmar(usuario, self.proponer(usuario, nombre, parametros).token)


def instalar(conn: sqlite3.Connection, nombre_administrador: str) -> Usuario:
    """Crea el primer administrador. Solo se puede hacer con la base de datos vacía."""
    if conn.execute("SELECT 1 FROM usuarios").fetchone():
        raise ErrorAccion("La instalación ya tiene usuarios")
    nombre = (nombre_administrador or "").strip()
    if not nombre:
        raise ErrorAccion("Falta el nombre del administrador")
    try:
        with transaccion(conn):
            audit.iniciar_operacion(conn, "instalacion", {"administrador": nombre},
                                    [f"Crear administrador {nombre}"], None)
            cur = conn.execute("INSERT INTO usuarios (nombre, rol) VALUES (?, 'administrador')", (nombre,))
            audit.terminar_operacion(conn)
    finally:
        audit.limpiar_contexto(conn)
    return Usuario(int(cur.lastrowid), nombre, "administrador")
