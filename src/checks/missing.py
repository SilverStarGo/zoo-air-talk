"""결측 점검 (kind "missing")."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from src.models import CallResult, Finding, Record

from ._util import resolve_station

# API 필드 이름 → Record 속성 이름
FIELD_ATTR = {"pm10Value": "pm10", "pm25Value": "pm25", "khaiGrade": "khai_grade"}


def _item_count(call: CallResult) -> int:
    n = getattr(call, "item_count", None)
    return n if n is not None else len(call.items)


def check(
    calls: list[CallResult],
    records: list[Record],
    now: datetime,
    cfg,
    station: Optional[str] = None,
) -> Optional[Finding]:
    th = cfg.thresholds
    name = resolve_station(calls, records, station)

    # ① 가장 최근 호출이 성공했는데 결과가 0건
    if calls and calls[-1].ok and _item_count(calls[-1]) == 0:
        return Finding(name, "missing", now, {"reason": "empty"})

    # ② 최근 창 안의 기록에서 필수 필드가 빈 비율
    start = now - timedelta(hours=th.missing_window_hours)
    window = [r for r in records if start <= r.data_time <= now]
    if not window:
        return None
    fields = [f for f in th.required_fields if f in FIELD_ATTR]
    bad = [r for r in window if any(getattr(r, FIELD_ATTR[f]) is None for f in fields)]
    ratio = len(bad) / len(window)
    if not bad or ratio < th.missing_ratio:
        return None
    missing_fields = [
        f for f in fields if any(getattr(r, FIELD_ATTR[f]) is None for r in bad)
    ]
    return Finding(
        name,
        "missing",
        now,
        {
            "reason": "fields",
            "ratio": ratio,
            "missing_fields": missing_fields,
            "window_records": len(window),
        },
    )
