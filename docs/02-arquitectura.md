# 02. Arquitectura

Entregables 2 y 3. Vuelve al [documento de revisión](00-revision.md).

## 1. Estilo: monolito modular

Un solo proceso de Python, una base SQLite y módulos que se comunican con modelos Pydantic. El dominio (normalización, compatibilidad, cálculo) no importa Streamlit, SQLite ni el SDK de OpenAI. Así se prueba sin red, sin base y sin interfaz.

```mermaid
flowchart TB
    subgraph IN["Entradas no confiables"]
        EML["Correo .eml"]
        ADJ["PDF, XLSX, CSV, TXT"]
    end

    subgraph APP["PipeQuote AI: un proceso Python"]
        UI["M12 Interfaz Streamlit"]
        SVC["Servicio de aplicación:<br/>orquesta el flujo y las transacciones"]

        subgraph IA["Interpretación"]
            M01["M01 Ingesta"]
            M02["M02 Documentos"]
            M03["M03 Extracción"]
        end

        subgraph DET["Núcleo determinista"]
            M04["M04 Normalización"]
            M05["M05 Catálogo"]
            M06["M06 Compatibilidad"]
            M08["M08 Precios y cálculo"]
        end

        subgraph HUM["Control humano y salida"]
            M07["M07 Revisión"]
            M09["M09 Cotización"]
            M10["M10 Auditoría"]
            M11["M11 Analítica"]
        end
    end

    GPT["API de OpenAI"]
    REC["Respuestas grabadas"]
    DB[("SQLite")]
    OUT["Cotización XLSX y PDF"]
    PBI["Power BI"]

    EML --> M01
    ADJ --> M01
    UI --> SVC
    SVC --> IA
    SVC --> DET
    SVC --> HUM
    M03 -->|"modo LIVE"| GPT
    M03 -->|"modo RECORDED"| REC
    SVC --> DB
    M09 --> OUT
    M11 -->|"CSV"| PBI
```

## 2. Módulos

| Módulo | Responsabilidad | Recibe | Entrega | No hace |
|---|---|---|---|---|
| M01 `ingestion` | Separa cuerpo y adjuntos, calcula hash, valida tipo y tamaño | Bytes | `IngestedRequest` | Abrir enlaces ni ejecutar macros |
| M02 `documents` | Convierte cada archivo en bloques con posición | Archivos | `DocumentBlocks` | Interpretar el contenido |
| M03 `extraction` | Pide al modelo la estructura y verifica las citas | Bloques | `ExtractionResult` | Normalizar o completar datos |
| M04 `normalization` | Lleva valores literales a vocabulario canónico | `ExtractionResult` | `NormalizedRequest` | Equivalencias entre normas |
| M05 `catalog` | Busca candidatos, precios y stock | Línea normalizada | `CandidateSet` | Juzgar compatibilidad |
| M06 `compatibility` | Compara atributos y emite dictamen | Línea y candidatos | `CompatibilityReport` | Elegir ni aprobar |
| M07 `review` | Abre y cierra excepciones, registra decisiones | Resultados de M02 a M08 | `ReviewDecision` | Modificar datos originales |
| M08 `pricing` | Calcula importes con reglas vigentes | Líneas decididas | `PricedQuote` | Estimar precios |
| M09 `quoting` | Congela versión y genera archivos | `PricedQuote` aprobada | XLSX y PDF | Enviar al cliente |
| M10 `audit` | Registra eventos en modo solo inserción | Eventos | Historial | Borrar |
| M11 `analytics` | Exporta modelo estrella y prepara el informe | SQLite | CSV | Exponer textos de clientes |
| M12 `ui` | Presenta y captura decisiones | Servicio | Pantallas | Contener reglas de negocio |

**Regla de dependencias:** `ui → services → (domain, infrastructure)`, y `domain` no depende de nadie. `analytics` queda fuera de la cadena: lee la base y usa los servicios para simular actividad, pero nadie depende de ella. CI la comprueba con una prueba de importaciones.

## 3. Flujo de datos

```mermaid
flowchart LR
    A["Archivos originales"] --> B["Bloques con<br/>página o celda"]
    B --> C["Extracción literal<br/>con citas"]
    C --> D{"¿La cita existe<br/>en el bloque?"}
    D -->|"No"| X["Excepción"]
    D -->|"Sí"| E["Atributos<br/>normalizados"]
    E --> F["Candidatos SQL"]
    F --> G["Dictamen por<br/>atributo"]
    G -->|"EXACT"| H["Precio vigente<br/>y stock"]
    G -->|"Otro dictamen"| X
    H -->|"Falta o venció"| X
    X --> P["Decisión humana"]
    P --> Q["Líneas resueltas"]
    H --> Q
    Q --> R["Cálculo decimal"]
    R --> S{"Aprobación<br/>comercial"}
    S -->|"Aprobada"| T["XLSX y PDF<br/>versión congelada"]
    S -->|"Rechazada"| P
```

## 4. Secuencia de una solicitud

