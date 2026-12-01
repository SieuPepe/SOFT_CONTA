"""Casos de regresión permanentes."""

import pytest

from core.actions import AccionDenegada


def test_R001_confirmacion_ajena_no_consume_la_propuesta(servicio, admin, empresa):
    """2026-11-30, pruebas unitarias de Fase 0.

    Si otro usuario intentaba confirmar una propuesta, se rechazaba pero la
    propuesta se perdía y su autor ya no podía confirmarla.
    """
    servicio.ejecutar_confirmado(admin, "crear_usuario", {"nombre": "aux", "rol": "administrativo"})
    aux = servicio.usuario("aux")
    p = servicio.proponer(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    with pytest.raises(AccionDenegada):
        servicio.confirmar(aux, p.token)
    servicio.confirmar(admin, p.token)


def test_R002_deshacer_algo_usado_despues_da_mensaje_claro(servicio, admin, empresa):
    """2026-11-30, pruebas unitarias de Fase 0.

    Deshacer la creación de una subcuenta ya usada en un asiento posterior
    fallaba con un error técnico de clave ajena al confirmar, en lugar de
    explicarlo al proponer.
    """
    from core.errores import ErrorUsuario

    r = servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "4300002", "nombre": "B"})
    servicio.ejecutar_confirmado(admin, "registrar_asiento", {
        "empresa": empresa, "fecha": "2026-05-05", "concepto": "x",
        "lineas": [{"subcuenta": "4300002", "debe": "5"}, {"subcuenta": "7000001", "haber": "5"}]})
    with pytest.raises(ErrorUsuario, match="Deshaz antes"):
        servicio.proponer(admin, "deshacer_operacion", {"operacion": r.operacion_id})


