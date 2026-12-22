# 08. Repositorio y roadmap

Entregables 10 y 13. Vuelve al [documento de revisión](00-revision.md).

## 1. Estructura del repositorio

Es la estructura actual.

```text
pipequote-ai/
├── README.md                     Problema, demo, capturas y límites
├── pyproject.toml                Dependencias y configuración de herramientas
├── uv.lock
├── .env.example                  Nombres de variables, sin valores
├── .gitignore
├── .github/workflows/ci.yml      Lint, tipos, pruebas, contratos y secretos
├── docs/                         Estos documentos
│   └── capturas/                 Imágenes y video de la aplicación
├── .streamlit/config.toml        Solo en este equipo, sin telemetría; colores
├── abrir.cmd                     Abre la aplicación con datos propios
├── config/
│   ├── app.toml                  Modo, fecha simulada, rutas, moneda y vigencia de oferta
│   ├── propio.toml               Lo mismo para datos propios: otra base y lectura sin IA
│   └── models.toml               Modelos, límites y precios con fecha de consulta
├── src/pipequote/
│   ├── generated_files.py        Escribe o comprueba archivos generados
│   ├── contracts/                Modelos Pydantic de los contratos
│   ├── domain/                   Sin dependencias externas
│   │   ├── normalization/
│   │   ├── compatibility/
│   │   ├── pricing.py            Importes, descuentos e impuesto
│   │   ├── review.py             Qué bloquea una línea y quién decide
│   │   ├── screening.py          Aviso de texto dirigido al sistema
│   │   ├── extraction_check.py   Comprueba citas, filas y cantidades
│   │   ├── extraction_metrics.py Compara con la respuesta anotada
│   │   ├── baseline.py           Extractor sin IA
│   │   ├── rules_reader.py       Lectura sin IA para trabajar: escritura original y avisos
│   │   ├── display.py            Formato de valores para personas
│   │   └── exceptions.py         Catálogo de excepciones
│   ├── infrastructure/
│   │   ├── documents/            Lectores de EML, PDF, XLSX, CSV y TXT
│   │   ├── llm/                  Adaptador OpenAI y reproductor de grabaciones
│   │   ├── db/
│   │   │   ├── migrations/       Archivos .sql numerados
│   │   │   ├── queries/          Consultas .sql por módulo
│   │   │   └── *_store.py        Lectura y escritura por módulo
│   │   ├── synthetic/            Generador del catálogo y de los casos de ajuste
│   │   ├── catalog_file.py       Plantilla y lectura del catálogo en Excel
│   │   ├── gold.py               Carga de casos anotados
│   │   └── rendering/            XLSX y PDF
│   ├── services/                 Casos de uso y transacciones
│   ├── analytics/                Exportación a CSV, actividad simulada y preparación del informe
│   │   └── queries/              Una consulta por tabla
│   └── ui/                       Aplicación Streamlit
│       ├── app.py                Entrada, menú y franja permanente
│       ├── session.py            Persona simulada, solicitud abierta y acciones
│       ├── text.py               Etiquetas y texto no confiable
│       └── screens/              Una pantalla por archivo
├── schemas/                      Esquemas JSON generados desde los contratos
├── prompts/extraction/v1.md
├── data/
│   ├── reference/                Alias, atributos, DN–NPS y tasas
│   ├── synthetic/                Catálogo, precios, stock y clientes ficticios
│   └── demo/
│       ├── cases/                Escenarios: correos `.eml` y `cases.toml`, con lo que debe pasar
│       └── recordings/           Respuestas grabadas
├── evaluation/
│   ├── gold/                     Casos anotados: ajuste y reserva
│   └── reports/                  Resultados con fecha, modelo y versión
├── powerbi/                      Proyecto PBIP, sin datos, y capturas
└── tests/
    ├── unit/
    ├── integration/
    ├── e2e/
    └── fixtures/
```

`data/local/` guarda la base y los archivos cargados. Git la ignora.

## 2. Integración continua

| Trabajo | Contenido | Cuándo |
|---|---|---|
| `quality` | Ruff, mypy, y que los esquemas JSON, el catálogo y los casos generados estén al día | Cada push |
| `test` | Pytest en Windows y Linux, sin red, incluida la regla de dependencias; base y cotización creadas desde cero | Cada push |
| `security` | Búsqueda de secretos y vulnerabilidades de dependencias | Cada push |

