-- Totales calculados sobre las tablas originales, sin pasar por las consultas que se exportan.
-- Los importes solo se suman si todos están en la misma moneda.
-- `measure` es el nombre de la medida en Power BI que debe dar lo mismo.
SELECT 'Solicitudes recibidas' AS measure, count(*) AS value FROM request
UNION ALL SELECT 'Solicitudes cotizadas', count(*) FROM request WHERE status = 'QUOTED'
UNION ALL SELECT 'Solicitudes abiertas', count(*) FROM request WHERE status <> 'QUOTED'
UNION ALL SELECT 'Líneas pedidas', count(*) FROM request_line
UNION ALL SELECT 'Líneas con intervención', count(DISTINCT line_id) FROM (
    SELECT line_id FROM line_decision
    UNION ALL
    SELECT cast(entity_id AS INT) FROM audit_event
    WHERE entity = 'request_line' AND actor_type = 'USER' AND action <> 'REEVALUATE'
)
UNION ALL SELECT 'Líneas no cotizadas', count(*) FROM quote_line AS l JOIN quote AS q USING (quote_id)
WHERE q.status = 'APPROVED' AND l.status = 'NOT_QUOTED'
UNION ALL SELECT 'Bloqueos', count(*) FROM exception_case WHERE is_blocking = 1
UNION ALL SELECT 'Bloqueos abiertos', count(*) FROM exception_case
WHERE is_blocking = 1 AND status = 'OPEN'
UNION ALL SELECT 'Avisos', count(*) FROM exception_case WHERE is_blocking = 0
UNION ALL SELECT 'Cotizaciones aprobadas', count(*) FROM quote WHERE status = 'APPROVED'
UNION ALL SELECT 'Importe aprobado', sum(total_minor) / 100.0 FROM quote WHERE status = 'APPROVED'
HAVING count(DISTINCT currency) = 1
UNION ALL SELECT 'Base imponible aprobada', sum(taxable_minor) / 100.0 FROM quote
WHERE status = 'APPROVED' HAVING count(DISTINCT currency) = 1
UNION ALL SELECT 'IGV aprobado', sum(tax_minor) / 100.0 FROM quote WHERE status = 'APPROVED'
HAVING count(DISTINCT currency) = 1
UNION ALL SELECT 'Importe por aprobar', sum(total_minor) / 100.0 FROM quote
WHERE status = 'PENDING_APPROVAL' HAVING count(DISTINCT currency) = 1
UNION ALL SELECT 'Descuento aprobado', (sum(global_discount_minor) + (
    SELECT sum(l.discount_minor) FROM quote_line AS l JOIN quote AS q USING (quote_id)
    WHERE q.status = 'APPROVED'
)) / 100.0 FROM quote WHERE status = 'APPROVED' HAVING count(DISTINCT currency) = 1
UNION ALL SELECT 'Llamadas reales', count(*) FROM llm_call WHERE mode = 'LIVE'
UNION ALL SELECT 'Costo de IA', coalesce(sum(cost_usd_e6), 0) / 1000000.0 FROM llm_call WHERE mode = 'LIVE';
