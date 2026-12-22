-- Bandeja de solicitudes: una fila por solicitud, con los bloqueos abiertos de cada rol.
SELECT
    r.request_id,
    r.subject,
    r.status,
    r.received_at,
    r.is_synthetic,
    c.name AS customer_name,
    count(e.exception_id) FILTER (WHERE e.owner_role = 'SALES') AS sales_count,
    count(e.exception_id) FILTER (WHERE e.owner_role = 'TECHNICAL') AS technical_count,
    count(e.exception_id) FILTER (WHERE e.owner_role = 'APPROVER') AS approver_count,
    (
        SELECT q.status FROM quote AS q
        WHERE q.request_id = r.request_id ORDER BY q.quote_id DESC LIMIT 1
    ) AS quote_status,
    (
        SELECT count(*) FROM exclusion_proposal AS p JOIN request_line AS l USING (line_id)
        WHERE l.request_id = r.request_id AND p.closed_at IS NULL
    ) AS proposal_count
FROM request AS r
LEFT JOIN customer AS c USING (customer_id)
LEFT JOIN exception_case AS e
    ON e.request_id = r.request_id AND e.status = 'OPEN' AND e.is_blocking = 1
GROUP BY r.request_id
ORDER BY r.request_id DESC;
