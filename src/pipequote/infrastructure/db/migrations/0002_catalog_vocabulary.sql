-- Tabla DN–NPS con su estado de revisión y atributos que solo aplican a ciertos productos.

CREATE TABLE size_designation (
    nps_value        TEXT NOT NULL PRIMARY KEY,
    dn_value         TEXT NOT NULL UNIQUE,
    status           TEXT NOT NULL CHECK (status IN ('PROPOSED', 'APPROVED', 'RETIRED')),
    source_reference TEXT NOT NULL CHECK (trim(source_reference) <> ''),
    reviewed_by      INTEGER REFERENCES app_user (user_id),
    reviewed_at      TEXT,
    CHECK (status <> 'APPROVED' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
) STRICT;

-- Por ejemplo {"type": ["WN"]}: el atributo solo se evalúa en bridas de cuello.
ALTER TABLE category_attribute
    ADD COLUMN applies_when TEXT CHECK (json_valid(applies_when));
