-- Promo codes, per-user redemption history and Telegram administrators.
CREATE TABLE IF NOT EXISTS promos (
  code TEXT PRIMARY KEY,
  discount_percent INTEGER NOT NULL DEFAULT 0,
  bonus_days INTEGER NOT NULL DEFAULT 0,
  max_uses INTEGER NOT NULL DEFAULT 0,
  used_count INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS promo_uses (
  code TEXT NOT NULL,
  tg_id TEXT NOT NULL,
  used_at INTEGER NOT NULL,
  PRIMARY KEY (code, tg_id)
);

CREATE TABLE IF NOT EXISTS admins (
  tg_id TEXT PRIMARY KEY,
  added_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_promos_active ON promos(active);
CREATE INDEX IF NOT EXISTS idx_promo_uses_tg ON promo_uses(tg_id);
