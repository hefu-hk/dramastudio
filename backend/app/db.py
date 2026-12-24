"""SQLAlchemy 引擎与会话。

默认 SQLite；设置环境变量 DATABASE_URL（如 postgresql+psycopg://user:pass@host:5432/db）
可切 PostgreSQL——多副本/多 worker 部署的前置条件（docs/08§6）。模型与查询均为通用
SQLAlchemy 2.0 写法；_migrate() 的 ALTER ADD COLUMN 语法 PG 兼容（PG12+）。"""
import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DB_PATH

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if DATABASE_URL:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
else:
    engine = create_engine(f"sqlite:///{DB_PATH}",
                           connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from . import models  # noqa: F401  确保模型注册
    Base.metadata.create_all(engine)
    _migrate()


def _migrate() -> None:
    """轻量迁移：SQLite 无 Alembic，对已有表补齐模型中新增的列（带常量默认值）。"""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.tables.values():
            if not insp.has_table(table.name):
                continue                                   # 新表 create_all 已建
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                coltype = col.type.compile(engine.dialect)
                default = _default_sql(col)
                sql = f"ALTER TABLE {table.name} ADD COLUMN {col.name} {coltype}"
                if default is not None:
                    sql += f" DEFAULT {default}"
                conn.execute(text(sql))


def _default_sql(col) -> str | None:
    """把列的 Python 默认值翻译成 ALTER 可用的常量默认值；非常量（如函数）返回 None。"""
    d = col.default
    if d is None:
        return None
    if d.is_sequence:
        return None
    v = d.arg
    if callable(v):
        return None
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"
