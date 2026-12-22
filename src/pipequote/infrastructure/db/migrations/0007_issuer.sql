-- Datos de la empresa que cotiza. Una sola fila; sin ella, el documento sale sin emisor.

CREATE TABLE issuer (
    issuer_id INTEGER PRIMARY KEY CHECK (issuer_id = 1),
    name      TEXT NOT NULL CHECK (trim(name) <> ''),
    tax_id    TEXT CHECK (tax_id GLOB '[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]'),
    address   TEXT CHECK (trim(address) <> ''),
    contact   TEXT CHECK (trim(contact) <> '')
) STRICT;

-- Copia congelada: cambiar los datos después no altera las cotizaciones ya aprobadas.
ALTER TABLE quote ADD COLUMN issuer_json TEXT CHECK (json_valid(issuer_json));

-- Igual que en 0003, con la columna nueva.
DROP TRIGGER quote_frozen_update;
CREATE TRIGGER quote_frozen_update BEFORE UPDATE ON quote
WHEN OLD.status IN ('APPROVED', 'SUPERSEDED') AND NOT (
    OLD.status = 'APPROVED' AND NEW.status = 'SUPERSEDED'
    AND (
        NEW.quote_id, NEW.quote_number, NEW.version, NEW.request_id, NEW.currency,
        NEW.issue_date, NEW.valid_until, NEW.subtotal_minor, NEW.global_discount_bp,
        NEW.global_discount_minor, NEW.taxable_minor, NEW.tax_rate_id, NEW.tax_minor,
        NEW.total_minor, NEW.approved_by, NEW.approved_at, NEW.payload_sha256, NEW.customer_name,
        NEW.issuer_json
    ) IS (
        OLD.quote_id, OLD.quote_number, OLD.version, OLD.request_id, OLD.currency,
        OLD.issue_date, OLD.valid_until, OLD.subtotal_minor, OLD.global_discount_bp,
        OLD.global_discount_minor, OLD.taxable_minor, OLD.tax_rate_id, OLD.tax_minor,
        OLD.total_minor, OLD.approved_by, OLD.approved_at, OLD.payload_sha256, OLD.customer_name,
        OLD.issuer_json
    )
)
BEGIN
    SELECT RAISE(ABORT, 'una cotización aprobada no se modifica');
END;
