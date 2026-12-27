-- 0014_app_auth.sql
-- Autonomous mobile app auth (email OTP + Google Sign-In) + session/profile.
-- Backward compatible: existing bot_licenses/bot_users/payments flows remain unchanged.

CREATE TABLE IF NOT EXISTS app_users (
  id TEXT PRIMARY KEY,
  email TEXT UNIQUE,
  google_sub TEXT UNIQUE,
  auth_provider TEXT NOT NULL, -- email|google
  plan_code TEXT NOT NULL DEFAULT 'trial',
  expires_at INTEGER NOT NULL DEFAULT 0,
  session_token TEXT UNIQUE,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_app_users_email ON app_users(email);
CREATE INDEX IF NOT EXISTS idx_app_users_google_sub ON app_users(google_sub);
CREATE INDEX IF NOT EXISTS idx_app_users_session_token ON app_users(session_token);
CREATE INDEX IF NOT EXISTS idx_app_users_expires_at ON app_users(expires_at);

CREATE TABLE IF NOT EXISTS email_otp_codes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  consumed_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_email_otp_codes_email_created ON email_otp_codes(email, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_email_otp_codes_email_expires ON email_otp_codes(email, expires_at DESC);
