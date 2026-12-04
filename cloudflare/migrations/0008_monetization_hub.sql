-- Stage 3 monetization hub: partner balances, payout requests, offerwall claims
CREATE TABLE IF NOT EXISTS partner_balances (
  tg_id TEXT PRIMARY KEY,
  balance_rub INTEGER NOT NULL DEFAULT 0,
  total_earned_rub INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payout_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tg_id TEXT NOT NULL,
  amount_rub INTEGER NOT NULL,
  method TEXT NOT NULL,
  requisites TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offerwall_claims (
  tg_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  task_id TEXT NOT NULL,
  days_added INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE(tg_id, provider, task_id)
);

CREATE INDEX IF NOT EXISTS idx_payout_requests_tg ON payout_requests(tg_id);
CREATE INDEX IF NOT EXISTS idx_payout_requests_status ON payout_requests(status);
CREATE INDEX IF NOT EXISTS idx_offerwall_claims_tg ON offerwall_claims(tg_id);
