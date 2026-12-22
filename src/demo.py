"""발표용 기능: 하루 치 빠르게 재생, 고장 버튼 3개 (기획서 3-4, 5-3, 7-1).

- 실제 기록(cfg.db_path)과 섞이지 않도록 발표용 DB(cfg.demo_db_path)에만 씁니다.
- 실제 API를 부르지 않고, 직접 만든 가짜 측정값으로 main의 한 바퀴(Runner)를 그대로 돌립니다.
  그래서 고장 버튼의 결과는 실제 점검 규칙이 찾아낸 것입니다.

    python -m src.demo replay              # 발표용 DB를 새로 만들고 하루 치를 재생
    python -m src.demo fault freeze 종로구  # 고장 만들기 (latency | drop | freeze)
"""
from __future__ import annotations

import argparse
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from src.config import Config, load_config
from src.main import Runner
from src.models import KST, CallResult
from src.store import Store

FAULT_KINDS = ("latency", "drop", "freeze")
PUBLISH_MINUTE = 15  # 매시 15분쯤 새 값이 올라온다고 가정 (기획서 3-5, 비공식 기록)
STATION_BASE = [0, 4, 8]  # 측정소마다 값 차이 (가짜)


def _fmt(t: datetime) -> str:
    if t.hour == 0 and t.minute == 0:
        return (t - timedelta(days=1)).strftime("%Y-%m-%d") + " 24:00"
    return t.strftime("%Y-%m-%d %H:%M")


def _grade(pm25: float) -> str:
    # 단순화한 가짜 등급 (실제 통합대기환경지수 계산식이 아님)
    return "1" if pm25 <= 15 else "2" if pm25 <= 35 else "3" if pm25 <= 75 else "4"


@dataclass
class DemoFetch:
    """main.Runner에 넣는 가짜 fetch. 측정소별 고장 설정에 따라 응답을 바꿉니다."""

    cfg: Config
    seed: int = 20261229
    frozen_at: dict = field(default_factory=dict)   # 측정소 → 멈춘 측정 시각
    blank_after: dict = field(default_factory=dict)  # 측정소 → 이 시각 이후 값은 "-"
    slow_once: set = field(default_factory=set)      # 다음 호출 한 번만 느리게
    bad_air: dict = field(default_factory=dict)      # 측정소 → (시작, 끝) 공기 나쁨 구간

    def _pm25(self, idx: int, t: datetime) -> int:
        h = t.hour + t.minute / 60
        wave = 6 * math.sin((h - 8) / 24 * 2 * math.pi) + (4 if 7 <= t.hour <= 9 else 0)
        return max(3, int(16 + STATION_BASE[idx] + wave))  # 평소에는 등급 1~2

    def latest_published(self, now: datetime) -> datetime:
        t = now.replace(minute=0, second=0, microsecond=0)
        return t if now.minute >= PUBLISH_MINUTE else t - timedelta(hours=1)

    def __call__(self, cfg, station: str, now: Optional[datetime] = None) -> CallResult:
        names = [s.name for s in self.cfg.stations]
        idx = names.index(station)
        rng = random.Random(f"{self.seed}-{station}-{now.isoformat()}")
        elapsed = rng.uniform(250, 350)
        if station in self.slow_once:
            self.slow_once.discard(station)
            elapsed = 5000.0
        latest = self.frozen_at.get(station) or self.latest_published(now)
        items = []
        for i in range(24):
            t = latest - timedelta(hours=i)
            pm25 = self._pm25(idx, t)
            span = self.bad_air.get(station)
            if span and span[0] <= t <= span[1]:
                pm25 = 60
            item = {"stationName": station, "dataTime": _fmt(t), "pm10Value": str(pm25 * 2),
                    "pm25Value": str(pm25), "khaiGrade": _grade(pm25)}
            cut = self.blank_after.get(station)
            if cut is not None and t > cut:
                item.update(pm10Value="-", pm25Value="-", khaiGrade="-")
            items.append(item)
        return CallResult(station, now, 200, elapsed, None, items)


def _on_new_day(cfg):
    try:
        from src import summary
    except ImportError:  # 시상 모듈이 없으면 건너뜀
        return None
    return lambda store, now: summary.on_new_day(store, now, cfg)


def open_demo_store(cfg: Config, fresh: bool = False) -> Store:
    path = Path(cfg.demo_db_path)
    if Path(cfg.db_path).resolve() == path.resolve():
        raise ValueError("발표용 DB와 실제 DB가 같은 파일입니다. 설정의 demo_db_path를 바꿔 주세요.")
    if fresh and path.exists():
        path.unlink()
    return Store(path)


