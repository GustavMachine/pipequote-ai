# 06. Extracción mediante IA y consumo de API

Entregables 8 y 16. Vuelve al [documento de revisión](00-revision.md).

## 1. Qué hace el modelo

Una tarea: transcribir a una estructura lo que el cliente escribió, citando de dónde sale. Es **una sola llamada, sin herramientas y sin agentes**. Todo lo demás es código.

| Se le pide | No se le pide |
|---|---|
| Separar productos, servicios y restricciones | Elegir un SKU |
| Copiar el valor literal de cada atributo | Convertir DN a NPS o normalizar |
| Indicar a qué líneas aplica cada requisito | Completar lo que falta |
| Citar bloque y texto exacto | Decir cuánta confianza tiene |
| Listar lo que no entendió | Opinar sobre equivalencias |

No se usa una confianza declarada por el modelo porque no está calibrada. Se usan señales comprobables: cita válida, valor reconocido y fila cubierta.

## 2. Proceso

```mermaid
flowchart TB
    B["Bloques"] --> R["Reemplazo de correos,<br/>teléfonos e identificadores"]
    R --> H{"¿Ya existe resultado<br/>para esta huella?"}
    H -->|"Sí"| V
    H -->|"No"| L["Modelo base con<br/>esquema estricto"]
    L --> V["Verificación determinista"]
    V --> Q{"¿Pasa?"}
    Q -->|"Sí"| OK["ExtractionResult aceptado"]
    Q -->|"No, primer intento"| T["Modelo mayor"]
    T --> V2["Verificación determinista"]
    V2 -->|"Pasa"| OK
    V2 -->|"Fallo parcial"| EX["Acepta lo válido y<br/>abre excepciones"]
    V2 -->|"Fallo total"| M["Captura manual"]
```

### Verificación determinista

| Comprobación | Detecta | Si falla |
|---|---|---|
| Esquema Pydantic | Estructura incorrecta, o un precio o una aprobación colados en la respuesta | Escala de modelo |
| `block_id` existe | Cita inventada | Se descarta el dato |
| La cita está en el bloque (ignora mayúsculas y espacios repetidos) | Texto inventado o alterado | Se descarta el dato y se abre `EVIDENCE_NOT_FOUND` |
| `value_raw` está entero dentro de la cita | Interpretación presentada como literal, o un trozo: `1/2"` de `1 1/2"`, `TP316` de `TP316L` | Igual que la anterior |
| El dato está en la fila de su partida, o en la celda unida a la que esa fila remite, en la misma columna | Mezcla de dos filas | Igual que la anterior |
| Toda fila de una tabla de materiales está recogida por alguna partida o requisito | **Omisiones**, también de filas sin cantidad o juntadas en una sola partida | Se abre `UNREFERENCED_ROW` |
| La cantidad es la de la columna de cantidad, y ninguna otra partida la usa | Confusión de columna, duplicados | La línea queda sin cantidad y se abre `EVIDENCE_NOT_FOUND` |

Una escritura ambigua, como `1.200`, la detecta después la normalización. Si la descripción no es literal, se sustituye por el texto del bloque.

**Celdas unidas de Excel.** El lector escribe `[unida con C5]` en las filas que cubre la celda. Un atributo se puede copiar citando la fila donde está escrito. Una cantidad no: no se sabe si es de cada fila o del conjunto, así que la línea queda sin cantidad.

La comprobación de omisiones importa tanto como la de citas: verificar citas detecta lo inventado, pero no lo olvidado. Fuera de las tablas, las omisiones solo se pueden medir con casos anotados; es un límite conocido.

## 3. Diseño del prompt

- **Parte fija:** función, definiciones de cada familia y atributo, reglas («si no está escrito, no lo incluyas») y tres ejemplos: uno completo, uno con datos ausentes y uno con un requisito global en el correo.
- **Parte variable:** los bloques, cada uno con su identificador, delimitados y presentados como datos del cliente.
- El prompt se guarda en [`prompts/extraction/v1.md`](../prompts/extraction/v1.md). Sus ejemplos pasan por la misma verificación que las respuestas.
- Antes de enviar se reemplazan correos, teléfonos rotulados y RUC; al volver se reponen. **Los nombres de personas y empresas sí se envían**, y no se envía el nombre del archivo ni el remitente.
- El prompt se versiona. Cambiarlo exige repetir la evaluación.
- El texto que parece una orden para el sistema se trata como contenido. Al leer el documento, una lista simple de patrones abre además el aviso `SUSPICIOUS_CONTENT`; la protección real es que el modelo no tiene permisos ([02, §6](02-arquitectura.md)).

## 4. Requisitos repartidos entre documentos

El correo y los adjuntos se envían **juntos**, para que «todas las bridas con certificado 3.1» se relacione con la tabla del Excel. El modelo devuelve el alcance (`ALL`, `CATEGORY` o `ITEMS`) y el código lo expande a líneas concretas.

Si dos documentos se contradicen, no hay prioridad automática del correo sobre el adjunto ni al revés. Se abre `SOURCE_CONFLICT` con ambas citas.

Si el conjunto supera `max_input_chars`, no se envía y se pide dividirlo o capturarlo a mano. La división automática que se había previsto no está hecha: con ventanas de un millón de tokens, el límite real es la longitud de la respuesta, y conviene medirla antes.

## 5. Modo de ejecución

| Modo | Fuente | Rótulo visible |
|---|---|---|
| `LIVE` | API de OpenAI | «Extracción en vivo», modelo y costo |
| `RECORDED` | Respuesta guardada, localizada por huella | «Demostración: respuesta grabada el … con el modelo …» |

