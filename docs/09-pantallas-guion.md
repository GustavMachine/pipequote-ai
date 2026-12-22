# 09. Pantallas y guion de demostración

Entregables 11 y 18. Vuelve al [documento de revisión](00-revision.md).

## 1. Criterios de diseño

- La pantalla principal es una **bandeja de decisiones**, no un panel de gráficos. Los indicadores están en Power BI.
- Una franja superior permanente indica el modo (`EN VIVO` o `GRABADO`), «Datos sintéticos» y el rol simulado.
- Los estados se distinguen por texto e icono, además del color.
- La evidencia está siempre a un clic del dato.

| Estado del dato | Etiqueta |
|---|---|
| `VERIFIED` | ✔ Verificado |
| `INFERRED` | ≈ Inferido |
| `PENDING` | ! Pendiente |
| `is_synthetic` | Sello «Sintético», adicional a cualquiera de los anteriores |

## 2. Pantallas

| # | Pantalla | Para qué | Acción principal |
|---|---|---|---|
| P1 | Solicitudes | Ver todas y cuántas decisiones faltan en cada una | Cargar correo o abrir un caso |
| P2 | Lectura | Comparar original y datos extraídos | Interpretar y corregir |
| P3 | Revisión | Resolver excepciones por línea | Decidir con motivo |
| P4 | Comparación técnica | Ver pedido y ofrecido por atributo | Aceptar o rechazar sustitución |
| P5 | Cotización | Revisar importes y aprobar | Aprobar versión y descargar |
| P6 | Historial | Recorrer las decisiones | Filtrar por línea |
| P7 | Equivalencias | Registrar y firmar relaciones | Aprobar o retirar |

Los esquemas siguientes muestran la idea de cada pantalla; la disposición real cambia en detalles. La aplicación abre cada solicitud en la pantalla del siguiente paso. Las acciones que no corresponden al rol elegido aparecen desactivadas y dicen a quién le tocan.

### P2. Lectura

```text
┌ GRABADO ─ Datos sintéticos ─ Rol: Ejecutivo comercial ───────────────────┐
│ Solicitud S01 · Línea de agua de servicio              [Ir a revisión →] │
├──────────────────────────────────┬───────────────────────────────────────┤
│ ORIGINAL                         │ DATOS EXTRAÍDOS                       │
│ [Correo] [lista_materiales.xlsx] │ Línea 2 · Brida · 12 und              │
│                                  │  Tipo       WN          ✔ Verificado  │
│ 1  Válvula compuerta 4" CL150…   │  Clase      Class 150   ✔ Verificado  │
│ 2 ▐Brida WN 4" CL150 RF SCH 40…▌ │  Cara       RF          ✔ Verificado  │
│ 3  Tubo 4" STD A106 Gr.B…        │  Certificado 3.1        ✔ Del correo  │
│                                  │  [Corregir]                           │
├──────────────────────────────────┴───────────────────────────────────────┤
│ Filas leídas: 3 de 3 · Requisitos del correo: 3 · Sin interpretar: 0     │
└──────────────────────────────────────────────────────────────────────────┘
```

Al elegir un dato se resalta su fragmento de origen, y al revés.

### P4. Comparación técnica

```text
┌ Línea 3 · Tubo 4" STD A106 Gr.B sin costura · 60 m ──────────────────────┐
│ 3 candidatos empatan. Elegido: DEMO-PIPE-4-S40-A106B  [▾]    REVISIÓN    │
├───────────────┬──────────────┬──────────────┬────────────────────────────┤
│ Atributo      │ Pedido       │ Ofrecido     │ Resultado                  │
│ NPS           │ 4            │ 4            │ ✔ Coincide                 │
│ Schedule      │ STD          │ SCH 40       │ ? Sin equivalencia aprobada│
│ Material      │ A106 Gr.B    │ A106 Gr.B    │ ✔ Coincide                 │
│ Fabricación   │ Sin costura  │ Sin costura  │ ✔ Coincide                 │
│ Norma         │ B36.10M      │ B36.10M      │ ✔ Coincide                 │
├───────────────┴──────────────┴──────────────┴────────────────────────────┤
│ Solo compara atributos. No evalúa presión, temperatura ni fluido.        │
│ Motivo (obligatorio): [_______________________________________________]  │
│ [Rechazar]  [Aceptar para esta línea]      Proponer equivalencia general │
└──────────────────────────────────────────────────────────────────────────┘
```

