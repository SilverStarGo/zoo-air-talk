"""Vercel 화면(public/)이 부르는 /api/state의 내용.

동물 카드와 단톡방 줄은 Streamlit 화면(src/app.py)의 계산 함수를 그대로 씁니다. 그래서 상태·대사·읽음 규칙이 같습니다.
DB는 읽기만 합니다. Vercel에서는 환경변수 SUPABASE_READ_URL(읽기 전용 계정 zoo_reader)로 붙습니다.
streamlit을 import하지 않습니다.
"""
from __future__ import annotations

import json
import os
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from src.app import (CHAT_LIMIT, FOOTER, LOOKBACK, STATE_LABEL, _config_path, _recent_spans, _time_line, _value_line,
                     animal_cards, chat_rows, unread_counts)
from src.config import load_config
from src.dialogue import Dialogue
from src.models import KST, Message, Record, State
from src.predict import predictions
from src.state import decide
from src.store import StoreConnectionError, is_postgres_url

ROOT = Path(__file__).resolve().parent.parent
READ_URL_ENV = "SUPABASE_READ_URL"
OK_CACHE = "public, max-age=0, s-maxage=60, stale-while-revalidate=240"  # Vercel이 60초 동안 같은 답을 돌려줌
COLLECT_WINDOW = timedelta(hours=24)
HISTORY_HOURS = 24
FORECAST_GRADES = ("좋음", "보통", "나쁨", "매우나쁨")
# 다른 구에 사는 동물 (public/animals.js에 그림이 있어야 함)
DISTRICT_ANIMALS = dict(zip(
    ("강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구", "금천구", "노원구", "도봉구", "동대문구", "동작구", "마포구",
     "서대문구", "서초구", "성동구", "성북구", "송파구", "양천구", "영등포구", "용산구", "은평구", "종로구", "중구", "중랑구"),
    ("고양이", "강아지", "판다", "코알라", "돼지", "호랑이") * 5))
STOPPED_ROUNDS = 3  # 이 회차 수만큼 호출이 없으면 수집이 멈춘 것으로 봄 (15분 간격이면 45분)


class ReadUrlMissing(RuntimeError):
    """SUPABASE_READ_URL이 없거나 postgresql://로 시작하지 않음."""


def open_reader():
    """Vercel용: SUPABASE_READ_URL로 읽기 전용 연결을 엽니다."""
    from src.store import Store

    url = os.environ.get(READ_URL_ENV, "").strip()
    if not is_postgres_url(url):
        raise ReadUrlMissing(f"환경변수 {READ_URL_ENV}이 비어 있거나 postgresql://로 시작하지 않습니다")
    return Store.postgres_readonly(url)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return None if dt is None else dt.astimezone(KST).isoformat(timespec="seconds")


def collect_stats(store, as_of: datetime) -> Optional[dict]:
    """최근 24시간 수집 기록. 다시 불러서 성공한 것도 성공으로 셉니다. 한 회차의 1번째 시도는 호출 시각이 모두 같습니다.
    기록이 없거나 calls 표를 읽을 권한이 없으면 None이고, 화면은 이 칸만 숨깁니다."""
    try:
        rows = store.call_results(as_of - COLLECT_WINDOW, as_of)
    except Exception as exc:  # noqa: BLE001  이 칸 때문에 화면 전체가 멈추지 않게
        print(f"[api/state] 수집 기록을 읽지 못함: {type(exc).__name__}", file=sys.stderr)
        return None
    rounds: dict[datetime, dict[str, bool]] = {}
    last_round: dict[str, datetime] = {}
    for station, called_at, attempt, ok in rows:
        if attempt == 1:
            last_round[station] = called_at
        elif station not in last_round:  # 1번째 시도가 24시간 밖에 있음
            continue
        rounds.setdefault(last_round[station], {})[station] = ok
    results = [ok for by_station in rounds.values() for ok in by_station.values()]
    if not results:
        return None
    return {
        "total": len(results),
        "ok": sum(results),
        "ok_pct": round(100 * sum(results) / len(results)),
        "rounds": len(rounds),
        "all_failed_rounds": sum(not any(by_station.values()) for by_station in rounds.values()),
    }


