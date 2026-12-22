# 13. Uso y desarrollo

Vuelve al [README](../README.md). La instalación está allí; todos los comandos se ejecutan en la carpeta del proyecto.

## 1. Configuración

Está en [config/app.toml](../config/app.toml). De fábrica reproduce respuestas guardadas y toma el 18/12/2026 como fecha de hoy, para que los precios ficticios sigan vigentes. Una solicitud sin respuesta guardada se puede capturar a mano.

### Datos propios

[config/propio.toml](../config/propio.toml) usa otra base, sin catálogo, clientes ni casos ficticios, y la fecha real. `abrir.cmd` la abre; en otros sistemas, define la variable `PIPEQUOTE_CONFIG` con esa ruta. Ahí se cambian la moneda y los días de validez.

- **Lectura.** `mode = "RULES"` lee tablas y listas con alias y expresiones regulares, en el equipo. Pasa por las mismas comprobaciones que la lectura con IA. Puede no avisar de un pedido escrito sin cifras («también unas válvulas»): conviene leer el correo.
- **Catálogo.** Los datos técnicos salen de la descripción. Lo que no dice no se supone: se informa, y ese producto no se propone solo. Una columna con el nombre del dato lo completa o lo corrige. Cada carga sustituye a la anterior; volver a cargar anula las decisiones de las líneas cuya familia cambió.
- **Alcance.** Válvulas, tuberías, bridas, codos, tees y reducciones de ½ a 12 pulgadas. Otras familias se rechazan con su motivo.
- **Mi empresa.** Nombre, RUC, dirección y contacto encabezan el PDF y el Excel. Cada cotización guarda su copia: cambiarlos no altera las aprobadas.
- **Descuentos.** No hay límites de fábrica: todo descuento lo autoriza el aprobador.
- **Roles.** No hay usuarios ni contraseñas. Una sola persona puede dar todos los pasos cambiando de rol.

### Usar un modelo real

**Cada solicitud que interpretes se envía a OpenAI y gasta saldo.**

1. Copia `.env.example` como `.env`, que Git ignora, y escribe ahí tu clave. La variable se llama `PIPEQUOTE_OPENAI_API_KEY` para no usar por descuido la clave general de tu equipo.
2. Pon `mode = "LIVE"` en `config/propio.toml`, o en `config/app.toml` borrando allí `demo_date`.
3. Abre la aplicación con la clave. `abrir.cmd` ya la carga; con la demostración:

```powershell
uv run --env-file .env streamlit run src/pipequote/ui/app.py
```

Los modelos, sus límites de gasto y sus precios están en [config/models.toml](../config/models.toml).

## 2. Sin interfaz

Generar la cotización de ejemplo, con las decisiones de tres personas simuladas:

```powershell
uv run python -m pipequote.services.demo data/local/demo
```

Ver qué se lee de un archivo, sin guardarlo ni enviarlo a ningún servicio:

```powershell
uv run python -m pipequote.services.inspect_files data/demo/cases/s01.eml
```

## 3. Pruebas

```powershell
uv run pytest
```

```powershell
uv run ruff check .
```

```powershell
uv run mypy
```

## 4. Mediciones

Extracción sin IA, como referencia. No usa red ni clave:

```powershell
uv run python -m pipequote.services.evaluate
```

Extracción con el modelo real. **Envía los casos sintéticos a OpenAI y gasta saldo**, hasta el límite indicado. Necesita el archivo `.env`:

```powershell
uv run --env-file .env python -m pipequote.services.evaluate --live --budget-usd 0.50
```

Motor de compatibilidad. Construye pedidos a partir de cada producto del catálogo y busca falsos exactos, sin red ni clave:

```powershell
uv run python -m pipequote.services.evaluate_matching
```

## 5. Archivos generados

Si cambias un contrato, el catálogo o los casos, regenera los archivos y versiona el resultado. La integración continua comprueba que estén al día.

Esquemas JSON:

```powershell
uv run python -m pipequote.contracts.export
```

Catálogo ficticio:

```powershell
uv run python -m pipequote.infrastructure.synthetic.catalog
```

Casos de ajuste:

```powershell
uv run python -m pipequote.infrastructure.synthetic.cases
```

Casos de demostración:

```powershell
uv run python -m pipequote.infrastructure.synthetic.requests
```
