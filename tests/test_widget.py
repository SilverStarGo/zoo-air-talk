"""바탕화면 위젯 시험. 창(tkinter) 없이 화면에 보여 줄 줄만 시험합니다 (가짜 DB)."""
import sqlite3
import sys
import types
from datetime import datetime, timedelta
from unittest import mock

import pytest

from src import widget
from src.app import animal_cards
from src.dialogue import Dialogue
from src.models import KST, Record, State
from src.store import Store

T = datetime(2026, 12, 22, 12, 5, tzinfo=KST)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "zoo.db"
    s = Store(path)
    s.upsert_records([Record("종로구", T.replace(minute=0), 40.0, 19.0, 2),
                      Record("강남구", T.replace(hour=9, minute=0), 30.0, 12.5, 1)])
    s.set_state("종로구", State.AIR_OK, T - timedelta(hours=1))
    s.set_state("강남구", State.STALE, T - timedelta(hours=1))
    s.close()
    return path


def test_rows_match_app_animal_cards(cfg, db):
    view = widget.widget_view(cfg, db, as_of=T)
    assert view.notice is None and view.updated == "12:05"
    assert [r.text() for r in view.rows] == [
        "🐻 곰  🏃 뛰어놂  12-22 12:00  PM2.5 19",
        "🐰 토끼  💤 잠듦  12-22 09:00  PM2.5 12.5",
        "🦊 여우  ❔ 소식 없음  -  PM2.5 -",
    ]
    # 화면(app.animal_cards)과 같은 상태·숫자인지
    store = Store.open_readonly(db)
    cards = animal_cards(cfg, store, Dialogue(), T)
    store.close()
    for row, card in zip(view.rows, cards):
        assert row.station == card["station"] and row.state == card["state"]
        assert card["face"] in row.mood
        assert row.pm25 == f"PM2.5 {widget._fmt_pm(card['pm25'])}"


@pytest.mark.parametrize("state,word", [
    (State.STALE, "💤 잠듦"), (State.MISSING, "🍚 배고픔"), (State.AIR_BAD, "😷 마스크"),
    (State.LATENCY, "🐢 느릿느릿"), (State.AIR_OK, "🏃 뛰어놂"),
])
def test_every_state_has_a_word(cfg, tmp_path, state, word):
    s = Store(tmp_path / "z.db")
    s.set_state("영등포구", state, T - timedelta(minutes=10))
    s.close()
    assert widget.widget_view(cfg, tmp_path / "z.db", as_of=T).rows[2].mood == word


def test_reading_does_not_change_db(cfg, db):
    before = db.read_bytes()
    widget.widget_view(cfg, db, as_of=T)
    assert db.read_bytes() == before
    store = Store.open_readonly(db)
    with pytest.raises(sqlite3.OperationalError):
        store.conn.execute("DELETE FROM records")
    store.close()


def test_missing_db_is_not_created(cfg, tmp_path):
    path = tmp_path / "data" / "zoo.db"
    view = widget.widget_view(cfg, path, as_of=T)
    assert view.notice == widget.NO_DATA and view.rows == []
    assert not path.exists() and not path.parent.exists()


def test_empty_db_file_without_tables(cfg, tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    assert widget.widget_view(cfg, path, as_of=T).notice == widget.NO_DATA


def test_db_with_tables_but_no_records(cfg, tmp_path):
    Store(tmp_path / "new.db").close()
    view = widget.widget_view(cfg, tmp_path / "new.db", as_of=T)
    assert view.notice == widget.NO_DATA and len(view.rows) == 3


def test_locked_db_says_try_later(cfg, db):
    writer = sqlite3.connect(db, timeout=0)
    writer.execute("BEGIN EXCLUSIVE")  # 수집기가 쓰는 중
    try:
        view = widget.widget_view(cfg, db, as_of=T, timeout=0.1)
        assert view.notice == widget.TRY_LATER and view.rows == []
    finally:
        writer.rollback()
        writer.close()
    assert widget.widget_view(cfg, db, as_of=T).notice is None  # 다 쓰고 나면 다시 읽힘


def test_reads_while_collector_writes(cfg, db):
    """수집기가 연결을 열어 둔 채 계속 써도(커밋 사이) 읽기가 깨지지 않음."""
    writer = Store(db)
    for i in range(5):
        writer.upsert_records([Record("영등포구", T - timedelta(hours=i), 20.0, 10.0 + i, 1)])
        view = widget.widget_view(cfg, db, as_of=T)
        assert view.notice is None
    writer.close()
    assert view.rows[2].pm25 == "PM2.5 10"


def test_corrupt_db_says_try_later(cfg, tmp_path):
    path = tmp_path / "bad.db"
    path.write_bytes(b"not a sqlite file" * 100)
    assert widget.widget_view(cfg, path, as_of=T).notice in (widget.TRY_LATER, widget.NO_DATA)


def test_relative_db_path_is_from_repo_root(cfg):
    assert widget._db_path(cfg) == widget.ROOT / "data" / "zoo.db"


def test_window_code_runs_with_fake_tkinter(cfg, db):
    """화면이 없는 곳에서 가짜 tkinter로 run()을 돌려, 창 만들기·새로 읽기 예약에 오류가 없는지 봅니다."""
    fake = types.ModuleType("tkinter")
    root = mock.MagicMock()
    root.winfo_reqwidth.return_value = 300
    root.winfo_reqheight.return_value = 90
    root.winfo_screenwidth.return_value = 1920
    root.winfo_screenheight.return_value = 1080
    fake.Tk = mock.MagicMock(return_value=root)
    fake.Frame = mock.MagicMock()
    labels = []

    def make_label(*a, **k):
        lb = mock.MagicMock()
        labels.append(lb)
        return lb
    fake.Label = make_label
    cfg.db_path = str(db)
    with mock.patch.dict(sys.modules, {"tkinter": fake}):
        widget.run(cfg, refresh_ms=1234)
    root.attributes.assert_any_call("-topmost", True)
    root.overrideredirect.assert_called_once_with(True)
    root.after.assert_called_once()
    assert root.after.call_args[0][0] == 1234
    root.geometry.assert_called_with("+1596+918")
    texts = [c.kwargs.get("text") for lb in labels for c in lb.configure.call_args_list]
    assert any(t and "🐻 곰" in t for t in texts)
    assert any(t and "출처: 한국환경공단 에어코리아" in t for t in texts)
    root.mainloop.assert_called_once()