La grabación solo sustituye a la llamada: verificación, normalización, reglas y cálculo se ejecutan de verdad. Una grabación se obtiene de una llamada real; si durante el desarrollo se usa una escrita a mano, se marca `HANDWRITTEN` y la pantalla lo indicará. **Hoy todas son `HANDWRITTEN`:** la de S01 está escrita a mano y las de S02 a S11 salen del mismo caso que genera el correo. Muestran qué hace el programa con una lectura correcta, no cómo lee un modelo. Cada una se reemplaza con `python -m pipequote.services.record data/demo/cases/s01.eml`, y el generador no sobrescribe una grabación real. S12 no tiene, a propósito. Los indicadores de IA excluyen todo lo que no sea `LIVE`.

## 6. Línea base sin IA

Hay también un extractor de alias y expresiones regulares para descripciones de una línea ([resultado](../evaluation/reports/2026-12-19-tuning-reglas.md)). Sirve para responder con datos si el modelo aporta valor y dónde. Si en tablas limpias rinde igual, se usará ahí y se reservará la API para el texto libre.

## 7. Elección de modelo

Precios consultados el 19/12/2026 en la [página oficial](https://developers.openai.com/api/docs/pricing), nivel estándar, en USD por millón de tokens:

| Modelo | Entrada | Entrada en caché | Escritura en caché | Salida | Papel propuesto |
|---|---|---|---|---|---|
| `gpt-6-luna` | 0.10 | 0.01 | 0.125 | 0.50 | Modelo base |
| `gpt-6.1-terra` | 1.00 | 0.05 | 1.25 | 5.00 | Escalamiento |
| `gpt-5.4-nano` | 0.20 | 0.02 | – | 1.25 | Alternativa por evaluar |
| `gpt-4o-mini` | 0.15 | 0.075 | – | 0.60 | Alternativa por evaluar |

Modelos, precios y límites están en [`config/models.toml`](../config/models.toml).

La elección se basa solo en precio y compatibilidad con salida estructurada. **Ningún modelo se ha probado en esta tarea.** El definitivo será el más barato que cumpla los objetivos de [11, §2](11-pruebas-metricas-aceptacion.md).

Al definir el esquema hay que tener en cuenta que el modo estricto [exige que todos los campos sean obligatorios](https://developers.openai.com/api/docs/guides/structured-outputs), con `null` para lo ausente, y que limita algunas palabras clave de JSON Schema. Las reglas que no se puedan expresar ahí se comprueban después con Pydantic.

## 8. Estimación de consumo

### Supuestos

Todos son **estimaciones previas**, no mediciones. Se reemplazarán con los tokens que informe la API.

| Supuesto | Pequeña | Base | Grande |
|---|---|---|---|
| Líneas de producto | 5 | 25 | 100 |
| Correo (tokens) | 400 | 600 | 1 000 |
| PDF: páginas a 900 tokens | 1 | 3 | 15 |
| Filas a 60 tokens | 5 | 25 | 100 |
| Sobrecosto de identificadores de bloque | 25 % | 25 % | 25 % |
| Instrucciones y esquema | 2 500 | 2 500 | 2 500 |
| **Entrada total** | **4 500** | **8 500** | **28 125** |
| Salida por línea, con citas | 220 | 220 | 220 |
| Salida de requisitos | 300 | 500 | 1 500 |
| Razonamiento facturado como salida | 1 000 | 2 000 | 5 000 |
| **Salida total** | **2 400** | **8 000** | **28 500** |

Otros supuestos: el 20 % de las solicitudes escala al modelo mayor, no se aprovecha la caché y no se usa procesamiento por lotes.

### Costo por solicitud

`costo = entrada × precio_entrada + salida × precio_salida`, más el 20 % del costo en el modelo mayor.

| USD | Pequeña | Base | Grande |
|---|---|---|---|
| Solo `gpt-6-luna` | 0.0017 | 0.0049 | 0.0171 |
| Solo `gpt-6.1-terra` | 0.0165 | 0.0485 | 0.1706 |
| **Luna con 20 % de escalamiento** | **0.0050** | **0.0146** | **0.0512** |

### Escenarios

| Uso | Cálculo | USD |
|---|---|---|
| 100 solicitudes base al mes | 100 × 0.01455 | 1.46 |
| 1 000 solicitudes base al mes | 1 000 × 0.01455 | 14.55 |
| Evaluación: 50 casos × 12 iteraciones | 600 × 0.01455 | 8.73 |
| Evaluación completa con el modelo mayor, 3 veces | 150 × 0.0485 | 7.28 |
| **Desarrollo completo, sin margen** | 8.73 + 7.28 | **16.01** |

**Límite propuesto para el desarrollo: USD 35**, algo más del doble de lo estimado.

### Qué puede cambiar la estimación

- **La salida domina el costo:** cerca del 82 % en el caso base. La causa son las citas por atributo. Si hiciera falta reducirlo, se puede citar por partida, a cambio de menor trazabilidad.
- **El razonamiento es el supuesto más incierto.** Si se triplicara, el caso base subiría a unos USD 0.0206.
- Las llamadas por lotes figuran a mitad de precio en la misma página y encajan en la evaluación, no en la demo interactiva.

### Controles de gasto

Límite de tamaño por solicitud, límite de USD en 24 horas, un solo escalamiento, reutilización por huella y registro del costo de cada llamada. Antes de llamar se comprueba que ni el peor caso supere el límite. Si una llamada se corta, OpenAI puede haberla cobrado y el registro no lo sabrá. Conviene añadir un límite de gasto en la propia cuenta de OpenAI.
