CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL); -- polling position, sandbox key
CREATE UNIQUE INDEX IF NOT EXISTS conv_live_awb ON conversations(tenant, awb) WHERE mode = 'live'; -- never contact a shipment twice
CREATE INDEX IF NOT EXISTS conv_created ON conversations(mode, created_at);
CREATE INDEX IF NOT EXISTS ev_kind ON events(kind);
