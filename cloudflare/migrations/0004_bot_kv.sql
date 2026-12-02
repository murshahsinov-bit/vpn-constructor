-- Bot key-value storage for resilience (payments/licenses snapshots)
CREATE TABLE IF NOT EXISTS bot_kv (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bot_kv_updated_at ON bot_kv(updated_at);
