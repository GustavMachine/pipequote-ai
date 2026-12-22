# 03. Modelo de datos

Entregables 4 y 5. Vuelve al [documento de revisión](00-revision.md).

## 1. Convenciones

| Tema | Regla |
|---|---|
| Dinero | Enteros, nunca `REAL`. Importes en centésimos (`_minor`), precios unitarios en diezmilésimos (`_e4`) |
| Cantidades | Enteros en milésimos (`_e3`): 12.5 m se guarda como 12500 |
| Porcentajes | Puntos básicos (`_bp`): 18 % se guarda como 1800 |
| Fechas | Texto ISO 8601 en UTC; la interfaz muestra hora de Lima |
| Booleanos | `INTEGER` con `CHECK (x IN (0,1))` |
| Claves | `INTEGER PRIMARY KEY`, salvo códigos naturales estables |
| Integridad | Tablas `STRICT`, `PRAGMA foreign_keys = ON`, enumeraciones con `CHECK` |

**Atributos en filas, no en columnas.** Una válvula tiene trim y una tubería tiene schedule: una tabla ancha estaría casi vacía. `product_attribute` guarda un atributo por fila y `category_attribute` define cuáles aplican a cada familia. El costo es una consulta más elaborada, aceptable con unos cientos de productos.

## 2. Modelo entidad-relación

Dividido en tres vistas para que se pueda leer. Las tablas repetidas son las mismas. Los diagramas muestran solo las columnas principales y omiten `discount_policy`, que no tiene relaciones, y seis claves foráneas secundarias que sí están en el diccionario: `line_attribute.superseded_by`, `match_check.attribute_code`, `requirement.attribute_code`, `request_line.category_code`, `line_decision.candidate_id` y `quote_line.candidate_id`.

### 2.1 Solicitud y extracción

```mermaid
erDiagram
    customer |o--o{ request : "envía"
    request ||--o{ document : contiene
    document |o--o{ document : "reemplaza a"
    document ||--o{ document_block : "se divide en"
    request ||--o{ llm_call : origina
    request ||--o{ request_line : tiene
    request ||--o{ requirement : tiene
    requirement ||--o{ requirement_line : "aplica a"
    request_line ||--o{ requirement_line : "recibe"
    requirement |o--o| request_line : "genera servicio"
    request_line ||--o{ line_attribute : describe
    document_block |o--o{ line_attribute : evidencia
    document_block |o--o{ requirement : evidencia
    attribute_def ||--o{ line_attribute : define

    request {
        int request_id PK
        int customer_id FK
        text status
    }
    document_block {
        text block_id PK
        int document_id FK
        int page_no
    }
    request_line {
        int line_id PK
        int request_id FK
        text line_type
        int quantity_e3
    }
    line_attribute {
        int line_attribute_id PK
        int line_id FK
        text attribute_code FK
        text raw_value
        text norm_value
        text verification
    }
    requirement {
        int requirement_id PK
        int request_id FK
        text nature
    }
```

### 2.2 Catálogo y compatibilidad

```mermaid
erDiagram
    category ||--o{ product : clasifica
    category ||--o{ category_attribute : exige
    attribute_def ||--o{ category_attribute : "se usa en"
    attribute_def ||--o{ product_attribute : define
    attribute_def ||--o{ term_alias : normaliza
    attribute_def ||--o{ norm_equivalence : relaciona
    product ||--o{ product_attribute : tiene
    product ||--o{ stock : registra
    product |o--o{ price : "precio de"
    service |o--o{ price : "precio de"
    request_line ||--o{ match_candidate : compara
    product ||--o{ match_candidate : "es evaluado en"
    match_candidate ||--o{ match_check : detalla
    norm_equivalence |o--o{ match_check : sustenta
    app_user |o--o{ norm_equivalence : revisa
    app_user |o--o{ size_designation : revisa

    product {
        int product_id PK
        text sku UK
        text category_code FK
    }
    category_attribute {
        text category_code PK, FK
        text attribute_code PK, FK
        text criticality
    }
    norm_equivalence {
        int equivalence_id PK
        text relation
        text source_reference
        text status
    }
    match_candidate {
        int candidate_id PK
        int line_id FK
        int product_id FK
        text verdict
    }
    match_check {
        int check_id PK
        int candidate_id FK
        text result
    }
```

