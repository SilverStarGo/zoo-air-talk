"""바탕화면 위젯: 측정소 3곳의 상태를 작은 창으로 늘 띄워 둡니다.

    python -m src.widget           # 배포 화면의 /api/state를 읽음 (인터넷 필요, 비밀값 없음)
    python -m src.widget --local   # 내 PC의 수집 DB(cfg.db_path)를 읽기 전용(sqlite mode=ro)으로 읽음

- 수집하지 않고 1분마다 읽기만 합니다.
- 상태와 숫자는 화면(src/app.py)의 animal_cards()를 그대로 써서, 웹 화면과 같은 결과를 냅니다.
- tkinter는 Python 기본 모듈이고, 창을 띄우는 run() 안에서만 씁니다. 그래서 줄을 만드는
  함수(cloud_view, widget_view)는 화면이 없는 곳에서도 시험할 수 있습니다.
"""
from __future__ import annotations

import argparse
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import requests

from src.app import FACE, MOOD, NO_STATE_FACE, ROOT, _config_path, animal_cards
from src.config import Config, load_config
from src.dialogue import Dialogue
from src import sprites
from src.models import KST, State
from src.store import Store

STATE_URL = "https://zoo-air-talk.vercel.app/api/state"
REFRESH_MS = 60_000  # 1분
POLL_MS = 100        # 인터넷에서 다 받았는지 확인하는 간격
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
    stopped: Optional[str] = None  # 수집이 멈췄다는 안내 (배포 화면에서 읽을 때만)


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


