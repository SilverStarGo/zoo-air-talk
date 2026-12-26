"""에어코리아 공식 예보(대기질 예보통보)에서 서울의 초미세먼지 등급을 받아 저장합니다.

- 예보는 하루 네 번(05·11·17·23시) 발표됩니다. 가장 최근 발표를 이미 받았으면 부르지 않습니다.
- 실패하면 다시 부르지 않고 다음 바퀴(15분 뒤)에 해 봅니다. 측정값 조회와 다른 기능이라 하루 한도도 따로입니다.
- 등급과 글은 바꾸지 않고 그대로 저장합니다(공공저작물 제3유형).
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Optional

import requests

from src.collector import retry_settings
from src.config import get_service_key
from src.models import KST, Forecast

log = logging.getLogger("zoo-air-talk")

BASE_URL = "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/"
ANNOUNCE_HOURS = (5, 11, 17, 23)
REGION = "서울"


def latest_announcement(now: datetime) -> datetime:
    """now까지 나왔어야 하는 가장 최근 발표 시각."""
    now = now.astimezone(KST)
    today = now.replace(minute=0, second=0, microsecond=0)
    hours = [h for h in ANNOUNCE_HOURS if h <= now.hour]
    return today.replace(hour=hours[-1]) if hours else (today - timedelta(days=1)).replace(hour=ANNOUNCE_HOURS[-1])


def parse_forecasts(items: list[dict]) -> list[Forecast]:
    """초미세먼지(PM25) 예보만. 미세먼지(PM10) 예보가 함께 오므로 고릅니다. 읽을 수 없는 항목은 건너뜁니다."""
    out = []
    for it in items:
        at = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{1,2})시", it.get("dataTime") or "")
        grade = re.search(rf"(?:^|,)\s*{REGION}\s*:\s*([^,]+)", it.get("informGrade") or "")
        if it.get("informCode") != "PM25" or not at or not grade or not it.get("informData"):
            continue
        announced = datetime.fromisoformat(at[1]).replace(tzinfo=KST) + timedelta(hours=int(at[2]))
        out.append(Forecast(announced, it["informData"], grade[1].strip(), it.get("informOverall") or ""))
    return out


def _get(cfg, url: str, params: dict, http, retries: int, sleep):
    """응답을 못 받은 일시적인 실패(타임아웃, 연결 오류)에만 설정 api.retry_wait_sec초 뒤 retries번까지 더 부릅니다."""
    for left in range(retries, -1, -1):
        try:
            return http.get(url, params=params, timeout=cfg.api["timeout_sec"])
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if not left:
                raise
        sleep(retry_settings(cfg)[1])


def request_items(cfg, operation: str, params: dict, http=requests, retries: int = 0, sleep=time.sleep) -> list[dict]:
    """에어코리아 기능 하나를 불러 항목을 돌려줍니다. 실패하면 RuntimeError(인증키가 든 원래 오류 글은 싣지 않음)."""
    params = {"serviceKey": get_service_key(), "returnType": "json", "numOfRows": 100, "pageNo": 1, **params}
    try:
        resp = _get(cfg, BASE_URL + operation, params, http, retries, sleep)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        response = resp.json()["response"]
        if str(response["header"]["resultCode"]) != "00":
            raise RuntimeError(f"API 오류 {response['header']['resultCode']}")
        return response["body"]["items"] or []
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001  오류 글에 인증키가 든 주소가 있을 수 있어 종류만 남김
        raise RuntimeError(type(exc).__name__) from None


def fetch_forecasts(cfg, day: str, http=requests) -> list[Forecast]:
    """day(YYYY-MM-DD)에 발표된 예보."""
    return parse_forecasts(request_items(cfg, "getMinuDustFrcstDspth", {"searchDate": day, "InformCode": "PM25"}, http))


def update_forecast(cfg, store, now: datetime, fetch=fetch_forecasts) -> None:
    """가장 최근 발표를 아직 안 받았을 때만 불러서 저장합니다."""
    expected = latest_announcement(now)
    last: Optional[datetime] = store.last_forecast_at()
    if last is not None and last >= expected:
        return
    try:
        forecasts = fetch(cfg, f"{expected:%Y-%m-%d}")
    except RuntimeError as exc:
        log.warning("예보 호출 실패: %s", exc)
        return
    store.upsert_forecasts(forecasts)
