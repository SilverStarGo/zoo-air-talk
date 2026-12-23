"""설정 읽기. 인증키는 환경변수에서만 읽습니다 (기획서 5-3)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import quote, quote_plus, unquote, urlsplit

import yaml

SERVICE_KEY_ENV = "AIRKOREA_SERVICE_KEY"


@dataclass
class Station:
    name: str
    animal: str
    emoji: str
    personality: str


@dataclass
class Thresholds:
    stale_after_min: float = 150
    required_fields: list[str] = field(default_factory=lambda: ["pm10Value", "pm25Value", "khaiGrade"])
    missing_window_hours: float = 3
    missing_ratio: float = 0.5
    latency_window: int = 36
    latency_min_samples: int = 6
    latency_sigma: float = 3.0
    latency_min_ms: float = 1000
    air_bad_grades: list[int] = field(default_factory=lambda: [3, 4])
    change_pm25: float = 5
    change_hours: float = 3
    change_cooldown_hours: float = 3


@dataclass
class Config:
    service_name: str
    api: dict
    collect_interval_min: int
    db_path: str
    demo_db_path: str
    stations: list[Station]
    thresholds: Thresholds

    def station(self, name: str) -> Station:
        for s in self.stations:
            if s.name == name:
                return s
        raise KeyError(f"설정에 없는 측정소: {name}")


class ConfigError(ValueError):
    pass


def load_config(path: str | Path) -> Config:
    """YAML 설정 파일을 읽어 Config로 돌려줍니다."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    for key in ("service_name", "api", "stations"):
        if key not in data:
            raise ConfigError(f"설정에 '{key}' 항목이 없습니다.")
    if "serviceKey" in data.get("api", {}) or "service_key" in data.get("api", {}):
        raise ConfigError("인증키는 설정 파일이 아니라 환경변수 AIRKOREA_SERVICE_KEY 에 넣어 주세요.")
    stations = [Station(**s) for s in data["stations"]]
    if not stations:
        raise ConfigError("측정소가 하나도 없습니다.")
    names = [s.name for s in stations]
    if len(set(names)) != len(names):
        raise ConfigError("측정소 이름이 겹칩니다.")
    known = set(Thresholds.__dataclass_fields__)
    raw_th = data.get("thresholds") or {}
    unknown = set(raw_th) - known
    if unknown:
        raise ConfigError(f"알 수 없는 기준값: {sorted(unknown)}")
    return Config(
        service_name=data["service_name"],
        api=data["api"],
        collect_interval_min=int(data.get("collect_interval_min", 10)),
        db_path=data.get("db_path", "data/zoo.db"),
        demo_db_path=data.get("demo_db_path", "data/demo.db"),
        stations=stations,
        thresholds=Thresholds(**raw_th),
    )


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


def get_service_key() -> str:
    """환경변수에서 인증키를 읽습니다. 없으면 알기 쉬운 오류를 냅니다.

    공공데이터포털은 같은 키를 두 모양으로 줍니다. Decoding 키(% 없음)는 그대로 쓰고,
    Encoding 키(%2B·%3D 등)는 한 번 되돌려 Decoding 키로 씁니다. requests가 보낼 때 다시
    인코딩하므로, Encoding 키를 그대로 넘기면 %가 %25로 바뀌어 HTTP 403이 납니다.
    unquote_plus는 쓰지 않습니다(Decoding 키의 +가 공백이 됨). 키 값은 오류 문구에 넣지 않습니다.
    """
    key = os.environ.get(SERVICE_KEY_ENV, "").strip()
    if not key:
        raise ConfigError(f"환경변수 {SERVICE_KEY_ENV} 에 인증키를 넣어 주세요.")
    if "%" in key:
        key = unquote(key)
    return key
