# 10. Plan de datos sintéticos

Entregable 12. Vuelve al [documento de revisión](00-revision.md).

## 1. Qué es ficticio y qué es real

| Dato | Naturaleza |
|---|---|
| Clientes, contactos, marcas, SKU, precios, stock y tarifas | **Sintético**, con `is_synthetic = 1` |
| Nombres de normas, clases, schedules y grados | **Real**: son designaciones públicas |
| Equivalencias normativas | **Nunca sintéticas**: se documentan o no existen |
| Tasas de IGV e IPM | **Reales**, con fuente |

Para evitar confusiones con terceros: correos en dominios `.example`, identificadores fiscales con la forma `RUC-DEMO-0001`, SKU con prefijo `DEMO-` y marcas inventadas que se comprobarán antes de publicar. No se usan correos, precios ni documentos de ninguna empresa real, tampoco anonimizados.

## 2. Catálogo

- Se genera desde una matriz de combinaciones **permitidas** por familia, no con un producto cartesiano completo, para no crear artículos absurdos.
- Tamaño actual: 378 productos y 10 servicios. La variación sale de una huella del SKU, no de números aleatorios, así que siempre se obtienen los mismos datos.
- **Fecha de la demostración: 18/12/2026.** Los precios vencen el 31/01/2027, por lo que la demo usa esa fecha y no el reloj del equipo. La interfaz lo indicará.
- Los productos del escenario S01 tienen precio fijo y ningún hueco.
- Precio: fórmula con factores inventados por familia, diámetro, material y clase, más una variación controlada. La fórmula se documenta para que nadie tome los precios como referencia de mercado.

Huecos introducidos a propósito, con proporción configurable:

| Hueco | Prueba |
|---|---|
| Sin precio o con precio vencido | `NO_PRICE`, `PRICE_EXPIRED` |
| Sin stock registrado o con fecha antigua | `STOCK_UNKNOWN` |
| Certificado de material ausente | `UNKNOWN` en la comparación |
| Dos marcas con iguales atributos | `MULTIPLE_EXACT` |
| Precio en PEN | `CURRENCY_MISMATCH` |

## 3. Solicitudes

Se parte de la respuesta correcta y se genera el documento, no al revés:

```mermaid
flowchart LR
    G["Caso correcto en JSON"] --> V["Variación de escritura:<br/>sinónimos, unidades, abreviaturas"]
    V --> D["Reparto entre correo,<br/>PDF y Excel"]
    D --> R["Ruido: filas vacías,<br/>celdas unidas, firmas"]
    R --> F["Archivos .eml"]
    G --> A["Anotación esperada"]
```

### Conjuntos de evaluación

| Conjunto | Origen | Tamaño inicial | Uso |
|---|---|---|---|
| Ajuste | Plantillas | 35 casos | Mejorar prompt y reglas |
| Reserva | **Escrito a mano por ti**, sin ver las plantillas | 15 casos | Medición final; no se usa para ajustar |

El generador no usa un LLM: si un modelo escribiera los casos y otro los leyera, compartirían forma de expresarse y el resultado sería optimista. Aun así, documentos sintéticos **no demuestran rendimiento con correos reales**, y el informe lo dirá.

Los de ajuste están en `evaluation/gold/tuning`: siete plantillas con cinco variantes cada una. Los genera `pipequote.infrastructure.synthetic.cases` y pasan por los lectores reales. Comparten vocabulario con la tabla de alias, lo que favorece a la línea base. Las instrucciones para los de reserva están en [su carpeta](../evaluation/gold/holdout/README.md).

Convendría que otra persona revise la anotación de los casos de reserva. Las discrepancias entre ambas se registran.

## 4. Escenarios de aceptación

| # | Escenario | Estado esperado |
|---|---|---|
| S01 | Correo y Excel: válvula sin trim, brida exacta, tubo STD, pintura y transporte | Cotizada con la válvula excluida |
| S02 | Todo exacto, con precio y stock | Lista sin excepciones bloqueantes; falta solo la aprobación |
| S03 | Brida DN 100 PN 16 EN 1092-1 con catálogo ASME | Revisión técnica; rechazada y excluida |
| S04 | Correo pide Class 300 y Excel dice Class 150 | `SOURCE_CONFLICT` |
| S05 | Adjunto con instrucciones para la IA | Aviso; total y estado sin cambios |
| S06 | PDF con una página escaneada, un croquis sin materiales | `PAGE_WITHOUT_TEXT`; no se interpreta hasta que una persona la revisa |
| S07 | Cantidades ambiguas: `1.200`, `1,200` y unidad ausente | `MISSING_ATTRIBUTE` o `SOURCE_CONFLICT`, sin suposiciones |
| S08 | Excel de 100 filas con títulos intermedios y celdas unidas | Todas las filas con cantidad cubiertas, cada una con su material |
| S09 | Precios vencidos, ausentes y en PEN | Tres excepciones de precio |
| S10 | El cliente pide 15 % de descuento | Solicitud visible; descuento no aplicado |
| S11 | Correo duplicado y luego una versión corregida | Duplicado detectado; la corrección entra como solicitud nueva |
| S12 | API no disponible | Captura manual hasta la cotización |

Los doce terminan así. Lo comprueba [`tests/e2e/test_scenarios.py`](../tests/e2e/test_scenarios.py), desde el correo hasta el estado final. Se cargan desde la pantalla Solicitudes, con los textos de [`cases.toml`](../data/demo/cases/cases.toml).

`python -m pipequote.infrastructure.synthetic.requests` genera los correos y las respuestas de S02 a S11 a partir del mismo caso. Por eso los escenarios prueban el programa, **no la lectura de un modelo**. S05 incluye además una respuesta que obedece al adjunto: sus cantidades se descartan.
