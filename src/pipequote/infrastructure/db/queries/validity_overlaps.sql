-- Vigencias superpuestas de precios (mismo dueño y moneda) o de tasas. Debe devolver cero filas.
-- Las fechas límite son inclusivas; valid_to nulo significa sin vencimiento.
SELECT 'price' AS table_name, a.price_id AS first_id, b.price_id AS second_id
FROM price AS a
JOIN price AS b
    ON b.price_id > a.price_id
    AND b.currency = a.currency
    AND b.product_id IS a.product_id
    AND b.service_id IS a.service_id
WHERE a.valid_from <= coalesce(b.valid_to, '9999-12-31')
    AND b.valid_from <= coalesce(a.valid_to, '9999-12-31')

UNION ALL

SELECT 'tax_rate', a.tax_rate_id, b.tax_rate_id
FROM tax_rate AS a
JOIN tax_rate AS b ON b.tax_rate_id > a.tax_rate_id
WHERE a.valid_from <= coalesce(b.valid_to, '9999-12-31')
    AND b.valid_from <= coalesce(a.valid_to, '9999-12-31');