### 2.3 Revisión, cotización y auditoría

```mermaid
erDiagram
    request ||--o{ exception_case : acumula
    request_line |o--o{ exception_case : bloquea
    app_user |o--o{ exception_case : resuelve
    request_line ||--o{ line_decision : recibe
    app_user ||--o{ line_decision : toma
    request ||--o{ quote : produce
    request ||--o{ global_discount : recibe
    request_line ||--o{ exclusion_proposal : "se propone excluir"
    app_user ||--o{ exclusion_proposal : propone
    app_user ||--o{ global_discount : fija
    quote ||--|{ quote_line : contiene
    request_line ||--o{ quote_line : "se cotiza en"
    line_decision |o--o{ quote_line : sustenta
    tax_rate ||--o{ quote : aplica
    app_user |o--o{ quote : aprueba
    app_user |o--o{ audit_event : origina

    exception_case {
        int exception_id PK
        text code
        int is_blocking
        text status
    }
    line_decision {
        int decision_id PK
        int line_id FK
        text decision_type
        text justification
    }
    quote {
        int quote_id PK
        text quote_number
        int version
        text status
        int total_minor
    }
    exclusion_proposal {
        int proposal_id PK
        int line_id FK
        text closed_at
    }
    issuer {
        int issuer_id PK
        text name
        text tax_id
    }
    global_discount {
        int global_discount_id PK
        int request_id FK
        int discount_bp
    }
    quote_line {
        int quote_line_id PK
        int quote_id FK
        int net_minor
    }
    audit_event {
        int event_id PK
        text action
    }
```

## 3. Diccionario de datos

En «Clave»: PK primaria, FK foránea con su tabla, UK única. «Nulo» indica si se permite.

### app_user
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| user_id | INTEGER | PK | No | Identificador |
| display_name | TEXT | | No | Nombre visible |
| role | TEXT | | No | `SALES`, `TECHNICAL`, `APPROVER` |
| is_simulated | INTEGER | | No | 1 en la demo |

### customer
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| customer_id | INTEGER | PK | No | Identificador |
| name | TEXT | | No | Razón social |
| tax_id | TEXT | | Sí | Identificador fiscal; en la demo, un código que no imita un RUC válido |
| is_synthetic | INTEGER | | No | Dato de demostración |

### request
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| request_id | INTEGER | PK | No | Identificador |
| customer_id | INTEGER | FK customer | Sí | Nulo hasta identificar al cliente |
| channel | TEXT | | No | `EML`, `MANUAL` |
| subject | TEXT | | Sí | Asunto |
| sender | TEXT | | Sí | Dirección del remitente; nula en la carga manual |
| received_at | TEXT | | No | Fecha de recepción |
| content_hash | TEXT | UK | No | SHA-256 de remitente, asunto, fecha de envío, cuerpo y adjuntos; detecta duplicados |
| status | TEXT | | No | Estado de [02, §5](02-arquitectura.md) |
| is_synthetic | INTEGER | | No | Dato de demostración |

### document
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| document_id | INTEGER | PK | No | Identificador |
| request_id | INTEGER | FK request | No | Solicitud |
| kind | TEXT | | No | `EMAIL_BODY`, `PDF`, `XLSX`, `CSV`, `TXT` |
| filename | TEXT | | Sí | Nombre original |
| storage_path | TEXT | | No | Ruta del original, que es su huella. El del cuerpo es el `.eml` completo |
| sha256 | TEXT | | No | Huella del archivo |
| page_count | INTEGER | | Sí | Páginas u hojas |
| parse_status | TEXT | | No | `OK`, `PARTIAL`, `FAILED` |
| replaced_by | INTEGER | FK document | Sí | Copia que lo reemplaza; sus bloques dejan de contar |

