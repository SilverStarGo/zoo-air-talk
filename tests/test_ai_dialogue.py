"""AI 대사: 성공하면 바뀌고, 안 되면 원래 대사가 남는지. 실제 AI 대신 가짜 http를 씁니다."""
import json
import random
from datetime import timedelta

import pytest

from src import ai_dialogue as ai
from src.main import Runner
from src.models import Message, State
from src.store import Store
from tests.test_main import T0, FakeFetch


class FakeHttp:
    def __init__(self, lines=None, status=200, exc=None):
        self.lines, self.status, self.exc, self.sent = lines, status, exc, []

    def post(self, url, **kw):
        self.sent.append(kw)
        if self.exc:
            raise self.exc
        body = {"choices": [{"message": {"content": json.dumps({"lines": self.lines})}}], "usage": {"total_tokens": 9}}
        return type("R", (), {"status_code": self.status, "json": lambda _self: body})()


LINES = ["음... 바람 쐬러 나가 볼까", "얘들아, 같이 나가서 놀자!", "오늘 안 나가면 손해라니까~"]


def cycle(cfg, http, store=None, key="k-secret"):
    store = store or Store(":memory:")
    runner = Runner(cfg, store, fetch=FakeFetch(), rng=random.Random(0),
                    rewrite=lambda s, m, now: ai.rewrite(s, cfg, m, now, key=key, http=http))
    return store, [m.text for m in runner.run_cycle(T0)]


def originals(cfg):
    return cycle(cfg, FakeHttp(exc=OSError()))[1]


def test_lines_are_replaced_in_db_and_result(cfg):
    http = FakeHttp(LINES)
    store, texts = cycle(cfg, http)
    assert texts == LINES
    assert [m.text for m in store.messages(T0 - timedelta(hours=1))] == LINES
    assert len(http.sent) == 1  # 세 마리가 한 번에
    assert "k-secret" not in json.dumps(http.sent[0]["json"])


@pytest.mark.parametrize("http", [
    FakeHttp(LINES, status=429), FakeHttp(LINES[:2]), FakeHttp(exc=OSError("k-secret")), FakeHttp([None] * 3)])
def test_failure_keeps_original_and_hides_key(cfg, http, caplog):
    store, texts = cycle(cfg, http)
    assert texts == originals(cfg)
    assert [m.text for m in store.messages(T0 - timedelta(hours=1))] == texts
    assert "k-secret" not in caplog.text


def test_bad_line_only_keeps_its_original(cfg):
    _, texts = cycle(cfg, FakeHttp([LINES[0], "초미세먼지 99야!", LINES[2]]))
    assert texts == [LINES[0], originals(cfg)[1], LINES[2]]


def test_no_key_means_no_call(cfg, monkeypatch):
    monkeypatch.delenv(ai.KEY_ENV, raising=False)
    http = FakeHttp(LINES)
    store, texts = cycle(cfg, http, key=None)
    assert http.sent == [] and texts == originals(cfg) and store.get_meta(ai.COUNT_KEY) is None


def test_daily_limit_and_reset():
    store = Store(":memory:")
    assert all(ai._take_turn(store, T0) for _ in range(ai.DAILY_LIMIT))
    assert not ai._take_turn(store, T0)
    assert ai._take_turn(store, T0 + timedelta(days=1))
    assert store.get_meta(ai.COUNT_KEY) == "2026-12-23 1"


@pytest.mark.parametrize("state,kind,original,text,ok", [
    (State.AIR_OK, "normal", "오늘 산책 각이다", "바람 쐬러 가자", True),
    (State.AIR_OK, "normal", "오늘 산책 각이다", "공기가 나쁘네", False),
    (State.AIR_BAD, "normal", "콜록", "콜록, 오늘은 창문 닫자", True),
    (State.AIR_BAD, "normal", "콜록", "공기가 안 좋아", True),
    (State.AIR_BAD, "normal", "콜록", "공기 좋은데?", False),
    (State.MISSING, "normal", "내 밥 어디 갔어?", "내 밥그릇이 텅 비었어", True),
    (State.MISSING, "normal", "내 밥 어디 갔어?", "공기가 안 좋아", False),
    (State.AIR_OK, "change", "아까보다 탁해졌네", "아까보다 뿌예졌어", True),
    (State.AIR_OK, "change", "아까보다 탁해졌네", "아까보다 맑아졌어", False),
    (State.AIR_OK, "change", "아까보다 맑아졌네", "아까보다 탁해졌어", False),
    (State.AIR_OK, "normal", "오늘 산책 각이다", "PM 십", False),
    (State.AIR_OK, "normal", "오늘 산책 각이다", "가" * 41, False),
    (State.AIR_OK, "normal", "오늘 산책 각이다", "...", False),
])
def test_acceptable(state, kind, original, text, ok):
    assert ai.acceptable(text, Message("종로구", T0, state, original, kind)) is ok


def test_every_original_change_line_passes_its_own_check():
    from src.dialogue import Dialogue
    for by_animal in Dialogue().data["change"].values():
        for lines in by_animal.values():
            for t in lines:
                assert ai.acceptable(t, Message("종로구", T0, State.AIR_OK, t, "change")), t
