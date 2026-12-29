"""동물 3마리 + 단톡방 화면 (streamlit).

계산 함수는 streamlit 없이 쓸 수 있고, streamlit은 render() 안에서만 import합니다.
DB만 읽고 API는 부르지 않습니다.
"""
from __future__ import annotations

import html
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `streamlit run src/app.py`로 실행해도 `src.`를 찾도록
    sys.path.insert(0, str(ROOT))

from src.dialogue import Dialogue  # noqa: E402
from src.models import KST, Message, State, StateSpan  # noqa: E402
from src.pixel_web import animal_html, who_html  # noqa: E402

# 임시 그림(이모지). 나중에 그림 파일로 바꿀 때 이 두 곳만 고칩니다.
FACE = {State.STALE: "💤", State.MISSING: "🍚", State.AIR_BAD: "😷", State.LATENCY: "🐢", State.AIR_OK: "🏃"}
# 동물의 모습을 짧은 말로 (기획서 3-1 상태별 표현). 위젯처럼 좁은 화면에서 씁니다.
MOOD = {
    State.STALE: "잠듦",
    State.MISSING: "배고픔",
    State.AIR_BAD: "마스크",
    State.LATENCY: "느릿느릿",
    State.AIR_OK: "뛰어놂",
}
STATE_LABEL = {
    State.STALE: "갱신 정지",
    State.MISSING: "결측",
    State.AIR_BAD: "공기 나쁨",
    State.LATENCY: "응답 지연",
    State.AIR_OK: "공기 좋음·보통",
}

NO_STATE_FACE = "❔"
NO_STATE_LINE = "아직 소식이 없어요"
CHAT_LIMIT = 100
LOOKBACK = timedelta(days=7)
FOOTER = ("출처: 환경부/한국환경공단 에어코리아 · 실시간으로 관측한 자료라 측정소 사정이나 수신 상태에 따라 값이 비거나 오류가 있을 수 있습니다"
          " · 측정값은 바꾸지 않고 그대로 표시합니다 · 건강에 관한 판단은 공식 안내를 확인하세요")
DEMO_WARNING = "⚠️ 발표용 데이터입니다"


# ---------------------------------------------------------------- 계산
def _span_has(span: StateSpan, at: datetime) -> bool:
    return span.started_at <= at and (span.ended_at is None or at < span.ended_at)


def state_at(spans: list[StateSpan], station: str, at: datetime) -> Optional[State]:
    """at 시각에 그 측정소의 상태. started_at <= at < ended_at (ended_at None이면 끝없음)."""
    for s in spans:
        if s.station == station and _span_has(s, at):
            return s.state
    return None


def unread_counts(messages: list[Message], spans: list[StateSpan], stations: list[str], as_of: datetime) -> dict[int, int]:
    """메시지 id → 읽지 않은 동물 수.

    동물 X가 메시지 m을 안 읽음 ⇔ X가 보낸 게 아니고, as_of에 X가 STALE이며,
    그 STALE 구간이 m.posted_at 이전(같은 시각 포함)에 시작됨.
    """
    asleep_since: dict[str, datetime] = {}
    for st in stations:
        for s in spans:
            if s.station == st and s.state == State.STALE and _span_has(s, as_of):
                asleep_since[st] = s.started_at
                break
    result: dict[int, int] = {}
    for m in messages:
        if m.id is None:
            continue
        result[m.id] = sum(1 for st, since in asleep_since.items() if st != m.station and since <= m.posted_at)
    return result


def _recent_spans(store, as_of: datetime) -> list[StateSpan]:
    return store.states(None, as_of - LOOKBACK)


def animal_cards(cfg, store, dialogue: Dialogue, as_of: datetime) -> list[dict]:
    """동물 카드 3장(설정 순서)에 보여 줄 값."""
    spans = _recent_spans(store, as_of)
    cards = []
    for st in cfg.stations:
        state = state_at(spans, st.name, as_of)
        rec = store.latest_record(st.name)
        cards.append(
            {
                "station": st.name,
                "animal": st.animal,
                "emoji": st.emoji,
                "face": FACE[state] if state is not None else NO_STATE_FACE,
                "state": state,
                "state_label": STATE_LABEL[state] if state is not None else "",
                "status_line": dialogue.status_line(state) if state is not None else NO_STATE_LINE,
                "pm10": rec.pm10 if rec else None,
                "pm25": rec.pm25 if rec else None,
                "khai_grade": rec.khai_grade if rec else None,
                "data_time": rec.data_time if rec else None,
            }
        )
    return cards


