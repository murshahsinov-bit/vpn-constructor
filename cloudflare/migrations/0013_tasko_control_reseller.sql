-- TASKO Frankenstein: control/reseller/filter adapters (D1, Cloudflare stack)
-- Safe to apply multiple times.

CREATE TABLE IF NOT EXISTS reseller_tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  contact TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reseller_issues (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  token TEXT NOT NULL,
  plan TEXT,
  days INTEGER,
  user_id TEXT,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reseller_issues_tenant_created ON reseller_issues(tenant_id, created_at);

CREATE TABLE IF NOT EXISTS filter_reports (
  id TEXT PRIMARY KEY,
  region TEXT,
  preset_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_filter_reports_status_updated ON filter_reports(status, updated_at);

-- Control-plane adapter (maps external tasko-control panel entities to TASKO Worker/D1)
CREATE TABLE IF NOT EXISTS control_integrations (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,          -- e.g. flirexa/kand/mistgate
  base_url TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  config_json TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
