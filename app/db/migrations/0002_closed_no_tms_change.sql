-- A desk close whose TMS write could not be made or confirmed is recorded as "closed, no TMS change".
-- SQLite cannot change a CHECK in place, so the cases table is rebuilt (the documented procedure; the runner
-- turns foreign keys off for the rebuild and checks them afterwards).
CREATE TABLE cases_new (
  id TEXT PRIMARY KEY,
  ndr_id TEXT NOT NULL UNIQUE REFERENCES ndr_events(ndr_id),
  state TEXT NOT NULL CHECK (state IN
    ('new','messaged','replied','confirming','writing','resolved','handoff','closed')),
  language TEXT CHECK (language IN ('en','hinglish','hi','ta','te','kn')),
  outcome TEXT CHECK (outcome IN
    ('reattempt','address_update','prepaid','rto','opt_out','no_reply','closed_politely',
     'closed_no_tms_change')),
  reminder_count INTEGER NOT NULL DEFAULT 0 CHECK (reminder_count BETWEEN 0 AND 1),
  next_action_at TEXT,
  version INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  delivered_at TEXT
);
INSERT INTO cases_new SELECT id, ndr_id, state, language, outcome, reminder_count, next_action_at, version,
  created_at, resolved_at, delivered_at FROM cases;
DROP TABLE cases;
ALTER TABLE cases_new RENAME TO cases;
CREATE INDEX idx_cases_state_next ON cases (state, next_action_at);
