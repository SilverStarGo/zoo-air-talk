from datetime import datetime

import pytest
import requests

from src.collector import fetch_station, main, mask_secret, parse_data_time, parse_items
from src.config import SERVICE_KEY_ENV
from src.models import KST, CallResult

SECRET = "SECRET+KEY/abc=="
NOW = datetime(2026, 12, 22, 0, 10, tzinfo=KST)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None, json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error
        self.text = text if text is not None else ("" if payload is None else str(payload))

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload


class FakeHttp:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        if self.exc:
            raise self.exc
        return self.response


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv(SERVICE_KEY_ENV, SECRET)


def test_success_and_query(cfg, load_sample):
    http = FakeHttp(FakeResponse(payload=load_sample("api_normal_종로구.json")))
    call = fetch_station(cfg, "종로구", http=http, now=NOW)
    assert call.ok and call.status_code == 200 and call.error is None
    assert len(call.items) == 24 and call.elapsed_ms >= 0 and call.called_at == NOW
    url, params, timeout = http.calls[0]
    assert url == cfg.api["base_url"] and timeout == cfg.api["timeout_sec"]
    assert params == {
        "serviceKey": SECRET, "returnType": "json", "numOfRows": 100, "pageNo": 1,
        "stationName": "종로구", "dataTerm": "DAILY", "ver": "1.3",
    }


def test_empty_is_success(cfg, load_sample):
    call = fetch_station(cfg, "영등포구", http=FakeHttp(FakeResponse(payload=load_sample("api_empty_영등포구.json"))))
    assert call.ok and call.items == []


def test_items_null_is_empty(cfg, load_sample):
    data = load_sample("api_empty_영등포구.json")
    data["response"]["body"]["items"] = None
    assert fetch_station(cfg, "영등포구", http=FakeHttp(FakeResponse(payload=data))).items == []


def test_result_code_error(cfg, load_sample):
    call = fetch_station(cfg, "종로구", http=FakeHttp(FakeResponse(payload=load_sample("api_error.json"))))
    assert not call.ok and call.status_code == 200
    assert "30" in call.error and "SERVICE_KEY_IS_NOT_REGISTERED_ERROR" in call.error


def test_http_error(cfg):
    call = fetch_station(cfg, "종로구", http=FakeHttp(FakeResponse(status_code=500, payload={})))
    assert not call.ok and call.status_code == 500 and "500" in call.error and call.elapsed_ms is not None


def test_not_json(cfg):
    xml = "<OpenAPI_ServiceResponse>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</OpenAPI_ServiceResponse>"
    call = fetch_station(cfg, "종로구", http=FakeHttp(FakeResponse(text=xml, json_error=True)))
    assert not call.ok and call.status_code == 200 and "JSON" in call.error


def test_timeout_and_connection_error(cfg):
    call = fetch_station(cfg, "종로구", http=FakeHttp(exc=requests.exceptions.Timeout("slow")))
    assert call.status_code is None and "타임아웃" in call.error
    call = fetch_station(cfg, "종로구", http=FakeHttp(exc=requests.exceptions.ConnectionError("down")))
    assert call.status_code is None and "연결 오류" in call.error and call.elapsed_ms is not None


def test_missing_env_key(cfg, monkeypatch):
    monkeypatch.delenv(SERVICE_KEY_ENV)
    http = FakeHttp(FakeResponse(payload={}))
    call = fetch_station(cfg, "종로구", http=http)
    assert call.status_code is None and SERVICE_KEY_ENV in call.error and http.calls == []


def test_key_never_in_error(cfg):
    url = f"https://apis.data.go.kr/x?serviceKey={SECRET}&returnType=json"
    exc = requests.exceptions.ConnectionError(f"HTTPSConnectionPool: Max retries exceeded with url: {url}")
    call = fetch_station(cfg, "종로구", http=FakeHttp(exc=exc))
    assert SECRET not in call.error and "serviceKey=***" in call.error


def test_key_not_in_non_json_snippet(cfg):
    resp = FakeResponse(text=f"bad request serviceKey={SECRET} oops", json_error=True)
    call = fetch_station(cfg, "종로구", http=FakeHttp(resp))
    assert SECRET not in call.error


def test_mask_secret():
    assert mask_secret("a?serviceKey=abc%2Bdef&b=1") == "a?serviceKey=***&b=1"
    assert mask_secret("key is TOPSECRET here", "TOPSECRET") == "key is *** here"


def test_parse_data_time():
    assert parse_data_time("2026-12-21 13:00") == datetime(2026, 12, 21, 13, 0, tzinfo=KST)
    assert parse_data_time("2026-12-21 24:00") == datetime(2026, 12, 22, 0, 0, tzinfo=KST)
    assert parse_data_time("2026-12-31 24:00") == datetime(2027, 1, 1, 0, 0, tzinfo=KST)
    with pytest.raises(ValueError):
        parse_data_time("어제")


def test_parse_items_sorted_and_numbers(cfg, load_sample):
    call = CallResult("종로구", NOW, 200, 10.0, None, load_sample("api_normal_종로구.json")["response"]["body"]["items"])
    recs = parse_items(call, 7)
    assert len(recs) == 24
    assert [r.data_time for r in recs] == sorted(r.data_time for r in recs)
    assert recs[-1].data_time == datetime(2026, 12, 22, 0, 0, tzinfo=KST)  # "24:00"
    assert isinstance(recs[0].pm25, float) and isinstance(recs[0].khai_grade, int)
    assert all(r.call_id == 7 and r.station == "종로구" for r in recs)


def test_parse_items_blank_values(load_sample):
    items = load_sample("api_missing_강남구.json")["response"]["body"]["items"]
    recs = parse_items(CallResult("강남구", NOW, 200, 1.0, None, items), None)
    newest, second = recs[-1], recs[-2]
    assert (newest.pm10, newest.pm25, newest.khai_grade) == (None, None, None)  # "-"
    assert (second.pm10, second.pm25, second.khai_grade) == (None, None, None)  # null
    assert recs[-3].pm25 is not None


def test_parse_items_skips_bad_time():
    call = CallResult("종로구", NOW, 200, 1.0, None, [{"stationName": "종로구", "dataTime": None, "pm25Value": "3"}])
    assert parse_items(call, None) == []


def test_cli_once_without_key_prints_error(monkeypatch, capsys):
    monkeypatch.delenv(SERVICE_KEY_ENV)
    assert main(["--once"]) == 1
    assert SERVICE_KEY_ENV in capsys.readouterr().out
