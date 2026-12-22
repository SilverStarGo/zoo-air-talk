"""훅 공통 도구: 훅 입력 읽기, git commit 명령 알아보기. Windows와 Linux 모두에서 돕니다."""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Optional


def use_utf8_stdio() -> None:
    """표준 출력·오류를 UTF-8로 맞춥니다. Windows에서 파이프의 기본 인코딩은 cp949라
    한글 안내문이 깨진 글자로 전달되기 때문입니다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


use_utf8_stdio()


def read_hook_input() -> dict:
    """표준 입력의 훅 JSON을 읽습니다. 읽을 수 없으면 빈 dict."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except (ValueError, OSError, AttributeError):
        return {}
    return data if isinstance(data, dict) else {}


_SPLIT = re.compile(r"&&|\|\||;|\||\n")
_GIT_OPT_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def find_commit(command: str) -> Optional[dict]:
    """명령에 git commit이 있으면 {"cwd": -C 경로 또는 None, "all": -a 여부}를, 없으면 None."""
    for part in _SPLIT.split(command or ""):
        try:
            words = shlex.split(part, posix=True)
        except ValueError:
            words = part.split()
        while words and "=" in words[0] and not words[0].startswith("-"):  # FOO=bar git commit
            words = words[1:]
        if not words or Path(words[0]).name.lower() not in ("git", "git.exe"):
            continue
        i, cwd = 1, None
        while i < len(words) and words[i].startswith("-"):
            if words[i] in _GIT_OPT_WITH_VALUE and i + 1 < len(words):
                if words[i] == "-C":
                    cwd = words[i + 1]
                i += 2
            else:
                i += 1
        if i < len(words) and words[i] == "commit":
            rest = words[i + 1:]
            # -a, --all, 또는 -am 처럼 짧은 옵션을 붙여 쓴 경우 (--amend는 아님)
            stage_all = any(w == "--all" or (w.startswith("-") and not w.startswith("--") and "a" in w[1:])
                            for w in rest)
            return {"cwd": cwd, "all": stage_all}
    return None


def git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    # core.quotePath=false: 한글 파일 이름을 "\353..."처럼 따옴표로 감싸지 않고 그대로 받습니다.
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=str(cwd), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def repo_root(start: Path) -> Optional[Path]:
    r = git(["rev-parse", "--show-toplevel"], start)
    return Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def work_dir(hook: dict, commit: dict) -> Path:
    base = Path(hook.get("cwd") or ".")
    if commit.get("cwd"):
        p = Path(commit["cwd"])
        base = p if p.is_absolute() else base / p
    return base


def block(reason: str) -> None:
    """커밋을 막습니다. 이유는 표준 오류로 나가 Claude가 읽습니다 (종료 코드 2)."""
    print(reason, file=sys.stderr)
    sys.exit(2)
