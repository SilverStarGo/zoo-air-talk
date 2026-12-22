from datetime import timedelta

from src.checks import stale
from tests.factory import NOW, STATION, call, record, steady_calls


def test_fresh_data_is_fine(cfg):
    # 시간당 갱신 데이터: 같은 값이 10분마다 반복되어도 정상
    assert stale.check(steady_calls(), [record(30)], NOW, cfg) is None


def test_boundary_exactly_at_threshold_is_not_stale(cfg):
    limit = cfg.thresholds.stale_after_min
    assert stale.check(steady_calls(), [record(limit)], NOW, cfg) is None


def test_just_over_threshold_is_stale(cfg):
    limit = cfg.thresholds.stale_after_min
    f = stale.check(steady_calls(), [record(limit + 1)], NOW, cfg)
    assert f is not None
    assert f.kind == "stale" and f.station == STATION and f.judged_at == NOW
    assert f.evidence["minutes_since"] == limit + 1
    assert f.evidence["latest_data_time"] == record(limit + 1).data_time.isoformat()
    assert f.evidence["failed_calls"] == 0


def test_uses_latest_record(cfg):
    recs = [record(400), record(200), record(60)]
    assert stale.check(steady_calls(), recs, NOW, cfg) is None


def test_collection_gap_is_not_stale(cfg):
    # 마지막 호출이 2 × 수집 주기보다 오래 전: PC가 꺼져 있었던 것
    gap = 2 * cfg.collect_interval_min
    calls = [call(gap + 1), call(gap + 11)]
    assert stale.check(calls, [record(500)], NOW, cfg) is None
    assert stale.check([], [record(500)], NOW, cfg) is None


def test_call_exactly_at_gap_limit_counts_as_collecting(cfg):
    gap = 2 * cfg.collect_interval_min
    f = stale.check([call(gap)], [record(500)], NOW, cfg)
    assert f is not None


def test_no_records_but_calls_are_recent(cfg):
    f = stale.check(steady_calls(), [], NOW, cfg)
    assert f is not None
    assert f.evidence["latest_data_time"] is None
    assert f.evidence["minutes_since"] is None


def test_failed_calls_counted_from_the_end(cfg):
    calls = [call(40), call(30, ok=False), call(20), call(10, ok=False), call(0, ok=False)]
    f = stale.check(calls, [record(300)], NOW, cfg)
    assert f.evidence["failed_calls"] == 2


def test_all_calls_failing_is_caught_here(cfg):
    calls = steady_calls(ok=False)
    f = stale.check(calls, [record(300)], NOW, cfg)
    assert f.evidence["failed_calls"] == len(calls)


def test_station_argument_used_when_everything_is_empty(cfg):
    # 호출이 없으면 수집 공백이므로 None, station 인자는 호출만 있고 기록이 없을 때도 호출에서 가져온다
    assert stale.check([], [], NOW, cfg, station="강남구") is None
    f = stale.check([call(0, station="강남구")], [], NOW, cfg, station="종로구")
    assert f.station == "강남구"
