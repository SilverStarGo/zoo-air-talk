"""GitHub Actions API 접속 시험 워크플로와 인증키 가리기 시험. 실제 API는 부르지 않습니다."""
import logging
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, quote_plus

import pytest
import requests
import yaml

from src import collector
from src.config import key_variants

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows" / "api-check.yml"
FAKE_DECODED = "FAKEkey+abc/def=="  # 가짜 키 (+, /, = 가 들어 있어 인코딩 모양이 여러 가지)
FAKE_ENCODED = quote(FAKE_DECODED, safe="")
FAKE_ENCODED_LOWER = re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), FAKE_ENCODED)


def workflow():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))


def steps():
    return workflow()["jobs"]["api-check"]["steps"]


def step(name_part):
    return next(s for s in steps() if name_part in s.get("name", ""))


# ---- 워크플로 모양 ----
def test_manual_trigger_only():
    on = workflow()[True]  # YAML 1.1에서 'on'은 True로 읽힘
    assert list(on) == ["workflow_dispatch"]  # schedule, push 등 다른 트리거 없음
    assert on["workflow_dispatch"] is None  # 입력값도 없음


def test_permissions_runner_python_and_key_env():
    wf = workflow()
    assert wf["permissions"] == {"contents": "read"}
    job = wf["jobs"]["api-check"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["env"] == {"AIRKOREA_SERVICE_KEY": "${{ secrets.AIRKOREA_SERVICE_KEY }}"}
    py = next(s for s in steps() if s.get("uses", "").startswith("actions/setup-python"))
    assert py["with"]["python-version"] == "3.12"
    runs = [s.get("run", "") for s in steps()]
    assert "pip install -r requirements.txt" in runs
    assert "python -m src.collector --once" in runs


def test_mask_step_runs_first_and_nothing_is_saved():
    names = [s.get("name") or s.get("uses") for s in steps()]
    assert names[0] == "인증키 확인과 가리기"
    text = WF.read_text(encoding="utf-8")
    assert "upload-artifact" not in text and "git push" not in text and "git commit" not in text
    assert "zoo.db" not in "\n".join(s.get("run", "") for s in steps())


def run_bash(script, key, tmp_path):
    """워크플로의 run 글을 실제 bash로 돌립니다.
    - 스크립트 속 python3은 지금 pytest를 돌리는 파이썬(sys.executable)으로 바꿉니다.
      (Windows Git Bash의 python3은 Microsoft Store 바로가기라 실행되지 않음. 워크플로 자체는 ubuntu에서만 돎)
    - 스크립트는 UTF-8 파일로 넘기고, 출력도 UTF-8로 읽습니다 (Windows 기본 cp949에서도 깨지지 않게)."""
    if shutil.which("bash") is None:
        pytest.skip("bash가 없어 워크플로 스크립트를 돌릴 수 없습니다")
    py = shlex.quote(Path(sys.executable).as_posix())
    script = re.sub(r"\bpython3\b", lambda _m: py, script)
    f = tmp_path / "step.sh"
    f.write_bytes(script.encode("utf-8"))
    env = {k: v for k, v in os.environ.items() if k != "AIRKOREA_SERVICE_KEY"}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if key is not None:
        env["AIRKOREA_SERVICE_KEY"] = key
    return subprocess.run(["bash", "-e", f.as_posix()], capture_output=True, encoding="utf-8", errors="replace",
                          env=env, timeout=30)


@pytest.mark.parametrize("key", [None, "", "   "])
def test_empty_key_fails_with_guide(key, tmp_path):
    r = run_bash(step("인증키")["run"], key, tmp_path)
    assert r.returncode == 1
    assert "::error::" in r.stdout and "Secrets and variables" in r.stdout
    assert "::add-mask::" not in r.stdout


@pytest.mark.parametrize("raw", [FAKE_DECODED, FAKE_ENCODED, FAKE_ENCODED_LOWER, f"  {FAKE_ENCODED}\n"])
def test_mask_step_registers_every_key_form(raw, tmp_path):
    """워크플로의 가리기 단계가 원문·Decoding·URL 인코딩 모양을 모두 ::add-mask::로 등록하고,
    그 목록이 코드의 key_variants()와 같은지 (두 곳이 어긋나지 않게)."""
    assert "python3 -" in step("인증키")["run"]  # 바꿔 끼울 자리가 있는지 (없으면 시험이 헛돎)
    r = run_bash(step("인증키")["run"], raw, tmp_path)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    *masks, shape = lines
    assert masks and all(line.startswith("::add-mask::") for line in masks)  # 키가 그냥 찍히는 줄 없음
    assert shape.startswith("키 모양: ")  # 마지막 줄은 키 모양 설명 (tests/test_key_shape.py에서 자세히)
    masked = {line[len("::add-mask::"):] for line in masks}
    want = {v for v in key_variants(raw) if "\n" not in v}
    assert masked >= want
    assert {FAKE_DECODED, quote_plus(FAKE_DECODED), FAKE_ENCODED, FAKE_ENCODED_LOWER} <= masked


# ---- 코드의 키 가리기 (PC 실행에도 해당) ----
def test_key_variants():
    v = key_variants(FAKE_ENCODED)
    assert {FAKE_ENCODED, FAKE_DECODED, quote_plus(FAKE_DECODED), FAKE_ENCODED_LOWER} <= v
    assert key_variants("") == set() and key_variants(None) == set()


def leak_forms():
    return [FAKE_DECODED, FAKE_ENCODED, FAKE_ENCODED_LOWER, quote_plus(FAKE_DECODED)]


def assert_no_key(text):
    for form in leak_forms():
        assert form not in text, f"키가 남음: {form!r}"


@pytest.fixture
def raising_get(monkeypatch):
    """requests.get이 키가 든 URL을 예외 메시지에 넣어 던지게 합니다 (실제 연결 없음)."""
    def get(url, params=None, timeout=None):
        # requests 예외는 보통 serviceKey=가 붙은 전체 URL을 담고, 키가 따로 붙는 경우도 가정
        full = f"{url}?serviceKey={quote_plus(params['serviceKey'])}&stationName=x"
        raise requests.exceptions.ConnectionError(
            f"Max retries exceeded with url: {full} (raw {params['serviceKey']}, enc {FAKE_ENCODED_LOWER})")
    monkeypatch.setattr(collector.requests, "get", get)


@pytest.mark.parametrize("raw", [FAKE_ENCODED, FAKE_ENCODED_LOWER, FAKE_DECODED])
def test_once_output_hides_key_on_exception(monkeypatch, capsys, raising_get, raw):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", raw)
    code = collector.main(["--once", "--config", str(ROOT / "config.example.yaml")])
    out = capsys.readouterr()
    assert code == 1
    assert out.out.count("[실패]") == 3 and "연결 오류" in out.out and "serviceKey=***" in out.out
    assert_no_key(out.out + out.err)


def test_collector_loop_hides_key_in_db_and_logs(monkeypatch, tmp_path, raising_get, caplog):
    """수집 반복(main.py)이 오류를 DB와 로그에 남길 때 키가 없는지."""
    from src.config import load_config
    from src.main import Runner
    from src.store import Store

    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", FAKE_ENCODED_LOWER)
    cfg = load_config(ROOT / "config.example.yaml")
    cfg.api = {**cfg.api, "retry_wait_sec": 0}  # 시험에서는 기다리지 않음
    db = tmp_path / "zoo.db"
    store = Store(db)
    store.init_schema()
    with caplog.at_level(logging.INFO):
        Runner(cfg, store).run_cycle()
    store.close()
    con = sqlite3.connect(db)
    dump = "\n".join(con.iterdump())
    con.close()
    assert "serviceKey=***" in dump
    assert_no_key(dump)
    con = sqlite3.connect(db)
    attempts = sorted(r[0] for r in con.execute("SELECT attempt FROM calls"))
    con.close()
    assert attempts == [1, 1, 1, 2, 2, 2]  # 연결 오류라 다시 부른 줄도 가려짐
    assert_no_key(caplog.text)


def test_log_filter_masks_message_and_traceback(monkeypatch):
    monkeypatch.setenv("AIRKOREA_SERVICE_KEY", FAKE_ENCODED)
    records = []

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    logger = logging.getLogger("zoo-mask-test")
    logger.propagate = False
    h = Keep()
    logger.addHandler(h)
    collector.install_log_masking(logger)
    try:
        try:
            raise RuntimeError(f"boom {FAKE_DECODED} url?serviceKey={FAKE_ENCODED}")
        except RuntimeError:
            logger.exception("실패 %s", FAKE_ENCODED_LOWER)
    finally:
        logger.removeHandler(h)
    assert records and "boom" in records[0] and "Traceback" in records[0]
    assert_no_key(records[0])


def test_main_installs_log_masking():
    src = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
    assert "install_log_masking()" in src
