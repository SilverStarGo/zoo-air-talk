"""PreToolUse(Bash) 훅: git commit에 비밀 정보가 섞이면 막습니다.

막는 것
- 커밋될 파일 이름: .env, .env.*, *.env (단, .env.example 같은 예시 파일은 허용), *.db, *.sqlite, *.key, *.pem
- 커밋될 변경에 새로 들어간 줄: serviceKey= 뒤의 긴 값, 인증키처럼 보이는 긴 글자
찾은 값은 출력하지 않고 파일 이름과 줄 번호만 알려 줍니다.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import block, find_commit, git, read_hook_input, repo_root, work_dir  # noqa: E402

BLOCKED_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".key", ".pem")
ENV_EXAMPLES = (".env.example", ".env.sample", ".env.template")

SERVICE_KEY = re.compile(r"service_?key\s*[=:]\s*[\"']?[A-Za-z0-9%+/=_-]{20,}", re.IGNORECASE)
# 공공데이터포털 키 같은 긴 base64·퍼센트 인코딩 글자 (Decoding 88자, Encoding 100자 안팎)
LONG_TOKEN = re.compile(r"(?<![A-Za-z0-9+/%=_-])[A-Za-z0-9+/%=_-]{60,}(?![A-Za-z0-9+/%=_-])")
HEX_ONLY = re.compile(r"[0-9a-fA-F]+")  # sha256 같은 확인값은 허용


def blocked_name(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    if name in ENV_EXAMPLES:
        return False
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):
        return True
    return name.endswith(BLOCKED_SUFFIXES)


def looks_like_key(line: str) -> bool:
    if SERVICE_KEY.search(line):
        return True
    for m in LONG_TOKEN.finditer(line):
        token = m.group(0)
        if HEX_ONLY.fullmatch(token):
            continue
        # 글자·숫자가 섞이고, 대문자와 소문자가 모두 있어야 키로 봅니다 (긴 줄표나 경로 오탐 줄이기)
        if (re.search(r"[A-Z]", token) and re.search(r"[a-z]", token) and re.search(r"[0-9]", token)):
            return True
    return False


def added_lines(diff: str):
    """diff에서 새로 들어간 줄을 (파일, 줄 번호, 내용)으로 돌려줍니다."""
    path, line_no = None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            path = None if target == "/dev/null" else target[2:] if target.startswith("b/") else target
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            line_no = int(m.group(1)) if m else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            yield path, line_no, raw[1:]
            line_no += 1
        elif not raw.startswith("-"):
            line_no += 1


def check(root: Path, include_unstaged: bool) -> list[str]:
    problems: list[str] = []
    names = git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"], root).stdout.splitlines()
    diff = git(["diff", "--cached", "-U0", "--no-color", "--no-ext-diff"], root).stdout
    if include_unstaged:  # git commit -a 는 추적 중인 파일의 변경도 함께 커밋함
        names += git(["diff", "--name-only", "--diff-filter=ACMR"], root).stdout.splitlines()
        diff += "\n" + git(["diff", "-U0", "--no-color", "--no-ext-diff"], root).stdout
    for name in sorted(set(n for n in names if n)):
        if blocked_name(name):
            problems.append(f"- 커밋하면 안 되는 파일: {name}")
    for path, line_no, text in added_lines(diff):
        if path and looks_like_key(text):
            problems.append(f"- 인증키처럼 보이는 값: {path} {line_no}번째 줄 (값은 표시하지 않음)")
    return problems


def main() -> int:
    hook = read_hook_input()
    command = (hook.get("tool_input") or {}).get("command", "")
    commit = find_commit(command)
    if commit is None:
        return 0
    root = repo_root(work_dir(hook, commit))
    if root is None:
        return 0
    problems = check(root, commit["all"])
    if problems:
        block("비밀 정보 차단 훅: 커밋을 막았습니다.\n" + "\n".join(problems)
              + "\n해당 파일을 커밋에서 빼거나(git restore --staged 파일), 값을 지운 뒤 다시 커밋하세요."
              + " 인증키는 환경변수 AIRKOREA_SERVICE_KEY로만 넣습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
