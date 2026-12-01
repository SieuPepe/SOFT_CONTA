"""Lector propio de facturas en PDF (M1), local y determinista: sin servicios externos ni IA.

1. Extrae el texto del PDF (pypdf, respetando la disposición de la página).
2. Busca NIF (con dígito de control válido), número, fecha y, si está impreso, el código
   TicketBAI que acompaña al QR (NIF del emisor y fecha) para contrastarlos.
3. Importes: no se fía de una etiqueta «Total» aislada. Busca la combinación de bases y
   cuotas que cuadra con los tipos de IVA del paquete normativo (cuota = base × tipo) y con
   el total (bases + cuotas − retención = total). Si no hay UNA combinación que cuadre,
   la factura va a revisión.
4. Prudencia (SPEC §13: ningún error llega a contabilidad sin marcarse): la primera factura
   leída de un proveedor nuevo siempre va a revisión; en proveedores conocidos, el número
   debe tener la forma habitual de sus facturas anteriores.

Fotos y PDF escaneados: OCR local con Tesseract (core/invoices/ocr.py); lo leído por OCR va
siempre a revisión. Pendiente: facturas con operaciones exentas o no sujetas (se leen solo
las de IVA con tipo).
"""

from __future__ import annotations

import io
import itertools
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from core import nif as nif_mod
from core.invoices import DatosFactura, ErrorFactura, LineaIVA, Retencion, cuota_teorica

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_IMPORTE = re.compile(r"(?<![\d.,])(-?\d{1,3}(?:\.\d{3})+,\d{2}|-?\d+,\d{2})(?![\d,])(?!\s*%)")
_PORCENTAJE = re.compile(r"(?<![\d,])(\d{1,2}(?:,\d{1,2})?)\s*%")
_NIF = re.compile(r"(?<![A-Z0-9])(?:ES[\s-]?)?([A-HJNP-SUVW][\s.-]?\d{2}[\s.]?\d{3}[\s.]?\d{2}[\s.-]?[0-9A-J]"
                  r"|\d{2}[\s.]?\d{3}[\s.]?\d{3}[\s.-]?[A-Z]|[XYZ][\s.-]?\d{7}[\s.-]?[A-Z])(?![A-Z0-9])")
_TBAI = re.compile(r"TBAI-([0-9A-Z]{9})-(\d{6})-")
_FECHA = (r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)|(\d{1,2}) de ([a-záéíóú]+) de (\d{4})"
          r"|(?<!\d)(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})(?!\d)")
# «nº» tal como lo devuelve el OCR a veces: n°, nª, n”, n", n'… (R009)
_NO = r"n[ºo°ª”“\"'*]"
_NUMERO = [
    _NO + r"\.?\s*(?:de\s+)?factura\s*[:#]?\s*(?P<v>\S+(?: \S+)?)",
    r"n[uú]mero\s+(?:de\s+)?factura\s*[:#]?\s*(?P<v>\S+(?: \S+)?)",
    r"factura\s+(?:" + _NO + r"\.?|n[uú]m(?:ero)?\.?|n\.)\s*[:#]?\s*(?P<v>\S+(?: \S+)?)",
    r"invoice\s+(?:no\.?|number|#)\s*[:#]?\s*(?P<v>\S+(?: \S+)?)",
    r"faktura\s+(?:zk\.?|zenbakia)\s*[:#]?\s*(?P<v>\S+(?: \S+)?)",   # euskera
    r"factura\s*[:#]\s*(?P<v>\S+(?: \S+)?)",
]
# Etiquetas en castellano, euskera e inglés
_ETIQUETA_FECHA = r"fecha|data\b|date\b"
_ETIQUETA_TOTAL = r"total|guztira|guztizkoa"
_ETIQUETA_RETENCION = r"retenc|irpf|atxikipen|pfez|withholding"


class ErrorLectura(ErrorFactura):
    pass


@dataclass
class Lectura:
    datos: DatosFactura
    motivos: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- Texto
