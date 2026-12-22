"""한 측정소의 상태 결정 (기획서 3-1)."""
from __future__ import annotations

from typing import Iterable, Optional

from src.models import Finding, Record, State


def decide(
    findings: list[Finding],
    latest_record: Optional[Record],
    air_bad_grades: Iterable[int] = (3, 4),
) -> State:
    """이번 점검 결과로 동물 상태를 하나 정합니다.

    우선순위: STALE → MISSING → AIR_BAD → LATENCY → AIR_OK.
    응답 지연은 값을 믿을 수 있으므로 공기 나쁨을 가리지 않게 그 뒤에 둡니다.
    """
    kinds = {f.kind for f in findings}
    if "stale" in kinds:
        return State.STALE
    if "missing" in kinds:
        return State.MISSING
    # 점검 결과가 없는데 값 자체가 없으면 결측으로 본다.
    if latest_record is None or latest_record.khai_grade is None:
        return State.MISSING
    if latest_record.khai_grade in tuple(air_bad_grades):
        return State.AIR_BAD
    if "latency" in kinds:
        return State.LATENCY
    return State.AIR_OK


def all_asleep(current: dict[str, State]) -> bool:
    """측정소가 하나 이상이고 모두 STALE이면 True."""
    return bool(current) and all(s == State.STALE for s in current.values())
