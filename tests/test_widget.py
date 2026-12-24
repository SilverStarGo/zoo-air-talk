"""바탕화면 위젯 시험. 창(tkinter) 없이 화면에 보여 줄 줄만 시험합니다 (가짜 DB)."""
import json
import sqlite3
import sys
import threading
import time
import types
from datetime import datetime, timedelta
from unittest import mock

import pytest
import requests

from src import widget
from src.app import animal_cards
from src.dialogue import Dialogue
from src.models import KST, Record, State
from src.store import Store
from src.web_api import state_response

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


# ---- 배포 화면(/api/state)에서 읽기 ----
class FakeHttp:
    def __init__(self, status=200, body=b"", exc=None):
        self.status, self.body, self.exc, self.urls = status, body, exc, []

    def get(self, url, timeout):
        self.urls.append(url)
        if self.exc:
            raise self.exc
        resp = requests.Response()
        resp.status_code, resp._content = self.status, self.body
        return resp


def test_cloud_rows_match_local_rows(cfg, db):
    """진짜 /api/state 답으로 만든 줄이 같은 DB를 직접 읽은 줄과 같음."""
    status, _, body = state_response(lambda: Store.open_readonly(db), now=T)
    http = FakeHttp(status, body)
    view = widget.cloud_view(cfg, as_of=T, http=http)
    assert view == widget.widget_view(cfg, db, as_of=T)
    assert http.urls == [widget.STATE_URL]


def test_cloud_rows_follow_config_order(cfg, db):
    data = json.loads(state_response(lambda: Store.open_readonly(db), now=T)[2])
    data["cards"].reverse()
    view = widget.cloud_view(cfg, as_of=T, http=FakeHttp(body=json.dumps(data).encode()))
    assert [r.station for r in view.rows] == ["종로구", "강남구", "영등포구"]


def test_cloud_view_carries_stopped_notice(cfg, db):
    data = json.loads(state_response(lambda: Store.open_readonly(db), now=T)[2])
    data["stopped_notice"] = "수집이 멈췄어요."
    assert widget.cloud_view(cfg, http=FakeHttp(body=json.dumps(data).encode())).stopped == "수집이 멈췄어요."
    del data["stopped_notice"]  # 아직 새 버전이 배포되지 않은 답
    view = widget.cloud_view(cfg, http=FakeHttp(body=json.dumps(data).encode()))
    assert view.stopped is None and view.notice is None


@pytest.mark.parametrize("stopped", [None, "수집이 멈췄어요."])
def test_window_shows_stopped_notice_only_when_stopped(cfg, stopped):
    fake, root, made = fake_tk()
    with mock.patch.dict(sys.modules, {"tkinter": fake}), mock.patch.object(widget, "draw_animal"), \
            mock.patch.object(widget, "widget_view", return_value=widget.WidgetView(stopped=stopped)):
        widget.run(cfg)
    label = next(lb for lb in made["Label"] if "wraplength" in lb.kwargs)
    assert label.pack.called == bool(stopped)
    if stopped:
        assert label.configure.call_args.kwargs["text"] == "⚠ 수집이 멈췄어요."


@pytest.mark.parametrize("http", [
    FakeHttp(exc=requests.ConnectionError("끊김")), FakeHttp(503, b'{"error": "x"}'), FakeHttp(body=b"<html>"),
    FakeHttp(body=b'{"cards": []}'),
])
def test_cloud_failure_says_try_later(cfg, http):
    view = widget.cloud_view(cfg, as_of=T, http=http)
    assert view.notice == widget.TRY_LATER and view.rows == []


def test_window_does_not_wait_for_internet(cfg):
    """받는 동안 창은 멈추지 않고, 다 받으면 화면에 넣고 1분 뒤를 예약합니다."""
    fake, root, made = fake_tk()
    go = threading.Event()

    def fetch():
        go.wait(5)
        return widget.WidgetView([widget.WidgetRow("종로구", "🐻 곰", "😷 마스크", "12-22 12:00", "PM2.5 65",
                                                   State.AIR_BAD)] * 3, None, "12:05")

    with mock.patch.dict(sys.modules, {"tkinter": fake}), mock.patch.object(widget, "draw_animal"):
        widget.run(cfg, refresh_ms=60000, fetch=fetch)
    root.mainloop.assert_called_once()  # fetch가 끝나기 전에 창이 뜸
    wait = next(c.args[1] for c in root.after.call_args_list if c.args[0] == widget.POLL_MS)
    root.after.reset_mock()
    wait()
    assert [c.args[0] for c in root.after.call_args_list] == [widget.POLL_MS]  # 아직이면 다시 확인
    go.set()
    for _ in range(100):
        root.after.reset_mock()
        wait()
        if root.after.call_args.args[0] == 60000:
            break
        time.sleep(0.02)
    root.after.assert_called_once()
    texts = [c.kwargs.get("text") for lb in made["Label"] for c in lb.configure.call_args_list]
    assert any(t and "12-22 12:00 · PM2.5 65" in t for t in texts)


@pytest.mark.parametrize("argv,cloud", [([], True), (["--local"], False)])
def test_main_reads_cloud_unless_local(argv, cloud):
    with mock.patch.object(widget, "run") as run:
        assert widget.main(argv) == 0
    assert (run.call_args.kwargs["fetch"] is not None) == cloud


