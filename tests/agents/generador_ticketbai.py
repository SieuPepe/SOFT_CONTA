"""Agente: escribe facturas sintéticas como ficheros TicketBAI (Anexo I / XSD 1.2) y comprueba
que el programa, al importarlos, obtiene exactamente las mismas líneas de IVA (SPEC §13).

Independiente del código de producción: genera el XML con su propio criterio.
"""

from __future__ import annotations

import io
import random
import zipfile
from datetime import date

from core.actions import Servicio, instalar
from core.db import conectar
from core.errores import ErrorUsuario
from tests.agents import generador_facturas
from tests.agents.generador_empresas import cif_aleatorio


def _imp(c: int) -> str:
    return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"


def _detalle_iva(base, tipo=None, cuota=None):
    x = f"<DetalleIVA><BaseImponible>{_imp(base)}</BaseImponible>"
    if tipo is not None:
        x += f"<TipoImpositivo>{tipo}.00</TipoImpositivo><CuotaImpuesto>{_imp(cuota)}</CuotaImpuesto>"
    return x + "</DetalleIVA>"


def xml_factura(f, nif_empresa: str) -> bytes | None:
    p = f.parametros
    emitida = f.tipo == "emitida"
    pais = p.get("pais", "ES")
    if not emitida and pais != "ES":
        return None  # un proveedor extranjero no expide facturas TicketBAI
    if emitida:
        emisor = (nif_empresa, "Empresa del agente")
        if pais == "ES":
            dest = f"<NIF>{p['nif']}</NIF>"
        else:
            dest = f"<IDOtro><CodigoPais>{pais}</CodigoPais><IDType>02</IDType><ID>{p['nif']}</ID></IDOtro>"
        destinatario = f"{dest}<ApellidosNombreRazonSocial>{p['nombre']}</ApellidosNombreRazonSocial>"
    else:
        emisor = (p["nif"], p["nombre"])
        destinatario = f"<NIF>{nif_empresa}</NIF><ApellidosNombreRazonSocial>Empresa del agente</ApellidosNombreRazonSocial>"
    bienes, servicios = [], []
    for clave, tipo, base, cuota, deducible in f.lineas:
        destino = servicios if f.naturaleza == "servicios" else bienes
        if clave == "sujeta":
            destino.append(("S1", _detalle_iva(base, tipo, cuota)))
        elif clave == "isp":
            destino.append(("S2", _detalle_iva(base) if emitida else _detalle_iva(base, tipo, cuota)))
        elif clave == "exenta":
            destino.append(("E1", base))
        elif clave == "intracomunitaria":
            destino.append(("E5", base) if f.naturaleza == "bienes" else ("RL", base))
        else:
            destino.append(("OT", base))

    def bloque(elementos):
        exentas = "".join(f"<DetalleExenta><CausaExencion>{c}</CausaExencion><BaseImponible>{_imp(b)}</BaseImponible>"
                          "</DetalleExenta>" for c, b in elementos if c.startswith("E"))
        no_exentas = ""
        for tipo_ne in ("S1", "S2"):
            detalles = "".join(d for c, d in elementos if c == tipo_ne)
            if detalles:
                no_exentas += (f"<DetalleNoExenta><TipoNoExenta>{tipo_ne}</TipoNoExenta><DesgloseIVA>{detalles}"
                               "</DesgloseIVA></DetalleNoExenta>")
        no_sujetas = "".join(f"<DetalleNoSujeta><Causa>{c}</Causa><Importe>{_imp(b)}</Importe></DetalleNoSujeta>"
                             for c, b in elementos if c in ("RL", "OT"))
        sujeta = ""
        if exentas or no_exentas:
            sujeta = "<Sujeta>" + (f"<Exenta>{exentas}</Exenta>" if exentas else "") + \
                (f"<NoExenta>{no_exentas}</NoExenta>" if no_exentas else "") + "</Sujeta>"
        return sujeta + (f"<NoSujeta>{no_sujetas}</NoSujeta>" if no_sujetas else "")

    if f.naturaleza:  # operaciones con naturaleza conocida: desglose por tipo de operación
        desglose = "<DesgloseTipoOperacion>" + \
            (f"<PrestacionServicios>{bloque(servicios)}</PrestacionServicios>" if servicios else "") + \
            (f"<Entrega>{bloque(bienes)}</Entrega>" if bienes else "") + "</DesgloseTipoOperacion>"
    else:
        desglose = f"<DesgloseFactura>{bloque(bienes)}</DesgloseFactura>"
    fecha = date.fromisoformat(p["fecha"])
    rect = "<FacturaRectificativa><Codigo>R1</Codigo><Tipo>I</Tipo></FacturaRectificativa>" if f.rectificativa else ""
    retencion = ""
    if f.retenciones:
        retencion = f"<RetencionSoportada>{_imp(sum(r[2] for r in f.retenciones))}</RetencionSoportada>"
    clave_regimen = "11" if any(r[0] == "arrendamiento" for r in f.retenciones) else "01"
    total = generador_facturas.centimos(p["total"])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<T:TicketBai xmlns:T="urn:ticketbai:emision"><Cabecera><IDVersionTBAI>1.2</IDVersionTBAI></Cabecera>
