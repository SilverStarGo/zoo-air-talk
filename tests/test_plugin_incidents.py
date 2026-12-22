"""plugin/skills/incident-report/scripts/count_incidents.py 시험 (가짜 DB)."""
import importlib.util
import json
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from src.models import KST, CallResult, Finding
from src.store import Store

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "plugin" / "skills" / "incident-report" / "scripts" / "count_incidents.py"
FAKE_KEY = "AbC+dEf/GhIjK+LmN0pQ==" * 4  # 실제 키가 아님

spec = importlib.util.spec_from_file_location("count_incidents", SCRIPT)
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

D = datetime(2026, 12, 22, tzinfo=KST)


def at(h, m=0):
    return D + timedelta(hours=h, minutes=m)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "zoo.db"
    s = Store(path)
    ok = lambda st, t: CallResult(st, t, 200, 300.0, None, [{}])  # noqa: E731
    for st in ("종로구", "강남구", "영등포구"):
        for h in range(4):
            s.add_call(ok(st, at(h)))
    s.add_call(CallResult("종로구", at(5), None, 10000.0, "타임아웃: ReadTimeout: ...", []))
    s.add_call(CallResult("종로구", at(6), None, 10000.0, "타임아웃: ReadTimeout: ...", []))
    s.add_call(CallResult("강남구", at(5), None, 5.0,
                          f"연결 오류: ConnectionError: https://x/?serviceKey={FAKE_KEY}&a=1", []))
    s.add_call(CallResult("강남구", at(6), 403, 50.0, "HTTP 403", []))
    s.add_call(CallResult("영등포구", at(5), 200, 80.0, "30 SERVICE KEY IS NOT REGISTERED ERROR.", []))
    s.add_call(CallResult("영등포구", at(6), None, None, "환경변수 AIRKOREA_SERVICE_KEY 에 인증키를 넣어 주세요.", []))
    s.add_call(ok("종로구", D - timedelta(minutes=1)))  # 전날 23:59 → 세지 않음
    s.add_findings([
        Finding("종로구", "stale", at(7), {"minutes_since": 160}),
        Finding("종로구", "stale", at(7, 10), {"minutes_since": 170}),
        Finding("강남구", "missing", at(8), {"reason": "empty"}),
        Finding("영등포구", "latency", at(9), {"elapsed_ms": 5000}),
        Finding("영등포구", "latency", D + timedelta(days=1), {}),  # 다음 날 → 세지 않음
    ])
    s.close()
    return path


def by(result):
    return {(i["station"], i["kind"]): i for i in result["incidents"]}


def test_counts_by_station_and_kind(db):
    r = ci.count(db, date(2026, 12, 22))
    assert r["total_calls"] == 18
    assert r["calls_by_station"] == {"종로구": 6, "강남구": 6, "영등포구": 6}
    got = {k: v["count"] for k, v in by(r).items()}
    assert got == {
        ("종로구", "타임아웃"): 2,
        ("종로구", "갱신 정지"): 2,
        ("강남구", "연결 오류"): 1,
        ("강남구", "HTTP 오류"): 1,
        ("강남구", "결측"): 1,
        ("영등포구", "API 오류 코드"): 1,
        ("영등포구", "기타 오류"): 1,
        ("영등포구", "응답 지연"): 1,
    }
    stale = by(r)[("종로구", "갱신 정지")]
    assert (stale["first"], stale["last"], stale["calls"], stale["date"]) == ("07:00", "07:10", 6, "2026-12-22")
    assert "30 SERVICE KEY" in by(r)[("영등포구", "API 오류 코드")]["evidence"]


def test_key_is_masked_in_evidence(db):
    r = ci.count(db, date(2026, 12, 22))
    text = json.dumps(r, ensure_ascii=False)
    assert FAKE_KEY not in text and FAKE_KEY[:20] not in text
    assert "serviceKey=***" in by(r)[("강남구", "연결 오류")]["evidence"]


def test_db_is_opened_read_only(db):
    before = db.read_bytes()
    conn = ci.open_readonly(db)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM calls")
    conn.close()
    ci.count(db, date(2026, 12, 22))
    assert db.read_bytes() == before


def test_missing_db_is_not_created(tmp_path):
    missing = tmp_path / "none.db"
    with pytest.raises(FileNotFoundError):
        ci.count(missing, date(2026, 12, 22))
    assert not missing.exists()


def test_cli_prints_json(db):
    out = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-22", "--db", str(db)],
                         capture_output=True, check=True)
    r = json.loads(out.stdout.decode("utf-8"))
    assert r["date"] == "2026-12-22" and len(r["incidents"]) == 8
    quiet = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-25", "--db", str(db)],
                           capture_output=True, check=True)
    assert json.loads(quiet.stdout.decode("utf-8"))["incidents"] == []


def test_cli_missing_db_exit_1(tmp_path):
    r = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-22", "--db", str(tmp_path / "x.db")],
                       capture_output=True)
    assert r.returncode == 1 and not (tmp_path / "x.db").exists()


def _cp949_env():
    env = {k: v for k, v in __import__("os").environ.items() if k != "PYTHONUTF8"}
    env["PYTHONIOENCODING"] = "cp949"
    return env


def test_cli_output_is_utf8_even_when_console_is_cp949(db, tmp_path):
    out = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-22", "--db", str(db)],
                         capture_output=True, env=_cp949_env())
    assert out.returncode == 0
    assert json.loads(out.stdout.decode("utf-8"))["incidents"][0]["station"] in ("종로구", "강남구", "영등포구")
    err = subprocess.run([sys.executable, str(SCRIPT), "--date", "2026-12-22", "--db", str(tmp_path / "없음.db")],
                         capture_output=True, env=_cp949_env())
    assert err.returncode == 1
    assert "DB 파일이 없습니다" in json.loads(err.stderr.decode("utf-8"))["error"]
