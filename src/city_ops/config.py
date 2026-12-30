"""项目统一配置模块，通过环境变量与 .env 文件加载设置，避免任何密钥硬编码。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录：d:\PersonalProject\hermes-city-ops
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """全局运行配置。"""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- 1. PostgreSQL + pgvector 配置 ----------
    postgres_host: str = Field(default="localhost", description="PostgreSQL 主机地址")
    postgres_port: int = Field(default=5439, description="PostgreSQL 宿主机访问端口")
    postgres_db: str = Field(default="city_ops", description="数据库名")
    postgres_user: str = Field(default="city_ops", description="数据库用户名")
    postgres_password: SecretStr = Field(
        default=SecretStr("change_me_local_dev_password"),
        description="数据库密码（仅用于本地开发环境默认值）",
    )
    database_url: SecretStr | None = Field(
        default=None,
        description="可选完整 PostgreSQL DSN，设置后优先于分项配置",
    )

    # ---------- 2. 持久记忆与本地 Embedding 配置 ----------
    embedding_provider: Literal["fastembed", "hash_fallback"] = Field(
        default="fastembed",
        description="向量化引擎：默认使用本地免费 ONNX 模型 fastembed",
    )
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5",
        description="本地 Embedding 模型名称",
    )
    embedding_dim: int = Field(default=384, description="向量维度")
    fastembed_cache_path: Path = Field(
        default=Path(".cache/fastembed"),
        description="本地 FastEmbed ONNX 模型缓存目录",
    )
    memory_rrf_k: int = Field(default=60, ge=1, description="混合检索 RRF 融合平滑参数")
    memory_dedup_similarity_threshold: float = Field(
        default=0.88,
        ge=0.0,
        le=1.0,
        description="事件去重相似度阈值",
    )

    # ---------- 3. MCP Server 配置 ----------
    mcp_server_name: str = Field(default="city-ops-monitor", description="MCP 服务名称")
    mcp_transport: Literal["stdio", "streamable-http", "sse"] = Field(
        default="streamable-http",
        description="MCP 传输方式",
    )
    mcp_host: str = Field(default="0.0.0.0", description="MCP HTTP 监听地址")
    mcp_port: int = Field(default=8000, description="MCP HTTP 监听端口")

    # ---------- 4. 数据集路径与下载源 ----------
    dataset_headline_url: str = Field(
        default="https://storage.data.gov.my/transportation/ridership_headline.parquet",
        description="data.gov.my 每日公共交通总客流数据集地址",
    )
    dataset_komuter_od_url: str = Field(
        default="https://storage.data.gov.my/transportation/ktmb/komuter_{year}.parquet",
        description="data.gov.my 每小时 KTM Komuter OD 客流数据集地址",
    )
    data_raw_dir: Path = Field(default=Path("data/raw"), description="原始数据目录")
    data_processed_dir: Path = Field(default=Path("data/processed"), description="清洗后数据目录")

    # ---------- 5. LLM 配置（支持 Tool Calling 且 >= 64K 上下文）----------
    llm_provider: str = Field(default="openai", description="LLM 提供商")
    llm_model: str = Field(default="gpt-4.1-mini", description="默认模型名")
    llm_base_url: str = Field(default="", description="自定义 OpenAI 兼容接口地址")
    gemini_api_key: SecretStr | None = Field(default=None, description="Gemini API Key")
    openai_api_key: SecretStr | None = Field(default=None, description="OpenAI/兼容接口 API Key")
    openrouter_api_key: SecretStr | None = Field(default=None, description="OpenRouter API Key")

    # ---------- 6. Hermes Agent 隔离目录 ----------
    hermes_home: Path = Field(default=Path(".hermes_home"), description="Hermes 运行态目录")

    @property
    def effective_database_url(self) -> str:
        """获取实际用于连接 PostgreSQL 的 DSN 字符串。"""
        if self.database_url is not None and self.database_url.get_secret_value().strip():
            return self.database_url.get_secret_value().strip()
        password = quote(self.postgres_password.get_secret_value(), safe="")
        user = quote(self.postgres_user, safe="")
        database = quote(self.postgres_db, safe="")
        return (
            f"postgresql://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )

    def resolve_path(self, path: Path) -> Path:
        """将相对路径解析为基于项目根目录的绝对路径。"""
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path

    def safe_summary(self) -> dict[str, object]:
        """返回脱敏后的配置摘要，便于诊断与日志输出，绝不暴露密钥。"""
        postgres_desc = (
            f"{self.postgres_user}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )
        embedding_desc = f"{self.embedding_provider}:{self.embedding_model} ({self.embedding_dim}d)"
        mcp_desc = f"{self.mcp_server_name} ({self.mcp_transport}://{self.mcp_host}:{self.mcp_port})"
        return {
            "project_root": str(PROJECT_ROOT),
            "postgres": postgres_desc,
            "embedding": embedding_desc,
            "mcp": mcp_desc,
            "llm": f"{self.llm_provider}/{self.llm_model}",
            "llm_key_configured": {
                "gemini": bool(self.gemini_api_key and self.gemini_api_key.get_secret_value()),
                "openai": bool(self.openai_api_key and self.openai_api_key.get_secret_value()),
                "openrouter": bool(
                    self.openrouter_api_key and self.openrouter_api_key.get_secret_value()
                ),
            },
            "data_raw_dir": str(self.resolve_path(self.data_raw_dir)),
            "data_processed_dir": str(self.resolve_path(self.data_processed_dir)),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取缓存后的全局配置实例。"""
    return Settings()
