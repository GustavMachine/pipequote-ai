# 04. Contratos JSON entre módulos

Entregable 6. Vuelve al [documento de revisión](00-revision.md).

Los ejemplos siguen un mismo caso ficticio, el escenario S01: una solicitud con válvula, brida y tubería, más pintura y transporte. Todos los precios son sintéticos.

## 1. Reglas comunes

- Cada contrato será un modelo Pydantic v2 con `extra="forbid"`: un campo desconocido es un error.
- Todos llevan `contract` y `version`. Desde la primera publicación (F8), un cambio incompatible subirá la versión mayor; hasta entonces los contratos pueden cambiar sin hacerlo. CI compara el esquema generado con el versionado.
- Los importes y cantidades son enteros en las unidades de [03, §1](03-modelo-datos.md). No hay decimales en JSON.
- Un valor ausente es `null`. No se usan `""`, `0`, `"N/A"` ni valores por defecto.
- Los valores canónicos llevan su sistema: `CLASS:150` y `PN:16` nunca se confunden con un simple número.

| Contrato | De | A |
|---|---|---|
| `IngestedRequest` | M01 | M02 |
| `DocumentBlocks` | M02 | M03 |
| `ExtractionResult` | M03 | M04 |
| `NormalizedRequest` | M04 | M05, M06 |
| `CandidateSet` | M05 | M06 |
| `CompatibilityReport` | M06 | M07 |
| `ReviewDecision` | M07, M12 | M08 |
| `PricedQuote` | M08 | M09 |
| `AuditEvent` | Todos | M10 |

## 2. IngestedRequest

```json
{
  "version": "1.0",
  "contract": "IngestedRequest",
  "request_id": 1,
  "channel": "EML",
  "subject": "Solicitud de cotización - línea de agua de servicio",
  "sender": "compras@cliente-demo.example",
  "received_at": "2026-12-18T14:05:00Z",
  "content_hash": "4ceb1a0586176a691ca65b1627725a3d6223d6288521f7fea6d564db1fe6a953",
  "documents": [
    {"document_id": 1, "kind": "EMAIL_BODY", "filename": null, "sha256": "94fce6612c47b89fa948a9f80e0f22010e7d54597798e5606908932700611431", "size_bytes": 8367},
    {"document_id": 2, "kind": "XLSX", "filename": "lista_materiales.xlsx", "sha256": "4449fc711b78f277b1bd16b1023a06a773c8d795d4d944b755b04a0cacbdd029", "size_bytes": 5532}
  ],
  "rejected_files": [],
  "is_synthetic": true
}
```

## 3. DocumentBlocks

```json
{
  "version": "1.0",
  "contract": "DocumentBlocks",
  "request_id": 1,
  "documents": [
    {"document_id": 1, "status": "OK", "page_count": 1},
    {"document_id": 2, "status": "OK", "page_count": 1}
  ],
  "blocks": [
    {"block_id": "R1-D1-P1-B01", "document_id": 1, "location": {"page_no": 1, "sheet_name": null, "row_no": null, "bbox": null}, "text": "Estimados: agradeceremos cotizar los materiales de la lista adjunta.", "transcribed_by": null},
    {"block_id": "R1-D1-P1-B02", "document_id": 1, "location": {"page_no": 1, "sheet_name": null, "row_no": null, "bbox": null}, "text": "Todas las bridas deben incluir certificado EN 10204 3.1. Incluir pintura epóxica para la tubería y transporte a obra.", "transcribed_by": null},
    {"block_id": "R1-D1-P1-B03", "document_id": 1, "location": {"page_no": 1, "sheet_name": null, "row_no": null, "bbox": null}, "text": "Saludos,\nCompras\nMinera Cerro Ficticio", "transcribed_by": null},
    {"block_id": "R1-D2-S1-R01", "document_id": 2, "location": {"page_no": null, "sheet_name": "Materiales", "row_no": 1, "bbox": null}, "text": "Item | Descripción | Cant. | Und.", "transcribed_by": null},
    {"block_id": "R1-D2-S1-R02", "document_id": 2, "location": {"page_no": null, "sheet_name": "Materiales", "row_no": 2, "bbox": null}, "text": "Item: 1 | Descripción: Válvula compuerta 4\" CL150 RF A216 WCB API 600 | Cant.: 6 | Und.: und", "transcribed_by": null},
    {"block_id": "R1-D2-S1-R03", "document_id": 2, "location": {"page_no": null, "sheet_name": "Materiales", "row_no": 3, "bbox": null}, "text": "Item: 2 | Descripción: Brida WN 4\" CL150 RF SCH 40 A105 B16.5 | Cant.: 12 | Und.: und", "transcribed_by": null},
    {"block_id": "R1-D2-S1-R04", "document_id": 2, "location": {"page_no": null, "sheet_name": "Materiales", "row_no": 4, "bbox": null}, "text": "Item: 3 | Descripción: Tubo 4\" STD A106 Gr.B sin costura B36.10M | Cant.: 60 | Und.: m", "transcribed_by": null}
  ],
  "warnings": []
}
```

