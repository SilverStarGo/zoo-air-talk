import random

import pytest

from src.dialogue import Dialogue
from src.models import State


@pytest.fixture
def d():
    return Dialogue()


def test_pick_each_state(d):
    rng = random.Random(1)
    for animal in ("곰", "토끼", "여우"):
        for st in (State.AIR_OK, State.AIR_BAD, State.MISSING, State.LATENCY):
            assert d.pick(animal, st, rng) in d.data["lines"][animal][st.name]


def test_pick_stale_is_none(d):
    assert d.pick("곰", State.STALE, random.Random(1)) is None


def test_pick_unknown_animal(d):
    with pytest.raises(ValueError):
        d.pick("사자", State.AIR_OK, random.Random(1))


def test_pick_empty_list(d):
    d.data["lines"]["곰"]["AIR_OK"] = []
    with pytest.raises(ValueError):
        d.pick("곰", State.AIR_OK, random.Random(1))


def test_pick_missing_state(d):
    del d.data["lines"]["곰"]["AIR_BAD"]
    with pytest.raises(ValueError):
        d.pick("곰", State.AIR_BAD, random.Random(1))


def test_status_line(d):
    assert d.status_line(State.STALE) == "쿨쿨... 깨우지 마세요"
    assert d.status_line(State.AIR_OK) == "맑음 충전 중"


def test_looking_for_fills(d):
    s = d.looking_for("여우", "곰", 5, random.Random(1))
    assert s == "곰 또 자? 5시간째 답이 없네"
    assert d.looking_for("곰", "토끼", 2, random.Random(1)) == "토끼 자? 괜찮아?"


def test_system(d):
    assert "모든 측정소" in d.system("all_asleep")
    assert d.system("stale_notice", station="종로구", hours=4) == "종로구 측정소의 새 데이터가 4시간째 없습니다"


def test_system_unknown_key(d):
    with pytest.raises(ValueError):
        d.system("nope")


def test_relative_path_from_other_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert Dialogue("dialogue.yaml").status_line(State.MISSING) == "밥 기다리는 중"
