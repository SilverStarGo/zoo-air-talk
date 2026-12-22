"""웹 화면(Streamlit)용 픽셀 그림: src/sprites.py의 계산을 SVG·HTML로 바꿉니다.

그림과 움직임은 sprites.frame()과 sprites.frame_ms()를 그대로 쓰므로 바탕화면 위젯과 같습니다.
움직임은 한 바퀴의 프레임을 가로로 이어 붙인 SVG 한 장을 CSS steps()로 한 칸씩 넘깁니다(JavaScript 없음).
SVG는 <img> data URI로 넣습니다. st.html이 인라인 <svg>를 지워서 그림이 사라지기 때문입니다.
streamlit을 import하지 않으므로 화면 없이 시험할 수 있습니다.
"""
from __future__ import annotations

import base64
import html
from typing import Optional

from src import sprites
from src.models import State

MAX_CYCLE = 12  # 한 바퀴 프레임 수를 찾을 때 볼 최대 길이
FONT = "'Malgun Gothic','Apple SD Gothic Neo',sans-serif"


def cycle_frames(animal: str, state: Optional[State]) -> int:
    """움직임 한 바퀴의 프레임 수. sprites.frame()이 처음으로 똑같이 되풀이되는 길이를 찾습니다.
    (예: AIR_OK 2, MISSING 2, STALE 3, AIR_BAD 4, LATENCY 6, 소식 없음 1)"""
    frames = [sprites.frame(animal, state, n) for n in range(2 * MAX_CYCLE)]
    for p in range(1, MAX_CYCLE + 1):
        if all(frames[n] == frames[n + p] for n in range(MAX_CYCLE)):
            return p
    return MAX_CYCLE


def cycle_ms(animal: str, state: Optional[State]) -> int:
    """한 바퀴 시간 = 프레임 수 × frame_ms(state)."""
    return cycle_frames(animal, state) * sprites.frame_ms(state)


def _num(v: float) -> str:
    return f"{v:g}"


def _frame_body(f: sprites.Frame, dx: float = 0) -> str:
    out = []
    for r in f.rects:
        out.append(f'<rect x="{_num(r.x + dx)}" y="{_num(r.y)}" width="{_num(r.w)}" height="{_num(r.h)}" '
                   f'fill="{r.color}" data-kind="{r.kind}"/>')
    for t in f.texts:
        out.append(f'<text x="{_num(t.x + dx)}" y="{_num(t.y)}" fill="{t.color}">{html.escape(t.text)}</text>')
    return "".join(out)


def _svg(body: str, vb: tuple[float, float, float, float], width: float, height: float, label: str) -> str:
    x, y, w, h = vb
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_num(x)} {_num(y)} {_num(w)} {_num(h)}" '
            f'width="{_num(width)}" height="{_num(height)}" shape-rendering="crispEdges" role="img" '
            f'aria-label="{html.escape(label)}" font-family="{FONT}" font-size="1.5" font-weight="bold" '
            f'dominant-baseline="central">{body}</svg>')


def strip_svg(animal: str, state: Optional[State], cell: int = sprites.CELL_PX) -> str:
    """한 바퀴의 프레임을 가로로 이어 붙인 SVG. 프레임 n은 가로 n × GRID_W칸 자리에 있습니다."""
    k = cycle_frames(animal, state)
    body = "".join(_frame_body(sprites.frame(animal, state, n), n * sprites.GRID_W) for n in range(k))
    W, H = sprites.GRID_W, sprites.GRID_H
    return _svg(body, (0, 0, k * W, H), k * W * cell, H * cell, animal)


def animal_html(animal: str, state: Optional[State], label: str = "", cell: int = sprites.CELL_PX) -> str:
    """카드에 넣을 움직이는 동물. st.html에 그대로 넣습니다."""
    k = cycle_frames(animal, state)
    w, h = sprites.GRID_W * cell, sprites.GRID_H * cell
    name = f"zat-k{k}-w{w}"
    anim = ""
    if k > 1:
        anim = f"animation:{name} {cycle_ms(animal, state)}ms steps({k}) infinite;"
    css = (f"@keyframes {name}{{from{{transform:translateX(0)}}to{{transform:translateX(-{k * w}px)}}}}"
           "@media (prefers-reduced-motion: reduce){.zat-strip{animation:none!important}}")
    return (f'<style>{css}</style>'
            f'<div class="zat-animal" title="{html.escape(label or animal)}" '
            f'style="width:{w}px;height:{h}px;overflow:hidden">'
            f'<div class="zat-strip" data-frames="{k}" style="width:{k * w}px;{anim}">'
            f'{_img(strip_svg(animal, state, cell), label or animal, k * w, h, "display:block")}</div></div>')


def icon_svg(animal: str, cell: float = 1.25) -> str:
    """단톡방용 작은 그림: 움직이지 않는 1장, 여유 칸 없이 동물만."""
    body = _frame_body(sprites.frame(animal, None, 0))
    vb = (sprites.PAD_SIDE, sprites.PAD_TOP, sprites.COLS, sprites.ROWS)
    return _svg(body, vb, sprites.COLS * cell, sprites.ROWS * cell, animal)


def _img(svg: str, alt: str, width: float, height: float, style: str) -> str:
    """SVG를 <img> data URI로. st.html은 인라인 <svg>를 지우므로 웹 화면에는 늘 이 방식으로 넣습니다."""
    data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return (f'<img src="data:image/svg+xml;base64,{data}" alt="{html.escape(alt)}" '
            f'width="{_num(width)}" height="{_num(height)}" style="{style};image-rendering:pixelated">')


def icon_img(animal: str, cell: float = 1.25) -> str:
    """icon_svg를 <img>로 (마크다운 안에 넣기 좋게)."""
    return _img(icon_svg(animal, cell), animal, sprites.COLS * cell, sprites.ROWS * cell, "vertical-align:middle")


def who_html(cfg, who: str) -> str:
    """단톡방 말한 사람 칸. '🐻 곰'처럼 동물이면 이모지를 작은 픽셀 그림으로 바꾸고,
    알림·상 발표처럼 동물이 아니면 그대로(이스케이프만) 둡니다."""
    for st in cfg.stations:
        if who == f"{st.emoji} {st.animal}" and st.animal in sprites.SPRITES:
            return f"{icon_img(st.animal)} {html.escape(st.animal)}"
    return html.escape(who)
