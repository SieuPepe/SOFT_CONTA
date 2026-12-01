-- Esquema de la base de datos local (SQLite). Versión 5.
-- Solo se AÑADEN tablas con IF NOT EXISTS: una base de datos antigua se actualiza al abrirla.
-- Importes en céntimos (INTEGER). Fechas en ISO 8601 (TEXT, AAAA-MM-DD).
-- Las tablas de negocio tienen trazabilidad automática (ver core/audit):
-- cualquier cambio fuera de una operación confirmada se rechaza.

CREATE TABLE IF NOT EXISTS meta (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

-- ---------------------------------------------------------------- Trazabilidad
CREATE TABLE IF NOT EXISTS operaciones (
    id INTEGER PRIMARY KEY,
    accion TEXT NOT NULL,
    parametros TEXT NOT NULL,          -- JSON
    resumen TEXT NOT NULL,             -- JSON (lista de líneas mostradas al confirmar)
    usuario_id INTEGER,                -- NULL solo en la operación de instalación
    empresa_id INTEGER,
    momento TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'aplicada' CHECK (estado IN ('aplicada', 'deshecha')),
    deshace_a INTEGER REFERENCES operaciones(id)
);

CREATE TABLE IF NOT EXISTS cambios (
    id INTEGER PRIMARY KEY,
    operacion_id INTEGER NOT NULL REFERENCES operaciones(id),
    tabla TEXT NOT NULL,
    fila_id INTEGER NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('I', 'U', 'D')),
    antes TEXT,                        -- JSON
    despues TEXT                       -- JSON
);
CREATE INDEX IF NOT EXISTS ix_cambios_fila ON cambios(tabla, fila_id);
CREATE INDEX IF NOT EXISTS ix_cambios_operacion ON cambios(operacion_id);

-- Una sola fila: la operación en curso. NULL = no se admiten cambios.
CREATE TABLE IF NOT EXISTS contexto_operacion (
    unico INTEGER PRIMARY KEY CHECK (unico = 1),
    operacion_id INTEGER
);
INSERT OR IGNORE INTO contexto_operacion (unico, operacion_id) VALUES (1, NULL);

-- ---------------------------------------------------------------- Usuarios
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY,
    nombre TEXT NOT NULL UNIQUE,
    rol TEXT NOT NULL CHECK (rol IN ('administrador', 'administrativo', 'asesor_externo')),
    activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0, 1))
);

-- ---------------------------------------------------------------- Empresas
-- NIF, razón social y domicilio social proceden de la licencia (SPEC §11.2)
-- y no son editables: un disparador impide modificarlos.
CREATE TABLE IF NOT EXISTS empresas (
    id INTEGER PRIMARY KEY,
    nif TEXT NOT NULL UNIQUE,
    razon_social TEXT NOT NULL,
    domicilio_social TEXT NOT NULL,
    territorio TEXT NOT NULL,
    origen_datos TEXT NOT NULL          -- p. ej. 'licencia_piloto'
);

CREATE TRIGGER IF NOT EXISTS empresas_datos_bloqueados
BEFORE UPDATE OF nif, razon_social, domicilio_social ON empresas
WHEN NEW.nif IS NOT OLD.nif
  OR NEW.razon_social IS NOT OLD.razon_social
  OR NEW.domicilio_social IS NOT OLD.domicilio_social
BEGIN
    SELECT RAISE(ABORT, 'Los datos de la empresa vienen de la licencia y no se pueden modificar');
END;

