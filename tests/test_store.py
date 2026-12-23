from datetime import datetime, timedelta

import pytest

from src.collector import parse_items
from src.models import KST, CallResult, Finding, Message, Record, State
from src.store import Store

T0 = datetime(2026, 12, 22, 0, 0, tzinfo=KST)


def h(n):
    return T0 + timedelta(hours=n)


@pytest.fixture
def store(any_store):
    """SQLite와, TEST_DATABASE_URL이 있으면 PostgreSQL로도 같은 시험을 돌립니다."""
    return any_store


def table_names(store):
    if store.dialect == "postgres":
        sql = "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    else:
        sql = "SELECT name FROM sqlite_master WHERE type='table'"
    return {r[0] for r in store.conn.execute(sql)}


def test_init_schema_twice(store):
    store.init_schema()
    store.init_schema()
    assert {"calls", "records", "findings", "states", "messages", "meta"} <= table_names(store)


def test_meta_get_set(store):
    assert store.get_meta("last_day") is None
    store.set_meta("last_day", "2026-12-22")
    store.set_meta("last_day", "2026-12-23")
    assert store.get_meta("last_day") == "2026-12-23"


def test_text_with_percent_and_question_mark(store):
    mid = store.add_message(Message(None, h(0), None, "미세먼지 100%? 정말?", "system"))
    assert store.messages(h(0))[0].text == "미세먼지 100%? 정말?" and store.messages(h(0))[0].id == mid


def test_floats_are_kept_exactly(store):
    store.add_call(CallResult("종로구", h(0), 200, 123.456789, None, []))
    store.upsert_records([Record("종로구", h(0), 12.3456789, 0.1, 1)])
    assert store.calls("종로구", h(0))[0].elapsed_ms == 123.456789
    assert store.records("종로구", h(0))[0].pm10 == 12.3456789


def test_add_call_and_query(store):
    c1 = CallResult("종로구", h(0), 200, 120.5, None, [{"a": 1}, {"a": 2}])
    c2 = CallResult("종로구", h(1), None, None, "연결 오류", [])
    c3 = CallResult("강남구", h(1), 200, 90.0, None, [])
    ids = [store.add_call(c) for c in (c2, c1, c3)]
    assert len(set(ids)) == 3
    got = store.calls("종로구", h(0))
    assert [c.called_at for c in got] == [h(0), h(1)]  # 오래된 순
    assert got[0].elapsed_ms == 120.5 and got[0].id is not None and got[0].items == []
    assert got[1].error == "연결 오류" and got[1].status_code is None
    assert store.conn.execute("SELECT item_count FROM calls WHERE id = ?", (got[0].id,)).fetchone()[0] == 2
    assert [c.called_at for c in store.calls("종로구", h(0), h(0))] == [h(0)]
    assert got[0].called_at.utcoffset() == timedelta(hours=9)


def test_iso_string_in_db(store):
    store.upsert_records([Record("종로구", h(0), 1.0, 2.0, 1)])
    assert store.conn.execute("SELECT data_time FROM records").fetchone()[0] == "2026-12-22T00:00:00+09:00"


def test_duplicate_save_same_response_twice(store, load_sample):
    items = load_sample("api_normal_종로구.json")["response"]["body"]["items"]
    recs = parse_items(CallResult("종로구", h(0), 200, 1.0, None, items), 1)
    assert store.upsert_records(recs) == 24
    assert store.upsert_records(recs) == 0
    assert len(store.records("종로구", h(-48))) == 24


def test_upsert_fills_later_values(store):
    store.upsert_records([Record("강남구", h(0), None, None, None, 1)])
    assert store.upsert_records([Record("강남구", h(0), 40.0, 20.0, 2, 2)]) == 0
    r = store.records("강남구", h(0))[0]
    assert (r.pm10, r.pm25, r.khai_grade, r.call_id) == (40.0, 20.0, 2, 2)
    # 나중 응답이 다시 비어 있어도 채워진 값은 유지
    store.upsert_records([Record("강남구", h(0), None, None, None, 3)])
    r = store.records("강남구", h(0))[0]
    assert (r.pm10, r.pm25, r.khai_grade) == (40.0, 20.0, 2)


