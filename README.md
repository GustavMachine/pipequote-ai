# PipeQuote AI

Convierte solicitudes desordenadas de válvulas, tuberías y accesorios (correo, Excel o PDF) en cotizaciones cuyo origen se puede comprobar, dato por dato.

Una IA transcribe los documentos, reglas fijas comparan y calculan, y las personas deciden y aprueban. **La IA no elige productos, no pone precios y no aprueba nada.**

> Proyecto de portafolio. Clientes, productos y precios son ficticios. No está listo para producción.

![Lectura: cada dato extraído está marcado en el documento original](docs/capturas/lectura.png)

**[Ver el recorrido completo en video](docs/capturas/demo.mp4)** (dos minutos, con subtítulos y sin voz): de un correo a una cotización aprobada en PDF.

## Qué resuelve

Al cotizar piping se pierden requisitos que solo estaban en el correo y se ofrecen materiales parecidos que no son iguales. PipeQuote no intenta adivinar:

- **Cada dato lleva una cita.** El programa busca el texto citado en el documento; si no está, descarta el dato. También avisa de las filas que la IA se saltó.
- **«Parecido» no basta.** Si todo coincide, el producto se propone solo. Si no, decide un técnico, con su nombre y un motivo. El programa no trae ninguna equivalencia normativa aprobada.
- **Lo que falta se pregunta.** Un precio ausente, vencido o en otra moneda detiene la línea; no se estima ni se convierte.
- **Nada sale sin aprobación.** Lo aprobado queda congelado y el programa no envía correos.

| Un técnico compara atributo por atributo | El importe lleva hasta la fila del Excel del cliente |
|---|---|
| ![Comparación técnica](docs/capturas/comparacion.png) | ![Historial](docs/capturas/historial.png) |

El resultado es una [cotización en PDF](docs/capturas/cotizacion-pdf.png) y otra en Excel, generadas del mismo registro aprobado.

## Pruébalo

Necesitas [uv](https://docs.astral.sh/uv/getting-started/installation/), que instala Python 3.12 si hace falta. En Windows:

```powershell
winget install --id astral-sh.uv
```

Descarga o clona este repositorio, abre **una terminal nueva** en su carpeta e instala las dependencias:

```powershell
uv sync
```

Abre la aplicación:

```powershell
uv run streamlit run src/pipequote/ui/app.py
```

Se abre en el navegador, solo en tu equipo; si no, entra a `http://localhost:8501`. No hace falta clave ni cuenta: la demostración reproduce respuestas guardadas.

1. Pulsa **Cargar caso de demostración S01** y luego **Interpretar la solicitud**.
2. Cambia **Rol simulado**, en la barra lateral, para decidir como ejecutivo comercial, técnico o aprobador.
3. Sigue el [recorrido paso a paso](docs/09-pantallas-guion.md#recorrido-de-s01-paso-a-paso) hasta aprobar USD 2 894.17, o prueba [los otros once casos](docs/09-pantallas-guion.md#qué-muestra-cada-caso): documentos contradictorios, instrucciones maliciosas, páginas escaneadas, correos repetidos.

Para cerrar, pulsa Ctrl+C en la terminal. Para empezar de cero, borra después `data/local/app.db`.

## Úsalo con tus correos

Haz doble clic en `abrir.cmd`. Se abre una base aparte, vacía, sin nada ficticio. Todo queda en tu equipo, en `data/local/propio`, que Git ignora.

1. En **Catálogo**, descarga la plantilla, llénala en Excel con tus productos y precios, y súbela. Antes de guardar verás qué entendió de cada uno.
2. En **Mi empresa**, escribe el nombre, el RUC y el contacto que encabezarán la cotización.
3. En **Solicitudes**, sube el correo del cliente guardado como `.eml`, o su PDF o Excel, y pulsa **Interpretar la solicitud**.
4. Resuelve los avisos en **Revisión**, escribe el cliente en **Cotización**, prepárala, apruébala y descarga el PDF y el Excel.

Este modo lee sin IA: entiende tablas y listas («10 válvulas compuerta 4" CL150…»), no frases sueltas. Lo que no entiende y parece un pedido, lo avisa para que lo escribas tú. Para leer también frases hay que [activar el modelo](docs/13-desarrollo.md#usar-un-modelo-real), que cuesta dinero y envía el texto a OpenAI.

## Cómo funciona

```mermaid
flowchart LR
    A["Correo, PDF,<br/>Excel, CSV"] --> B["Leer con página<br/>y fila de origen"]
    B --> C["IA: transcribir<br/>y citar"]
    C --> D["Comprobar citas<br/>y normalizar"]
    D --> E["Comparar con el<br/>catálogo en SQL"]
    E --> F{"¿Todo claro?"}
    F -- no --> G["Decide una<br/>persona"]
    G --> H["Calcular"]
    F -- sí --> H
    H --> I["Aprobación<br/>humana"]
    I --> J["PDF y Excel"]
```

Python 3.12, Streamlit, Pydantic, SQLite, API de OpenAI, ReportLab, XlsxWriter y Power BI. Es un solo programa con capas separadas; una prueba impide que las reglas dependan de la IA o de la interfaz.

## Qué está comprobado y qué no

| Qué | Resultado | Cuidado |
|---|---|---|
| Comparar productos | [0 falsos exactos en 7 689 pedidos construidos](evaluation/reports/2026-12-19-compatibilidad.md) | Prueba que las reglas se aplican bien, no que sean técnicamente correctas |
| Leer sin IA, como referencia | [91 % de los datos críticos recuperados y 0 falsos exactos en 35 casos](evaluation/reports/2026-12-19-tuning-reglas.md) | Casos de plantilla, que favorecen a las reglas; con texto en prosa no recupera nada |
| Leer con IA | **Sin medir** | Está construido y probado con respuestas preparadas, no con un modelo real |
| Los doce casos de demostración | Terminan como se espera, en una prueba automática | Usan respuestas preparadas |
| Ahorro de tiempo | **Sin medir** | Haría falta medir el proceso manual en una empresa |

Las pruebas corren sin red en Windows y Linux: `uv run pytest`.

## Informe de Power BI

![Página Operación del informe](powerbi/capturas/operacion.jpg)

Cuatro páginas ([operación](powerbi/capturas/operacion.jpg), [excepciones](powerbi/capturas/excepciones.jpg), [comercial](powerbi/capturas/comercial.jpg) y uso de la IA) y una de [comprobación](powerbi/capturas/comprobacion.jpg) que compara 17 totales con los calculados por SQL. La actividad es simulada: **estas cifras muestran el informe, no el rendimiento del sistema.** Cómo abrirlo: [powerbi/README.md](powerbi/README.md).

## Límites

- Compara atributos; no valida si un producto sirve para una presión, temperatura o fluido.
- No lee páginas escaneadas: las transcribe una persona.
- Los roles son simulados. No hay contraseñas ni control de acceso.
- Las reglas técnicas no las ha revisado alguien del sector, ni el cálculo de IGV un contador.

## Más información

- [Documento de revisión](docs/00-revision.md): decisiones, requerimientos cuestionados e índice de la documentación.
- [Uso y desarrollo](docs/13-desarrollo.md): configuración, clave de OpenAI, mediciones y archivos generados.
- [Fases y pendientes](docs/08-repositorio-roadmap.md#3-roadmap).