### document_block
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| block_id | TEXT | PK | No | Identificador estable, por ejemplo `R1-D2-S1-R14` |
| document_id | INTEGER | FK document | No | Documento |
| page_no | INTEGER | | Sí | Página del PDF, desde 1 |
| sheet_name | TEXT | | Sí | Hoja de Excel |
| row_no | INTEGER | | Sí | Fila de Excel, o línea de CSV y TXT |
| bbox | TEXT | | Sí | Coordenadas en el PDF: x0, arriba, x1, abajo, en puntos desde la esquina superior izquierda |
| text | TEXT | | No | Texto del bloque, con el nombre de cada columna si es una fila |
| transcribed_by | INTEGER | FK app_user | Sí | Persona que lo escribió a la vista del original; nulo si lo leyó el programa |

### llm_call
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| llm_call_id | INTEGER | PK | No | Identificador |
| request_id | INTEGER | FK request | No | Solicitud |
| mode | TEXT | | No | `LIVE`, `RECORDED` |
| model | TEXT | | No | Modelo usado, o `HANDWRITTEN` si la grabación la escribió una persona |
| prompt_version | TEXT | | No | Versión del prompt |
| schema_version | TEXT | | No | Versión del contrato |
| input_hash | TEXT | | No | Clave de reutilización |
| input_tokens | INTEGER | | Sí | Informados por la API |
| cached_tokens | INTEGER | | Sí | Informados por la API |
| output_tokens | INTEGER | | Sí | Informados por la API |
| cost_usd_e6 | INTEGER | | Sí | Costo en millonésimos de USD; nulo en `RECORDED` |
| latency_ms | INTEGER | | Sí | Duración; nula en `RECORDED` |
| outcome | TEXT | | No | `OK`, `SCHEMA_ERROR`, `EVIDENCE_ERROR`, `API_ERROR` |
| called_at | TEXT | | Sí | Fecha y hora de la llamada; con ella se aplica el límite diario de gasto |
| cache_write_tokens | INTEGER | | Sí | Informados por la API; se cobran a otro precio |
| reasoning_tokens | INTEGER | | Sí | Informativo: ya están en `output_tokens` |
| response_text | TEXT | | Sí | Respuesta completa, para no pagar dos veces. Contiene texto del cliente y no se exporta |
| recorded_at | TEXT | | Sí | Fecha de la grabación; solo en `RECORDED` |

### request_line
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| line_id | INTEGER | PK | No | Identificador |
| request_id | INTEGER | FK request | No | Solicitud |
| line_no | INTEGER | | No | Orden visible |
| line_type | TEXT | | No | `PRODUCT`, `SERVICE` |
| category_code | TEXT | FK category | Sí | Familia; nula en servicios o sin reconocer |
| requirement_id | INTEGER | FK requirement | Sí | Requisito que originó un servicio |
| description_raw | TEXT | | No | Texto del cliente |
| source_ref | TEXT | | Sí | Referencia en la extracción; nula si la línea la originó una persona |
| quantity_raw | TEXT | | Sí | Cantidad tal como la escribió el cliente |
| quantity_e3 | INTEGER | | Sí | Cantidad en milésimos |
| uom_raw | TEXT | | Sí | Unidad tal como la escribió el cliente |
| uom | TEXT | | Sí | `EA`, `M`, `KG`, `M2`, `SERVICE` |

### requirement
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| requirement_id | INTEGER | PK | No | Identificador |
| request_id | INTEGER | FK request | No | Solicitud |
| nature | TEXT | | No | `SERVICE`, `CONSTRAINT`, `COMMERCIAL` |
| kind | TEXT | | No | `CERTIFICATE`, `TEST`, `COATING`, `TRANSPORT`, `STANDARD`, `DELIVERY`, `DISCOUNT_REQUEST`, `OTHER` |
| attribute_code | TEXT | FK attribute_def | Sí | Atributo que condiciona, si aplica |
| description_raw | TEXT | | No | Texto del cliente |
| block_id | TEXT | FK document_block | Sí | Evidencia; nula si la agrega una persona |
| billing | TEXT | | No | Cómo se atiende una condición que ningún atributo representa: `UNDECIDED`, `INCLUDED`, `CHARGED`, `NOT_APPLICABLE` |

### requirement_line
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| requirement_id | INTEGER | PK, FK requirement | No | Requisito |
| line_id | INTEGER | PK, FK request_line | No | Línea a la que aplica |

