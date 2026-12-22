"""main 한 바퀴 시험. 실제 API 대신 가짜 fetch를 씁니다."""
import random
from datetime import datetime, timedelta

import pytest

from src.main import Runner
from src.models import KST, CallResult, State
from src.store import Store

T0 = datetime(2026, 12, 22, 12, 20, tzinfo=KST)  # 12:00 데이터가 올라온 뒤
STATIONS = ["종로구", "강남구", "영등포구"]


def fmt(t):
    if t.hour == 0:
        return (t - timedelta(days=1)).strftime("%Y-%m-%d") + " 24:00"
    return t.strftime("%Y-%m-%d %H:%M")


def items(station, latest, hours=6, pm25=lambda i: 20, grade="2"):
    """latest부터 거꾸로 hours개 (최신이 먼저, 실제 응답과 같은 순서). i=0이 최신."""
    return [
        {"stationName": station, "dataTime": fmt(latest - timedelta(hours=i)),
         "pm10Value": "40", "pm25Value": str(pm25(i)), "khaiGrade": grade}
        for i in range(hours)
    ]


class FakeFetch:
    """측정소별로 돌려줄 응답을 바꿀 수 있는 가짜 fetch."""

    def __init__(self):
        self.latest = {s: T0.replace(minute=0) for s in STATIONS}
        self.override = {}

    def __call__(self, cfg, station, now=None):
        if station in self.override:
            r = self.override[station]
            if isinstance(r, Exception):
                raise r
            return r(now) if callable(r) else r
        return CallResult(station, now, 200, 300.0, None, items(station, self.latest[station]))


@pytest.fixture
def setup(cfg):
    store = Store(":memory:")
    fetch = FakeFetch()
    runner = Runner(cfg, store, fetch=fetch, rng=random.Random(0))
    return runner, store, fetch


def test_first_cycle_everyone_says_hello(setup):
    runner, store, _ = setup
    msgs = runner.run_cycle(T0)
    assert store.current_states() == {s: State.AIR_OK for s in STATIONS}
    assert [m.station for m in msgs] == STATIONS and all(m.kind == "normal" for m in msgs)
    assert len(store.calls("종로구", T0 - timedelta(hours=1))) == 1
    assert len(store.records("종로구", T0 - timedelta(days=1))) == 6


def test_quiet_when_nothing_changes(setup):
    runner, store, _ = setup
    runner.run_cycle(T0)
    # 시간당 갱신이라 10분 뒤에는 같은 값: 새 메시지 없음
    assert runner.run_cycle(T0 + timedelta(minutes=10)) == []
    assert len(store.messages(T0 - timedelta(days=1))) == 3


def test_new_data_brings_a_new_message(setup):
    runner, _, fetch = setup
    runner.run_cycle(T0)
    for s in STATIONS:
        fetch.latest[s] += timedelta(hours=1)
    msgs = runner.run_cycle(T0 + timedelta(hours=1))
    assert {m.station for m in msgs} == set(STATIONS)


def test_stale_station_sleeps_and_others_look_for_it(setup, cfg):
    runner, store, fetch = setup
    runner.run_cycle(T0)
    # 종로구만 측정 시각이 멈춤, 나머지는 계속 갱신
    t = T0
    for _ in range(3):
        t += timedelta(hours=1)
        for s in ("강남구", "영등포구"):
            fetch.latest[s] += timedelta(hours=1)
        msgs = runner.run_cycle(t)
    assert store.current_states()["종로구"] == State.STALE
    all_msgs = store.messages(T0)
    notices = [m for m in all_msgs if m.kind == "system"]
    assert len(notices) == 1 and "종로구" in notices[0].text
    finders = [m for m in all_msgs if "곰" in m.text and m.station in ("강남구", "영등포구")]
    assert finders, "다른 동물이 잠든 곰을 찾아야 함"
    # 잠든 동물은 말이 없음
    assert not [m for m in all_msgs if m.station == "종로구" and m.posted_at > T0]


def test_all_asleep_notice_only_once(setup):
    runner, store, _ = setup
    runner.run_cycle(T0)
    t = T0
    for _ in range(4):  # 아무도 새 데이터가 없음
        t += timedelta(hours=1)
        runner.run_cycle(t)
    assert all(s == State.STALE for s in store.current_states().values())
    alls = [m for m in store.messages(T0) if m.text == "지금은 모든 측정소의 소식이 없습니다"]
    assert len(alls) == 1


def test_change_line_when_pm25_rises(setup):
    runner, store, fetch = setup
    # 3시간 전 10 → 지금 20 (기준 5 이상 상승)
    fetch.override["강남구"] = lambda now: CallResult(
        "강남구", now, 200, 300.0, None, items("강남구", T0.replace(minute=0), pm25=lambda i: 20 if i == 0 else 10))
    msgs = runner.run_cycle(T0)
    changes = [m for m in msgs if m.kind == "change"]
    assert len(changes) == 1 and changes[0].station == "강남구"
    assert runner.last_change_posts["강남구"].get("up") == T0


def test_empty_result_is_missing(setup):
    runner, store, fetch = setup
    runner.run_cycle(T0)
    # 데이터가 있던 측정소가 다음 호출에서 결과 0건 (처음부터 0건이면 기록이 없어 갱신 정지가 우선)
    fetch.override["영등포구"] = lambda now: CallResult("영등포구", now, 200, 300.0, None, [])
    t = T0 + timedelta(minutes=10)
    runner.run_cycle(t)
    assert store.current_states()["영등포구"] == State.MISSING
    assert store.findings("영등포구", t)[0].evidence == {"reason": "empty"}


def test_air_bad_state(setup):
    runner, store, fetch = setup
    fetch.override["종로구"] = lambda now: CallResult(
        "종로구", now, 200, 300.0, None, items("종로구", T0.replace(minute=0), grade="3"))
    runner.run_cycle(T0)
    assert store.current_states()["종로구"] == State.AIR_BAD


def test_one_station_crashing_does_not_stop_others(setup):
    runner, store, fetch = setup
    fetch.override["종로구"] = RuntimeError("뜻밖의 오류")
    msgs = runner.run_cycle(T0)
    assert {m.station for m in msgs} == {"강남구", "영등포구"}
    assert set(store.current_states()) == {"강남구", "영등포구"}


def test_failed_call_is_recorded(setup):
    runner, store, fetch = setup
    fetch.override["강남구"] = lambda now: CallResult("강남구", now, None, None, "연결 오류: down", [])
    runner.run_cycle(T0)
    c = store.calls("강남구", T0)[0]
    assert c.error == "연결 오류: down" and not c.ok


def test_new_day_hook_runs_once_when_date_changes(cfg):
    seen = []
    runner = Runner(cfg, Store(":memory:"), fetch=FakeFetch(), rng=random.Random(0),
                    on_new_day=lambda store, now: seen.append(now))
    late = datetime(2026, 12, 22, 23, 55, tzinfo=KST)
    runner.run_cycle(late)
    runner.run_cycle(late + timedelta(minutes=10))  # 다음 날 00:05
    runner.run_cycle(late + timedelta(minutes=20))
    assert seen == [late + timedelta(minutes=10)]
