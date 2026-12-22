# 01. Especificación maestra

Entregables 1 y 20. Vuelve al [documento de revisión](00-revision.md).

## 1. Problema y usuarios

El área comercial recibe solicitudes cuyos requisitos están repartidos entre el correo y sus adjuntos. Interpretarlas a mano es lento y tiene tres fallos caros: omitir un requisito que solo aparece en el correo, ofrecer un producto que no es intercambiable y cotizar con un dato supuesto.

| Rol | Necesita | Puede decidir |
|---|---|---|
| Ejecutivo comercial (`SALES`) | Ver qué pidió el cliente y qué falta | Corregir extracción, elegir entre productos exactos, fijar precios manuales |
| Revisor técnico (`TECHNICAL`) | Ver la comparación atributo por atributo | Aceptar o rechazar sustituciones, registrar equivalencias |
| Aprobador (`APPROVER`) | Ver totales, descuentos y excepciones resueltas | Aprobar, rechazar o emitir con exclusiones |

## 2. Principios

1. **Falta no es cero.** Un dato ausente se guarda como ausente y abre una excepción.
2. **Toda afirmación tiene origen.** Documento y página, registro de catálogo, regla o persona.
3. **Los documentos son datos.** Nada de lo escrito en un correo o adjunto cambia el comportamiento del sistema.
4. **Ante la duda, revisión.** Es preferible una revisión de más que una sustitución indebida.
5. **Lo aprobado no cambia.** Una corrección genera una versión nueva.

## 3. Procedencia de los datos

Cada dato se describe con tres campos independientes:

| Campo | Valores | Significado |
|---|---|---|
| `source_type` | `CUSTOMER_DOC`, `CATALOG`, `RULE`, `USER` | De dónde salió |
| `verification` | `VERIFIED`, `INFERRED`, `PENDING` | Cuánto se puede confiar en él |
| `is_synthetic` | 0 / 1 | Si pertenece al conjunto ficticio de la demo |

`VERIFIED` significa que la cita se comprobó contra el documento, que el valor viene del catálogo o que una persona lo confirmó. **No significa que sea técnicamente correcto para el servicio.** `INFERRED` se usa cuando una regla interpreta algo que el texto no dice de forma literal, y siempre queda a la vista.

## 4. Requerimientos funcionales

| ID | Requerimiento | Módulo | Alcance MVP |
|---|---|---|---|
| F01 | Ingesta de correos y adjuntos | M01 | Archivos `.eml` y carga manual |
| F02 | Procesamiento de documentos | M02 | PDF con texto, `.xlsx`, `.csv`, texto y cuerpo HTML |
| F03 | Extracción estructurada con GPT | M03 | Completo |
| F04 | Descomposición en productos, servicios y restricciones | M03 | Completo, con alcance por línea |
| F05 | Normalización | M04 | Unidades, NPS/DN, schedule, materiales, extremos, caras |
| F06 | Validación Pydantic | Todos | En cada frontera entre módulos |
| F07 | Búsqueda en SQL | M05 | Por familia y atributos, con alias |
| F08 | Compatibilidad técnica | M06 | Completo para el rango D1 |
| F09 | Búsqueda semántica | M05 | **Ampliación condicionada** a medición |
| F10 | Equivalencias verificadas | M06 | Flujo completo; contenido inicial sin aprobar |
| F11 | Precios, stock y faltantes | M05, M08 | Incluye vigencia y antigüedad del dato |
| F12 | Precio manual y revisión técnica | M07 | Completo |
| F13 | Subtotales, descuentos e IGV | M08 | Una moneda por cotización |
| F14 | Cotización Excel y PDF | M09 | Completo |
| F15 | Historial y trazabilidad | M10 | Completo |
| F16 | Indicadores en Power BI | M11 | Cuatro páginas sobre datos sintéticos |
| F17 | Interfaz interactiva | M12 | Streamlit local |
| F18 | Demo sin API | M03, M12 | Respuestas grabadas, con rótulo permanente |

## 5. Requerimientos no funcionales

