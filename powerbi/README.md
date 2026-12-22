# Informe de Power BI

Esta carpeta guarda el modelo y las páginas, sin datos. Power BI necesita la ruta completa de los CSV, así que se trabaja sobre una copia en `data/local/powerbi/`, que Git ignora.

| Para | Comando |
|---|---|
| Preparar la copia con actividad simulada, o renovar solo sus datos | `uv run python -m pipequote.analytics.report` |
| Usar las solicitudes de la aplicación | `uv run python -m pipequote.analytics.report --database data/local/app.db` |
| Descartar tus cambios y volver a la versión del repositorio | `uv run python -m pipequote.analytics.report --reset` |
| Guardar en el repositorio lo que cambiaste en Power BI Desktop | `uv run python -m pipequote.analytics.report --save` |

Después de cada exportación, pulsa **Actualizar** en Power BI. Si mueves el proyecto de carpeta, usa `--reset`.

Los CSV no llevan textos de los clientes, pero sí sus nombres e importes: con solicitudes reales, no los publiques. Todas las páginas lo advierten en el encabezado.

El modelo está descrito en [docs/03, §5](../docs/03-modelo-datos.md).
