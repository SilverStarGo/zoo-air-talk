"""에어코리아 API 호출과 응답 해석. 인증키는 로그·오류 문구에 남기지 않습니다."""
from __future__ import annotations

import argparse
import logging
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import requests

from src.config import (
    DATABASE_URL_ENV,
    SERVICE_KEY_ENV,
    Config,
    ConfigError,
    database_url_secrets,
    get_service_key,
    key_variants,
    load_config,
)
from src.models import KST, CallResult, Record

_KEY_PARAM = re.compile(r"(service_?key=)[^&\s'\"<>)]*", re.IGNORECASE)


_URL_PASSWORD = re.compile(r"(://[^:/@\s'\"]*:)[^@\s'\"]+(@)")
_PASSWORD_PARAM = re.compile(r"(password\s*=\s*)('[^']*'|\"[^\"]*\"|[^\s&]+)", re.IGNORECASE)


def mask_secret(text: str, key: Optional[str] = None, extra=None) -> str:
    """글 속의 비밀을 가립니다.
    - serviceKey= 뒤 값, 넘겨받은 키, 환경변수 AIRKOREA_SERVICE_KEY의 모든 모양(원문·Decoding·URL 인코딩)
    - 접속 문자열의 비밀번호: 환경변수 DATABASE_URL과 extra로 넘긴 URL의 비밀번호, 글 속 URL의 user:비밀번호@,
      password=값
    긴 모양부터 지워서 일부만 남는 일이 없게 합니다."""
    text = _KEY_PARAM.sub(r"\1***", str(text))
    text = _URL_PASSWORD.sub(r"\1***\2", text)
    text = _PASSWORD_PARAM.sub(r"\1***", text)
    variants = key_variants(key) | key_variants(os.environ.get(SERVICE_KEY_ENV))
    variants |= database_url_secrets(os.environ.get(DATABASE_URL_ENV))
    for url in extra or ():
        variants |= database_url_secrets(url)
    for variant in sorted(variants, key=len, reverse=True):
        if len(variant) >= 4:  # 너무 짧은 값은 평범한 글자까지 지울 수 있어 건너뜀
            text = text.replace(variant, "***")
    return text


