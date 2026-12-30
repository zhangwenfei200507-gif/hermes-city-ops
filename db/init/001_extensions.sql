-- 初始化 PostgreSQL 扩展，支持向量检索（pgvector）与文本相似度/全文混合检索
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
