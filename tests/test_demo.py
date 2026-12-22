"""발표용 기능 시험 = 고장 시험 (기획서 7-1). 실제 API를 부르지 않습니다."""
from collections import Counter
from datetime import date, datetime

import pytest

from src.demo import inject_fault, open_demo_store, replay_day
from src.models import KST, State

DAY = date(2026, 12, 21)


@pytest.fixture
def demo_cfg(cfg, tmp_path):
    cfg.db_path = str(tmp_path / "zoo.db")
    cfg.demo_db_path = str(tmp_path / "demo.db")
    return cfg


@pytest.fixture
def replayed(demo_cfg):
    return replay_day(demo_cfg, DAY)


def since():
    return datetime(2026, 12, 20, tzinfo=KST)


def test_replay_fills_a_day_without_touching_real_db(demo_cfg, replayed, tmp_path):
    calls = replayed.conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
    assert calls == 145 * 3  # 10분마다 3곳, 하루 + 다음 날 첫 바퀴
    assert len(replayed.messages(since())) > 20
    assert not (tmp_path / "zoo.db").exists()  # 실제 DB는 만들지 않음


def test_replay_schedule_faults_are_found(replayed):
    kinds = Counter((f.station, f.kind) for f in replayed.findings(None, since()))
    assert kinds[("강남구", "stale")] > 0     # 14~17시 측정 시각 멈춤
    assert kinds[("영등포구", "latency")] == 1  # 9시 한 번 느림
    assert kinds[("종로구", "missing")] > 0   # 20시 이후 값 비움
    spans = replayed.states("강남구", since())
    assert State.STALE in [s.state for s in spans]
    assert replayed.current_states()["강남구"] != State.STALE  # 17시 이후 회복


def test_replay_without_faults_is_calm(demo_cfg):
    store = replay_day(demo_cfg, DAY, with_faults=False)
    assert store.findings(None, since()) == []
    assert set(store.current_states().values()) == {State.AIR_OK}


@pytest.mark.parametrize("kind,expected_kind,expected_state", [
    ("latency", "latency", State.LATENCY),
    ("drop", "missing", State.MISSING),
    ("freeze", "stale", State.STALE),
])
def test_fault_buttons_are_detected(demo_cfg, kind, expected_kind, expected_state):
    store = replay_day(demo_cfg, DAY, with_faults=False)
    found = inject_fault(demo_cfg, kind, "종로구", store=store)
    assert expected_kind in {f.kind for f in found}
    assert store.current_states()["종로구"] == expected_state
    # 다른 측정소는 그대로
    others = {k: v for k, v in store.current_states().items() if k != "종로구"}
    assert set(others.values()) == {State.AIR_OK}


def test_fault_on_empty_demo_db_replays_first(demo_cfg):
    found = inject_fault(demo_cfg, "freeze", "강남구")
    assert "stale" in {f.kind for f in found}


def test_bad_inputs(demo_cfg):
    with pytest.raises(ValueError):
        inject_fault(demo_cfg, "explode", "종로구")
    with pytest.raises(ValueError):
        inject_fault(demo_cfg, "drop", "부산")


def test_demo_db_must_differ_from_real_db(demo_cfg):
    demo_cfg.demo_db_path = demo_cfg.db_path
    with pytest.raises(ValueError):
        open_demo_store(demo_cfg)


def test_replay_posts_awards_at_midnight(replayed):
    awards = [m for m in replayed.messages(since()) if m.kind == "award"]
    assert awards and all(m.posted_at.date() == date(2026, 12, 22) for m in awards)
    assert any("잠꾸러기상" in m.text and "강남구" in m.text for m in awards)
