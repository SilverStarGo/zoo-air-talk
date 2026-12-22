"""하루 통계와 단톡방 상.

하루는 KST 날짜 d의 [00:00, 다음 날 00:00)입니다. 측정값만 (00:00, 다음 날 00:00]
("01:00" ~ "24:00")을 그날 것으로 봅니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from src.models import FINDING_KINDS, KST, Finding, Message, State

ENOUGH_RECORDS = 18  # 24건의 75%

AIR_AWARD = "최고의 공기상"
SLEEP_AWARD = "잠꾸러기상"
SLOW_AWARD = "느림보상"


@dataclass
class StationDay:
    station: str
    calls: int
    ok_calls: int
    ok_ratio: Optional[float]
    mean_elapsed_ms: Optional[float]
    finding_counts: dict[str, int]
    stale_minutes: float
    record_count: int
    pm25_mean: Optional[float]  # 직접 계산한 값
    enough_data: bool


@dataclass
class DailySummary:
    date: date
    stations: dict[str, StationDay]  # cfg.stations 순서


@dataclass
class Award:
    name: str
    stations: list[str]  # 동점이면 여러 곳 (cfg 순서)
    value: float
    note: str = ""


def day_range(day: date) -> tuple[datetime, datetime]:
    """그날 00:00과 다음 날 00:00 (KST)."""
    start = datetime.combine(day, time(0, 0), tzinfo=KST)
    return start, start + timedelta(days=1)


def day_findings(store, day: date, station: Optional[str] = None) -> list[Finding]:
    """judged_at이 그날인 이상 목록."""
    start, end = day_range(day)
    return [f for f in store.findings(station, start, end) if f.judged_at < end]


def _mean(values: list[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _station_day(store, name: str, day: date, now: datetime) -> StationDay:
    start, end = day_range(day)
    calls = [c for c in store.calls(name, start, end) if c.called_at < end]
    ok = [c for c in calls if c.ok]
    records = [r for r in store.records(name, start, end) if r.data_time > start]
    pm25 = [r.pm25 for r in records if r.pm25 is not None]

    counts = {kind: 0 for kind in FINDING_KINDS}
    for f in day_findings(store, day, name):
        counts[f.kind] += 1

    stale_seconds = 0.0
    for span in store.states(name, start, end):
        if span.state != State.STALE:
            continue
        # 아직 끝나지 않은 구간은 지금까지만 셉니다.
        span_end = span.ended_at if span.ended_at is not None else now
        overlap = (min(span_end, end) - max(span.started_at, start)).total_seconds()
        stale_seconds += max(0.0, overlap)

    return StationDay(
        station=name,
        calls=len(calls),
        ok_calls=len(ok),
        ok_ratio=len(ok) / len(calls) if calls else None,
        mean_elapsed_ms=_mean([c.elapsed_ms for c in ok if c.elapsed_ms is not None]),
        finding_counts=counts,
        stale_minutes=stale_seconds / 60,
        record_count=len(records),
        pm25_mean=_mean(pm25),
        enough_data=len(pm25) >= ENOUGH_RECORDS,
    )


def daily(store, day: date, cfg, now: Optional[datetime] = None) -> DailySummary:
    """하루 통계. now는 끝나지 않은 상태 구간을 자를 시각입니다(기본: 현재)."""
    now = now or datetime.now(KST)
    return DailySummary(
        date=day,
        stations={s.name: _station_day(store, s.name, day, now) for s in cfg.stations},
    )


def _winners(values: dict[str, float], best) -> tuple[list[str], float]:
    """best(min 또는 max) 값을 가진 곳들. 동점은 소수 둘째 자리 반올림으로 판단합니다."""
    top = best(values.values())
    names = [n for n, v in values.items() if round(v, 2) == round(top, 2)]
    return names, top


def awards(summary: DailySummary) -> list[Award]:
    """최고의 공기상, 잠꾸러기상, 느림보상 순. 해당이 없는 상은 빠집니다."""
    days = summary.stations
    result = []

    air = {n: d.pm25_mean for n, d in days.items() if d.enough_data and d.pm25_mean is not None}
    if air:
        result.append(Award(AIR_AWARD, *_winners(air, min), note="직접 계산한 값"))

    sleep = {n: d.stale_minutes for n, d in days.items() if round(d.stale_minutes, 2) > 0}
    if sleep:
        result.append(Award(SLEEP_AWARD, *_winners(sleep, max)))

    slow = {n: d.mean_elapsed_ms for n, d in days.items() if d.mean_elapsed_ms is not None}
    if slow:
        result.append(Award(SLOW_AWARD, *_winners(slow, max), note="측정소의 성능이 아닙니다"))

    return result


def _reason(award: Award) -> str:
    if award.name == AIR_AWARD:
        return f"초미세먼지 평균 {award.value:.1f}㎍/㎥"
    if award.name == SLEEP_AWARD:
        return f"갱신 정지 {award.value:.0f}분"
    return f"평균 응답 시간 {award.value:.0f}ms"


def award_messages(awards: list[Award], cfg, posted_at: datetime) -> list[Message]:
    """상 하나당 메시지 하나. 상이 없으면 안내 메시지 하나."""
    def make(text: str) -> Message:
        return Message(station=None, posted_at=posted_at, state=None, text=text, kind="award")

    if not awards:
        return [make("오늘은 받을 동물이 없어요")]

    messages = []
    for a in awards:
        winners = ", ".join(
            f"{s.emoji} {s.animal}({s.name})" for s in (cfg.station(n) for n in a.stations)
        )
        note = f" ({a.note})" if a.note else ""
        messages.append(make(f"🏆 {a.name}: {winners} - {_reason(a)}{note}"))
    return messages


def on_new_day(store, now: datetime, cfg) -> list[Message]:
    """전날의 상을 단톡방에 올립니다."""
    day = now.astimezone(KST).date() - timedelta(days=1)
    messages = award_messages(awards(daily(store, day, cfg, now=now)), cfg, now)
    for m in messages:
        store.add_message(m)
    return messages
