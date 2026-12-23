"""일시적인 실패(타임아웃·연결 오류)만 한 번 더 부르기. 시도마다 calls에 한 줄, 판정은 마지막 시도."""
import json
import random
import sqlite3
from datetime import datetime, timedelta
from http.client import RemoteDisconnected

import pytest
import requests

from src import collector
from src.collector import fetch_with_retry, is_retryable, retry_settings
from src.main import Runner
from src.models import KST, CallResult
from src.store import Store
from tests.conftest import SAMPLES

T = datetime(2026, 12, 22, 12, 0, tzinfo=KST)


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.text = "" if body is None else json.dumps(body)

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


def ok_body(station="종로구"):
    return json.loads((SAMPLES / f"api_normal_{station}.json").read_text(encoding="utf-8"))


class Http:
    """정해 둔 순서대로 예외를 던지거나 응답을 돌려주는 가짜 requests."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        step = self.script.pop(0) if self.script else self.script_last
        self.script_last = step
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", "FAKEKEY-retry-test")
    monkeypatch.delenv("ZOO_RUNNER", raising=False)


def fetch_using(http):
    return lambda cfg, station, now=None: collector.fetch_station(cfg, station, http=http, now=now)


def run(cfg, http, now=T, sleep=None):
    waits = []
    out = fetch_with_retry(cfg, "종로구", now=now, fetch=fetch_using(http), sleep=sleep or waits.append)
    return out, waits


# ---- 무엇을 다시 부르나 ----
@pytest.mark.parametrize("error,retry", [
    (requests.exceptions.ConnectTimeout("connect timeout"), True),
    (requests.exceptions.ReadTimeout("read timeout=10"), True),
    (requests.exceptions.ConnectionError(RemoteDisconnected("Remote end closed connection")), True),
    (requests.exceptions.ConnectionError("Max retries exceeded"), True),
])
def test_transient_errors_are_retried(cfg, error, retry):
    out, waits = run(cfg, Http(error, Resp(200, ok_body())))
    assert [c.attempt for c in out] == [1, 2]
    assert not out[0].ok and out[0].error.startswith(("타임아웃", "연결 오류"))
    assert out[1].ok and len(out[1].items) == 24


@pytest.mark.parametrize("resp", [
    Resp(403), Resp(500), Resp(429),
    Resp(200, {"response": {"header": {"resultCode": "30", "resultMsg": "SERVICE KEY IS NOT REGISTERED ERROR."}}}),
    Resp(200, None),  # JSON이 아님
    Resp(200, {"oops": 1}),  # 형식이 다름
])
def test_http_api_and_parse_errors_are_not_retried(cfg, resp):
    http = Http(resp, Resp(200, ok_body()))
    out, waits = run(cfg, http)
    assert len(out) == 1 and http.calls == 1 and waits == [] and not out[0].ok


def test_missing_key_is_not_retried(cfg, monkeypatch):
    monkeypatch.delenv("AIRKOREA_SERVICE_KEY")
    http = Http(Resp(200, ok_body()))
    out, _ = run(cfg, http)
    assert len(out) == 1 and http.calls == 0 and not is_retryable(out[0])


def test_success_first_time_is_one_call(cfg):
    out, waits = run(cfg, Http(Resp(200, ok_body())))
    assert len(out) == 1 and out[0].attempt == 1 and waits == []


def test_both_attempts_fail(cfg):
    http = Http(requests.exceptions.ReadTimeout("t1"), requests.exceptions.ConnectionError("c2"))
    out, waits = run(cfg, http)
    assert [c.attempt for c in out] == [1, 2] and http.calls == 2  # 1번만 더 부르고 끝
    assert out[0].error.startswith("타임아웃") and out[1].error.startswith("연결 오류")


def test_retry_count_zero_means_no_retry(cfg):
    cfg.api = {**cfg.api, "retry_count": 0}
    http = Http(requests.exceptions.ReadTimeout("t"), Resp(200, ok_body()))
    out, waits = run(cfg, http)
    assert len(out) == 1 and http.calls == 1 and waits == []


def test_retry_count_two(cfg):
    cfg.api = {**cfg.api, "retry_count": 2}
    http = Http(requests.exceptions.ReadTimeout("t"), requests.exceptions.ReadTimeout("t"), Resp(200, ok_body()))
    out, _ = run(cfg, http)
    assert [c.attempt for c in out] == [1, 2, 3] and out[-1].ok


def test_wait_and_times(cfg):
    cfg.api = {**cfg.api, "retry_wait_sec": 3}
    out, waits = run(cfg, Http(requests.exceptions.ConnectTimeout("t"), Resp(200, ok_body())))
    assert waits == [3.0]  # 기다리는 함수는 시험이 바꿔 끼움 (실제로 기다리지 않음)
    assert out[0].called_at == T and T + timedelta(seconds=3) <= out[1].called_at < T + timedelta(seconds=60)


def test_settings_defaults_and_bad_values(cfg):
    cfg.api = {k: v for k, v in cfg.api.items() if k not in ("retry_count", "retry_wait_sec")}
    assert retry_settings(cfg) == (1, 3.0)
    cfg.api = {**cfg.api, "retry_count": -2, "retry_wait_sec": -1}
    assert retry_settings(cfg) == (0, 0.0)


def test_example_config_has_retry(cfg):
    assert cfg.api["retry_count"] == 1  # 시험 cfg는 기다리는 시간만 0
    from src.config import load_config
    from tests.conftest import ROOT
    assert load_config(ROOT / "config.example.yaml").api["retry_wait_sec"] == 3


# ---- Runner: 시도마다 calls에 한 줄, 판정은 마지막 시도 (SQLite·PostgreSQL) ----
def runner(cfg, store, http):
    return Runner(cfg, store, fetch=fetch_using(http), rng=random.Random(0), sleep=lambda s: None)


def rows(store):
    return [(c.attempt, c.ok) for c in store.calls("종로구", T - timedelta(hours=1), T + timedelta(hours=1))]


def test_runner_timeout_then_success(cfg, any_store):
    cfg.stations = cfg.stations[:1]
    runner(cfg, any_store, Http(requests.exceptions.ReadTimeout("t"), Resp(200, ok_body()))).run_cycle(T)
    assert rows(any_store) == [(1, False), (2, True)]
    recs = any_store.records("종로구", T - timedelta(days=2))
    assert len(recs) == 24 and {r.call_id for r in recs} == {any_store.calls("종로구", T)[1].id}  # 마지막 시도로 저장


def test_runner_both_fail(cfg, any_store):
    cfg.stations = cfg.stations[:1]
    http = Http(requests.exceptions.ReadTimeout("t"), requests.exceptions.ConnectionError("c"))
    runner(cfg, any_store, http).run_cycle(T)
    assert rows(any_store) == [(1, False), (2, False)]
    assert any_store.records("종로구", T - timedelta(days=2)) == []


def test_runner_403_is_one_row(cfg, any_store):
    cfg.stations = cfg.stations[:1]
    http = Http(Resp(403), Resp(200, ok_body()))
    runner(cfg, any_store, http).run_cycle(T)
    assert rows(any_store) == [(1, False)] and http.calls == 1


def test_runner_retry_zero(cfg, any_store):
    cfg.stations = cfg.stations[:1]
    cfg.api = {**cfg.api, "retry_count": 0}
    runner(cfg, any_store, Http(requests.exceptions.ReadTimeout("t"), Resp(200, ok_body()))).run_cycle(T)
    assert rows(any_store) == [(1, False)]


def test_attempt_is_stored_as_number(any_store):
    any_store.add_call(CallResult("종로구", T, None, None, "타임아웃: x", [], attempt=1))
    any_store.add_call(CallResult("종로구", T + timedelta(seconds=13), 200, 1.0, None, [], attempt=2))
    got = any_store.conn.execute("SELECT attempt FROM calls ORDER BY id").fetchall()
    assert [r[0] for r in got] == [1, 2]


def test_old_sqlite_db_gets_attempt_column(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE calls(id INTEGER PRIMARY KEY, station TEXT, called_at TEXT, status_code INTEGER, "
                "elapsed_ms REAL, error TEXT, item_count INTEGER, runner TEXT)")
    con.execute("INSERT INTO calls(station, called_at, status_code) VALUES('종로구', ?, 200)", (T.isoformat(),))
    con.commit()
    con.close()
    s = Store(db)
    assert {"runner", "attempt"} <= s._columns("calls")
    s.add_call(CallResult("종로구", T + timedelta(minutes=15), 200, 1.0, None, [], attempt=2))
    assert [c.attempt for c in s.calls("종로구", T)] == [None, 2]  # 예전 줄은 비어 있음


def test_old_postgres_db_gets_attempt_column(pg_store_factory):
    s = pg_store_factory()
    s.conn.execute("ALTER TABLE calls DROP COLUMN attempt")
    s.conn.commit()
    s.init_schema()
    assert "attempt" in s._columns("calls")
