"""Vercel 화면(public/)이 부르는 /api/state의 내용.

동물 카드와 단톡방 줄은 Streamlit 화면(src/app.py)의 계산 함수를 그대로 씁니다. 그래서 상태·대사·읽음 규칙이 같습니다.
DB는 읽기만 합니다. Vercel에서는 환경변수 SUPABASE_READ_URL(읽기 전용 계정 zoo_reader)로 붙습니다.
streamlit을 import하지 않습니다.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from src.app import (CHAT_LIMIT, FOOTER, LOOKBACK, _config_path, _recent_spans, _time_line, _value_line,
                     animal_cards, chat_rows)
from src.config import load_config
from src.dialogue import Dialogue
from src.models import KST
from src.pixel_web import animal_html, who_html
from src.store import StoreConnectionError, is_postgres_url

ROOT = Path(__file__).resolve().parent.parent
READ_URL_ENV = "SUPABASE_READ_URL"
OK_CACHE = "public, max-age=0, s-maxage=60, stale-while-revalidate=240"  # Vercel이 60초 동안 같은 답을 돌려줌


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


def build_state(cfg, store, dialogue: Dialogue, as_of: datetime) -> dict:
    """화면 한 장에 필요한 값. 단톡방은 최근 메시지가 위에 옵니다(Streamlit 화면과 같음)."""
    cards = []
    for c in animal_cards(cfg, store, dialogue, as_of):
        label = f"{c['animal']} {c['state_label']}".strip()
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
            "animal_html": animal_html(c["animal"], c["state"], label=label),  # 위젯·Streamlit과 같은 픽셀 그림
        })
    spans = _recent_spans(store, as_of)
    messages = store.messages(as_of - LOOKBACK, as_of)[-CHAT_LIMIT:]
    chat = [dict(r, who_html=who_html(cfg, r["who"])) for r in chat_rows(cfg, messages, spans, as_of)[::-1]]
    return {
        "service_name": cfg.service_name,
        "as_of": _iso(as_of),
        "cards": cards,
        "chat": chat,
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
