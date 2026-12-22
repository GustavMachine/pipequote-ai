-- Esquema inicial. Referencia: docs/03-modelo-datos.md
-- Unidades: _minor = centésimos, _e3 = milésimos, _e4 = diezmilésimos, _bp = puntos básicos.

-- Personas y solicitudes ------------------------------------------------------------------------

CREATE TABLE app_user (
    user_id      INTEGER PRIMARY KEY,
    display_name TEXT    NOT NULL,
    role         TEXT    NOT NULL CHECK (role IN ('SALES', 'TECHNICAL', 'APPROVER')),
    is_simulated INTEGER NOT NULL CHECK (is_simulated IN (0, 1))
) STRICT;

CREATE TABLE customer (
    customer_id  INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,
    tax_id       TEXT,
    is_synthetic INTEGER NOT NULL CHECK (is_synthetic IN (0, 1))
) STRICT;

CREATE TABLE request (
    request_id   INTEGER PRIMARY KEY,
    customer_id  INTEGER REFERENCES customer (customer_id),
    channel      TEXT    NOT NULL CHECK (channel IN ('EML', 'MANUAL')),
    subject      TEXT,
    received_at  TEXT    NOT NULL,
    content_hash TEXT    NOT NULL UNIQUE,
    status       TEXT    NOT NULL CHECK (status IN (
        'RECEIVED', 'PARSED', 'MANUAL_ENTRY', 'EXTRACTED', 'IN_REVIEW', 'READY', 'QUOTED', 'FAILED'
    )),
    is_synthetic INTEGER NOT NULL CHECK (is_synthetic IN (0, 1))
) STRICT;

CREATE TABLE document (
    document_id  INTEGER PRIMARY KEY,
    request_id   INTEGER NOT NULL REFERENCES request (request_id),
    kind         TEXT    NOT NULL CHECK (kind IN ('EMAIL_BODY', 'PDF', 'XLSX', 'CSV', 'TXT')),
    filename     TEXT,
    storage_path TEXT    NOT NULL,
    sha256       TEXT    NOT NULL,
    page_count   INTEGER CHECK (page_count >= 0),
    parse_status TEXT    NOT NULL CHECK (parse_status IN ('OK', 'PARTIAL', 'FAILED'))
) STRICT;

CREATE TABLE document_block (
    block_id    TEXT    NOT NULL PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES document (document_id),
    page_no     INTEGER CHECK (page_no > 0),
    sheet_name  TEXT,
    row_no      INTEGER CHECK (row_no > 0),
    bbox        TEXT,
    text        TEXT    NOT NULL
) STRICT;

CREATE TABLE llm_call (
    llm_call_id    INTEGER PRIMARY KEY,
    request_id     INTEGER NOT NULL REFERENCES request (request_id),
    mode           TEXT    NOT NULL CHECK (mode IN ('LIVE', 'RECORDED')),
    model          TEXT    NOT NULL,
    prompt_version TEXT    NOT NULL,
    schema_version TEXT    NOT NULL,
    input_hash     TEXT    NOT NULL,
    input_tokens   INTEGER CHECK (input_tokens >= 0),
    cached_tokens  INTEGER CHECK (cached_tokens >= 0),
    output_tokens  INTEGER CHECK (output_tokens >= 0),
    cost_usd_e6    INTEGER CHECK (cost_usd_e6 >= 0),
    latency_ms     INTEGER CHECK (latency_ms >= 0),
    outcome        TEXT    NOT NULL CHECK (
        outcome IN ('OK', 'SCHEMA_ERROR', 'EVIDENCE_ERROR', 'API_ERROR')
    ),
    -- Una respuesta grabada no puede aparentar costo ni velocidad reales.
    CHECK (mode = 'LIVE' OR (cost_usd_e6 IS NULL AND latency_ms IS NULL))
) STRICT;

-- Vocabulario y catálogo ------------------------------------------------------------------------

CREATE TABLE category (
    category_code TEXT NOT NULL PRIMARY KEY,
    name_es       TEXT NOT NULL
) STRICT;

CREATE TABLE attribute_def (
    attribute_code TEXT NOT NULL PRIMARY KEY,
    name_es        TEXT NOT NULL,
    data_type      TEXT NOT NULL CHECK (data_type IN ('ENUM', 'NUMBER', 'TEXT')),
    description    TEXT NOT NULL
) STRICT;

