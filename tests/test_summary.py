from datetime import date, datetime, timedelta

import pytest

from src import summary
from src.models import KST, CallResult, Finding, Record, State
from src.store import Store

DAY = date(2026, 1, 15)
D0 = datetime(2026, 1, 15, tzinfo=KST)
D1 = D0 + timedelta(days=1)
JONGNO, GANGNAM, YDP = "종로구", "강남구", "영등포구"


def at(hours=0, minutes=0):
    return D0 + timedelta(hours=hours, minutes=minutes)


def add_call(store, station, when, elapsed=300.0, ok=True):
    store.add_call(CallResult(station, when, 200 if ok else 500, elapsed,
                              None if ok else "HTTP 500", [{}]))


def add_records(store, station, pm25, hours=range(1, 25)):
    store.upsert_records([Record(station, at(h), 30.0, pm25, 2) for h in hours])


@pytest.fixture
def store():
    s = Store()
    yield s
    s.close()


@pytest.fixture
def known(store):
    """정답을 아는 하루: 강남 공기 최고, 영등포 갱신 정지 120분, 종로 응답 가장 느림."""
    add_records(store, JONGNO, 30.0)
    add_records(store, GANGNAM, 10.0)
    add_records(store, YDP, 20.0)
    for st, ms in ((JONGNO, 900.0), (GANGNAM, 200.0), (YDP, 400.0)):
        add_call(store, st, at(1), ms)
        add_call(store, st, at(2), ms)
    add_call(store, JONGNO, at(3), 99999.0, ok=False)  # 실패 호출은 평균에서 제외
    store.set_state(YDP, State.STALE, at(5))
    store.set_state(YDP, State.AIR_OK, at(7))
    store.add_findings([Finding(YDP, "stale", at(5)), Finding(YDP, "stale", at(6)),
                        Finding(JONGNO, "latency", at(1))])
    return store


def test_daily_numbers(known, cfg):
    s = summary.daily(known, DAY, cfg)
    assert s.date == DAY
    assert list(s.stations) == [JONGNO, GANGNAM, YDP]
    j = s.stations[JONGNO]
    assert (j.calls, j.ok_calls) == (3, 2)
    assert j.ok_ratio == pytest.approx(2 / 3)
    assert j.mean_elapsed_ms == 900
    assert j.finding_counts == {"stale": 0, "missing": 0, "latency": 1}
    assert j.record_count == 24 and j.pm25_mean == 30 and j.enough_data
    y = s.stations[YDP]
    assert y.stale_minutes == 120
    assert y.finding_counts["stale"] == 2


def test_known_awards(known, cfg):
    got = summary.awards(summary.daily(known, DAY, cfg))
    assert [(a.name, a.stations, a.value) for a in got] == [
        ("최고의 공기상", [GANGNAM], 10.0),
        ("잠꾸러기상", [YDP], 120.0),
        ("느림보상", [JONGNO], 900.0),
    ]
    assert got[0].note == "직접 계산한 값"
    assert got[2].note == "측정소의 성능이 아닙니다"


def test_day_boundaries(store, cfg):
    store.upsert_records([
        Record(JONGNO, D0, 1, 100.0, 1),  # 전날의 "24:00"
        Record(JONGNO, at(1), 1, 10.0, 1),
        Record(JONGNO, D1, 1, 20.0, 1),   # 그날의 "24:00"
        Record(JONGNO, D1 + timedelta(hours=1), 1, 100.0, 1),
    ])
    for when in (D0 - timedelta(seconds=1), D0, D1 - timedelta(seconds=1), D1):
        add_call(store, JONGNO, when)
        store.add_findings([Finding(JONGNO, "missing", when)])
    j = summary.daily(store, DAY, cfg).stations[JONGNO]
    assert j.record_count == 2 and j.pm25_mean == 15
    assert j.calls == 2
    assert j.finding_counts["missing"] == 2


