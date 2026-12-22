# 07. Excepciones, aprobación humana y cálculo

Entregable 9, más las reglas de F13. Vuelve al [documento de revisión](00-revision.md).

## 1. Idea central

Las excepciones no son errores: son el trabajo que le corresponde a una persona. El sistema debe reducir lo que hay que leer y dejar claro qué decisión se pide. Una solicitud se puede aprobar solo cuando no le quedan excepciones bloqueantes.

## 2. Catálogo de excepciones

| Código | Se abre cuando | Bloquea | Responsable | Cómo se resuelve |
|---|---|---|---|---|
| `DOC_UNREADABLE` | Archivo dañado, con contraseña o de tipo no admitido | Sí | SALES | Reemplazar el archivo o descartarlo con motivo |
| `PAGE_WITHOUT_TEXT` | Página escaneada, o con contenido que no se puede leer: formularios, notas, cuadros de texto o imágenes grandes | Sí | SALES | Transcribir lo relevante o confirmar que no contiene requisitos |
| `FORMULA_WITHOUT_VALUE` | Celda con fórmula sin resultado guardado | Sí | SALES | Ingresar el valor |
| `EXTRACTION_INVALID` | Falla el esquema tras el escalamiento | Sí | SALES | Captura manual |
| `EVIDENCE_NOT_FOUND` | Un dato del modelo no está en el documento o no corresponde a esa partida. El dato ya se descartó | Sí | SALES | Revisar el original, corregir la línea si procede y cerrar el aviso |
| `UNREFERENCED_ROW` | Fila que ninguna partida recoge, o texto que el modelo dijo no entender | Sí | SALES | Añadir la línea o cerrar el aviso como no aplicable |
| `SOURCE_CONFLICT` | Dos fuentes dan valores distintos | Sí | SALES | Elegir con motivo, normalmente tras consultar al cliente |
| `MISSING_ATTRIBUTE` | Falta un atributo crítico, la cantidad o la unidad | Sí | SALES | Ingresar el dato confirmado por el cliente |
| `NO_CANDIDATE` | No hay producto en catálogo | Sí | SALES | Excluir o dar de alta el producto |
| `MULTIPLE_EXACT` | Varios productos exactos | Sí | SALES | Elegir uno |
| `TECHNICAL_REVIEW` | Mejor dictamen `REVIEW_REQUIRED` | Sí | TECHNICAL | Aceptar la sustitución o rechazarla |
| `REQUIREMENT_UNMET` | Requisito sin respaldo en catálogo | Sí | TECHNICAL | Confirmar cumplimiento, cobrarlo como servicio o rechazarlo |
| `UOM_MISMATCH` | La unidad pedida no es la unidad de venta, por ejemplo tubos por pieza y precio por metro | Sí | SALES | Corregir cantidad y unidad tras confirmarlo con el cliente |
| `NO_PRICE` | Producto o servicio sin precio | Sí | SALES | Fijar un precio manual con motivo |
| `PRICE_EXPIRED` | El precio no está vigente en la fecha de emisión | Sí | SALES | Confirmar o reemplazar el precio |
| `CURRENCY_MISMATCH` | El precio está en otra moneda | Sí | SALES | Fijar el precio en la moneda de la cotización |
| `DISCOUNT_OVER_LIMIT` | Descuento superior al límite del rol | Sí | APPROVER | Autorizar o reducir |
| `STOCK_UNKNOWN` | No hay dato o es más antiguo que el límite configurado | No | SALES | Se muestra como «disponibilidad por confirmar» |
| `STOCK_INSUFFICIENT` | Existencia menor que la cantidad | No | SALES | Se muestra como «sujeto a reposición» |
| `SUSPICIOUS_CONTENT` | Texto que parece dirigido al sistema | No | SALES | Revisar el fragmento |
| `DOCUMENT_NOTICE` | Filas, columnas u hojas ocultas, o imágenes pequeñas que no se leen | No | SALES | Revisar el original |

Las excepciones de una línea **se deducen de su estado** cada vez que algo cambia: se abren las nuevas y se cierran las que ya no ocurren, con la persona y el motivo del cambio. Nadie cierra una excepción a mano sin resolver su causa. La excepción son las que nacen de la extracción (`EXTRACTION_INVALID`, `EVIDENCE_NOT_FOUND` y `UNREFERENCED_ROW`): no se deducen de la línea, así que las cierra una persona con motivo. Cerrarlas no rellena nada: si falta un dato crítico, ese bloqueo continúa.

### Captura manual

Si el modelo no responde, la solicitud no cambia: se puede reintentar o escribir las líneas a mano. Si responde dos veces de forma inservible, se abre `EXTRACTION_INVALID` y solo queda la captura. Los datos escritos por una persona llevan `source_type = USER` y pasan por las mismas reglas, precios y aprobación.

### Lectura de documentos

Nada se omite en silencio: lo que el programa no puede leer abre una excepción, y hay que resolverla **antes** de interpretar la solicitud. Hay tres salidas, siempre con motivo:

| Salida | Cuándo | Efecto |
|---|---|---|
| Transcribir | Página escaneada, fórmula sin resultado | Se añade el texto en la misma página o fila, marcado con su autor |
| Reemplazar el archivo | Llega una copia legible | La copia entra como documento nuevo. El anterior se conserva, pero deja de contar |
| Descartar | No contiene requisitos | Se cierra como `DISMISSED` |

Las imágenes dentro de un correo o de un Excel se avisan sin bloquear si pesan menos de 20 KB, porque suelen ser logotipos. Las mayores bloquean: pueden ser una lista fotografiada. Es un criterio aproximado.