def test_records_range_and_latest(store):
    store.upsert_records([Record("종로구", h(i), float(i), float(i), 1) for i in (3, 1, 2, 0)])
    store.upsert_records([Record("강남구", h(9), 1.0, 1.0, 1)])
    assert [r.data_time for r in store.records("종로구", h(1), h(2))] == [h(1), h(2)]
    assert [r.data_time for r in store.records("종로구", h(0))] == [h(0), h(1), h(2), h(3)]
    assert store.latest_record("종로구").data_time == h(3)
    assert store.latest_record("없음") is None


def test_findings(store):
    store.add_findings([
        Finding("종로구", "stale", h(2), {"age_min": 200.5, "메모": "한글"}),
        Finding("강남구", "missing", h(1), {"ratio": 0.67}),
    ])
    assert [f.kind for f in store.findings(None, h(0))] == ["missing", "stale"]
    only = store.findings("종로구", h(0))
    assert len(only) == 1 and only[0].evidence == {"age_min": 200.5, "메모": "한글"}
    assert store.findings(None, h(0), h(1))[0].station == "강남구" and len(store.findings(None, h(0), h(1))) == 1


def test_set_state(store):
    assert store.set_state("종로구", State.AIR_OK, h(0)) is True
    assert store.set_state("종로구", State.AIR_OK, h(1)) is False
    assert store.set_state("종로구", State.STALE, h(2)) is True
    store.set_state("강남구", State.MISSING, h(2))
    assert store.current_states() == {"종로구": State.STALE, "강남구": State.MISSING}
    spans = store.states("종로구", h(0))
    assert [(s.state, s.started_at, s.ended_at) for s in spans] == [
        (State.AIR_OK, h(0), h(2)), (State.STALE, h(2), None)]


def test_states_overlap(store):
    store.set_state("종로구", State.AIR_OK, h(0))
    store.set_state("종로구", State.STALE, h(5))
    store.set_state("종로구", State.AIR_OK, h(8))
    assert [s.state for s in store.states("종로구", h(6), h(7))] == [State.STALE]
    assert [s.state for s in store.states("종로구", h(1), h(2))] == [State.AIR_OK]
    assert len(store.states(None, h(0))) == 3
    assert store.states("종로구", h(10))[0].ended_at is None  # 지금 상태는 항상 겹침
    assert store.states("강남구", h(0)) == []


def test_messages(store):
    m1 = Message("종로구", h(1), State.AIR_OK, "안녕", "normal")
    m2 = Message(None, h(0), None, "시스템", "system")
    id1, id2 = store.add_message(m1), store.add_message(m2)
    assert id1 != id2
    got = store.messages(h(0))
    assert [m.text for m in got] == ["시스템", "안녕"]
    assert got[0].station is None and got[0].state is None and got[1].state == State.AIR_OK
    assert got[1].id == id1 and got[1].kind == "normal"
    assert [m.text for m in store.messages(h(1), h(1))] == ["안녕"]


def test_file_db_persists(tmp_path):
    path = tmp_path / "sub" / "z.db"
    s = Store(path)
    s.upsert_records([Record("종로구", h(0), 1.0, 1.0, 1)])
    s.close()
    assert len(Store(path).records("종로구", h(0))) == 1


def test_calls_from_db_keep_item_count_so_missing_check_is_not_fooled(store, cfg):
    # DB에서 읽은 호출은 items가 비어 있어도 item_count로 결과 건수를 알 수 있어야 함
    from src.checks import missing

    store.add_call(CallResult("종로구", h(0), 200, 100.0, None, [{"a": 1}] * 24))
    got = store.calls("종로구", h(0))
    assert got[0].items == [] and got[0].item_count == 24
    assert missing.check(got, [Record("종로구", h(0), 30.0, 15.0, 2)], h(0), cfg) is None
    store.add_call(CallResult("종로구", h(1), 200, 100.0, None, []))
    got = store.calls("종로구", h(0))
    assert got[-1].item_count == 0
    assert missing.check(got, [], h(1), cfg).evidence == {"reason": "empty"}
