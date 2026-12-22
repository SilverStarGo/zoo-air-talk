"""픽셀 그림(src/sprites.py) 시험. 화면 없이 '그릴 도형 목록'만 봅니다."""
import pytest

from src import sprites
from src.models import State

ANIMALS = ["곰", "토끼", "여우"]
STATES = [None, *State]


def cells(f):
    return [r for r in f.rects if r.kind == "cell"]


def base(animal):
    return {(r.x, r.y): r.color for r in cells(sprites.frame(animal, None, 0))}


@pytest.mark.parametrize("animal", ANIMALS)
def test_sprites_are_16_by_18(animal):
    sp = sprites.SPRITES[animal]
    assert len(sp) == sprites.ROWS == 18
    assert all(len(row) == sprites.COLS == 16 for row in sp)
    assert len(sprites.eyes(animal)) == 2


@pytest.mark.parametrize("animal", ANIMALS)
def test_every_letter_has_a_color(animal):
    letters = set("".join(sprites.SPRITES[animal])) - {"."}
    assert letters <= set(sprites.PALETTES[animal])
    assert sprites.PALETTES[animal]["e"] == sprites.EYE == "#1a1a1a"
    assert sprites.BODY[animal] in sprites.PALETTES[animal]


def test_colors_match_spec():
    assert sprites.PALETTES["곰"] == {"o": "#3b2a20", "b": "#9a6440", "l": "#d9b08c", "e": "#1a1a1a"}
    assert sprites.PALETTES["토끼"]["p"] == "#f2a7b5" and sprites.PALETTES["토끼"]["l"] == "#ffffff"
    assert sprites.PALETTES["여우"]["f"] == "#e07b39"
    assert sprites.PALETTES["여우"]["w"] == sprites.PALETTES["여우"]["l"] == "#f8f1e8"


@pytest.mark.parametrize("state,ms", [
    (State.AIR_OK, 250), (State.LATENCY, 900), (State.AIR_BAD, 160),
    (State.MISSING, 600), (State.STALE, 1000), (None, 1000),
])
def test_frame_interval(state, ms):
    assert sprites.frame_ms(state) == ms


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("n", range(6))
def test_everything_stays_inside_the_canvas(animal, state, n):
    f = sprites.frame(animal, state, n)
    for r in f.rects:
        assert 0 <= r.x and r.x + r.w <= sprites.GRID_W
        assert 0 <= r.y and r.y + r.h <= sprites.GRID_H
    for t in f.texts:
        assert 0 <= t.x < sprites.GRID_W and 0 <= t.y < sprites.GRID_H
    assert len(cells(f)) == sum(ch != "." for row in sprites.SPRITES[animal] for ch in row)


def test_layout_has_padding():
    assert (sprites.GRID_W, sprites.GRID_H) == (22, 24)
    first = min(cells(sprites.frame("곰", None, 0)), key=lambda r: (r.y, r.x))
    assert (first.x, first.y) == (3 + 2, 5 + 1)  # 곰 둘째 줄 "..oo" → 여유 칸 뒤


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", [State.STALE, State.LATENCY])
def test_closed_eyes_leave_no_eye_cells(animal, state):
    for n in range(4):
        f = sprites.frame(animal, state, n)
        assert sprites.EYE not in {r.color for r in cells(f)}  # 'e' 칸은 몸 색으로
        lines = [r for r in f.rects if r.kind == "eye"]
        assert len(lines) == 2 and all(r.color == sprites.EYE and r.h < 1 for r in lines)
    body = sprites.PALETTES[animal][sprites.BODY[animal]]
    f = sprites.frame(animal, state, 0)
    colors = {(r.x, r.y): r.color for r in cells(f)}
    for ex, ey in sprites.eyes(animal):
        assert colors[(ex + 3, ey + 5)] == body


