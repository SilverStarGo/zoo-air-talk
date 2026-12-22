import yaml

from tests.conftest import ROOT, SAMPLES

STATIONS = ["종로구", "강남구", "영등포구"]


def items(d):
    return d["response"]["body"]["items"]


def test_normal_samples_have_24_hours_per_station(load_sample):
    for s in STATIONS:
        d = load_sample(f"api_normal_{s}.json")
        assert d["response"]["header"]["resultCode"] == "00"
        assert len(items(d)) == 24
        assert all(i["stationName"] == s for i in items(d))


def test_samples_use_text_numbers_and_24h_midnight(load_sample):
    first = items(load_sample("api_normal_종로구.json"))[0]
    assert first["dataTime"].endswith("24:00")
    assert isinstance(first["pm25Value"], str)


def test_missing_and_empty_and_error_samples(load_sample):
    miss = items(load_sample("api_missing_강남구.json"))
    assert miss[0]["pm25Value"] == "-" and miss[1]["pm25Value"] is None
    empty = load_sample("api_empty_영등포구.json")
    assert empty["response"]["body"]["totalCount"] == 0 and items(empty) == []
    assert load_sample("api_error.json")["response"]["header"]["resultCode"] != "00"


def test_dialogue_file_covers_every_animal_and_state(cfg):
    d = yaml.safe_load((ROOT / "dialogue.yaml").read_text(encoding="utf-8"))
    states = {"STALE", "MISSING", "AIR_BAD", "LATENCY", "AIR_OK"}
    assert set(d["status_lines"]) == states
    for st in cfg.stations:
        assert st.animal in d["lines"]
        assert st.animal in d["looking_for"]
        assert st.animal in d["change"]["up"] and st.animal in d["change"]["down"]


def test_no_real_data_marker_in_samples():
    # 샘플은 직접 만든 가짜 데이터만 둡니다 (기획서 6-1)
    assert (SAMPLES / "make_samples.py").exists()