### line_attribute
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| line_attribute_id | INTEGER | PK | No | Identificador |
| line_id | INTEGER | FK request_line | No | Línea |
| attribute_code | TEXT | FK attribute_def | No | Atributo |
| raw_value | TEXT | | Sí | Valor literal |
| norm_value | TEXT | | Sí | Valor canónico; nulo si no se reconoce |
| source_type | TEXT | | No | `CUSTOMER_DOC`, `RULE`, `USER` |
| verification | TEXT | | No | `VERIFIED`, `INFERRED`, `PENDING` |
| rule_id | TEXT | | Sí | Regla de normalización aplicada |
| block_id | TEXT | FK document_block | Sí | Evidencia |
| quote | TEXT | | Sí | Cita literal |
| superseded_by | INTEGER | FK line_attribute | Sí | Corrección posterior; el original se conserva. Apunta a sí mismo si se retiró sin reemplazo |

### category
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| category_code | TEXT | PK | No | `VALVE`, `PIPE`, `FLANGE`, `ELBOW`, `TEE`, `REDUCER` |
| name_es | TEXT | | No | Nombre visible |

### attribute_def
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| attribute_code | TEXT | PK | No | Por ejemplo `nps`, `material`, `trim` |
| name_es | TEXT | | No | Nombre visible |
| data_type | TEXT | | No | `ENUM`, `NUMBER`, `TEXT` |
| description | TEXT | | No | Definición y formato canónico |

### category_attribute
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| category_code | TEXT | PK, FK category | No | Familia |
| attribute_code | TEXT | PK, FK attribute_def | No | Atributo |
| criticality | TEXT | | No | `CRITICAL`, `CONTROLLED`, `INFORMATIVE` |
| applies_when | TEXT | | Sí | Condición en JSON. `{"type": ["WN"]}`: solo se evalúa en bridas de cuello |

### size_designation
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| nps_value | TEXT | PK | No | Designación `NPS:4` |
| dn_value | TEXT | UK | No | Designación `DN:100` |
| status | TEXT | | No | `PROPOSED`, `APPROVED`, `RETIRED` |
| source_reference | TEXT | | No | Norma, edición y tabla |
| reviewed_by | INTEGER | FK app_user | Sí | Obligatorio si está aprobada |
| reviewed_at | TEXT | | Sí | Obligatorio si está aprobada |

### term_alias
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| alias_id | INTEGER | PK | No | Identificador |
| attribute_code | TEXT | FK attribute_def | No | Atributo |
| alias | TEXT | | No | Variante de escritura en minúsculas |
| canonical_value | TEXT | | No | Valor canónico con su sistema, por ejemplo `CLASS:150` |

### product
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| product_id | INTEGER | PK | No | Identificador |
| sku | TEXT | UK | No | Código interno |
| category_code | TEXT | FK category | No | Familia |
| description | TEXT | | No | Descripción comercial |
| brand | TEXT | | Sí | Marca; ficticia en la demo |
| uom | TEXT | | No | Unidad de venta |
| is_active | INTEGER | | No | Vigente en catálogo |
| is_synthetic | INTEGER | | No | Dato de demostración |

### product_attribute
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| product_id | INTEGER | PK, FK product | No | Producto |
| attribute_code | TEXT | PK, FK attribute_def | No | Atributo |
| value | TEXT | | No | Valor canónico; si se desconoce, la fila no existe |

### service
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| service_id | INTEGER | PK | No | Identificador |
| code | TEXT | UK | No | Código |
| name_es | TEXT | | No | Nombre |
| uom | TEXT | | No | Unidad de cobro |
| is_synthetic | INTEGER | | No | Dato de demostración |

### price
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| price_id | INTEGER | PK | No | Identificador |
| product_id | INTEGER | FK product | Sí | Exactamente uno de los dos |
| service_id | INTEGER | FK service | Sí | Exactamente uno de los dos |
| currency | TEXT | | No | `USD`, `PEN` |
| unit_price_e4 | INTEGER | | No | Precio sin IGV, mayor que cero |
| valid_from | TEXT | | No | Inicio de vigencia |
| valid_to | TEXT | | Sí | Fin de vigencia |
| source_label | TEXT | | No | Origen de la lista |

