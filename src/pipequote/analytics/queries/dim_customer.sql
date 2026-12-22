-- Sin identificador fiscal.
SELECT customer_id, name FROM customer
UNION ALL
SELECT 0, 'Sin identificar'
ORDER BY customer_id;
