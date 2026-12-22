# 05. Motor de compatibilidad técnica

Entregable 7. Vuelve al [documento de revisión](00-revision.md).

> Las tablas de atributos y los ejemplos técnicos son una **propuesta para tu revisión**. No sustituyen la lectura de la norma ni el criterio de un ingeniero.

## 1. Qué responde

El motor responde una sola pregunta: *¿lo que ofrecemos tiene los atributos que el cliente pidió?* No evalúa si el producto es adecuado para la presión, temperatura o fluido del servicio. Esa limitación aparecerá en la pantalla y en la cotización.

## 2. Por qué un dictamen y no un puntaje

Con un puntaje, una brida Class 300 podría obtener «93 % de coincidencia» frente a una Class 150 porque solo falla un atributo. Ese único atributo impide el montaje. El dictamen lo decide el peor resultado crítico, y un buen resultado en otro atributo no lo compensa.

## 3. Proceso

```mermaid
flowchart TB
    L["Línea normalizada"] --> S["Buscar por familia y NPS"]
    S --> N{"¿Hay candidatos?"}
    N -->|"No"| E1["NO_CANDIDATE"]
    N -->|"Sí"| C["Comparar cada atributo<br/>de category_attribute"]
    C --> D1{"¿Algún CRITICAL<br/>con MISMATCH?"}
    D1 -->|"Sí"| V1["INCOMPATIBLE"]
    D1 -->|"No"| D2{"¿Algún CRITICAL<br/>con UNKNOWN?"}
    D2 -->|"Sí"| V2["INSUFFICIENT_DATA"]
    D2 -->|"No"| D3{"¿Algo distinto de MATCH<br/>en CRITICAL o CONTROLLED,<br/>o un dato INFERRED?"}
    D3 -->|"Sí"| V3["REVIEW_REQUIRED"]
    D3 -->|"No"| V4["EXACT"]
```

**La búsqueda es amplia y la comparación es estricta.** Para encontrar candidatos se puede usar la correspondencia DN–NPS en cualquier contexto; así una brida DN 100 PN 16 muestra las NPS 4 del catálogo. Encontrar un candidato no dice nada sobre su compatibilidad.

### Paso 1. Comparación por atributo

| Resultado | Cuándo | Ejemplo |
|---|---|---|
| `MATCH` | Valores canónicos idénticos | `CLASS:150` y `CLASS:150` |
| `EQUIVALENT` | Existe una equivalencia `APPROVED` cuyas condiciones se cumplen | Requiere registro y revisor |
| `NOT_COMPARABLE` | Sistemas de designación distintos y sin relación aprobada | `PN:16` y `CLASS:150` |
| `MISMATCH` | Mismo sistema y valor distinto, o relación `NOT_EQUIVALENT` aprobada | `CLASS:300` y `CLASS:150` |
| `UNKNOWN` | Falta el valor en la solicitud o en el catálogo | Trim no indicado |

`NOT_COMPARABLE` es la respuesta honesta cuando el sistema no tiene conocimiento verificado: no afirma que sirve ni que no sirve. **Va a revisión técnica.**

### Paso 2. Dictamen del candidato

El orden de evaluación es fijo, según el diagrama.

| Dictamen | Consecuencia |
|---|---|
| `EXACT` | Un único candidato exacto se propone sin revisión técnica. Si hay varios, elige una persona |
| `REVIEW_REQUIRED` | Decide el revisor técnico, con la comparación a la vista |
| `INSUFFICIENT_DATA` | Se pide el dato al cliente o se excluye la línea |
| `INCOMPATIBLE` | No se puede aceptar. Si la regla está mal, se corrige la regla y se vuelve a evaluar |

`EXACT` tampoco aprueba nada por sí mismo: la cotización completa siempre necesita la aprobación comercial.

### Paso 3. Orden de presentación

Primero por dictamen (`EXACT`, `REVIEW_REQUIRED`, `INSUFFICIENT_DATA`, `INCOMPATIBLE`). Dentro de cada uno: menos diferencias críticas, menos diferencias controladas, con stock y SKU. Una equivalencia aprobada no cuenta como diferencia. El orden es visual y no cambia el dictamen.

**Los empates se muestran como empates.** Para un tubo «STD», las opciones SCH 40, 80 y 160 quedan en el mismo nivel, porque no hay una equivalencia aprobada que las distinga. El técnico elige entre ellas, y la pantalla no trae ninguna elegida. Una equivalencia `PROPOSED` tampoco altera el orden.

## 4. Atributos por familia

**C** crítico, **K** controlado, **I** informativo, **–** no aplica.

