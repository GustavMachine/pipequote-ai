-- Interfaz: quien no puede excluir una línea lo propone, y decide el aprobador.

CREATE TABLE exclusion_proposal (
    proposal_id   INTEGER PRIMARY KEY,
    line_id       INTEGER NOT NULL REFERENCES request_line (line_id),
    justification TEXT    NOT NULL CHECK (trim(justification) <> ''),
    proposed_by   INTEGER NOT NULL REFERENCES app_user (user_id),
    proposed_at   TEXT    NOT NULL,
    -- Se cierra al decidir, a favor o en contra. La decisión queda en la auditoría.
    closed_at     TEXT
) STRICT;

CREATE UNIQUE INDEX ux_exclusion_proposal_open ON exclusion_proposal (line_id)
WHERE closed_at IS NULL;
