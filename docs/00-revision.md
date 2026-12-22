# PipeQuote AI: documento de revisión

**Estado:** arquitectura aprobada el 2026-12-19, con las opciones propuestas para D1 a D7. El avance por fases está en el [roadmap](08-repositorio-roadmap.md).

Este es el punto de entrada. Resume la propuesta, los requerimientos cuestionados y las decisiones aprobadas. El detalle está en los documentos enlazados.

## 1. La propuesta en breve

PipeQuote AI convierte una solicitud desordenada (correo, PDF y Excel) en una cotización trazable, con tres responsabilidades separadas:

| Quién | Qué hace | Qué no puede hacer |
|---|---|---|
| **Modelo GPT** | Lee los documentos y copia lo que piden, citando el fragmento de origen | Normalizar, elegir productos, poner precios, aprobar |
| **Código determinista** | Verifica las citas, normaliza, busca en SQL, compara atributos, calcula | Completar datos faltantes, aprobar sustituciones |
| **Persona** | Resuelve excepciones, fija precios faltantes, aprueba | Saltarse la trazabilidad: toda decisión lleva autor y motivo |

Tres decisiones sostienen el diseño:

1. **Cada dato extraído lleva una cita literal que el código comprueba.** Si el texto citado no existe en el documento, el dato no se acepta.
2. **El motor de compatibilidad emite un dictamen, no un puntaje.** Una discrepancia crítica no se compensa con muchas coincidencias.
3. **El núcleo determinista se construye antes que la IA.** Recibe JSON estructurado, así que se puede probar completo sin gastar en API.

## 2. Requerimientos que cuestiono