def fake_tk():
    fake = types.ModuleType("tkinter")
    root = mock.MagicMock()
    fake.Tk = mock.MagicMock(return_value=root)
    fake.Frame = mock.MagicMock()
    made = {"Label": [], "Canvas": []}

    def maker(kind):
        def make(*a, **k):
            w = mock.MagicMock()
            w.kwargs = k
            made[kind].append(w)
            return w
        return make
    fake.Label = maker("Label")
    fake.Canvas = maker("Canvas")
    return fake, root, made


def test_window_code_runs_with_fake_tkinter(cfg, db):
    """화면이 없는 곳에서 가짜 tkinter로 run()을 돌려, 창 만들기와 반복(새로 읽기·동물마다 다시 그리기)을 봅니다."""
    fake, root, made = fake_tk()
    cfg.db_path = str(db)
    with mock.patch.dict(sys.modules, {"tkinter": fake}), mock.patch.object(widget, "draw_animal") as draw:
        widget.run(cfg, refresh_ms=60000)
    root.attributes.assert_any_call("-topmost", True)
    root.overrideredirect.assert_called_once_with(True)
    delays = sorted(c.args[0] for c in root.after.call_args_list)
    # 1분 새로 읽기 + 동물마다 자기 상태의 간격 (곰 AIR_OK 250, 토끼 STALE 1000, 여우 없음 1000)
    assert delays == [250, 1000, 1000, 60000]
    assert len(made["Canvas"]) == 3
    assert all((c.kwargs["width"], c.kwargs["height"]) == (154, 168) for c in made["Canvas"])
    assert [(c.args[1], c.args[2], c.args[3]) for c in draw.call_args_list] == [
        ("곰", State.AIR_OK, 0), ("토끼", State.STALE, 0), ("여우", None, 0)]
    texts = [c.kwargs.get("text") for lb in made["Label"] for c in lb.configure.call_args_list]
    assert any(t and "🐻 곰 · 뛰어놂" in t for t in texts)
    assert any(t and "12-22 12:00 · PM2.5 19" in t for t in texts)
    assert any(t and "출처: 한국환경공단 에어코리아" in t for t in texts)
    root.geometry.assert_called_with("-24-72")
    root.mainloop.assert_called_once()


def test_tick_redraws_without_reading_db(cfg, db):
    """다시 그리기 반복은 DB를 읽지 않고 그 동물의 프레임만 넘깁니다."""
    fake, root, made = fake_tk()
    cfg.db_path = str(db)
    with mock.patch.dict(sys.modules, {"tkinter": fake}), mock.patch.object(widget, "draw_animal") as draw:
        widget.run(cfg, refresh_ms=60000)
        bear_next = next(c.args[1] for c in root.after.call_args_list if c.args[0] == 250)
        with mock.patch.object(widget, "widget_view") as view:
            bear_next()
            bear_next()
            view.assert_not_called()
    bear = [c.args[3] for c in draw.call_args_list if c.args[1] == "곰"]
    assert bear == [0, 1, 2]


def test_animator_frames_and_intervals_per_animal():
    a = widget.Animator(["종로구", "강남구", "영등포구"], ["곰", "토끼", "여우"])
    assert a.states == [None, None, None] and a.frames == [0, 0, 0]
    rows = [widget.WidgetRow("강남구", "", "", "", "", State.STALE),
            widget.WidgetRow("종로구", "", "", "", "", State.AIR_OK)]
    a.set_states(widget.WidgetView(rows=rows))
    assert a.states == [State.AIR_OK, State.STALE, None]  # 측정소 이름으로 맞춤
    calls = []
    assert a.step(0, "c1", draw=lambda *x: calls.append(x)) == 250
    assert a.step(0, "c1", draw=lambda *x: calls.append(x)) == 250
    assert a.step(1, "c2", draw=lambda *x: calls.append(x)) == 1000
    assert calls == [("c1", "곰", State.AIR_OK, 0), ("c1", "곰", State.AIR_OK, 1), ("c2", "토끼", State.STALE, 0)]
    a.set_states(widget.WidgetView(notice=widget.TRY_LATER))
    assert a.states == [State.AIR_OK, State.STALE, None] and a.frames == [2, 1, 0]
    a.set_states(widget.WidgetView(rows=[widget.WidgetRow("종로구", "", "", "", "", State.AIR_BAD)]))
    assert a.step(0, "c1", draw=lambda *x: calls.append(x)) == 160
    assert calls[-1] == ("c1", "곰", State.AIR_BAD, 2)  # 상태가 바뀌어도 프레임 번호는 이어짐


@pytest.mark.parametrize("state", [None, *State])
def test_draw_animal_draws_sprite_rects_and_texts(state):
    from src import sprites

    canvas = mock.MagicMock()
    widget.draw_animal(canvas, "곰", state, frame=1)
    canvas.delete.assert_called_once_with("all")
    f = sprites.frame("곰", state, 1)
    assert canvas.create_rectangle.call_count == len(f.rects)
    assert canvas.create_text.call_count == len(f.texts)
    first = f.rects[0]
    args = canvas.create_rectangle.call_args_list[0]
    assert args.args == (first.x * 7, first.y * 7, (first.x + 1) * 7, (first.y + 1) * 7)
    assert args.kwargs["fill"] == first.color
