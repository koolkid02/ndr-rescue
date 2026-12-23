-- Which chat channel number is talking to which case (WhatsApp sandbox testers). The number lives here only.
CREATE TABLE pii_channel_links (
  phone TEXT PRIMARY KEY,
  channel TEXT NOT NULL CHECK (channel IN ('whatsapp')),
  case_id TEXT NOT NULL REFERENCES cases(id),
  created_at TEXT NOT NULL
);
CREATE INDEX idx_channel_links_case ON pii_channel_links (case_id);