CREATE TABLE category_attribute (
    category_code  TEXT NOT NULL REFERENCES category (category_code),
    attribute_code TEXT NOT NULL REFERENCES attribute_def (attribute_code),
    criticality    TEXT NOT NULL CHECK (criticality IN ('CRITICAL', 'CONTROLLED', 'INFORMATIVE')),
    PRIMARY KEY (category_code, attribute_code)
) STRICT;

CREATE TABLE term_alias (
    alias_id        INTEGER PRIMARY KEY,
    attribute_code  TEXT NOT NULL REFERENCES attribute_def (attribute_code),
    alias           TEXT NOT NULL,
    canonical_value TEXT NOT NULL,
    UNIQUE (attribute_code, alias)
) STRICT;

CREATE TABLE product (
    product_id    INTEGER PRIMARY KEY,
    sku           TEXT    NOT NULL UNIQUE,
    category_code TEXT    NOT NULL REFERENCES category (category_code),
    description   TEXT    NOT NULL,
    brand         TEXT,
    uom           TEXT    NOT NULL CHECK (uom IN ('EA', 'M', 'KG', 'M2', 'SERVICE')),
    is_active     INTEGER NOT NULL CHECK (is_active IN (0, 1)),
    is_synthetic  INTEGER NOT NULL CHECK (is_synthetic IN (0, 1))
) STRICT;

CREATE TABLE product_attribute (
    product_id     INTEGER NOT NULL REFERENCES product (product_id),
    attribute_code TEXT    NOT NULL REFERENCES attribute_def (attribute_code),
    value          TEXT    NOT NULL,
    PRIMARY KEY (product_id, attribute_code)
) STRICT;

CREATE TABLE service (
    service_id   INTEGER PRIMARY KEY,
    code         TEXT    NOT NULL UNIQUE,
    name_es      TEXT    NOT NULL,
    uom          TEXT    NOT NULL CHECK (uom IN ('EA', 'M', 'KG', 'M2', 'SERVICE')),
    is_synthetic INTEGER NOT NULL CHECK (is_synthetic IN (0, 1))
) STRICT;

CREATE TABLE price (
    price_id      INTEGER PRIMARY KEY,
    product_id    INTEGER REFERENCES product (product_id),
    service_id    INTEGER REFERENCES service (service_id),
    currency      TEXT    NOT NULL CHECK (currency IN ('USD', 'PEN')),
    unit_price_e4 INTEGER NOT NULL CHECK (unit_price_e4 > 0),
    valid_from    TEXT    NOT NULL,
    valid_to      TEXT    CHECK (valid_to >= valid_from),
    source_label  TEXT    NOT NULL,
    CHECK ((product_id IS NULL) <> (service_id IS NULL))
) STRICT;

CREATE TABLE stock (
    product_id  INTEGER NOT NULL REFERENCES product (product_id),
    warehouse   TEXT    NOT NULL,
    quantity_e3 INTEGER NOT NULL CHECK (quantity_e3 >= 0),
    as_of       TEXT    NOT NULL,
    PRIMARY KEY (product_id, warehouse)
) STRICT;

