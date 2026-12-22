"""바탕화면 위젯: 측정소 3곳의 상태를 작은 창으로 늘 띄워 둡니다.

    python -m src.widget

- 수집하지 않고 수집 DB(cfg.db_path)를 읽기 전용(sqlite mode=ro)으로 1분마다 읽습니다.
- 상태와 숫자는 화면(src/app.py)의 animal_cards()를 그대로 써서, 웹 화면과 같은 결과를 냅니다.
- tkinter는 Python 기본 모듈이고, 창을 띄우는 run() 안에서만 씁니다. 그래서 줄을 만드는
  함수(widget_view)는 화면이 없는 곳에서도 시험할 수 있습니다.
"""
from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.app import MOOD, NO_STATE_FACE, ROOT, _config_path, animal_cards
from src.config import Config, load_config
from src.dialogue import Dialogue
from src.models import KST
from src.store import Store

REFRESH_MS = 60_000  # 1분
NO_DATA = "아직 기록 없음"
TRY_LATER = "잠시 후 다시"
SOURCE = "출처: 한국환경공단 에어코리아"


@dataclass
class WidgetRow:
    station: str
    animal: str     # "🐻 곰"
    mood: str       # "💤 잠듦"
    measured: str   # "12-22 11:00" 또는 "-"
    pm25: str       # "PM2.5 19" 또는 "PM2.5 -"
    state: Optional[object] = None  # State 또는 None (색 고르기용)

    def text(self) -> str:
        return f"{self.animal}  {self.mood}  {self.measured}  {self.pm25}"


@dataclass
class WidgetView:
    rows: list[WidgetRow] = field(default_factory=list)
    notice: Optional[str] = None  # NO_DATA / TRY_LATER / None
    updated: str = ""             # 위젯이 읽은 시각 "HH:MM"


def _db_path(cfg: Config) -> Path:
    p = Path(cfg.db_path)
    return p if p.is_absolute() else ROOT / p


def _fmt_pm(v) -> str:
    if v is None:
        return "-"
    return f"{v:g}" if isinstance(v, float) else str(v)


def _row(card: dict) -> WidgetRow:
    state = card["state"]
    mood = MOOD.get(state, "") if state is not None else "소식 없음"
    t = card["data_time"]
    return WidgetRow(
        station=card["station"],
        animal=f"{card['emoji']} {card['animal']}",
        mood=f"{card['face'] if state is not None else NO_STATE_FACE} {mood}",
        measured=t.astimezone(KST).strftime("%m-%d %H:%M") if t else "-",
        pm25=f"PM2.5 {_fmt_pm(card['pm25'])}",
        state=state,
    )


def widget_view(cfg: Config, db_path: Path | str, as_of: Optional[datetime] = None,
                dialogue: Optional[Dialogue] = None, timeout: float = 2.0) -> WidgetView:
    """위젯에 보여 줄 줄. DB가 없으면 '아직 기록 없음', 잠겨 있으면 '잠시 후 다시'를 notice에 담습니다."""
    as_of = as_of or datetime.now(KST)
    view = WidgetView(updated=as_of.astimezone(KST).strftime("%H:%M"))
    try:
        store = Store.open_readonly(db_path, timeout=timeout)
    except (FileNotFoundError, sqlite3.Error):
        view.notice = NO_DATA
        return view
    try:
        cards = animal_cards(cfg, store, dialogue or Dialogue(), as_of)
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        view.notice = NO_DATA if "no such table" in msg else TRY_LATER
        return view
    except sqlite3.DatabaseError:
        view.notice = TRY_LATER
        return view
    finally:
        store.close()
    view.rows = [_row(c) for c in cards]
    if all(c["state"] is None and c["data_time"] is None for c in cards):
        view.notice = NO_DATA
    return view


# ---------------------------------------------------------------- 동물 그림 (자리만)
ANIM_MS = 125        # 움직임 프레임 간격 (초당 8장). 1분 새로 읽기와 따로 돕니다.
CANVAS_SIZE = 56     # 동물 한 마리의 캔버스 크기(px)


def draw_animal(canvas, animal: str, state, frame: int, size: int = CANVAS_SIZE) -> None:
    """동물 한 마리를 그리는 단 하나의 자리입니다.

    animal: "곰" / "토끼" / "여우" (설정의 station.animal)
    state: State.STALE(잠듦), MISSING(배고픔), AIR_BAD(마스크·기침), LATENCY(느릿느릿),
           AIR_OK(뛰어놂), 또는 None(아직 소식 없음)
    frame: 0부터 1씩 늘어나는 프레임 번호 (ANIM_MS마다). 움직임은 이 값으로 정합니다.

    그림 방식(코드로 도형 그리기 / 픽셀 그림 넘기기)은 아직 정하지 않아 비워 둡니다.
    정해지면 이 함수만 채웁니다. 지금은 캔버스를 비우기만 합니다.
    """
    canvas.delete("all")


