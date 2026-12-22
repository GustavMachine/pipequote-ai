-- Una fila por excepción. El detalle y la nota pueden citar al cliente: no se exportan.
SELECT
    e.exception_id,
    e.request_id,
    coalesce(r.customer_id, 0) AS customer_id,
    CASE
        WHEN e.line_id IS NULL THEN 'NONE'
        WHEN l.line_type = 'SERVICE' THEN 'SERVICE'
        ELSE coalesce(l.category_code, 'OTHER')
    END AS category_code,
    e.code AS exception_code,
    date(e.opened_at, '-5 hours') AS opened_date,
    CASE e.status
        WHEN 'OPEN' THEN 'Abierta'
        WHEN 'RESOLVED' THEN 'Resuelta'
        WHEN 'DISMISSED' THEN 'Descartada'
    END AS status,
    cast(round((julianday(e.resolved_at) - julianday(e.opened_at)) * 1440) AS INT)
        AS minutes_to_resolve,
    EXISTS (
        SELECT 1 FROM llm_call AS c WHERE c.request_id = e.request_id AND c.mode = 'LIVE'
    ) AS is_live
FROM exception_case AS e
JOIN request AS r USING (request_id)
LEFT JOIN request_line AS l ON l.line_id = e.line_id
ORDER BY e.exception_id;