CREATE TABLE norm_equivalence (
    equivalence_id   INTEGER PRIMARY KEY,
    attribute_code   TEXT NOT NULL REFERENCES attribute_def (attribute_code),
    requested_value  TEXT NOT NULL,
    offered_value    TEXT NOT NULL,
    relation         TEXT NOT NULL CHECK (relation IN ('EQUIVALENT', 'NOT_EQUIVALENT')),
    conditions_json  TEXT CHECK (json_valid(conditions_json)),
    source_reference TEXT NOT NULL CHECK (trim(source_reference) <> ''),
    status           TEXT NOT NULL CHECK (status IN ('PROPOSED', 'APPROVED', 'RETIRED')),
    reviewed_by      INTEGER REFERENCES app_user (user_id),
    reviewed_at      TEXT,
    CHECK (requested_value <> offered_value),
    CHECK (status <> 'APPROVED' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
) STRICT;

-- Contenido interpretado ------------------------------------------------------------------------

CREATE TABLE requirement (
    requirement_id  INTEGER PRIMARY KEY,
    request_id      INTEGER NOT NULL REFERENCES request (request_id),
    nature          TEXT    NOT NULL CHECK (nature IN ('SERVICE', 'CONSTRAINT', 'COMMERCIAL')),
    kind            TEXT    NOT NULL CHECK (kind IN (
        'CERTIFICATE', 'TEST', 'COATING', 'TRANSPORT', 'STANDARD', 'DELIVERY',
        'DISCOUNT_REQUEST', 'OTHER'
    )),
    attribute_code  TEXT    REFERENCES attribute_def (attribute_code),
    description_raw TEXT    NOT NULL,
    block_id        TEXT    REFERENCES document_block (block_id),
    billing         TEXT    NOT NULL CHECK (
        billing IN ('UNDECIDED', 'INCLUDED', 'CHARGED', 'NOT_APPLICABLE')
    )
) STRICT;

CREATE TABLE request_line (
    line_id         INTEGER PRIMARY KEY,
    request_id      INTEGER NOT NULL REFERENCES request (request_id),
    line_no         INTEGER NOT NULL CHECK (line_no > 0),
    line_type       TEXT    NOT NULL CHECK (line_type IN ('PRODUCT', 'SERVICE')),
    category_code   TEXT    REFERENCES category (category_code),
    requirement_id  INTEGER REFERENCES requirement (requirement_id),
    description_raw TEXT    NOT NULL,
    quantity_e3     INTEGER CHECK (quantity_e3 > 0),
    uom             TEXT    CHECK (uom IN ('EA', 'M', 'KG', 'M2', 'SERVICE')),
    UNIQUE (request_id, line_no)
) STRICT;

CREATE TABLE requirement_line (
    requirement_id INTEGER NOT NULL REFERENCES requirement (requirement_id),
    line_id        INTEGER NOT NULL REFERENCES request_line (line_id),
    PRIMARY KEY (requirement_id, line_id)
) STRICT;

CREATE TABLE line_attribute (
    line_attribute_id INTEGER PRIMARY KEY,
    line_id           INTEGER NOT NULL REFERENCES request_line (line_id),
    attribute_code    TEXT    NOT NULL REFERENCES attribute_def (attribute_code),
    raw_value         TEXT,
    norm_value        TEXT,
    source_type       TEXT    NOT NULL CHECK (source_type IN ('CUSTOMER_DOC', 'RULE', 'USER')),
    verification      TEXT    NOT NULL CHECK (verification IN ('VERIFIED', 'INFERRED', 'PENDING')),
    rule_id           TEXT,
    block_id          TEXT    REFERENCES document_block (block_id),
    quote             TEXT,
    superseded_by     INTEGER REFERENCES line_attribute (line_attribute_id),
    CHECK ((norm_value IS NULL) = (verification = 'PENDING')),
    CHECK (source_type <> 'CUSTOMER_DOC' OR (block_id IS NOT NULL AND quote IS NOT NULL))
) STRICT;

-- Un solo valor vigente por atributo; las correcciones conservan el anterior.
CREATE UNIQUE INDEX ux_line_attribute_current
    ON line_attribute (line_id, attribute_code) WHERE superseded_by IS NULL;

-- Compatibilidad --------------------------------------------------------------------------------

CREATE TABLE match_candidate (
    candidate_id   INTEGER PRIMARY KEY,
    line_id        INTEGER NOT NULL REFERENCES request_line (line_id),
    product_id     INTEGER NOT NULL REFERENCES product (product_id),
    verdict        TEXT    NOT NULL CHECK (
        verdict IN ('EXACT', 'REVIEW_REQUIRED', 'INSUFFICIENT_DATA', 'INCOMPATIBLE')
    ),
    rank           INTEGER NOT NULL CHECK (rank > 0),
    engine_version TEXT    NOT NULL,
    evaluated_at   TEXT    NOT NULL,
    is_current     INTEGER NOT NULL CHECK (is_current IN (0, 1))
) STRICT;

CREATE UNIQUE INDEX ux_match_candidate_current
    ON match_candidate (line_id, product_id) WHERE is_current = 1;

CREATE TABLE match_check (
    check_id        INTEGER PRIMARY KEY,
    candidate_id    INTEGER NOT NULL REFERENCES match_candidate (candidate_id),
    attribute_code  TEXT    NOT NULL REFERENCES attribute_def (attribute_code),
    requested_value TEXT,
    offered_value   TEXT,
    result          TEXT    NOT NULL CHECK (
        result IN ('MATCH', 'EQUIVALENT', 'NOT_COMPARABLE', 'MISMATCH', 'UNKNOWN')
    ),
    equivalence_id  INTEGER REFERENCES norm_equivalence (equivalence_id),
    UNIQUE (candidate_id, attribute_code),
    CHECK (result <> 'EQUIVALENT' OR equivalence_id IS NOT NULL)
) STRICT;

-- Revisión --------------------------------------------------------------------------------------

-- `code` se valida con ExceptionCode en la aplicación: así se amplía sin reconstruir la tabla.
CREATE TABLE exception_case (
    exception_id    INTEGER PRIMARY KEY,
    request_id      INTEGER NOT NULL REFERENCES request (request_id),
    line_id         INTEGER REFERENCES request_line (line_id),
    code            TEXT    NOT NULL,
    is_blocking     INTEGER NOT NULL CHECK (is_blocking IN (0, 1)),
    owner_role      TEXT    NOT NULL CHECK (owner_role IN ('SALES', 'TECHNICAL', 'APPROVER')),
    detail_json     TEXT    NOT NULL CHECK (json_valid(detail_json)),
    status          TEXT    NOT NULL CHECK (status IN ('OPEN', 'RESOLVED', 'DISMISSED')),
    opened_at       TEXT    NOT NULL,
    resolved_at     TEXT,
    resolved_by     INTEGER REFERENCES app_user (user_id),
    resolution_note TEXT,
    CHECK (
        (status = 'OPEN'
            AND resolved_at IS NULL AND resolved_by IS NULL AND resolution_note IS NULL)
        OR (status <> 'OPEN'
            AND resolved_at IS NOT NULL AND resolved_by IS NOT NULL
            AND resolution_note IS NOT NULL AND trim(resolution_note) <> '')
    )
) STRICT;

CREATE TABLE line_decision (
    decision_id   INTEGER PRIMARY KEY,
    line_id       INTEGER NOT NULL REFERENCES request_line (line_id),
    decision_type TEXT    NOT NULL CHECK (decision_type IN (
        'SELECT_PRODUCT', 'ACCEPT_SUBSTITUTE', 'REJECT_CANDIDATE', 'SET_PRICE', 'SET_DISCOUNT',
        'EXCLUDE'
    )),
    candidate_id  INTEGER REFERENCES match_candidate (candidate_id),
    unit_price_e4 INTEGER CHECK (unit_price_e4 > 0),
    discount_bp   INTEGER CHECK (discount_bp BETWEEN 0 AND 10000),
    justification TEXT    NOT NULL CHECK (trim(justification) <> ''),
    decided_by    INTEGER NOT NULL REFERENCES app_user (user_id),
    decided_at    TEXT    NOT NULL,
    CHECK ((candidate_id IS NOT NULL)
        = (decision_type IN ('SELECT_PRODUCT', 'ACCEPT_SUBSTITUTE', 'REJECT_CANDIDATE'))),
    CHECK ((unit_price_e4 IS NOT NULL) = (decision_type = 'SET_PRICE')),
    CHECK ((discount_bp IS NOT NULL) = (decision_type = 'SET_DISCOUNT'))
) STRICT;

CREATE TABLE discount_policy (
    role          TEXT    NOT NULL PRIMARY KEY CHECK (role IN ('SALES', 'TECHNICAL', 'APPROVER')),
    max_line_bp   INTEGER NOT NULL CHECK (max_line_bp BETWEEN 0 AND 10000),
    max_global_bp INTEGER NOT NULL CHECK (max_global_bp BETWEEN 0 AND 10000)
) STRICT;

-- Cotización ------------------------------------------------------------------------------------

CREATE TABLE tax_rate (
    tax_rate_id      INTEGER PRIMARY KEY,
    igv_bp           INTEGER NOT NULL CHECK (igv_bp BETWEEN 0 AND 10000),
    ipm_bp           INTEGER NOT NULL CHECK (ipm_bp BETWEEN 0 AND 10000),
    valid_from       TEXT    NOT NULL,
    valid_to         TEXT    CHECK (valid_to >= valid_from),
    source_reference TEXT    NOT NULL CHECK (trim(source_reference) <> '')
) STRICT;

CREATE TABLE quote (
    quote_id              INTEGER PRIMARY KEY,
    quote_number          TEXT    NOT NULL,
    version               INTEGER NOT NULL CHECK (version > 0),
    request_id            INTEGER NOT NULL REFERENCES request (request_id),
    status                TEXT    NOT NULL CHECK (
        status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SUPERSEDED')
    ),
    currency              TEXT    NOT NULL CHECK (currency IN ('USD', 'PEN')),
    issue_date            TEXT    NOT NULL,
    valid_until           TEXT    NOT NULL CHECK (valid_until >= issue_date),
    subtotal_minor        INTEGER NOT NULL CHECK (subtotal_minor >= 0),
    global_discount_bp    INTEGER NOT NULL CHECK (global_discount_bp BETWEEN 0 AND 10000),
    global_discount_minor INTEGER NOT NULL CHECK (global_discount_minor >= 0),
    taxable_minor         INTEGER NOT NULL CHECK (taxable_minor >= 0),
    tax_rate_id           INTEGER NOT NULL REFERENCES tax_rate (tax_rate_id),
    tax_minor             INTEGER NOT NULL CHECK (tax_minor >= 0),
    total_minor           INTEGER NOT NULL,
    approved_by           INTEGER REFERENCES app_user (user_id),
    approved_at           TEXT,
    payload_sha256        TEXT,
    UNIQUE (quote_number, version),
    CHECK (taxable_minor = subtotal_minor - global_discount_minor),
    CHECK (total_minor = taxable_minor + tax_minor),
    CHECK (status NOT IN ('APPROVED', 'SUPERSEDED') OR (
        approved_by IS NOT NULL AND approved_at IS NOT NULL AND payload_sha256 IS NOT NULL
    ))
) STRICT;

-- Una solicitud tiene como máximo una versión aprobada vigente.
CREATE UNIQUE INDEX ux_quote_approved ON quote (request_id) WHERE status = 'APPROVED';

CREATE TABLE quote_line (
    quote_line_id  INTEGER PRIMARY KEY,
    quote_id       INTEGER NOT NULL REFERENCES quote (quote_id),
    line_id        INTEGER NOT NULL REFERENCES request_line (line_id),
    decision_id    INTEGER REFERENCES line_decision (decision_id),
    status         TEXT    NOT NULL CHECK (status IN ('QUOTED', 'NOT_QUOTED')),
    description    TEXT    NOT NULL,
    quantity_e3    INTEGER CHECK (quantity_e3 > 0),
    uom            TEXT    CHECK (uom IN ('EA', 'M', 'KG', 'M2', 'SERVICE')),
    unit_price_e4  INTEGER CHECK (unit_price_e4 > 0),
    price_origin   TEXT    CHECK (price_origin IN ('PRICE_LIST', 'MANUAL')),
    gross_minor    INTEGER CHECK (gross_minor >= 0),
    discount_bp    INTEGER NOT NULL CHECK (discount_bp BETWEEN 0 AND 10000),
    discount_minor INTEGER CHECK (discount_minor >= 0),
    net_minor      INTEGER CHECK (net_minor >= 0),
    note           TEXT,
    UNIQUE (quote_id, line_id),
    CHECK (
        (status = 'QUOTED'
            AND quantity_e3 IS NOT NULL AND uom IS NOT NULL AND unit_price_e4 IS NOT NULL
            AND price_origin IS NOT NULL AND gross_minor IS NOT NULL
            AND discount_minor IS NOT NULL AND net_minor IS NOT NULL
            AND net_minor = gross_minor - discount_minor)
        OR (status = 'NOT_QUOTED'
            AND unit_price_e4 IS NULL AND price_origin IS NULL AND gross_minor IS NULL
            AND discount_bp = 0 AND discount_minor IS NULL AND net_minor IS NULL
            AND note IS NOT NULL AND trim(note) <> '')
    )
) STRICT;

-- Auditoría -------------------------------------------------------------------------------------

CREATE TABLE audit_event (
    event_id    INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor_type  TEXT NOT NULL CHECK (actor_type IN ('USER', 'SYSTEM', 'MODEL')),
    user_id     INTEGER REFERENCES app_user (user_id),
    entity      TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    action      TEXT NOT NULL,
    before_json TEXT CHECK (json_valid(before_json)),
    after_json  TEXT CHECK (json_valid(after_json)),
    CHECK ((actor_type = 'USER') = (user_id IS NOT NULL))
) STRICT;

-- Los disparadores de borrado solo actúan ante INSERT OR REPLACE si la conexión activa
-- `PRAGMA recursive_triggers`; lo hace `connection.connect`.

CREATE TRIGGER audit_event_no_update BEFORE UPDATE ON audit_event
BEGIN
    SELECT RAISE(ABORT, 'audit_event solo admite inserciones');
END;

CREATE TRIGGER audit_event_no_delete BEFORE DELETE ON audit_event
BEGIN
    SELECT RAISE(ABORT, 'audit_event solo admite inserciones');
END;

CREATE TRIGGER quote_frozen_update BEFORE UPDATE ON quote
WHEN OLD.status IN ('APPROVED', 'SUPERSEDED') AND NOT (
    OLD.status = 'APPROVED' AND NEW.status = 'SUPERSEDED'
    AND (
        NEW.quote_id, NEW.quote_number, NEW.version, NEW.request_id, NEW.currency,
        NEW.issue_date, NEW.valid_until, NEW.subtotal_minor, NEW.global_discount_bp,
        NEW.global_discount_minor, NEW.taxable_minor, NEW.tax_rate_id, NEW.tax_minor,
        NEW.total_minor, NEW.approved_by, NEW.approved_at, NEW.payload_sha256
    ) IS (
        OLD.quote_id, OLD.quote_number, OLD.version, OLD.request_id, OLD.currency,
        OLD.issue_date, OLD.valid_until, OLD.subtotal_minor, OLD.global_discount_bp,
        OLD.global_discount_minor, OLD.taxable_minor, OLD.tax_rate_id, OLD.tax_minor,
        OLD.total_minor, OLD.approved_by, OLD.approved_at, OLD.payload_sha256
    )
)
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;

CREATE TRIGGER quote_frozen_delete BEFORE DELETE ON quote
WHEN OLD.status IN ('APPROVED', 'SUPERSEDED')
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se elimina');
END;

CREATE TRIGGER quote_line_frozen_insert BEFORE INSERT ON quote_line
WHEN (SELECT status FROM quote WHERE quote_id = NEW.quote_id) IN ('APPROVED', 'SUPERSEDED')
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;

CREATE TRIGGER quote_line_frozen_update BEFORE UPDATE ON quote_line
WHEN EXISTS (
    SELECT 1 FROM quote
    WHERE quote_id IN (OLD.quote_id, NEW.quote_id) AND status IN ('APPROVED', 'SUPERSEDED')
)
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;

CREATE TRIGGER quote_line_frozen_delete BEFORE DELETE ON quote_line
WHEN (SELECT status FROM quote WHERE quote_id = OLD.quote_id) IN ('APPROVED', 'SUPERSEDED')
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;

-- Índices de consulta ---------------------------------------------------------------------------

CREATE INDEX ix_document_request ON document (request_id);
CREATE INDEX ix_document_block_document ON document_block (document_id);
CREATE INDEX ix_llm_call_request ON llm_call (request_id);
CREATE INDEX ix_llm_call_input ON llm_call (input_hash);
CREATE INDEX ix_product_category ON product (category_code);
CREATE INDEX ix_product_attribute_value ON product_attribute (attribute_code, value);
CREATE INDEX ix_price_product ON price (product_id, valid_from);
CREATE INDEX ix_price_service ON price (service_id, valid_from);
CREATE INDEX ix_norm_equivalence_lookup
    ON norm_equivalence (attribute_code, requested_value, offered_value);
CREATE INDEX ix_requirement_request ON requirement (request_id);
CREATE INDEX ix_requirement_line_line ON requirement_line (line_id);
CREATE INDEX ix_exception_case_request ON exception_case (request_id, status);
CREATE INDEX ix_line_decision_line ON line_decision (line_id);
CREATE INDEX ix_audit_event_entity ON audit_event (entity, entity_id);
