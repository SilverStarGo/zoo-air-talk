"""서울 중간 다리(api/airkorea.py)와 그것을 거치는 수집. 실제 에어코리아는 부르지 않습니다."""
import importlib.util
import json
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest
import requests

from src.collector import RELAY_ENV, fetch_station, is_retryable
from src.predict import fetch_city
from tests.conftest import ROOT, SAMPLES

KEY = "Test+Secret/Key123=="


@pytest.fixture
def relay(monkeypatch, capfd):
    """진짜 HTTP로 중간 다리를 띄우고, 다리가 에어코리아를 부르는 부분만 가짜로 바꿉니다."""
    spec = importlib.util.spec_from_file_location("vercel_api_airkorea", ROOT / "api" / "airkorea.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    up = SimpleNamespace(calls=[], status=200, exc=None, body=(SAMPLES / "api_normal_종로구.json").read_bytes())

    def get(url, params, timeout, allow_redirects):
        up.calls.append((url, params))
        if up.exc:
            raise up.exc
        return SimpleNamespace(status_code=up.status, content=up.body)

    monkeypatch.setattr(mod, "requests", SimpleNamespace(get=get, RequestException=requests.RequestException,
                                                         exceptions=requests.exceptions))
    server = ThreadingHTTPServer(("127.0.0.1", 0), mod.handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    up.url = f"http://127.0.0.1:{server.server_address[1]}/api/airkorea"
    monkeypatch.setenv(RELAY_ENV, up.url)
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", KEY)
    yield up
    server.shutdown()
    server.server_close()
    out = capfd.readouterr()
    assert KEY not in out.out + out.err  # 요청 기록에 인증키가 없음


def test_station_and_city_go_through_relay(cfg, relay):
    call = fetch_station(cfg, "종로구")
    assert call.ok and len(call.items) == 24
    url, params = relay.calls[0]
    assert url == cfg.api["base_url"] and params["serviceKey"] == KEY and params["stationName"] == "종로구"
    assert "operation" not in params
    assert call.elapsed_ms < 100  # 다리를 오간 시간이 아니라 에어코리아가 답한 시간
    assert fetch_city(cfg) and relay.calls[1][0].endswith("/getCtprvnRltmMesureDnsty")


@pytest.mark.parametrize("exc, word", [(requests.exceptions.ConnectTimeout(f"serviceKey={KEY}"), "타임아웃"),
                                       (requests.exceptions.ConnectionError(f"serviceKey={KEY}"), "연결 오류")])
def test_upstream_connection_failure_is_retryable(cfg, relay, exc, word):
    relay.exc = exc
    call = fetch_station(cfg, "종로구")
    assert call.error.startswith(word) and is_retryable(call) and KEY not in call.error


def test_upstream_http_error_passes_through(cfg, relay):
    relay.status = 504  # 에어코리아가 스스로 보낸 504는 다시 부르지 않음
    call = fetch_station(cfg, "종로구")
    assert call.status_code == 504 and not is_retryable(call)


def test_relay_refuses_unknown_operation_and_missing_key(relay):
    head = {"X-Service-Key": KEY}
    assert requests.get(relay.url, params={"operation": "../x"}, headers=head, timeout=5).status_code == 404
    assert requests.get(relay.url, params={"operation": "getCtprvnRltmMesureDnsty"}, timeout=5).status_code == 401
    assert relay.calls == []