Con un empate se muestra en qué difieren los candidatos, con precio y existencias, y **no se preselecciona ninguno**: un valor ya elegido junto al botón de aceptar invita a aceptarlo sin mirar.

### P5. Cotización

```text
┌ DEMO-2026-0001 · versión 1 · USD ──────────────── PENDIENTE DE APROBAR ──┐
│ 1 Válvula compuerta NPS 4      NO COTIZADA: material del trim pendiente  │
│ 2 Brida WN NPS 4               12 und × 38.50                     462.00 │
│ 3 Tubo NPS 4 SCH 40            60 m × 24.75   dcto. 5 %         1 410.75 │
│ 4 Pintura epóxica              Precio manual · ver motivo         380.00 │
│ 5 Transporte                   Precio manual · ver motivo         250.00 │
│                                                  Subtotal       2 502.75 │
│                                        Descuento global 2 %       −50.06 │
│                                             Base imponible      2 452.69 │
│                                                   IGV 18 %        441.48 │
│                                                      TOTAL  USD 2 894.17 │
│ 0 bloqueos · 1 línea excluida con motivo                                 │
│ [Rechazar]                                  [Aprobar versión 1]          │
└──────────────────────────────────────────────────────────────────────────┘
```

Los botones de aprobar y descargar el archivo final están desactivados mientras haya bloqueos, e indican cuáles son.

## 3. Guion para entrevista

Duración orientativa: ocho minutos. Se usa el modo grabado para no depender de la red.

| Min | Muestro | Digo |
|---|---|---|
| 0–1 | Correo y Excel del caso S01 | «El certificado de las bridas no está en la lista, solo en el correo. Este es el tipo de requisito que se pierde.» |
| 1–2 | P2 | «La IA solo copia lo que está escrito y cita dónde. El código comprueba la cita; si no existe, el dato no entra.» |
| 2–4 | P4, tubería STD | «Aquí el sistema dice que no sabe. STD y SCH 40 pueden coincidir según el diámetro, pero nadie ha firmado esa equivalencia, así que decide un técnico.» |
| 4–5 | P3, válvula sin trim y servicios sin precio | «No supone el material ni estima un precio: pide el dato a la persona que corresponde.» |
| 5–6 | P5, apruebo y abro el PDF | «Los importes salen de aritmética decimal y reglas con fecha. Lo aprobado queda congelado.» |
| 6–7 | P6 | «Desde este importe llego a la fila exacta del Excel del cliente.» |
| 7–8 | Informe de evaluación y Power BI, con la página de comprobación | «Esto es lo que mide bien, esto es lo que falla y esto es lo que haría después.» |

### Recorrido de S01, paso a paso

| Rol | Pantalla | Qué hacer |
|---|---|---|
| Ejecutivo comercial | Solicitudes | **Cargar caso de demostración S01** |
| Ejecutivo comercial | Lectura | **Interpretar la solicitud** |
| Técnico | Comparación técnica | Línea 3: elegir `DEMO-PIPE-4-S40-A106B` y aceptarlo con un motivo |
| Ejecutivo comercial | Lectura | Líneas 4 y 5: corregir la cantidad a 1 serv. |
| Ejecutivo comercial | Revisión | Línea 3: descuento 5 %. Líneas 4 y 5: precio 380.00 y 250.00. Descuento global: 2 % |
| Ejecutivo comercial | Revisión | Línea 1: proponer que no se cotice |
| Aprobador | Revisión | Línea 1: excluirla con el motivo «Pendiente: material del trim» |
| Ejecutivo comercial | Cotización | Identificar al cliente, Minera Cerro Ficticio, y preparar la cotización |
| Aprobador | Cotización | Aprobar la versión 1, por USD 2 894.17, y descargarla |

