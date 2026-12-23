"""하루 통계 엑셀 보고서.

사용법: python -m src.report [--date 2026-12-22] [--config 경로] [--demo] [--out 경로]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Font

from src import summary as summary_mod
from src.config import load_config
from src.models import KST, Finding
from src.store import is_postgres_url, open_store

SOURCE = "출처: 한국환경공단 에어코리아 (통계는 직접 계산한 값)"
KIND_NAMES = {"stale": "갱신 정지", "missing": "결측", "latency": "응답 지연"}

SUMMARY_HEADER = [
    "측정소", "동물", "호출 수", "정상 비율(%)", "평균 응답 시간(ms)", "갱신 정지 시간(분)",
    "갱신 정지 판정", "결측 판정", "응답 지연 판정", "초미세먼지 평균(직접 계산)",
]
FINDING_HEADER = ["측정소", "점검 종류", "판정 시각", "근거"]
AWARD_HEADER = ["상", "측정소", "근거 수치", "비고"]


def _sheet(ws, header: list[str], rows: list[list], widths: list[int]) -> None:
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, float):
                cell.number_format = "0.0"  # 보이는 자리만 줄이고, 저장된 값은 그대로 둡니다
    # 마지막 줄 다음에 빈 줄 하나를 두고 출처를 적습니다.
    ws.cell(row=ws.max_row + 2, column=1, value=SOURCE)
    for i, width in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = width


def write_xlsx(summary, findings: list[Finding], path: str | Path, cfg) -> Path:
    """summary와 이상 목록을 엑셀 파일로 씁니다."""
    summary_rows = [
        [
            d.station,
            cfg.station(d.station).animal,
            d.calls,
            None if d.ok_ratio is None else round(d.ok_ratio * 100, 1),
            d.mean_elapsed_ms,
            d.stale_minutes,
            d.finding_counts["stale"],
            d.finding_counts["missing"],
            d.finding_counts["latency"],
            d.pm25_mean,
        ]
        for d in summary.stations.values()
    ]
    finding_rows = [
        [
            f.station,
            KIND_NAMES[f.kind],
            f.judged_at.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S"),
            json.dumps(f.evidence, ensure_ascii=False),
        ]
        for f in findings
    ]
    award_rows = [
        [a.name, ", ".join(a.stations), a.value, a.note] for a in summary_mod.awards(summary)
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "요약"
    _sheet(ws, SUMMARY_HEADER, summary_rows, [12, 8, 9, 14, 20, 19, 15, 11, 15, 26])
    _sheet(wb.create_sheet("이상 목록"), FINDING_HEADER, finding_rows, [12, 12, 21, 80])
    _sheet(wb.create_sheet("수상"), AWARD_HEADER, award_rows, [16, 30, 12, 26])

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def _default_config() -> str:
    return "config.yaml" if Path("config.yaml").exists() else "config.example.yaml"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.report", description="하루 통계 엑셀 보고서")
    parser.add_argument("--date", type=date.fromisoformat, help="YYYY-MM-DD (기본: 어제)")
    parser.add_argument("--config", help="설정 파일 (기본: config.yaml, 없으면 config.example.yaml)")
    parser.add_argument("--demo", action="store_true", help="발표용 DB를 읽습니다")
    parser.add_argument("--out", help="저장할 파일 (기본: data/report_날짜.xlsx)")
    args = parser.parse_args(argv)

    cfg = load_config(args.config or _default_config())
    day = args.date or (datetime.now(KST).date() - timedelta(days=1))
    if args.demo or not is_postgres_url(os.environ.get("DATABASE_URL")):
        db_path = Path(cfg.demo_db_path if args.demo else cfg.db_path)
        if not db_path.exists():
            print(f"DB 파일이 없습니다: {db_path}", file=sys.stderr)
            return 1
    store = open_store(cfg, demo=args.demo)  # DATABASE_URL이 있으면 PostgreSQL (발표용은 늘 로컬)
    try:
        result = summary_mod.daily(store, day, cfg)
        findings = summary_mod.day_findings(store, day)
    finally:
        store.close()

    out = write_xlsx(result, findings, args.out or f"data/report_{day.isoformat()}.xlsx", cfg)
    print(f"보고서를 저장했습니다: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
