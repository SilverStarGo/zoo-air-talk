import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from openpyxl import load_workbook

from src import report, summary
from src.models import KST, CallResult, Finding, Record, State
from src.store import Store

ROOT = Path(__file__).resolve().parent.parent
DAY = date(2026, 1, 15)
D0 = datetime(2026, 1, 15, tzinfo=KST)


def fill(store):
    """종로 24건(pm25 1..24 → 평균 12.5), 호출 4번 중 3번 성공."""
    store.upsert_records([
        Record("종로구", D0 + timedelta(hours=h), 30.0, float(h), 2) for h in range(1, 25)
    ])
    for i, ms in enumerate((100.0, 200.0, 600.0)):
        store.add_call(CallResult("종로구", D0 + timedelta(hours=i + 1), 200, ms, None, [{}]))
    store.add_call(CallResult("종로구", D0 + timedelta(hours=4), 500, 50.0, "HTTP 500", []))
    store.set_state("종로구", State.STALE, D0 + timedelta(hours=5))
    store.set_state("종로구", State.AIR_OK, D0 + timedelta(hours=6))
    store.add_findings([
        Finding("종로구", "stale", D0 + timedelta(hours=5), {"failed_calls": 1}),
        Finding("종로구", "missing", D0 + timedelta(hours=8), {"reason": "empty"}),
        Finding("종로구", "latency", D0 + timedelta(days=1), {}),  # 다음 날 것
    ])


def rows(ws):
    return [list(r) for r in ws.iter_rows(values_only=True)]


def check_footer(table):
    assert table[-1][0] == report.SOURCE
    assert all(v is None for v in table[-2])
    assert any(v is not None for v in table[-3])


@pytest.fixture
def store():
    s = Store()
    fill(s)
    yield s
    s.close()


def test_workbook_matches_records_and_summary(store, cfg, tmp_path):
    s = summary.daily(store, DAY, cfg)
    out = report.write_xlsx(s, summary.day_findings(store, DAY), tmp_path / "a" / "r.xlsx", cfg)
    wb = load_workbook(out)
    assert wb.sheetnames == ["요약", "이상 목록", "수상"]

    table = rows(wb["요약"])
    assert table[0] == report.SUMMARY_HEADER
    assert [r[0] for r in table[1:4]] == ["종로구", "강남구", "영등포구"]
    records = [r for r in store.records("종로구", D0, D0 + timedelta(days=1)) if r.data_time > D0]
    assert len(records) == s.stations["종로구"].record_count == 24
    mean = sum(r.pm25 for r in records) / len(records)
    assert table[1] == ["종로구", "곰", 4, 75, 300, 60, 1, 1, 0, mean]
    assert table[2] == ["강남구", "토끼", 0, None, None, 0, 0, 0, 0, None]
    check_footer(table)

    findings = rows(wb["이상 목록"])
    assert findings[0] == report.FINDING_HEADER
    assert findings[1][:3] == ["종로구", "갱신 정지", "2026-01-15 05:00:00"]
    assert json.loads(findings[1][3]) == {"failed_calls": 1}
    assert findings[2][1] == "결측"
    assert len(findings) == 5  # 머리줄, 2건, 빈 줄, 출처
    check_footer(findings)

    awards = rows(wb["수상"])
    assert awards[0] == report.AWARD_HEADER
    assert [(r[0], r[1], r[2]) for r in awards[1:4]] == [
        (a.name, ", ".join(a.stations), a.value) for a in summary.awards(s)
    ]
    check_footer(awards)


def test_empty_day(cfg, tmp_path):
    s = Store()
    out = report.write_xlsx(summary.daily(s, DAY, cfg), [], tmp_path / "e.xlsx", cfg)
    wb = load_workbook(out)
    for name in ("이상 목록", "수상"):
        table = rows(wb[name])
        assert len(table) == 3 and table[-1][0] == report.SOURCE


def make_config(tmp_path):
    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["db_path"] = str(tmp_path / "real.db")
    data["demo_db_path"] = str(tmp_path / "demo.db")
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_cli_reads_demo_db_and_uses_default_name(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    s = Store(tmp_path / "demo.db")
    fill(s)
    s.close()
    monkeypatch.chdir(tmp_path)
    assert report.main(["--date", "2026-01-15", "--config", str(config), "--demo"]) == 0
    wb = load_workbook(tmp_path / "data" / "report_2026-01-15.xlsx")
    assert rows(wb["요약"])[1][2] == 4


def test_cli_missing_db(tmp_path, capsys):
    config = make_config(tmp_path)
    assert report.main(["--config", str(config), "--out", str(tmp_path / "x.xlsx")]) == 1
    assert not (tmp_path / "real.db").exists()
    assert "DB 파일이 없습니다" in capsys.readouterr().err
