"""수집 DB(data/zoo.db)를 읽기만 해서 하루 장애를 세고 JSON으로 냅니다.

    python count_incidents.py --date 2026-12-22 [--db data/zoo.db]

- DB는 sqlite 읽기 전용(mode=ro)으로 엽니다. 파일이 없으면 만들지 않고 오류로 끝납니다.
- 날짜는 KST 기준입니다(저장된 시각이 +09:00).
- 종류
  - calls 테이블: 타임아웃, 연결 오류, HTTP 오류, API 오류 코드 (그 밖의 실패는 기타 오류)
  - findings 테이블: 결측, 갱신 정지, 응답 지연 (수집 바퀴마다 판정하므로 횟수는 '판정 횟수'입니다)
- 근거의 오류 문구에서 인증키는 가립니다.
- calls_by_runner: 실행기(calls.runner, 예: "Microsoft AS8075 …", 내 PC는 "local")마다 호출 수·실패 수·실패 종류.
  GitHub Actions 실행기 회사에 따라 접속이 갈리는지 볼 때 씁니다. runner 칸이 없는 예전 DB는 "(기록 없음)"으로 셉니다.
  (findings는 실행기를 모르므로 여기에 넣지 않습니다.)
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import OrderedDict
from datetime import date
from pathlib import Path

FINDING_KIND = {"missing": "결측", "stale": "갱신 정지", "latency": "응답 지연"}
CALL_KINDS = ("타임아웃", "연결 오류", "HTTP 오류", "API 오류 코드", "기타 오류")
KIND_ORDER = CALL_KINDS + tuple(FINDING_KIND.values())
EVIDENCE_SAMPLES = 2
EVIDENCE_LEN = 80

_KEY_PARAM = re.compile(r"(service_?key=)[^&\s'\"<>)]*", re.IGNORECASE)
_LONG_TOKEN = re.compile(r"[A-Za-z0-9+/%=_-]{40,}")


def mask(text: str) -> str:
    """오류 문구 속 인증키를 가립니다."""
    text = _KEY_PARAM.sub(r"\1***", text or "")
    return _LONG_TOKEN.sub("***", text)


def classify_call(status, error) -> str | None:
    """실패한 호출의 종류. 성공한 호출이면 None."""
    if status == 200 and not error:
        return None
    err = (error or "").strip()
    if err.startswith("타임아웃"):
        return "타임아웃"
    if err.startswith("연결 오류"):
        return "연결 오류"
    if status is not None and status != 200:
        return "HTTP 오류"
    if status == 200:
        return "API 오류 코드"  # HTTP 200인데 resultCode가 00이 아니거나 응답 형식이 다름
    return "기타 오류"  # 예: 인증키 환경변수가 없음


def open_readonly(db: Path) -> sqlite3.Connection:
    if not db.exists():
        raise FileNotFoundError(f"DB 파일이 없습니다: {db}")
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def count(db: Path, day: date) -> dict:
    prefix = day.isoformat()
    conn = open_readonly(db)
    try:
        has_runner = any(r[1] == "runner" for r in conn.execute("PRAGMA table_info(calls)"))
        runner_col = "runner" if has_runner else "NULL AS runner"
        calls = conn.execute(
            f"SELECT station, called_at, status_code, error, {runner_col} FROM calls WHERE substr(called_at, 1, 10) = ? "
            "ORDER BY called_at, id", (prefix,)).fetchall()
        findings = conn.execute(
            "SELECT station, kind, judged_at, evidence FROM findings WHERE substr(judged_at, 1, 10) = ? "
            "ORDER BY judged_at, id", (prefix,)).fetchall()
    finally:
        conn.close()

    calls_by_station: dict[str, int] = {}
    groups: dict[tuple[str, str], dict] = {}

    def add(station: str, kind: str, at: str, evidence: str) -> None:
        g = groups.setdefault((station, kind), {"count": 0, "first": at, "last": at, "evidence": []})
        g["count"] += 1
        g["last"] = at
        if evidence and len(g["evidence"]) < EVIDENCE_SAMPLES and evidence not in g["evidence"]:
            g["evidence"].append(evidence)

    by_runner: dict[str, dict] = {}
    for c in calls:
        calls_by_station[c["station"]] = calls_by_station.get(c["station"], 0) + 1
        kind = classify_call(c["status_code"], c["error"])
        r = by_runner.setdefault(mask(c["runner"] or "(기록 없음)"), {"calls": 0, "failed": 0, "kinds": {}})
        r["calls"] += 1
        if kind:
            r["failed"] += 1
            r["kinds"][kind] = r["kinds"].get(kind, 0) + 1
        if kind:
            add(c["station"], kind, c["called_at"], mask(c["error"] or f"HTTP {c['status_code']}")[:EVIDENCE_LEN])
    for f in findings:
        kind = FINDING_KIND.get(f["kind"])
        if kind:
            add(f["station"], kind, f["judged_at"], mask(f["evidence"] or "")[:EVIDENCE_LEN])

    def sort_key(item):
        (station, kind), _ = item
        return (station, KIND_ORDER.index(kind))

    incidents = [
        OrderedDict(
            date=prefix, station=station, kind=kind, count=g["count"],
            calls=calls_by_station.get(station, 0),
            first=g["first"][11:16], last=g["last"][11:16],
            evidence=" / ".join(g["evidence"]),
        )
        for (station, kind), g in sorted(groups.items(), key=sort_key)
    ]
    return OrderedDict(
        date=prefix,
        db=str(db),
        total_calls=len(calls),
        calls_by_station=calls_by_station,
        calls_by_runner={k: by_runner[k] for k in sorted(by_runner)},
        incidents=incidents,
        note="결측·갱신 정지·응답 지연의 횟수는 수집 바퀴마다(기본 15분) 한 판정 횟수이고, 호출 실패는 다시 부른 호출도 한 번씩 셉니다. 측정값과 통계는 한국환경공단 에어코리아 자료로 직접 계산한 값입니다.",
    )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="수집 DB를 읽기만 해서 하루 장애를 셉니다 (JSON 출력)")
    p.add_argument("--date", required=True, type=date.fromisoformat, help="YYYY-MM-DD (KST)")
    p.add_argument("--db", default="data/zoo.db", help="수집 DB 경로 (기본 data/zoo.db)")
    args = p.parse_args(argv)
    try:
        result = count(Path(args.db), args.date)
    except (FileNotFoundError, sqlite3.Error) as exc:
        sys.stderr.buffer.write((json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n").encode("utf-8"))
        return 1
    # Windows(cp949)에서도 한글이 깨지지 않게 stdout·stderr 모두 UTF-8 bytes로 씁니다.
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