def test_stale_eye_line_is_two_cells_wide():
    lines = [r for r in sprites.frame("곰", State.STALE, 0).rects if r.kind == "eye"]
    assert all(r.w == 2 for r in lines)


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", [None, State.AIR_OK, State.AIR_BAD, State.MISSING])
def test_open_eyes_keep_eye_color(animal, state):
    f = sprites.frame(animal, state, 0)
    assert sum(r.color == sprites.EYE for r in cells(f)) == 2
    assert not [r for r in f.rects if r.kind == "eye"]


@pytest.mark.parametrize("animal", ANIMALS)
@pytest.mark.parametrize("state", STATES)
def test_mask_only_when_air_bad(animal, state):
    for n in range(4):
        kinds = {r.kind for r in sprites.frame(animal, state, n).rects}
        assert (("mask" in kinds) and ("strap" in kinds)) == (state == State.AIR_BAD)


@pytest.mark.parametrize("animal", ANIMALS)
def test_mask_is_one_row_below_eyes_cols_5_to_10(animal):
    f = sprites.frame(animal, State.AIR_BAD, 0)  # 흔들기 0
    mask = next(r for r in f.rects if r.kind == "mask")
    eye_row = sprites.eyes(animal)[0][1]
    assert (mask.x, mask.y, mask.w, mask.h, mask.color) == (3 + 5, 5 + eye_row + 1, 6, 2, "#e9eef2")
    straps = [r for r in f.rects if r.kind == "strap"]
    assert len(straps) == 2 and all(r.color == "#9aa7b0" for r in straps)
    assert straps[0].x + straps[0].w == mask.x and straps[1].x == mask.x + mask.w


def shift(animal, state, n):
    a, b = base(animal), {(r.x, r.y): r.color for r in cells(sprites.frame(animal, state, n))}
    (x0, y0), (x1, y1) = min(a), min(b)
    return (x1 - x0, y1 - y0)


def test_air_ok_jumps_and_sings():
    assert [shift("곰", State.AIR_OK, n) for n in range(4)] == [(0, 0), (0, -2), (0, 0), (0, -2)]
    assert [[t.text for t in sprites.frame("곰", State.AIR_OK, n).texts] for n in range(4)] == [[], ["♪"], [], ["♪"]]


def test_latency_creeps_with_dots():
    assert [shift("토끼", State.LATENCY, n) for n in range(4)] == [(0, 0), (1, 0), (0, 0), (1, 0)]
    assert [sprites.frame("토끼", State.LATENCY, n).texts[0].text for n in range(4)] == [".", "..", "...", "."]


def test_air_bad_shakes_and_coughs():
    assert [shift("여우", State.AIR_BAD, n) for n in range(4)] == [(0, 0), (-1, 0), (1, 0), (0, 0)]
    assert [[t.text for t in sprites.frame("여우", State.AIR_BAD, n).texts] for n in range(4)] == [
        ["콜록"], ["콜록"], [], []]


def test_missing_sinks_and_growls():
    assert [shift("곰", State.MISSING, n) for n in range(4)] == [(0, 0), (0, 1), (0, 0), (0, 1)]
    t = sprites.frame("곰", State.MISSING, 0).texts
    assert [(x.text, x.color) for x in t] == [("꼬르륵", "#a0522d")]


def test_stale_sleeps_with_rising_z():
    assert [shift("토끼", State.STALE, n) for n in range(3)] == [(0, 0)] * 3
    zs = [sprites.frame("토끼", State.STALE, n).texts[0] for n in range(4)]
    assert [z.text for z in zs] == ["Z", "Zz", "Zzz", "Z"]
    assert zs[0].y > zs[1].y > zs[2].y  # 조금씩 올라감


def test_unknown_animal_draws_nothing():
    f = sprites.frame("고양이", State.AIR_OK, 0)
    assert f.rects == [] and f.texts == []


def test_sprites_module_has_no_gui_imports():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(sprites))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
             for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                  if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"tkinter", "streamlit"}
