"""describe_key_shape(): 키 모양만 설명하고 내용은 한 글자도 내보내지 않는지. 실제 API는 부르지 않습니다."""
import ast
import random
import string
import textwrap
from urllib.parse import quote

import pytest

from src.config import describe_key_shape
from tests.test_actions_api_check import WF, run_bash, step

_rng = random.Random(20261223)
_body = "".join(_rng.choice(string.ascii_letters + string.digits) for _ in range(83))
DECODED = _body[:20] + "+" + _body[20:40] + "/" + _body[40:60] + "+" + _body[60:] + "=="  # 88자 가짜 Decoding 키
ENCODED = quote(DECODED, safe="")  # 가짜 Encoding 키
assert len(DECODED) == 88 and "%" not in DECODED and 95 <= len(ENCODED) <= 110

CASES = {
    "decoding": (DECODED, ["길이 88", "% 없음", "따옴표 없음", "공백 없음"], "Decoding 키 모양"),
    "encoding": (ENCODED, [f"길이 {len(ENCODED)}", "% 있음", "따옴표 없음", "공백 없음"], "Encoding 키 모양"),
    "double_quoted": (f'"{DECODED}"', ["길이 90", "앞뒤 따옴표 있음"], "다름"),
    "single_quoted": (f"'{ENCODED}'", ["% 있음", "앞뒤 따옴표 있음"], "다름"),
    "one_quote": (f'"{DECODED}', ["길이 89", "한쪽에만 따옴표 있음"], "다름"),
    "outer_spaces": (f"  {DECODED}  ", ["길이 88", "공백 없음", "앞뒤 공백·줄바꿈 있음"], "Decoding 키 모양"),
    "trailing_newline": (f"{DECODED}\n", ["길이 88", "앞뒤 공백·줄바꿈 있음"], "Decoding 키 모양"),
    "inner_space": (DECODED[:44] + " " + DECODED[44:], ["길이 89", "안쪽 공백 있음"], "다름"),
    "inner_newline": (DECODED[:44] + "\n" + DECODED[44:], ["안쪽 줄바꿈 있음"], "다름"),
    "partial_copy": (DECODED[:40], ["길이 40", "% 없음"], "다름"),
}


def fragments(raw, n=4):
    """키에서 n글자 이상 이어진 조각 (공백·줄바꿈 낀 조각은 키 내용 판단에서 뺌)."""
    return {raw[i:i + n] for i in range(len(raw) - n + 1) if raw[i:i + n].strip() == raw[i:i + n]}


@pytest.mark.parametrize("name", CASES)
def test_shape_words_and_verdict(name):
    raw, words, verdict = CASES[name]
    out = describe_key_shape(raw)
    assert out.startswith("키 모양: ") and "\n" not in out
    for w in words:
        assert w in out, (w, out)
    assert out.endswith(verdict) or verdict in out.split("→")[1]


@pytest.mark.parametrize("name", CASES)
def test_no_key_fragment_in_output(name):
    raw = CASES[name][0]
    out = describe_key_shape(raw)
    for frag in fragments(raw) | fragments(DECODED) | fragments(ENCODED):
        assert frag not in out, f"키 조각 {frag!r}이 출력에 있음"


@pytest.mark.parametrize("raw", [None, "", "   ", "\n"])
def test_empty(raw):
    assert describe_key_shape(raw) == "키 모양: 비어 있음"


def _workflow_function():
    script = step("인증키")["run"]
    py = script.split("python3 - <<'PY'\n", 1)[1].split("\nPY", 1)[0]
    tree = ast.parse(textwrap.dedent(py))
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "describe_key_shape")


def _config_function():
    import inspect

    from src import secret_forms
    tree = ast.parse(inspect.getsource(secret_forms))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "describe_key_shape")
    body = fn.body[1:] if isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant) else fn.body
    return body


def test_workflow_copy_is_same_as_config():
    """워크플로 단계 속 판단이 src/secret_forms.py와 글자 단위(문서 문자열 제외)로 같은지."""
    wf_body = _workflow_function().body
    assert [ast.dump(n) for n in wf_body] == [ast.dump(n) for n in _config_function()]
    assert "print(describe_key_shape(raw))" in step("인증키")["run"]


@pytest.mark.parametrize("name", CASES)
def test_workflow_prints_same_line(name, tmp_path):
    """워크플로 단계를 실제로 돌려, 마지막 줄이 describe_key_shape()와 같고 키 조각이 없는지 (Windows·Linux)."""
    raw = CASES[name][0]
    r = run_bash(step("인증키")["run"], raw, tmp_path)
    assert r.returncode == 0, r.stderr
    *masks, shape = r.stdout.splitlines()
    assert shape == describe_key_shape(raw)
    assert all(m.startswith("::add-mask::") for m in masks)
    for frag in fragments(raw):
        assert frag not in shape


def test_actions_use_node24_majors():
    text = WF.read_text(encoding="utf-8")
    assert "actions/checkout@v7" in text and "actions/setup-python@v7" in text
    assert "@v4" not in text and "@v5" not in text
