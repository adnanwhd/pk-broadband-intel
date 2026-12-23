-- Pakistan fixed broadband tracker. data.json is the published copy of these tables.
CREATE TABLE IF NOT EXISTS operators (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, tier TEXT NOT NULL CHECK (tier IN ('primary','secondary')),
  technologies TEXT NOT NULL,            -- JSON list: FTTH, DSL, Cable, FWA
  cities TEXT NOT NULL,                  -- JSON list
  coverage_note TEXT, website TEXT
);
CREATE TABLE IF NOT EXISTS subscribers (
  operator_id TEXT NOT NULL,             -- an operators.id, or 'market' for the industry total
  product TEXT NOT NULL, technology TEXT NOT NULL, period TEXT NOT NULL,  -- YYYY-MM
  value INTEGER, confidence TEXT NOT NULL CHECK (confidence IN ('Confirmed','Estimated')),
  source_name TEXT NOT NULL, source_url TEXT, note TEXT, last_updated TEXT NOT NULL,
  PRIMARY KEY (operator_id, product, technology, period)
);
CREATE TABLE IF NOT EXISTS packages (
  id TEXT PRIMARY KEY, operator_id TEXT NOT NULL REFERENCES operators(id),
  name TEXT NOT NULL, technology TEXT NOT NULL,
  download_mbps REAL NOT NULL, upload_mbps REAL,          -- NULL = not published
  price_pkr INTEGER NOT NULL, tax_included INTEGER NOT NULL,
  install_pkr INTEGER, install_note TEXT, vas TEXT, data_cap TEXT, promo TEXT,
  confidence TEXT NOT NULL, source_name TEXT NOT NULL, source_url TEXT, source_date TEXT,
  active INTEGER NOT NULL DEFAULT 1, last_updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_history (
  package_id TEXT NOT NULL, observed_at TEXT NOT NULL, price_pkr INTEGER NOT NULL, download_mbps REAL NOT NULL,
  PRIMARY KEY (package_id, observed_at)
);
CREATE TABLE IF NOT EXISTS observations (   -- last value seen per source; a change needs the SAME source to move
  source TEXT NOT NULL, package_id TEXT NOT NULL, price_pkr INTEGER, download_mbps REAL, promo TEXT,
  misses INTEGER NOT NULL DEFAULT 0, seen_at TEXT NOT NULL,
  PRIMARY KEY (source, package_id)
);
CREATE TABLE IF NOT EXISTS changes (
  id TEXT PRIMARY KEY, date TEXT NOT NULL, operator_id TEXT NOT NULL, package_id TEXT, type TEXT NOT NULL,
  title TEXT NOT NULL, old_value TEXT, new_value TEXT, origin TEXT NOT NULL, status TEXT NOT NULL, source_url TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  started_at TEXT PRIMARY KEY, operators_ok INTEGER, operators_total INTEGER, changes_found INTEGER, detail TEXT
);