def chat_rows(cfg, messages: list[Message], spans: list[StateSpan], as_of: datetime) -> list[dict]:
    """단톡방 줄. unread가 0이면 표시하지 않습니다."""
    unread = unread_counts(messages, spans, [s.name for s in cfg.stations], as_of)
    by_station = {s.name: s for s in cfg.stations}
    rows = []
    for m in messages:
        if m.station is None:
            who = "📢 알림"
        elif m.station in by_station:
            who = f"{by_station[m.station].emoji} {by_station[m.station].animal}"
        else:
            who = m.station
        rows.append(
            {
                "id": m.id,
                "time": m.posted_at.astimezone(KST).strftime("%H:%M"),
                "who": who,
                "text": m.text,
                "kind": m.kind,
                "unread": unread.get(m.id, 0) if m.id is not None else 0,
            }
        )
    return rows


def _fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:g}" if isinstance(v, float) else str(v)


def _value_line(card: dict) -> str:
    return f"PM10 {_fmt(card['pm10'])} · PM2.5 {_fmt(card['pm25'])} ㎍/㎥ · 등급 {_fmt(card['khai_grade'])}"


def _time_line(card: dict) -> str:
    t = card["data_time"]
    return "측정 시각 " + (t.astimezone(KST).strftime("%Y-%m-%d %H:%M") if t else "-")


# ---------------------------------------------------------------- 화면
def _config_path() -> Path:
    env = os.environ.get("ZOO_CONFIG")
    if env:
        return Path(env)
    p = ROOT / "config.yaml"
    return p if p.exists() else ROOT / "config.example.yaml"


def render() -> None:
    import streamlit as st

    from src.config import load_config
    from src.store import open_store

    try:
        from src import demo
    except ImportError:
        demo = None

    cfg = load_config(_config_path())
    dialogue = Dialogue()

    st.set_page_config(page_title=cfg.service_name, page_icon="🐾")
    choice = st.sidebar.radio("데이터", ["실제 기록", "발표용 데이터"])
    is_demo = choice == "발표용 데이터"

    if is_demo and demo is not None:
        st.sidebar.markdown("**발표용 기능**")
        target = st.sidebar.selectbox("측정소", [s.name for s in cfg.stations])
        if st.sidebar.button("지연 만들기"):
            demo.inject_fault(cfg, "latency", target)
        if st.sidebar.button("값 지우기"):
            demo.inject_fault(cfg, "drop", target)
        if st.sidebar.button("측정 시각 멈추기"):
            demo.inject_fault(cfg, "freeze", target)
        if st.sidebar.button("하루 치 빠르게 재생"):
            demo.replay_day(cfg)

    if is_demo:
        st.warning(DEMO_WARNING)
    st.title(cfg.service_name)
    st.caption("측정소 동물들이 사는 동네")

    store = open_store(cfg, demo=is_demo)  # DATABASE_URL이 있으면 PostgreSQL (발표용은 늘 로컬)
    as_of = datetime.now(KST)
    if is_demo and demo is not None:
        as_of = demo.sim_now(store) or as_of  # 발표용 데이터는 재생한 마지막 시각이 '지금'
        st.caption("발표용 시각 " + as_of.strftime("%Y-%m-%d %H:%M"))

    cards = animal_cards(cfg, store, dialogue, as_of)
    cols = st.columns(3)
    for col, c in zip(cols, cards):
        with col:
            label = f"{c['animal']} {c['state_label']}".strip()
            st.html(animal_html(c["animal"], c["state"], label=label))  # 위젯과 같은 픽셀 그림·움직임
            st.markdown(f"**{c['animal']} ({c['station']})**" + (f" · {c['state_label']}" if c["state_label"] else ""))
            st.write(c["status_line"])
            st.caption(_value_line(c))
            st.caption(_time_line(c))

    st.divider()
    st.subheader("단톡방")
    st.caption("최근 메시지가 위에 옵니다")
    spans = _recent_spans(store, as_of)
    messages = store.messages(as_of - LOOKBACK, as_of)[-CHAT_LIMIT:]
    rows = chat_rows(cfg, messages, spans, as_of)[::-1]
    if not rows:
        st.caption("아직 메시지가 없어요")
    for r in rows:
        icon = "🏆 " if r["kind"] == "award" else ""
        badge = (
            f' <span style="background:#FFE812;color:#333;border-radius:8px;padding:0 6px;font-size:0.8em">{r["unread"]}</span>'
            if r["unread"]
            else ""
        )
        st.markdown(
            f'<span style="color:#888">{r["time"]}</span> <b>{who_html(cfg, r["who"])}</b> '
            f'{icon}{html.escape(r["text"])}{badge}',
            unsafe_allow_html=True,
        )

    st.divider()
    st.caption(FOOTER)


if __name__ == "__main__":
    render()