def extraer_texto(contenido: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependencia del instalador
        raise ErrorLectura("Falta la biblioteca pypdf para leer PDF") from exc
    if not contenido.startswith(b"%PDF"):
        raise ErrorLectura("No es un PDF ni una imagen (JPG, PNG o TIFF)")
    try:
        lector = PdfReader(io.BytesIO(contenido))
        if lector.is_encrypted:
            raise ErrorLectura("El PDF está protegido con contraseña")
        texto = "\n".join(p.extract_text(extraction_mode="layout") or "" for p in lector.pages[:10])
    except ErrorLectura:
        raise
    except Exception as exc:  # noqa: BLE001 - PDF dañado o no estándar
        raise ErrorLectura(f"No se puede leer el PDF ({exc.__class__.__name__})") from exc
    if len(re.sub(r"\s", "", texto)) < 20:
        raise ErrorLectura("El PDF no tiene texto (escaneado)")
    return texto


def extraer(contenido: bytes) -> tuple[str, bool]:
    """Texto de un PDF, de un PDF escaneado o de una foto. Devuelve (texto, leído_por_OCR)."""
    from core.invoices import ocr

    if ocr.es_imagen(contenido):
        return ocr.reconocer(contenido), True
    try:
        return extraer_texto(contenido), False
    except ErrorLectura as exc:
        if "escaneado" not in str(exc):
            raise
    imagenes = ocr.imagenes_de_pdf(contenido)
    if not imagenes:
        raise ErrorLectura("El PDF no tiene texto ni imágenes que leer")
    return "\n".join(ocr.reconocer(i) for i in imagenes), True


def _plano(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def _centimos(t: str) -> int:
    signo = -1 if t.startswith("-") else 1
    entero, dec = t.lstrip("-").replace(".", "").split(",")
    return signo * (int(entero) * 100 + int(dec))


def _fecha(m) -> date | None:
    try:
        if m.group(1):
            anio = int(m.group(3))
            anio += 2000 if anio < 100 else 0
            return date(anio, int(m.group(2)), int(m.group(1)))
        if m.group(7):  # AAAA/MM/DD (habitual en facturas en euskera)
            return date(int(m.group(7)), int(m.group(8)), int(m.group(9)))
        mes = MESES.get(_plano(m.group(5)))
        return date(int(m.group(6)), mes, int(m.group(4))) if mes else None
    except ValueError:
        return None


# ---------------------------------------------------------------- Campos
def _nifs(texto: str) -> list[str]:
    vistos = []
    for m in _NIF.finditer(texto.upper()):
        n = nif_mod.normalizar(m.group(1))
        if nif_mod.validar(n) and n not in vistos:
            vistos.append(n)
    return vistos


def _numero(texto: str) -> str | None:
    plano = _plano(texto)
    for patron in _NUMERO:
        for m in re.finditer(patron, plano):
            inicio, fin = m.span("v")
            valor = texto[inicio:fin].strip(".,;:").upper()  # el plano conserva las posiciones (mismo nº de letras)
            partes = valor.split(" ")
            # «FV 306»: dos piezas solo si la primera son letras y la segunda lleva cifras
            if len(partes) == 2 and not (partes[0].isalpha() and re.search(r"\d", partes[1])):
                valor = partes[0]
            if (re.search(r"\d", valor) and len(valor) <= 20 and not re.fullmatch(_FECHA, valor.lower())
                    and not re.fullmatch(r"-?[\d.]*\d,\d{2}", valor)):   # ni fecha ni importe
                return valor
    return None


def _fecha_factura(texto: str) -> tuple[date | None, list[date]]:
    plano = _plano(texto)
    todas = []
    etiquetada = None
    for linea in plano.splitlines():
        for m in re.finditer(_FECHA, linea):
            f = _fecha(m)
            if f is None:
                continue
            todas.append(f)
            antes = linea[:m.start()]
            if etiquetada is None and re.search(_ETIQUETA_FECHA, antes) and \
                    not re.search(r"venc|pago|entrega|pedido|albaran|muga|due|order|delivery", antes):
                etiquetada = f
    return etiquetada, todas


def _totales(texto: str) -> list[int]:
    """Importes de líneas con «total», de más a menos explícitas."""
    prioridad = []
    for linea in _plano(texto).splitlines():
        if not re.search(_ETIQUETA_TOTAL, linea) or \
                re.search(r"subtotal|total\s+(base|iva|impuestos|cuota|bruto|vat)|bez\s+guztira", linea):
            continue
        importes = [_centimos(x) for x in _IMPORTE.findall(linea)]
        if not importes:
            continue
        nivel = 0 if re.search(r"total\s+(factura|a pagar|importe|amount|due)|importe total|guztira ordaintzeko", linea) else 1
        prioridad.append((nivel, importes[-1]))
    return [v for _, v in sorted(prioridad, key=lambda x: x[0])]


@dataclass(frozen=True)
class _Desglose:
    lineas: tuple[tuple[int, int, int], ...]   # (base, tipo, cuota)
    retencion: tuple[int, int] | None            # (tipo, cuota)
    total: int


def _desgloses(texto: str, tipos_iva: set[int]) -> list[_Desglose]:
    # Valores absolutos: las retenciones suelen imprimirse en negativo («-75,00»)
    importes = sorted({abs(_centimos(x)) for x in _IMPORTE.findall(texto)} - {0})
    porcentajes = {round(float(p.replace(",", ".")) * 100) for p in _PORCENTAJE.findall(texto)}
    plano = _plano(texto)
    tipos = sorted(t for t in tipos_iva if t in porcentajes)
    tipos_ret = sorted(p for p in porcentajes if p not in tipos_iva) if re.search(_ETIQUETA_RETENCION, plano) else []
    pares = {t: [(b, c) for b in importes for c in importes if b > 0 and c > 0 and b != c
                 and abs(c - cuota_teorica(b, t)) <= 1][:30] for t in tipos}
    totales = _totales(texto)
    soluciones = []
    for n in range(1, min(3, len(tipos)) + 1):
        for combinacion in itertools.combinations(tipos, n):
            for eleccion in itertools.product(*(pares[t] for t in combinacion)):
                lineas = tuple((b, t, c) for t, (b, c) in zip(combinacion, eleccion))
                bruto = sum(b + c for b, _, c in lineas)
                base = sum(b for b, _, _ in lineas)
                opciones = [None] + [(r, cuota_teorica(base, r)) for r in tipos_ret
                                     if cuota_teorica(base, r) in importes]
                for ret in opciones:
                    total = bruto - (ret[1] if ret else 0)
                    if total in totales:
                        soluciones.append(_Desglose(lineas, ret, total))
    # Primero la que usa el total más explícito y menos líneas
    return sorted(set(soluciones), key=lambda s: (totales.index(s.total), len(s.lineas), s.retencion is not None))


def interpretar(texto: str, nif_empresa: str, tipos_iva: set[int], terceros: dict[str, dict],
                formas_numero: dict[str, set[str]], por_ocr: bool = False) -> Lectura:
    """Interpreta el texto de una factura RECIBIDA. ``terceros``: NIF → {nombre, contrapartida}.
    ``formas_numero``: NIF → formas de los números de sus facturas anteriores (A-9999…)."""
    motivos: list[str] = []
    if por_ocr:  # una cifra mal reconocida puede cuadrar por casualidad: siempre la revisa una persona
        motivos.append("Leída por OCR (foto o escaneo): comprueba los datos")
    empresa = nif_mod.normalizar(nif_empresa)
    nifs = _nifs(texto)
    candidatos = [n for n in nifs if n != empresa]
    tbai = _TBAI.search(texto.upper())
    if tbai and nif_mod.validar(tbai.group(1)) and tbai.group(1) != empresa:
        proveedor = tbai.group(1)
        if candidatos and candidatos[0] != proveedor and proveedor not in candidatos:
            motivos.append(f"El código TicketBAI es de {proveedor} y el texto muestra otro NIF")
    elif len(candidatos) == 1:
        proveedor = candidatos[0]
    elif candidatos:
        conocidos = [n for n in candidatos if n in terceros]
        proveedor = conocidos[0] if len(conocidos) == 1 else candidatos[0]
        if len(conocidos) != 1:
            motivos.append(f"Aparecen varios NIF ({', '.join(candidatos)}): comprobar cuál es el proveedor")
    else:
        raise ErrorLectura("No encuentro el NIF del proveedor (o solo aparece el de la empresa)")
    if empresa not in nifs:
        motivos.append("La factura no menciona el NIF de la empresa: ¿es para esta empresa?")

    numero = _numero(texto)
    if not numero:
        raise ErrorLectura("No encuentro el número de factura")
    fecha, todas = _fecha_factura(texto)
    if fecha is None:
        if len(set(todas)) == 1:
            fecha = todas[0]
        else:
            raise ErrorLectura("No encuentro la fecha de la factura")
    if tbai:
        d = tbai.group(2)
        fecha_tbai = date(2000 + int(d[4:6]), int(d[2:4]), int(d[0:2]))
        if fecha_tbai != fecha:
            motivos.append(f"La fecha del código TicketBAI ({fecha_tbai.isoformat()}) no coincide con la leída")

    soluciones = _desgloses(texto, tipos_iva)
    if not soluciones:
        raise ErrorLectura("No encuentro bases, tipos de IVA y total que cuadren entre sí")
    if len(soluciones) > 1:
        # varias lecturas posibles: se toma la que usa el total más explícito, pero se revisa
        motivos.append("Varias combinaciones de importes cuadran: comprobar bases, IVA y total")
    elegida = soluciones[0]

    conocido = terceros.get(proveedor)
    if conocido is None:
        motivos.append("Primera factura leída de este proveedor: compruébala (después se leerán solas)")
        nombre = _nombre(texto, proveedor)
    else:
        nombre = conocido["nombre"]
        formas = formas_numero.get(proveedor, set())
        if formas and forma(numero) not in formas:
            motivos.append(f"El número {numero} no tiene la forma habitual de las facturas de este proveedor")

    lineas = tuple(LineaIVA("sujeta", b, t, c) for b, t, c in elegida.lineas)
    retenciones = ()
    if elegida.retencion:
        tipo_ret, cuota_ret = elegida.retencion
        clave = (conocido or {}).get("clave_retencion")
        retenciones = (Retencion(clave or "actividades_economicas", sum(b for b, _, _ in elegida.lineas), tipo_ret, cuota_ret),)
        if not clave:  # se aprende de las facturas ya revisadas de este proveedor
            motivos.append("Tiene retención: confirmar si es de actividades económicas o de arrendamiento")
    vencimiento = _vencimiento(texto)
    datos = DatosFactura(tipo="recibida", nif=proveedor, nombre=nombre, pais="ES", numero=numero,
                         fecha_expedicion=fecha, fecha_vencimiento=vencimiento if vencimiento and vencimiento >= fecha else None,
                         total=elegida.total, lineas=lineas, retenciones=retenciones,
                         origen="pdf", contrapartida=conocido.get("contrapartida") if conocido else None)
    return Lectura(datos, motivos)


def _vencimiento(texto: str) -> date | None:
    for linea in _plano(texto).splitlines():
        m0 = re.search(r"venc|muga|due date", linea)
        if m0:
            m = re.search(_FECHA, linea[m0.start():])
            if m:
                return _fecha(m)
    return None


def forma(numero: str) -> str:
    """Forma de un número de factura: letras y separadores tal cual, dígitos como 9."""
    return re.sub(r"\d", "9", numero.upper())


def _nombre(texto: str, nif: str) -> str:
    for linea in texto.splitlines():
        if nif in nif_mod.normalizar(linea.upper()) or nif in re.sub(r"[\s.-]", "", linea.upper()):
            limpio = re.sub(r"(?i)\b(n\.?i\.?f\.?|c\.?i\.?f\.?|nif|cif)\b\s*:?", "", linea)
            limpio = _NIF.sub("", limpio.upper())
            limpio = re.sub(r"\s{2,}", " ", limpio).strip(" :-,")
            if len(re.sub(r"[^A-ZÁÉÍÓÚÑ]", "", limpio)) >= 3:
                return limpio.title()[:120]
    return f"Proveedor {nif}"
