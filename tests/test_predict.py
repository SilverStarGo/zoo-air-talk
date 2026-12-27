"""3시간 뒤 예상: 서울 평균 내기, 한 시간에 한 번 호출, 계산식, 재료가 없을 때. 실제 API는 부르지 않습니다."""
from datetime import datetime, timedelta

import pytest
import requests

from src.models import KST, CallResult, Record
from src.predict import MIN_CITY, WEAK, city_mean, district_records, fetch_city, keep_history, predict, update_city
from src.web_api import three_hours_later

T = datetime(2026, 12, 24, 16, 0, tzinfo=KST)
HOUR = timedelta(hours=1)


def items(n, value="10", when="2026-12-24 16:00"):
    return [{"dataTime": when, "pm25Value": value}] * n


def no_day(cfg, station):
    """지난 하루 기록을 받지 못한 상황"""
    return CallResult(station, T, None, None, "연결 오류", [])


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
        update_city(cfg, any_store, T + timedelta(minutes=minute), fetch, no_day)
    assert len(calls) == 1 and any_store.city(T) == {T: 20.0}
    assert any_store.districts() == [Record("송파구", T, None, 20.0, 2)]
    update_city(cfg, any_store, T + HOUR, fetch, no_day)  # 새 시각이면 다시
    assert len(calls) == 2


def test_update_city_again_until_late_district_arrives(cfg, any_store):
    whens = ["15:00", "16:00", "16:00"]  # 강남구가 16시 값을 늦게 올림
    calls = []

    def fetch(_):
        when = whens[len(calls)]
        calls.append(when)
        return items(30) + [{"stationName": "강남구", "dataTime": f"2026-12-24 {when}", "pm25Value": "4", "khaiGrade": "1"}]

    for minute in (7, 22, 37):
        update_city(cfg, any_store, T + timedelta(minutes=minute), fetch, no_day)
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
    expected = 9 + 1.336 - 0.068 * 9 - 0.107 * 1 - 0.103 * 3 + 0.068 * mean24 + 0.370 * 4 + 1.022 * 3
    assert predict(T, own(), {T: 13.0, T - HOUR: 10.0}) == (round(expected), False) == (14, False)
    assert predict(T, own(1.0, 0, 0), {T: 1.0, T - HOUR: 40.0})[0] == 0  # 음수가 되지 않음


def test_gaps_are_filled():
    city = {T - h * HOUR: 13.0 - h for h in range(7)}
    line = {T - h * HOUR: 40.0 - 2 * h for h in range(24)}  # 한 시간에 2씩 오름
    for hole in ((1,), (3,), (1, 2), (3, 4)):  # 중간이 비면 앞뒤 값의 사이 → 곧은 선이라 거의 같은 값
        assert abs(predict(T, {**line, **{T - h * HOUR: None for h in hole}}, city)[0] - predict(T, line, city)[0]) <= 1
    for gap in (1, 3, 6):  # 최근 값이 비면 마지막 값 + 서울 평균의 변화(한 시간에 1씩 오름)
        now, d3 = 20 + gap, min(gap, 3)
        expected = now + 1.336 - 0.068 * now - 0.107 * 1 - 0.103 * d3 + 0.068 * (20 - now) + 0.370 * (13 - now) + 1.022 * 1
        assert predict(T, {t: 20.0 for t in line if t <= T - gap * HOUR}, city) == (round(expected), False)


def test_city_average_when_station_is_silent():
    city = {T: 13.0, T - HOUR: 10.0}
    assert predict(T, {}, city) == (round(13 + 1.022 * 3), True) == (16, True)
    assert predict(T, {k: v for k, v in own().items() if k > T - 10 * HOUR}, city) == (16, True)  # 하루 기록이 모자람
    assert predict(T, {k: v for k, v in own().items() if k < T - 6 * HOUR}, city) == (16, True)  # 최근 값이 너무 오래 빔
    assert predict(T, own(), {T: 13.0}) == (13, True)  # 한 시간 전 서울 평균도 없음


