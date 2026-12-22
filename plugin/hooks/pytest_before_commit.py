"""PreToolUse(Bash) 훅: git commit 전에 python -m pytest -q를 돌려, 실패하면 커밋을 막습니다.

- 저장소 맨 위에 pytest.ini, pyproject.toml, setup.cfg 중 하나와 tests/ 폴더가 있을 때만 돕니다.
- 저장소에 .venv가 있으면 그 Python(.venv/Scripts/python.exe 또는 .venv/bin/python)을 쓰고,
  없으면 이 훅을 실행한 Python을 씁니다.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import block, find_commit, read_hook_input, repo_root, work_dir  # noqa: E402

TIMEOUT_SEC = 540  # hooks.json의 timeout(600초)보다 짧게


def pick_python(root: Path) -> str:
    for candidate in (root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "bin" / "python"):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def has_tests(root: Path) -> bool:
    configured = any((root / n).exists() for n in ("pytest.ini", "pyproject.toml", "setup.cfg"))
    return configured and (root / "tests").is_dir()


def main() -> int:
    hook = read_hook_input()
    commit = find_commit((hook.get("tool_input") or {}).get("command", ""))
    if commit is None:
        return 0
    root = repo_root(work_dir(hook, commit))
    if root is None or not has_tests(root):
        return 0
    python = pick_python(root)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")  # pytest 출력도 UTF-8로 받기
    try:
        r = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=str(root),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=TIMEOUT_SEC, env=env)
    except subprocess.TimeoutExpired:
        block(f"커밋 전 pytest 훅: {TIMEOUT_SEC}초 안에 시험이 끝나지 않아 커밋을 막았습니다.")
    except OSError as exc:
        block(f"커밋 전 pytest 훅: Python을 실행하지 못했습니다 ({python}): {exc}")
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-25:])
        block("커밋 전 pytest 훅: 시험이 실패해서 커밋을 막았습니다. 고친 뒤 다시 커밋하세요.\n" + tail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
