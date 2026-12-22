-- Recorrido de una cotización hasta el documento del cliente: una fila por línea y atributo.
--
-- `source_*` es la primera evidencia del atributo, aunque después lo corrigiera una persona.
WITH source AS (
    SELECT line_id, attribute_code, block_id, quote
    FROM line_attribute
    WHERE line_attribute_id IN (
        SELECT min(line_attribute_id) FROM line_attribute
        WHERE block_id IS NOT NULL
        GROUP BY line_id, attribute_code
    )
)

SELECT
    l.line_no,
    q.status,
    q.net_minor,
    q.price_origin,
    d.decision_type,
    d.justification,
    u.display_name AS decided_by,
    d.decided_at,
    p.sku,
    m.verdict,
    c.attribute_code,
    c.requested_value,
    c.offered_value,
    c.result,
    coalesce(s.quote, r.description_raw) AS source_quote,
    b.block_id AS source_block_id,
    o.filename AS source_filename,
    o.kind AS source_kind,
    b.page_no AS source_page_no,
    b.sheet_name AS source_sheet_name,
    b.row_no AS source_row_no,
    t.display_name AS source_transcribed_by
FROM quote_line AS q
JOIN request_line AS l USING (line_id)
LEFT JOIN requirement AS r USING (requirement_id)
LEFT JOIN line_decision AS d USING (decision_id)
LEFT JOIN app_user AS u ON u.user_id = d.decided_by
LEFT JOIN match_candidate AS m ON m.candidate_id = q.candidate_id
LEFT JOIN product AS p ON p.product_id = m.product_id
LEFT JOIN match_check AS c ON c.candidate_id = m.candidate_id
LEFT JOIN source AS s ON s.line_id = l.line_id AND s.attribute_code = c.attribute_code
LEFT JOIN document_block AS b ON b.block_id = coalesce(s.block_id, r.block_id)
LEFT JOIN app_user AS t ON t.user_id = b.transcribed_by
LEFT JOIN document AS o ON o.document_id = b.document_id
WHERE q.quote_id = :quote_id
ORDER BY l.line_no, c.check_id;
