-- 持久化前端混合检索历史与 Prompt Guard 安全演练审计日志（重启存活）
CREATE TABLE IF NOT EXISTS memory_search_logs (
    id BIGSERIAL PRIMARY KEY,
    query TEXT NOT NULL,
    memory_types TEXT[] NOT NULL DEFAULT ARRAY['incidents', 'entities', 'facts']::TEXT[],
    top_k INTEGER NOT NULL DEFAULT 5,
    hit_count INTEGER NOT NULL DEFAULT 0,
    top_match TEXT NOT NULL DEFAULT '',
    top_rrf DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    top_cosine DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    reply_summary TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_memory_search_logs_created
    ON memory_search_logs (created_at DESC);

CREATE TABLE IF NOT EXISTS security_guard_logs (
    id BIGSERIAL PRIMARY KEY,
    input_preview TEXT NOT NULL,
    blocked BOOLEAN NOT NULL,
    rules TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    gates_passed INTEGER NOT NULL DEFAULT 0,
    verdict TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_security_guard_logs_created
    ON security_guard_logs (created_at DESC);
