-- Datos que necesita la revisión: texto original, decisiones sin efecto y descuento global.

ALTER TABLE request_line ADD COLUMN source_ref TEXT;
ALTER TABLE request_line ADD COLUMN quantity_raw TEXT;
ALTER TABLE request_line ADD COLUMN uom_raw TEXT;

-- Una decisión no se borra: deja de tener efecto cuando otra la reemplaza o cambian los datos.
ALTER TABLE line_decision ADD COLUMN voided_at TEXT;

CREATE TABLE global_discount (
    global_discount_id INTEGER PRIMARY KEY,
    request_id         INTEGER NOT NULL REFERENCES request (request_id),
    discount_bp        INTEGER NOT NULL CHECK (discount_bp BETWEEN 0 AND 10000),
    justification      TEXT    NOT NULL CHECK (trim(justification) <> ''),
    decided_by         INTEGER NOT NULL REFERENCES app_user (user_id),
    decided_at         TEXT    NOT NULL
) STRICT;

CREATE INDEX ix_global_discount_request ON global_discount (request_id);

-- Copia congelada del cliente y candidato cotizado, también cuando el único exacto se elige solo.
ALTER TABLE quote ADD COLUMN customer_name TEXT;
ALTER TABLE quote_line ADD COLUMN candidate_id INTEGER REFERENCES match_candidate (candidate_id);

-- Igual que en 0001, con la columna nueva.
DROP TRIGGER quote_frozen_update;
CREATE TRIGGER quote_frozen_update BEFORE UPDATE ON quote
WHEN OLD.status IN ('APPROVED', 'SUPERSEDED') AND NOT (
    OLD.status = 'APPROVED' AND NEW.status = 'SUPERSEDED'
    AND (
        NEW.quote_id, NEW.quote_number, NEW.version, NEW.request_id, NEW.currency,
        NEW.issue_date, NEW.valid_until, NEW.subtotal_minor, NEW.global_discount_bp,
        NEW.global_discount_minor, NEW.taxable_minor, NEW.tax_rate_id, NEW.tax_minor,
        NEW.total_minor, NEW.approved_by, NEW.approved_at, NEW.payload_sha256, NEW.customer_name
    ) IS (
        OLD.quote_id, OLD.quote_number, OLD.version, OLD.request_id, OLD.currency,
        OLD.issue_date, OLD.valid_until, OLD.subtotal_minor, OLD.global_discount_bp,
        OLD.global_discount_minor, OLD.taxable_minor, OLD.tax_rate_id, OLD.tax_minor,
        OLD.total_minor, OLD.approved_by, OLD.approved_at, OLD.payload_sha256, OLD.customer_name
    )
)
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;
