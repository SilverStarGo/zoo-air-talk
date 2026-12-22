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


# ---------------------------------------------------------------- 창 (tkinter)
COLORS = {"bg": "#FFFDF5", "fg": "#333333", "muted": "#888888", "warn": "#B26A00", "sleep": "#5B6B8C"}


def run(cfg: Config, refresh_ms: int = REFRESH_MS) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.title(cfg.service_name)
    root.overrideredirect(True)         # 제목 표시줄 없는 작은 창
    root.attributes("-topmost", True)   # 항상 위
    root.configure(bg=COLORS["bg"], highlightthickness=1, highlightbackground="#DDDDDD")
    font = ("Malgun Gothic", 10)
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
    lines = [tk.Label(body, text="", font=font, bg=COLORS["bg"], fg=COLORS["fg"], anchor="w")
             for _ in cfg.stations]
    for lb in lines:
        lb.pack(fill="x")
    footer = tk.Label(root, text="", font=small, bg=COLORS["bg"], fg=COLORS["muted"], anchor="w")
    footer.pack(fill="x", padx=8, pady=(2, 6))

    # 끌어서 옮기기
    drag = {"x": 0, "y": 0}

    def start(e):
        drag["x"], drag["y"] = e.x_root - root.winfo_x(), e.y_root - root.winfo_y()

    def move(e):
        root.geometry(f"+{e.x_root - drag['x']}+{e.y_root - drag['y']}")

    for w in (root, top, title, body, footer, *lines):
        w.bind("<ButtonPress-1>", start, add="+")
        w.bind("<B1-Motion>", move, add="+")

    dialogue = Dialogue()
    db = _db_path(cfg)

    def refresh():
        view = widget_view(cfg, db, dialogue=dialogue)
        for i, lb in enumerate(lines):
            if view.notice == TRY_LATER or i >= len(view.rows):
                lb.configure(text=view.notice if i == 0 and view.notice else "", fg=COLORS["warn"])
                continue
            row = view.rows[i]
            color = COLORS["sleep"] if row.mood.startswith("💤") else COLORS["fg"]
            lb.configure(text=row.text(), fg=color)
        note = f" · {view.notice}" if view.notice == NO_DATA else ""
        footer.configure(text=f"읽은 시각 {view.updated}{note} · {SOURCE}")
        root.after(refresh_ms, refresh)

    refresh()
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