| Atributo | VALVE | PIPE | FLANGE | ELBOW | TEE | REDUCER |
|---|---|---|---|---|---|---|
| `type` | C | – | C | C | C | C |
| `nps` | C | C | C | C | C | C |
| `nps_2` (diámetro menor o derivación) | – | – | – | – | C | C |
| `class` | C | – | C | – | – | – |
| `schedule` | K | C | C (solo WN) | C | C | C |
| `material` | C | C | C | C | C | C |
| `manufacture` (con o sin costura) | – | C | – | K | K | K |
| `ends` | C | K | – | C | C | C |
| `face` | C (solo extremos bridados) | – | C | – | – | – |
| `trim` | C | – | – | – | – | – |
| `bore` (paso total o reducido) | C (solo bola) | – | – | – | – | – |
| `operation` | K | – | – | – | – | – |
| `design_std` | C | – | – | – | – | – |
| `dim_std` | K | C | C | C | C | C |
| `certificate` | K | K | K | K | K | K |
| `brand` | I | I | I | I | I | I |

Notas:

- `type` distingue, por ejemplo, compuerta, globo, bola y retención; WN, SO y BL; codo de 45° o 90° y radio largo o corto; reducción concéntrica o excéntrica.
- Los atributos `K` solo se comparan si el cliente los pidió. Lo mismo ocurre con uno que la familia no contempla, como el schedule en una brida SO: si lo pidió, se controla. Los `C` se exigen siempre: si el cliente no los indicó, el resultado es `UNKNOWN`.
- Si el cliente pide una marca concreta, `brand` pasa a `K` en esa línea.
- Un requisito adicional sin atributo en el catálogo (por ejemplo, NACE MR0175) genera `REQUIREMENT_UNMET`. Nunca se supone cumplido.

**Pregunta abierta para ti:** exigir siempre el trim y el paso en válvulas hará que muchas solicitudes queden como `INSUFFICIENT_DATA`. Es prudente, pero conviene contrastarlo con la práctica de tu sector.

## 5. Normalización frente a equivalencia

Son dos cosas distintas y viven en módulos distintos.

| | Normalización (M04) | Equivalencia (M06) |
|---|---|---|
| Qué cambia | La escritura del mismo valor | El valor |
| Ejemplos | `4"`, `4 pulg`, `NPS 4` → `NPS:4`; `#150`, `CL150` → `CLASS:150`; `sin costura`, `SMLS` → `SEAMLESS` | `WALL:STD` y `SCH:40`; `PN` y `Class`; un grado y otro |
| Quién la define | Tabla de alias versionada | Registro con norma, edición, condiciones y revisor |
| Revisión por línea | No | Sí, siempre |

**Serie S.** `SCH 40S` (inoxidable, ASME B36.19M) se guarda como `SCHS:40`, distinto de `SCH:40`. Compararlos da `NOT_COMPARABLE`, no una coincidencia.

**Términos ambiguos.** «Check» no indica el tipo de retención y «codo 90°» no indica el radio. No tienen alias: quedan pendientes de aclarar.

**Datos expresados de otra forma.** Hay tres deducciones y ninguna corrige lo que escribió el cliente:

| Si la solicitud dice | Se completa | Confianza |
|---|---|---|
| Tee recta o igual | `nps_2` igual a `nps` | La misma que `nps` |
| Válvula con cara RF, FF o RTJ | Extremos bridados | `VERIFIED`: solo una brida tiene esa cara |
| Norma ASME B16.9 | Extremos a tope (BW) | `INFERRED`: depende del alcance de la norma, pendiente de que lo confirmes |

**Reducciones escritas al revés.** `nps` es siempre el diámetro mayor. Si la solicitud dice `2" x 4"`, la versión actual no lo reordena y no encontrará candidato; la extracción (F4) debe asignar el mayor a `nps`.

**Unidad por el nombre.** «10 válvulas», «4 bridas» o «6 codos» son unidades. «10 tubos» no tiene unidad: pueden ser piezas o metros, y se pregunta.

**Números sin unidad o ambiguos.** Un diámetro «4» sin comillas se lee como `NPS:4`, pero `INFERRED`. Una cantidad como `1.200` puede significar 1200 o 1.2: queda sin valor y la aclara una persona.

**DN y NPS** están en el límite. La conversión se trata así:

| Contexto de la línea | Tratamiento de `DN 100` |
|---|---|
| Norma dimensional ASME indicada | Se convierte a `NPS:4` con la tabla de designaciones, como `VERIFIED` |
| Sin norma dimensional | Se convierte como `INFERRED`; la línea va a revisión |
| Norma DIN, EN, ISO o JIS | Se conserva `DN:100`, sin convertir |

El motivo es que la designación coincide, pero el diámetro exterior puede no coincidir entre sistemas. La tabla DN–NPS está en `size_designation` como `PROPOSED`: hasta que la contrastes con la norma y la apruebes, sirve para buscar candidatos, pero toda conversión queda como `INFERRED`.

## 6. Equivalencias normativas

