# Instalador único (pendiente)

Objetivo (SPEC §4): un solo paquete con programa + base de datos SQLite + modelo de IA.

Estado en Fase 0:
- El programa no tiene dependencias externas (solo Python estándar), así que se
  podrá empaquetar sin problemas (PyInstaller o similar) junto con la interfaz de
  escritorio (Tauri o similar), cuando exista.
- La base de datos se crea sola la primera vez (`python -m app instalar --admin NOMBRE`).
- El modelo de IA está pendiente de decidir (SPEC §15), por eso aún no se incluye.
