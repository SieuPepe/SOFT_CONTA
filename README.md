# SOFT_CONTA — Gestión económico-fiscal local para PyMEs

Programa de escritorio local de contabilidad y fiscalidad para sociedades con
domicilio fiscal en Gipuzkoa (multiterritorio desde el diseño).

- Especificación: [`SPEC.md`](SPEC.md) · Reglas para agentes: [`AGENTS.md`](AGENTS.md)
- Estado actual: **Fase 1 (MVP) en curso** — ver [`docs/FASE1.md`](docs/FASE1.md) (Fase 0: [`docs/FASE0.md`](docs/FASE0.md))
- Decisiones pendientes: [`docs/DECISIONES_PENDIENTES.md`](docs/DECISIONES_PENDIENTES.md)

## Requisitos

Python 3.11 o superior y `pypdf` (`python -m pip install pypdf`), para leer facturas en PDF. Para fotos y PDF
escaneados: Tesseract OCR (gratuito, con español, euskera e inglés) y `pillow`. pytest solo para pruebas.

## Preparar un PC con Windows

En PowerShell, desde la carpeta del proyecto (instala lo que falte y comprueba el equipo):

```
powershell -ExecutionPolicy Bypass -File installer\preparar_pc.ps1 -Pruebas
```

En cualquier momento: `python -m app comprobar` dice si falta algo.

## Uso rápido

```
python -m app instalar --admin ana
python -m app --usuario ana acciones
python -m app --usuario ana ayuda importar_asientos
```

## Pruebas

```
python -m pip install pytest
python -m pytest
python -m tests.agents.ejecutar --empresas 40 --asientos 150
```
