"""수집 간격 15분에서도 점검 기준(갱신 정지 150분, 결측 3시간, 응답 지연 창 36개)이 말이 되는지,
가짜 하루(15분 × 96번)를 돌려 확인합니다. 실제 API는 부르지 않습니다."""
import random
from datetime import datetime, timedelta

from src.demo import DemoFetch
from src.main import Runner
from src.models import KST, CallResult
from src.store import Store

DAY = datetime(2026, 12, 22, 0, 5, tzinfo=KST)
STEP = timedelta(minutes=15)


def run_day(cfg, fetch, schedule=None, steps=96):
    assert cfg.collect_interval_min == 15
    store = Store(":memory:")
    runner = Runner(cfg, store, fetch=fetch, rng=random.Random(0), sleep=lambda s: None)
    for i in range(steps):
        now = DAY + STEP * i
        if schedule:
            schedule(fetch, now)
        runner.run_cycle(now)
    return store


def kinds(store, station=None):
    return {(f.station, f.kind) for f in store.findings(station, DAY - timedelta(days=1))}


def test_calm_day_has_no_findings(cfg):
    store = run_day(cfg, DemoFetch(cfg))
    assert kinds(store) == set()
    total = sum(len(store.calls(s.name, DAY - timedelta(hours=1))) for s in cfg.stations)
    assert total == 3 * 96 == 288


def test_faults_are_still_found_at_15_minutes(cfg):
    a, b, c = (s.name for s in cfg.stations)

    def schedule(fetch, now):
        if now.hour == 14 and now.minute < 15:
            fetch.frozen_at[b] = fetch.latest_published(now)  # 14시부터 측정 시각 멈춤
        if now.hour == 9 and 30 <= now.minute < 45:
            fetch.slow_once.add(c)  # 9:35에 한 번 느림
        if now.hour == 20 and now.minute < 15:
            fetch.blank_after[a] = now.replace(minute=0) - timedelta(hours=1)  # 20시부터 값 비움

    store = run_day(cfg, DemoFetch(cfg), schedule)
    found = kinds(store)
    assert (b, "stale") in found and (c, "latency") in found and (a, "missing") in found
    first_stale = min(f.judged_at for f in store.findings(b, DAY) if f.kind == "stale")
    # 멈춘 마지막 측정 시각(13시) + 150분 뒤의 첫 바퀴에서 찾음 (15분 간격이라 늦어도 15분 안)
    assert timedelta(minutes=150) < first_stale - DAY.replace(hour=13, minute=0) <= timedelta(minutes=150 + 15)


def test_occasional_timeouts_are_retried_without_false_alarms(cfg):
    """해외 실행기에서 가끔 생기는 타임아웃·연결 끊김: 다시 불러 성공하면 상태와 판정이 흔들리지 않음."""
    demo = DemoFetch(cfg)
    seen = {"n": 0}

    def flaky(cfg_, station, now=None):
        seen["n"] += 1
        if seen["n"] % 7 == 0:  # 대략 일곱 번에 한 번 첫 시도가 실패
            return CallResult(station, now, None, 10000.0, "타임아웃: ReadTimeout: read timeout=10", [])
        return demo(cfg_, station, now=now)

    store = run_day(cfg, flaky)
    assert kinds(store) == set()
    calls = [c for s in cfg.stations for c in store.calls(s.name, DAY - timedelta(hours=1))]
    retried = [c for c in calls if c.attempt == 2]
    assert retried and all(c.ok for c in retried)
    assert len(calls) == 288 + len(retried) < 500  # 실제 호출 수 = 288 + 실패한 호출 수