def pm25_history(cfg, store, as_of: datetime, others=()) -> dict:
    """그래프용 최근 24시간 PM2.5. others는 다른 구의 (이름, 동물). 값이 없거나 기록이 빠진 시간은 None이고, 채워 넣지 않습니다."""
    end = as_of.astimezone(KST).replace(minute=0, second=0, microsecond=0)
    hours = [end - timedelta(hours=h) for h in range(HISTORY_HOURS, -1, -1)]
    series = []
    for name, animal in [*((s.name, s.animal) for s in cfg.stations), *others]:
        by_time = {r.data_time: r.pm25 for r in store.records(name, hours[0], as_of)}
        series.append({"station": name, "animal": animal, "values": [by_time.get(h) for h in hours]})
    return {"hours": [_iso(h) for h in hours], "series": series}


def tomorrow_forecast(store, as_of: datetime) -> Optional[dict]:
    """내일 서울 초미세먼지 공식 예보. 아직 없거나 forecasts 표를 읽을 권한이 없으면 None이고, 화면은 이 칸만 숨깁니다."""
    try:
        f = store.forecast(f"{as_of.astimezone(KST) + timedelta(days=1):%Y-%m-%d}")
    except Exception as exc:  # noqa: BLE001  이 칸 때문에 화면 전체가 멈추지 않게
        print(f"[api/state] 예보를 읽지 못함: {type(exc).__name__}", file=sys.stderr)
        return None
    if f is None or f.grade.replace(" ", "") not in FORECAST_GRADES:  # "예보없음" 같은 값
        return None
    return {"date": f.target_date, "grade": f.grade, "overall": f.overall, "announced_at": _iso(f.announced_at)}


def three_hours_later(cfg, store, as_of: datetime, others=()) -> Optional[dict]:
    """3시간 뒤 예상. city 표를 읽을 권한이 없으면 None이고, 화면은 이 칸만 숨깁니다."""
    try:
        return predictions(cfg, store, as_of, others)
    except Exception as exc:  # noqa: BLE001  이 칸 때문에 화면 전체가 멈추지 않게
        print(f"[api/state] 예상을 만들지 못함: {type(exc).__name__}", file=sys.stderr)
        return None


def read_districts(store) -> Optional[list[Record]]:
    """서울 25개 구의 마지막 값. 표를 읽을 권한이 없으면 None이고, 화면에서는 다른 구와 순위를 볼 수 없습니다."""
    try:
        return [r for r in store.districts() if r.station in DISTRICT_ANIMALS]
    except Exception as exc:  # noqa: BLE001  이 칸 때문에 화면 전체가 멈추지 않게
        print(f"[api/state] 구별 값을 읽지 못함: {type(exc).__name__}", file=sys.stderr)
        return None


def district_cards(cfg, records: list[Record], dialogue: Dialogue, as_of: datetime) -> list[dict]:
    """화면에서 더할 수 있는 서울의 다른 구. 마지막 값 하나로 상태를 정하므로 응답 지연은 없습니다."""
    cards = []
    for r in records:
        if r.station in {s.name for s in cfg.stations}:
            continue
        if as_of - r.data_time > timedelta(minutes=cfg.thresholds.stale_after_min):
            state = State.STALE
        else:
            state = State.MISSING if r.pm25 is None else decide([], r, cfg.thresholds.air_bad_grades)
        cards.append({"station": r.station, "animal": DISTRICT_ANIMALS[r.station], "state": state.name,
                      "state_label": STATE_LABEL[state], "status_line": dialogue.status_line(state),
                      "pm10": r.pm10, "pm25": r.pm25, "khai_grade": r.khai_grade, "data_time": _iso(r.data_time)})
    return cards


def district_messages(cfg, store, dialogue: Dialogue, as_of: datetime, others) -> list[Message]:
    """다른 구의 최근 24시간 대사. 저장하지 않고, 쌓아 둔 시각별 값에서 볼 때마다 만듭니다. 구와 측정 시각으로 대사를
    고르므로 다시 만들어도 같습니다. 올린 시각은 측정 시각이고, id는 저장된 메시지와 겹치지 않게 음수입니다."""
    out: list[Message] = []
    since = as_of - timedelta(hours=HISTORY_HOURS)
    for name, animal in others:
        records = store.records(name, since - timedelta(hours=cfg.thresholds.change_hours), as_of)
        last_posts: dict[str, datetime] = {}
        for i, r in enumerate(records):
            if r.data_time < since:
                continue
            state = State.MISSING if r.pm25 is None else decide([], r, cfg.thresholds.air_bad_grades)
            rng = random.Random(f"{name} {_iso(r.data_time)}")
            out.append(Message(name, r.data_time, state, dialogue.pick(animal, state, rng), "normal", -len(out) - 1))
            change = dialogue.change_line(animal, records[:i + 1], state, r.data_time, cfg, last_posts, rng)
            if change:
                last_posts[change[0]] = r.data_time
                out.append(Message(name, r.data_time, state, change[1], "change", -len(out) - 1))
    return out


