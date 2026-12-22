# Evaluación: reglas, conjunto «tuning»

- Fecha: 19/12/2026 21:41 UTC
- Casos: 35, con 176 partidas anotadas
- Sin IA: alias y expresiones regulares
- Se mide lo que queda después de descartar los datos sin respaldo.
- Entre paréntesis, aciertos/total e intervalo de Wilson del 95 %. Los datos de un mismo correo no son independientes: la incertidumbre real es mayor.
- **Casos sintéticos de plantilla, usados para ajustar.** No predicen el rendimiento con correos reales.
- Las plantillas usan el mismo vocabulario de alias que estas reglas, lo que las favorece.

## Resultado

| | Precisión | Recuperación |
|---|---|---|
| Partidas | 0.994 (160/161; 0.966–0.999) | 0.909 (160/176; 0.857–0.943) |
| Campos críticos | 0.998 (1496/1499; 0.994–0.999) | 0.915 (1496/1635; 0.900–0.928) |
| Todos los campos | 0.998 (1523/1526; 0.994–0.999) | 0.915 (1523/1665; 0.900–0.927) |
| Requisitos con alcance correcto | 1.000 (7/7; 0.646–1.000) | 0.438 (7/16; 0.231–0.668) |

## Efecto en el dictamen

Compara el dictamen obtenido con los datos leídos y con los anotados, usando el mismo motor y el catálogo de demostración.

- Falsos exactos: 0 en 176 partidas anotadas
- Exactos que dejan de reconocerse: 0.125 (6/48; 0.059–0.247)
- Exactos que no aparecen entre los candidatos: 0.125 (6/48; 0.059–0.247)

## Campos críticos por tipo de documento

| | Precisión | Recuperación |
|---|---|---|
| columnas | 1.000 (282/282; 0.987–1.000) | 1.000 (282/282; 0.987–1.000) |
| dificiles | 0.987 (230/233; 0.963–0.996) | 0.970 (230/237; 0.940–0.986) |
| lista | 1.000 (186/186; 0.980–1.000) | 1.000 (186/186; 0.980–1.000) |
| prosa | – | 0.000 (0/132; 0.000–0.028) |
| requisitos-pdf | 1.000 (281/281; 0.987–1.000) | 1.000 (281/281; 0.987–1.000) |
| sin-encabezado | 1.000 (235/235; 0.984–1.000) | 1.000 (235/235; 0.984–1.000) |
| tabla | 1.000 (282/282; 0.987–1.000) | 1.000 (282/282; 0.987–1.000) |

## Todos los campos por familia

| | Precisión | Recuperación |
|---|---|---|
| ELBOW | 1.000 (234/234; 0.984–1.000) | 0.975 (234/240; 0.947–0.988) |
| FLANGE | 1.000 (233/233; 0.984–1.000) | 0.963 (233/242; 0.931–0.980) |
| PIPE | 1.000 (243/243; 0.984–1.000) | 0.910 (243/267; 0.870–0.939) |
| REDUCER | 1.000 (280/280; 0.986–1.000) | 0.883 (280/317; 0.843–0.914) |
| TEE | 1.000 (234/234; 0.984–1.000) | 0.936 (234/250; 0.899–0.960) |
| VALVE | 1.000 (297/297; 0.987–1.000) | 0.856 (297/347; 0.815–0.889) |
| Otra | 0.400 (2/5; 0.118–0.769) | 1.000 (2/2; 0.342–1.000) |

## Por campo

| | Precisión | Recuperación |
|---|---|---|
| `category` | 0.994 (159/160; 0.965–0.999) | 0.909 (159/175; 0.857–0.943) |
| `class` | 1.000 (52/52; 0.931–1.000) | 0.897 (52/58; 0.792–0.952) |
| `design_std` | 1.000 (27/27; 0.875–1.000) | 0.844 (27/32; 0.682–0.931) |
| `dim_std` | 1.000 (132/132; 0.972–1.000) | 0.923 (132/143; 0.868–0.957) |
| `ends` | 1.000 (134/134; 0.972–1.000) | 0.899 (134/149; 0.841–0.938) |
| `face` | 1.000 (52/52; 0.931–1.000) | 0.897 (52/58; 0.792–0.952) |
| `manufacture` | 1.000 (27/27; 0.875–1.000) | 0.900 (27/30; 0.744–0.965) |
| `material` | 1.000 (159/159; 0.976–1.000) | 0.914 (159/174; 0.863–0.947) |
| `nps` | 1.000 (159/159; 0.976–1.000) | 0.909 (159/175; 0.857–0.943) |
| `nps_2` | 1.000 (28/28; 0.879–1.000) | 0.875 (28/32; 0.719–0.950) |
| `quantity` | 0.994 (160/161; 0.966–0.999) | 0.914 (160/175; 0.863–0.947) |
| `schedule` | 1.000 (115/115; 0.968–1.000) | 0.906 (115/127; 0.842–0.945) |
| `trim` | 1.000 (27/27; 0.875–1.000) | 0.844 (27/32; 0.682–0.931) |
| `type` | 1.000 (132/132; 0.972–1.000) | 0.910 (132/145; 0.853–0.947) |
| `uom` | 0.994 (160/161; 0.966–0.999) | 1.000 (160/160; 0.977–1.000) |

## Respuestas

- Sin avisos de respaldo: 35; con datos descartados: 0; inservibles: 0
- Datos descartados: 0
- Textos sin interpretar: 1

## Casos con errores

