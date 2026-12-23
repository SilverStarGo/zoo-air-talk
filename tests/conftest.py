import json
import os
import uuid
from pathlib import Path

import pytest

from src.config import load_config

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


@pytest.fixture
def cfg():
    c = load_config(ROOT / "config.example.yaml")
    c.api = {**c.api, "retry_wait_sec": 0}  # 시험에서는 다시 부르기 전에 기다리지 않음 (횟수는 설정 그대로)
    return c


@pytest.fixture
def load_sample():
    def _load(name: str) -> dict:
        return json.loads((SAMPLES / name).read_text(encoding="utf-8"))

    return _load


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
needs_postgres = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL이 없어 PostgreSQL 시험은 건너뜀")


@pytest.fixture
def pg_store_factory():
    """TEST_DATABASE_URL의 PostgreSQL에 시험마다 새 스키마를 만들어 Store를 엽니다. 끝나면 그 스키마만 지웁니다
    (다른 표는 건드리지 않음). TEST_DATABASE_URL이 없으면 시험을 건너뜁니다."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL이 없어 PostgreSQL 시험은 건너뜀")
    from src.store import Store

    opened = []

    def make(schema_name=None):
        name = schema_name or f"zt_{uuid.uuid4().hex[:12]}"
        s = Store.postgres(TEST_DATABASE_URL, schema_name=name)
        opened.append((s, name))
        return s

    yield make
    for s, name in opened:
        try:
            s.conn.rollback()
            s.conn.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
            s.conn.commit()
        finally:
            s.close()


@pytest.fixture(params=["sqlite", "postgres"])
def any_store(request, tmp_path):
    """같은 시험을 SQLite와 PostgreSQL(TEST_DATABASE_URL이 있을 때만)로 돌립니다."""
    from src.store import Store

    if request.param == "sqlite":
        s = Store(":memory:")
        yield s
        s.close()
    else:
        yield request.getfixturevalue("pg_store_factory")()
