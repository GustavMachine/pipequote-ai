-- Una fila por versión de cotización. Importes en centésimos; se escriben con dos decimales.
SELECT
    q.quote_id,
    q.quote_number,
    q.version,
    q.request_id,
    coalesce(r.customer_id, 0) AS customer_id,
    q.issue_date,
    CASE q.status
        WHEN 'DRAFT' THEN 'Borrador'
        WHEN 'PENDING_APPROVAL' THEN 'Pendiente de aprobar'
        WHEN 'APPROVED' THEN 'Aprobada'
        WHEN 'REJECTED' THEN 'Rechazada'
        WHEN 'SUPERSEDED' THEN 'Reemplazada'
    END AS status,
    q.currency,
    coalesce(sum(l.gross_minor), 0) AS gross_minor,
    coalesce(sum(l.discount_minor), 0) AS line_discount_minor,
    q.global_discount_minor,
    q.taxable_minor,
    q.tax_minor,
    q.total_minor
FROM quote AS q
JOIN request AS r USING (request_id)
LEFT JOIN quote_line AS l USING (quote_id)
GROUP BY q.quote_id
ORDER BY q.quote_id;
