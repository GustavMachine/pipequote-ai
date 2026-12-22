# 12. Matriz de riesgos

Entregable 19. Vuelve al [documento de revisión](00-revision.md).

Probabilidad (P) e impacto (I): A alta, M media, B baja. Son juicios previos, no mediciones.

## 1. Riesgos técnicos

| # | Riesgo | P | I | Prevención | Señal de alerta |
|---|---|---|---|---|---|
| T1 | Se da por exacto un producto que no lo es | B | A | Dictamen por peor atributo crítico; propiedades; aprobación humana | Cualquier falso exacto en la evaluación |
| T2 | Se omite un requisito, sobre todo del cuerpo del correo | M | A | Control de filas no citadas; original y datos en paralelo; métrica propia | Recuperación de requisitos globales baja |
| T3 | El modelo inventa o altera un valor | M | A | Verificación de citas | Aumento de citas rechazadas |
| T4 | Una cita es válida, pero se asocia al atributo o línea equivocados | M | A | Analizador numérico paralelo, revisión visual y evaluación por campo | Correcciones humanas frecuentes |
| T5 | Una regla o alias técnico está mal definido | M | A | Fuente y revisor por regla; contraste con la norma | Revisores que rechazan con el mismo motivo |
| T6 | Tablas de PDF leídas con columnas cruzadas | A | M | Conservar posición; abrir excepción ante estructura dudosa | Conflictos de cantidad en PDF |
| T7 | El proveedor retira o cambia un modelo o su precio | A | M | Adaptador, modelo en configuración, evaluación repetible | Aviso de retiro; informe que empeora |
| T8 | Instrucciones maliciosas en documentos | M | B | Modelo sin herramientas ni permisos; contrato sin campos sensibles | `SUSPICIOUS_CONTENT` |
| T9 | Demasiadas excepciones hacen inútil el sistema | M | A | Medir revisiones innecesarias; ajustar criticidad con criterio técnico | Más excepciones que líneas |
| T10 | Streamlit complica una revisión con mucho estado | M | M | Guardar cada decisión en la base; lógica fuera de la interfaz | Datos perdidos al recargar |

T4 es el riesgo residual más serio: la verificación de citas demuestra que el texto existe, no que se haya interpretado bien.

## 2. Riesgos comerciales, legales y de portafolio

| # | Riesgo | P | I | Prevención | Señal de alerta |
|---|---|---|---|---|---|
| C1 | Se interpreta la herramienta como validación de ingeniería | M | A | Aviso en pantalla y cotización; alcance limitado a comparar atributos | Preguntas sobre presión o fluido |
| C2 | Se cotiza con precio vencido o sin margen conocido | M | A | Vigencia obligatoria; costos declarados fuera de alcance | `PRICE_EXPIRED` frecuente |
| C3 | Se publican tablas de normas protegidas | M | A | Guardar solo la referencia; revisión antes de publicar | Tablas copiadas en `data/reference` |
| C4 | Se filtran datos reales de un cliente o empleador | B | A | Solo datos sintéticos; escaneo en CI; `data/local` ignorada | Dominio o RUC real en el repositorio |
| C5 | Se presentan cifras sintéticas como logros | M | A | Rótulos, informe con límites y guion | Porcentajes sin muestra en el README o CV |
| C6 | Licencia incompatible con un uso posterior | B | M | Dependencias permisivas; revisión antes de publicar | Nueva dependencia con copyleft |
| C7 | Tratamiento tributario incorrecto | M | M | Tasa por fecha; casos especiales fuera de alcance; consulta contable | Solicitudes de exportación o exoneradas |
| C8 | El alcance impide terminar | A | A | Núcleo demostrable en F3; orden de recorte definido | F2 o F3 crecen sin cerrar criterios |
| C9 | Nadie valida las equivalencias | A | M | El sistema funciona sin ninguna aprobada | Fichas en `PROPOSED` por tiempo indefinido |

**C8 es el riesgo más probable de todo el proyecto.** Veinte entregables y dieciocho funciones son muchos para un portafolio. Por eso F3 ya deja algo que se puede enseñar: una solicitud estructurada que llega a cotización aprobada, con reglas técnicas y trazabilidad, aun sin IA.
