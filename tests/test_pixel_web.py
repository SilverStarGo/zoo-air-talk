"""웹 화면용 픽셀 그림(src/pixel_web.py) 시험. streamlit 없이 SVG·HTML 글자만 봅니다."""
import base64
import re
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from src import pixel_web, sprites
from src.models import State

NS = "{http://www.w3.org/2000/svg}"
ANIMALS = ["곰", "토끼", "여우"]
STATES = [None, *State]


def parse(svg):
    root = ET.fromstring(svg)
    rects = [dict(r.attrib) for r in root.iter(NS + "rect")]
    texts = [(t.attrib, t.text) for t in root.iter(NS + "text")]
    return root, rects, texts


def frame_rects(rects, n):
    """가로로 이어 붙인 띠에서 n번째 프레임의 사각형만 (x를 프레임 기준으로 되돌림)."""
    out = []
    for r in rects:
        x = float(r["x"])
        if n * sprites.GRID_W <= x < (n + 1) * sprites.GRID_W:
            out.append((round(x - n * sprites.GRID_W, 3), float(r["y"]), r["fill"], r["data-kind"]))
    return out


@pytest.mark.parametrize("state,frames", [
    (State.AIR_OK, 2), (State.MISSING, 2), (State.STALE, 3), (State.AIR_BAD, 4), (State.LATENCY, 6), (None, 1),
])
@pytest.mark.parametrize("animal", ANIMALS)
def test_cycle_frames_and_time_follow_frame_ms(animal, state, frames):
    assert pixel_web.cycle_frames(animal, state) == frames
    assert pixel_web.cycle_ms(animal, state) == frames * sprites.frame_ms(state)
    html = pixel_web.animal_html(animal, state)
    assert f'data-frames="{frames}"' in html
    if frames > 1:
        assert f"{frames * sprites.frame_ms(state)}ms steps({frames}) infinite" in html
    else:
        assert "animation:" not in html.split("</style>")[1]  # 1장이면 움직이지 않음


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", STATES)
def test_every_frame_matches_sprites_frame(animal, state):
    """띠 안의 각 프레임이 sprites.frame()과 칸 하나까지 같음 → 위젯과 같은 그림."""
    _, rects, texts = parse(pixel_web.strip_svg(animal, state))
    k = pixel_web.cycle_frames(animal, state)
    total = 0
    for n in range(k):
        f = sprites.frame(animal, state, n)
        want = sorted((round(r.x, 3), r.y, r.color, r.kind) for r in f.rects)
        assert sorted(frame_rects(rects, n)) == want
        total += len(f.texts)
    assert len(texts) == total


def test_strip_size_and_animation_distance():
    root, _, _ = parse(pixel_web.strip_svg("곰", State.AIR_BAD))
    assert root.attrib["viewBox"] == "0 0 88 24"  # 4프레임 × 22칸, 24칸
    assert (root.attrib["width"], root.attrib["height"]) == ("616", "168")
    html = pixel_web.animal_html("곰", State.AIR_BAD)
    assert "width:154px;height:168px;overflow:hidden" in html
    assert "translateX(-616px)" in html
    assert "prefers-reduced-motion" in html


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", [State.STALE, State.LATENCY])
def test_closed_eyes_use_body_color(animal, state):
    _, rects, _ = parse(pixel_web.strip_svg(animal, state))
    cells = [r for r in rects if r["data-kind"] == "cell"]
    assert sprites.EYE not in {r["fill"] for r in cells}
    body = sprites.PALETTES[animal][sprites.BODY[animal]]
    ex, ey = sprites.eyes(animal)[0]
    at = {(float(r["x"]), float(r["y"])): r["fill"] for r in cells}
    assert at[(ex + sprites.PAD_SIDE, ey + sprites.PAD_TOP)] == body
    assert any(r["data-kind"] == "eye" and r["fill"] == sprites.EYE for r in rects)


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", STATES)
def test_mask_only_when_air_bad(animal, state):
    _, rects, _ = parse(pixel_web.strip_svg(animal, state))
    kinds = {r["data-kind"] for r in rects}
    assert ("mask" in kinds) == ("strap" in kinds) == (state == State.AIR_BAD)
    assert (sprites.MASK in {r["fill"] for r in rects}) == (state == State.AIR_BAD)