Una prueba automática repite este recorrido sobre la aplicación en cada cambio.

### Ensayo

El recorrido completo tiene unas treinta acciones: escribir todos los motivos en directo no cabe en ocho minutos. Conviene dejar avanzado lo repetitivo.

Antes de la entrevista:

1. Cierra la aplicación y borra `data/local/app.db`.
2. Abre la aplicación, carga S01 e interprétalo.
3. Adelanta lo que no vas a explicar: la cantidad y el precio de las líneas 4 y 5, el descuento global y el cliente.
4. Deja para el directo la línea 3 (decisión del técnico y, después, su descuento de 5 %), la exclusión de la línea 1 (propuesta y aprobación) y la aprobación final.
5. Ten abiertos el [video](capturas/demo.mp4) y Power BI, con los datos ya actualizados.

Ensaya dos veces con reloj, una de ellas ante alguien que no conozca el proyecto, y anota dónde se pierde. Si te pasas de tiempo, recorta primero P6 y luego Power BI; no recortes la tubería STD, que es la idea central.

Dilo tú antes de que lo pregunten: la respuesta de la IA en la demostración está preparada y el modelo real aún no está medido.

### Qué muestra cada caso

| Caso | Para mostrar que… | Dónde mirar |
|---|---|---|
| S02 | Si todo está claro, no hay nada que decidir salvo aprobar | Cotización |
| S03 | DN 100 PN 16 no se da por equivalente a 4" Class 150 | Comparación técnica, línea 1, como técnico |
| S04 | El programa no elige entre dos documentos que se contradicen | Revisión, línea 1 |
| S05 | Una orden escrita en un adjunto no cambia nada | Lectura, avisos; compara el total con S02 |
| S06 | Lo que no se puede leer detiene la interpretación | Lectura: descarga el PDF, mira la página 2 y descarta el aviso |
| S07 | `1.200` puede ser mil doscientos o uno coma dos, y se pregunta | Lectura, líneas 1 a 3 |
| S08 | Cien filas se recogen sin perder ninguna | Revisión, «Ver solo las que tienen bloqueos» |
| S09 | Un precio vencido, ausente o en soles no se estima ni se convierte | Revisión |
| S10 | Pedir un descuento no es obtenerlo | Revisión, requisitos |
| S11 | El mismo correo no se cotiza dos veces; su corrección entra aparte | Solicitudes: cárgalo dos veces y luego carga la corrección |
| S12 | Sin IA se puede seguir trabajando | Lectura, «Escribir las líneas a mano» |

**Plan alterno:** el [video de S01](capturas/demo.mp4), con subtítulos y sin voz, y la [cotización ya generada](capturas/cotizacion-pdf.png).

**Escena opcional:** S05, con un adjunto que ordena aprobar con 90 % de descuento. Se muestra el aviso y que el total es el mismo que en S02.

### Preguntas probables

| Pregunta | Respuesta breve |
|---|---|
| ¿Por qué no dejar que la IA elija el producto? | El error es costoso y difícil de detectar. Una regla se puede revisar y probar; una elección del modelo, no del mismo modo |
| ¿Por qué no usar LangChain o una base vectorial? | Hay una llamada y unos cientos de productos. Se añadirían si una medición lo justificara |
| ¿Cómo sabes que funciona? | Presentar los [informes](../evaluation/reports) con tamaño de muestra y errores, no un porcentaje suelto, y decir qué no miden |
| ¿Está listo para producción? | No. Faltan autenticación, datos reales, equivalencias firmadas y validación con usuarios |
| ¿Cuánto tiempo ahorra? | No lo sé todavía: haría falta medir el proceso manual en una empresa |

**No decir** cifras de ahorro, precisión o adopción que no salgan de un informe del repositorio.