Cómo se forma un bloque:

| Origen | Un bloque es | Identificador |
|---|---|---|
| Cuerpo del correo | Un párrafo, o una fila si el correo trae una tabla | `R1-D1-P1-B02` |
| PDF | Un párrafo o una fila de tabla, con coordenadas | `R1-D3-P2-B05` |
| Excel | Una fila con contenido | `R1-D2-S1-R04`: hoja 1, fila 4 |
| CSV y TXT | Una fila o un párrafo | `R1-D4-R07`: línea 7 |
| Texto transcrito por una persona | Una línea | `R1-D3-T01` |

- Las filas llevan el nombre de su columna cuando el encabezado se reconoce; si no, su letra. Un encabezado mal supuesto falsearía todas las filas.
- Los números se dan con su valor guardado, no como los muestra Excel: `1.2` con formato `0.000` se ve «1.200» y se lee `1.2`.
- Una celda unida en vertical no se repite. Las demás filas dicen «[unida con C2]»: repetir una cantidad la multiplicaría.
- `documents` dice cómo terminó cada lectura y `warnings` lo que no se pudo leer. `rejected_files` recoge lo que ni siquiera se abrió.

## 4. ExtractionResult

Es el único contrato que produce el modelo. Contiene **valores literales**, sin normalizar. El campo `evidence` es obligatorio en cada dato.

```json
{
  "contract": "ExtractionResult",
  "version": "1.0",
  "request_id": 1,
  "items": [
    {
      "item_ref": "I2",
      "category": "FLANGE",
      "description_raw": "Brida WN 4\" CL150 RF SCH 40 A105 B16.5",
      "quantity_raw": {"value": "12", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "Cant.: 12"}},
      "uom_raw": {"value": "und", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "Und.: und"}},
      "attributes": [
        {"code": "type", "value_raw": "WN", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "Brida WN"}},
        {"code": "nps", "value_raw": "4\"", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "4\""}},
        {"code": "class", "value_raw": "CL150", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "CL150"}},
        {"code": "face", "value_raw": "RF", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "RF"}},
        {"code": "schedule", "value_raw": "SCH 40", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "SCH 40"}},
        {"code": "material", "value_raw": "A105", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "A105"}},
        {"code": "dim_std", "value_raw": "B16.5", "evidence": {"block_id": "R1-D2-S1-R03", "quote": "B16.5"}}
      ]
    }
  ],
  "requirements": [
    {
      "requirement_ref": "Q1",
      "nature": "CONSTRAINT",
      "kind": "CERTIFICATE",
      "value_raw": "EN 10204 3.1",
      "scope": {"type": "CATEGORY", "categories": ["FLANGE"], "item_refs": []},
      "evidence": {"block_id": "R1-D1-P1-B02", "quote": "Todas las bridas deben incluir certificado EN 10204 3.1"}
    },
    {
      "requirement_ref": "Q2",
      "nature": "SERVICE",
      "kind": "COATING",
      "value_raw": "pintura epóxica",
      "scope": {"type": "CATEGORY", "categories": ["PIPE"], "item_refs": []},
      "evidence": {"block_id": "R1-D1-P1-B02", "quote": "Incluir pintura epóxica para la tubería"}
    },
    {
      "requirement_ref": "Q3",
      "nature": "SERVICE",
      "kind": "TRANSPORT",
      "value_raw": "transporte a obra",
      "scope": {"type": "ALL", "categories": [], "item_refs": []},
      "evidence": {"block_id": "R1-D1-P1-B02", "quote": "transporte a obra"}
    }
  ],
  "unparsed_fragments": []
}
```

El ejemplo muestra una sola partida; el resultado real incluye las tres. El esquema que se envía al modelo no incluye precios, descuentos aplicables, aprobaciones ni nivel de confianza.

## 5. NormalizedRequest

