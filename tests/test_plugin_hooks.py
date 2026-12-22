"""plugin/hooks의 두 훅 시험 (임시 git 저장소, 가짜 훅 입력 JSON)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "plugin" / "hooks"
SECRETS = HOOKS / "block_secrets.py"
PYTEST_HOOK = HOOKS / "pytest_before_commit.py"
FAKE_DECODED = "AbC+dEf/GhIjK+LmN0pQ==" * 4  # 실제 키가 아님 (88자)
FAKE_ENCODED = FAKE_DECODED.replace("+", "%2B").replace("/", "%2F").replace("=", "%3D")

spec = importlib.util.spec_from_file_location("hook_common", HOOKS / "_common.py")
common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(common)


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(r, "add", "a.py")
    git(r, "commit", "-q", "-m", "init")
    return r


def run_hook(script, repo, command, tool="Bash"):
    payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": str(repo),
               "tool_input": {"command": command}}
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    return subprocess.run([sys.executable, str(script)], input=json.dumps(payload), capture_output=True,
                          text=True, encoding="utf-8", cwd=repo, env=env, timeout=120)


# ---- git commit 알아보기 ----
@pytest.mark.parametrize("cmd,expected", [
    ('git commit -m "x"', {"cwd": None, "all": False}),
    ("git add . && git commit -am x", {"cwd": None, "all": True}),
    ("git -C sub -c user.email=a@b commit --all -m x", {"cwd": "sub", "all": True}),
    ("git commit --amend --no-edit", {"cwd": None, "all": False}),
    ("GIT_AUTHOR_NAME=x git commit -m y", {"cwd": None, "all": False}),
])
def test_find_commit(cmd, expected):
    assert common.find_commit(cmd) == expected


@pytest.mark.parametrize("cmd", ["git status", "git log --grep commit", "echo git commit", "ls", ""])
def test_not_a_commit(cmd):
    assert common.find_commit(cmd) is None


# ---- 비밀 정보 차단 ----
@pytest.mark.parametrize("name", [".env", ".env.local", "data/zoo.db", "secret.key", "x.sqlite"])
def test_blocks_secret_files(repo, name):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x\n", encoding="utf-8")
    git(repo, "add", "-f", name)
    r = run_hook(SECRETS, repo, "git commit -m add")
    assert r.returncode == 2
    assert name in r.stderr


@pytest.mark.parametrize("line", [
    f'SERVICE_KEY = "{FAKE_DECODED}"',
    f"url = 'https://apis.data.go.kr/x?serviceKey={FAKE_ENCODED}&a=1'",
    f"key: {FAKE_DECODED}",
])
def test_blocks_key_like_text_without_printing_it(repo, line):
    (repo / "b.py").write_text(f"{line}\n", encoding="utf-8")
    git(repo, "add", "b.py")
    r = run_hook(SECRETS, repo, "git commit -m b")
    assert r.returncode == 2
    assert "b.py 1번째 줄" in r.stderr
    assert FAKE_DECODED not in r.stderr and FAKE_ENCODED not in r.stderr and FAKE_DECODED[:16] not in r.stderr


def test_commit_all_checks_unstaged_tracked_changes(repo):
    (repo / "a.py").write_text(f'k = "{FAKE_DECODED}"\n', encoding="utf-8")
    assert run_hook(SECRETS, repo, "git commit -m x").returncode == 0  # 아직 staged 아님
    assert run_hook(SECRETS, repo, "git commit -am x").returncode == 2


@pytest.mark.parametrize("line", [
    "sha256 5dcd30c22ff47fb67c99571f4910b8432211c40bceec7d28665ab13649633d20",
    "# " + "-" * 80,
    "path = 'src/checks/latency_window_and_min_samples_and_sigma_config.py'",
    'export AIRKOREA_SERVICE_KEY="발급받은 키"',
])
def test_allows_normal_text(repo, line):
    (repo / "c.md").write_text(line + "\n", encoding="utf-8")
    (repo / ".env.example").write_text("AIRKOREA_SERVICE_KEY=\n", encoding="utf-8")
    git(repo, "add", "c.md", ".env.example")
    r = run_hook(SECRETS, repo, "git commit -m ok")
    assert r.returncode == 0, r.stderr


def test_secret_hook_ignores_other_commands(repo):
    (repo / ".env").write_text("x\n", encoding="utf-8")
    git(repo, "add", "-f", ".env")
    assert run_hook(SECRETS, repo, "git status").returncode == 0
    assert run_hook(SECRETS, repo, "git status", tool="Bash").stderr == ""


def test_secret_hook_outside_git_repo(tmp_path):
    assert run_hook(SECRETS, tmp_path, "git commit -m x").returncode == 0


def test_bad_hook_input_is_ignored():
    r = subprocess.run([sys.executable, str(SECRETS)], input="not json", capture_output=True, text=True)
    assert r.returncode == 0


# ---- 커밋 전 pytest ----
def make_py_project(repo, passing: bool):
    (repo / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text(
        f"def test_x():\n    assert {passing}\n", encoding="utf-8")


def test_pytest_hook_blocks_failing_tests(repo):
    make_py_project(repo, passing=False)
    r = run_hook(PYTEST_HOOK, repo, "git commit -m x")
    assert r.returncode == 2
    assert "시험이 실패" in r.stderr and "1 failed" in r.stderr


def test_pytest_hook_allows_passing_tests(repo):
    make_py_project(repo, passing=True)
    assert run_hook(PYTEST_HOOK, repo, "git commit -m x").returncode == 0


def test_pytest_hook_skips_non_commit_and_projects_without_tests(repo):
    make_py_project(repo, passing=False)
    assert run_hook(PYTEST_HOOK, repo, "git status").returncode == 0
    other = repo.parent / "other"
    other.mkdir()
    git(other, "init", "-q")
    assert run_hook(PYTEST_HOOK, other, "git commit -m x").returncode == 0


def test_pytest_hook_prefers_venv_python(repo):
    spec = importlib.util.spec_from_file_location("pyhook", PYTEST_HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.pick_python(repo) == sys.executable
    win = repo / ".venv" / "Scripts" / "python.exe"
    win.parent.mkdir(parents=True)
    win.write_text("", encoding="utf-8")
    assert mod.pick_python(repo) == str(win)
    win.unlink()
    posix = repo / ".venv" / "bin" / "python"
    posix.parent.mkdir(parents=True)
    posix.write_text("", encoding="utf-8")
    assert mod.pick_python(repo) == str(posix)


def test_hooks_json_points_to_existing_scripts():
    data = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))
    entries = data["hooks"]["PreToolUse"]
    commands = [h["command"] for e in entries if e["matcher"] == "Bash" for h in e["hooks"]]
    for script in ("block_secrets.py", "pytest_before_commit.py"):
        assert any(f"${{CLAUDE_PLUGIN_ROOT}}/hooks/{script}" in c for c in commands)
        assert (HOOKS / script).exists()


# ---- Windows 인코딩 (cp949) ----
def run_cp949(args, repo, stdin=""):
    """Windows처럼 표준 입출력 기본 인코딩이 cp949인 하위 프로세스로 실행하고 bytes로 받습니다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_") and k not in ("PYTHONUTF8",)}
    env["PYTHONIOENCODING"] = "cp949"
    return subprocess.run([sys.executable, *args], input=stdin.encode("utf-8"), capture_output=True,
                          cwd=repo, env=env, timeout=120)


