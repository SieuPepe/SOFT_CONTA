-- Esquema de la base de datos local (SQLite). Versión 1.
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