### stock
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| product_id | INTEGER | PK, FK product | No | Producto |
| warehouse | TEXT | PK | No | Almacén |
| quantity_e3 | INTEGER | | No | Existencia; ausencia de fila significa «desconocido», no cero |
| as_of | TEXT | | No | Fecha del dato |

### norm_equivalence
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| equivalence_id | INTEGER | PK | No | Identificador |
| attribute_code | TEXT | FK attribute_def | No | Atributo |
| requested_value | TEXT | | No | Valor pedido |
| offered_value | TEXT | | No | Valor ofrecido. La relación es dirigida |
| relation | TEXT | | No | `EQUIVALENT`, `NOT_EQUIVALENT` |
| conditions_json | TEXT | | Sí | Límites de aplicación: familia, NPS, producto |
| source_reference | TEXT | | No | Norma, edición y cláusula; nunca el texto copiado |
| status | TEXT | | No | `PROPOSED`, `APPROVED`, `RETIRED` |
| reviewed_by | INTEGER | FK app_user | Sí | Obligatorio si está aprobada |
| reviewed_at | TEXT | | Sí | Obligatorio si está aprobada |

### match_candidate
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| candidate_id | INTEGER | PK | No | Identificador |
| line_id | INTEGER | FK request_line | No | Línea |
| product_id | INTEGER | FK product | No | Producto |
| verdict | TEXT | | No | `EXACT`, `REVIEW_REQUIRED`, `INSUFFICIENT_DATA`, `INCOMPATIBLE` |
| rank | INTEGER | | No | Orden de presentación |
| engine_version | TEXT | | No | Versión de reglas |
| evaluated_at | TEXT | | No | Fecha |
| is_current | INTEGER | | No | 0 cuando hay una evaluación posterior |

### match_check
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| check_id | INTEGER | PK | No | Identificador |
| candidate_id | INTEGER | FK match_candidate | No | Candidato |
| attribute_code | TEXT | FK attribute_def | No | Atributo |
| requested_value | TEXT | | Sí | Pedido |
| offered_value | TEXT | | Sí | Ofrecido |
| result | TEXT | | No | `MATCH`, `EQUIVALENT`, `NOT_COMPARABLE`, `MISMATCH`, `UNKNOWN` |
| equivalence_id | INTEGER | FK norm_equivalence | Sí | Sustento |

### exception_case
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| exception_id | INTEGER | PK | No | Identificador |
| request_id | INTEGER | FK request | No | Solicitud |
| line_id | INTEGER | FK request_line | Sí | Nula si afecta a toda la solicitud |
| code | TEXT | | No | Código del catálogo de [07](07-excepciones-aprobacion.md) |
| is_blocking | INTEGER | | No | Impide aprobar |
| owner_role | TEXT | | No | Rol responsable |
| detail_json | TEXT | | No | Datos para resolverla |
| status | TEXT | | No | `OPEN`, `RESOLVED`, `DISMISSED` |
| opened_at | TEXT | | No | Apertura |
| resolved_at | TEXT | | Sí | Cierre |
| resolved_by | INTEGER | FK app_user | Sí | Responsable |
| resolution_note | TEXT | | Sí | Motivo; obligatorio al cerrar |

### line_decision
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| decision_id | INTEGER | PK | No | Identificador |
| line_id | INTEGER | FK request_line | No | Línea |
| decision_type | TEXT | | No | `SELECT_PRODUCT`, `ACCEPT_SUBSTITUTE`, `REJECT_CANDIDATE`, `SET_PRICE`, `SET_DISCOUNT`, `EXCLUDE` |
| candidate_id | INTEGER | FK match_candidate | Sí | Candidato afectado |
| unit_price_e4 | INTEGER | | Sí | Solo en `SET_PRICE` |
| discount_bp | INTEGER | | Sí | Solo en `SET_DISCOUNT` |
| justification | TEXT | | No | Motivo |
| decided_by | INTEGER | FK app_user | No | Autor |
| decided_at | TEXT | | No | Fecha |
| voided_at | TEXT | | Sí | Cuándo dejó de tener efecto, por otra decisión o por un cambio de datos |

