from datetime import datetime, timedelta

from src.app import unread_counts
from src.models import KST, Message, State, StateSpan

T = datetime(2026, 12, 22, 12, 0, tzinfo=KST)
ST = ["종로구", "강남구", "영등포구"]


def msg(i, station, at, kind="normal"):
    return Message(station, at, State.AIR_OK, "x", kind, i)


def asleep(station, start, end=None):
    return StateSpan(station, State.STALE, start, end)


def test_posted_while_awake_is_zero():
    spans = [asleep("강남구", T)]
    m = msg(1, "종로구", T - timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 0}


def test_posted_after_sleep_counts_sleeper():
    spans = [asleep("강남구", T)]
    m = msg(1, "종로구", T + timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 1}


def test_two_asleep_is_two():
    spans = [asleep("강남구", T), asleep("영등포구", T)]
    m = msg(1, "종로구", T + timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 2}


def test_woke_up_all_read():
    spans = [asleep("강남구", T, T + timedelta(hours=1))]
    m = msg(1, "종로구", T + timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=2)) == {1: 0}


def test_own_message_not_counted():
    spans = [asleep("강남구", T), asleep("영등포구", T)]
    m = msg(1, "강남구", T + timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 1}


def test_system_message_counts_all_asleep():
    spans = [asleep(s, T) for s in ST]
    m = msg(1, None, T + timedelta(minutes=10), "system")
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 3}


def test_same_time_as_sleep_start_counts():
    spans = [asleep("강남구", T)]
    m = msg(1, "종로구", T)
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 1}


def test_other_states_not_asleep():
    spans = [StateSpan("강남구", State.AIR_BAD, T, None)]
    m = msg(1, "종로구", T + timedelta(minutes=10))
    assert unread_counts([m], spans, ST, T + timedelta(hours=1)) == {1: 0}


def test_multiple_messages():
    spans = [asleep("강남구", T)]
    ms = [msg(1, "종로구", T - timedelta(minutes=1)), msg(2, "종로구", T + timedelta(minutes=1))]
    assert unread_counts(ms, spans, ST, T + timedelta(hours=1)) == {1: 0, 2: 1}
