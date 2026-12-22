"""에어코리아 API 호출과 응답 해석. 인증키는 로그·오류 문구에 남기지 않습니다."""
from __future__ import annotations

import argparse
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import quote, quote_plus

import requests

from src.config import Config, ConfigError, get_service_key, load_config
from src.models import KST, CallResult, Record

_KEY_PARAM = re.compile(r"(service_?key=)[^&\s'\"<>)]*", re.IGNORECASE)


def mask_secret(text: str, key: Optional[str] = None) -> str:
    """글 속의 인증키를 가립니다. serviceKey= 뒤 값과 (알고 있다면) 키 자체를 모두 지웁니다."""
    text = _KEY_PARAM.sub(r"\1***", str(text))
    if key:
        for variant in {key, quote(key, safe=""), quote_plus(key)}:
            if variant:
                text = text.replace(variant, "***")
    return text


def to_float(value) -> Optional[float]:
    """API의 숫자 글자를 숫자로. "-", "", None, 숫자가 아닌 글자는 None."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if text in ("", "-"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def to_int(value) -> Optional[int]:
    number = to_float(value)
    return None if number is None else int(number)


def parse_data_time(text: str) -> datetime:
    """"YYYY-MM-DD HH:MM" → KST datetime. "24:00"은 다음 날 00:00."""
    text = str(text).strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}) (\d{1,2}):(\d{2})", text)
    if not m:
        raise ValueError(f"측정 시각 형식이 맞지 않습니다: {text!r}")
    year, month, day, hour, minute = (int(g) for g in m.groups())
    extra_day = 0
    if hour == 24 and minute == 0:
        hour, extra_day = 0, 1
    base = datetime(year, month, day, hour, minute, tzinfo=KST)
    return base + timedelta(days=extra_day)


def parse_items(call: CallResult, call_id: Optional[int]) -> list[Record]:
    """호출 결과의 원본 항목을 Record 목록(오래된 순)으로. 측정 시각을 읽을 수 없는 항목은 건너뜁니다."""
    records: list[Record] = []
    for raw in call.items:
        try:
            data_time = parse_data_time(raw.get("dataTime"))
        except (ValueError, AttributeError, TypeError):
            continue
        records.append(
            Record(
                station=raw.get("stationName") or call.station,
                data_time=data_time,
                pm10=to_float(raw.get("pm10Value")),
                pm25=to_float(raw.get("pm25Value")),
                khai_grade=to_int(raw.get("khaiGrade")),
                call_id=call_id,
            )
        )
    records.sort(key=lambda r: r.data_time)
    return records


def _extract_items(body) -> list[dict]:
    items = body.get("items") if isinstance(body, dict) else None
    if not items:
        return []
    if isinstance(items, dict):  # {"item": [...]} 모양으로 오는 경우
        items = items.get("item") or []
    return [i for i in items if isinstance(i, dict)]


def fetch_station(cfg: Config, station: str, http=requests, now: Optional[datetime] = None) -> CallResult:
    """측정소 하나의 실시간 측정정보를 한 번 부릅니다. 실패해도 예외 없이 CallResult.error에 이유를 적습니다."""
    called_at = now or datetime.now(KST)

    def fail(status, elapsed, msg, key=None) -> CallResult:
        return CallResult(station, called_at, status, elapsed, mask_secret(msg, key), [])

    try:
        key = get_service_key()
    except ConfigError as exc:
        return fail(None, None, str(exc))

    api = cfg.api
    params = {
        "serviceKey": key,
        "returnType": "json",
        "numOfRows": api["num_of_rows"],
        "pageNo": 1,
        "stationName": station,
        "dataTerm": api["data_term"],
        "ver": api["ver"],
    }
    start = time.perf_counter()
    try:
        resp = http.get(api["base_url"], params=params, timeout=api["timeout_sec"])
    except Exception as exc:  # 연결 오류·타임아웃 등 무엇이든 기록만 남김
        elapsed = (time.perf_counter() - start) * 1000
        kind = "타임아웃" if isinstance(exc, requests.exceptions.Timeout) else "연결 오류"
        return fail(None, elapsed, f"{kind}: {type(exc).__name__}: {exc}", key)
    elapsed = (time.perf_counter() - start) * 1000

    status = resp.status_code
    if status != 200:
        return fail(status, elapsed, f"HTTP {status}", key)
    try:
        data = resp.json()
    except ValueError:
        snippet = " ".join(str(getattr(resp, "text", ""))[:120].split())
        return fail(status, elapsed, f"JSON이 아닌 응답 (인증키 문제일 수 있음): {snippet}", key)

    try:
        header = data["response"]["header"]
        body = data["response"]["body"]
    except (KeyError, TypeError):
        return fail(status, elapsed, "응답 형식이 예상과 다릅니다 (response.header 없음)", key)
    code = str(header.get("resultCode", "")).strip()
    if code != "00":
        return fail(status, elapsed, f"{code} {header.get('resultMsg', '')}".strip(), key)

    return CallResult(station, called_at, status, elapsed, None, _extract_items(body))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="측정소별 실시간 측정정보를 한 번씩 불러 결과를 요약합니다.")
    parser.add_argument("--once", action="store_true", help="한 번만 호출하고 요약 출력")
    parser.add_argument("--config", default=None, help="설정 파일 (기본 config.yaml, 없으면 config.example.yaml)")
    args = parser.parse_args(argv)
    if not args.once:
        parser.error("--once 를 붙여 주세요.")
    path = Path(args.config) if args.config else Path("config.yaml")
    if not path.exists():
        path = Path("config.example.yaml")
    cfg = load_config(path)
    failed = 0
    for st in cfg.stations:
        call = fetch_station(cfg, st.name)
        ms = "-" if call.elapsed_ms is None else f"{call.elapsed_ms:.0f}ms"
        if call.ok:
            records = parse_items(call, None)
            latest = records[-1] if records else None
            tail = f"최신 {latest.data_time:%Y-%m-%d %H:%M} PM2.5={latest.pm25}" if latest else "결과 0건"
            print(f"[성공] {st.name} HTTP {call.status_code} {ms} 항목 {len(call.items)}건 {tail}")
        else:
            failed += 1
            print(f"[실패] {st.name} HTTP {call.status_code} {ms} {call.error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
