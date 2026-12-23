import pytest

from src.config import ConfigError, get_service_key, load_config


def test_load_example_config(cfg):
    assert [s.name for s in cfg.stations] == ["종로구", "강남구", "영등포구"]
    assert cfg.station("강남구").animal == "토끼"
    assert cfg.collect_interval_min == 15
    assert cfg.thresholds.change_pm25 == 5
    assert cfg.thresholds.air_bad_grades == [3, 4]


def test_daily_call_count_within_limit(cfg):
    calls_per_day = len(cfg.stations) * (24 * 60 // cfg.collect_interval_min)
    assert calls_per_day == 288 and calls_per_day <= 500  # 기능별 하루 500건 (기획서 3-5)


def test_worst_case_with_retry_is_documented(cfg):
    """모든 호출이 두 번씩 되는 최악의 날은 한도를 넘음 → README·collect.yml에 적어 둠."""
    from pathlib import Path
    worst = len(cfg.stations) * (24 * 60 // cfg.collect_interval_min) * (1 + cfg.api["retry_count"])
    assert worst == 576 > 500
    root = Path(__file__).resolve().parents[1]
    assert "576" in (root / "README.md").read_text(encoding="utf-8")
    assert "576" in (root / ".github" / "workflows" / "collect.yml").read_text(encoding="utf-8")


def test_service_key_only_from_env(monkeypatch):
    monkeypatch.delenv("AIRKOREA_SERVICE_KEY", raising=False)
    with pytest.raises(ConfigError):
        get_service_key()
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", "dummy")
    assert get_service_key() == "dummy"


def test_key_in_config_file_is_rejected(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text('service_name: x\napi: {serviceKey: "abc"}\nstations: [{name: a, animal: b, emoji: c, personality: d}]\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


def test_unknown_threshold_is_rejected(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("service_name: x\napi: {}\nstations: [{name: a, animal: b, emoji: c, personality: d}]\nthresholds: {typo: 1}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(p)


# 실제 키가 아닌 가짜 키. Decoding 모양에는 base64처럼 + / = 가 들어 있습니다.
FAKE_DECODED = "AbC+dEf/GhIjK+LmN0pQ==" * 4
FAKE_ENCODED = FAKE_DECODED.replace("+", "%2B").replace("/", "%2F").replace("=", "%3D")


@pytest.mark.parametrize("raw", [FAKE_DECODED, FAKE_ENCODED, f"  {FAKE_ENCODED}\n"])
def test_encoding_and_decoding_keys_become_the_same_key(monkeypatch, raw):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", raw)
    key = get_service_key()
    assert key == FAKE_DECODED
    assert "%" not in key and " " not in key  # + 가 공백으로 바뀌지 않음


def test_encoded_key_is_sent_encoded_once(monkeypatch, cfg):
    """requests에 넘긴 키가 주소에서 한 번만 인코딩되는지 (%가 %25가 되지 않음)."""
    import requests

    from src import collector

    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", FAKE_ENCODED)
    seen = {}

    class FakeHttp:
        @staticmethod
        def get(url, params=None, timeout=None):
            seen["url"] = requests.Request("GET", url, params=params).prepare().url
            raise requests.exceptions.ConnectionError("시험용")

    call = collector.fetch_station(cfg, "종로구", http=FakeHttp)
    assert "serviceKey=" + FAKE_ENCODED + "&" in seen["url"]
    assert "%25" not in seen["url"]
    assert FAKE_DECODED not in (call.error or "") and FAKE_ENCODED not in (call.error or "")
