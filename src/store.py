"""SQLite 저장소. 시각은 ISO 문자열(+09:00)로 저장합니다."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.models import KST, CallResult, Finding, Message, Record, State, StateSpan

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
    id INTEGER PRIMARY KEY, station TEXT, called_at TEXT, status_code INTEGER,
    elapsed_ms REAL, error TEXT, item_count INTEGER);
CREATE TABLE IF NOT EXISTS records(
    id INTEGER PRIMARY KEY, station TEXT, data_time TEXT, pm10 REAL, pm25 REAL,
    khai_grade INTEGER, call_id INTEGER, UNIQUE(station, data_time));
CREATE TABLE IF NOT EXISTS findings(
    id INTEGER PRIMARY KEY, station TEXT, kind TEXT, judged_at TEXT, evidence TEXT);
CREATE TABLE IF NOT EXISTS states(
    id INTEGER PRIMARY KEY, station TEXT, state INTEGER, started_at TEXT, ended_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY, station TEXT, posted_at TEXT, state INTEGER, text TEXT, kind TEXT);
CREATE INDEX IF NOT EXISTS idx_calls_station_time ON calls(station, called_at);
CREATE INDEX IF NOT EXISTS idx_records_station_time ON records(station, data_time);
CREATE INDEX IF NOT EXISTS idx_findings_time ON findings(judged_at);
CREATE INDEX IF NOT EXISTS idx_states_station ON states(station, started_at);
CREATE INDEX IF NOT EXISTS idx_messages_time ON messages(posted_at);
"""


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:  # 시각 없는 값은 KST로 봅니다
        dt = dt.replace(tzinfo=KST)
    dt = dt.astimezone(KST)
    return dt.isoformat(timespec="seconds" if dt.microsecond == 0 else "microseconds")


def _iso_opt(dt: Optional[datetime]) -> Optional[str]:
    return None if dt is None else _iso(dt)


def _dt(text: Optional[str]) -> Optional[datetime]:
    return None if text is None else datetime.fromisoformat(text).astimezone(KST)


