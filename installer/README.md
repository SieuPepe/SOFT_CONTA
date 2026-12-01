# Instalador único (pendiente)

Objetivo (SPEC §4): un solo paquete con programa + base de datos SQLite + modelo de IA.

Estado en Fase 0:
- El programa no tiene dependencias externas (solo Python estándar), así que se
  podrá empaquetar sin problemas (PyInstaller o similar) junto con la interfaz de
  escritorio (Tauri o similar), cuando exista.
- La base de datos se crea sola la primera vez (`python -m app instalar --admin NOMBRE`).
- El modelo de IA está pendiente de decidir (SPEC §15), por eso aún no se incluye.

## OCR (fotos y PDF escaneados)

El instalador deberá incluir Tesseract OCR (licencia Apache 2.0) con los idiomas spa, eus y eng
(~50 MB) y la biblioteca Pillow. El programa lo busca en `SOFT_CONTA_TESSERACT`, en el PATH o en
`C:\Program Files\Tesseract-OCR\tesseract.exe`. Sin él, todo funciona salvo la lectura de fotos.

Mientras no exista el instalador, `installer\preparar_pc.ps1` prepara un PC con Windows: Python, Git,
pypdf, Pillow, pytest, Tesseract (winget) y los idiomas spa/eus/eng en
`%LOCALAPPDATA%\SOFT_CONTA\tessdata` (variable `SOFT_CONTA_TESSDATA`, sin permisos de administrador).