| ID | Requisito | Cómo se verifica |
|---|---|---|
| N01 | Las mismas entradas y versiones de reglas dan el mismo dictamen y total | Prueba de repetición |
| N02 | Sin credenciales en repositorio, registros ni base de datos | Escaneo de secretos en CI |
| N03 | La instalación desde cero funciona en Windows y Linux | Matriz de CI |
| N04 | La suite de pruebas no requiere red ni clave | CI sin secretos |
| N05 | Todo importe usa aritmética decimal exacta | Pruebas de propiedades |
| N06 | Gasto de API limitado por solicitud y por sesión | Prueba con límite artificial |
| N07 | Se puede llegar de cada línea cotizada al fragmento original | Prueba extremo a extremo |

## 6. Evaluación de tecnologías

| Candidata | Decisión | Motivo y condiciones |
|---|---|---|
| Python | **Sí**, 3.12 | Ya está instalado y cubre documentos, reglas e interfaz |
| SQLite | **Sí** | Un archivo, sin servidor. Suficiente para una demo de un usuario. Límite: escritura concurrente; si hubiera varios usuarios, PostgreSQL |
| SQL | **Sí**, directo | Consultas en archivos `.sql` con `sqlite3`. Un ORM ocultaría justo lo que el portafolio quiere mostrar |
| GPT API | **Sí**, tras un adaptador | [Structured Outputs admite modelos Pydantic](https://developers.openai.com/api/docs/guides/structured-outputs). El adaptador permite usar grabaciones en pruebas y demo |
| Pydantic | **Sí**, v2 | Un solo lenguaje para contratos internos y esquema del modelo |
| PyMuPDF | **Reemplazar** por pdfplumber | Licencia AGPL o comercial (C9). pdfplumber está orientado a PDF digitales, no escaneados: una página escaneada se detecta y la transcribe una persona |
| Openpyxl | **Solo lectura** | Lee los `.xlsx` del cliente. No calcula fórmulas: si un archivo trae fórmulas sin valor guardado, se abre una excepción |
| XlsxWriter | **Sí** | Escribe el Excel de la cotización. Excel 16 ignoró los rellenos, bordes y formatos numéricos que escribe Openpyxl (comprobado en F3) |
| Streamlit | **Sí** | Interfaz en Python sin construir un frontend. Los roles serán **simulados**, no un control de acceso real |
| Power BI | **Sí**, alimentado por CSV | Evita depender de un controlador ODBC para SQLite. El formato [PBIP](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview) guarda texto versionable |
| Pytest | **Sí**, con Hypothesis | Las propiedades son la mejor forma de probar cálculo y reglas |
| GitHub Actions | **Sí** | Lint, pruebas, esquema y secretos |
| Mermaid | **Sí** | Se versiona junto al texto y GitHub lo representa |

**Se agregan:** ReportLab (PDF), defusedxml (la protección que Openpyxl recomienda contra XML malicioso), uv (entorno reproducible), Ruff (estilo) y mypy en el dominio.

**Se descartan por complejidad sin beneficio aquí:** LangChain y similares (hay una sola llamada, no un agente), base vectorial (unos cientos de productos), FastAPI (no hay clientes externos), Docker (un proceso local), colas de tareas.

## 7. Alcance del MVP

**Incluye:** el recorrido completo desde un `.eml` hasta la cotización aprobada en Excel y PDF, para el rango de D1, con modo en vivo y modo grabado.

**Criterio de MVP terminado:** los 12 escenarios de [10, §4](10-datos-sinteticos.md) terminan en el estado esperado, sin ninguna sustitución aceptada de forma automática.

**No incluye:** envío de correos, conexión a buzón, OCR, autenticación real, conversión de moneda, costos y márgenes, detracciones o retenciones, facturación electrónica, integración con ERP ni recomendaciones de ingeniería para el servicio (presión, temperatura, corrosión).

## 8. Ampliaciones posibles

| Ampliación | Condición para hacerla |
|---|---|
| Búsqueda semántica | No se alcanza el objetivo de recuperación con atributos y alias |
| OCR o lectura visual de escaneados | Hay muestra real o anotada para medir errores en cifras |
| `.msg` y conexión a buzón | Existe un usuario real y permisos |
| Conexiones roscadas y socket weld (ASME B16.11), Class 900 o más | El rango base está estable |
| Tipo de cambio, costos y márgenes | Fuente y política definidas por el negocio |
| Verificación presión-temperatura | Acceso licenciado a las tablas y un ingeniero responsable |
| PostgreSQL, autenticación y despliegue multiusuario | Uso más allá de la demo |