## 3. Quién decide qué

| Acción | SALES | TECHNICAL | APPROVER |
|---|---|---|---|
| Corregir un dato extraído | Sí | Sí | No |
| Elegir entre productos exactos | Sí | Sí | No |
| Aceptar una sustitución | **No** | Sí | No |
| Aprobar una equivalencia general | No | Sí | No |
| Fijar un precio manual | Sí | No | Sí |
| Descuento dentro de su límite | Sí | No | Sí |
| Confirmar un requisito que el catálogo no representa | No | Sí | No |
| Identificar o cambiar al cliente | Sí | No | Sí |
| Proponer una equivalencia general | Sí | Sí | No |
| Excluir una línea | Propone | Propone | **Decide** |
| Reincorporar una línea | No | No | Sí |
| Aprobar la cotización | No | No | **Sí** |

Proponer una exclusión no cambia la línea ni quita su bloqueo: solo avisa al aprobador, que la acepta o la mantiene con un motivo. Quien fija un precio manual o un descuento no debería aprobar la misma cotización. En la demo, si se usa el mismo usuario simulado para ambas cosas, aparece un aviso y queda registrado.

## 4. Reglas de las decisiones

1. Toda decisión exige autor, fecha y motivo escrito.
2. Una corrección **añade** un valor con `source_type = USER`. El valor original se conserva.
3. Las decisiones caducan cuando cambia aquello en lo que se apoyaban. Se conservan con su fecha de caducidad:

   | Cambio | Decisiones que caducan |
   |---|---|
   | Atributo o familia | Todas las de la línea, que además se vuelve a comparar |
   | Producto elegido | Precio manual y descuento |
   | Unidad | Precio manual |
   | Solo la cantidad | Ninguna |
4. `INCOMPATIBLE` no tiene botón de «aceptar de todos modos».
5. Una línea excluida figura en la cotización como «no cotizada», con su motivo. Nunca desaparece sin aviso. **El cliente lee ese motivo**, así que debe redactarse para él.
6. Antes de aprobar se recalcula todo y se compara con lo preparado. Si hay bloqueos, cambió un dato, falta identificar al cliente o la oferta ya venció, no se aprueba.
7. Si el cliente, un dato o una decisión cambia después de calcular, la cotización pendiente vuelve a borrador y hay que calcularla de nuevo.
8. La aprobación guarda el contenido congelado y su huella. Todo cambio posterior crea la versión siguiente; la anterior queda reemplazada cuando se aprueba la nueva. Antes de la primera aprobación se reescribe el mismo borrador.
9. El sistema no envía nada. La persona descarga los archivos y los envía por su cuenta.
10. Un producto exacto único se elige solo. Cualquier otro caso necesita una decisión.
11. Los servicios siempre llevan precio manual: la lista de servicios es solo una referencia, porque el alcance cambia en cada pedido.
12. Una alternativa aceptada se anuncia en la cotización, con lo pedido y lo ofrecido.
13. Los documentos que no son una oferta vigente llevan una marca visible y otro nombre de archivo.

## 5. Cálculo

Aritmética exacta con enteros (céntimos, diezmilésimos de precio, puntos básicos). No se usa `float` al calcular; solo al escribir en Excel el importe ya calculado.

| Paso | Fórmula | Redondeo |
|---|---|---|
| 1. Bruto de línea | cantidad × precio unitario | 2 decimales |
| 2. Descuento de línea | bruto × descuento de línea | 2 decimales |
| 3. Neto de línea | bruto − descuento | – |
| 4. Subtotal | suma de netos | – |
| 5. Descuento global | subtotal × descuento global | 2 decimales |
| 6. Base imponible | subtotal − descuento global | – |
| 7. IGV total | base × (tasa IGV + tasa IPM) | 2 decimales |
| 8. Desglose informativo | IPM = base × tasa IPM; IGV = total del paso 7 − IPM | 2 decimales |
| 9. Total | base + IGV total | – |

- **Redondeo:** mitad hacia arriba. SUNAT no indica una regla en la [página consultada](https://orientacion.sunat.gob.pe/node/1741), así que es una política del proyecto que debería confirmar un contador antes de un uso real.
- **Los descuentos no se suman.** Primero se aplica el de línea y después el global.
- **Precios sin IGV.** Las listas se cargan como valor de venta.
- **Descuento pedido por el cliente:** se muestra como solicitud; nunca se aplica por sí solo.

### Tasa de impuesto

Datos de [SUNAT](https://orientacion.sunat.gob.pe/3053-concepto-tasa-y-operaciones-gravadas-igv-empresas), Ley N.º 32387:

| Año | IGV | IPM | Total |
|---|---|---|---|
| 2026 | 15.5 % | 2.5 % | 18 % |
| 2027 | 15.0 % | 3.0 % | 18 % |
| 2028 | 14.5 % | 3.5 % | 18 % |
| 2029 | 14.0 % | 4.0 % | 18 % |

La tasa se elige por fecha de emisión. Es una referencia para la oferta: la tasa definitiva corresponde al comprobante de pago. Si no hay tasa vigente para la fecha, el cálculo se detiene. Exoneraciones, exportación, detracciones y retenciones quedan fuera del MVP y la cotización lo indica.

## 6. Trazabilidad

Desde cualquier importe de la cotización se puede recorrer:

`quote_line → line_decision → match_candidate → match_check → line_attribute → document_block → archivo original y página`

La pantalla de historial presenta ese recorrido como una lista legible, con quién hizo cada cosa y cuándo.