### exclusion_proposal
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| proposal_id | INTEGER | PK | No | Identificador |
| line_id | INTEGER | FK request_line | No | Línea |
| justification | TEXT | | No | Motivo |
| proposed_by | INTEGER | FK app_user | No | Autor |
| proposed_at | TEXT | | No | Fecha |
| closed_at | TEXT | | Sí | Nulo mientras esté pendiente |

Petición al aprobador. Se cierra cuando decide; la decisión está en `line_decision` o en la auditoría. Solo puede haber una abierta por línea.

### global_discount
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| global_discount_id | INTEGER | PK | No | Identificador; vale el más reciente |
| request_id | INTEGER | FK request | No | Solicitud |
| discount_bp | INTEGER | | No | Descuento sobre el subtotal |
| justification | TEXT | | No | Motivo |
| decided_by | INTEGER | FK app_user | No | Autor |
| decided_at | TEXT | | No | Fecha |

### discount_policy
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| role | TEXT | PK | No | Rol |
| max_line_bp | INTEGER | | No | Límite por línea |
| max_global_bp | INTEGER | | No | Límite global |

### tax_rate
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| tax_rate_id | INTEGER | PK | No | Identificador |
| igv_bp | INTEGER | | No | Parte IGV |
| ipm_bp | INTEGER | | No | Parte IPM |
| valid_from | TEXT | | No | Inicio |
| valid_to | TEXT | | Sí | Fin |
| source_reference | TEXT | | No | Base legal o página oficial |

### issuer
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| issuer_id | INTEGER | PK | No | Siempre 1: hay una sola empresa |
| name | TEXT | | No | Nombre o razón social |
| tax_id | TEXT | | Sí | RUC, 11 cifras |
| address | TEXT | | Sí | Dirección |
| contact | TEXT | | Sí | Teléfono, correo o página web |

Empresa que cotiza. La demostración no la usa.

