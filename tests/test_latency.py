from src.checks import latency
from tests.factory import NOW, STATION, call


def series(values, last, **last_kw):
    """오래된 순 호출들. values는 앞선 응답 시간, last는 가장 최근."""
    n = len(values)
    calls = [call(10 * (n - i), elapsed_ms=v) for i, v in enumerate(values)]
    calls.append(call(0, elapsed_ms=last, **last_kw))
    return calls


NORMAL = [300, 320, 280, 310, 290, 305, 295, 315]


def test_normal_jitter_is_fine(cfg):
    assert latency.check(series(NORMAL, 330), [], NOW, cfg) is None


def test_slow_call_is_detected(cfg):
    f = latency.check(series(NORMAL, 3000), [], NOW, cfg)
    assert f is not None and f.kind == "latency" and f.station == STATION
    ev = f.evidence
    assert ev["elapsed_ms"] == 3000
    assert ev["samples"] == len(NORMAL)
    assert abs(ev["mean_ms"] - sum(NORMAL) / len(NORMAL)) < 1e-9
    assert ev["std_ms"] > 0


def test_too_few_samples(cfg):
    n = cfg.thresholds.latency_min_samples
    assert latency.check(series([300] * (n - 1), 5000), [], NOW, cfg) is None
    assert latency.check(series([300] * n, 5000), [], NOW, cfg) is not None


def test_zero_std_uses_min_ms_floor(cfg):
    base = [300] * 8
    # 표준편차 0: 평균보다 조금만 느려도 sigma 조건은 통과하지만 min_ms 미만이면 판정 안 함
    assert latency.check(series(base, 301), [], NOW, cfg) is None
    assert latency.check(series(base, 999), [], NOW, cfg) is None
    f = latency.check(series(base, 1000), [], NOW, cfg)
    assert f is not None and f.evidence["std_ms"] == 0


def test_zero_std_equal_value_is_not_slow(cfg):
    # 평균과 같으면(초과가 아니므로) 판정 안 함 — min_ms 이상이어도
    assert latency.check(series([1500] * 8, 1500), [], NOW, cfg) is None


def test_exactly_at_sigma_boundary_is_not_flagged(cfg):
    # 평균 100, 표준편차 100(모표준편차): 경계 = 100 + 3 × 100 = 400
    vals = [0, 200] * 4
    cfg.thresholds.latency_min_ms = 0
    assert latency.check(series(vals, 400), [], NOW, cfg) is None
    assert latency.check(series(vals, 401), [], NOW, cfg) is not None


def test_high_sigma_but_below_min_ms_is_not_flagged(cfg):
    assert latency.check(series(NORMAL, 900), [], NOW, cfg) is None


def test_failed_calls_are_ignored(cfg):
    calls = series(NORMAL, 330)
    calls.insert(3, call(35, ok=False, elapsed_ms=9000))
    calls.append(call(0, ok=False, elapsed_ms=9000))
    # 맨 뒤 실패 호출은 무시하고 그 앞 ok 호출(330)을 검사
    assert latency.check(calls, [], NOW, cfg) is None


def test_window_limits_history(cfg):
    cfg.thresholds.latency_window = 6
    # 오래전의 아주 느린 값들은 창 밖이라 평균에 영향이 없다
    calls = series([5000] * 10 + [300, 310, 290, 305, 295, 300], 3000)
    f = latency.check(calls, [], NOW, cfg)
    assert f is not None and f.evidence["samples"] == 6
    assert f.evidence["mean_ms"] < 400


def test_no_ok_calls_or_empty(cfg):
    assert latency.check([], [], NOW, cfg) is None
    assert latency.check([call(0, ok=False)], [], NOW, cfg) is None


def test_station_argument_when_everything_is_empty(cfg):
    assert latency.check([], [], NOW, cfg, station="강남구") is None


def test_run_all_order_and_clean_case(cfg):
    from src.checks import run_all
    from tests.factory import record, steady_calls

    assert run_all(steady_calls(8), [record(30)], NOW, cfg) == []
    calls = series(NORMAL, 3000, items=[])
    recs = [record(600)]
    kinds = [f.kind for f in run_all(calls, recs, NOW, cfg)]
    assert kinds == ["stale", "missing", "latency"]
    assert run_all([], [], NOW, cfg, station="강남구") == []
