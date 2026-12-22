-- Una fila por solicitud. Sin asunto, remitente ni nombre de archivos.
SELECT
    r.request_id,
    coalesce(r.customer_id, 0) AS customer_id,
    date(r.received_at, '-5 hours') AS received_date,
    CASE r.status
        WHEN 'RECEIVED' THEN 'Con archivos por leer'
        WHEN 'PARSED' THEN 'Leída, sin interpretar'
        WHEN 'MANUAL_ENTRY' THEN 'Espera captura manual'
        WHEN 'EXTRACTED' THEN 'Interpretada'
        WHEN 'IN_REVIEW' THEN 'En revisión'
        WHEN 'READY' THEN 'Lista para cotizar'
        WHEN 'QUOTED' THEN 'Cotizada'
        WHEN 'FAILED' THEN 'Sin contenido legible'
    END AS status,
    (
        SELECT cast(round((julianday(min(q.approved_at)) - julianday(r.received_at)) * 1440) AS INT)
        FROM quote AS q WHERE q.request_id = r.request_id
    ) AS minutes_to_approval,
    EXISTS (
        SELECT 1 FROM llm_call AS c WHERE c.request_id = r.request_id AND c.mode = 'LIVE'
    ) AS is_live,
    r.is_synthetic
FROM request AS r
ORDER BY r.request_id;
