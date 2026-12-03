"""数据库连接、会话管理与 SQL 迁移执行模块。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import load_settings

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "packages" / "schema" / "migrations"


def normalize_psycopg_url(database_url: str, for_sqlalchemy: bool = False) -> str:
    """规范化数据库连接串：远程主机默认启用 sslmode=require（若未显式指定）。"""
    parsed = urlsplit(database_url.strip())
    scheme = "postgresql+psycopg" if for_sqlalchemy else "postgresql"
    query_pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
    host = (parsed.hostname or "").lower()
    if host and host not in ("localhost", "127.0.0.1", "db", "::1") and "sslmode" not in query_pairs:
        query_pairs["sslmode"] = "require"
    return urlunsplit((scheme, parsed.netloc, parsed.path, urlencode(query_pairs), parsed.fragment))


_ENGINE: Engine | None = None
_SESSION_FACTORY: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _ENGINE, _SESSION_FACTORY
    if _ENGINE is None:
        settings = load_settings()
        sa_url = normalize_psycopg_url(settings.database_url, for_sqlalchemy=True)
        _ENGINE = create_engine(
            sa_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            future=True,
        )
        _SESSION_FACTORY = sessionmaker(bind=_ENGINE, autoflush=False, expire_on_commit=False)
    return _ENGINE


def reset_engine() -> None:
    """释放现有 SQLAlchemy 连接池，供变更 DATABASE_URL 后热重建使用。"""
    global _ENGINE, _SESSION_FACTORY
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = None
    _SESSION_FACTORY = None


@contextmanager
def get_session() -> Iterator[Session]:
    """提供 SQLAlchemy 事务会话上下文。"""
    get_engine()
    assert _SESSION_FACTORY is not None
    session = _SESSION_FACTORY()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_raw_connection() -> psycopg.Connection[dict[str, Any]]:
    """获取 psycopg 原生字典游标连接（用于迁移或只读视图查询）。"""
    settings = load_settings()
    dsn = normalize_psycopg_url(settings.database_url, for_sqlalchemy=False)
    return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=15)


def run_migrations() -> list[str]:
    """按编号顺序执行 packages/schema/migrations/*.sql（幂等）。"""
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        raise FileNotFoundError(f"未在 {MIGRATIONS_DIR} 找到 SQL 迁移文件")

    executed: list[str] = []
    with get_raw_connection() as conn:
        with conn.cursor() as cur:
            for sql_file in migration_files:
                sql_text = sql_file.read_text(encoding="utf-8")
                cur.execute(sql_text)
                executed.append(sql_file.name)
        conn.commit()
    return executed


def check_db_health() -> dict[str, Any]:
    """检查数据库连通性与核心表就绪状态。"""
    engine = get_engine()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        row = conn.execute(
            text(
                "SELECT COUNT(*) AS tbl_count FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
        ).mappings().one()
    return {"ok": True, "public_tables": int(row["tbl_count"])}


if __name__ == "__main__":
    applied = run_migrations()
    health = check_db_health()
    print(f"[DB] 已执行迁移={applied}, health={health}")
