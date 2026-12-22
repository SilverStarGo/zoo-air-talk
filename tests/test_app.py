from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.app import FACE, FOOTER, STATE_LABEL, animal_cards, chat_rows, state_at
from src.dialogue import Dialogue
from src.models import KST, Message, Record, State, StateSpan
from src.store import Store

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "src" / "app.py")
T = datetime(2026, 12, 22, 12, 0, tzinfo=KST)


# ---- state_at ----
def test_state_at_boundaries():
    spans = [
        StateSpan("종로구", State.AIR_OK, T - timedelta(hours=2), T),
        StateSpan("종로구", State.STALE, T, None),
    ]
    assert state_at(spans, "종로구", T - timedelta(hours=2)) == State.AIR_OK
    assert state_at(spans, "종로구", T - timedelta(seconds=1)) == State.AIR_OK
    assert state_at(spans, "종로구", T) == State.STALE
    assert state_at(spans, "종로구", T + timedelta(days=30)) == State.STALE
    assert state_at(spans, "종로구", T - timedelta(hours=3)) is None
    assert state_at(spans, "강남구", T) is None


# ---- animal_cards ----
@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    yield s
    s.close()


def test_animal_cards(cfg, store):
    store.upsert_records([Record("종로구", T, 40.0, 20.0, 2)])
    store.set_state("종로구", State.AIR_BAD, T - timedelta(hours=1))
    store.set_state("강남구", State.STALE, T - timedelta(hours=1))
    cards = animal_cards(cfg, store, Dialogue(), T)
    assert [c["station"] for c in cards] == ["종로구", "강남구", "영등포구"]
    a = cards[0]
    assert a["animal"] == "곰" and a["emoji"] == "🐻"
    assert a["state"] == State.AIR_BAD and a["face"] == FACE[State.AIR_BAD] == "😷"
    assert a["state_label"] == STATE_LABEL[State.AIR_BAD] == "공기 나쁨"
    assert a["status_line"] == "마스크 필수"
    assert (a["pm10"], a["pm25"], a["khai_grade"], a["data_time"]) == (40.0, 20.0, 2, T)
    b = cards[1]
    assert b["state"] == State.STALE and b["face"] == "💤" and b["pm25"] is None and b["data_time"] is None


def test_animal_cards_no_state(cfg, store):
    c = animal_cards(cfg, store, Dialogue(), T)[2]
    assert c["state"] is None and c["face"] == "❔"
    assert c["status_line"] == "아직 소식이 없어요"
    assert c["pm10"] is None and c["data_time"] is None


# ---- chat_rows ----
def test_chat_rows(cfg):
    ms = [
        Message("종로구", T, State.AIR_OK, "안녕", "normal", 1),
        Message(None, T + timedelta(minutes=5), None, "공지", "system", 2),
    ]
    spans = [StateSpan("강남구", State.STALE, T - timedelta(hours=1), None)]
    rows = chat_rows(cfg, ms, spans, T + timedelta(hours=1))
    assert rows[0] == {"id": 1, "time": "12:00", "who": "🐻 곰", "text": "안녕", "kind": "normal", "unread": 1}
    assert rows[1]["who"] == "📢 알림" and rows[1]["time"] == "12:05" and rows[1]["unread"] == 1


def test_chat_rows_time_is_kst(cfg):
    from datetime import timezone

    m = Message("종로구", datetime(2026, 12, 22, 3, 7, tzinfo=timezone.utc), State.AIR_OK, "x", "normal", 1)
    assert chat_rows(cfg, [m], [], T)[0]["time"] == "12:07"


# ---- AppTest ----
def _write_config(tmp_path):
    # 글자 바꾸기 대신 YAML로 다시 써서, Windows 경로의 \\도 올바르게 저장되게 합니다.
    import yaml

    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["db_path"] = str(tmp_path / "zoo.db")
    data["demo_db_path"] = str(tmp_path / "demo.db")
    p = tmp_path / "config.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def _seed(db):
    now = datetime.now(KST).replace(minute=0, second=0, microsecond=0)
    s = Store(db)
    s.upsert_records([Record("종로구", now, 40.0, 20.0, 2)])
    s.set_state("종로구", State.AIR_OK, now - timedelta(hours=1))
    s.set_state("강남구", State.STALE, now - timedelta(hours=1))
    s.add_message(Message("종로구", now, State.AIR_OK, "오늘 산책 각이다", "normal"))
    s.add_message(Message(None, now, None, "지금은 알림", "system"))
    s.add_message(Message("여우", now, State.AIR_OK, "상", "award"))
    s.close()


def test_app_renders(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    cfgp = _write_config(tmp_path)
    _seed(tmp_path / "zoo.db")
    monkeypatch.setenv("ZOO_CONFIG", str(cfgp))
    import requests

    def no_network(*a, **k):
        raise AssertionError("화면이 API를 불렀습니다")
    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests.Session, "request", no_network)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("측정소 단톡방" in t.value for t in at.title)
    texts = " ".join(c.value for c in at.caption)
    assert FOOTER in texts
    assert "PM10 40 · PM2.5 20 ㎍/㎥ · 등급 2" in texts
    assert "측정 시각 " in texts


def test_app_demo_data_warning(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    cfgp = _write_config(tmp_path)
    monkeypatch.setenv("ZOO_CONFIG", str(cfgp))
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.radio[0].set_value("발표용 데이터").run()
    assert not at.exception
    assert any("발표용 데이터입니다" in w.value for w in at.warning)
