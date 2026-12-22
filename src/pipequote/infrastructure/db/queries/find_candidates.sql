-- Candidatos activos de una familia y un diámetro, con su mejor precio y su existencia total.
-- No juzga compatibilidad: solo reúne lo que el motor comparará.
--
-- :size admite NPS:<n> o DN:<n>. La conversión sirve para encontrar candidatos, no para
-- declarar que los diámetros sean equivalentes.
WITH wanted AS (
    SELECT p.*
    FROM product_attribute AS size
    JOIN product AS p USING (product_id)
    WHERE size.attribute_code = 'nps'
        AND size.value = coalesce(
            (SELECT nps_value FROM size_designation
                WHERE dn_value = :size AND status <> 'RETIRED'),
            :size
        )
        AND p.category_code = :category
        AND p.is_active = 1
),

-- Orden de preferencia: vigente, en la moneda pedida y más reciente. Un precio futuro no cuenta.
ranked_price AS (
    SELECT
        product_id, currency, unit_price_e4, valid_to,
        valid_to IS NULL OR valid_to >= :on_date AS is_valid,
        row_number() OVER (
            PARTITION BY product_id
            ORDER BY
                valid_to IS NULL OR valid_to >= :on_date DESC,
                currency = :currency DESC,
                valid_from DESC
        ) AS position
    FROM price
    WHERE valid_from <= :on_date AND product_id IN (SELECT product_id FROM wanted)
),

-- La fecha del total es la del almacén con el dato más antiguo.
total_stock AS (
    SELECT product_id, sum(quantity_e3) AS quantity_e3, min(as_of) AS as_of
    FROM stock
    WHERE product_id IN (SELECT product_id FROM wanted)
    GROUP BY product_id
)

SELECT
    w.product_id,
    w.sku,
    w.description,
    w.uom,
    w.brand,
    w.is_synthetic,
    (
        SELECT json_group_object(attribute_code, value)
        FROM product_attribute
        WHERE product_id = w.product_id
    ) AS attributes_json,
    r.currency,
    r.unit_price_e4,
    r.valid_to,
    r.is_valid,
    s.quantity_e3 AS stock_e3,
    s.as_of AS stock_as_of
FROM wanted AS w
LEFT JOIN ranked_price AS r ON r.product_id = w.product_id AND r.position = 1
LEFT JOIN total_stock AS s ON s.product_id = w.product_id
ORDER BY w.sku
LIMIT :row_limit;