-- Perfil fiscal por empresa y ejercicio (SPEC §6.1). El territorio está en la empresa.
CREATE TABLE IF NOT EXISTS perfiles_fiscales (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    ejercicio INTEGER NOT NULL,
    forma_juridica TEXT NOT NULL,
    regimen_iva TEXT NOT NULL,
    tiene_empleados INTEGER NOT NULL CHECK (tiene_empleados IN (0, 1)),
    paga_profesionales INTEGER NOT NULL CHECK (paga_profesionales IN (0, 1)),
    tiene_alquileres INTEGER NOT NULL CHECK (tiene_alquileres IN (0, 1)),
    sii INTEGER NOT NULL CHECK (sii IN (0, 1)),
    -- Volumen de operaciones del año anterior por encima del umbral del territorio (v4)
    gran_empresa INTEGER NOT NULL DEFAULT 0 CHECK (gran_empresa IN (0, 1)),
    -- v5: operaciones intracomunitarias (modelo 349) y si se declaran mensualmente
    operaciones_intracomunitarias INTEGER NOT NULL DEFAULT 0 CHECK (operaciones_intracomunitarias IN (0, 1)),
    intracomunitarias_mensual INTEGER NOT NULL DEFAULT 0 CHECK (intracomunitarias_mensual IN (0, 1)),
    UNIQUE (empresa_id, ejercicio)
);

-- ---------------------------------------------------------------- Contabilidad
CREATE TABLE IF NOT EXISTS ejercicios (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    anio INTEGER NOT NULL,
    fecha_inicio TEXT NOT NULL,
    fecha_fin TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'cerrado')),
    UNIQUE (empresa_id, anio),
    CHECK (fecha_inicio <= fecha_fin)
);

CREATE TABLE IF NOT EXISTS cuentas (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    codigo TEXT NOT NULL,
    nombre TEXT NOT NULL,
    nivel TEXT NOT NULL CHECK (nivel IN ('grupo', 'subgrupo', 'cuenta', 'subcuenta')),
    origen TEXT NOT NULL CHECK (origen IN ('pgc', 'usuario')),
    UNIQUE (empresa_id, codigo)
);

CREATE TABLE IF NOT EXISTS asientos (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    ejercicio_id INTEGER NOT NULL REFERENCES ejercicios(id),
    numero INTEGER NOT NULL,
    fecha TEXT NOT NULL,
    concepto TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('apertura', 'normal', 'regularizacion', 'cierre')),
    documento TEXT,
    UNIQUE (ejercicio_id, numero)
);

CREATE TABLE IF NOT EXISTS apuntes (
    id INTEGER PRIMARY KEY,
    asiento_id INTEGER NOT NULL REFERENCES asientos(id),
    orden INTEGER NOT NULL,
    cuenta_id INTEGER NOT NULL REFERENCES cuentas(id),
    debe INTEGER NOT NULL DEFAULT 0,
    haber INTEGER NOT NULL DEFAULT 0,
    concepto TEXT,
    CHECK (debe >= 0 AND haber >= 0 AND ((debe = 0) <> (haber = 0))),
    UNIQUE (asiento_id, orden)
);
CREATE INDEX IF NOT EXISTS ix_apuntes_cuenta ON apuntes(cuenta_id);

