-- Lectura de documentos: remitente, archivos reemplazados y texto transcrito por una persona.

ALTER TABLE request ADD COLUMN sender TEXT;

-- El original reemplazado se conserva, pero sus bloques dejan de contar.
ALTER TABLE document ADD COLUMN replaced_by INTEGER REFERENCES document (document_id);

ALTER TABLE document_block ADD COLUMN transcribed_by INTEGER REFERENCES app_user (user_id);
