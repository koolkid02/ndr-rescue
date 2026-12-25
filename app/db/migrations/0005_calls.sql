-- One phone call per case at most (the UNIQUE on case_id is the "one call" rule). No number is stored here: the
-- number is read from pii_customers when the call is placed. `twilio_call_sid` is Twilio's id for the call.
CREATE TABLE calls (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL UNIQUE REFERENCES cases(id),
  via TEXT NOT NULL CHECK (via IN ('reminder', 'delivery_failed', 'demo')),
  status TEXT NOT NULL CHECK (status IN (
    'pending', 'queued', 'in_progress', 'completed', 'no_answer', 'busy', 'voicemail', 'failed', 'canceled')),
  outcome TEXT CHECK (outcome IN ('booked', 'stopped', 'person', 'no_input', 'link_sent')),
  turns INTEGER NOT NULL DEFAULT 0,
  twilio_call_sid TEXT,
  secret_hash TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
