from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from city_ops.config import PROJECT_ROOT, get_settings


@pytest.fixture
def db_url():
    dsn = get_settings().effective_database_url
    schema = "test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            url = make_conninfo(dsn, options=f"-c search_path={schema},public")
            with psycopg.connect(url) as test:
                for name in ("002_memory_schema.sql", "003_interaction_logs.sql"):
                    test.execute((PROJECT_ROOT / "db/init" / name).read_text("utf8"))
            yield url
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