| # | Lo que pide la especificación | Problema | Propuesta |
|---|---|---|---|
| C1 | Distinguir datos «verificados, sintéticos, inferidos y pendientes» | Mezcla dos ejes. Un precio de la demo puede ser sintético y estar verificado a la vez | Dos campos: `verification` (verificado, inferido, pendiente) e `is_synthetic`. La interfaz muestra ambos |
| C2 | F10: equivalencias normativas *verificadas* | Nadie en el proyecto está designado para verificarlas, y las normas tienen derechos de autor: no se pueden copiar sus tablas al repositorio | La tabla arranca **vacía de equivalencias aprobadas**. Cada registro necesita cita de norma, edición y revisor. El motor solo usa las aprobadas. No habrá equivalencias sintéticas |
| C3 | F08: motor de compatibilidad, pero la IA no aprueba | Falta decir quién aprueba y qué puede pasar sin revisión técnica | Solo la coincidencia exacta de todos los atributos evita la revisión técnica. Toda sustitución pasa por una persona, aunque la equivalencia esté aprobada |
| C4 | F09: búsqueda semántica «cuando aporte valor» | No es verificable sin un umbral | Queda fuera del MVP. Entra solo si la búsqueda por atributos y alias no alcanza el objetivo de recuperación ([11, §2](11-pruebas-metricas-aceptacion.md)). Nunca influye en el dictamen |
| C5 | F18: modo demo sin API | Con un archivo nuevo no hay extracción posible sin API; simularla sería engañoso | El modo demo reproduce **respuestas grabadas** de casos conocidos, identificados por hash. Con un archivo desconocido informa que no puede procesarlo |
| C6 | F13: «calcular IGV» | El 18 % es IGV más IPM. El desglose es 15.5 % + 2.5 % en 2026 y **15 % + 3 % desde el 01/01/2027** ([SUNAT](https://orientacion.sunat.gob.pe/3053-concepto-tasa-y-operaciones-gravadas-igv-empresas)) | Tabla de tasas con vigencia por fecha, sin constantes en el código |
| C7 | F13 no menciona moneda, orden de descuentos ni redondeo | Sin esas reglas, dos implementaciones correctas dan totales distintos | Reglas explícitas en [07, §5](07-excepciones-aprobacion.md). Una sola moneda por cotización y sin conversión en el MVP |
| C8 | F14: Excel y PDF con Openpyxl | Openpyxl no genera PDF ni calcula fórmulas, y Excel 16 ignoró los formatos que escribe (comprobado en F3) | ReportLab para el PDF y XlsxWriter para el Excel; openpyxl queda para leer. Ambos archivos se generan desde el mismo registro aprobado |
| C9 | PyMuPDF como candidato | Su licencia es [AGPL o comercial](https://pymupdf.readthedocs.io/en/latest/about.html). Limita reutilizar el proyecto en un producto cerrado | pdfplumber ([MIT](https://github.com/jsvine/pdfplumber)), que cubre texto, tablas y coordenadas |
| C10 | F02: procesar PDF | No distingue PDF digital de PDF escaneado, frecuente en la práctica | El MVP detecta páginas sin texto y abre una excepción. El OCR es una ampliación |
| C11 | F16: Power BI | El repositorio público no muestra el informe a quien no tenga Power BI. Además, sus cifras saldrían de datos sintéticos | Modelo en formato de proyecto (PBIP), capturas en el README y rótulo «datos sintéticos» en cada página |
| C12 | F01: ingesta de correos | Conectar un buzón real exige credenciales y permisos, y no demuestra nada adicional | El MVP lee archivos `.eml`. La conexión a buzón es una ampliación |
| C13 | Alcance de productos y normas | Seis familias por siete organismos normativos no se puede validar con rigor en un portafolio | Seis familias, pero con rango acotado y base ASME/ASTM/API. DIN, EN, ISO y JIS **se reconocen y se derivan a revisión** |
| C14 | Métricas de precisión | Si un LLM redacta los documentos de prueba y otro los lee, la medición es circular | Documentos generados por plantillas, más un conjunto escrito a mano que no se usa para ajustar el sistema |

## 3. Decisiones aprobadas

Aprobadas el 2026-12-19 con la opción de la columna «Propuesta». Un cambio posterior se anota en el documento que corresponda.

| # | Decisión | Propuesta | Qué cambia si eliges otra |
|---|---|---|---|
| D1 | Alcance técnico del MVP | Válvulas, tuberías, bridas, codos, tees y reducciones; NPS ½ a 12; Class 150, 300 y 600; acero al carbono y 304L/316L | Más rango implica más reglas y más casos anotados |
| D2 | Verificador de equivalencias | Tú, con acceso a la norma, y con tu nombre en el registro | Sin acceso a normas, el MVP funciona con cero equivalencias: todo lo no exacto va a revisión |
| D3 | Moneda | USD por defecto, PEN permitido, sin conversión | Convertir exige fuente y fecha del tipo de cambio |
| D4 | Idioma | Código, tablas y JSON en inglés; interfaz y documentos en español | Solo afecta a los nombres |
| D5 | Lectura de PDF | pdfplumber | PyMuPDF es viable si aceptas publicar bajo AGPL |
| D6 | Modelo GPT | `gpt-6-luna`, con escalamiento a `gpt-6.1-terra` | Se confirma con la evaluación de la fase 4; su calidad en este caso aún no está medida |
| D7 | Cotización parcial | Permitida si quien aprueba excluye cada línea pendiente con un motivo, y el documento la muestra como «no cotizada» | Prohibirla simplifica el flujo, pero se aleja de la práctica comercial |

**Prerrequisitos:** una clave de API de OpenAI para medir la extracción (fase 4) y Power BI Desktop para abrir el informe (fase 7).

## 4. Mapa de los 20 entregables

| Entregable | Documento |
|---|---|
| 1. Especificación maestra · 20. Alcance MVP y ampliaciones | [01-especificacion-maestra.md](01-especificacion-maestra.md) |
| 2. Arquitectura general y por módulos · 3. Diagramas Mermaid | [02-arquitectura.md](02-arquitectura.md) |
| 4. Modelo entidad-relación · 5. Diccionario de datos | [03-modelo-datos.md](03-modelo-datos.md) |
| 6. Contratos JSON entre módulos | [04-contratos-json.md](04-contratos-json.md) |
| 7. Motor de compatibilidad técnica | [05-motor-compatibilidad.md](05-motor-compatibilidad.md) |
| 8. Extracción mediante IA · 16. Consumo de API | [06-extraccion-ia.md](06-extraccion-ia.md) |
| 9. Excepciones y aprobación humana | [07-excepciones-aprobacion.md](07-excepciones-aprobacion.md) |
| 10. Estructura del repositorio · 13. Roadmap | [08-repositorio-roadmap.md](08-repositorio-roadmap.md) |
| 11. Pantallas de demostración · 18. Guion de entrevista | [09-pantallas-guion.md](09-pantallas-guion.md) |
| 12. Plan de datos sintéticos | [10-datos-sinteticos.md](10-datos-sinteticos.md) |
| 14. Plan de pruebas · 15. Métricas · 17. Criterios de aceptación | [11-pruebas-metricas-aceptacion.md](11-pruebas-metricas-aceptacion.md) |
| 19. Matriz de riesgos | [12-riesgos.md](12-riesgos.md) |

Si tienes poco tiempo, lee este documento, el [05](05-motor-compatibilidad.md) y la sección de excepciones del [07](07-excepciones-aprobacion.md): ahí están las reglas que más conviene revisar. La configuración y los comandos están en [13](13-desarrollo.md).
