# Nexus PDF & Scan Studio 1.2.0 Preview

Integra Scan Pro con OCR español e inglés, edición de páginas, unión/división manual, filtros, compresión de flujos PDF, exportación PDF con texto, PDF normal, DOCX de texto, TXT y JPG. Las exportaciones pueden perder firmas, marcadores y formularios. Temporales sin cifrar. Cámara y WIA dependen del hardware y permisos; Windows pendiente.

Instala Python 3.12, requirements.txt y Tesseract, configura NEXUS_OCR_DIR (carpeta que contiene tessdata spa/eng), NEXUS_TESSERACT (ruta al ejecutable). Ejecuta python server.py. Usa Salir para limpiar temporales.

[Descarga portable integrada en Nexus Work Suite](https://github.com/andresleonvabogado-blip/nexus-work-suite/releases/tag/v1.2.0-preview). Referencias [NAPS2](https://github.com/cyanfish/naps2), [OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF), [pypdf](https://github.com/py-pdf/pypdf), [Tesseract](https://github.com/tesseract-ocr/tesseract); implementación Nexus original.

## Revisión 1.2

Las descargas llevan un permiso por exportación. Nuevo proyecto elimina también las salidas temporales y deja sin efecto los enlaces de la sesión anterior. Lectura de PDF nativo desde archivo y apertura del motor en Python aislado.