```mermaid
stateDiagram-v2
    [*] --> PROPOSED: persona la registra con su fuente
    PROPOSED --> APPROVED: revisor contrasta la norma y firma
    PROPOSED --> RETIRED: descartada
    APPROVED --> RETIRED: nueva edición o error
    RETIRED --> [*]
```

- El motor solo lee registros `APPROVED`. Los demás se muestran como información.
- La relación es **dirigida**. Que B pueda sustituir a A no implica lo contrario.
- Las condiciones acotan la regla a una familia o a valores del producto ofrecido, por ejemplo `{"category": ["PIPE"], "nps": ["NPS:4"]}`.
- `NOT_EQUIVALENT` también se registra y se firma. Sirve para bloquear confusiones frecuentes.
- Al aprobar o retirar un registro se comparan otra vez las líneas afectadas de las solicitudes sin cotización aprobada, y caducan sus decisiones. Las cotizaciones aprobadas no cambian, pero si la equivalencia que usaron se retiró, el historial lo señala.
- Quien la aprueba declara que contrastó la norma citada. El programa no puede comprobarlo.
- Aceptar una sustitución en una línea **no crea** una equivalencia general. Son decisiones separadas.

### Fichas iniciales, todas en `PROPOSED`

Son hipótesis de trabajo y **el programa no las trae cargadas**: hay que proponerlas en la pantalla Equivalencias. Ninguna tiene efecto hasta que las contrastes con la norma y la firmes.

| Tema | Hipótesis | Qué contrastar |
|---|---|---|
| STD y SCH 40 | Mismo espesor en un rango de NPS, no en todos | Tabla dimensional de ASME B36.10M y el límite exacto de NPS |
| XS y SCH 80 | Igual que el anterior, con otro límite | ASME B36.10M |
| Bridas PN (EN 1092-1) y Class (ASME B16.5) | `NOT_EQUIVALENT`: difieren en dimensiones y pernos | Ambas normas. Fuentes secundarias lo respaldan, pero discrepan en algunas cifras |
| Bridas JIS B2220 y ASME B16.5 | `NOT_EQUIVALENT` | Ambas normas, por tamaño |
| Normas DIN de bridas retiradas | Reemplazadas por EN 1092-1; depende del número DIN | Estado de cada norma en el catálogo del organismo |
| 316 y 316L | Solo con certificado de doble grado | Especificación ASTM del producto y certificado |
| A105, A216 WCB, A106-B y A234 WPB | Son especificaciones para formas distintas (forja, fundición, tubo, accesorio), no sustitutos entre sí | Alcance de cada ASTM |
| API 600, API 6D y ASME B16.34 | Alcances distintos; nombrar una no satisface otra | Alcance de cada norma |
| Certificado EN 10204 3.2 cuando se pide 3.1 | Podría cubrirlo; al revés, no | EN 10204 y aceptación del cliente |

## 7. Casos de referencia

Serán pruebas unitarias desde la primera versión. Salvo lo indicado, los demás atributos coinciden.

| # | Pedido | Ofrecido | Resultado esperado |
|---|---|---|---|
| K1 | Brida WN NPS 4 CL150 RF SCH 40 A105 B16.5 | Idéntica | `EXACT` |
| K2 | Brida Class 300 | Class 150 | `INCOMPATIBLE` |
| K3 | Brida Class 150 | Class 300 | `INCOMPATIBLE`. Una clase mayor no es una mejora intercambiable en una unión bridada |
| K4 | Válvula sin trim | Trim conocido | `INSUFFICIENT_DATA` |
| K5 | Tubo STD | SCH 40, sin equivalencia aprobada | `REVIEW_REQUIRED` |
| K6 | Tubo STD | SCH 40, con equivalencia aprobada | `REVIEW_REQUIRED`, con su sustento |
| K7 | Brida DN 100 PN 16 EN 1092-1 | NPS 4 Class 150 B16.5 | `REVIEW_REQUIRED` con tres `NOT_COMPARABLE`; `INCOMPATIBLE` si se aprueba la ficha `NOT_EQUIVALENT` |
| K8 | Brida RTJ | RF | `INCOMPATIBLE` |
| K9 | Codo radio largo | Radio corto | `INCOMPATIBLE` |
| K10 | Brida con certificado 3.1 | Catálogo sin dato de certificado | `REVIEW_REQUIRED` |
| K11 | Clase distinta y trim ausente | – | `INCOMPATIBLE`. La discrepancia tiene prioridad |
| K12 | Dos marcas con todos los atributos iguales | – | Dos `EXACT` y elección humana |

**Propiedades que deben cumplirse siempre:** añadir una discrepancia crítica nunca mejora el dictamen; quitar un dato crítico pedido, o cualquier dato del catálogo, nunca convierte otro dictamen en `EXACT`; el orden de los candidatos o atributos no altera el resultado.