```json
{
  "contract": "NormalizedRequest",
  "version": "1.0",
  "request_id": 1,
  "ruleset_version": "norm-1.0",
  "lines": [
    {
      "line_id": 3,
      "source_ref": "I3",
      "line_type": "PRODUCT",
      "category_code": "PIPE",
      "description_raw": "Tubo 4\" STD A106 Gr.B sin costura B36.10M",
      "quantity_raw": "60",
      "quantity_e3": 60000,
      "uom_raw": "m",
      "uom": "M",
      "attributes": [
        {"code": "nps", "raw_value": "4\"", "norm_value": "NPS:4", "source_type": "CUSTOMER_DOC", "verification": "VERIFIED", "rule_id": "SIZE", "block_id": "R1-D2-S1-R04", "quote": "4\""},
        {"code": "schedule", "raw_value": "STD", "norm_value": "WALL:STD", "source_type": "CUSTOMER_DOC", "verification": "VERIFIED", "rule_id": "ALIAS", "block_id": "R1-D2-S1-R04", "quote": "STD"},
        {"code": "material", "raw_value": "A106 Gr.B", "norm_value": "ASTM:A106-B", "source_type": "CUSTOMER_DOC", "verification": "VERIFIED", "rule_id": "ALIAS", "block_id": "R1-D2-S1-R04", "quote": "A106 Gr.B"},
        {"code": "manufacture", "raw_value": "sin costura", "norm_value": "SEAMLESS", "source_type": "CUSTOMER_DOC", "verification": "VERIFIED", "rule_id": "ALIAS", "block_id": "R1-D2-S1-R04", "quote": "sin costura"},
        {"code": "dim_std", "raw_value": "B36.10M", "norm_value": "ASME:B36.10M", "source_type": "CUSTOMER_DOC", "verification": "VERIFIED", "rule_id": "ALIAS", "block_id": "R1-D2-S1-R04", "quote": "B36.10M"}
      ]
    }
  ],
  "missing": [
    {"line_id": 1, "attribute_code": "trim", "criticality": "CRITICAL"}
  ],
  "conflicts": [],
  "requirements": [
    {"requirement_ref": "Q1", "nature": "CONSTRAINT", "kind": "CERTIFICATE", "value_raw": "EN 10204 3.1", "block_id": "R1-D1-P1-B02", "line_ids": [2], "attribute_code": "certificate"}
  ]
}
```

`requirements` conserva cada requisito con las líneas a las que aplica. Si `attribute_code` es nulo en una restricción, ningún atributo la representa y el motor abre `REQUIREMENT_UNMET`.

Un conflicto conserva todas las versiones y sus fuentes: `{"line_id": 2, "attribute_code": "class", "values": [{"norm_value": "CLASS:150", "block_id": "..."}, {"norm_value": "CLASS:300", "block_id": "..."}]}`.

## 6. CandidateSet

```json
{
  "contract": "CandidateSet",
  "version": "1.0",
  "line_id": 3,
  "search": {"strategy": "ATTRIBUTES", "filters": {"category_code": "PIPE", "nps": "NPS:4"}, "limit": 50, "truncated": false},
  "candidates": [
    {
      "product_id": 210,
      "sku": "DEMO-PIPE-4-S40-A106B",
      "description": "Tubo NPS 4 SCH 40 A106-B sin costura",
      "uom": "M",
      "attributes": {"nps": "NPS:4", "schedule": "SCH:40", "material": "ASTM:A106-B", "manufacture": "SEAMLESS", "dim_std": "ASME:B36.10M"},
      "price": {"status": "VALID", "currency": "USD", "unit_price_e4": 247500, "valid_to": "2027-01-31"},
      "stock": {"status": "KNOWN", "quantity_e3": 180000, "as_of": "2026-12-17T23:00:00Z"},
      "is_synthetic": true
    }
  ]
}
```

`price.status` admite `VALID`, `EXPIRED` y `MISSING`. `stock.status` admite `KNOWN`, `STALE` y `UNKNOWN`.

## 7. CompatibilityReport

```json
{
  "contract": "CompatibilityReport",
  "version": "1.0",
  "line_id": 3,
  "engine_version": "compat-1.0",
  "results": [
    {
      "product_id": 210,
      "verdict": "REVIEW_REQUIRED",
      "rank": 1,
      "checks": [
        {"attribute_code": "nps", "criticality": "CRITICAL", "requested": "NPS:4", "offered": "NPS:4", "result": "MATCH", "equivalence_id": null},
        {"attribute_code": "schedule", "criticality": "CRITICAL", "requested": "WALL:STD", "offered": "SCH:40", "result": "NOT_COMPARABLE", "equivalence_id": null},
        {"attribute_code": "material", "criticality": "CRITICAL", "requested": "ASTM:A106-B", "offered": "ASTM:A106-B", "result": "MATCH", "equivalence_id": null},
        {"attribute_code": "manufacture", "criticality": "CRITICAL", "requested": "SEAMLESS", "offered": "SEAMLESS", "result": "MATCH", "equivalence_id": null},
        {"attribute_code": "dim_std", "criticality": "CRITICAL", "requested": "ASME:B36.10M", "offered": "ASME:B36.10M", "result": "MATCH", "equivalence_id": null}
      ],
      "reasons": ["schedule: designaciones de sistemas distintos sin equivalencia aprobada"]
    }
  ],
  "exceptions": [
    {"code": "TECHNICAL_REVIEW", "is_blocking": true, "owner_role": "TECHNICAL"}
  ]
}
```