La evaluación con API no está en la integración continua: gasta saldo y necesita una clave, así que se ejecuta a mano ([13, §4](13-desarrollo.md)).

## 3. Roadmap

El orden sigue dos reglas: primero lo que no depende de la IA, y en cada fase algo que se pueda mostrar.

```mermaid
flowchart LR
    F0["F0 Base del proyecto"] --> F1["F1 Datos y catálogo"]
    F1 --> F2["F2 Normalización y<br/>compatibilidad"]
    F1 --> F3["F3 Excepciones,<br/>cálculo y salida"]
    F2 --> F3
    F0 --> F4A["F4a Lectura de<br/>documentos"]
    F4A --> F4["F4 Extracción con IA<br/>y evaluación"]
    F1 --> F4
    F3 --> F5["F5 Interfaz completa"]
    F4 --> F5
    F5 --> F6["F6 Integración y<br/>escenarios"]
    F3 --> F7["F7 Power BI"]
    F6 --> F7
    F6 --> F8["F8 Publicación y<br/>guion"]
    F7 --> F8
```

| Fase | Contenido | Tamaño | Termina cuando | Depende de ti |
|---|---|---|---|---|
| **F0** Base ✔ | Repositorio, CI, contratos, migraciones | S | CI pasa y la base se crea desde cero | Publicar el repositorio para que CI se ejecute en GitHub |
| **F1** Datos ✔ | Catálogo sintético, alias, atributos, tasas y consultas SQL | M | Las búsquedas devuelven los candidatos esperados | Revisar la matriz de [05, §4](05-motor-compatibilidad.md) y los alias de `data/reference/term_alias.csv` |
| **F2** Reglas ✔ | Normalización y motor de compatibilidad | L | Los casos K1 a K12 pasan | Contrastar tabla DN–NPS y fichas |
| **F3** Comercial ✔ | Excepciones, decisiones, cálculo, XLSX y PDF. Incluye detectar unidades distintas entre lo pedido y el precio, por ejemplo tubos por unidad y precio por metro | L | **Un JSON escrito a mano llega a cotización aprobada** | Confirmar las reglas de cálculo con un contador |
| **F4a** Documentos ✔ | Lectores y bloques con posición, y resolución de las excepciones de lectura | M | Cada bloque apunta a su origen exacto | Probar con archivos reales tuyos, en tu equipo |
| **F4** IA (construida, sin medir) | Adaptador, prompt, verificación, grabaciones, línea base y evaluación | L | Hay informe de métricas y modelo elegido | Autorizar el gasto de la API; escribir el [conjunto de reserva](../evaluation/gold/holdout/README.md) |
| **F5** Interfaz ✔ | Siete pantallas, `config/app.toml`, asignar el cliente a una solicitud, proponer exclusiones y firmar equivalencias | L | Se recorre S01 completo sin consola | Probarla con alguien que no la conozca |
| **F6** Integración ✔ | Los 12 escenarios, fallos y recuperación, y medición del motor | M | Los 12 terminan como se espera | Recorrer los casos y decir si algo no se entiende |
| **F7** Power BI ✔ | Exportación, modelo, medidas y cuatro páginas, más una de comprobación | M | Los totales coinciden con SQL | Abrir el informe y decir si algo no se entiende |
| **F8** Publicación (preparada, sin publicar) | README, capturas, video y ensayo | S | Alguien ajeno lo instala siguiendo el README. Comprobado con una instalación desde cero; falta que lo haga otra persona | Elegir la licencia, publicar en GitHub y ensayar el guion |

S, M y L son tamaños relativos, no plazos. **Ruta crítica:** F0 → F1 → F2 → F3 → F5 → F6 → F7 → F8. F4a y F4 pueden avanzar en paralelo con F2 y F3.

**Puntos de control.** Al terminar F3 conviene revisar las reglas con alguien del sector, antes de invertir en interfaz. Al terminar F4 se decide, con los resultados, el modelo y si hace falta búsqueda semántica.

Si hubiera que recortar, el orden es: F7 reducido a dos páginas, luego la línea base sin IA, luego CSV y TXT. No se recortan la verificación de citas, las pruebas de compatibilidad ni la auditoría.
