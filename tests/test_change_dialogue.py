import random
from datetime import datetime, timedelta

import pytest

from src.dialogue import Dialogue
from src.models import KST, Record, State

T = datetime(2026, 12, 22, 12, 0, tzinfo=KST)


@pytest.fixture
def d():
    return Dialogue()


def recs(old, new, hours=3):
    return [
        Record("종로구", T - timedelta(hours=hours), 30, old, 2),
        Record("종로구", T - timedelta(hours=1), 30, (old + new) / 2, 2),
        Record("종로구", T, 30, new, 2),
    ]


def call(d, cfg, records, state=State.AIR_OK, last=None, now=T):
    return d.change_line("곰", records, state, now, cfg, last or {}, rng=random.Random(0))


def test_up(d, cfg):
    r = call(d, cfg, recs(10, 20))
    assert r[0] == "up" and r[1] in d.data["change"]["up"]["곰"]


def test_down(d, cfg):
    r = call(d, cfg, recs(20, 10))
    assert r[0] == "down" and r[1] in d.data["change"]["down"]["곰"]


def test_below_threshold(d, cfg):
    assert call(d, cfg, recs(10, 14.9)) is None
    assert call(d, cfg, recs(14.9, 10)) is None


def test_exact_threshold(d, cfg):
    assert call(d, cfg, recs(10, 15))[0] == "up"
    assert call(d, cfg, recs(15, 10))[0] == "down"


def test_cooldown_blocks_same_direction(d, cfg):
    assert call(d, cfg, recs(10, 20), last={"up": T - timedelta(hours=2)}) is None


def test_cooldown_elapsed(d, cfg):
    assert call(d, cfg, recs(10, 20), last={"up": T - timedelta(hours=3)})[0] == "up"


def test_cooldown_other_direction_ok(d, cfg):
    assert call(d, cfg, recs(10, 20), last={"down": T - timedelta(minutes=10)})[0] == "up"


def test_last_post_none(d, cfg):
    assert call(d, cfg, recs(10, 20), last={"up": None})[0] == "up"


def test_stale_missing_none(d, cfg):
    assert call(d, cfg, recs(10, 20), state=State.STALE) is None
    assert call(d, cfg, recs(10, 20), state=State.MISSING) is None


def test_no_record_three_hours_ago(d, cfg):
    r = recs(10, 20)[1:]
    assert call(d, cfg, r) is None


def test_before_pm25_none(d, cfg):
    r = recs(10, 20)
    r[0].pm25 = None
    assert call(d, cfg, r) is None


def test_latest_without_pm25_uses_previous(d, cfg):
    r = recs(10, 20)
    r.append(Record("종로구", T + timedelta(hours=1), 30, None, 2))
    assert call(d, cfg, r)[0] == "up"


def test_empty_and_no_pm25(d, cfg):
    assert call(d, cfg, []) is None
    assert call(d, cfg, [Record("종로구", T, 1, None, 2)]) is None


def test_last_posts_not_modified(d, cfg):
    lp = {}
    call(d, cfg, recs(10, 20), last=lp)
    assert lp == {}


def test_uses_cfg_threshold(d, cfg):
    cfg.thresholds.change_pm25 = 20
    assert call(d, cfg, recs(10, 20)) is None
