-- ============================================================
-- 马来西亚城市运营监控 AI 助手 —— 持久化混合检索记忆表结构
-- 支持：
--   1. memory_entities         : 城市运营实体（站点、线路、交通模式等）
--   2. memory_facts            : 长期事实与运营基线
--   3. memory_incidents        : 历史异常事件（幂等去重 + 状态机管理）
--   4. memory_incident_history : 异常事件演进审计轨迹（版本链）
-- 检索方式：pgvector (HNSW cosine) + PostgreSQL tsvector (GIN) 混合检索 (RRF)
-- ============================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. 实体记忆表（Entities）
CREATE TABLE IF NOT EXISTS memory_entities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    aliases TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    description TEXT NOT NULL DEFAULT '',
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_dataset TEXT NOT NULL DEFAULT '',
    seen_count INTEGER NOT NULL DEFAULT 1,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    embedding vector(384),
    search_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector(
            'english',
            coalesce(entity_type, '') || ' ' ||
            coalesce(canonical_name, '') || ' ' ||
            coalesce(description, '') || ' ' ||
            coalesce(source_dataset, '')
        )
    ) STORED,
    CONSTRAINT uq_memory_entities_type_name UNIQUE (entity_type, canonical_name)
);

CREATE INDEX IF NOT EXISTS idx_memory_entities_embedding_hnsw
    ON memory_entities USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_memory_entities_search_tsv
    ON memory_entities USING gin (search_tsv);
CREATE INDEX IF NOT EXISTS idx_memory_entities_last_seen
    ON memory_entities (last_seen_at DESC);

-- 2. 事实记忆表（Facts）
CREATE TABLE IF NOT EXISTS memory_facts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    fact_key TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'baseline',
    content TEXT NOT NULL,
    source_dataset TEXT NOT NULL DEFAULT '',
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.9 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    embedding vector(384),
    search_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector(
            'english',
            coalesce(fact_key, '') || ' ' ||
            coalesce(category, '') || ' ' ||
            coalesce(content, '') || ' ' ||
            coalesce(source_dataset, '')
        )
    ) STORED
);

CREATE INDEX IF NOT EXISTS idx_memory_facts_embedding_hnsw
    ON memory_facts USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_memory_facts_search_tsv
    ON memory_facts USING gin (search_tsv);
CREATE INDEX IF NOT EXISTS idx_memory_facts_category
    ON memory_facts (category);

-- 3. 历史异常事件表（Past Incidents）
CREATE TABLE IF NOT EXISTS memory_incidents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    dataset TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL CHECK (
        status IN ('open', 'monitoring', 'escalated', 'resolved', 'false_positive')
    ),
    baseline_value DOUBLE PRECISION,
    observed_value DOUBLE PRECISION,
    deviation_pct DOUBLE PRECISION,
    window_start TIMESTAMPTZ,
    window_end TIMESTAMPTZ,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1,
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    embedding vector(384),
    search_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector(
            'english',
            coalesce(incident_key, '') || ' ' ||
            coalesce(title, '') || ' ' ||
            coalesce(summary, '') || ' ' ||
            coalesce(entity_name, '') || ' ' ||
            coalesce(dataset, '') || ' ' ||
            coalesce(metric_name, '') || ' ' ||
            coalesce(status, '') || ' ' ||
            coalesce(severity, '')
        )
    ) STORED
);

CREATE INDEX IF NOT EXISTS idx_memory_incidents_embedding_hnsw
    ON memory_incidents USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_memory_incidents_search_tsv
    ON memory_incidents USING gin (search_tsv);
CREATE INDEX IF NOT EXISTS idx_memory_incidents_status_entity
    ON memory_incidents (status, entity_name);
CREATE INDEX IF NOT EXISTS idx_memory_incidents_last_seen
    ON memory_incidents (last_seen_at DESC);

-- 4. 异常事件演进历史表（Audit / Evolution Chain）
CREATE TABLE IF NOT EXISTS memory_incident_history (
    id BIGSERIAL PRIMARY KEY,
    incident_id UUID NOT NULL REFERENCES memory_incidents(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    change_type TEXT NOT NULL CHECK (
        change_type IN ('created', 'deduplicated', 'updated', 'status_changed', 'resolved')
    ),
    previous_status TEXT,
    new_status TEXT NOT NULL,
    previous_severity TEXT,
    new_severity TEXT NOT NULL,
    previous_observed_value DOUBLE PRECISION,
    new_observed_value DOUBLE PRECISION,
    note TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '',
    evidence_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_memory_incident_history_incident_version
    ON memory_incident_history (incident_id, version DESC);
