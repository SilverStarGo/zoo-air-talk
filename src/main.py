"""설정한 간격(기본 15분)마다 수집 → 점검 → 상태 결정 → 대사 저장을 차례로 실행합니다 (기획서 3-2, 5-2).

실행 예 (사용자 PC, 인증키는 환경변수로):
    python -m src.main --once      # 한 바퀴만
    python -m src.main             # 설정 간격(collect_interval_min, 기본 15분)마다 계속
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from src.checks import run_all
from src.collector import fetch_station, fetch_with_retry, install_log_masking, parse_items
from src.config import Config, load_config
from src.dialogue import Dialogue
from src.models import KST, Finding, Message, State
from src.state import all_asleep, decide
from src.store import Store, open_store

log = logging.getLogger("zoo-air-talk")
LAST_DAY_KEY = "last_cycle_day"   # meta: 마지막으로 돈 날짜 (KST, YYYY-MM-DD)
AWARDED_KEY = "last_award_for"    # meta: 마지막으로 시상한 날 (그 전날의 날짜)
CHANGE_POSTS_KEY = "last_change_posts"  # meta: 측정소별·방향별 마지막 변화 대사 시각 (JSON)

RECORD_LOOKBACK = timedelta(hours=24)


class Runner:
    """한 바퀴(run_cycle)를 반복 실행하는 객체. 변화 대사의 마지막 시각을 기억합니다."""

    def __init__(
        self,
        cfg: Config,
        store: Store,
        dialogue: Optional[Dialogue] = None,
        fetch: Callable = fetch_station,
        rng: Optional[random.Random] = None,
        sleep: Callable[[float], None] = time.sleep,
        on_new_day: Optional[Callable[[Store, datetime], None]] = None,
        extras: Optional[Callable[[Store, datetime], None]] = None,
        rewrite: Optional[Callable[[Store, list[Message], datetime], None]] = None,
    ):
        self.cfg = cfg
        self.store = store
        self.dialogue = dialogue or Dialogue()
        self.fetch = fetch
        self.rng = rng or random.Random()
        self.sleep = sleep  # 다시 부르기 전에 기다리는 함수 (시험에서는 기다리지 않게 바꿈)
        self.on_new_day = on_new_day
        self.extras = extras  # 서울 전체 값과 공식 예보 받기 (발표용 재생과 시험에서는 없음)
        self.rewrite = rewrite  # 이번 바퀴의 동물 대사를 AI로 다시 쓰기 (키가 있을 때만)
        # 변화 대사를 같은 방향으로 마지막에 올린 시각. --once로 매번 새로 시작해도 쉬는 시간이 지켜지도록 DB에도 둠
        self.last_change_posts: dict[str, dict] = self._load_change_posts()
        self.last_day = None

    def _load_change_posts(self) -> dict[str, dict]:
        out: dict[str, dict] = {s.name: {} for s in self.cfg.stations}
        try:
            saved = json.loads(self.store.get_meta(CHANGE_POSTS_KEY) or "{}")
            for station, by_dir in saved.items():
                if station in out:
                    out[station] = {d: datetime.fromisoformat(t).astimezone(KST) for d, t in by_dir.items()}
        except (ValueError, TypeError, AttributeError):
            log.warning("저장된 변화 대사 기록을 읽지 못해 비우고 시작합니다")
        return out

    def _save_change_posts(self) -> None:
        data = {st: {d: t.isoformat() for d, t in by_dir.items()} for st, by_dir in self.last_change_posts.items()
                if by_dir}
        self.store.set_meta(CHANGE_POSTS_KEY, json.dumps(data, ensure_ascii=False, sort_keys=True))

    def _call_lookback(self) -> timedelta:
        th = self.cfg.thresholds
        return timedelta(minutes=self.cfg.collect_interval_min * (th.latency_window + 2))

    def run_cycle(self, now: Optional[datetime] = None) -> list[Message]:
        """한 바퀴 실행하고 새로 올린 메시지를 돌려줍니다. 한 측정소가 실패해도 다른 측정소는 계속합니다."""
        now = now or datetime.now(KST)
        posted: list[Message] = []
        changed_to: dict[str, State] = {}
        findings_by_station: dict[str, list[Finding]] = {}

        for st in self.cfg.stations:
            try:
                result = self._run_station(st, now)
            except Exception:  # 한 단계가 실패해도 앞 단계의 저장 결과는 남김 (기획서 5-3)
                log.exception("%s 처리 중 오류", st.name)
                continue
            state, changed, findings, msgs = result
            findings_by_station[st.name] = findings
            if changed:
                changed_to[st.name] = state
            posted.extend(msgs)

        if self.rewrite and posted:
            try:
                self.rewrite(self.store, posted, now)
            except Exception:  # 원래 대사가 이미 저장돼 있으므로 그대로 둠
                log.exception("AI 대사 처리 중 오류")
        posted.extend(self._group_messages(now, changed_to, findings_by_station))
        self._maybe_new_day(now)
        if self.extras:
            try:
                self.extras(self.store, now)
            except Exception:  # 덤으로 받는 값 때문에 수집이 실패로 끝나지 않게
                log.exception("서울 전체 값·예보 처리 중 오류")
        return posted

    def _run_station(self, st, now):
        cfg, store = self.cfg, self.store
        before = store.latest_record(st.name)

        # 1. 수집, 2. 저장
        # 일시적인 실패면 한 번 더 부름. 시도마다 calls에 한 줄씩 (호출 수가 한도 계산과 맞고 첫 실패도 남음)
        attempts = fetch_with_retry(cfg, st.name, now=now, fetch=self.fetch, sleep=self.sleep)
        for call in attempts:
            call_id = store.add_call(call)
            if not call.ok:
                again = call is not attempts[-1]
                log.warning("%s 호출 실패%s: %s", st.name, " (다시 부름)" if again else "", call.error)
        call = attempts[-1]  # 결과 판정은 마지막 시도로
        if call.ok:
            store.upsert_records(parse_items(call, call_id))

        # 3. 점검
        calls = store.calls(st.name, now - self._call_lookback(), now)
        records = store.records(st.name, now - RECORD_LOOKBACK, now)
        findings = run_all(calls, records, now, cfg, station=st.name)
        store.add_findings(findings)

        # 4. 상태 결정
        latest = store.latest_record(st.name)
        state = decide(findings, latest, cfg.thresholds.air_bad_grades)
        changed = store.set_state(st.name, state, now)
        new_data = latest is not None and (before is None or latest.data_time > before.data_time)

        # 5. 대화
        msgs: list[Message] = []
        if changed or new_data:
            text = self.dialogue.pick(st.animal, state, self.rng)
            if text:
                msgs.append(self._post(Message(st.name, now, state, text, "normal")))
        if new_data:
            res = self.dialogue.change_line(
                st.animal, records, state, now, cfg, self.last_change_posts[st.name], rng=self.rng
            )
            if res:
                direction, text = res
                self.last_change_posts[st.name][direction] = now
                self._save_change_posts()
                msgs.append(self._post(Message(st.name, now, state, text, "change")))
        return state, changed, findings, msgs

    def _group_messages(self, now, changed_to, findings_by_station) -> list[Message]:
        """측정소 여러 곳이 함께 관련된 메시지: 잠든 동물 찾기, 새 데이터 없음 알림, 모두 잠듦 알림."""
        msgs: list[Message] = []
        current = self.store.current_states()
        if changed_to and all_asleep(current):
            # 방금 모두 잠들었을 때 한 번만 (기획서 3-1)
            msgs.append(self._post(Message(None, now, None, self.dialogue.system("all_asleep"), "system")))
            return msgs
        awake = [s for s in self.cfg.stations if current.get(s.name) not in (None, State.STALE)]
        for name, state in changed_to.items():
            if state != State.STALE:
                continue
            hours = _stale_hours(findings_by_station.get(name, []))
            sleeper = self.cfg.station(name)
            msgs.append(self._post(Message(
                None, now, None, self.dialogue.system("stale_notice", station=name, hours=hours), "system")))
            if awake:
                finder = self.rng.choice(awake)
                text = self.dialogue.looking_for(finder.animal, sleeper.animal, hours, self.rng)
                msgs.append(self._post(Message(finder.name, now, current[finder.name], text, "normal")))
        return msgs

    def _maybe_new_day(self, now: datetime) -> None:
        """날짜가 바뀐 뒤 처음 도는 바퀴에서 한 번만 전날 시상을 합니다.
        마지막으로 돈 날짜(LAST_DAY_KEY)와 마지막으로 시상한 날짜(AWARDED_KEY)를 DB의 meta 표에 두므로,
        GitHub Actions처럼 --once로 매번 새로 시작해도 같은 날을 두 번 시상하지 않습니다.
        시상이 실패하면 날짜를 넘기지 않아 다음 바퀴에 다시 시도합니다."""
        day = now.astimezone(KST).date()
        last = self.last_day
        if last is None:
            stored = self.store.get_meta(LAST_DAY_KEY)
            last = date.fromisoformat(stored) if stored else None
        if last is not None and day > last and self.on_new_day:
            prev = (day - timedelta(days=1)).isoformat()
            if self.store.get_meta(AWARDED_KEY) != prev:
                try:
                    self.on_new_day(self.store, now)  # 전날 시상 (summary.on_new_day)
                except Exception:
                    log.exception("시상 중 오류")
                    self.last_day = last
                    return
                self.store.set_meta(AWARDED_KEY, prev)
        if last is None or day >= last:
            self.last_day = day
            self.store.set_meta(LAST_DAY_KEY, day.isoformat())

    def _post(self, msg: Message) -> Message:
        self.store.add_message(msg)
        return msg


def _stale_hours(findings: list[Finding]):
    for f in findings:
        if f.kind == "stale" and f.evidence.get("minutes_since") is not None:
            return int(f.evidence["minutes_since"] // 60)
    return "몇"


def run_forever(runner: Runner, interval_min: int) -> None:
    while True:
        started = time.monotonic()
        runner.run_cycle()
        time.sleep(max(0.0, interval_min * 60 - (time.monotonic() - started)))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="측정소 단톡방 수집기 (설정 간격마다 한 바퀴, 기본 15분)")
    parser.add_argument("--once", action="store_true", help="한 바퀴만 실행")
    parser.add_argument("--config", default=None, help="설정 파일 (기본 config.yaml, 없으면 config.example.yaml)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    install_log_masking()  # 로그와 traceback에 인증키가 나오지 않게
    path = Path(args.config) if args.config else Path("config.yaml")
    if not path.exists():
        path = Path("config.example.yaml")
    cfg = load_config(path)
    from src import ai_dialogue, summary
    from src.forecast import update_forecast
    from src.predict import update_city

    def extras(store, now):
        update_city(cfg, store, now)
        update_forecast(cfg, store, now)

    runner = Runner(cfg, open_store(cfg), on_new_day=lambda store, now: summary.on_new_day(store, now, cfg),
                    extras=extras, rewrite=lambda store, msgs, now: ai_dialogue.rewrite(store, cfg, msgs, now))
    if args.once:
        for m in runner.run_cycle():
            print(f"[{m.kind}] {m.station or '알림'}: {m.text}")
        return 0
    run_forever(runner, cfg.collect_interval_min)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
