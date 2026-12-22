"""점검 규칙 테스트용 데이터 만들기 도우미."""
from datetime import datetime, timedelta

from src.models import KST, CallResult, Record

STATION = "종로구"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=KST)


def call(minutes_ago=0, *, ok=True, elapsed_ms=300.0, items=None, station=STATION, now=NOW):
    return CallResult(
        station=station,
        called_at=now - timedelta(minutes=minutes_ago),
        status_code=200 if ok else 500,
        elapsed_ms=elapsed_ms,
        error=None if ok else "HTTP 500",
        items=[{}] if items is None else items,
    )


def record(minutes_ago=0, *, pm10=30.0, pm25=15.0, khai=2, station=STATION, now=NOW):
    return Record(
        station=station,
        data_time=now - timedelta(minutes=minutes_ago),
        pm10=pm10,
        pm25=pm25,
        khai_grade=khai,
    )


def steady_calls(n=6, every=10, **kw):
    """10분 간격 호출 n개 (오래된 순, 마지막이 지금)."""
    return [call(every * i, **kw) for i in range(n - 1, -1, -1)]
