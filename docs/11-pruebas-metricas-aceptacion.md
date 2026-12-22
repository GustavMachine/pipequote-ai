# 11. Pruebas, métricas y criterios de aceptación

Entregables 14, 15 y 17. Vuelve al [documento de revisión](00-revision.md).

> Las cifras de este documento son **objetivos propuestos**, salvo las del apartado «Resultados medidos». **Ningún modelo se ha evaluado todavía.**

## 1. Plan de pruebas

| Nivel | Qué cubre | Ejemplos | Red |
|---|---|---|---|
| Unitarias | Dominio puro | Casos K1 a K12, alias, redondeo, selección de tasa por fecha | No |
| De propiedades | Reglas para cualquier entrada | El total no depende del orden de las líneas; una discrepancia crítica nunca mejora el dictamen | No |
| De contrato | Modelos y esquema | Campo extra rechazado; esquema sin cambios no versionados | No |
| Integración | Base, lectores, archivos de salida | Migración desde cero, disparadores, celdas unidas, PDF con texto extraíble | No |
| Extremo a extremo | Escenarios S01 a S12 | Desde `.eml` hasta estado final, con grabaciones | No |
| Interfaz | Recorridos principales | Aprobar está desactivado con bloqueos; rótulo de modo visible | No |
| Evaluación de IA | Calidad de extracción | Conjuntos de ajuste y reserva | **Sí, manual** |

Las pruebas normales y la evaluación de IA están separadas. La primera responde «¿el programa hace lo especificado?»; la segunda, «¿qué tan bien lee el modelo?». Una suite en verde no dice nada sobre la segunda.

Casos de cálculo obligatorios: redondeo en la mitad exacta, descuento de 0 % y 100 %, cantidad fraccionaria, fecha sin tasa y emisión el 31/12/2026 y el 01/01/2027 (mismo total, distinto desglose).

## 2. Métricas

### Extracción

| Métrica | Definición | Objetivo |
|---|---|---|
| Precisión por campo | Valores correctos ÷ valores extraídos | ≥ 0.95 en campos críticos |
| Recuperación por campo | Valores correctos ÷ valores anotados | ≥ 0.95 en campos críticos |
| Recuperación de partidas | Partidas encontradas ÷ anotadas | ≥ 0.98 |
| Recuperación de requisitos globales | Requisitos del correo con alcance correcto ÷ anotados | ≥ 0.90 |
| Datos sin respaldo aceptados | Valores que superan la verificación y no están en el documento | 0 |
| Citas rechazadas | Citas inválidas ÷ total | Se informa, sin objetivo |

`python -m pipequote.services.evaluate` calcula estas métricas. Un valor cuenta como correcto si se lee igual que el anotado, aunque se escriba distinto. La medición usa un solo modelo por caso, sin escalamiento.

Se informa por familia, por atributo y por tipo de documento, además del promedio. Un promedio alto puede ocultar un fallo sistemático en el trim.

### Compatibilidad y búsqueda

| Métrica | Definición | Objetivo |
|---|---|---|
| **Falsos exactos** | Dictamen `EXACT` cuando lo anotado es otro | **0** |
| Revisiones innecesarias | `REVIEW_REQUIRED` cuando lo anotado es `EXACT` | Se informa; es el costo de la prudencia |
| Recuperación de candidatos | Producto correcto entre los candidatos | ≥ 0.98. Si no se logra con alias, se evalúa la búsqueda semántica (F09) |

Se miden por separado dos causas de error:

- **Las reglas:** `python -m pipequote.services.evaluate_matching` construye pedidos a partir de cada producto y compara el dictamen con una respuesta obtenida sin el motor.
- **La lectura:** el informe de extracción compara el dictamen con los datos leídos y con los anotados.

### Resultados medidos

Con datos sintéticos, el 19/12/2026.

| Medición | Resultado | Informe |
|---|---|---|
| Falsos exactos de las reglas | 0 en 7 689 pedidos | [Motor](../evaluation/reports/2026-12-19-compatibilidad.md) |
| Exactos no reconocidos por las reglas | 0 de 885 | El mismo |
| Falsos exactos por la lectura sin IA | 0 en 176 partidas | [Línea base](../evaluation/reports/2026-12-19-tuning-reglas.md) |
| Exactos perdidos por la lectura sin IA | 6 de 48 | El mismo |
| Lectura con un modelo | **Sin medir** | – |