def test_hook_message_is_utf8_even_when_console_is_cp949(repo):
    (repo / ".env").write_text("x\n", encoding="utf-8")
    git(repo, "add", "-f", ".env")
    payload = json.dumps({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git commit -m x"}})
    r = run_cp949([str(SECRETS)], repo, payload)
    assert r.returncode == 2
    assert "비밀 정보 차단 훅" in r.stderr.decode("utf-8")


def test_pytest_hook_message_is_utf8_even_when_console_is_cp949(repo):
    make_py_project(repo, passing=False)
    (repo / "tests" / "test_x.py").write_text("def test_한글():\n    assert False, '실패 이유'\n", encoding="utf-8")
    payload = json.dumps({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git commit -m x"}})
    r = run_cp949([str(PYTEST_HOOK)], repo, payload)
    assert r.returncode == 2
    text = r.stderr.decode("utf-8")
    assert "시험이 실패" in text and "test_한글" in text


@pytest.mark.parametrize("name", ["데이터/수집.db", "비밀.env", "키 파일.key"])
def test_blocks_secret_files_with_korean_names(repo, name):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x\n", encoding="utf-8")
    git(repo, "add", "-f", name)
    r = run_hook(SECRETS, repo, "git commit -m add")
    assert r.returncode == 2 and name in r.stderr


def test_blocks_key_in_korean_named_file(repo):
    (repo / "설정.py").write_text(f'k = "{FAKE_DECODED}"\n', encoding="utf-8")
    git(repo, "add", "설정.py")
    r = run_hook(SECRETS, repo, "git commit -m x")
    assert r.returncode == 2 and "설정.py 1번째 줄" in r.stderr