class SecretFilter(logging.Filter):
    """로그에 인증키가 나오지 않게 합니다. 메시지와 예외 추적(traceback) 글을 모두 가립니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_secret(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = mask_secret(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def install_log_masking(logger: Optional[logging.Logger] = None) -> None:
    """logger(기본: 루트)의 모든 handler에 SecretFilter를 붙입니다."""
    for h in (logger or logging.getLogger()).handlers:
        if not any(isinstance(f, SecretFilter) for f in h.filters):
            h.addFilter(SecretFilter())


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


RUNNER_ENV = "ZOO_RUNNER"
RUNNER_MAX = 120


def current_runner() -> str:
    """호출하는 실행기 이름. 환경변수 ZOO_RUNNER(워크플로가 넣음, 예: "Microsoft AS8075 20.161.x.x"), 없으면 "local".
    줄바꿈·연속 공백은 한 칸으로, 길이는 RUNNER_MAX까지."""
    text = " ".join(os.environ.get(RUNNER_ENV, "").split())
    return mask_secret(text)[:RUNNER_MAX] if text else "local"


RELAY_ENV = "AIRKOREA_RELAY_URL"


def api_get(cfg: Config, url: str, params: dict, http=requests):
    """에어코리아를 한 번 부릅니다. 환경변수 AIRKOREA_RELAY_URL이 있으면 서울 중간 다리(api/airkorea.py)를 거칩니다.
    이때 인증키는 주소에 넣지 않고 헤더로 보내고, 다리가 접속하지 못한 것은 직접 부를 때와 같은 예외로 바꿉니다."""
    timeout, relay = cfg.api["timeout_sec"], os.environ.get(RELAY_ENV)
    if not relay:
        return http.get(url, params=params, timeout=timeout)
    rest = {k: v for k, v in params.items() if k != "serviceKey"}
    resp = http.get(relay, params={"operation": url.rsplit("/", 1)[1], **rest}, timeout=timeout,
                    headers={"X-Service-Key": params["serviceKey"]}, allow_redirects=False)
    error = resp.headers.get("X-Relay-Error")
    if error:
        kind = requests.exceptions.ConnectTimeout if error == "timeout" else requests.exceptions.ConnectionError
        raise kind("서울 중간 다리에서 에어코리아 접속 실패")
    return resp


def fetch_station(cfg: Config, station: str, http=requests, now: Optional[datetime] = None) -> CallResult:
    """측정소 하나의 실시간 측정정보를 한 번 부릅니다. 실패해도 예외 없이 CallResult.error에 이유를 적습니다."""
    called_at = now or datetime.now(KST)
    runner = current_runner()

    def fail(status, elapsed, msg, key=None) -> CallResult:
        return CallResult(station, called_at, status, elapsed, mask_secret(msg, key), [], runner=runner)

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
        resp = api_get(cfg, api["base_url"], params, http)
    except Exception as exc:  # 연결 오류·타임아웃 등 무엇이든 기록만 남김
        elapsed = (time.perf_counter() - start) * 1000
        kind = "타임아웃" if isinstance(exc, requests.exceptions.Timeout) else "연결 오류"
        return fail(None, elapsed, f"{kind}: {type(exc).__name__}: {exc}", key)
    elapsed = (time.perf_counter() - start) * 1000
    # 중간 다리를 거쳤으면 다리를 오간 시간을 빼고 에어코리아가 답한 시간만
    elapsed = float(getattr(resp, "headers", {}).get("X-Upstream-Ms", elapsed))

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

    return CallResult(station, called_at, status, elapsed, None, _extract_items(body), runner=runner)


RETRYABLE_PREFIXES = ("타임아웃", "연결 오류")


def is_retryable(call: CallResult) -> bool:
    """다시 불러 볼 만한 실패인지: 응답을 아예 못 받은 타임아웃(ConnectTimeout, ReadTimeout)과
    연결 오류(ConnectionError, RemoteDisconnected 포함)만. HTTP 4xx·5xx, API 오류 코드, 응답 해석 오류,
    인증키 없음은 다시 불러도 낫지 않고 호출 수만 쓰므로 아닙니다."""
    return call.status_code is None and bool(call.error) and call.error.startswith(RETRYABLE_PREFIXES)


def retry_settings(cfg: Config) -> tuple[int, float]:
    """(다시 부를 횟수, 기다릴 초). 설정 api.retry_count, api.retry_wait_sec (기본 1번, 3초)."""
    api = cfg.api or {}
    count = max(0, int(api.get("retry_count", 1)))
    wait = max(0.0, float(api.get("retry_wait_sec", 3)))
    return count, wait


def fetch_with_retry(cfg: Config, station: str, now: Optional[datetime] = None, fetch=None,
                     sleep=time.sleep) -> list[CallResult]:
    """측정소 하나를 부르고, 일시적인 실패면 기다렸다가 다시 부릅니다. 시도마다 CallResult를 하나씩 돌려줍니다
    (attempt = 1, 2, …). 결과 판정은 마지막 시도로 합니다.
    now를 주면 다시 부른 호출의 시각은 now + 기다린 시간 + 첫 호출에 걸린 시간으로 둡니다(바퀴 시각을 고정한 시험용)."""
    fetch = fetch or fetch_station
    retries, wait = retry_settings(cfg)
    at = now
    attempts: list[CallResult] = []
    for i in range(retries + 1):
        call = fetch(cfg, station, now=at)
        call.attempt = i + 1
        attempts.append(call)
        if i == retries or not is_retryable(call):
            break
        if wait:
            sleep(wait)
        if at is not None:
            at = at + timedelta(seconds=wait + (call.elapsed_ms or 0) / 1000)
    return attempts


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
