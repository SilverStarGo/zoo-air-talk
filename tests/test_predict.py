"""3시간 뒤 예상: 서울 평균 내기, 한 시간에 한 번 호출, 계산식, 재료가 없을 때. 실제 API는 부르지 않습니다."""
from datetime import datetime, timedelta

import pytest
import requests

from src.models import KST, Record
from src.predict import MIN_CITY, city_mean, district_records, fetch_city, predict, update_city
from src.web_api import three_hours_later

T = datetime(2026, 12, 24, 16, 0, tzinfo=KST)
HOUR = timedelta(hours=1)


def items(n, value="10", when="2026-12-24 16:00"):
    return [{"dataTime": when, "pm25Value": value}] * n


def test_city_mean():
    assert city_mean(items(20) + items(20, "30") + items(3, "-") + [{"dataTime": None, "pm25Value": "99"}]) == (T, 20.0)
    assert city_mean(items(MIN_CITY - 1)) is None and city_mean([]) is None
    assert city_mean(items(30, "50", "2026-12-24 15:00") + items(30)) == (T, 10.0)  # 최근 시각만
    assert city_mean(items(30, when="2026-12-24 24:00"))[0] == datetime(2026, 12, 25, tzinfo=KST)


@pytest.mark.parametrize("failures, status, calls, ok", [
    (0, 200, 1, True), (2, 200, 3, True), (3, 200, 3, False), (0, 500, 1, False)])  # HTTP 오류는 다시 부르지 않음
def test_fetch_city_retries_only_connection_failures(cfg, monkeypatch, failures, status, calls, ok):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", "TestSecretKey123")
    cfg.api["retry_wait_sec"] = 3
    made, waits = [], []

    class Http:
        status_code = status

        def get(self, url, params, timeout):
            made.append(url)
            if len(made) <= failures:
                raise requests.exceptions.ConnectTimeout("serviceKey=TestSecretKey123")
            return self

        def json(self):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": items(1)}}}

    if ok:
        assert fetch_city(cfg, Http(), waits.append) == items(1)
    else:
        with pytest.raises(RuntimeError) as err:
            fetch_city(cfg, Http(), waits.append)
        assert "TestSecretKey123" not in str(err.value)
    assert len(made) == calls and waits == [3] * (calls - 1)


def test_update_city_once_an_hour(cfg, any_store):
    calls = []

    def fetch(_):
        calls.append(1)
        return items(30, "20") + [{"stationName": "송파구", "dataTime": "2026-12-24 16:00", "pm25Value": "20", "khaiGrade": "2"}]

    for minute in (7, 22, 37, 52):
        update_city(cfg, any_store, T + timedelta(minutes=minute), fetch)
    assert len(calls) == 1 and any_store.city(T) == {T: 20.0}
    assert any_store.districts() == [Record("송파구", T, None, 20.0, 2)]
    update_city(cfg, any_store, T + HOUR, fetch)  # 새 시각이면 다시
    assert len(calls) == 2


def test_update_city_again_until_late_district_arrives(cfg, any_store):
    whens = ["15:00", "16:00", "16:00"]  # 강남구가 16시 값을 늦게 올림
    calls = []

    def fetch(_):
        when = whens[len(calls)]
        calls.append(when)
        return items(30) + [{"stationName": "강남구", "dataTime": f"2026-12-24 {when}", "pm25Value": "4", "khaiGrade": "1"}]

    for minute in (7, 22, 37):
        update_city(cfg, any_store, T + timedelta(minutes=minute), fetch)
    assert calls == ["15:00", "16:00"] and any_store.districts()[0].data_time == T


def test_district_records_keep_only_gu_and_overwrite(any_store):
    def it(name, value, when="2026-12-24 16:00", grade="3"):
        return {"stationName": name, "dataTime": when, "pm25Value": value, "khaiGrade": grade}

    any_store.upsert_districts(district_records([it("송파구", "55"), it("한강대로", "70"), it("성북구", "-", grade=None), it("중구", "1", None)]))
    assert any_store.districts() == [Record("성북구", T, None, None, None), Record("송파구", T, None, 55.0, 3)]
    any_store.upsert_districts(district_records([it("송파구", "40", "2026-12-24 17:00", "2")]))
    assert any_store.districts()[1] == Record("송파구", T + HOUR, None, 40.0, 2)


def test_update_city_failure_is_quiet(cfg, any_store, caplog):
    def fail(_):
        raise RuntimeError("ConnectTimeout")

    update_city(cfg, any_store, T, fail)
    update_city(cfg, any_store, T, lambda _: items(3))  # 값이 있는 측정소가 적음
    assert any_store.last_city_at() is None and "서울 전체 호출 실패" in caplog.text


def own(now=9.0, d1=1.0, d3=3.0):
    """now, 1시간 전 now-d1, 3시간 전 now-d3, 나머지는 now인 24시간."""
    v = {T - h * HOUR: now for h in range(24)}
    v[T - HOUR], v[T - 3 * HOUR] = now - d1, now - d3
    return v


def test_formula():
    mean24 = -4 / 24
    expected = 9 + 1.376 - 0.055 * 9 - 0.160 * 1 - 0.119 * 3 + 0.058 * mean24 + 0.463 * 4 + 1.157 * 3
    assert predict(T, own(), {T: 13.0, T - HOUR: 10.0}) == round(expected) == 15
    assert predict(T, own(1.0, 0, 0), {T: 1.0, T - HOUR: 40.0}) == 0  # 음수가 되지 않음


@pytest.mark.parametrize("missing", [0, 1, 3])
def test_no_guess_without_ingredients(missing):
    city = {T: 13.0, T - HOUR: 10.0}
    assert predict(T, {**own(), T - missing * HOUR: None}, city) is None
    assert predict(T, own(), {T: 13.0}) is None and predict(T, own(), {T - HOUR: 10.0}) is None
    assert predict(T, {k: v for k, v in own().items() if k > T - 10 * HOUR}, city) is None  # 하루 기록이 모자람


def test_screen_values(cfg, any_store):
    assert three_hours_later(cfg, any_store, T) is None  # 서울 전체 기록이 아직 없음
    any_store.upsert_records([Record("종로구", t, 1.0, v, 1) for t, v in own().items()])
    any_store.upsert_city(T, 13.0)
    any_store.upsert_city(T - HOUR, 10.0)
    got = three_hours_later(cfg, any_store, T + timedelta(minutes=50))
    assert got["target_time"] == "2026-12-24T19:00:00+09:00"
    assert [(i["station"], i["pm25"]) for i in got["items"]] == [("종로구", 15), ("강남구", None), ("영등포구", None)]
    old = three_hours_later(cfg, any_store, T + 2 * HOUR)  # 오래된 재료로는 예상하지 않음
    assert old["target_time"] is None and all(i["pm25"] is None for i in old["items"])


def test_page_survives_when_city_is_unreadable(cfg, any_store, capsys):
    any_store.conn.execute("DROP TABLE city")
    any_store.conn.commit()
    assert three_hours_later(cfg, any_store, T) is None and "예상을 만들지 못함" in capsys.readouterr().err
    assert any_store.latest_record("종로구") is None
