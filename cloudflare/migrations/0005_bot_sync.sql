-- Bot sync tables for autonomous D1 state.
CREATE TABLE IF NOT EXISTS bot_users (
  user_id TEXT PRIMARY KEY,
  username TEXT,
  first_name TEXT,
  last_name TEXT,
  language_code TEXT,
  is_blocked INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_bot_users_updated_at ON bot_users(updated_at);

CREATE TABLE IF NOT EXISTS bot_licenses (
  license_key TEXT PRIMARY KEY,
  user_id TEXT,
  plan TEXT,
  status TEXT,
  expires_at INTEGER,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_user_id ON bot_licenses(user_id);
CREATE INDEX IF NOT EXISTS idx_bot_licenses_updated_at ON bot_licenses(updated_at);
