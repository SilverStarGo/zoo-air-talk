"""비밀 값(에어코리아 인증키, DB 접속 문자열 비밀번호)이 글 속에 나타날 수 있는 모양과 키 모양 설명.

표준 라이브러리만 씁니다. 그래서 GitHub Actions에서 의존성을 설치하기 전에도 돌릴 수 있습니다:

    python3 -m src.secret_forms github-mask

이 명령은 GitHub Actions 안(GITHUB_ACTIONS=true)에서만 돌고, 환경변수 AIRKOREA_SERVICE_KEY와 DATABASE_URL의
모든 모양을 ::add-mask::로 등록합니다(이 줄들은 로그에 보이지 않음). 그다음 키 모양을 한 줄 출력합니다.
내 PC에서 돌리면 값이 화면에 찍히므로 거절합니다.
"""
from __future__ import annotations

import os
import re
import sys
from typing import Optional
from urllib.parse import quote, quote_plus, unquote, urlsplit

SERVICE_KEY_ENV = "AIRKOREA_SERVICE_KEY"


def key_variants(raw: Optional[str]) -> set[str]:
    """인증키가 글 속에 나타날 수 있는 모든 모양: 받은 그대로, 앞뒤 공백 없앤 것, Decoding 값,
    URL에 실릴 때의 인코딩 모양(quote, quote_plus, 소문자 %xx). 로그·오류에서 가릴 때 씁니다.
    (GitHub Actions도 Secret 원문만 가리므로, 워크플로가 이 값들을 ::add-mask::로 등록합니다.)"""
    if not raw:
        return set()
    out = {raw, raw.strip()}
    key = raw.strip()
    dec = unquote(key) if "%" in key else key
    out.add(dec)
    for enc in (quote(dec, safe=""), quote_plus(dec), quote(dec)):
        out.add(enc)
        out.add(re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), enc))
    return {v for v in out if v}


DATABASE_URL_ENV = "DATABASE_URL"


def database_url_secrets(url: Optional[str]) -> set[str]:
    """접속 문자열(postgresql://user:비밀번호@host:5432/db)의 비밀번호가 글 속에 나타날 수 있는 모양.
    URL에 든 그대로(%xx 인코딩), 되돌린 값, 다시 인코딩한 값(대소문자)을 돌려줍니다. 비밀번호가 없으면 빈 집합."""
    if not url:
        return set()
    try:
        password = urlsplit(url.strip()).password
    except ValueError:
        password = None
    if not password:
        return set()
    m = re.search(r"://[^:/@\s]*:([^@\s]+)@", url)
    raw = m.group(1) if m else password
    out = {raw, password, unquote(raw)}
    for enc in (quote(unquote(raw), safe=""), quote_plus(unquote(raw))):
        out.add(enc)
        out.add(re.sub(r"%[0-9A-F]{2}", lambda mm: mm.group(0).lower(), enc))
    return {v for v in out if v}


def describe_key_shape(raw: Optional[str]) -> str:
    """인증키의 '모양'만 한 줄로 설명합니다. 키 내용은 한 글자도 넣지 않습니다 (길이·있음/없음만).
    HTTP 403을 볼 때 Secret 값이 잘못 들어갔는지(따옴표, 공백, 일부만 복사) 가리는 데 씁니다.
    보통 Decoding 키는 88자이고 %가 없으며, Encoding 키는 약 100자이고 %가 있습니다.
    (.github/workflows/api-check.yml의 '인증키 확인과 가리기' 단계에 같은 판단이 있습니다. 바꿀 때 함께 바꾸세요.)"""
    if raw is None or not raw.strip():
        return "키 모양: 비어 있음"
    key = raw.strip()
    quotes = "'\""
    if len(key) >= 2 and key[0] in quotes and key[-1] in quotes:
        quote_note = "앞뒤 따옴표 있음"
    elif key[0] in quotes or key[-1] in quotes:
        quote_note = "한쪽에만 따옴표 있음"
    else:
        quote_note = "따옴표 없음"
    inner = []
    if any(c in key for c in " \t"):
        inner.append("안쪽 공백 있음")
    if any(c in key for c in "\r\n"):
        inner.append("안쪽 줄바꿈 있음")
    parts = [f"길이 {len(key)}", "% 있음" if "%" in key else "% 없음", quote_note]
    parts += inner or ["공백 없음"]
    if raw != key:
        parts.append("앞뒤 공백·줄바꿈 있음")
    clean = quote_note == "따옴표 없음" and not inner
    if clean and "%" not in key and len(key) == 88:
        verdict = "Decoding 키 모양"
    elif clean and "%" in key and 95 <= len(key) <= 110:
        verdict = "Encoding 키 모양"
    else:
        verdict = "보통 키 모양(Decoding 88자·% 없음, Encoding 약 100자·% 있음)과 다름"
    return "키 모양: " + ", ".join(parts) + " → " + verdict


POSTGRES_PREFIXES = ("postgresql://", "postgres://")


def github_mask_lines(env=None) -> tuple[list[str], list[str]]:
    """(::add-mask:: 줄들, 오류 줄들). 여러 줄 값은 add-mask가 받지 못하므로 뺍니다(공백 없앤 값은 들어감)."""
    env = os.environ if env is None else env
    errors = []
    key = env.get(SERVICE_KEY_ENV, "")
    url = env.get(DATABASE_URL_ENV, "")
    if not key.strip():
        errors.append(f"::error::{SERVICE_KEY_ENV} Secret이 비어 있습니다. 저장소 Settings > Secrets and variables > "
                      "Actions에서 등록해 주세요.")
    if not url.strip():
        errors.append("::error::SUPABASE_DB_URL Secret이 비어 있습니다. Supabase의 Connect > Session pooler 주소를 "
                      "등록해 주세요.")
    elif not url.strip().startswith(POSTGRES_PREFIXES):
        errors.append("::error::SUPABASE_DB_URL이 postgresql://로 시작하지 않습니다. Session pooler 주소 전체를 "
                      "등록해 주세요.")
    elif not database_url_secrets(url):
        errors.append("::error::SUPABASE_DB_URL에 비밀번호가 없습니다. [YOUR-PASSWORD] 자리에 DB 비밀번호를 넣어 "
                      "등록해 주세요.")
    values = key_variants(key) | database_url_secrets(url)
    if url.strip():
        values.add(url.strip())
    masks = [f"::add-mask::{v}" for v in sorted(values, key=len, reverse=True)
             if v and "\n" not in v and "\r" not in v]
    return masks, errors


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["github-mask"]:
        print("사용법: python3 -m src.secret_forms github-mask", file=sys.stderr)
        return 2
    if os.environ.get("GITHUB_ACTIONS") != "true":
        print("GitHub Actions 안에서만 씁니다 (값이 화면에 찍히지 않게).", file=sys.stderr)
        return 2
    masks, errors = github_mask_lines()
    for line in masks:  # 먼저 가리고
        print(line)
    sys.stdout.flush()
    for line in errors:
        print(line)
    if errors:
        return 1
    print(describe_key_shape(os.environ.get(SERVICE_KEY_ENV)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
