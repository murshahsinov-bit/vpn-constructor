-- Performance indexes for hot D1 paths (free-tier row read protection).
-- Safe to re-run (IF NOT EXISTS).

-- trial_claims is created at runtime in legacy worker; ensure schema exists for index creation.
CREATE TABLE IF NOT EXISTS trial_claims (
  claim_key TEXT PRIMARY KEY,
  tg_id TEXT NOT NULL DEFAULT '',
  device_id TEXT NOT NULL DEFAULT '',
  subnet_hash TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'trial',
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL DEFAULT 0
);

-- bot_licenses
CREATE INDEX IF NOT EXISTS idx_bot_licenses_user_id ON bot_licenses(user_id);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_status ON bot_licenses(status);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_expires_at ON bot_licenses(expires_at);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_updated_at ON bot_licenses(updated_at);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_user_expires ON bot_licenses(user_id, expires_at);

-- trials
CREATE INDEX IF NOT EXISTS idx_trials_created_at ON trials(created_at);
CREATE INDEX IF NOT EXISTS idx_trials_expires_at ON trials(expires_at);
CREATE INDEX IF NOT EXISTS idx_trials_device_id ON trials(device_id);
CREATE INDEX IF NOT EXISTS idx_trials_subnet_created ON trials(subnet_hash, created_at);

-- trial_claims
CREATE INDEX IF NOT EXISTS idx_trial_claims_tg ON trial_claims(tg_id, kind);
CREATE INDEX IF NOT EXISTS idx_trial_claims_device ON trial_claims(device_id, kind);
CREATE INDEX IF NOT EXISTS idx_trial_claims_created_at ON trial_claims(created_at);
CREATE INDEX IF NOT EXISTS idx_trial_claims_expires_at ON trial_claims(expires_at);
CREATE INDEX IF NOT EXISTS idx_trial_claims_tg_device_kind ON trial_claims(tg_id, device_id, kind);

-- referrals
CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id);
CREATE INDEX IF NOT EXISTS idx_referrals_created_at ON referrals(created_at);

-- node_reports
CREATE INDEX IF NOT EXISTS idx_node_reports_node_time ON node_reports(node, created_at);
CREATE INDEX IF NOT EXISTS idx_node_reports_time ON node_reports(created_at);
CREATE INDEX IF NOT EXISTS idx_node_reports_ip_time ON node_reports(ip, created_at);
