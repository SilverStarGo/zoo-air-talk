"""대사와 상태 메시지 (dialogue.yaml)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import yaml

from src.models import Record, State

ROOT = Path(__file__).resolve().parent.parent


class Dialogue:
    def __init__(self, path: str | Path = "dialogue.yaml") -> None:
        p = Path(path)
        if not p.is_absolute():
            p = ROOT / p
        self.data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}

    # ---- 내부 도우미 ----
    def _section(self, name: str) -> dict:
        sec = self.data.get(name)
        if not isinstance(sec, dict):
            raise ValueError(f"dialogue.yaml에 '{name}' 항목이 없습니다.")
        return sec

    @staticmethod
    def _choices(container: dict, key: str, where: str) -> list[str]:
        if key not in container:
            raise ValueError(f"dialogue.yaml의 {where}에 '{key}'가 없습니다.")
        items = container[key]
        if not items:
            raise ValueError(f"dialogue.yaml의 {where}.{key} 대사 목록이 비어 있습니다.")
        return list(items)

    # ---- 공개 함수 ----
    def pick(self, animal: str, state: State, rng: random.Random) -> Optional[str]:
        """상태에 맞는 대사 하나. 잠든(STALE) 동물은 말이 없으므로 None."""
        if state == State.STALE:
            return None
        by_animal = self._choices_dict(self._section("lines"), animal, "lines")
        return rng.choice(self._choices(by_animal, state.name, f"lines.{animal}"))

    def _choices_dict(self, container: dict, key: str, where: str) -> dict:
        if key not in container or not isinstance(container[key], dict):
            raise ValueError(f"dialogue.yaml의 {where}에 '{key}'가 없습니다.")
        return container[key]

    def status_line(self, state: State) -> str:
        sec = self._section("status_lines")
        if state.name not in sec or not sec[state.name]:
            raise ValueError(f"dialogue.yaml의 status_lines에 '{state.name}'가 없습니다.")
        return sec[state.name]

    def looking_for(self, animal: str, other: str, hours, rng: random.Random) -> str:
        line = rng.choice(self._choices(self._section("looking_for"), animal, "looking_for"))
        return line.format(other=other, hours=hours)

    def system(self, key: str, **kw) -> str:
        sec = self._section("system")
        if key not in sec or not sec[key]:
            raise ValueError(f"dialogue.yaml의 system에 '{key}'가 없습니다.")
        return sec[key].format(**kw)

    def change_line(
        self,
        animal: str,
        records: list[Record],
        state: State,
        now: datetime,
        cfg,
        last_posts: dict,
        rng: Optional[random.Random] = None,
    ) -> Optional[tuple[str, str]]:
        """3시간 전보다 초미세먼지가 크게 바뀌었을 때의 (방향, 대사). 없으면 None."""
        if state in (State.STALE, State.MISSING):
            return None
        th = cfg.thresholds
        latest = None
        for r in reversed(records):
            if r.pm25 is not None:
                latest = r
                break
        if latest is None:
            return None
        target = latest.data_time - timedelta(hours=th.change_hours)
        before = next((r for r in records if r.data_time == target), None)
        if before is None or before.pm25 is None:
            return None
        diff = latest.pm25 - before.pm25
        if diff >= th.change_pm25:
            direction = "up"
        elif diff <= -th.change_pm25:
            direction = "down"
        else:
            return None
        last = last_posts.get(direction)
        if last is not None and now - last < timedelta(hours=th.change_cooldown_hours):
            return None
        rng = rng or random.Random(0)
        by_animal = self._choices_dict(self._section("change"), direction, "change")
        return direction, rng.choice(self._choices(by_animal, animal, f"change.{direction}"))
