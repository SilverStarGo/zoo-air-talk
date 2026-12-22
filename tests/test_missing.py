from src.checks import missing
from tests.factory import NOW, STATION, call, record, steady_calls


def test_normal_data_is_fine(cfg):
    recs = [record(120), record(60), record(0)]
    assert missing.check(steady_calls(), recs, NOW, cfg) is None


def test_empty_result_on_latest_ok_call(cfg):
    calls = steady_calls(5) + [call(0, items=[])]
    f = missing.check(calls, [record(0)], NOW, cfg)
    assert f is not None and f.kind == "missing" and f.station == STATION
    assert f.evidence == {"reason": "empty"}


def test_empty_result_only_matters_for_the_latest_call(cfg):
    calls = [call(10, items=[]), call(0)]
    assert missing.check(calls, [record(0)], NOW, cfg) is None


def test_failed_latest_call_is_not_empty_result(cfg):
    # 실패한 호출은 결측이 아니라 갱신 정지 쪽 담당
    calls = [call(10), call(0, ok=False, items=[])]
    assert missing.check(calls, [record(0)], NOW, cfg) is None


def test_item_count_attribute_takes_priority(cfg):
    # DB에서 읽은 CallResult는 items가 []이지만 item_count가 있으면 그것을 쓴다
    c = call(0, items=[])
    c.item_count = 24
    assert missing.check([c], [record(0)], NOW, cfg) is None
    c.item_count = 0
    f = missing.check([c], [record(0)], NOW, cfg)
    assert f.evidence == {"reason": "empty"}
    c2 = call(0, items=[{}])
    c2.item_count = 0
    assert missing.check([c2], [record(0)], NOW, cfg).evidence["reason"] == "empty"


def test_dash_values_become_null_and_count_as_missing(cfg):
    # API가 "-"로 준 값은 None으로 저장된다
    recs = [record(120, pm25=None), record(60, pm25=None), record(0)]
    f = missing.check(steady_calls(), recs, NOW, cfg)
    assert f is not None
    ev = f.evidence
    assert ev["reason"] == "fields"
    assert ev["missing_fields"] == ["pm25Value"]
    assert ev["window_records"] == 3
    assert abs(ev["ratio"] - 2 / 3) < 1e-9


def test_ratio_boundary_exactly_at_threshold(cfg):
    # 비율 0.5 이상이면 판정 (2건 중 1건 = 딱 기준)
    f = missing.check([], [record(60, pm10=None), record(0)], NOW, cfg)
    assert f is not None and f.evidence["ratio"] == 0.5
    assert f.evidence["missing_fields"] == ["pm10Value"]


def test_ratio_just_below_threshold(cfg):
    recs = [record(120, khai=None), record(60), record(30), record(0)]  # 1/4
    assert missing.check([], recs, NOW, cfg) is None


def test_all_fields_listed_in_config_order(cfg):
    recs = [record(60, khai=None, pm10=None), record(0, pm25=None)]
    f = missing.check([], recs, NOW, cfg)
    assert f.evidence["missing_fields"] == ["pm10Value", "pm25Value", "khaiGrade"]
    assert f.evidence["ratio"] == 1.0


def test_old_records_outside_window_are_ignored(cfg):
    hours = cfg.thresholds.missing_window_hours
    old = record(hours * 60 + 1, pm10=None, pm25=None, khai=None)
    assert missing.check([], [old, old, record(0)], NOW, cfg) is None


def test_window_boundary_is_inclusive(cfg):
    hours = cfg.thresholds.missing_window_hours
    edge = record(hours * 60, pm10=None)
    f = missing.check([], [edge], NOW, cfg)
    assert f is not None and f.evidence["window_records"] == 1


def test_no_records_in_window_is_not_missing(cfg):
    # 창 안에 기록이 없는 것은 갱신 정지 담당
    assert missing.check(steady_calls(), [], NOW, cfg) is None
    assert missing.check([], [record(1000, pm10=None)], NOW, cfg) is None


def test_station_argument_when_everything_is_empty(cfg):
    assert missing.check([], [], NOW, cfg, station="강남구") is None
    f = missing.check([call(0, items=[], station="강남구")], [], NOW, cfg, station="종로구")
    assert f.station == "강남구"
