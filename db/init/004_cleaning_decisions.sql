-- Persistent audit ledger for Neuro-Symbolic Agentic Cleaning decisions
CREATE TABLE IF NOT EXISTS cleaning_decisions (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL DEFAULT '',
    dataset TEXT NOT NULL,
    engine TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL,
    raw_preview TEXT NOT NULL,
    repaired_row JSONB,
    reasoning TEXT NOT NULL DEFAULT '',
    repair_attempts INTEGER NOT NULL DEFAULT 0,
    validation_passed BOOLEAN NOT NULL DEFAULT TRUE,
    is_dry_run BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cleaning_decisions_created_at
    ON cleaning_decisions (created_at DESC);
