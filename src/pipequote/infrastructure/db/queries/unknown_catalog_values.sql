-- Valores del catálogo que no existen en el vocabulario. Debe devolver cero filas.
SELECT p.sku, pa.attribute_code, pa.value
FROM product_attribute AS pa
JOIN product AS p USING (product_id)
WHERE CASE
    WHEN pa.attribute_code IN ('nps', 'nps_2')
        THEN pa.value NOT IN (SELECT nps_value FROM size_designation)
    ELSE NOT EXISTS (
        SELECT 1 FROM term_alias AS t
        WHERE t.attribute_code = pa.attribute_code AND t.canonical_value = pa.value
    )
END
ORDER BY p.sku, pa.attribute_code;
