# Conjunto de reserva

Sirve para la medición final. **Escríbelo tú, sin mirar `../tuning`**, y no lo uses para ajustar el prompt ni las reglas: en cuanto se ajusta con él, deja de medir. Bastan unos 15 casos variados. Usa datos inventados: esta carpeta se versiona, y al medir con `--live` los textos se envían a OpenAI.

Cada caso son dos archivos con el mismo nombre:

- `c01.eml`, `.pdf`, `.xlsx`, `.csv` o `.txt`: lo que enviaría el cliente.
- `c01.json`: lo que hay que extraer, tal como está escrito.

```json
{
  "group": "correo",
  "items": [
    {
      "category": "FLANGE",
      "quantity": "12",
      "uom": "und",
      "attributes": {"type": "WN", "nps": "4\"", "class": "CL150", "material": "A105"}
    }
  ],
  "requirements": [
    {"kind": "CERTIFICATE", "items": [1]},
    {"kind": "TRANSPORT", "items": "ALL"}
  ]
}
```

- `category`: `VALVE`, `PIPE`, `FLANGE`, `ELBOW`, `TEE`, `REDUCER`, o `null` si es otro producto. En ese caso deja `attributes` vacío.
- `quantity` y `uom`: `null` si no están escritas.
- `attributes`: solo lo que está escrito. Los códigos están en `prompts/extraction/v1.md`. Si el correo y el adjunto se contradicen, pon los dos valores: `"class": ["CL300", "CL150"]`.
- `kind`: `CERTIFICATE`, `TEST`, `COATING`, `TRANSPORT`, `STANDARD`, `DELIVERY`, `DISCOUNT_REQUEST` u `OTHER`.
- `items` de un requisito: números de las partidas a las que se aplica, desde 1, o `"ALL"`.
- `group`: cualquier nombre para agrupar el informe por tipo de documento.

Para comprobar que se leen, sin red ni costo:

```powershell
uv run python -m pipequote.services.evaluate --set holdout
```

Conviene que otra persona revise las anotaciones.