-- Un ejercicio cerrado no admite cambios en sus asientos.
CREATE TRIGGER IF NOT EXISTS asientos_ejercicio_cerrado_i BEFORE INSERT ON asientos
WHEN (SELECT estado FROM ejercicios WHERE id = NEW.ejercicio_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;
CREATE TRIGGER IF NOT EXISTS asientos_ejercicio_cerrado_u BEFORE UPDATE ON asientos
WHEN (SELECT estado FROM ejercicios WHERE id = OLD.ejercicio_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;
CREATE TRIGGER IF NOT EXISTS asientos_ejercicio_cerrado_d BEFORE DELETE ON asientos
WHEN (SELECT estado FROM ejercicios WHERE id = OLD.ejercicio_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;
CREATE TRIGGER IF NOT EXISTS apuntes_ejercicio_cerrado_i BEFORE INSERT ON apuntes
WHEN (SELECT e.estado FROM asientos a JOIN ejercicios e ON e.id = a.ejercicio_id WHERE a.id = NEW.asiento_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;
CREATE TRIGGER IF NOT EXISTS apuntes_ejercicio_cerrado_u BEFORE UPDATE ON apuntes
WHEN (SELECT e.estado FROM asientos a JOIN ejercicios e ON e.id = a.ejercicio_id WHERE a.id = OLD.asiento_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;
CREATE TRIGGER IF NOT EXISTS apuntes_ejercicio_cerrado_d BEFORE DELETE ON apuntes
WHEN (SELECT e.estado FROM asientos a JOIN ejercicios e ON e.id = a.ejercicio_id WHERE a.id = OLD.asiento_id) = 'cerrado'
BEGIN SELECT RAISE(ABORT, 'El ejercicio está cerrado'); END;

-- ---------------------------------------------------------------- Vistas de solo lectura
-- Base de las consultas (menús hoy; chat en Fase 1, SPEC §8.2).
CREATE VIEW IF NOT EXISTS v_apuntes AS
SELECT a.empresa_id, e.anio AS ejercicio, a.id AS asiento_id, a.numero AS asiento,
       a.fecha, a.tipo, a.concepto AS concepto_asiento, a.documento,
       p.orden, c.codigo AS subcuenta, c.nombre AS nombre_subcuenta,
       p.debe, p.haber, COALESCE(p.concepto, a.concepto) AS concepto
FROM apuntes p
JOIN asientos a ON a.id = p.asiento_id
JOIN ejercicios e ON e.id = a.ejercicio_id
JOIN cuentas c ON c.id = p.cuenta_id;

-- ================================================================ Versión 2 (Fase 1)
-- ---------------------------------------------------------------- Configuración contable
-- Subcuentas que usa la contabilización automática (IVA, retenciones…), por empresa.
CREATE TABLE IF NOT EXISTS config_contable (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    clave TEXT NOT NULL,
    subcuenta TEXT NOT NULL,
    UNIQUE (empresa_id, clave)
);

-- ---------------------------------------------------------------- Terceros
CREATE TABLE IF NOT EXISTS terceros (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    pais TEXT NOT NULL DEFAULT 'ES',
    nif TEXT NOT NULL,
    nombre TEXT NOT NULL,
    subcuenta_proveedor TEXT,          -- 400/410…
    subcuenta_cliente TEXT,            -- 430…
    contrapartida_gasto TEXT,          -- cuenta habitual de gasto (aprendida)
    contrapartida_ingreso TEXT,        -- cuenta habitual de ingreso
    UNIQUE (empresa_id, pais, nif)
);

-- ---------------------------------------------------------------- Facturas
CREATE TABLE IF NOT EXISTS facturas (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    tipo TEXT NOT NULL CHECK (tipo IN ('recibida', 'emitida')),
    tercero_id INTEGER NOT NULL REFERENCES terceros(id),
    serie TEXT NOT NULL DEFAULT '',
    numero TEXT NOT NULL,
    fecha_expedicion TEXT NOT NULL,
    fecha_operacion TEXT,
    fecha_vencimiento TEXT,
    total INTEGER NOT NULL,
    rectificativa INTEGER NOT NULL DEFAULT 0 CHECK (rectificativa IN (0, 1)),
    contrapartida TEXT,                -- subcuenta de gasto/ingreso propuesta
    estado TEXT NOT NULL CHECK (estado IN ('revisar', 'lista', 'contabilizada')),
    motivos_revision TEXT NOT NULL DEFAULT '[]',   -- JSON
    revisada_por INTEGER REFERENCES usuarios(id),
    origen TEXT NOT NULL,
    documento TEXT,                    -- huella SHA-256 del documento original, si lo hay
    asiento_id INTEGER REFERENCES asientos(id)
);
CREATE INDEX IF NOT EXISTS ix_facturas_fecha ON facturas(empresa_id, tipo, fecha_expedicion);
CREATE UNIQUE INDEX IF NOT EXISTS ux_facturas_recibidas
    ON facturas(empresa_id, tercero_id, serie, numero, substr(fecha_expedicion, 1, 4)) WHERE tipo = 'recibida';
CREATE UNIQUE INDEX IF NOT EXISTS ux_facturas_emitidas
    ON facturas(empresa_id, serie, numero) WHERE tipo = 'emitida';

CREATE TABLE IF NOT EXISTS lineas_iva (
    id INTEGER PRIMARY KEY,
    factura_id INTEGER NOT NULL REFERENCES facturas(id),
    orden INTEGER NOT NULL,
    clave TEXT NOT NULL CHECK (clave IN ('sujeta', 'exenta', 'no_sujeta', 'isp', 'intracomunitaria')),
    base INTEGER NOT NULL,
    tipo_iva INTEGER NOT NULL DEFAULT 0,  -- centésimas de punto: 2100 = 21 %
    cuota INTEGER NOT NULL DEFAULT 0,
    deducible INTEGER NOT NULL DEFAULT 1 CHECK (deducible IN (0, 1)),
    naturaleza TEXT CHECK (naturaleza IN ('bienes', 'servicios')),   -- v5: obligatoria en operaciones intracomunitarias
    UNIQUE (factura_id, orden)
);

CREATE TABLE IF NOT EXISTS retenciones (
    id INTEGER PRIMARY KEY,
    factura_id INTEGER NOT NULL REFERENCES facturas(id),
    clave TEXT NOT NULL CHECK (clave IN ('actividades_economicas', 'arrendamiento')),
    base INTEGER NOT NULL,
    tipo INTEGER NOT NULL,             -- centésimas de punto
    cuota INTEGER NOT NULL,
    UNIQUE (factura_id, clave)
);

-- ---------------------------------------------------------------- Bancos
CREATE TABLE IF NOT EXISTS cuentas_bancarias (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    iban TEXT NOT NULL,
    nombre TEXT NOT NULL,
    subcuenta TEXT NOT NULL,
    UNIQUE (empresa_id, iban)
);

CREATE TABLE IF NOT EXISTS movimientos_bancarios (
    id INTEGER PRIMARY KEY,
    cuenta_bancaria_id INTEGER NOT NULL REFERENCES cuentas_bancarias(id),
    fecha_operacion TEXT NOT NULL,
    fecha_valor TEXT,
    importe INTEGER NOT NULL,          -- positivo = abono (entra dinero), negativo = cargo
    concepto TEXT NOT NULL,
    referencia TEXT NOT NULL DEFAULT '',
    clave_unica TEXT NOT NULL,         -- evita importar dos veces el mismo movimiento
    origen TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'conciliado')),
    factura_id INTEGER REFERENCES facturas(id),
    asiento_id INTEGER REFERENCES asientos(id),
    UNIQUE (cuenta_bancaria_id, clave_unica)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_movimientos_factura ON movimientos_bancarios(factura_id) WHERE factura_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS reglas_conciliacion (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    patron TEXT NOT NULL,              -- texto que aparece en el concepto (sin distinguir mayúsculas)
    subcuenta TEXT NOT NULL,
    UNIQUE (empresa_id, patron)
);

-- ================================================================ Versión 3 (Fase 1: modelos)
-- Declaraciones presentadas: foto del borrador tal como se presentó.
CREATE TABLE IF NOT EXISTS declaraciones (
    id INTEGER PRIMARY KEY,
    empresa_id INTEGER NOT NULL REFERENCES empresas(id),
    modelo TEXT NOT NULL,
    ejercicio INTEGER NOT NULL,
    periodo TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'presentada' CHECK (estado IN ('presentada')),
    fecha_presentacion TEXT NOT NULL,
    justificante TEXT,                 -- huella SHA-256 del justificante
    resultado INTEGER NOT NULL,
    lineas TEXT NOT NULL,              -- JSON con las líneas del borrador
    paquete TEXT NOT NULL,             -- territorio/ejercicio y versión del paquete normativo usado
    asiento_id INTEGER REFERENCES asientos(id),
    asiento_pago_id INTEGER REFERENCES asientos(id),
    UNIQUE (empresa_id, modelo, ejercicio, periodo)
);
