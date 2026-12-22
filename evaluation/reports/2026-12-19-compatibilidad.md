# Evaluación del motor de compatibilidad

- Fecha: 19/12/2026 21:41 UTC
- 7689 pedidos construidos a partir de 378 productos sintéticos; 61776 comparaciones de un pedido con un producto
- La respuesta correcta se obtiene comparando textos en la tabla de productos, sin usar el motor.
- Entre paréntesis, intervalo de Wilson del 95 %. Los pedidos salen de los mismos productos, así que no son independientes: la incertidumbre real es mayor.
- **Comprueba que las reglas se aplican bien, no que sean técnicamente correctas.** Tampoco mide la lectura de los documentos.

| Pedido | Falsos exactos | Exactos no reconocidos | Producto de origen no encontrado |
|---|---|---|---|
| Igual a un producto | 0/378 (0.00%–1.01%) | 0/378 (0.00%–1.01%) | 0/378 (0.00%–1.01%) |
| Con un dato crítico cambiado | 0/4942 (0.00%–0.08%) | 0/507 (0.00%–0.75%) | – |
| Sin un dato crítico | 0/2369 (0.00%–0.16%) | – | – |
