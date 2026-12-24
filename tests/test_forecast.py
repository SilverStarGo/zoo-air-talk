"""공식 예보: 응답 읽기, 발표 시각에 맞춘 호출, 저장, 화면 값. 실제 API는 부르지 않습니다."""
from datetime import datetime, timedelta

import pytest
import requests

from src.dialogue import Dialogue
from src.forecast import fetch_forecasts, latest_announcement, parse_forecasts, update_forecast
from src.main import Runner
from src.models import KST, CallResult, Forecast
from src.store import Store
from src.web_api import tomorrow_forecast

KEY = "FakeKey+abcdefghij/1234567890=="


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=KST)


def item(code="PM25", when="2026-12-24 11시 발표", day="2026-12-25", grade="서울 : 보통,제주 : 좋음,경기북부 : 나쁨"):
    return {"informCode": code, "dataTime": when, "informData": day, "informGrade": grade, "informOverall": "○ 원문"}


class Http:
    def __init__(self, items=None, status=200, code="00", exc=None):
        self.items, self.status_code, self.code, self.exc, self.params = items, status, code, exc, None

    def get(self, url, params, timeout):
        self.params = params
        if self.exc:
            raise self.exc
        return self

    def json(self):
        return {"response": {"header": {"resultCode": self.code}, "body": {"items": self.items}}}


def test_parse_keeps_only_pm25_seoul():
    items = [item("PM10", grade="서울 : 나쁨"), item(), item(grade="제주 : 좋음"), item(when="?"), item(grade=None)]
    assert parse_forecasts(items) == [Forecast(at(24, 11), "2026-12-25", "보통", "○ 원문")]


@pytest.mark.parametrize("now,expected", [
    (at(24, 4, 59), at(23, 23)), (at(24, 5), at(24, 5)), (at(24, 16, 52), at(24, 11)), (at(24, 23, 7), at(24, 23)),
])
def test_latest_announcement(now, expected):
    assert latest_announcement(now) == expected


def test_calls_only_when_a_new_announcement_is_due(cfg, any_store):
    days = []

    def fetch(_, day):
        days.append(day)
        return [Forecast(at(24, 11), "2026-12-25", "보통", "가")]

    update_forecast(cfg, any_store, at(24, 11, 7), fetch)
    update_forecast(cfg, any_store, at(24, 16, 52), fetch)  # 이미 받음
    assert days == ["2026-12-24"]
    update_forecast(cfg, any_store, at(24, 17, 7), fetch)  # 새 발표가 아직 안 올라옴 → 다음 바퀴에 다시
    update_forecast(cfg, any_store, at(24, 17, 22), lambda *_: [Forecast(at(24, 17), "2026-12-25", "나쁨", "나")])
    assert days == ["2026-12-24"] * 2
    assert any_store.forecast("2026-12-25").grade == "나쁨" and any_store.last_forecast_at() == at(24, 17)


@pytest.mark.parametrize("http", [
    Http(status=403), Http(code="30"), Http(exc=requests.exceptions.ConnectTimeout(f"url?serviceKey={KEY}")),
])
def test_failure_is_quiet_and_has_no_key(cfg, monkeypatch, caplog, http):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", KEY)
    store = Store(":memory:")
    update_forecast(cfg, store, at(24, 11, 7), lambda c, d: fetch_forecasts(c, d, http))
    assert store.last_forecast_at() is None
    assert "예보 호출 실패" in caplog.text and KEY not in caplog.text


def test_fetch_asks_for_the_day(cfg, monkeypatch):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", KEY)
    http = Http([item()])
    assert fetch_forecasts(cfg, "2026-12-24", http)[0].grade == "보통" and http.params["searchDate"] == "2026-12-24"


def test_forecast_error_does_not_break_the_cycle(cfg):
    def boom(store, now):
        raise ValueError("x")

    store = Store(":memory:")
    Runner(cfg, store, Dialogue(), fetch=lambda c, s, now=None: CallResult(s, now, 200, 1.0, None, []), forecast=boom).run_cycle(at(24, 12))
    assert len(store.calls("종로구", at(24, 11))) == 1


def test_tomorrow_forecast(any_store):
    assert tomorrow_forecast(any_store, at(24, 15)) is None
    any_store.upsert_forecasts([Forecast(at(24, 5), "2026-12-25", "나쁨", "가"), Forecast(at(24, 11), "2026-12-25", "보통", "나"),
                                Forecast(at(24, 11), "2026-12-26", "예보없음", "")])
    assert tomorrow_forecast(any_store, at(24, 15)) == {
        "date": "2026-12-25", "grade": "보통", "overall": "나", "announced_at": "2026-12-24T11:00:00+09:00"}
    assert tomorrow_forecast(any_store, at(24, 15) + timedelta(days=1)) is None  # 등급이 아닌 값은 보이지 않음


def test_page_survives_when_forecasts_is_unreadable(any_store, capsys):
    any_store.conn.execute("DROP TABLE forecasts")
    any_store.conn.commit()
    assert tomorrow_forecast(any_store, at(24, 15)) is None and "예보를 읽지 못함" in capsys.readouterr().err
    assert any_store.latest_record("종로구") is None  # 연결은 계속 쓸 수 있음