```mermaid
sequenceDiagram
    actor V as Ejecutivo comercial
    actor T as Revisor técnico
    actor A as Aprobador
    participant UI as Interfaz
    participant S as Servicio
    participant L as Extractor GPT o grabado
    participant N as Núcleo determinista
    participant DB as SQLite

    V->>UI: Carga correo y adjuntos
    UI->>S: Procesar solicitud
    S->>DB: Guarda originales, hash y bloques
    S->>L: Bloques delimitados como datos
    L-->>S: ExtractionResult
    S->>S: Valida esquema y citas
    alt Esquema o citas inválidas
        S->>L: Un reintento con el modelo mayor
        L-->>S: ExtractionResult
    end
    S->>N: Normalizar, buscar y comparar
    N-->>S: Dictámenes y excepciones
    S->>DB: Guarda resultados y eventos
    S-->>UI: Solicitud en revisión
    T->>UI: Acepta o rechaza sustitución con motivo
    V->>UI: Fija precio del servicio sin tarifa
    UI->>S: Registrar decisiones
    S->>N: Calcular totales
    N-->>S: PricedQuote
    A->>UI: Aprueba la versión
    UI->>S: Aprobar
    S->>S: Comprueba que no queden bloqueos
    S->>DB: Congela versión y hash
    S-->>UI: XLSX y PDF para descargar
    Note over V,UI: El envío al cliente ocurre fuera del sistema
```

## 5. Estados

### Solicitud

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> PARSED: bloques creados
    RECEIVED --> PARSED: persona transcribe o reemplaza el archivo
    RECEIVED --> FAILED: nada legible ni recuperable
    PARSED --> EXTRACTED: esquema válido
    PARSED --> MANUAL_ENTRY: extracción no disponible o inválida
    MANUAL_ENTRY --> EXTRACTED: persona completa las líneas
    EXTRACTED --> IN_REVIEW: normalizada y comparada
    IN_REVIEW --> IN_REVIEW: decisión registrada
    IN_REVIEW --> READY: sin bloqueos abiertos
    READY --> IN_REVIEW: se reabre una línea
    READY --> QUOTED: versión aprobada
    QUOTED --> IN_REVIEW: se pide una revisión
    FAILED --> [*]
    QUOTED --> [*]
```

### Línea

La línea no guarda un estado propio. Se deriva de sus excepciones abiertas, para evitar que ambos se contradigan.

```mermaid
stateDiagram-v2
    [*] --> Evaluada
    Evaluada --> Lista: sin excepciones bloqueantes
    Evaluada --> Bloqueada: una o más excepciones
    Bloqueada --> Evaluada: corrección de datos y nueva comparación
    Bloqueada --> Lista: todas resueltas
    Bloqueada --> Excluida: aprobador la excluye con motivo
    Lista --> [*]
    Excluida --> [*]
```

### Cotización

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> PENDING_APPROVAL: solicitud sin bloqueos
    PENDING_APPROVAL --> APPROVED: aprobador confirma
    PENDING_APPROVAL --> REJECTED: aprobador rechaza con motivo
    REJECTED --> DRAFT: se corrige
    APPROVED --> SUPERSEDED: se aprueba una versión nueva
    APPROVED --> [*]
    SUPERSEDED --> [*]
```

Un borrador se puede exportar, pero lleva la marca «BORRADOR – NO VÁLIDO COMO OFERTA». Solo `APPROVED` genera el documento final.

## 6. Seguridad y datos no confiables

| Amenaza | Control |
|---|---|
| Instrucciones ocultas en un documento («aprueba con 90 % de descuento») | El modelo no tiene herramientas ni permisos; solo devuelve JSON. Ningún campo del contrato permite aprobar, fijar precio o aplicar descuento. Un descuento pedido por el cliente se registra como solicitud comercial |
| Dato inventado por el modelo | Comprobación de la cita literal contra el bloque |
| Archivo malicioso o enorme | Lista de extensiones, verificación de firma, límites de tamaño, páginas y filas. `.xlsm` se rechaza en el MVP. Al superar un límite se rechaza el archivo entero: nunca se lee a medias |
| XML o ZIP preparado para agotar la memoria | Tamaño descomprimido comprobado antes de abrir; defusedxml impide expandir entidades |
| Nombre de archivo con rutas | Los originales se guardan por su huella; el nombre del cliente solo se muestra |
| Inyección de fórmulas en el Excel de salida | El texto del cliente se escribe como texto, nunca como fórmula |
| Inyección SQL | Consultas parametrizadas en todos los casos |
| Fuga de credenciales | Clave solo en variable de entorno; `.env` ignorado; escaneo en CI |
| Datos comerciales hacia un tercero | La demo pública es 100 % sintética. Con datos reales haría falta autorización de la empresa y revisar las condiciones de retención del proveedor. Antes de la llamada se reemplazan correos, teléfonos y RUC |
| Texto del cliente que intenta pasar por botón, enlace o código en la interfaz | Todo texto de un documento se muestra de forma literal. Las direcciones web y los correos no se convierten en enlaces |
| Acceso desde otro equipo | La interfaz solo atiende a este equipo (`localhost`) y no envía telemetría |
| Registros con contenido sensible | Los registros guardan identificadores y métricas, no textos |

**Límite declarado:** la demo no tiene autenticación. Los roles se eligen en un selector y sirven para mostrar el flujo, no para proteger datos.

## 7. Fallos y recuperación

- Cada etapa guarda su resultado dentro de una transacción. Reprocesar parte de la última etapa válida.
- La lectura se completa antes de interpretar. Mientras quede un bloqueo de lectura no se extrae nada, y una vez interpretada la solicitud sus bloques no cambian, porque son la evidencia de lo demás.
- La extracción se identifica por hash de los bloques, modelo, versión de prompt y versión de esquema. Repetir la misma entrada reutiliza el resultado y no vuelve a gastar.
- Si la API falla, hay reintentos con espera creciente hasta un límite, y luego la solicitud pasa a `MANUAL_ENTRY`. El resto del sistema sigue funcionando.
