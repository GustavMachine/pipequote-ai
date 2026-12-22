-- Extracción con IA: cuándo ocurrió cada llamada, qué respondió y todo lo que se factura.

ALTER TABLE llm_call ADD COLUMN called_at TEXT;
ALTER TABLE llm_call ADD COLUMN cache_write_tokens INTEGER CHECK (cache_write_tokens >= 0);
-- Informativo: ya está incluido en output_tokens.
ALTER TABLE llm_call ADD COLUMN reasoning_tokens INTEGER CHECK (reasoning_tokens >= 0);

-- Contiene texto del cliente: no se exporta a la analítica.
ALTER TABLE llm_call ADD COLUMN response_text TEXT;

ALTER TABLE llm_call ADD COLUMN recorded_at TEXT CHECK (mode = 'RECORDED' OR recorded_at IS NULL);