def test_stale_span_is_clipped_to_the_day(store, cfg):
    store.set_state(JONGNO, State.STALE, D0 - timedelta(hours=2))
    store.set_state(JONGNO, State.AIR_OK, at(1))
    store.set_state(JONGNO, State.STALE, at(23))
    store.set_state(JONGNO, State.AIR_OK, D1 + timedelta(hours=3))
    assert summary.daily(store, DAY, cfg).stations[JONGNO].stale_minutes == 120


def test_open_stale_span_stops_at_now(store, cfg):
    store.set_state(JONGNO, State.STALE, at(10))
    assert summary.daily(store, DAY, cfg, now=at(11)).stations[JONGNO].stale_minutes == 60
    later = D1 + timedelta(hours=5)
    assert summary.daily(store, DAY, cfg, now=later).stations[JONGNO].stale_minutes == 14 * 60


def test_enough_data_boundary_and_null_pm25(store, cfg):
    add_records(store, JONGNO, 10.0, range(1, 19))     # 18건
    add_records(store, GANGNAM, 1.0, range(1, 18))     # 17건
    add_records(store, GANGNAM, None, range(18, 25))   # 값이 빈 기록은 세지 않음
    s = summary.daily(store, DAY, cfg)
    assert s.stations[JONGNO].enough_data
    g = s.stations[GANGNAM]
    assert g.record_count == 24 and g.pm25_mean == 1 and not g.enough_data
    air = summary.awards(s)[0]
    assert air.stations == [JONGNO]


def test_ties_are_shared_after_rounding(store, cfg):
    add_records(store, GANGNAM, 10.001)
    add_records(store, JONGNO, 10.004)
    add_records(store, YDP, 10.02)
    for st in (YDP, JONGNO, GANGNAM):
        add_call(store, st, at(1), 500.0)
        store.set_state(st, State.STALE, at(2))
        store.set_state(st, State.AIR_OK, at(3))
    got = summary.awards(summary.daily(store, DAY, cfg))
    assert got[0].stations == [JONGNO, GANGNAM]  # cfg 순서
    assert got[1].stations == [JONGNO, GANGNAM, YDP]
    assert got[2].stations == [JONGNO, GANGNAM, YDP]


def test_no_data_means_no_awards(store, cfg):
    s = summary.daily(store, DAY, cfg)
    j = s.stations[JONGNO]
    assert j.ok_ratio is None and j.mean_elapsed_ms is None and j.pm25_mean is None
    assert summary.awards(s) == []
    msgs = summary.award_messages([], cfg, D1)
    assert [(m.text, m.kind, m.station, m.state) for m in msgs] == [
        ("오늘은 받을 동물이 없어요", "award", None, None)
    ]


def test_no_sleeper_award_without_stale(store, cfg):
    add_call(store, JONGNO, at(1))
    assert [a.name for a in summary.awards(summary.daily(store, DAY, cfg))] == ["느림보상"]


def test_award_message_text(known, cfg):
    msgs = summary.award_messages(summary.awards(summary.daily(known, DAY, cfg)), cfg, D1)
    assert [m.text for m in msgs] == [
        "🏆 최고의 공기상: 🐰 토끼(강남구) - 초미세먼지 평균 10.0㎍/㎥ (직접 계산한 값)",
        "🏆 잠꾸러기상: 🦊 여우(영등포구) - 갱신 정지 120분",
        "🏆 느림보상: 🐻 곰(종로구) - 평균 응답 시간 900ms (측정소의 성능이 아닙니다)",
    ]
    assert all(m.kind == "award" and m.posted_at == D1 for m in msgs)


def test_on_new_day_posts_previous_day(known, cfg):
    now = D1 + timedelta(minutes=5)
    summary.on_new_day(known, now, cfg)
    posted = known.messages(D1)
    assert len(posted) == 3
    assert posted[0].text.startswith("🏆 최고의 공기상: 🐰")
