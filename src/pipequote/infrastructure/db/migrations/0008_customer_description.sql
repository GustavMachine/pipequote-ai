-- Lo que pidió el cliente, tal como lo escribió. Se congela con la cotización.
-- Las cotizaciones anteriores quedan con nulo y conservan su huella.

ALTER TABLE quote_line ADD COLUMN customer_description TEXT;