<Sujetos><Emisor><NIF>{emisor[0]}</NIF><ApellidosNombreRazonSocial>{emisor[1]}</ApellidosNombreRazonSocial></Emisor>
<Destinatarios><IDDestinatario>{destinatario}</IDDestinatario></Destinatarios></Sujetos>
<Factura><CabeceraFactura>{"<SerieFactura>" + p["serie"] + "</SerieFactura>" if p.get("serie") else ""}
<NumFactura>{p["numero"]}</NumFactura><FechaExpedicionFactura>{fecha.strftime("%d-%m-%Y")}</FechaExpedicionFactura>
<HoraExpedicionFactura>12:00:00</HoraExpedicionFactura>{rect}</CabeceraFactura>
<DatosFactura><DescripcionFactura>Agente</DescripcionFactura><ImporteTotalFactura>{_imp(total)}</ImporteTotalFactura>{retencion}
<Claves><IDClave><ClaveRegimenIvaOpTrascendencia>{clave_regimen}</ClaveRegimenIvaOpTrascendencia></IDClave></Claves>
</DatosFactura><TipoDesglose>{desglose}</TipoDesglose></Factura></T:TicketBai>""".encode()


def verificar(semilla: int, areas) -> None:
    rnd = random.Random(semilla)
    conn = conectar(":memory:")
    s = Servicio(conn)
    u = instalar(conn, "agente")
    nif_empresa = cif_aleatorio(random.Random(semilla * 3 + 1))
    e = s.ejecutar_confirmado(u, "alta_empresa", {"nif": nif_empresa, "razon_social": f"TBAI {semilla}",
                                                  "domicilio_social": "x", "territorio": "gipuzkoa"}).valor
    s.ejecutar_confirmado(u, "abrir_ejercicio", {"empresa": e, "ejercicio": 2026})
    for codigo in ("6000001", "7000001"):
        s.ejecutar_confirmado(u, "crear_subcuenta", {"empresa": e, "codigo": codigo, "nombre": "x"})
    facturas = [f for f in generador_facturas.generar(semilla, rnd.randint(30, 80))
                if f.esperado == "contabilizar" and f.parametros["nif"] != nif_empresa]
    area = areas["importacion_ticketbai"]
    for tipo, contrapartida in (("emitida", "7000001"), ("recibida", "6000001")):
        lote = [(f, xml_factura(f, nif_empresa)) for f in facturas if f.tipo == tipo]
        lote = [(f, x) for f, x in lote if x is not None]
        if not lote:
            continue
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            for k, (f, x) in enumerate(lote):
                z.writestr(f"{tipo}_{k}.xml", x)
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / f"{tipo}.zip"
            ruta.write_bytes(buffer.getvalue())
            try:
                s.ejecutar_confirmado(u, "importar_facturas_electronicas", {"empresa": e, "fichero": str(ruta),
                                                                "contrapartida": contrapartida})
            except ErrorUsuario as exc:
                for f, _ in lote:
                    area.caso(False, f"[{semilla}] {tipo} {f.parametros['numero']}: la importación falló ({exc})")
                continue
        for f, _ in lote:
            p = f.parametros
            fila = conn.execute(
                """SELECT f.id, f.estado, f.total, f.rectificativa FROM facturas f JOIN terceros t ON t.id = f.tercero_id
                   WHERE f.tipo = ? AND f.serie = ? AND f.numero = ? AND t.nif = ?""",
                (tipo, p.get("serie", ""), p["numero"], p["nif"].upper())).fetchone()
            if fila is None:
                area.caso(False, f"[{semilla}] {tipo} {p['numero']} ({f.variante}): no se importó")
                continue
            obtenidas = sorted((l["clave"], l["base"], l["tipo_iva"], l["cuota"], l["naturaleza"]) for l in conn.execute(
                "SELECT clave, base, tipo_iva, cuota, naturaleza FROM lineas_iva WHERE factura_id = ?", (fila["id"],)))
            esperadas = sorted(
                (c, b, (0 if (tipo == "emitida" and c in ("isp", "intracomunitaria", "exenta", "no_sujeta")) else t * 100),
                 (0 if (tipo == "emitida" and c in ("isp", "intracomunitaria", "exenta", "no_sujeta")) else q),
                 f.naturaleza) for c, t, b, q, d in f.lineas)
            ok = (fila["estado"] == "lista" and fila["total"] == generador_facturas.centimos(p["total"])
                  and bool(fila["rectificativa"]) == f.rectificativa and obtenidas == esperadas)
            area.caso(ok, f"[{semilla}] {tipo} {p['numero']} ({f.variante}): estado {fila['estado']}, "
                          f"líneas {obtenidas} (esperadas {esperadas})")
    conn.close()
