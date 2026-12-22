-- Auditoría de una solicitud, de lo más antiguo a lo más reciente.
--
-- audit_event guarda la entidad como texto: aquí se relaciona cada una con su solicitud y línea.
WITH related (entity, entity_id, line_id) AS (
    SELECT 'request', :request_id, NULL
    UNION ALL
    SELECT 'request_line', line_id, line_id FROM request_line WHERE request_id = :request_id
    UNION ALL
    SELECT 'line_decision', d.decision_id, d.line_id
    FROM line_decision AS d JOIN request_line AS l USING (line_id)
    WHERE l.request_id = :request_id
    UNION ALL
    SELECT 'requirement', requirement_id, NULL FROM requirement WHERE request_id = :request_id
    UNION ALL
    SELECT 'exception_case', exception_id, line_id
    FROM exception_case WHERE request_id = :request_id
    UNION ALL
    SELECT 'global_discount', global_discount_id, NULL
    FROM global_discount WHERE request_id = :request_id
    UNION ALL
    SELECT 'quote', quote_id, NULL FROM quote WHERE request_id = :request_id
)

SELECT
    a.event_id,
    a.occurred_at,
    a.action,
    a.entity,
    a.before_json,
    a.after_json,
    u.display_name,
    u.role,
    l.line_no,
    d.voided_at
FROM audit_event AS a
JOIN related AS r ON r.entity = a.entity AND CAST(r.entity_id AS TEXT) = a.entity_id
LEFT JOIN app_user AS u USING (user_id)
LEFT JOIN request_line AS l ON l.line_id = r.line_id
LEFT JOIN line_decision AS d ON a.entity = 'line_decision' AND d.decision_id = r.entity_id
ORDER BY a.event_id;
