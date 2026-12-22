import pytest

from src.config import ConfigError, get_service_key, load_config


def test_load_example_config(cfg):
    assert [s.name for s in cfg.stations] == ["종로구", "강남구", "영등포구"]
    assert cfg.station("강남구").animal == "토끼"
    assert cfg.collect_interval_min == 10
    assert cfg.thresholds.change_pm25 == 5
    assert cfg.thresholds.air_bad_grades == [3, 4]


def test_daily_call_count_within_limit(cfg):
    calls_per_day = len(cfg.stations) * (24 * 60 // cfg.collect_interval_min)
    assert calls_per_day <= 500  # 기능별 하루 500건 (기획서 3-5)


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
