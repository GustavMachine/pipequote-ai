-- Una fila por línea. La descripción del cliente no se exporta.
WITH latest AS (
    SELECT request_id, max(quote_id) AS quote_id FROM quote GROUP BY request_id
)

SELECT
    l.line_id,
    l.request_id,
    coalesce(r.customer_id, 0) AS customer_id,
    CASE WHEN l.line_type = 'SERVICE' THEN 'SERVICE' ELSE coalesce(l.category_code, 'OTHER') END
        AS category_code,
    date(r.received_at, '-5 hours') AS received_date,
    CASE
        WHEN l.line_type = 'SERVICE' THEN 'No aplica'
        ELSE coalesce(
            (
                SELECT CASE m.verdict
                    WHEN 'EXACT' THEN 'Exacto'
                    WHEN 'REVIEW_REQUIRED' THEN 'Requiere revisión técnica'
                    WHEN 'INSUFFICIENT_DATA' THEN 'Faltan datos'
                    WHEN 'INCOMPATIBLE' THEN 'Incompatible'
                END
                FROM match_candidate AS m
                WHERE m.line_id = l.line_id AND m.is_current = 1
                ORDER BY m.rank LIMIT 1
            ),
            'Sin candidatos'
        )
    END AS verdict,
    CASE
        WHEN r.status <> 'QUOTED' THEN 'Pendiente'
        WHEN q.status = 'QUOTED' THEN 'Cotizada'
        ELSE 'No cotizada'
    END AS outcome,
    (
        EXISTS (SELECT 1 FROM line_decision AS d WHERE d.line_id = l.line_id)
        OR EXISTS (
            SELECT 1 FROM audit_event AS a
            WHERE a.entity = 'request_line' AND a.entity_id = cast(l.line_id AS TEXT)
            AND a.actor_type = 'USER' AND a.action <> 'REEVALUATE'
        )
    ) AS needed_person,
    EXISTS (
        SELECT 1 FROM audit_event AS a
        WHERE a.entity = 'request_line' AND a.entity_id = cast(l.line_id AS TEXT)
        AND a.action IN ('CORRECT_ATTRIBUTE', 'CORRECT_CATEGORY', 'CORRECT_QUANTITY')
    ) AS was_corrected,
    EXISTS (
        SELECT 1 FROM llm_call AS c WHERE c.request_id = l.request_id AND c.mode = 'LIVE'
    ) AS is_live
FROM request_line AS l
JOIN request AS r USING (request_id)
LEFT JOIN latest AS v USING (request_id)
LEFT JOIN quote_line AS q ON q.quote_id = v.quote_id AND q.line_id = l.line_id
ORDER BY l.line_id;
