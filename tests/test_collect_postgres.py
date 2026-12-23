"""collect.yml이 하는 일(python -m src.main --once, DATABASE_URL=PostgreSQL)을 가짜 API로 끝까지 돌려 봅니다.
TEST_DATABASE_URL이 있을 때만 돌고, 시험용 스키마 하나에만 씁니다. 실제 API·Supabase는 쓰지 않습니다."""
import json
import uuid
from pathlib import Path

import pytest

from src import collector
from src import main as main_mod
from tests.conftest import SAMPLES, TEST_DATABASE_URL, needs_postgres

ROOT = Path(__file__).resolve().parents[1]


class Resp:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@needs_postgres
def test_once_writes_to_postgres_with_runner(monkeypatch, pg_store_factory, capsys):
    name = f"zt_{uuid.uuid4().hex[:12]}"
    probe = pg_store_factory(name)  # 스키마를 만들고, 끝나면 지움
    sep = "&" if "?" in TEST_DATABASE_URL else "?"
    monkeypatch.setenv("DATABASE_URL", f"{TEST_DATABASE_URL}{sep}options=-csearch_path%3D{name}")
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", "FAKEKEY-for-tests-only")
    monkeypatch.setenv("ZOO_RUNNER", "Microsoft AS8075 20.161.x.x US-Virginia")

    def get(url, params=None, timeout=None):
        return Resp(json.loads((SAMPLES / f"api_normal_{params['stationName']}.json").read_text(encoding="utf-8")))
    monkeypatch.setattr(collector.requests, "get", get)

    assert main_mod.main(["--once", "--config", str(ROOT / "config.example.yaml")]) == 0
    assert main_mod.main(["--once", "--config", str(ROOT / "config.example.yaml")]) == 0  # 두 번째 실행도

    rows = probe.conn.execute("SELECT station, runner, status_code FROM calls ORDER BY id").fetchall()
    assert len(rows) == 6 and {r[1] for r in rows} == {"Microsoft AS8075 20.161.x.x US-Virginia"}
    assert {r[2] for r in rows} == {200}
    n = probe.conn.execute("SELECT count(*) FROM records").fetchone()[0]
    assert n == 72  # 3곳 × 24건, 두 번 불러도 중복 없음
    assert probe.get_meta(main_mod.LAST_DAY_KEY) is not None
    msgs = probe.conn.execute("SELECT kind, text FROM messages").fetchall()
    assert msgs  # 단톡방에 무언가 올라감 (샘플 시각이 지금보다 이르면 모두 잠듦 알림 하나)
    out = capsys.readouterr()
    assert "FAKEKEY-for-tests-only" not in out.out + out.err