def air_ranking(cfg, records: list[Record], cards: list[dict], as_of: datetime) -> Optional[dict]:
    """지금 공기 순위와 지금 조용한 곳. cards는 기본 3곳과 다른 구를 합친 것입니다.
    같은 시각끼리 견주도록 서울 전체를 한꺼번에 받은 값(records)만 씁니다. PM2.5가 같으면 PM10이 낮은 순입니다."""
    if not records:
        return None
    at = max(r.data_time for r in records)
    fresh = as_of - at <= timedelta(minutes=cfg.thresholds.stale_after_min)
    base = {s.name for s in cfg.stations}
    quiet = [c for c in cards if c["state"] in (State.STALE.name, State.MISSING.name)
             and (fresh or c["station"] in base)]  # 서울 전체 값을 못 받은 것을 다른 구 탓으로 적지 않음
    names = {c["station"] for c in quiet}
    animals = {c["station"]: c["animal"] for c in cards}
    order = {r.station: (r.pm25, float("inf") if r.pm10 is None else r.pm10) for r in records
             if fresh and r.data_time == at and r.pm25 is not None and r.station not in names}
    return {
        "time": _iso(at),
        "items": [{"rank": 1 + sum(v < order[s] for v in order.values()), "station": s, "animal": animals[s],
                   "pm25": order[s][0]} for s in sorted(order, key=lambda s: (order[s], s))],
        "quiet": [{"station": c["station"], "animal": c["animal"], "why": HEADLINE[c["state"]][1]} for c in quiet],
    }


def stopped_notice(cfg, store, as_of: datetime) -> Optional[str]:
    """수집이 아예 멈췄을 때의 안내. 돌고 있으면 None. 잠드는 판정은 수집할 때만 하므로, 수집이 멈추면 동물이
    마지막 모습으로 남아 정상처럼 보입니다. 호출이 실패해도 기록은 남으므로 접속 실패와는 구분됩니다."""
    try:
        last = store.last_call_at()
    except Exception as exc:  # noqa: BLE001  이 안내 때문에 화면 전체가 멈추지 않게
        print(f"[api/state] 마지막 수집 시각을 읽지 못함: {type(exc).__name__}", file=sys.stderr)
        return None
    if last is None or as_of - last <= timedelta(minutes=STOPPED_ROUNDS * cfg.collect_interval_min):
        return None
    return f"수집이 멈췄어요. 마지막 수집 {last:%m-%d %H:%M}. 아래 값은 지금 공기와 다를 수 있어요."


# 제목에 쓰는 말: (뒤에 다른 말이 이어질 때, 문장이 끝날 때)
HEADLINE = {
    State.STALE.name: ("소식이 끊겼고", "소식이 끊겼어요"),
    State.MISSING.name: ("값이 비었고", "값이 비었어요"),
    State.AIR_BAD.name: ("공기가 나쁘고", "공기가 나빠요"),
    State.LATENCY.name: ("답이 느리고", "답이 느려요"),
    State.AIR_OK.name: ("공기가 괜찮고", "공기가 괜찮아요"),
}


def headline(cards: list[dict]) -> str:
    """화면 맨 위 두 줄 제목. 동네마다 상태가 다르면 우선순위가 높은 두 가지를 어디 이야기인지 밝혀 적습니다."""
    names: dict[str, list[str]] = {}
    for state in State:  # 우선순위 순서
        stations = [c["station"] for c in cards if c["state"] == state.name]
        if stations:
            names[state.name] = stations
    if not names:
        return "동물들의 소식을\n기다리고 있어요"
    first, *rest = names
    if len(names[first]) == len(cards) > 1:
        return f"{len(cards)}곳 모두\n{HEADLINE[first][1]}"

    def who(state: str) -> str:
        text = "·".join(names[state])
        return text + ("은" if (ord(text[-1]) - 0xAC00) % 28 else "는")

    if not rest:
        return f"{who(first)}\n{HEADLINE[first][1]}"
    return f"{who(first)} {HEADLINE[first][0]}\n{who(rest[0])} {HEADLINE[rest[0]][1]}"