def cloud_view(cfg: Config, as_of: Optional[datetime] = None, http=requests, timeout: float = 10) -> WidgetView:
    """배포 화면의 /api/state로 만든 줄. 인터넷이 끊겼거나 답이 이상하면 '잠시 후 다시'를 notice에 담습니다."""
    as_of = as_of or datetime.now(KST)
    view = WidgetView(updated=as_of.astimezone(KST).strftime("%H:%M"))
    try:
        resp = http.get(STATE_URL, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        by_station = {c["station"]: c for c in data["cards"]}
        rows = []
        for st in cfg.stations:  # 창의 줄 순서(설정 순서)에 맞춤
            c = by_station[st.name]
            state = None if c["state"] is None else State[c["state"]]
            t = None if c["data_time"] is None else datetime.fromisoformat(c["data_time"])
            rows.append(_row({"station": st.name, "animal": st.animal, "emoji": st.emoji, "state": state,
                              "face": FACE.get(state), "data_time": t, "pm25": c["pm25"]}))
        view.rows = rows
        view.stopped = data.get("stopped_notice")
    except Exception:  # noqa: BLE001  따로 도는 스레드에서 부르므로, 무슨 오류든 안내로 바꿔 돌려줌
        view.notice = TRY_LATER
    return view


# ---------------------------------------------------------------- 동물 그림 (픽셀 그림, src/sprites.py)
CANVAS_W = sprites.GRID_W * sprites.CELL_PX  # 154px
CANVAS_H = sprites.GRID_H * sprites.CELL_PX  # 168px


def draw_animal(canvas, animal: str, state, frame: int, cell: int = sprites.CELL_PX) -> None:
    """동물 한 마리를 그리는 단 하나의 자리. sprites.frame()이 정한 칸을 사각형으로, 글자를 글로 그립니다."""
    canvas.delete("all")
    f = sprites.frame(animal, state, frame)
    for r in f.rects:
        canvas.create_rectangle(r.x * cell, r.y * cell, (r.x + r.w) * cell, (r.y + r.h) * cell,
                                fill=r.color, width=0)
    for t in f.texts:
        canvas.create_text(t.x * cell, t.y * cell, text=t.text, fill=t.color, anchor="w",
                           font=("Malgun Gothic", 8, "bold"))


@dataclass
class Animator:
    """측정소별 지금 상태와 프레임 번호. 동물마다 자기 상태의 프레임 간격으로 따로 움직입니다.
    tkinter 없이 시험할 수 있습니다."""

    stations: list[str]
    animals: list[str]
    states: list = field(default_factory=list)
    frames: list = field(default_factory=list)

    def __post_init__(self):
        if not self.states:
            self.states = [None] * len(self.stations)
        if not self.frames:
            self.frames = [0] * len(self.stations)

    def set_states(self, view: WidgetView) -> None:
        """새로 읽은 결과로 상태만 바꿉니다. 프레임 번호는 이어집니다(움직임이 끊기지 않게).
        잠겨서 못 읽었으면(잠시 후 다시) 마지막 상태로 계속 움직입니다."""
        if view.notice == TRY_LATER:
            return
        by_station = {r.station: r.state for r in view.rows}
        self.states = [by_station.get(name) for name in self.stations]

    def step(self, i: int, canvas, draw=None) -> int:
        """i번째 동물의 한 프레임을 그리고, 다음 프레임까지 기다릴 ms를 돌려줍니다."""
        draw = draw or draw_animal
        draw(canvas, self.animals[i], self.states[i], self.frames[i])
        self.frames[i] += 1
        return sprites.frame_ms(self.states[i])


# ---------------------------------------------------------------- 창 (tkinter)
COLORS = {"bg": "#FFFDF5", "fg": "#333333", "muted": "#888888", "warn": "#B26A00", "sleep": "#5B6B8C"}


def run(cfg: Config, refresh_ms: int = REFRESH_MS, fetch: Optional[Callable[[], WidgetView]] = None) -> None:
    """fetch를 주면 그 함수로(인터넷이라 느릴 수 있어 따로 도는 스레드에서), 없으면 내 PC의 DB에서 읽습니다."""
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

    stopped = tk.Label(root, text="", font=small, bg=COLORS["bg"], fg=COLORS["warn"], anchor="w", justify="left",
                       wraplength=280)  # 수집이 멈췄을 때만 제목 아래에 붙임

    body = tk.Frame(root, bg=COLORS["bg"])
    body.pack(fill="x", padx=8)
    canvases, names, details = [], [], []
    for st in cfg.stations:  # 측정소마다 한 줄: [동물 캔버스] [이름·모습 / 측정 시각·PM2.5]
        row = tk.Frame(body, bg=COLORS["bg"])
        row.pack(fill="x", pady=2)
        cv = tk.Canvas(row, width=CANVAS_W, height=CANVAS_H, bg=COLORS["bg"], highlightthickness=0)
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

    def refresh():  # 1분마다: 새로 읽기
        if fetch is None:
            show(widget_view(cfg, db, dialogue=dialogue))
            return
        got: list[WidgetView] = []
        threading.Thread(target=lambda: got.append(fetch()), daemon=True).start()

        def wait():  # 받는 동안에도 동물이 계속 움직이게, 창은 기다리지 않고 가끔 확인만 함
            if got:
                show(got[0])
            else:
                root.after(POLL_MS, wait)

        root.after(POLL_MS, wait)

    def show(view):
        animator.set_states(view)
        if view.stopped:
            stopped.configure(text=f"⚠ {view.stopped}")
            stopped.pack(fill="x", padx=8, after=top)
        elif view.notice != TRY_LATER:  # 못 읽었을 때는 마지막 안내를 그대로 둠
            stopped.pack_forget()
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

    def tick(i):  # 동물마다 자기 상태의 간격으로 다시 그리기 (새로 읽지 않음)
        delay = animator.step(i, canvases[i])
        root.after(delay, lambda: tick(i))

    refresh()
    for i in range(len(canvases)):
        tick(i)
    root.geometry("-24-72")  # 오른쪽 아래. 끝에서 잰 거리라, 값이 나중에 와서 창이 넓어져도 화면 밖으로 안 나감
    root.mainloop()


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="측정소 3곳 상태를 바탕화면 위젯으로 보여 줍니다 (읽기만)")
    p.add_argument("--local", action="store_true", help="배포 화면 대신 내 PC의 수집 DB를 읽음")
    p.add_argument("--config", default=None, help="설정 파일 (기본: 화면과 같음)")
    args = p.parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else _config_path())
    run(cfg, fetch=None if args.local else lambda: cloud_view(cfg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