@dataclass
class Animator:
    """움직임 상태: 측정소별 지금 상태와 프레임 번호. tkinter 없이 시험할 수 있습니다."""

    stations: list[str]
    animals: list[str]
    states: list = field(default_factory=list)
    frame: int = 0

    def __post_init__(self):
        if not self.states:
            self.states = [None] * len(self.stations)

    def set_states(self, view: WidgetView) -> None:
        """새로 읽은 결과로 상태만 바꿉니다. 프레임 번호는 이어집니다(움직임이 끊기지 않게).
        잠겨서 못 읽었으면(잠시 후 다시) 마지막 상태로 계속 움직입니다."""
        if view.notice == TRY_LATER:
            return
        by_station = {r.station: r.state for r in view.rows}
        self.states = [by_station.get(name) for name in self.stations]

    def step(self, canvases, draw=None) -> None:
        """한 프레임: 캔버스마다 draw_animal을 부르고 프레임 번호를 하나 올립니다."""
        draw = draw or draw_animal
        for canvas, animal, state in zip(canvases, self.animals, self.states):
            draw(canvas, animal, state, self.frame)
        self.frame += 1


# ---------------------------------------------------------------- 창 (tkinter)
COLORS = {"bg": "#FFFDF5", "fg": "#333333", "muted": "#888888", "warn": "#B26A00", "sleep": "#5B6B8C"}


def run(cfg: Config, refresh_ms: int = REFRESH_MS, anim_ms: int = ANIM_MS) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title(cfg.service_name)
    root.overrideredirect(True)         # 제목 표시줄 없는 작은 창
    root.attributes("-topmost", True)   # 항상 위
    root.configure(bg=COLORS["bg"], highlightthickness=1, highlightbackground="#DDDDDD")
    font = ("Malgun Gothic", 9)
    small = ("Malgun Gothic", 8)

    top = tk.Frame(root, bg=COLORS["bg"])
    top.pack(fill="x", padx=8, pady=(6, 2))
    title = tk.Label(top, text=cfg.service_name, font=("Malgun Gothic", 9, "bold"), bg=COLORS["bg"],
                     fg=COLORS["fg"])
    title.pack(side="left")
    close = tk.Label(top, text="✕", font=font, bg=COLORS["bg"], fg=COLORS["muted"], cursor="hand2")
    close.pack(side="right")
    close.bind("<Button-1>", lambda _e: root.destroy())

    body = tk.Frame(root, bg=COLORS["bg"])
    body.pack(fill="x", padx=8)
    canvases, names, details = [], [], []
    for st in cfg.stations:  # 측정소마다 한 줄: [동물 캔버스] [이름·모습 / 측정 시각·PM2.5]
        row = tk.Frame(body, bg=COLORS["bg"])
        row.pack(fill="x", pady=2)
        cv = tk.Canvas(row, width=CANVAS_SIZE, height=CANVAS_SIZE, bg=COLORS["bg"], highlightthickness=0)
        cv.pack(side="left")
        text = tk.Frame(row, bg=COLORS["bg"])
        text.pack(side="left", fill="x", padx=(6, 0))
        name = tk.Label(text, text=f"{st.animal} ({st.name})", font=font, bg=COLORS["bg"], fg=COLORS["fg"],
                        anchor="w")
        name.pack(fill="x")
        detail = tk.Label(text, text="", font=small, bg=COLORS["bg"], fg=COLORS["muted"], anchor="w")
        detail.pack(fill="x")
        canvases.append(cv)
        names.append(name)
        details.append(detail)
    footer = tk.Label(root, text="", font=small, bg=COLORS["bg"], fg=COLORS["muted"], anchor="w")
    footer.pack(fill="x", padx=8, pady=(2, 6))

    # 끌어서 옮기기
    drag = {"x": 0, "y": 0}

    def start(e):
        drag["x"], drag["y"] = e.x_root - root.winfo_x(), e.y_root - root.winfo_y()

    def move(e):
        root.geometry(f"+{e.x_root - drag['x']}+{e.y_root - drag['y']}")

    for w in (root, top, title, body, footer, *canvases, *names, *details):
        w.bind("<ButtonPress-1>", start, add="+")
        w.bind("<B1-Motion>", move, add="+")

    dialogue = Dialogue()
    db = _db_path(cfg)
    animator = Animator([s.name for s in cfg.stations], [s.animal for s in cfg.stations])

    def refresh():  # 1분마다: DB 읽기
        view = widget_view(cfg, db, dialogue=dialogue)
        animator.set_states(view)
        for i, st in enumerate(cfg.stations):
            if view.notice == TRY_LATER or i >= len(view.rows):
                details[i].configure(text=view.notice if view.notice else "", fg=COLORS["warn"])
                continue
            row = view.rows[i]
            names[i].configure(text=f"{row.animal} · {row.mood.split(' ', 1)[-1]}",
                               fg=COLORS["sleep"] if row.mood.startswith("💤") else COLORS["fg"])
            details[i].configure(text=f"{row.measured} · {row.pm25}", fg=COLORS["muted"])
        note = f" · {view.notice}" if view.notice == NO_DATA else ""
        footer.configure(text=f"읽은 시각 {view.updated}{note} · {SOURCE}")
        root.after(refresh_ms, refresh)

    def tick():  # 짧은 간격: 다시 그리기 (DB는 읽지 않음)
        animator.step(canvases)
        root.after(anim_ms, tick)

    refresh()
    tick()
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{root.winfo_screenwidth() - w - 24}+{root.winfo_screenheight() - h - 72}")  # 오른쪽 아래
    root.mainloop()


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="측정소 3곳 상태를 바탕화면 위젯으로 보여 줍니다 (DB 읽기만)")
    p.add_argument("--config", default=None, help="설정 파일 (기본: 화면과 같음)")
    args = p.parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else _config_path())
    run(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
