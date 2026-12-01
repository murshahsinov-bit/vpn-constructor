-- Cloudflare D1 schema for TASKO VPN edge state (free tier).
-- Apply with: wrangler d1 migrations apply taskovpn-edge

CREATE TABLE IF NOT EXISTS trials (
  device_id TEXT NOT NULL,
  subnet_hash TEXT NOT NULL,
  token_fp TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  plan TEXT NOT NULL DEFAULT 'trial',
  PRIMARY KEY (device_id, subnet_hash)
);

CREATE INDEX IF NOT EXISTS idx_trials_created_at ON trials(created_at);
CREATE INDEX IF NOT EXISTS idx_trials_subnet_hash ON trials(subnet_hash);

CREATE TABLE IF NOT EXISTS revocations (
  token_fp TEXT PRIMARY KEY,
  revoked_at INTEGER NOT NULL,
  reason TEXT
);

CREATE TABLE IF NOT EXISTS hwid_daily (
  token_fp TEXT NOT NULL,
  day_utc TEXT NOT NULL,
  client_key TEXT NOT NULL,
  seen_at INTEGER NOT NULL,
  PRIMARY KEY (token_fp, day_utc, client_key)
);

CREATE INDEX IF NOT EXISTS idx_hwid_daily_day ON hwid_daily(day_utc);