def build_state(cfg, store, dialogue: Dialogue, as_of: datetime) -> dict:
    """화면 한 장에 필요한 값. 단톡방은 최근 메시지가 위에 옵니다(Streamlit 화면과 같음)."""
    cards = []
    for c in animal_cards(cfg, store, dialogue, as_of):
        cards.append({
            "station": c["station"],
            "animal": c["animal"],
            "emoji": c["emoji"],
            "state": None if c["state"] is None else c["state"].name,
            "state_label": c["state_label"],
            "status_line": c["status_line"],
            "pm10": c["pm10"],
            "pm25": c["pm25"],
            "khai_grade": c["khai_grade"],
            "data_time": _iso(c["data_time"]),
            "value_line": _value_line(c),
            "time_line": _time_line(c),
        })
    spans = _recent_spans(store, as_of)
    messages = [m for m in store.messages(as_of - LOOKBACK, as_of) if m.kind != "award"][-CHAT_LIMIT:]  # 상은 화면에 없음
    stopped = stopped_notice(cfg, store, as_of)
    records = read_districts(store)
    districts = None if records is None else district_cards(cfg, records, dialogue, as_of)
    others = [(c["station"], c["animal"]) for c in districts or []]
    messages = sorted(messages + district_messages(cfg, store, dialogue, as_of, others), key=lambda m: m.posted_at)
    unread = {s.name: unread_counts(messages, spans, [s.name], as_of) for s in cfg.stations}  # 화면에서 뺀 동물은 세지 않도록 누구인지 보냄
    chat = [dict(r, station=m.station, posted_at=_iso(m.posted_at), unread_by=[s for s in unread if unread[s].get(m.id)]) for m, r in zip(messages, chat_rows(cfg, messages, spans, as_of))][::-1]
    return {
        "service_name": cfg.service_name,
        "as_of": _iso(as_of),
        "headline": "수집이 멈췄어요\n지금 공기를 알 수 없어요" if stopped else headline(cards),
        "headline_words": None if stopped else HEADLINE,  # 동물을 더하거나 뺀 화면은 제목을 app.js가 만듦
        "cards": cards,
        "districts": districts,
        "prediction": three_hours_later(cfg, store, as_of, others),
        "forecast": tomorrow_forecast(store, as_of),
        "ranking": air_ranking(cfg, records, cards + districts, as_of) if records else None,
        "history": pm25_history(cfg, store, as_of, others),
        "chat": chat,
        "collect": collect_stats(store, as_of),
        "stopped_notice": stopped,
        "footer": FOOTER,
    }


def state_response(opener: Callable[[], object], now: Optional[datetime] = None) -> tuple[int, dict, bytes]:
    """(HTTP 상태, 헤더, 본문). 실패하면 503과 비밀값 없는 짧은 안내만 돌려주고, 자세한 이유는 로그(stderr)에 남깁니다."""
    headers = {"Content-Type": "application/json; charset=utf-8", "X-Content-Type-Options": "nosniff"}
    store = None
    try:
        cfg = load_config(_config_path())
        store = opener()
        body = build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), now or datetime.now(KST))
        status, headers["Cache-Control"] = 200, OK_CACHE
    except (ReadUrlMissing, StoreConnectionError) as exc:  # 메시지에 비밀번호가 없음 (가려져 있거나 원래 없음)
        print(f"[api/state] {exc}", file=sys.stderr)
        status, body = 503, {"error": "데이터를 불러오지 못했어요. 잠시 뒤에 다시 열어 주세요."}
        headers["Cache-Control"] = "no-store"
    except Exception as exc:  # noqa: BLE001  메시지에 접속 정보가 섞일 수 있어 종류만 남김
        print(f"[api/state] {type(exc).__name__}", file=sys.stderr)
        status, body = 503, {"error": "데이터를 불러오지 못했어요. 잠시 뒤에 다시 열어 주세요."}
        headers["Cache-Control"] = "no-store"
    finally:
        if store is not None:
            try:
                store.close()
            except Exception:  # noqa: BLE001
                pass
    return status, headers, json.dumps(body, ensure_ascii=False).encode("utf-8")
