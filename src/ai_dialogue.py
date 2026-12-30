"""AI로 대사 다시 쓰기 (Groq의 openai/gpt-oss-120b, 무료 한도 안에서).

상태 판단과 "무슨 말을 할지"는 지금처럼 규칙과 dialogue.yaml이 정하고, AI는 같은 뜻을 새로운 말로 바꾸기만 합니다.
키가 없거나, 하루 횟수를 다 썼거나, 호출이 실패하거나, 답이 검사에 걸리면 원래 대사를 그대로 씁니다.
AI에 보내는 것은 동물 이름, 구 이름, 상태, 원래 대사, 최근 대화뿐입니다.

    python -m src.ai_dialogue      # 견본 대사 써 보기 (환경변수 GROQ_API_KEY 필요, 호출 4번)
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta
from typing import Optional

import requests

from src.models import KST, Message, State

log = logging.getLogger("zoo-air-talk")

KEY_ENV = "GROQ_API_KEY"
URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-120b"
DAILY_LIMIT = 60            # 무료 한도는 하루 100번 (2026-12-29 확인). 나머지는 시험할 때 씀
COUNT_KEY = "ai_calls"      # meta: "YYYY-MM-DD 부른 횟수" (KST)
MAX_TOKENS = 3000           # 무료 한도는 분당 8,000, 하루 200,000토큰
TIMEOUT_SEC = 20
MAX_LEN = 40                # 대사 한 줄의 글자 수
RECENT = 8                  # 같은 말을 피하려고 함께 보내는 최근 대화 수

PERSONA = {
    "곰": "느긋하고 무던하다. '음...' 하고 천천히 말한다. 말투 예: '음... 창문 좀 열어 둘까', '콜록... 오늘은 집에 있을래'",
    "토끼": "걱정이 많고 다정하다. 친구들을 챙긴다. 말투 예: '얘들아, 같이 걸을래?', '어떡해, 목이 따끔거려'",
    "여우": "장난기가 많고 능청스럽다. '음...'은 쓰지 않는다. 말투 예: '나만 두고 나가기 없기~', '누가 하늘에 재 뿌렸어?'",
}
MEANING = {
    State.AIR_OK: "공기가 좋음 또는 보통",
    State.AIR_BAD: "공기가 나쁨",
    State.MISSING: "측정값이 비어 있음(동물은 이것을 '밥이 안 왔다'고 말함). 공기가 어떤지는 모름",
    State.LATENCY: "데이터 응답이 느림. 공기 이야기는 하지 않음",
}
SYSTEM = """너는 '숨동네' 단톡방의 대사를 쓰는 작가다. 서울 공기 측정소에 사는 동물 친구들이 짧은 반말로 이야기한다.
받은 대사마다 '원래 대사'와 같은 뜻을 새로운 말로 바꿔 쓴다.
규칙:
- 한 줄에 5~30자. 자연스러운 한국어 구어체 반말. 동물의 성격을 살린다.
- 원래 대사와 상태에 없는 사실을 지어내지 않는다. 날씨, 기온, 비, 예보, 시간, 장소를 새로 말하지 않는다.
- 한국 사람이 단톡방에서 실제로 쓰는 말만 쓴다. 맞춤법이 틀리거나 뜻이 어색하면 더 쉬운 말로 고쳐 쓴다.
- 말투 예는 분위기만 참고하고 그대로 베끼지 않는다.
- 숫자, 영어, 이모지, 따옴표를 쓰지 않는다.
- 건강이나 약에 관한 조언을 하지 않는다.
- 최근 대화에 나온 표현을 되풀이하지 않는다.
- 대사가 여럿이면 순서대로 이어지는 대화처럼 써도 된다. 단, 서로의 공기 상태를 섞지 않는다."""

GOOD, BAD = r"맑|(?<!안 )(?<!안)좋(?!지 않)|상쾌|깨끗|산책|합격", r"나쁘|나빠|탁하|탁해|뿌예|뿌옇|콜록|마스크|먼지"
FORBIDDEN = {  # 상태와 반대되는 말
    State.AIR_OK: BAD,
    State.AIR_BAD: GOOD,
    State.MISSING: f"좋|{GOOD}|{BAD}",  # 공기를 모르므로 좋다, 나쁘다 모두 말하지 않음
    State.LATENCY: f"좋|{GOOD}|{BAD}",
}
NEVER = r"[0-9A-Za-z\"“”\n]|병원|약을|약 먹|환자|치료|안전하|날씨|기온|비가|비 와|눈이 와|예보"


def _forbidden(msg: Message) -> str:
    if msg.kind == "change":  # 상태가 아니라 방향을 봄 ("보통"이어도 아까보다 탁해질 수 있음)
        return BAD if "맑" in msg.text else GOOD
    return FORBIDDEN[msg.state]


def acceptable(text: str, msg: Message) -> bool:
    """AI가 쓴 대사를 올려도 되는지. 글자 수, 한글, 상태와 반대되는 말, 쓰지 않기로 한 말을 봅니다."""
    return (2 <= len(text) <= MAX_LEN and re.search(r"[가-힣]", text) is not None
            and not re.search(NEVER, text) and not re.search(_forbidden(msg), text))


def ask(items: list[dict], recent: list[str], key: str, http=requests) -> tuple[list[str], dict]:
    """(items와 같은 순서의 대사, 쓴 토큰 수). 실패하면 예외."""
    schema = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
              "required": ["lines"], "additionalProperties": False}
    resp = http.post(URL, timeout=TIMEOUT_SEC, headers={"Authorization": f"Bearer {key}"}, json={
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps({"최근 대화": recent, "바꿔 쓸 대사": items}, ensure_ascii=False)
             + f"\nlines에 바꿔 쓴 대사 {len(items)}개를 같은 순서로 넣는다. 동물 이름은 앞에 붙이지 않는다."},
        ],
        "reasoning_effort": "medium", "include_reasoning": False, "max_completion_tokens": MAX_TOKENS,
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "lines", "strict": True, "schema": schema}},
    })
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    body = resp.json()
    lines = json.loads(body["choices"][0]["message"]["content"])["lines"]
    if len(lines) != len(items):
        raise ValueError(f"대사 {len(items)}개가 필요한데 {len(lines)}개를 받음")
    return [" ".join(line.split()) for line in lines], body.get("usage") or {}


def _take_turn(store, now: datetime) -> bool:
    """오늘 횟수가 남았으면 하나 쓰고 True. 실패한 호출도 한도에 들 수 있어 부르기 전에 셉니다."""
    day = f"{now.astimezone(KST):%Y-%m-%d}"
    saved = (store.get_meta(COUNT_KEY) or "").split()
    used = int(saved[1]) if len(saved) == 2 and saved[0] == day else 0
    if used >= DAILY_LIMIT:
        return False
    store.set_meta(COUNT_KEY, f"{day} {used + 1}")
    return True


def rewrite(store, cfg, msgs: list[Message], now: datetime, key: Optional[str] = None, http=requests) -> None:
    """방금 올린 동물의 대사(msgs)를 AI가 쓴 말로 바꿉니다. 안 되면 아무것도 바꾸지 않습니다."""
    key = (key or os.environ.get(KEY_ENV) or "").strip()
    if not key or not msgs or not _take_turn(store, now):
        return
    animal = {s.name: s.animal for s in cfg.stations}
    ids = {m.id for m in msgs}
    recent = [f"{animal[m.station]}: {m.text}" for m in store.messages(now - timedelta(hours=12), now)
              if m.station in animal and m.id not in ids][-RECENT:]
    items = [{"동물": animal[m.station], "성격": PERSONA.get(animal[m.station], ""), "사는 곳": m.station,
              "상태": MEANING[m.state], "원래 대사": m.text} for m in msgs]
    try:
        lines, usage = ask(items, recent, key, http)
    except Exception as exc:  # 대사 때문에 수집이 실패로 끝나지 않게. 키가 섞일 수 있는 자세한 내용은 남기지 않음
        log.warning("AI 대사를 받지 못해 원래 대사를 씁니다: %s",
                    exc if type(exc) in (RuntimeError, ValueError) else type(exc).__name__)
        return
    kept = 0
    for msg, line in zip(msgs, lines):
        if acceptable(line, msg):
            store.set_message_text(msg.id, line)
            msg.text = line
        else:
            kept += 1
    log.info("AI 대사 %d개 중 %d개는 검사에 걸려 원래 대사를 씀 (토큰 %s)", len(msgs), kept, usage.get("total_tokens"))


def main() -> int:
    """상황마다 한 번씩 불러 원래 대사와 나란히 보여 줍니다. DB는 쓰지 않습니다. Actions에서는 요약 줄(::notice::)로 남깁니다."""
    key = (os.environ.get(KEY_ENV) or "").strip()
    if not key:
        print(f"환경변수 {KEY_ENV}가 없습니다.")
        return 1
    ok, bad, miss, slow = State.AIR_OK, State.AIR_BAD, State.MISSING, State.LATENCY
    samples = {
        "모두 좋음": [("곰", ok, "오늘 산책 각이다", "normal"), ("토끼", ok, "오늘 산책 각이다!", "normal"),
                  ("여우", ok, "오늘 산책 각이다~", "normal")],
        "나쁨": [("곰", bad, "콜록... 여기 공기 별로야", "normal"), ("토끼", bad, "얘들아 큰일이야, 공기가 나빠졌어!", "normal"),
               ("여우", bad, "콜록, 여기 공기 별로야", "normal")],
        "섞임": [("곰", miss, "오늘 내 밥(데이터) 어디 갔어?", "normal"), ("토끼", ok, "오늘 산책 각이다!", "normal"),
               ("여우", slow, "입력 중... 은 아직 입력 중...", "normal")],
        "변화": [("곰", ok, "음... 아까보다 공기가 좀 탁해졌네", "change"), ("토끼", ok, "다행이다, 아까보다 맑아졌어", "change")],
    }
    prefix = "::notice::" if os.environ.get("GITHUB_ACTIONS") == "true" else ""
    failed = False
    for title, rows in samples.items():
        items = [{"동물": a, "성격": PERSONA[a], "상태": MEANING[s], "원래 대사": t} for a, s, t, _ in rows]
        try:
            lines, usage = ask(items, [], key)
        except Exception as exc:
            print(f"{prefix}[{title}] 실패: {exc if type(exc) in (RuntimeError, ValueError) else type(exc).__name__}")
            failed = True
            continue
        out = [f"{a}: {line}{'' if acceptable(line, Message(a, datetime.now(KST), s, t, k)) else ' (검사에 걸림)'}"
               for (a, s, t, k), line in zip(rows, lines)]
        print(f"{prefix}[{title}] " + " / ".join(out) + f" [토큰 {usage.get('total_tokens')}]")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
