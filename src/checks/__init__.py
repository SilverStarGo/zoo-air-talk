"""점검 규칙 모음. run_all이 한 측정소의 최근 기록에 규칙을 모두 돌립니다."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from src.models import CallResult, Finding, Record

from . import latency, missing, stale


def run_all(
    calls: list[CallResult],
    records: list[Record],
    now: datetime,
    cfg,
    station: Optional[str] = None,
) -> list[Finding]:
    """갱신 정지, 결측, 응답 지연 순으로 점검하고 이상이 있는 것만 돌려줍니다."""
    findings = []
    for rule in (stale, missing, latency):
        f = rule.check(calls, records, now, cfg, station=station)
        if f is not None:
            findings.append(f)
    return findings
