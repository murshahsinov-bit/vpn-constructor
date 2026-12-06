CREATE TABLE IF NOT EXISTS node_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  node TEXT NOT NULL,
  ok INTEGER NOT NULL,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_node_reports_node_time ON node_reports(node, created_at);
CREATE INDEX IF NOT EXISTS idx_node_reports_time ON node_reports(created_at);