def test_screen_values(cfg, any_store):
    assert three_hours_later(cfg, any_store, T) is None  # 서울 전체 기록이 아직 없음
    any_store.upsert_records([Record("종로구", t, 1.0, v, 1) for t, v in own().items()])
    any_store.upsert_city(T, 13.0)
    any_store.upsert_city(T - HOUR, 10.0)
    got = three_hours_later(cfg, any_store, T + timedelta(minutes=50))
    assert got["target_time"] == "2026-12-24T19:00:00+09:00"
    assert [(i["station"], i["pm25"]) for i in got["items"]] == [("종로구", 14), ("강남구", 16), ("영등포구", 16)]
    assert [i.get("note") for i in got["items"]] == [None, "서울 평균으로", "서울 평균으로"]
    old = three_hours_later(cfg, any_store, T + 2 * HOUR)  # 오래된 재료로는 예상하지 않음
    assert old["target_time"] is None and all(i["pm25"] is None for i in old["items"])


def test_base_station_uses_newer_city_wide_value(cfg, any_store):
    """매시 첫 수집: 측정소별 조회는 아직 15시인데 서울 전체에는 16시 값이 있음"""
    any_store.upsert_records([Record("종로구", t, 1.0, v, 1) for t, v in own().items() if t < T])
    any_store.upsert_districts([Record("종로구", T, 1.0, 9.0, 1)])
    any_store.upsert_city(T, 13.0)
    any_store.upsert_city(T - HOUR, 10.0)
    assert three_hours_later(cfg, any_store, T)["items"][0] == {"station": "종로구", "animal": "곰", "pm25": 14}
    assert any_store.latest_record("종로구").data_time == T - HOUR  # 읽기만 함


def test_other_districts_get_a_day_once_then_grow(cfg, any_store):
    asked = []

    def day(_, station):
        asked.append(station)
        raw = [{"dataTime": f"2026-12-24 {h:02}:00", "pm10Value": "1", "pm25Value": "9", "khaiGrade": "1"} for h in range(17)]
        return CallResult(station, T, 200, 90.0, None, raw)

    now = [Record(n, T, 1.0, 9.0, 1) for n in ("강남구", "마포구", "송파구")]
    keep_history(cfg, any_store, now, T, no_day)  # 하루 치를 못 받으면 값도 넣지 않고 다음에 다시
    assert any_store.records("송파구", T - 24 * HOUR) == []
    keep_history(cfg, any_store, now, T, day)
    assert asked == ["마포구", "송파구"] and len(any_store.records("송파구", T - 24 * HOUR)) == 17  # 기본 3곳은 따로 받음
    keep_history(cfg, any_store, [Record("송파구", T + HOUR, 1.0, 12.0, 1)], T + HOUR, day)
    assert len(asked) == 2 and any_store.latest_record("송파구").pm25 == 12.0


def test_failed_day_is_asked_only_once_per_round(cfg, any_store):
    asked = []

    def fail(cfg, station):
        asked.append(station)
        return no_day(cfg, station)

    any_store.upsert_records([Record("은평구", T - HOUR, 1.0, 9.0, 1)])
    keep_history(cfg, any_store, [Record(n, T, 1.0, 9.0, 1) for n in ("마포구", "송파구", "은평구")], T, fail)
    assert asked == ["마포구"] and any_store.latest_record("은평구").data_time == T  # 기록이 있는 구는 그대로 쌓임


def test_screen_values_for_other_districts(cfg, any_store):
    for name in ("송파구", *WEAK):
        any_store.upsert_records([Record(name, t, 1.0, v, 1) for t, v in own().items()])
    any_store.upsert_city(T, 13.0)
    any_store.upsert_city(T - HOUR, 10.0)
    got = three_hours_later(cfg, any_store, T, [("송파구", "호랑이"), *((n, "고양이") for n in WEAK)])["items"]
    assert got[3] == {"station": "송파구", "animal": "호랑이", "pm25": 14}
    assert [(i["pm25"], i["note"]) for i in got[4:]] == [(14, "정확도 낮음")] * len(WEAK)


def test_page_survives_when_city_is_unreadable(cfg, any_store, capsys):
    any_store.conn.execute("DROP TABLE city")
    any_store.conn.commit()
    assert three_hours_later(cfg, any_store, T) is None and "예상을 만들지 못함" in capsys.readouterr().err
    assert any_store.latest_record("종로구") is None
