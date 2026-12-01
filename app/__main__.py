"""Interfaz provisional de línea de órdenes (Fase 0).

Hace de «menú» hasta que exista la aplicación de escritorio: usa el mismo
catálogo de acciones que usarán los menús y el chat.

Ejemplos:
    python -m app instalar --admin ana
    python -m app --usuario ana acciones
    python -m app --usuario ana ayuda registrar_asiento
    python -m app --usuario ana alta_empresa nif=B12345674 "razon_social=Mi Empresa SL" "domicilio_social=..." territorio=gipuzkoa
    python -m app --usuario ana sumas_y_saldos empresa=1 ejercicio=2026 nivel=cuenta
    python -m app --usuario ana chat          (asistente conversacional)
    python -m app comprobar                   (¿tiene el equipo todo lo necesario?)

La base de datos es el fichero indicado con --bd (o la variable SOFT_CONTA_BD;
por defecto soft_conta.sqlite3 en la carpeta actual).
"""

from __future__ import annotations

import argparse
import os
import sys

from core.actions import ErrorAccion, Servicio, Tabla, instalar
from core.db import conectar
from core.errores import ErrorUsuario
from core.money import formatear

def _celda(valor, tipo: str) -> str:
    if valor is None:
        return ""
    if tipo == "importe":
        return formatear(int(valor))
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    return str(valor)


def imprimir_tabla(t: Tabla) -> None:
    cols = t.columnas
    filas = [[_celda(f.get(c.clave), c.tipo) for c in cols] for f in t.filas]
    anchos = [max([len(c.titulo)] + [len(f[i]) for f in filas]) for i, c in enumerate(cols)]
    derecha = [c.tipo in ("importe", "entero") for c in cols]

    def linea(valores):
        return "  ".join(v.rjust(a) if d else v.ljust(a) for v, a, d in zip(valores, anchos, derecha)).rstrip()

    print(linea([c.titulo for c in cols]))
    print("  ".join("-" * a for a in anchos))
    for f in filas:
        print(linea(f))
    if not filas:
        print("(sin datos)")
    print(f"\nOrigen: {t.origen}")
    for aviso in t.avisos:
        print(f"AVISO: {aviso}")


def imprimir(valor) -> None:
    if isinstance(valor, Tabla):
        imprimir_tabla(valor)
    elif isinstance(valor, dict):
        for k, v in valor.items():
            print(f"{k}: {_celda(v, 'texto')}")
    elif valor is not None:
        print(valor)


def _parametros(pares: list[str]) -> dict:
    resultado = {}
    for par in pares:
        if "=" not in par:
            raise ErrorAccion(f"Los parámetros van como nombre=valor: {par!r}")
        clave, valor = par.split("=", 1)
        resultado[clave.strip()] = valor
    return resultado


def main(argv: list[str] | None = None) -> int:
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="python -m app", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bd", default=os.environ.get("SOFT_CONTA_BD", "soft_conta.sqlite3"))
    ap.add_argument("--usuario", default=os.environ.get("SOFT_CONTA_USUARIO"))
    ap.add_argument("--admin", help="Solo con «instalar»: nombre del primer administrador")
    ap.add_argument("orden", help="comprobar | instalar | acciones | ayuda | chat | <nombre de acción>")
    ap.add_argument("parametros", nargs="*", help="nombre=valor")
    args = ap.parse_args(argv)

    if args.orden == "comprobar":
        from core.diagnostico import comprobar_equipo, informe

        lineas, codigo = informe(comprobar_equipo())
        print("\n".join(lineas))
        return codigo
    conn = conectar(args.bd)
    try:
        if args.orden == "instalar":
            u = instalar(conn, args.admin or "")
            print(f"Instalación lista. Administrador: {u.nombre}. Base de datos: {args.bd}")
            return 0
        if not args.usuario:
            raise ErrorAccion("Indica el usuario con --usuario NOMBRE (o la variable SOFT_CONTA_USUARIO)")
        servicio = Servicio(conn)
        usuario = servicio.usuario(args.usuario)

        if args.orden == "chat":
            from ai.chat.asistente import Asistente

            asistente = Asistente(servicio, usuario)
            print(asistente.presentacion())
            print("(Escribe «salir» para terminar.)")
            while True:
                try:
                    texto = input("\nTú: ")
                except EOFError:
                    break
                if texto.strip().lower() in ("salir", "adios", "adiós", "exit"):
                    break
                r = asistente.responder(texto)
                print(f"\nAsistente: {r.texto}")
                if r.tabla is not None and r.tabla.filas:
                    print()
                    imprimir_tabla(r.tabla)
            return 0
        if args.orden == "acciones":
            menu = None
            for a in servicio.catalogo.visibles(usuario):
                if a.menu != menu:
                    menu = a.menu
                    print(f"\n{menu}")
                marca = "*" if a.tipo == "modificacion" else " "
                print(f"  {marca} {a.nombre:28} {a.titulo}")
            print("\n* = cambia datos (pide confirmación y se puede deshacer)")
            return 0
        if args.orden == "ayuda":
            if not args.parametros:
                raise ErrorAccion("Uso: ayuda <nombre de acción>")
            a = servicio.catalogo.obtener(args.parametros[0])
            print(f"{a.titulo} ({a.nombre}) — {a.descripcion}\n")
            for p in a.parametros:
                extra = f" [{'/'.join(p.opciones)}]" if p.opciones else ""
                oblig = "obligatorio" if p.obligatorio else "opcional"
                print(f"  {p.nombre:20} {p.tipo:9} {oblig:11} {p.descripcion}{extra}")
            return 0

        accion = servicio.catalogo.obtener(args.orden)
        parametros = _parametros(args.parametros)
        if accion.tipo == "consulta":
            imprimir(servicio.consultar(usuario, accion.nombre, parametros))
            return 0
        propuesta = servicio.proponer(usuario, accion.nombre, parametros)
        print(f"{propuesta.titulo}. Se va a hacer lo siguiente:\n")
        for linea in propuesta.resumen:
            print(f"  {linea}")
        respuesta = input("\n¿Confirmas? Escribe «s» para confirmar: ").strip().lower()
        if respuesta not in ("s", "si", "sí"):
            servicio.descartar(propuesta.token)
            print("Cancelado. No se ha cambiado nada.")
            return 1
        r = servicio.confirmar(usuario, propuesta.token)
        print(f"Hecho. Operación nº {r.operacion_id} (se puede deshacer con: deshacer_operacion operacion={r.operacion_id})")
        return 0
    except ErrorUsuario as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
