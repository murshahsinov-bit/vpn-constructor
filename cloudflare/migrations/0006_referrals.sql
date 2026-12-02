-- Referrals for Telegram/webapp ecosystem
CREATE TABLE IF NOT EXISTS referrals (
  inviter_id TEXT NOT NULL,
  invited_id TEXT NOT NULL PRIMARY KEY,
  created_at INTEGER NOT NULL,
  rewarded INTEGER NOT NULL DEFAULT 0,
  rewarded_at INTEGER,
  reward_days INTEGER DEFAULT 7
);
CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id);
CREATE INDEX IF NOT EXISTS idx_referrals_rewarded ON referrals(rewarded);
