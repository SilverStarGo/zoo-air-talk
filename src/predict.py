"""3시간 뒤 PM2.5 예상 (직접 계산한 참고용 값). 측정소의 지난 기록과 서울 전체 평균만 쓰는 간단한 계산식입니다.

- 서울 전체 값은 "시도별 실시간 측정정보 조회"로 한 시간에 한두 번(25개 구가 다 올라올 때까지) 받습니다. 접속에 실패하면 2번까지 더 부르고, 그래도 안 되면 다음 바퀴에 다시 해 봅니다.
- 식은 서울 열린데이터광장(OA-23044)의 2025-12~2026-11 기록(25개 구)으로 만들었습니다. 같은 방식으로 직전 1년 치를 써서 만든 식을
  2024년과 2026년 1~11월로 채점했을 때 평균 오차가 약 4로, "3시간 뒤에도 지금과 같다"보다 약 10% 작았습니다.
- 갑자기 나빠지는 순간은 대부분 맞히지 못하므로 경고에는 쓰지 않습니다.
- 빈 값은 앞뒤 값이나 서울 평균의 변화로 채우고, 측정소의 기록이 모자라면 서울 평균으로 계산합니다. 같은 기록에 빈 값을 일부러 만들어
  채점했을 때 평균 오차는 4.13(빈 값 없음), 4.19~4.42(최근 1~6시간이 빔), 4.42(서울 평균만)였습니다.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Iterable, Optional

import requests

from src.collector import fetch_station, parse_data_time, parse_items, to_float
from src.forecast import request_items
from src.models import KST, Record

log = logging.getLogger("zoo-air-talk")

AHEAD = timedelta(hours=3)
MAX_AGE = timedelta(hours=2)   # 재료가 이보다 오래되면 예상 시각이 다 되어 보여 주지 않음
CITY_RETRIES = 2               # 접속 실패 때 더 부르는 횟수. 내내 실패해도 하루 96 × 3 = 288건(한도 500건)
MIN_CITY = 25                  # 서울 평균을 낼 때 필요한 측정소 수 (모두 약 40곳)
MIN_DAY = 18                   # 하루 평균을 낼 때 필요한 시간 수 (24시간 중)
# 3시간 동안의 변화 = 상수 + 아래 재료 × 무게
CONST = 1.336
WEIGHTS = {"now": -0.068, "d1": -0.107, "d3": -0.103, "mean24": 0.068, "city": 0.370, "city_d1": 1.022}
MAX_GAP = 6                    # 최근 값이 이 시간까지 비어도 서울 평균의 변화로 채움
WEAK = ("구로구", "금천구")  # 채점에서 "지금과 같다"보다 5% 이상 정확하지 못해 "정확도 낮음"이라고 적는 구


def city_mean(items: list[dict]) -> Optional[tuple[datetime, float]]:
    """(측정 시각, 서울 평균 PM2.5). 가장 최근 시각의 값만 쓰고, 값이 있는 측정소가 적으면 None."""
    values: dict[datetime, list[float]] = {}
    for it in items:
        pm25 = to_float(it.get("pm25Value"))
        try:
            at = parse_data_time(it.get("dataTime"))
        except ValueError:
            continue
        if pm25 is not None:
            values.setdefault(at, []).append(pm25)
    if not values:
        return None
    at = max(values)
    return (at, sum(values[at]) / len(values[at])) if len(values[at]) >= MIN_CITY else None


def district_records(items: list[dict]) -> list[Record]:
    """구 이름의 측정소(25곳)만. 도로변 측정소(한강대로 등)는 뺍니다."""
    records = []
    for it in items:
        name = it.get("stationName") or ""
        try:
            at = parse_data_time(it.get("dataTime"))
        except ValueError:
            continue
        if name.endswith("구"):
            grade = to_float(it.get("khaiGrade"))
            records.append(Record(name, at, to_float(it.get("pm10Value")), to_float(it.get("pm25Value")),
                                  None if grade is None else int(grade), None))
    return records


def fetch_city(cfg, http=requests, sleep=time.sleep) -> list[dict]:
    return request_items(cfg, "getCtprvnRltmMesureDnsty", {"sidoName": "서울", "ver": cfg.api["ver"]}, http,
                         retries=CITY_RETRIES, sleep=sleep)


def keep_history(cfg, store, records: list[Record], now: datetime, fetch_day=fetch_station) -> None:
    """예상에 쓸 다른 구의 시각별 값을 records에 쌓습니다. 지난 하루 기록이 하나도 없는 구는 측정소별 조회를 한 번만 불러
    하루 치를 채웁니다. 실패하면 이번에는 더 부르지 않고, 그 구는 다음에 채우도록 값을 넣지 않습니다."""
    failed = False
    for r in records:
        if r.station in {s.name for s in cfg.stations}:
            continue
        if not store.records(r.station, now - timedelta(hours=24)):
            call = None if failed else fetch_day(cfg, r.station)
            if call is None or not call.ok:
                failed = True
                continue
            store.upsert_records(parse_items(call, None))
        store.upsert_records([r])
    if failed:
        log.warning("다른 구의 지난 하루 기록을 다 채우지 못함. 다음에 다시 해 봅니다")


def update_city(cfg, store, now: datetime, fetch=fetch_city, fetch_day=fetch_station) -> None:
    """이번 시각의 값을 다 받을 때까지만 불러서, 평균과 구별 값을 저장합니다. 늦게 올리는 구가 있으면 다음 바퀴에 또 부릅니다."""
    hour = now.astimezone(KST).replace(minute=0, second=0, microsecond=0)
    last = store.last_city_at()
    if last is not None and last >= hour and all(r.data_time >= hour for r in store.districts()):
        return
    try:
        items = fetch(cfg)
    except RuntimeError as exc:
        log.warning("서울 전체 호출 실패: %s", exc)
        return
    got = city_mean(items)
    if got:
        store.upsert_city(*got)
    records = district_records(items)
    store.upsert_districts(records)
    keep_history(cfg, store, records, now, fetch_day)


def predict(at: datetime, own: dict[datetime, Optional[float]], city: dict[datetime, float]) -> tuple[int, bool]:
    """(at에서 3시간 뒤의 PM2.5, 서울 평균으로만 계산했는지). own은 측정소의 시각별 값, city는 서울 평균이고 at의 값은 꼭 있어야 함."""
    def ago(h):
        return at - timedelta(hours=h)

    known = [h for h in range(24) if own.get(ago(h)) is not None]
    if len(known) < MIN_DAY or known[0] > MAX_GAP or any(ago(h) not in city for h in (1, *range(known[0] + 1))):
        return max(0, round(city[at] + WEIGHTS["city_d1"] * (city[at] - city.get(ago(1), city[at])))), True
    last = known[0]

    def value(h):
        if h in known:
            return own[ago(h)]
        if h < last:  # 최근 값이 빔: 마지막 값에 서울 평균의 변화를 더함
            return own[ago(last)] + city[ago(h)] - city[ago(last)]
        newer, older = max(k for k in known if k < h), min(k for k in known if k > h)  # 중간이 빔: 앞뒤 값의 사이
        return own[ago(newer)] + (own[ago(older)] - own[ago(newer)]) * (h - newer) / (older - newer)

    now = value(0)
    x = {"now": now, "d1": now - value(1), "d3": now - value(3), "mean24": sum(own[ago(h)] for h in known) / len(known) - now,
         "city": city[at] - now, "city_d1": city[at] - city[ago(1)]}
    return max(0, round(now + CONST + sum(WEIGHTS[k] * v for k, v in x.items()))), False


def predictions(cfg, store, as_of: datetime, others: Iterable[tuple[str, str]] = ()) -> Optional[dict]:
    """화면용 값. others는 화면에서 더할 수 있는 다른 구의 (이름, 동물). 서울 전체 기록이 아직 하나도 없으면 None(칸을 숨김),
    서울 전체 기록이 오래됐으면 모두 pm25가 None(예상 쉬는 중). note는 숫자 아래에 적을 말."""
    at = store.last_city_at()
    if at is None:
        return None
    fresh = as_of - at < MAX_AGE
    city = store.city(at - timedelta(hours=MAX_GAP), at)
    latest = {r.station: r for r in store.districts()}  # 서울 전체 값에는 기본 3곳의 새 값이 먼저 올 때가 있음
    items = []
    for name, animal in [*((s.name, s.animal) for s in cfg.stations), *others]:
        item = {"station": name, "animal": animal, "pm25": None}
        if fresh:
            own = {r.data_time: r.pm25 for r in store.records(name, at - timedelta(hours=24), at)}
            r = latest.get(name)
            if r and own.get(r.data_time) is None:
                own[r.data_time] = r.pm25
            item["pm25"], by_city = predict(at, own, city)
            if by_city or name in WEAK:
                item["note"] = "서울 평균으로" if by_city else "정확도 낮음"
        items.append(item)
    return {"target_time": (at + AHEAD).isoformat() if fresh else None, "items": items}