class Store:
    def __init__(self, db_path: str | Path = ":memory:"):
        db_path = str(db_path)
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.init_schema()

    @classmethod
    def open_readonly(cls, db_path: str | Path, timeout: float = 2.0) -> "Store":
        """DB를 읽기 전용(sqlite mode=ro)으로 엽니다. 파일을 만들거나 표를 만들지 않습니다.

        수집기가 같은 DB에 쓰는 중이어도 안전하게 읽기 위한 것입니다(위젯 등).
        파일이 없으면 FileNotFoundError, 잠겨 있으면 읽을 때 sqlite3.OperationalError가 납니다.
        """
        path = Path(db_path)
        if not path.exists():
            raise FileNotFoundError(f"DB 파일이 없습니다: {path}")
        store = cls.__new__(cls)
        store.conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=timeout,
                                     check_same_thread=False)
        store.conn.row_factory = sqlite3.Row
        return store

    def close(self) -> None:
        self.conn.close()

    def init_schema(self) -> None:
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    @staticmethod
    def _range(column: str, since: datetime, until: Optional[datetime]) -> tuple[str, list]:
        sql, args = f"{column} >= ?", [_iso(since)]
        if until is not None:
            sql += f" AND {column} <= ?"
            args.append(_iso(until))
        return sql, args

    # ---- calls ----
    def add_call(self, call: CallResult) -> int:
        cur = self.conn.execute(
            "INSERT INTO calls(station, called_at, status_code, elapsed_ms, error, item_count) VALUES(?,?,?,?,?,?)",
            (call.station, _iso(call.called_at), call.status_code, call.elapsed_ms, call.error, len(call.items)),
        )
        self.conn.commit()
        call.id = cur.lastrowid
        return cur.lastrowid

    def calls(self, station: str, since: datetime, until: Optional[datetime] = None) -> list[CallResult]:
        cond, args = self._range("called_at", since, until)
        rows = self.conn.execute(
            f"SELECT * FROM calls WHERE station = ? AND {cond} ORDER BY called_at, id", [station, *args]
        ).fetchall()
        return [
            CallResult(r["station"], _dt(r["called_at"]), r["status_code"], r["elapsed_ms"], r["error"], [], r["id"],
                       r["item_count"])
            for r in rows
        ]

    # ---- records ----
    def upsert_records(self, records: list[Record]) -> int:
        new = 0
        for r in records:
            key = (r.station, _iso(r.data_time))
            exists = self.conn.execute(
                "SELECT 1 FROM records WHERE station = ? AND data_time = ?", key
            ).fetchone()
            self.conn.execute(
                """INSERT INTO records(station, data_time, pm10, pm25, khai_grade, call_id) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(station, data_time) DO UPDATE SET
                     pm10 = COALESCE(excluded.pm10, pm10),
                     pm25 = COALESCE(excluded.pm25, pm25),
                     khai_grade = COALESCE(excluded.khai_grade, khai_grade),
                     call_id = COALESCE(excluded.call_id, call_id)""",
                (*key, r.pm10, r.pm25, r.khai_grade, r.call_id),
            )
            if not exists:
                new += 1
        self.conn.commit()
        return new

    @staticmethod
    def _record(r: sqlite3.Row) -> Record:
        return Record(r["station"], _dt(r["data_time"]), r["pm10"], r["pm25"], r["khai_grade"], r["call_id"])

    def records(self, station: str, since: datetime, until: Optional[datetime] = None) -> list[Record]:
        cond, args = self._range("data_time", since, until)
        rows = self.conn.execute(
            f"SELECT * FROM records WHERE station = ? AND {cond} ORDER BY data_time", [station, *args]
        ).fetchall()
        return [self._record(r) for r in rows]

    def latest_record(self, station: str) -> Optional[Record]:
        r = self.conn.execute(
            "SELECT * FROM records WHERE station = ? ORDER BY data_time DESC LIMIT 1", (station,)
        ).fetchone()
        return None if r is None else self._record(r)

    # ---- findings ----
    def add_findings(self, findings: list[Finding]) -> None:
        self.conn.executemany(
            "INSERT INTO findings(station, kind, judged_at, evidence) VALUES(?,?,?,?)",
            [(f.station, f.kind, _iso(f.judged_at), json.dumps(f.evidence, ensure_ascii=False)) for f in findings],
        )
        self.conn.commit()

    def findings(self, station: Optional[str], since: datetime, until: Optional[datetime] = None) -> list[Finding]:
        cond, args = self._range("judged_at", since, until)
        sql, params = f"SELECT * FROM findings WHERE {cond}", list(args)
        if station is not None:
            sql += " AND station = ?"
            params.append(station)
        rows = self.conn.execute(sql + " ORDER BY judged_at, id", params).fetchall()
        return [Finding(r["station"], r["kind"], _dt(r["judged_at"]), json.loads(r["evidence"] or "{}")) for r in rows]

    # ---- states ----
    def set_state(self, station: str, state: State, at: datetime) -> bool:
        cur = self.conn.execute(
            "SELECT id, state FROM states WHERE station = ? AND ended_at IS NULL ORDER BY id DESC LIMIT 1", (station,)
        ).fetchone()
        if cur is not None and cur["state"] == int(state):
            return False
        if cur is not None:
            self.conn.execute("UPDATE states SET ended_at = ? WHERE id = ?", (_iso(at), cur["id"]))
        self.conn.execute(
            "INSERT INTO states(station, state, started_at, ended_at) VALUES(?,?,?,NULL)",
            (station, int(state), _iso(at)),
        )
        self.conn.commit()
        return True

    def current_states(self) -> dict[str, State]:
        rows = self.conn.execute("SELECT station, state FROM states WHERE ended_at IS NULL ORDER BY id").fetchall()
        return {r["station"]: State(r["state"]) for r in rows}

    def states(self, station: Optional[str], since: datetime, until: Optional[datetime] = None) -> list[StateSpan]:
        sql, params = "SELECT * FROM states WHERE (ended_at IS NULL OR ended_at >= ?)", [_iso(since)]
        if until is not None:
            sql += " AND started_at <= ?"
            params.append(_iso(until))
        if station is not None:
            sql += " AND station = ?"
            params.append(station)
        rows = self.conn.execute(sql + " ORDER BY started_at, id", params).fetchall()
        return [StateSpan(r["station"], State(r["state"]), _dt(r["started_at"]), _dt(r["ended_at"])) for r in rows]

    # ---- messages ----
    def add_message(self, msg: Message) -> int:
        cur = self.conn.execute(
            "INSERT INTO messages(station, posted_at, state, text, kind) VALUES(?,?,?,?,?)",
            (msg.station, _iso(msg.posted_at), None if msg.state is None else int(msg.state), msg.text, msg.kind),
        )
        self.conn.commit()
        msg.id = cur.lastrowid
        return cur.lastrowid

    def messages(self, since: datetime, until: Optional[datetime] = None) -> list[Message]:
        cond, args = self._range("posted_at", since, until)
        rows = self.conn.execute(f"SELECT * FROM messages WHERE {cond} ORDER BY posted_at, id", args).fetchall()
        return [
            Message(r["station"], _dt(r["posted_at"]), None if r["state"] is None else State(r["state"]),
                    r["text"], r["kind"], r["id"])
            for r in rows
        ]