## 8. ReviewDecision

```json
{
  "contract": "ReviewDecision",
  "version": "1.0",
  "request_id": 1,
  "line_id": 3,
  "decision_type": "ACCEPT_SUBSTITUTE",
  "candidate_id": 31,
  "unit_price_e4": null,
  "discount_bp": null,
  "justification": "Espesor STD y SCH 40 revisado para NPS 4 en la norma dimensional.",
  "resolves_exceptions": [12],
  "decided_by": 2,
  "decided_at": "2026-12-18T15:10:00Z"
}
```

`decided_by` siempre es una persona. El contrato no admite un actor de tipo modelo o sistema.

## 9. PricedQuote

La válvula queda sin cotizar: faltaba el trim y quien aprueba la excluyó con un motivo. `issuer` es la empresa que cotiza (`name`, `tax_id`, `address`, `contact`); la demostración no lo usa.

```json
{
  "contract": "PricedQuote",
  "version": "1.0",
  "quote_number": "DEMO-2026-0001",
  "quote_version": 1,
  "issuer": null,
  "customer_name": "Minera Cerro Ficticio",
  "currency": "USD",
  "issue_date": "2026-12-18",
  "valid_until": "2026-12-28",
  "lines": [
    {"line_id": 1, "line_no": 1, "status": "NOT_QUOTED", "description": "Válvula compuerta NPS 4 Class 150", "customer_description": "Válvula compuerta 4\" CL150 RF A216 WCB API 600", "quantity_e3": 6000, "uom": "EA", "unit_price_e4": null, "price_origin": null, "gross_minor": null, "discount_bp": 0, "discount_minor": null, "net_minor": null, "note": "Pendiente: material del trim"},
    {"line_id": 2, "line_no": 2, "status": "QUOTED", "description": "Brida WN NPS 4 Class 150 RF SCH 40 A105", "customer_description": "Brida WN 4\" CL150 RF SCH 40 A105 B16.5", "quantity_e3": 12000, "uom": "EA", "unit_price_e4": 385000, "price_origin": "PRICE_LIST", "gross_minor": 46200, "discount_bp": 0, "discount_minor": 0, "net_minor": 46200, "note": null},
    {"line_id": 3, "line_no": 3, "status": "QUOTED", "description": "Tubo NPS 4 SCH 40 A106-B sin costura", "customer_description": "Tubo 4\" STD A106 Gr.B sin costura B36.10M", "quantity_e3": 60000, "uom": "M", "unit_price_e4": 247500, "price_origin": "PRICE_LIST", "gross_minor": 148500, "discount_bp": 500, "discount_minor": 7425, "net_minor": 141075, "note": "Alternativa aceptada: Schedule o espesor: pedido STD, ofrecido SCH 40"},
    {"line_id": 4, "line_no": 4, "status": "QUOTED", "description": "Pintura epóxica de tubería", "customer_description": "pintura epóxica", "quantity_e3": 1000, "uom": "SERVICE", "unit_price_e4": 3800000, "price_origin": "MANUAL", "gross_minor": 38000, "discount_bp": 0, "discount_minor": 0, "net_minor": 38000, "note": null},
    {"line_id": 5, "line_no": 5, "status": "QUOTED", "description": "Transporte a obra", "customer_description": "transporte a obra", "quantity_e3": 1000, "uom": "SERVICE", "unit_price_e4": 2500000, "price_origin": "MANUAL", "gross_minor": 25000, "discount_bp": 0, "discount_minor": 0, "net_minor": 25000, "note": null}
  ],
  "subtotal_minor": 250275,
  "global_discount_bp": 200,
  "global_discount_minor": 5006,
  "taxable_minor": 245269,
  "tax": {"igv_bp": 1550, "ipm_bp": 250, "tax_minor": 44148, "ipm_minor": 6132, "igv_minor": 38016},
  "total_minor": 289417,
  "is_synthetic": true
}
```

En lectura comercial: subtotal 2 502.75, descuento 50.06, base 2 452.69, IGV 441.48 y total **USD 2 894.17**.

## 10. AuditEvent

```json
{
  "contract": "AuditEvent",
  "version": "1.0",
  "occurred_at": "2026-12-18T15:10:00Z",
  "actor_type": "USER",
  "user_id": 2,
  "entity": "line_decision",
  "entity_id": "45",
  "action": "ACCEPT_SUBSTITUTE",
  "before": null,
  "after": {"line_id": 3, "candidate_id": 31}
}
```
