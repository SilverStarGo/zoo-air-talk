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


# ---- --once로 매번 새로 시작해도 시상은 날짜가 바뀐 뒤 한 번만 (GitHub Actions) ----
def once(cfg, store, now, seen):
    """python -m src.main --once 한 번 = Runner를 새로 만들어 한 바퀴."""
    Runner(cfg, store, fetch=FakeFetch(), rng=random.Random(0),
           on_new_day=lambda st, at: seen.append(at)).run_cycle(now)


def test_award_once_across_separate_once_runs(cfg, any_store):
    from src.main import AWARDED_KEY, LAST_DAY_KEY

    seen = []
    late = datetime(2026, 12, 22, 23, 50, tzinfo=KST)
    for k in range(6):  # 23:50, 00:00, 00:10, 00:20, 00:30, 00:40 (각각 새 Runner)
        once(cfg, any_store, late + timedelta(minutes=10 * k), seen)
    assert seen == [late + timedelta(minutes=10)]  # 날짜가 바뀐 뒤 첫 실행에서 한 번만
    assert any_store.get_meta(LAST_DAY_KEY) == "2026-12-23"
    assert any_store.get_meta(AWARDED_KEY) == "2026-12-22"
    once(cfg, any_store, late + timedelta(days=1, minutes=10), seen)  # 다음 날 자정 뒤
    assert len(seen) == 2 and any_store.get_meta(AWARDED_KEY) == "2026-12-23"


def test_first_ever_run_does_not_award(cfg, any_store):
    seen = []
    once(cfg, any_store, datetime(2026, 12, 23, 0, 5, tzinfo=KST), seen)
    assert seen == []


def test_skipped_days_award_only_yesterday_once(cfg, any_store):
    seen = []
    once(cfg, any_store, datetime(2026, 12, 20, 12, 0, tzinfo=KST), seen)
    once(cfg, any_store, datetime(2026, 12, 23, 9, 0, tzinfo=KST), seen)  # 며칠 멈췄다가 다시
    once(cfg, any_store, datetime(2026, 12, 23, 9, 10, tzinfo=KST), seen)
    assert len(seen) == 1


def test_failed_award_is_retried_next_run(cfg, any_store):
    calls = []

    def flaky(st, at):
        calls.append(at)
        if len(calls) == 1:
            raise RuntimeError("시상 실패")

    def run(now):
        Runner(cfg, any_store, fetch=FakeFetch(), rng=random.Random(0), on_new_day=flaky).run_cycle(now)

    late = datetime(2026, 12, 22, 23, 50, tzinfo=KST)
    run(late)
    run(late + timedelta(minutes=10))  # 실패
    run(late + timedelta(minutes=20))  # 다시 시도해서 성공
    run(late + timedelta(minutes=30))  # 더는 안 함
    assert len(calls) == 2


def test_clock_going_back_does_not_award(cfg, any_store):
    seen = []
    once(cfg, any_store, datetime(2026, 12, 23, 0, 10, tzinfo=KST), seen)
    once(cfg, any_store, datetime(2026, 12, 22, 23, 59, tzinfo=KST), seen)  # 시계가 뒤로 (다른 실행기)
    once(cfg, any_store, datetime(2026, 12, 23, 0, 20, tzinfo=KST), seen)
    assert seen == []


def test_change_line_cooldown_survives_separate_once_runs(cfg, any_store):
    """변화 대사의 쉬는 시간(3시간)이 --once 반복 실행에서도 지켜지는지 (GitHub Actions)."""
    def rising(now):  # 매시 새 자료, 3시간 전보다 늘 10 높음
        return CallResult("강남구", now, 200, 300.0, None,
                          items("강남구", now.replace(minute=0), pm25=lambda i: 20 if i == 0 else 10))

    posted = []
    for hours in range(5):  # T0, +1h, +2h, +3h, +4h (각각 새 Runner)
        fetch = FakeFetch()
        fetch.override["강남구"] = rising
        msgs = Runner(cfg, any_store, fetch=fetch, rng=random.Random(0)).run_cycle(T0 + timedelta(hours=hours))
        posted += [hours for m in msgs if m.kind == "change" and m.station == "강남구"]
    assert posted == [0, 3]  # 처음 한 번, 3시간 지나서 한 번


def test_broken_change_posts_meta_is_ignored(cfg):
    store = Store(":memory:")
    store.set_meta("last_change_posts", "{not json")
    runner = Runner(cfg, store, fetch=FakeFetch(), rng=random.Random(0))
    assert all(v == {} for v in runner.last_change_posts.values())