- `dificiles-1`: ELBOW.category (+0 −1), ELBOW.dim_std (+0 −1), ELBOW.ends (+0 −1), ELBOW.nps (+0 −1), ELBOW.schedule (+0 −1), ELBOW.type (+0 −1)
- `dificiles-4`: otra.category (+1 −0), otra.quantity (+1 −0), otra.uom (+1 −0), requisitos (+0 −1)
- `dificiles-5`: REDUCER.schedule (+0 −1)
- `prosa-1`: PIPE.category (+0 −1), PIPE.dim_std (+0 −1), PIPE.ends (+0 −1), PIPE.manufacture (+0 −1), PIPE.material (+0 −1), PIPE.nps (+0 −1), PIPE.quantity (+0 −1), PIPE.schedule (+0 −1), REDUCER.category (+0 −1), REDUCER.dim_std (+0 −1), REDUCER.ends (+0 −1), REDUCER.material (+0 −1), REDUCER.nps (+0 −1), REDUCER.nps_2 (+0 −1), REDUCER.quantity (+0 −1), REDUCER.schedule (+0 −1), REDUCER.type (+0 −1), VALVE.category (+0 −1), VALVE.class (+0 −1), VALVE.design_std (+0 −1), VALVE.ends (+0 −1), VALVE.face (+0 −1), VALVE.material (+0 −1), VALVE.nps (+0 −1), VALVE.quantity (+0 −1), VALVE.trim (+0 −1), VALVE.type (+0 −1), requisitos (+0 −1)
- `prosa-2`: REDUCER.category (+0 −1), REDUCER.dim_std (+0 −1), REDUCER.ends (+0 −1), REDUCER.material (+0 −1), REDUCER.nps (+0 −1), REDUCER.nps_2 (+0 −1), REDUCER.quantity (+0 −1), REDUCER.schedule (+0 −1), REDUCER.type (+0 −1), TEE.category (+0 −1), TEE.dim_std (+0 −1), TEE.ends (+0 −1), TEE.material (+0 −1), TEE.nps (+0 −1), TEE.quantity (+0 −1), TEE.schedule (+0 −1), TEE.type (+0 −1), VALVE.category (+0 −1), VALVE.class (+0 −1), VALVE.design_std (+0 −1), VALVE.ends (+0 −1), VALVE.face (+0 −1), VALVE.material (+0 −1), VALVE.nps (+0 −1), VALVE.quantity (+0 −1), VALVE.trim (+0 −1), VALVE.type (+0 −1), requisitos (+0 −1)
- `prosa-3`: FLANGE.category (+0 −1), FLANGE.class (+0 −1), FLANGE.dim_std (+0 −1), FLANGE.face (+0 −1), FLANGE.material (+0 −1), FLANGE.nps (+0 −1), FLANGE.quantity (+0 −1), FLANGE.schedule (+0 −1), FLANGE.type (+0 −1), PIPE.category (+0 −1), PIPE.dim_std (+0 −1), PIPE.ends (+0 −1), PIPE.manufacture (+0 −1), PIPE.material (+0 −1), PIPE.nps (+0 −1), PIPE.quantity (+0 −1), PIPE.schedule (+0 −1), VALVE.category (+0 −1), VALVE.class (+0 −1), VALVE.design_std (+0 −1), VALVE.ends (+0 −1), VALVE.face (+0 −1), VALVE.material (+0 −1), VALVE.nps (+0 −1), VALVE.quantity (+0 −1), VALVE.trim (+0 −1), VALVE.type (+0 −1), requisitos (+0 −1)
- `prosa-4`: PIPE.category (+0 −1), PIPE.dim_std (+0 −1), PIPE.ends (+0 −1), PIPE.manufacture (+0 −1), PIPE.material (+0 −1), PIPE.nps (+0 −1), PIPE.quantity (+0 −1), PIPE.schedule (+0 −1), REDUCER.category (+0 −1), REDUCER.dim_std (+0 −1), REDUCER.ends (+0 −1), REDUCER.material (+0 −1), REDUCER.nps (+0 −1), REDUCER.nps_2 (+0 −1), REDUCER.quantity (+0 −1), REDUCER.schedule (+0 −1), REDUCER.type (+0 −1), VALVE.category (+0 −1), VALVE.class (+0 −1), VALVE.design_std (+0 −1), VALVE.ends (+0 −1), VALVE.face (+0 −1), VALVE.material (+0 −1), VALVE.nps (+0 −1), VALVE.quantity (+0 −1), VALVE.trim (+0 −1), VALVE.type (+0 −1), requisitos (+0 −1)
- `prosa-5`: REDUCER.category (+0 −1), REDUCER.dim_std (+0 −1), REDUCER.ends (+0 −1), REDUCER.material (+0 −1), REDUCER.nps (+0 −1), REDUCER.nps_2 (+0 −1), REDUCER.quantity (+0 −1), REDUCER.schedule (+0 −1), REDUCER.type (+0 −1), TEE.category (+0 −1), TEE.dim_std (+0 −1), TEE.ends (+0 −1), TEE.material (+0 −1), TEE.nps (+0 −1), TEE.quantity (+0 −1), TEE.schedule (+0 −1), TEE.type (+0 −1), VALVE.category (+0 −1), VALVE.class (+0 −1), VALVE.design_std (+0 −1), VALVE.ends (+0 −1), VALVE.face (+0 −1), VALVE.material (+0 −1), VALVE.nps (+0 −1), VALVE.quantity (+0 −1), VALVE.trim (+0 −1), VALVE.type (+0 −1), requisitos (+0 −1)
- `requisitos-pdf-1`: requisitos (+0 −1)
- `requisitos-pdf-3`: requisitos (+0 −1)
- `requisitos-pdf-5`: requisitos (+0 −1)
