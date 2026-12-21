-- 0001_initial: full schema from docs/schema.dbml (source of truth).
-- PII lives only in pii_ tables. Foreign keys and WAL are enabled per connection (app/db/migrate.py).

CREATE TABLE pii_customers (
  id TEXT PRIMARY KEY,
  name TEXT,
  phone TEXT NOT NULL,
  phone_hash TEXT NOT NULL UNIQUE,
  preferred_language TEXT CHECK (preferred_language IN ('en','hinglish','hi','ta','te','kn')),
  created_at TEXT NOT NULL
);

CREATE TABLE shipments (
  awb TEXT PRIMARY KEY,
  brand TEXT NOT NULL,
  customer_id TEXT NOT NULL REFERENCES pii_customers(id),
  payment_mode TEXT NOT NULL CHECK (payment_mode IN ('cod','prepaid')),
  cod_amount INTEGER,
  items_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE pii_addresses (
  id TEXT PRIMARY KEY,
  shipment_awb TEXT NOT NULL REFERENCES shipments(awb),
  version INTEGER NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('tms','location_pin','typed','form')),
  line1 TEXT,
  landmark TEXT,
  city TEXT,
  pincode TEXT,
  latitude REAL,
  longitude REAL,
  confirmed_at TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (shipment_awb, version)
);

CREATE TABLE ndr_events (
  ndr_id TEXT PRIMARY KEY,
  shipment_awb TEXT NOT NULL REFERENCES shipments(awb),
  reason_code TEXT NOT NULL,
  courier_remark TEXT,
  attempt_no INTEGER NOT NULL,
  attempted_at TEXT NOT NULL,
  received_at TEXT NOT NULL
);

CREATE TABLE cases (
  id TEXT PRIMARY KEY,
  ndr_id TEXT NOT NULL UNIQUE REFERENCES ndr_events(ndr_id),
  state TEXT NOT NULL CHECK (state IN
    ('new','messaged','replied','confirming','writing','resolved','handoff','closed')),
  language TEXT CHECK (language IN ('en','hinglish','hi','ta','te','kn')),
  outcome TEXT CHECK (outcome IN
    ('reattempt','address_update','prepaid','rto','opt_out','no_reply','closed_politely')),
  reminder_count INTEGER NOT NULL DEFAULT 0 CHECK (reminder_count BETWEEN 0 AND 1),
  next_action_at TEXT,
  version INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  delivered_at TEXT
);
CREATE INDEX idx_cases_state_next ON cases (state, next_action_at);

CREATE TABLE messages (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  sender TEXT NOT NULL CHECK (sender IN ('customer','agent','desk')),
  provider_message_id TEXT UNIQUE,
  masked_text TEXT,
  guard_status TEXT NOT NULL DEFAULT 'pending' CHECK (guard_status IN ('pending','cleared','blocked')),
  block_reason TEXT,
  language TEXT CHECK (language IN ('en','hinglish','hi','ta','te','kn')),
  turn_id TEXT,
  created_at TEXT NOT NULL,
  -- fail closed: a blocked message never carries text
  CHECK (guard_status <> 'blocked' OR masked_text IS NULL)
);
CREATE INDEX idx_messages_case_created ON messages (case_id, created_at);

CREATE TABLE pii_messages (
  message_id TEXT PRIMARY KEY REFERENCES messages(id),
  raw_text TEXT NOT NULL,
  delete_after TEXT NOT NULL
);

CREATE TABLE entities (
  id TEXT PRIMARY KEY,
  message_id TEXT NOT NULL REFERENCES messages(id),
  type TEXT NOT NULL CHECK (type IN
    ('phone','pincode','address','landmark','name','upi','email','link','id_number',
     'date','slot','intent')),
  is_pii INTEGER NOT NULL CHECK (is_pii IN (0,1)),
  resolved_value TEXT,
  detector TEXT NOT NULL CHECK (detector IN ('regex','presidio','ner','rules','order_record')),
  rule_id TEXT NOT NULL,
  confidence REAL,
  -- only non-PII values may be stored
  CHECK (is_pii = 0 OR resolved_value IS NULL)
);

CREATE TABLE tms_writes (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  action TEXT NOT NULL CHECK (action IN ('reattempt','address','payment_mode','rto','opt_out')),
  idempotency_key TEXT NOT NULL UNIQUE,
  safe_payload_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','sent','succeeded','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_retry_at TEXT,
  last_error_code TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX idx_tms_writes_status_retry ON tms_writes (status, next_retry_at);

CREATE TABLE opt_outs (
  phone_hash TEXT PRIMARY KEY,
  case_id TEXT REFERENCES cases(id),
  created_at TEXT NOT NULL
);

CREATE TABLE handoffs (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  reason TEXT NOT NULL,
  assigned_to TEXT,
  created_at TEXT NOT NULL,
  closed_at TEXT
);

CREATE TABLE audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT REFERENCES cases(id),
  trace_id TEXT NOT NULL,
  node TEXT NOT NULL,
  decision TEXT NOT NULL,
  safe_details_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE llm_calls (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(id),
  trace_id TEXT NOT NULL,
  node TEXT NOT NULL,
  model TEXT NOT NULL,
  input_tokens INTEGER,
  output_tokens INTEGER,
  cost_paise REAL,
  latency_ms INTEGER,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);
