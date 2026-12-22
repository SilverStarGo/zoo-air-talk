"""점검 규칙이 함께 쓰는 작은 도구."""
from __future__ import annotations

from typing import Optional


def resolve_station(calls, records, station: Optional[str]) -> Optional[str]:
    """calls, records에서 측정소 이름을 찾고, 둘 다 비면 station 인자를 씁니다."""
    if calls:
        return calls[-1].station
    if records:
        return records[-1].station
    return station
