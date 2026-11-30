"""Lector de extractos en formato Norma 43 (AEB/CSB 43, «Información normalizada de cuenta corriente»).

Registros de 80 posiciones:
* 11 — cabecera de cuenta (entidad, oficina, cuenta, fechas, saldo inicial)
* 22 — movimiento; 23 — conceptos complementarios del movimiento
* 33 — final de cuenta (número de apuntes y totales al debe y al haber, saldo final)
* 88 — fin de fichero (número de registros)

Se comprueban los totales del registro 33 y el saldo final: si no cuadran, el
fichero se rechaza entero (P8: nunca se importan datos incoherentes).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from core.errores import ErrorUsuario

CONCEPTOS_COMUNES = {
    "01": "Talones - reintegros", "02": "Abonarés - entregas - ingresos",
    "03": "Domiciliados - recibos - letras - pagos por su cuenta", "04": "Giros - transferencias - traspasos - cheques",
    "05": "Amortizaciones préstamos, créditos", "06": "Remesas efectos", "07": "Suscripciones - dividendos pasivos - canjes",
    "08": "Dividendos - cupones - prima junta - amortizaciones", "09": "Operaciones de bolsa y/o compra/venta valores",
    "10": "Cheques gasolina", "11": "Cajero automático", "12": "Tarjetas de crédito - tarjetas débito",
    "13": "Operaciones extranjero", "14": "Devoluciones e impagados", "15": "Nóminas - seguros sociales",
    "16": "Timbres - corretaje - póliza", "17": "Intereses - comisiones - custodia - gastos e impuestos",
    "98": "Anulaciones - correcciones asiento", "99": "Varios",
}


class ErrorNorma43(ErrorUsuario, ValueError):
    pass


@dataclass
class MovimientoN43:
    fecha_operacion: date
    fecha_valor: date
    concepto_comun: str
    concepto_propio: str
    importe: int            # positivo = haber (abono), negativo = debe (cargo)
    documento: str
    referencia1: str
    referencia2: str
    complementarios: list[str] = field(default_factory=list)

    @property
    def concepto(self) -> str:
        texto = " ".join(c for c in self.complementarios if c)
        if not texto:
            texto = " ".join(x for x in (self.referencia2, self.referencia1) if x)
        comun = CONCEPTOS_COMUNES.get(self.concepto_comun, "")
        return texto or comun or f"Concepto {self.concepto_comun}"


@dataclass
class CuentaN43:
    entidad: str
    oficina: str
    cuenta: str
    fecha_inicial: date
    fecha_final: date
    saldo_inicial: int
    saldo_final: int
    divisa: str
    nombre: str
    movimientos: list[MovimientoN43] = field(default_factory=list)


def _fecha(texto: str, linea: int) -> date:
    try:
        return date(2000 + int(texto[0:2]), int(texto[2:4]), int(texto[4:6]))
    except ValueError as exc:
        raise ErrorNorma43(f"Línea {linea}: fecha no válida {texto!r}") from exc


def _importe(texto: str, linea: int) -> int:
    if not texto.isdigit():
        raise ErrorNorma43(f"Línea {linea}: importe no válido {texto!r}")
    return int(texto)  # 12 enteros + 2 decimales = céntimos


def _signo(clave: str, linea: int) -> int:
    if clave == "1":
        return -1
    if clave == "2":
        return 1
    raise ErrorNorma43(f"Línea {linea}: clave debe/haber no válida {clave!r}")


def leer(texto: str) -> list[CuentaN43]:
    cuentas: list[CuentaN43] = []
    actual: CuentaN43 | None = None
    registros = 0
    fin = False
    for n, bruta in enumerate(texto.splitlines(), start=1):
        if not bruta.strip():
            continue
        if fin:
            raise ErrorNorma43(f"Línea {n}: hay datos después del registro de fin de fichero (88)")
        linea = bruta.rstrip("\r\n").ljust(80)
        tipo = linea[0:2]
        registros += 1
        if tipo == "11":
            if actual is not None:
                raise ErrorNorma43(f"Línea {n}: cuenta nueva sin cerrar la anterior (falta registro 33)")
            actual = CuentaN43(
                entidad=linea[2:6], oficina=linea[6:10], cuenta=linea[10:20],
                fecha_inicial=_fecha(linea[20:26], n), fecha_final=_fecha(linea[26:32], n),
                saldo_inicial=_signo(linea[32], n) * _importe(linea[33:47], n),
                saldo_final=0, divisa=linea[47:50], nombre=linea[51:77].strip(),
            )
        elif tipo == "22":
            if actual is None:
                raise ErrorNorma43(f"Línea {n}: movimiento sin cabecera de cuenta")
            actual.movimientos.append(MovimientoN43(
                fecha_operacion=_fecha(linea[10:16], n), fecha_valor=_fecha(linea[16:22], n),
                concepto_comun=linea[22:24], concepto_propio=linea[24:27],
                importe=_signo(linea[27], n) * _importe(linea[28:42], n),
                documento=linea[42:52].strip(), referencia1=linea[52:64].strip(), referencia2=linea[64:80].strip(),
            ))
        elif tipo == "23":
            if actual is None or not actual.movimientos:
                raise ErrorNorma43(f"Línea {n}: concepto complementario sin movimiento")
            actual.movimientos[-1].complementarios += [linea[4:42].strip(), linea[42:80].strip()]
        elif tipo == "24":
            continue  # equivalencia de divisa: informativo
        elif tipo == "33":
            if actual is None:
                raise ErrorNorma43(f"Línea {n}: final de cuenta sin cabecera")
            n_debe, total_debe = int(linea[20:25]), _importe(linea[25:39], n)
            n_haber, total_haber = int(linea[39:44]), _importe(linea[44:58], n)
            actual.saldo_final = _signo(linea[58], n) * _importe(linea[59:73], n)
            cargos = [m for m in actual.movimientos if m.importe < 0]
            abonos = [m for m in actual.movimientos if m.importe > 0]
            if (len(cargos), -sum(m.importe for m in cargos)) != (n_debe, total_debe) or \
               (len(abonos), sum(m.importe for m in abonos)) != (n_haber, total_haber):
                raise ErrorNorma43(f"Línea {n}: los totales de la cuenta no coinciden con sus movimientos")
            if actual.saldo_inicial + sum(m.importe for m in actual.movimientos) != actual.saldo_final:
                raise ErrorNorma43(f"Línea {n}: el saldo final no cuadra con el inicial y los movimientos")
            cuentas.append(actual)
            actual = None
        elif tipo == "88":
            declarados = int(linea[20:26]) if linea[20:26].strip().isdigit() else None
            # Hay bancos que cuentan el propio registro 88 y otros que no: se aceptan ambos.
            if declarados is not None and declarados not in (registros - 1, registros):
                raise ErrorNorma43(f"Línea {n}: el fichero declara {declarados} registros y tiene {registros - 1}")
            fin = True
        else:
            raise ErrorNorma43(f"Línea {n}: tipo de registro desconocido {tipo!r}")
    if actual is not None:
        raise ErrorNorma43("Falta el registro de final de cuenta (33)")
    if not fin:
        raise ErrorNorma43("Falta el registro de fin de fichero (88): el fichero puede estar incompleto")
    if not cuentas:
        raise ErrorNorma43("El fichero no contiene ninguna cuenta")
    return cuentas


def escribir(cuenta: CuentaN43) -> str:
    """Genera un fichero Norma 43 (lo usan las pruebas y el agente generador)."""
    def imp(c: int) -> str:
        return f"{abs(c):014d}"

    def fec(d: date) -> str:
        return d.strftime("%y%m%d")

    def clave(c: int) -> str:
        return "1" if c < 0 else "2"

    lineas = [("11" + cuenta.entidad + cuenta.oficina + cuenta.cuenta + fec(cuenta.fecha_inicial)
               + fec(cuenta.fecha_final) + clave(cuenta.saldo_inicial) + imp(cuenta.saldo_inicial)
               + cuenta.divisa + "3" + cuenta.nombre[:26].ljust(26) + "   ")]
    for m in cuenta.movimientos:
        lineas.append("22" + "    " + cuenta.oficina + fec(m.fecha_operacion) + fec(m.fecha_valor)
                      + m.concepto_comun + m.concepto_propio + clave(m.importe) + imp(m.importe)
                      + m.documento[:10].rjust(10, "0") + m.referencia1[:12].ljust(12) + m.referencia2[:16].ljust(16))
        for i in range(0, len(m.complementarios), 2):
            par = m.complementarios[i:i + 2] + [""]
            lineas.append("23" + f"{i // 2 + 1:02d}" + par[0][:38].ljust(38) + par[1][:38].ljust(38))
    cargos = [m.importe for m in cuenta.movimientos if m.importe < 0]
    abonos = [m.importe for m in cuenta.movimientos if m.importe > 0]
    saldo = cuenta.saldo_inicial + sum(m.importe for m in cuenta.movimientos)
    lineas.append("33" + cuenta.entidad + cuenta.oficina + cuenta.cuenta + f"{len(cargos):05d}" + imp(sum(cargos))
                  + f"{len(abonos):05d}" + imp(sum(abonos)) + clave(saldo) + imp(saldo) + cuenta.divisa + "    ")
    lineas.append("88" + "9" * 18 + f"{len(lineas):06d}" + " " * 54)
    for l in lineas:
        assert len(l) == 80, (len(l), l)
    return "\n".join(lineas) + "\n"
