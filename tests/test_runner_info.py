"""calls.runner: 실행기 정보 기록 (ZOO_RUNNER, 없으면 local), 예전 DB에 칸 더하기, incident-report 실행기별 집계."""
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src import collector
from src.models import KST, CallResult
from src.store import Store

ROOT = Path(__file__).resolve().parents[1]
T = datetime(2026, 12, 22, 9, 0, tzinfo=KST)
OLD_CALLS = ("CREATE TABLE calls(id INTEGER PRIMARY KEY, station TEXT, called_at TEXT, status_code INTEGER, "
             "elapsed_ms REAL, error TEXT, item_count INTEGER)")


@pytest.mark.parametrize("env,want", [
    (None, "local"), ("", "local"), ("   ", "local"),
    ("Microsoft AS8075 20.161.x.x", "Microsoft AS8075 20.161.x.x"),
    ("Amazon\n AS16509   44.x.x.x", "Amazon AS16509 44.x.x.x"),
])
def test_current_runner(monkeypatch, env, want):
    if env is None:
        monkeypatch.delenv("ZOO_RUNNER", raising=False)
    else:
        monkeypatch.setenv("ZOO_RUNNER", env)
    assert collector.current_runner() == want


def test_current_runner_is_capped(monkeypatch):
    monkeypatch.setenv("ZOO_RUNNER", "x" * 500)
    assert len(collector.current_runner()) == collector.RUNNER_MAX


class Resp:
    status_code = 200

    def json(self):
        return {"response": {"header": {"resultCode": "00"}, "body": {"items": []}}}


@pytest.mark.parametrize("ok", [True, False])
def test_fetch_station_sets_runner(cfg, monkeypatch, ok):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", "FAKEKEY1234")
    monkeypatch.setenv("ZOO_RUNNER", "Microsoft AS8075 20.161.x.x")

    class Http:
        @staticmethod
        def get(url, params=None, timeout=None):
            if not ok:
                raise ConnectionError("down")
            return Resp()
    call = collector.fetch_station(cfg, "종로구", http=Http, now=T)
    assert call.runner == "Microsoft AS8075 20.161.x.x" and call.ok is ok


def test_store_keeps_runner(any_store):
    any_store.add_call(CallResult("종로구", T, 200, 1.0, None, [], runner="Amazon AS16509 44.x.x.x"))
    any_store.add_call(CallResult("종로구", T + timedelta(minutes=10), 200, 1.0, None, []))
    got = any_store.calls("종로구", T)
    assert [c.runner for c in got] == ["Amazon AS16509 44.x.x.x", "local"]


def test_old_sqlite_db_gets_runner_column(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(OLD_CALLS)
    con.execute("INSERT INTO calls(station, called_at, status_code, elapsed_ms, error, item_count) "
                "VALUES('종로구', ?, 200, 1.0, NULL, 3)", (T.isoformat(),))
    con.commit()
    con.close()
    s = Store(db)
    s.init_schema()  # 두 번 불러도 됨
    assert "runner" in s._columns("calls")
    old = s.calls("종로구", T)[0]
    assert old.runner is None and old.item_count == 3  # 예전 줄은 비어 있음
    s.add_call(CallResult("종로구", T + timedelta(minutes=10), 200, 1.0, None, [], runner="local"))
    assert [c.runner for c in s.calls("종로구", T)] == [None, "local"]


def test_old_postgres_db_gets_runner_column(pg_store_factory):
    s = pg_store_factory()
    s.conn.execute("ALTER TABLE calls DROP COLUMN runner")  # 예전 모양으로
    s.conn.commit()
    assert "runner" not in s._columns("calls")
    s.init_schema()
    assert "runner" in s._columns("calls")
    s.add_call(CallResult("종로구", T, 200, 1.0, None, [], runner="Microsoft AS8075 20.161.x.x"))
    assert s.calls("종로구", T)[0].runner == "Microsoft AS8075 20.161.x.x"


def test_readonly_old_db_without_runner_still_reads(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(OLD_CALLS)
    con.execute("INSERT INTO calls(station, called_at, status_code) VALUES('종로구', ?, 200)", (T.isoformat(),))
    con.commit()
    con.close()
    s = Store.open_readonly(db)
    assert s.calls("종로구", T)[0].runner is None


SCRIPT = ROOT / "plugin" / "skills" / "incident-report" / "scripts" / "count_incidents.py"


def run_script(db):
    r = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-22", "--db", str(db)],
                       capture_output=True, encoding="utf-8", errors="replace", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_incident_report_counts_by_runner(tmp_path):
    db = tmp_path / "zoo.db"
    s = Store(db)
    ms, amz = "Microsoft AS8075 20.161.x.x", "Amazon AS16509 44.x.x.x"
    for i, st in enumerate(["종로구", "강남구", "영등포구"]):
        s.add_call(CallResult(st, T + timedelta(minutes=i), 200, 300.0, None, [], runner=ms))
        s.add_call(CallResult(st, T + timedelta(hours=1, minutes=i), None, 10000.0,
                              "타임아웃: ConnectTimeout: x", [], runner=amz))
    s.add_call(CallResult("강남구", T + timedelta(hours=2), None, 10000.0, "타임아웃: ReadTimeout: x", [], runner=ms))
    s.close()
    out = run_script(db)
    assert out["calls_by_runner"] == {
        amz: {"calls": 3, "failed": 3, "kinds": {"타임아웃": 3}},
        ms: {"calls": 4, "failed": 1, "kinds": {"타임아웃": 1}},
    }


def test_incident_report_old_db_without_runner(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(OLD_CALLS)
    con.execute("CREATE TABLE findings(id INTEGER PRIMARY KEY, station TEXT, kind TEXT, judged_at TEXT, evidence TEXT)")
    con.execute("INSERT INTO calls(station, called_at, status_code, error) VALUES('종로구', ?, NULL, '연결 오류: x')",
                (T.isoformat(),))
    con.commit()
    con.close()
    out = run_script(db)
    assert out["calls_by_runner"] == {"(기록 없음)": {"calls": 1, "failed": 1, "kinds": {"연결 오류": 1}}}