def test_R003_deshacer_operacion_que_crea_y_enlaza(servicio, admin, empresa):
    """2026-11-30, pruebas de Fase 1 (facturas).

    Deshacer una contabilización (crea un asiento y lo enlaza a la factura con
    un UPDATE en la misma operación) se rechazaba como si otra operación usara
    el asiento.
    """
    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "6000001", "nombre": "Compras"})
    servicio.ejecutar_confirmado(admin, "registrar_factura", {
        "empresa": empresa, "tipo": "recibida", "nif": "A58818501", "nombre": "Prov SA", "numero": "1",
        "fecha": "2026-03-10", "total": "121", "contrapartida": "6000001",
        "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    op = servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    servicio.ejecutar_confirmado(admin, "deshacer_operacion", {"operacion": op.operacion_id})


def test_R004_no_conciliar_por_descarte(tmp_path, conn, servicio, admin, empresa):
    """2026-11-30, batería de agentes (semilla 9, empresa 900060).

    Dos facturas del mismo importe; una se excluía porque otro movimiento podía
    pagarla, y la restante se tomaba como «única» aunque el movimiento citaba
    la otra. Resultado: pago conciliado con la factura equivocada.
    """
    from datetime import date

    from core.banking import norma43

    for codigo in ("6000001",):
        servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": codigo, "nombre": "Compras"})
    for numero, fecha in (("F-1", "2026-01-10"), ("F-2", "2026-06-01")):
        servicio.ejecutar_confirmado(admin, "registrar_factura", {
            "empresa": empresa, "tipo": "recibida", "nif": "A58818501", "nombre": "Prov SA", "numero": numero,
            "fecha": fecha, "total": "121", "contrapartida": "6000001",
            "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    servicio.ejecutar_confirmado(admin, "contabilizar_facturas", {"empresa": empresa})
    cuenta = servicio.ejecutar_confirmado(admin, "alta_cuenta_bancaria", {
        "empresa": empresa, "iban": "ES9121000418450200051332", "nombre": "Banco"}).valor
    c = norma43.CuentaN43("2100", "0418", "0200051332", date(2026, 1, 1), date(2026, 12, 31), 0, 0, "978", "X")
    c.movimientos = [
        norma43.MovimientoN43(date(2026, 2, 1), date(2026, 2, 1), "99", "000", -12100, "", "", "", ["TRANSFERENCIA"]),
        norma43.MovimientoN43(date(2026, 6, 5), date(2026, 6, 5), "99", "000", -12100, "", "", "", ["FRA F-1"]),
    ]
    ruta = tmp_path / "n43.txt"
    ruta.write_text(norma43.escribir(c), "latin-1")
    servicio.ejecutar_confirmado(admin, "importar_extracto", {"empresa": empresa, "cuenta": cuenta, "fichero": str(ruta)})
    try:
        servicio.ejecutar_confirmado(admin, "conciliar_banco", {"empresa": empresa})
    except Exception:
        pass
    asignado = conn.execute(
        "SELECT f.numero FROM movimientos_bancarios m JOIN facturas f ON f.id = m.factura_id WHERE m.fecha_operacion = '2026-06-05'"
    ).fetchone()
    assert asignado is None or asignado[0] == "F-1"


def test_R005_chat_no_pierde_el_filtro_de_proveedor(servicio, admin, empresa):
    """2026-11-30, batería de agentes (usuario simulado del chat).

    «facturas del proveedor Proveedor 4 SL»: el número cortaba el nombre, el
    filtro se perdía sin avisar y el chat enseñaba TODAS las facturas.
    """
    from datetime import date

    from ai.chat.asistente import Asistente

    servicio.ejecutar_confirmado(admin, "crear_subcuenta", {"empresa": empresa, "codigo": "6000001", "nombre": "C"})
    for nif, nombre in (("A58818501", "Proveedor 4 SL"), ("B95758389", "Talleres 2000 SA")):
        servicio.ejecutar_confirmado(admin, "registrar_factura", {
            "empresa": empresa, "tipo": "recibida", "nif": nif, "nombre": nombre, "numero": "1", "fecha": "2026-03-01",
            "total": "121", "contrapartida": "6000001",
            "lineas_iva": [{"clave": "sujeta", "base": "100", "tipo_iva": "21", "cuota": "21"}]})
    chat = Asistente(servicio, admin, hoy=date(2026, 10, 1))
    for frase, nif in (("facturas del proveedor Proveedor 4 SL", "A58818501"),
                       ("enséñame las facturas de Talleres 2000", "B95758389")):
        r = chat.responder(frase)
        assert r.parametros.get("tercero") == nif and len(r.tabla.filas) == 1, frase


def test_R006_modelo_sin_ningun_plazo_publicado_aparece_en_el_calendario(servicio, admin, empresa):
    """2026-12-01, revisión manual tras cargar el calendario oficial de Gipuzkoa.

    Los modelos sin NINGÚN plazo publicado todavía (390, 190, 180 y 200 de 2026,
    que vencen en 2027) desaparecían del calendario y de los avisos.
    """
    servicio.ejecutar_confirmado(admin, "guardar_perfil_fiscal", {
        "empresa": empresa, "ejercicio": 2026, "forma_juridica": "SL", "regimen_iva": "general",
        "tiene_empleados": "sí", "paga_profesionales": "no", "tiene_alquileres": "no", "sii": "no"})
    paquete = servicio.motor.paquete("gipuzkoa", 2026)
    if not any(p["modelo"] == "390" for p in paquete.sin_plazo):
        return  # ya publicado y cargado: el caso ya no se puede reproducir con el paquete real
    t = servicio.consultar(admin, "calendario_fiscal", {"empresa": empresa, "ejercicio": 2026, "hoy": "2027-01-05"})
    assert ("390", "anual", "sin plazo publicado") in {(f["modelo"], f["periodo"], f["estado"]) for f in t.filas}
    avisos = servicio.consultar(admin, "avisos", {"empresa": empresa, "hoy": "2027-01-05"})
    assert any(f["modelo"] == "390" for f in avisos.filas)


def test_R007_calendario_oficial_cortado_en_200_eventos():
    """2026-12-01, carga del calendario oficial de Gipuzkoa.

    La web devuelve como máximo 200 eventos por búsqueda: pidiendo el año entero
    se perdían los plazos de diciembre. Se descarga mes a mes y se avisa si un
    fichero llega al tope.
    """
    from admin import calendario

    assert all((h.year * 12 + h.month) - (d.year * 12 + d.month) == 1 for d, h in calendario.rango_descarga(2026))
    assert calendario.TOPE_EVENTOS == 200


def test_R008_ticketbai_arrendamiento_clave_11_no_es_regimen_especial():
    """2026-12-01, batería de agentes (importación TicketBAI).

    Las facturas de alquiler de local con clave 11/12/13 (arrendamientos, Anexo I L9) se
    mandaban a revisión como si fueran un régimen especial.
    """
    from core.invoices import ticketbai

    for clave in ("11", "12", "13"):
        x = f"""<T:TicketBai xmlns:T="urn:ticketbai:emision"><Cabecera><IDVersionTBAI>1.2</IDVersionTBAI></Cabecera>
<Sujetos><Emisor><NIF>A58818501</NIF><ApellidosNombreRazonSocial>Arrendador SA</ApellidosNombreRazonSocial></Emisor>
<Destinatarios><IDDestinatario><NIF>B12345674</NIF><ApellidosNombreRazonSocial>Pruebas SL</ApellidosNombreRazonSocial>
</IDDestinatario></Destinatarios></Sujetos><Factura><CabeceraFactura><NumFactura>1</NumFactura>
<FechaExpedicionFactura>01-03-2026</FechaExpedicionFactura><HoraExpedicionFactura>10:00:00</HoraExpedicionFactura>
</CabeceraFactura><DatosFactura><DescripcionFactura>Alquiler</DescripcionFactura><ImporteTotalFactura>102.00</ImporteTotalFactura>
<RetencionSoportada>19.00</RetencionSoportada><Claves><IDClave><ClaveRegimenIvaOpTrascendencia>{clave}</ClaveRegimenIvaOpTrascendencia>
</IDClave></Claves></DatosFactura><TipoDesglose><DesgloseFactura><Sujeta><NoExenta><DetalleNoExenta><TipoNoExenta>S1</TipoNoExenta>
<DesgloseIVA><DetalleIVA><BaseImponible>100.00</BaseImponible><TipoImpositivo>21.00</TipoImpositivo><CuotaImpuesto>21.00</CuotaImpuesto>
</DetalleIVA></DesgloseIVA></DetalleNoExenta></NoExenta></Sujeta></DesgloseFactura></TipoDesglose></Factura></T:TicketBai>""".encode()
        assert ticketbai.leer(x, "B12345674").motivos == []


def test_R009_ocr_en_windows_numero_con_n_comillas_y_finales_crlf():
    """En Windows, Tesseract leyó «Factura nº:» como «Factura n”:» y devolvió \\r\\n: no encontraba el número."""
    from core.invoices import lector_pdf

    texto = ("TALLERES GÓMEZ, S.L. CIF: B-95758389\r\nCliente: Pruebas SL NIF B12345674\r\n"
             "Factura n”: A-2026/0153\r\n\r\nFecha: 15/03/2026\r\n")
    assert lector_pdf._numero(texto) == "A-2026/0153"
    for marca in ('n"', "n°", "nª", "n'", "nº", "no"):
        assert lector_pdf._numero(f"Factura {marca}: FV-77\n") == "FV-77"


def _factura_ticketbai_con_formularios(emisor="B12345674", cliente="B95758389"):
    from tests.pdf_util import pdf_con_formularios

    etiquetas = [(300, 800, "Zenbakia / Numero"), (400, 800, ":"), (300, 788, "Jaulkipena / Emision"), (400, 788, ":"),
                 (320, 750, "BEZEROA / CLIENTE"), (60, 600, "Oinarria / Base"), (200, 600, "BEZ %"),
                 (300, 600, "BEZa / IVA"), (450, 600, "Guztira / Total"), (300, 540, "Zenbateko osoa / Importe total:")]
    valores = [(405, 798, "TB-2026-F 6"), (405, 786, "02/07/2026"), (30, 760, emisor), (90, 760, "EMISORA PRUEBAS SL"),
               (320, 738, cliente), (320, 726, "CLIENTA PRUEBAS SA"), (60, 585, "18.000,00 EUR"), (200, 585, "21%"),
               (300, 585, "3.780,00"), (450, 585, "21.780,00 EUR"), (470, 538, "21.780,00 EUR"),
               (60, 500, f"TBAI-{emisor}-020726-GYn2ekZ4rYFvw-120")]
    return pdf_con_formularios(etiquetas, valores)


def test_R010_pdf_ticketbai_con_datos_en_formularios_internos():
    """Los PDF de FakturaBAI ponen cada dato en un formulario interno: el lector solo veía las etiquetas."""
    from core.invoices import lector_pdf

    texto = lector_pdf.extraer_texto(_factura_ticketbai_con_formularios())
    assert "TB-2026-F 6" in texto and "21.780,00" in texto
    # recibida (la empresa es la clienta)
    d = lector_pdf.interpretar(texto, "B95758389", {400, 1000, 2100}, {}, {}).datos
    assert (d.tipo, d.nif, d.numero, d.total) == ("recibida", "B12345674", "TB-2026-F 6", 2178000)
    assert [(l.base, l.tipo_iva, l.cuota) for l in d.lineas] == [(1800000, 2100, 378000)]
    assert d.nombre == "Emisora Pruebas Sl"


def test_R011_pdf_ticketbai_de_la_propia_empresa_es_emitida():
    """El PDF que genera el programa TicketBAI de la empresa lleva su código TicketBAI: es una factura emitida."""
    from core.invoices import lector_pdf

    texto = lector_pdf.extraer_texto(_factura_ticketbai_con_formularios())
    l = lector_pdf.interpretar(texto, "B12345674", {400, 1000, 2100}, {}, {})
    d = l.datos
    assert (d.tipo, d.nif, d.nombre, d.numero, d.fecha_expedicion.isoformat(), d.total) == \
        ("emitida", "B95758389", "Clienta Pruebas Sa", "TB-2026-F 6", "2026-07-02", 2178000)
    assert any("cliente" in m for m in l.motivos)
    # la numeración habitual de las emitidas se comprueba con el NIF de la empresa
    l = lector_pdf.interpretar(texto, "B12345674", {400, 1000, 2100}, {}, {"B12345674": {"AA-9999"}})
    assert any("forma habitual de las facturas emitidas" in m for m in l.motivos)


def test_R011_zip_de_pdf_en_importar_electronicas_indica_leer_facturas(tmp_path):
    import zipfile

    from core.invoices import ErrorFactura, electronicas

    ruta = tmp_path / "emitidas.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("f1.pdf", _factura_ticketbai_con_formularios())
    with pytest.raises(ErrorFactura, match="leer_facturas"):
        electronicas.leer_fichero(str(ruta), "B12345674")


def test_R012_nombre_del_proveedor_sin_registro_mercantil_ni_contacto():
    """Con facturas reales el nombre salía como «Ikea Ibérica Sa Registro Mercantil…» o «E-Mail: …»."""
    from core.invoices.lector_pdf import _limpiar_nombre

    assert _limpiar_nombre("IKEA IBÉRICA SA Registro Mercantil de Madrid Tomo 6.867") == "Ikea Ibérica Sa"
    assert _limpiar_nombre("E-Mail: x@y.com Teléfono: +34 600 000 000") == ""
    assert _limpiar_nombre("TALLERES GÓMEZ, S.L.   CIF: B-95758389") == "Talleres Gómez, S.L."
