"""응답 지연 점검 (kind "latency")."""
from __future__ import annotations

import statistics
from datetime import datetime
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
    ok_calls = [c for c in calls if c.ok and c.elapsed_ms is not None]
    if not ok_calls:
        return None
    latest = ok_calls[-1].elapsed_ms
    prior = [c.elapsed_ms for c in ok_calls[:-1]][-th.latency_window:]
    if len(prior) < th.latency_min_samples:
        return None
    mean = statistics.fmean(prior)
    std = statistics.pstdev(prior)
    if latest > mean + th.latency_sigma * std and latest >= th.latency_min_ms:
        return Finding(
            resolve_station(calls, records, station),
            "latency",
            now,
            {"elapsed_ms": latest, "mean_ms": mean, "std_ms": std, "samples": len(prior)},
        )
    return None