### quote
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| quote_id | INTEGER | PK | No | Identificador |
| quote_number | TEXT | UK con version | No | Número visible |
| version | INTEGER | UK con quote_number | No | Desde 1 |
| request_id | INTEGER | FK request | No | Solicitud |
| status | TEXT | | No | `DRAFT`, `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `SUPERSEDED` |
| customer_name | TEXT | | Sí | Copia congelada; obligatoria para aprobar |
| issuer_json | TEXT | | Sí | Copia congelada de `issuer` |
| currency | TEXT | | No | Moneda única |
| issue_date | TEXT | | No | Fecha que determina la tasa |
| valid_until | TEXT | | No | Vigencia de la oferta |
| subtotal_minor | INTEGER | | No | Suma de netos |
| global_discount_bp | INTEGER | | No | Descuento global |
| global_discount_minor | INTEGER | | No | Importe |
| taxable_minor | INTEGER | | No | Base imponible |
| tax_rate_id | INTEGER | FK tax_rate | No | Tasa aplicada |
| tax_minor | INTEGER | | No | IGV más IPM |
| total_minor | INTEGER | | No | Total |
| approved_by | INTEGER | FK app_user | Sí | Aprobador |
| approved_at | TEXT | | Sí | Fecha |
| payload_sha256 | TEXT | | Sí | Huella del contenido aprobado |

### quote_line
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| quote_line_id | INTEGER | PK | No | Identificador |
| quote_id | INTEGER | FK quote | No | Cotización |
| line_id | INTEGER | FK request_line | No | Línea de origen |
| decision_id | INTEGER | FK line_decision | Sí | Decisión que la sustenta; nula si se eligió el único exacto |
| candidate_id | INTEGER | FK match_candidate | Sí | Candidato cotizado; nulo en servicios y líneas no cotizadas |
| status | TEXT | | No | `QUOTED`, `NOT_QUOTED` |
| description | TEXT | | No | Copia congelada: lo que ofrecemos |
| customer_description | TEXT | | Sí | Lo que pidió el cliente, tal como lo escribió; nulo en cotizaciones anteriores a este dato |
| quantity_e3 | INTEGER | | Sí | Cantidad; nula solo en `NOT_QUOTED` |
| uom | TEXT | | Sí | Unidad; nula solo en `NOT_QUOTED` |
| unit_price_e4 | INTEGER | | Sí | Nulo si no se cotiza |
| price_origin | TEXT | | Sí | `PRICE_LIST`, `MANUAL` |
| gross_minor | INTEGER | | Sí | Bruto |
| discount_bp | INTEGER | | No | Descuento de línea |
| discount_minor | INTEGER | | Sí | Importe |
| net_minor | INTEGER | | Sí | Neto |
| note | TEXT | | Sí | Observación; obligatoria en `NOT_QUOTED` |

### audit_event
| Campo | Tipo | Clave | Nulo | Descripción |
|---|---|---|---|---|
| event_id | INTEGER | PK | No | Identificador |
| occurred_at | TEXT | | No | Fecha |
| actor_type | TEXT | | No | `USER`, `SYSTEM`, `MODEL` |
| user_id | INTEGER | FK app_user | Sí | Si el actor es una persona |
| entity | TEXT | | No | Tabla afectada |
| entity_id | TEXT | | No | Registro afectado |
| action | TEXT | | No | Acción |
| before_json | TEXT | | Sí | Estado previo |
| after_json | TEXT | | Sí | Estado posterior |

## 4. Reglas que garantiza la base

| Regla | Mecanismo |
|---|---|
| `audit_event` solo admite inserciones | Disparadores que rechazan `UPDATE` y `DELETE` |
| Una cotización aprobada no cambia, salvo a `SUPERSEDED` | Disparador sobre `quote` y `quote_line` |
| Un precio pertenece a un producto o a un servicio, no a ambos | `CHECK` |
| Cada solicitud tiene como máximo una versión aprobada, y cada atributo de línea un solo valor vigente | Índices únicos parciales |
| Una equivalencia aprobada tiene revisor, fecha y fuente | `CHECK` |
| Las vigencias de precios y tasas no se superponen | Consulta `validity_overlaps.sql`, que debe dar cero filas; se ejecuta al cargar |
| Los valores del catálogo pertenecen al vocabulario | Consulta `unknown_catalog_values.sql`, igual que la anterior |

Los disparadores protegen contra errores de la aplicación, no contra alguien con acceso directo al archivo.

## 5. Modelo para Power BI

Un CSV por tabla, generado con las consultas de [`analytics/queries`](../src/pipequote/analytics/queries/), sin textos de clientes: ni asuntos, remitentes, descripciones, citas, motivos ni RUC. Del cliente solo sale el nombre.

| Tabla | Una fila por | Qué mide |
|---|---|---|
| `fact_request` | Solicitud | Estado y minutos hasta la primera aprobación |
| `fact_line` | Línea de solicitud | Dictamen, familia, resultado, si intervino una persona y si corrigió datos |
| `fact_exception` | Excepción | Causa, estado y minutos hasta resolver |
| `fact_quote` | Versión de cotización | Importes, moneda y estado |
| `fact_llm_call` | Llamada | Tokens, costo, latencia y resultado; solo `LIVE` |
| `dim_date`, `dim_customer`, `dim_category`, `dim_exception` | Valor de dimensión | Atributos descriptivos; `dim_exception` lleva el rol responsable |
| `control` | Total | El mismo total que una medida, calculado por SQL sobre las tablas originales |
| `about` | Una sola | Rótulo de todas las páginas |

`fact_request` no estaba en el diseño inicial: sin ella, las solicitudes sin líneas desaparecían del recuento, y el tiempo hasta aprobar se repetía en cada versión.

Cada tabla de hechos se relaciona solo con las dimensiones. Las fechas son las de Lima. Los importes llegan con dos decimales exactos y se cargan como decimal fijo. **Las monedas no se suman:** si hay más de una, la medida queda vacía hasta que se elija.

Páginas: **Operación** (volumen, estados, tiempos), **Excepciones** (causas y demora), **Comercial** (importes y descuentos), **IA** (costo, datos rechazados, correcciones) y **Comprobación**, oculta para el lector, que compara cada medida con `control`.

El rótulo depende de los datos: «Datos sintéticos», o «Incluye solicitudes reales · No publicar» si hay alguna.
