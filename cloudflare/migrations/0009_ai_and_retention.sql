-- AI assistant usage + retention flags
CREATE TABLE IF NOT EXISTS ai_daily_usage (
  tg_id TEXT NOT NULL,
  day TEXT NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (tg_id, day)
);

CREATE TABLE IF NOT EXISTS retention_sent (
  tg_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  period_key TEXT NOT NULL,
  sent_at INTEGER NOT NULL,
  PRIMARY KEY (tg_id, kind, period_key)
);

CREATE INDEX IF NOT EXISTS idx_retention_sent_kind ON retention_sent(kind, period_key);
