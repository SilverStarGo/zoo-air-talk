"""갱신 정지 점검 (kind "stale")."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from src.models import CallResult, Finding, Record

from ._util import resolve_station


def check(
    calls: list[CallResult],
    records: list[Record],
    now: datetime,
    cfg,
    station: Optional[str] = None,
) -> Optional[Finding]:
    th = cfg.thresholds
    # 수집 공백(PC 꺼짐): 최근 2 × 수집 주기 안에 호출이 없으면 판정하지 않는다.
    gap = timedelta(minutes=2 * cfg.collect_interval_min)
    if not any(c.called_at >= now - gap for c in calls):
        return None

    if records:
        latest = max(r.data_time for r in records)
        minutes_since: Optional[float] = (now - latest).total_seconds() / 60
        if minutes_since <= th.stale_after_min:
            return None
        latest_iso: Optional[str] = latest.isoformat()
    else:
        minutes_since = None
        latest_iso = None

    failed = 0
    for c in reversed(calls):
        if c.ok:
            break
        failed += 1

    return Finding(
        station=resolve_station(calls, records, station),
        kind="stale",
        judged_at=now,
        evidence={
            "latest_data_time": latest_iso,
            "minutes_since": minutes_since,
            "failed_calls": failed,
        },
    )
