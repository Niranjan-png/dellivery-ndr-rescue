CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY, awb TEXT NOT NULL, tenant TEXT NOT NULL, tms_key TEXT, mode TEXT NOT NULL,
  reason TEXT NOT NULL, brand TEXT, lang TEXT NOT NULL, customer TEXT NOT NULL, -- customer = JSON name/phone/address
  status TEXT NOT NULL,            -- waiting | active | resolved | closed | opted_out | ops
  outcome TEXT,                    -- reattempt | address_update | prepaid | rto | opt_out | close_politely
  draft TEXT NOT NULL DEFAULT '{}',-- details collected so far
  pending TEXT,                    -- what we asked the customer to confirm
  decision_no INTEGER NOT NULL DEFAULT 0, reminded INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, last_out_at TEXT, last_in_at TEXT, resolved_at TEXT);
CREATE INDEX IF NOT EXISTS conv_awb ON conversations(tenant, awb);
CREATE INDEX IF NOT EXISTS conv_status ON conversations(status, last_out_at);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS msg_conv ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL, awb TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ev_conv ON events(conversation_id, id);
CREATE TABLE IF NOT EXISTS writes (
  idem_key TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, awb TEXT NOT NULL, action TEXT NOT NULL,
  body TEXT NOT NULL, status TEXT NOT NULL, error TEXT, at TEXT NOT NULL); -- status: sending | done | rejected | unknown
CREATE TABLE IF NOT EXISTS tms_calls (tenant TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS tms_calls_i ON tms_calls(tenant, at);
