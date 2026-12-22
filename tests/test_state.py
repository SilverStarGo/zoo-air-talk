from datetime import datetime

from src.models import KST, Finding, Record, State
from src.state import all_asleep, decide

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=KST)


def f(kind):
    return Finding("종로구", kind, NOW)


def rec(grade, pm25=10.0):
    return Record("종로구", NOW, 20.0, pm25, grade)


def test_air_ok():
    assert decide([], rec(2)) == State.AIR_OK


def test_air_bad_grades():
    assert decide([], rec(3)) == State.AIR_BAD
    assert decide([], rec(4)) == State.AIR_BAD
    assert decide([], rec(2), air_bad_grades=(2,)) == State.AIR_BAD


def test_stale_beats_air_bad():
    assert decide([f("stale")], rec(4)) == State.STALE


def test_air_bad_beats_latency():
    assert decide([f("latency")], rec(3)) == State.AIR_BAD


def test_missing_beats_latency():
    assert decide([f("missing"), f("latency")], rec(1)) == State.MISSING


def test_stale_beats_missing():
    assert decide([f("missing"), f("stale")], rec(1)) == State.STALE


def test_latency_only():
    assert decide([f("latency")], rec(1)) == State.LATENCY


def test_missing_beats_air_bad():
    assert decide([f("missing")], rec(4)) == State.MISSING


def test_no_record_is_missing():
    assert decide([], None) == State.MISSING


def test_no_grade_is_missing():
    assert decide([], rec(None)) == State.MISSING


def test_all_asleep_all():
    assert all_asleep({"a": State.STALE, "b": State.STALE, "c": State.STALE})


def test_all_asleep_one_awake():
    assert not all_asleep({"a": State.STALE, "b": State.AIR_OK, "c": State.STALE})


def test_all_asleep_empty():
    assert not all_asleep({})
