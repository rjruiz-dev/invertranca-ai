-- ════════════════════════════════════════════════════════════════════════════
-- InverTranca AI — SQLite Schema
-- ════════════════════════════════════════════════════════════════════════════
-- Run on first startup by api/db.py init_db().
-- All tables use IF NOT EXISTS so the script is idempotent.
-- ════════════════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS brokers (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS instrumentos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker       TEXT    UNIQUE NOT NULL,
    nombre       TEXT,
    asset_class  TEXT,          -- equity | bond | fci | cedear | caucion | other
    is_supported BOOLEAN DEFAULT 1
);

CREATE TABLE IF NOT EXISTS operaciones (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT,        -- owner of the uploaded portfolio; NULL for legacy rows
    broker_id         INTEGER,
    fecha_liquidacion TEXT,
    comprobante_tipo  TEXT,
    numero_comprobante TEXT,
    ticker            TEXT,
    cantidad          DECIMAL,
    precio            DECIMAL,
    monto             DECIMAL,
    moneda            TEXT,
    FOREIGN KEY (broker_id) REFERENCES brokers(id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT,
    ticker       TEXT,
    condition    TEXT    CHECK (condition IN ('>', '<')),
    target       DECIMAL,
    status       TEXT    CHECK (status IN ('active', 'triggered', 'closed')),
    created_at   TEXT,
    triggered_at TEXT
);

CREATE TABLE IF NOT EXISTS theses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT,
    ticker       TEXT,
    prediction   TEXT    CHECK (prediction IN ('bullish', 'bearish', 'neutral')),
    target_price DECIMAL,
    rationale    TEXT,
    status       TEXT    CHECK (status IN ('open', 'closed')),
    created_at   TEXT,
    closed_at    TEXT,
    actual_price DECIMAL
);

CREATE TABLE IF NOT EXISTS price_cache (
    ticker      TEXT PRIMARY KEY,
    price       DECIMAL,
    currency    TEXT,
    last_update TEXT,
    ttl_seconds INTEGER
);

CREATE TABLE IF NOT EXISTS audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        TEXT,
    node          TEXT,
    intent        TEXT,
    timestamp     TEXT,
    snapshot_keys TEXT
);

-- Phase 7: observability metrics
CREATE TABLE IF NOT EXISTS metrics (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    metric_name       TEXT    UNIQUE NOT NULL,
    metric_value      REAL    NOT NULL DEFAULT 0,
    metric_labels     TEXT,           -- JSON object with extra dimensions
    last_updated      TEXT    NOT NULL DEFAULT (datetime('now'))
);