def replay_day(cfg: Config, day: Optional[date] = None, store: Optional[Store] = None,
               with_faults: bool = True) -> Store:
    """발표용 DB를 새로 만들고 하루 치(10분 × 144번)를 한꺼번에 재생합니다.

    with_faults면 하루 중에 고장을 섞습니다: 두 번째 측정소 14~17시 갱신 정지, 세 번째 측정소 9시 응답 지연,
    첫 번째 측정소 20시 이후 값 비움(21시에 회복), 첫 번째 측정소 11~12시 공기 나쁨.
    """
    day = day or (datetime.now(KST).date() - timedelta(days=1))
    store = store or open_demo_store(cfg, fresh=True)
    fetch = DemoFetch(cfg)
    runner = Runner(cfg, store, fetch=fetch, rng=random.Random(day.toordinal()), on_new_day=_on_new_day(cfg))
    names = [s.name for s in cfg.stations]
    start = datetime(day.year, day.month, day.day, 0, 5, tzinfo=KST)
    if with_faults and len(names) >= 3:
        fetch.bad_air[names[0]] = (start.replace(hour=11, minute=0), start.replace(hour=12, minute=0))
    for i in range(144 + 1):  # 마지막 한 번은 다음 날 00:05 → 시상
        now = start + timedelta(minutes=10 * i)
        if with_faults and len(names) >= 3:
            _apply_schedule(fetch, names, now)
        runner.run_cycle(now)
    return store


def _apply_schedule(fetch: DemoFetch, names: list[str], now: datetime) -> None:
    a, b, c = names[0], names[1], names[2]
    if now.hour == 14 and now.minute < 10:
        fetch.frozen_at[b] = fetch.latest_published(now)
    if now.hour == 17 and now.minute < 10:
        fetch.frozen_at.pop(b, None)
    if now.hour == 9 and 30 <= now.minute < 40:
        fetch.slow_once.add(c)
    if now.hour == 20 and now.minute < 10:
        fetch.blank_after[a] = now.replace(minute=0) - timedelta(hours=1)
    if now.hour == 21 and 20 <= now.minute < 30:
        fetch.blank_after.pop(a, None)


def sim_now(store: Store) -> Optional[datetime]:
    """발표용 DB의 '지금' = 마지막으로 돌린 바퀴의 시각. 화면이 이 시각을 기준으로 그립니다."""
    row = store.conn.execute("SELECT MAX(called_at) FROM calls").fetchone()[0]
    return None if row is None else datetime.fromisoformat(row).astimezone(KST)


def inject_fault(cfg: Config, kind: str, station: str, store: Optional[Store] = None) -> list:
    """고장 버튼. 발표용 DB의 마지막 시각에 이어서 고장을 만들고, 점검이 찾아낸 이상 목록을 돌려줍니다.

    - latency: 다음 호출 한 번을 5초 걸리게 함
    - drop: 다음 두 시간의 새 값을 "-"로 비움 (결측 비율 기준을 넘도록)
    - freeze: 측정 시각을 3시간 동안 멈춤
    """
    if kind not in FAULT_KINDS:
        raise ValueError(f"알 수 없는 고장: {kind} (latency | drop | freeze)")
    if station not in [s.name for s in cfg.stations]:
        raise ValueError(f"설정에 없는 측정소: {station}")
    store = store or open_demo_store(cfg)
    if sim_now(store) is None:
        replay_day(cfg, store=store, with_faults=False)
    start = sim_now(store)
    fetch = DemoFetch(cfg)
    runner = Runner(cfg, store, fetch=fetch, rng=random.Random(start.toordinal()))

    if kind == "latency":
        fetch.slow_once.add(station)
        steps = 1
    elif kind == "drop":
        fetch.blank_after[station] = fetch.latest_published(start)
        steps = 12
    else:  # freeze
        fetch.frozen_at[station] = fetch.latest_published(start)
        steps = 18
    for i in range(1, steps + 1):
        runner.run_cycle(start + timedelta(minutes=10 * i))
    end = start + timedelta(minutes=10 * steps)
    return store.findings(station, start + timedelta(minutes=1), end)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="발표용 데이터 만들기 (실제 API를 부르지 않음)")
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay", help="하루 치 빠르게 재생 (발표용 DB를 새로 만듦)")
    r.add_argument("--date", default=None, help="YYYY-MM-DD, 기본 어제")
    r.add_argument("--no-faults", action="store_true")
    f = sub.add_parser("fault", help="고장 만들기")
    f.add_argument("kind", choices=FAULT_KINDS)
    f.add_argument("station")
    args = p.parse_args(argv)
    path = Path(args.config) if args.config else Path("config.yaml")
    cfg = load_config(path if path.exists() else Path("config.example.yaml"))
    if args.cmd == "replay":
        day = date.fromisoformat(args.date) if args.date else None
        store = replay_day(cfg, day, with_faults=not args.no_faults)
        n = store.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        print(f"발표용 DB {cfg.demo_db_path} 에 하루 치를 재생했습니다. 메시지 {n}개")
    else:
        found = inject_fault(cfg, args.kind, args.station)
        print(f"{args.station}에 {args.kind} 고장을 만들었습니다. 찾은 이상: {[x.kind for x in found] or '없음'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