El cero de las reglas dice que el motor aplica lo escrito en [05](05-motor-compatibilidad.md), no que eso sea técnicamente correcto: falta que lo revise alguien del sector. Para comprobar que la medición detecta errores, una prueba la repite con un motor estropeado a propósito, y aparecen. La línea base no lee texto en prosa; de ahí su recuperación de 0.909 en partidas.

### Proceso, tiempo y costo

| Métrica | Definición |
|---|---|
| Cobertura automática | Líneas sin intervención humana ÷ total |
| Correcciones por solicitud | Valores cambiados por una persona |
| Tiempo de proceso | Desde la carga hasta «en revisión»; mediana y percentil 95 |
| Tiempo de decisión | Desde que se abre una excepción hasta que se resuelve |
| Costo por solicitud | Suma registrada en `llm_call`, incluido el escalamiento |

### Cómo interpretar los resultados

- Siempre con tamaño de muestra, fecha, modelo, versión de prompt e intervalo de confianza.
- **Cero errores no significa tasa cero.** Con 0 falsos exactos en 200 comparaciones independientes, el límite superior del 95 % ronda el 1.5 %. Las líneas de una misma solicitud no son independientes, así que la incertidumbre real es mayor.
- La cobertura automática no se optimiza sola: se sube con facilidad relajando reglas. Se muestra siempre junto a los falsos exactos.
- El ahorro de tiempo no se puede afirmar sin cronometrar antes el proceso manual con las mismas solicitudes.

## 3. Criterios de aceptación por módulo

| Módulo | Se acepta cuando |
|---|---|
| **M01 Ingesta** | Un `.eml` con tres adjuntos genera cuatro documentos con su huella. Repetir el archivo se identifica como duplicado. Un `.xlsm` y un archivo con extensión falsa se rechazan con motivo |
| **M02 Documentos** | Cada bloque lleva a su página o fila exacta. Una página sin texto abre excepción. Las celdas unidas no desplazan columnas. Un archivo dañado no detiene los demás. Lo oculto y lo que no se puede leer genera un aviso |
| **M03 Extracción** | Una cita alterada en la prueba se rechaza. Una fila omitida se detecta. Un corte de la API no cambia la solicitud y se puede llegar a la cotización con captura manual. El modo grabado funciona sin red ni clave. La misma entrada no genera una segunda llamada. Al llegar al límite de gasto, se detiene |
| **M04 Normalización** | Cada alias tiene prueba. Un valor desconocido queda nulo y nunca toma el más parecido. DN se trata según [05, §5](05-motor-compatibilidad.md) |
| **M05 Catálogo** | Las consultas son parametrizadas. Precio ausente, vencido y vigente se distinguen. Stock sin registro es «desconocido», no cero |
| **M06 Compatibilidad** | K1 a K12 y las propiedades pasan. Ninguna equivalencia no aprobada influye. Cada dictamen explica sus motivos |
| **M07 Revisión** | No se guarda una decisión sin motivo. SALES no puede aceptar sustituciones. `INCOMPATIBLE` no se puede aceptar. Corregir un dato reevalúa la línea |
| **M08 Precios** | El caso de [04, §9](04-contratos-json.md) da exactamente 2 894.17. Ningún `float` en el módulo. Fecha sin tasa detiene el cálculo |
| **M09 Cotización** | XLSX y PDF muestran los mismos importes que la base. Un borrador lleva marca. Las líneas no cotizadas son visibles. Un texto que empieza con `=` se escribe como texto |
| **M10 Auditoría** | `UPDATE` y `DELETE` fallan. Desde un importe se llega al fragmento de origen. Reconstruir una versión aprobada da la misma huella |
| **M11 Analítica** | Los totales de Power BI coinciden con SQL. No se exportan textos de clientes. Las llamadas grabadas no cuentan en los indicadores de IA |
| **M12 Interfaz** | S01 se completa sin consola. Modo, rol y datos sintéticos siempre visibles. Los botones bloqueados explican por qué |

**Comprobación de M11 (19/12/2026, Power BI Desktop 2.161).** Se abrió el proyecto, se actualizaron los datos y la página Comprobación dio 17 totales iguales de 17. Con un total de SQL alterado a propósito, dio 16 de 17 y señaló la fila. La página IA se probó con 40 llamadas inventadas en una carpeta temporal; con los datos del repositorio está vacía porque todavía no hay llamadas reales. CI no puede abrir Power BI: comprueba los CSV, sus totales y que el modelo y las páginas usen campos que existen.

**Definición de terminado para cada fase:** criterios cumplidos, pruebas en CI, documentación actualizada y límites conocidos anotados.