def test_texts_are_escaped_and_present():
    _, _, texts = parse(pixel_web.strip_svg("여우", State.AIR_BAD))
    assert [t for _, t in texts] == ["콜록", "콜록"]
    _, _, texts = parse(pixel_web.strip_svg("곰", State.MISSING))
    assert {(a["fill"], t) for a, t in texts} == {("#a0522d", "꼬르륵")}


@pytest.mark.parametrize("state", STATES)
def test_unknown_animal_is_empty(state):
    root, rects, texts = parse(pixel_web.strip_svg("고양이", state))
    assert rects == [] and texts == []
    assert pixel_web.cycle_frames("고양이", state) == 1
    assert "animation:" not in pixel_web.animal_html("고양이", state).split("</style>")[1]
    assert parse(pixel_web.icon_svg("고양이"))[1] == []


@pytest.mark.parametrize("animal", ANIMALS)
def test_icon_is_one_still_frame_without_padding(animal):
    root, rects, texts = parse(pixel_web.icon_svg(animal))
    assert root.attrib["viewBox"] == f"{sprites.PAD_SIDE} {sprites.PAD_TOP} 16 18"
    assert texts == []
    want = sorted((r.x, r.y, r.color) for r in sprites.frame(animal, None, 0).rects)
    assert sorted((float(r["x"]), float(r["y"]), r["fill"]) for r in rects) == want
    img = pixel_web.icon_img(animal)
    data = re.search(r'base64,([^"]+)"', img).group(1)
    assert base64.b64decode(data).decode("utf-8") == pixel_web.icon_svg(animal)
    assert f'alt="{animal}"' in img


def cfg():
    st = lambda name, animal, emoji: SimpleNamespace(name=name, animal=animal, emoji=emoji)  # noqa: E731
    return SimpleNamespace(stations=[st("종로구", "곰", "🐻"), st("강남구", "토끼", "🐰"), st("영등포구", "여우", "🦊")])


def test_who_html_replaces_only_animal_emoji():
    c = cfg()
    bear = pixel_web.who_html(c, "🐻 곰")
    assert bear.startswith("<img ") and bear.endswith(" 곰") and "🐻" not in bear
    assert pixel_web.who_html(c, "📢 알림") == "📢 알림"
    assert pixel_web.who_html(c, "🏆 시상") == "🏆 시상"
    assert pixel_web.who_html(c, "<b>x</b>") == "&lt;b&gt;x&lt;/b&gt;"
    assert pixel_web.who_html(c, "🐰 곰") == "🐰 곰"  # 이모지와 동물이 설정과 다르면 그대로


def test_no_streamlit_import():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(pixel_web))
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(m.split(".")[0] in {"streamlit", "tkinter"} for m in mods)


def embedded_svg(html):
    data = re.search(r'src="data:image/svg\+xml;base64,([^"]+)"', html).group(1)
    return base64.b64decode(data).decode("utf-8")


@pytest.mark.parametrize("animal", [*ANIMALS, "고양이"])
@pytest.mark.parametrize("state", STATES)
def test_animal_html_has_no_inline_svg(animal, state):
    """st.html은 인라인 <svg>를 지웁니다(PC에서 카드가 빈칸으로 나온 버그). 그림은 <img> data URI로만 넣습니다."""
    html = pixel_web.animal_html(animal, state, label=f"{animal} 상태")
    assert "<svg" not in html.lower()
    assert html.count("data:image/svg+xml;base64,") == 1
    assert embedded_svg(html) == pixel_web.strip_svg(animal, state)
    k = pixel_web.cycle_frames(animal, state)
    assert f'width="{k * 154}" height="168"' in html and "display:block" in html
    assert f'alt="{animal} 상태"' in html


def test_icon_img_has_no_inline_svg():
    assert "<svg" not in pixel_web.icon_img("곰").lower()
