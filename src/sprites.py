"""동물 픽셀 그림(스프라이트)과 상태별 움직임.

그림 데이터와 "상태·프레임 번호 → 그릴 도형 목록" 계산만 둡니다. tkinter나 streamlit을 쓰지 않으므로
바탕화면 위젯(src/widget.py)과 나중의 Streamlit 화면이 같은 그림을 쓸 수 있고, 화면 없이 시험할 수 있습니다.

좌표는 '칸' 단위입니다. 그림 둘레에 위 PAD_TOP칸, 옆 PAD_SIDE칸, 아래 PAD_BOTTOM칸 여유를 두어
움직여도 잘리지 않습니다. 화면에서는 칸 하나를 CELL_PX 픽셀로 그립니다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.models import State

COLS, ROWS = 16, 18
CELL_PX = 7
PAD_TOP, PAD_SIDE, PAD_BOTTOM = 5, 3, 1
GRID_W = COLS + 2 * PAD_SIDE          # 22칸
GRID_H = PAD_TOP + ROWS + PAD_BOTTOM  # 24칸

SPRITES: dict[str, list[str]] = {
    "곰": [
        "................", "..oo........oo..", ".obbo......obbo.", ".obbboooooobbbo.",
        "..obbbbbbbbbbo..", ".obbbbbbbbbbbbo.", ".obbebbbbbbebbo.", ".obbbbbllbbbbbo.",
        ".obbbblooolbbbo.", "..obbbllllbbbo..", "...oobbbbbboo...", "..obbbbbbbbbbo..",
        ".obbbbllllbbbbo.", ".obbbllllllbbbo.", ".obbbllllllbbbo.", "..obbbllllbbbo..",
        "..obbo....obbo..", "..oooo....oooo..",
    ],
    "토끼": [
        "...oo.....oo....", "..owwo...owwo...", "..owpo...opwo...", "..owpo...opwo...",
        "..owpo...opwo...", "..owwooooowwo...", ".owwwwwwwwwwwo..", ".owwewwwwwewwo..",
        ".owwwwwppwwwwo..", "..owwwwwwwwwo...", "...oowwwwwoo....", "..owwwwwwwwwo...",
        ".owwwwllllwwwo..", ".owwwllllllwwoo.", ".owwwllllllwwoo.", "..owwwwllwwwwo..",
        "..owwo....owwo..", "..oooo....oooo..",
    ],
    "여우": [
        "................", "..o.........o...", ".ofo.......ofo..", ".offo.....offo..",
        ".offfoooooofffo.", "..offffffffffo..", ".offeffffffeffo.", ".owwffffffffwwo.",
        "..owwwwoowwwwo..", "...owwwwwwwwo...", "....oooooooo....", "...offwwwwffo...",
        "..offwwwwwwffo..", "..offwwwwwwffoo.", "..offfwwwwfffoff", "..offffffffffowo",
        "..offo....offo..", "..oooo....oooo..",
    ],
}

EYE = "#1a1a1a"
PALETTES: dict[str, dict[str, str]] = {
    "곰": {"o": "#3b2a20", "b": "#9a6440", "l": "#d9b08c", "e": EYE},
    "토끼": {"o": "#6b5e55", "w": "#f4f1ec", "l": "#ffffff", "p": "#f2a7b5", "e": EYE},
    "여우": {"o": "#3b2a20", "f": "#e07b39", "w": "#f8f1e8", "l": "#f8f1e8", "e": EYE},
}
BODY = {"곰": "b", "토끼": "w", "여우": "f"}  # 눈을 감을 때 'e' 칸을 칠할 몸 색

MASK = "#e9eef2"
MASK_STRAP = "#9aa7b0"
HUNGRY = "#a0522d"
TEXT = "#555555"

# 상태별 프레임 간격(ms). None은 아직 소식이 없을 때(움직이지 않음).
FRAME_MS: dict[Optional[State], int] = {
    State.AIR_OK: 250,
    State.LATENCY: 900,
    State.AIR_BAD: 160,
    State.MISSING: 600,
    State.STALE: 1000,
    None: 1000,
}
SHAKE = (0, -1, 1, 0)  # AIR_BAD 좌우 흔들기


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    color: str
    kind: str = "cell"  # cell(스프라이트 칸) / eye(감은 눈 줄) / mask / strap


@dataclass(frozen=True)
class Text:
    x: float
    y: float
    text: str
    color: str = TEXT


@dataclass
class Frame:
    rects: list[Rect] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)


def frame_ms(state: Optional[State]) -> int:
    return FRAME_MS.get(state, FRAME_MS[None])


def eyes(animal: str) -> list[tuple[int, int]]:
    """스프라이트 안의 눈 칸 (열, 줄)."""
    return [(x, y) for y, row in enumerate(SPRITES[animal]) for x, ch in enumerate(row) if ch == "e"]


def offset(state: Optional[State], n: int) -> tuple[int, int]:
    """상태와 프레임 번호에 따른 (가로, 세로) 이동 칸."""
    odd = n % 2 == 1
    if state == State.AIR_OK:
        return (0, -2 if odd else 0)
    if state == State.LATENCY:
        return (1 if odd else 0, 0)
    if state == State.AIR_BAD:
        return (SHAKE[n % 4], 0)
    if state == State.MISSING:
        return (0, 1 if odd else 0)
    return (0, 0)


def frame(animal: str, state: Optional[State], n: int) -> Frame:
    """그릴 도형 목록. 좌표는 여유 칸을 포함한 칸 단위(왼쪽 위가 0,0)."""
    if animal not in SPRITES:
        return Frame()
    sprite, pal = SPRITES[animal], PALETTES[animal]
    dx, dy = offset(state, n)
    ox, oy = PAD_SIDE + dx, PAD_TOP + dy
    closed = state in (State.STALE, State.LATENCY)
    body = pal[BODY[animal]]
    out = Frame()

    for y, row in enumerate(sprite):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            color = body if (ch == "e" and closed) else pal[ch]
            out.rects.append(Rect(ox + x, oy + y, 1, 1, color))

    eye_cells = eyes(animal)
    eye_row = eye_cells[0][1] if eye_cells else 6
    for ex, ey in eye_cells:
        if state == State.STALE:  # 감은 눈: 눈 위치에 2칸 너비 가로줄
            out.rects.append(Rect(ox + ex - 0.5, oy + ey + 0.4, 2, 0.3, EYE, "eye"))
        elif state == State.LATENCY:  # 반쯤 감은 눈: 눈 칸 아래쪽 반에 가로줄
            out.rects.append(Rect(ox + ex - 0.25, oy + ey + 0.5, 1.5, 0.4, EYE, "eye"))

    right = PAD_SIDE + COLS - 2  # 글자를 놓을 오른쪽 위 기준 열
    if state == State.AIR_OK:
        if n % 2 == 1:
            out.texts.append(Text(right + 1, 2, "♪"))
    elif state == State.LATENCY:
        out.texts.append(Text(right, 3, "." * (n % 3 + 1)))
    elif state == State.AIR_BAD:
        my = oy + eye_row + 1
        out.rects.append(Rect(ox + 5, my, 6, 2, MASK, "mask"))
        out.rects.append(Rect(ox + 2, my + 0.4, 3, 0.3, MASK_STRAP, "strap"))
        out.rects.append(Rect(ox + 11, my + 0.4, 3, 0.3, MASK_STRAP, "strap"))
        if n % 4 < 2:
            out.texts.append(Text(right, 2, "콜록"))
    elif state == State.MISSING:
        out.texts.append(Text(right, oy + 13, "꼬르륵", HUNGRY))
    elif state == State.STALE:
        k = n % 3
        out.texts.append(Text(right + k * 0.5, 3 - k, "Z" + "z" * k))
    return out
