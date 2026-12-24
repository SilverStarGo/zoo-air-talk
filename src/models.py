"""모듈 사이의 공통 데이터 형식 (docs/약속.md 참고).

모든 시각은 KST(Asia/Seoul) 기준의 timezone-aware datetime입니다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from typing import Optional

KST = timezone(timedelta(hours=9), "KST")


class State(IntEnum):
    """동물 상태. 값이 작을수록 우선순위가 높습니다 (기획서 3-1)."""

    STALE = 1    # 갱신 정지 → 잠듦
    MISSING = 2  # 결측 → 배고픔
    AIR_BAD = 3  # 공기 나쁨 → 마스크·기침
    LATENCY = 4  # 응답 지연 → 느릿느릿
    AIR_OK = 5   # 공기 좋음·보통 → 뛰어놂


FINDING_KINDS = ("stale", "missing", "latency")
MESSAGE_KINDS = ("normal", "change", "system", "award")


@dataclass
class CallResult:
    """API 호출 한 번의 결과."""

    station: str
    called_at: datetime
    status_code: Optional[int]
    elapsed_ms: Optional[float]
    error: Optional[str]
    items: list[dict] = field(default_factory=list)  # API 원본 항목 (response.body.items)
    id: Optional[int] = None  # DB에 저장된 뒤의 호출 번호
    item_count: Optional[int] = None  # DB에서 읽은 호출의 항목 수 (그때 items는 비어 있음)
    runner: Optional[str] = None  # 호출한 실행기 (예: "Microsoft AS8075 20.161.x.x", 내 PC는 "local")
    attempt: Optional[int] = 1  # 같은 바퀴에서 몇 번째 시도인지 (1 = 첫 호출, 2 = 다시 부른 호출). 예전 DB 줄은 None

    @property
    def ok(self) -> bool:
        """호출이 성공했는지 (HTTP 200이고 API 결과 코드도 정상)."""
        return self.status_code == 200 and self.error is None


@dataclass
class Record:
    """측정값 한 건. (station, data_time)이 같으면 같은 기록입니다."""

    station: str
    data_time: datetime  # "24:00"은 다음 날 00:00으로 변환한 값
    pm10: Optional[float]
    pm25: Optional[float]
    khai_grade: Optional[int]
    call_id: Optional[int] = None


@dataclass
class Forecast:
    """에어코리아 공식 예보 한 건 (서울 초미세먼지). 글은 받은 그대로입니다."""

    announced_at: datetime
    target_date: str  # YYYY-MM-DD
    grade: str  # 좋음·보통·나쁨·매우나쁨
    overall: str  # 예보 개황 원문


@dataclass
class Finding:
    """점검 규칙이 찾은 이상 한 건."""

    station: str
    kind: str  # FINDING_KINDS 중 하나
    judged_at: datetime
    evidence: dict = field(default_factory=dict)  # 근거 수치

    def __post_init__(self) -> None:
        if self.kind not in FINDING_KINDS:
            raise ValueError(f"알 수 없는 점검 종류: {self.kind}")


@dataclass
class Message:
    """단톡방 메시지 한 건. station이 None이면 시스템 알림입니다."""

    station: Optional[str]
    posted_at: datetime
    state: Optional[State]
    text: str
    kind: str = "normal"  # MESSAGE_KINDS 중 하나
    id: Optional[int] = None

    def __post_init__(self) -> None:
        if self.kind not in MESSAGE_KINDS:
            raise ValueError(f"알 수 없는 메시지 종류: {self.kind}")


@dataclass
class StateSpan:
    """한 측정소가 한 상태로 있었던 구간. ended_at이 None이면 지금도 그 상태입니다."""

    station: str
    state: State
    started_at: datetime
    ended_at: Optional[datetime] = None
