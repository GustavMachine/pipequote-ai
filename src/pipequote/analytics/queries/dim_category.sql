SELECT category_code, name_es AS name FROM category
UNION ALL SELECT 'SERVICE', 'Servicio'
UNION ALL SELECT 'OTHER', 'Sin familia'
UNION ALL SELECT 'NONE', 'Toda la solicitud';
