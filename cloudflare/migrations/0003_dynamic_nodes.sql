-- Dynamic Argo/ephemeral tunnel registrations (TTL 6h).
CREATE TABLE IF NOT EXISTS dynamic_nodes (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'argo',
  link TEXT NOT NULL,
  host TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_dynamic_nodes_expires_at ON dynamic_nodes(expires_at);
CREATE INDEX IF NOT EXISTS idx_dynamic_nodes_host ON dynamic_nodes(host);
