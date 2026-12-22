"""가짜 API 응답 만들기. 실제 에어코리아 데이터가 아니라 직접 만든 값입니다.

실행: python samples/make_samples.py  (같은 결과가 나오도록 난수 시드를 고정)
응답 모양은 2026-12-21~22에 확인한 실제 응답 형식(기획서 3-5)을 따릅니다:
숫자도 글자, 자정은 "24:00", 빈 값은 "-" 또는 null.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

OUT = Path(__file__).parent
STATIONS = {"종로구": 0, "강남구": 4, "영등포구": 8}  # 측정소마다 값 차이


def grade(pm25: int) -> str:
    # 단순화한 가짜 등급 (실제 통합대기환경지수 계산식이 아님)
    if pm25 <= 15:
        return "1"
    if pm25 <= 35:
        return "2"
    if pm25 <= 75:
        return "3"
    return "4"


def fmt_time(t: datetime) -> str:
    # 자정은 전날 "24:00"으로 표기
    if t.hour == 0:
        prev = t - timedelta(days=1)
        return prev.strftime("%Y-%m-%d") + " 24:00"
    return t.strftime("%Y-%m-%d %H:%M")


def item(station: str, t: datetime, pm10, pm25, khai) -> dict:
    return {
        "stationName": station,
        "dataTime": fmt_time(t),
        "pm10Value": pm10,
        "pm25Value": pm25,
        "khaiGrade": khai,
        "pm10Flag": None,
        "pm25Flag": None,
    }


def day_items(station: str, end: datetime, hours: int, rng: random.Random) -> list[dict]:
    """end(포함)부터 거꾸로 hours개. 실제 응답처럼 최신이 먼저 옵니다."""
    base = STATIONS[station]
    items = []
    for i in range(hours):
        t = end - timedelta(hours=i)
        pm25 = max(3, int(20 + base + 8 * rng.uniform(-1, 1) + (6 if 7 <= t.hour <= 9 else 0)))
        pm10 = pm25 * 2 + rng.randint(-5, 5)
        items.append(item(station, t, str(pm10), str(pm25), grade(pm25)))
    return items


def wrap(items: list[dict], code: str = "00", msg: str = "NORMAL_CODE") -> dict:
    return {
        "response": {
            "header": {"resultCode": code, "resultMsg": msg},
            "body": {"totalCount": len(items), "items": items, "pageNo": 1, "numOfRows": 100},
        }
    }


def main() -> None:
    rng = random.Random(20261222)
    end = datetime(2026, 12, 22, 0, 0)  # 2026-12-21 24:00
    for station in STATIONS:
        write(f"api_normal_{station}.json", wrap(day_items(station, end, 24, rng)))

    # 결측: 최근 3시간 중 2시간의 값이 비어 있음 ("-"와 null 둘 다)
    items = day_items("강남구", end, 24, rng)
    items[0].update(pm10Value="-", pm25Value="-", khaiGrade="-")
    items[1].update(pm10Value=None, pm25Value=None, khaiGrade=None)
    write("api_missing_강남구.json", wrap(items))

    # 결과 0건: 호출은 성공(HTTP 200, resultCode 00)인데 항목이 없음
    write("api_empty_영등포구.json", wrap([]))

    # 오류 응답: resultCode가 00이 아님 (예: 인증키 문제)
    write("api_error.json", wrap([], code="30", msg="SERVICE_KEY_IS_NOT_REGISTERED_ERROR"))

    # 공기 나쁨: 최신 값이 등급 3
    items = day_items("종로구", end, 24, rng)
    items[0].update(pm10Value="120", pm25Value="60", khaiGrade="3")
    write("api_bad_종로구.json", wrap(items))


def write(name: str, data: dict) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
