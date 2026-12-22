"""Límites de lectura. Al superarlos se rechaza el archivo entero: nunca se lee a medias."""

MAX_EMAIL_BYTES = 40_000_000
MAX_FILE_BYTES = 20_000_000
MAX_FILES = 30
MAX_PAGES = 100
MAX_ROWS = 5_000
MAX_UNZIPPED_BYTES = 60_000_000
MAX_ZIP_ENTRIES = 2_000

# Una imagen menor suele ser un logotipo; desde este tamaño puede ser una tabla fotografiada.
LOGO_MAX_BYTES = 20_000
# Parte de una página de PDF que debe ocupar una imagen para considerarla escaneada.
SCANNED_AREA = 0.5
# Filas con fórmulas sin resultado a partir de las cuales conviene pedir otra copia del archivo.
MAX_FORMULA_ROWS = 20
