-- Payments table for Platega webhooks (idempotent).
CREATE TABLE IF NOT EXISTS payments (
  tx_id TEXT PRIMARY KEY,
  provider TEXT NOT NULL,
  status TEXT NOT NULL,
  amount_rub INTEGER,
  currency TEXT,
  user_id TEXT,
  plan TEXT,
  payload_json TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_status ON payments(status);
CREATE INDEX IF NOT EXISTS idx_payments_user_id ON payments(user_id);
