-- Una fila por llamada real a la API. Las respuestas grabadas no son una medición de la IA.
SELECT
    c.llm_call_id,
    c.request_id,
    coalesce(r.customer_id, 0) AS customer_id,
    date(c.called_at, '-5 hours') AS called_date,
    c.model,
    CASE c.outcome
        WHEN 'OK' THEN 'Sin avisos'
        WHEN 'EVIDENCE_ERROR' THEN 'Con datos rechazados'
        WHEN 'SCHEMA_ERROR' THEN 'Inservible'
        WHEN 'API_ERROR' THEN 'Sin respuesta'
    END AS outcome,
    c.input_tokens,
    c.output_tokens,
    c.cost_usd_e6,
    c.latency_ms
FROM llm_call AS c
JOIN request AS r USING (request_id)
WHERE c.mode = 'LIVE'
ORDER BY c.llm_call_id;
