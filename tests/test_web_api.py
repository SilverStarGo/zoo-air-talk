"""Vercel 화면: /api/state 내용(src/web_api.py), 서버 함수(api/state.py), 읽기 전용 연결, 정적 파일, 설정."""
import importlib.util
import json
import struct
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import TEST_DATABASE_URL, needs_postgres
from src.config import load_config
from src.dialogue import Dialogue
from src.models import KST, CallResult, Message, Record, State
from src.store import Store, StoreConnectionError
from src.summary import AIR_AWARD, Award, award_messages
from src.web_api import DISTRICT_ANIMALS, OK_CACHE, READ_URL_ENV, build_state, collect_stats, headline, pm25_history, state_response, stopped_notice

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
T = datetime(2026, 12, 23, 16, 0, tzinfo=KST)
PW = "SuperSecretPw9"


def seed(s):
    s.upsert_records([Record("종로구", T, 40.0, 20.0, 2)])
    s.set_state("종로구", State.AIR_OK, T - timedelta(hours=1))
    s.set_state("강남구", State.STALE, T - timedelta(hours=1))
    s.add_message(Message("종로구", T - timedelta(minutes=30), State.AIR_OK, "오늘 산책 각이다", "normal"))
    s.add_message(Message(None, T - timedelta(minutes=10), None, "<b>알림</b>", "system"))


@pytest.fixture
def store():
    s = Store(":memory:")
    seed(s)
    yield s
    s.close()


# ---- build_state ----
def test_build_state_cards(cfg, store):
    data = build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)
    assert data["service_name"] == cfg.service_name and data["as_of"] == "2026-12-23T16:00:00+09:00"
    assert [c["station"] for c in data["cards"]] == ["종로구", "강남구", "영등포구"]
    bear, rabbit, fox = data["cards"]
    assert bear["state"] == "AIR_OK" and bear["state_label"] == "공기 좋음·보통"
    assert bear["value_line"] == "PM10 40 · PM2.5 20 ㎍/㎥ · 등급 2"
    assert bear["data_time"] == "2026-12-23T16:00:00+09:00" and bear["time_line"] == "측정 시각 2026-12-23 16:00"
    assert rabbit["state"] == "STALE" and rabbit["pm25"] is None
    assert fox["state"] is None and fox["status_line"] == "아직 소식이 없어요"
    json.dumps(data, ensure_ascii=False)  # 그대로 JSON이 됨


def test_awards_are_not_in_chat(cfg, store):
    for m in award_messages([Award(AIR_AWARD, ["종로구"], 1.0)], cfg, T.replace(hour=0, minute=7)):
        store.add_message(m)
    data = build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)
    assert "award" not in {r["kind"] for r in data["chat"]}


def test_air_ranking(cfg, store):
    def ranking(as_of=T):
        return build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), as_of)["ranking"]

    assert ranking() is None  # 서울 전체 값이 아직 없음
    old = T - timedelta(hours=1)
    store.upsert_districts([
        Record("종로구", T, 30.0, 9.0, 1), Record("송파구", T, 20.0, 9.0, 1), Record("마포구", T, 20.0, 9.0, 1),
        Record("중구", T, 5.0, 12.0, 1), Record("노원구", old, 1.0, 1.0, 1), Record("성북구", T, 20.0, None, 2)])
    r = ranking()
    # PM2.5가 같으면 PM10이 낮은 순, 둘 다 같으면 같은 순위. 앞 시각의 값(노원구)과 빈 값(성북구)은 견주지 않음
    assert [(i["rank"], i["station"], i["pm25"]) for i in r["items"]] == [
        (1, "마포구", 9.0), (1, "송파구", 9.0), (3, "종로구", 9.0), (4, "중구", 12.0)]
    assert {i["station"]: i["animal"] for i in r["items"]}["종로구"] == "곰" and r["time"] == T.isoformat()
    assert [(q["station"], q["why"]) for q in r["quiet"]] == [("강남구", "소식이 끊겼어요"), ("성북구", "값이 비었어요")]
    late = ranking(T + timedelta(minutes=cfg.thresholds.stale_after_min + 1))
    assert late["items"] == [] and {q["station"] for q in late["quiet"]} <= {s.name for s in cfg.stations}


def test_build_state_chat_newest_first(cfg, store):
    chat = build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)["chat"]
    assert [r["kind"] for r in chat] == ["system", "normal"]
    assert chat[0]["text"] == "<b>알림</b>"  # 글은 그대로 두고, 화면이 textContent로 넣음
    assert chat[0]["who"] == "📢 알림" and chat[0]["station"] is None
    assert chat[1]["who"] == "🐻 곰" and chat[1]["station"] == "종로구" and chat[1]["time"] == "15:30"
    assert chat[1]["posted_at"] == "2026-12-23T15:30:00+09:00"
    assert chat[1]["unread"] == 1 and chat[1]["unread_by"] == ["강남구"]  # 강남구 토끼가 잠들어 있음


def test_added_districts_have_chart_and_chat(cfg, store):
    store.upsert_districts([Record("송파구", T, 80.0, 55.0, 3)])
    ago = lambda h: T - timedelta(hours=h)  # noqa: E731
    store.upsert_records([Record("송파구", ago(25), 1.0, 9.0, 1), Record("송파구", ago(3), 1.0, 20.0, 2),
                          Record("송파구", ago(1), None, None, None), Record("송파구", T, 80.0, 55.0, 3)])
    dialogue = Dialogue(ROOT / "dialogue.yaml")
    data = build_state(cfg, store, dialogue, T)
    songpa = next(s for s in data["history"]["series"] if s["station"] == "송파구")
    assert songpa["animal"] == DISTRICT_ANIMALS["송파구"] and songpa["values"][-4:] == [20.0, None, None, 55.0]
    rows = [r for r in data["chat"] if r["station"] == "송파구"]  # 24시간 밖의 값은 말하지 않음
    assert [(r["time"], r["kind"]) for r in rows] == [("16:00", "change"), ("16:00", "normal"), ("15:00", "normal"), ("13:00", "normal")]
    assert rows[1]["text"] in dialogue.data["lines"]["호랑이"]["AIR_BAD"] and rows[2]["text"] in dialogue.data["lines"]["호랑이"]["MISSING"]
    assert [r["time"] for r in data["chat"]][:4] == ["16:00", "16:00", "15:50", "15:30"]  # 기본 3곳의 대화와 시각 순으로 섞임
    assert len({r["id"] for r in data["chat"]}) == len(data["chat"])
    assert build_state(cfg, store, dialogue, T)["chat"] == data["chat"]  # 다시 만들어도 같은 대사


def test_every_district_animal_has_lines():
    dialogue = Dialogue(ROOT / "dialogue.yaml")
    for animal in set(DISTRICT_ANIMALS.values()):
        for state in ("AIR_OK", "AIR_BAD", "MISSING"):
            assert dialogue.data["lines"][animal][state]
        assert dialogue.data["change"]["up"][animal] and dialogue.data["change"]["down"][animal]


# ---- 제목 ----
@pytest.mark.parametrize("states,text", [
    (["AIR_OK"] * 3, "3곳 모두\n공기가 괜찮아요"),
    (["AIR_BAD"] * 3, "3곳 모두\n공기가 나빠요"),
    (["STALE", "AIR_OK", "AIR_OK"], "종로구는 소식이 끊겼고\n강남구·영등포구는 공기가 괜찮아요"),
    (["AIR_OK", "AIR_BAD", "STALE"], "영등포구는 소식이 끊겼고\n강남구는 공기가 나빠요"),  # 우선순위 높은 두 가지
    (["AIR_OK", None, None], "종로구는\n공기가 괜찮아요"),
    ([None] * 3, "동물들의 소식을\n기다리고 있어요"),
])
def test_headline(states, text):
    assert headline([{"station": n, "state": s} for n, s in zip(("종로구", "강남구", "영등포구"), states)]) == text


def test_headline_particle_and_every_state():
    assert headline([{"station": "수원", "state": "STALE"}, {"station": "종로구", "state": "AIR_OK"}]).startswith("수원은 ")
    for state in State:
        assert headline([{"station": "종로구", "state": state.name}])


def test_district_cards(cfg, store, capsys):
    dialogue = Dialogue(ROOT / "dialogue.yaml")
    old = T - timedelta(minutes=cfg.thresholds.stale_after_min + 1)
    store.upsert_districts([Record("송파구", T, 80.0, 55.0, 3), Record("강남구", T, 80.0, 58.0, 3), Record("마포구", T, 20.0, 10.0, 2),
                            Record("성북구", T, 80.0, None, 2), Record("중구", old, 20.0, 10.0, 1)])
    cards = {c["station"]: c for c in build_state(cfg, store, dialogue, T)["districts"]}
    assert {n: c["state"] for n, c in cards.items()} == {  # 이미 동물이 있는 강남구는 빠짐
        "송파구": "AIR_BAD", "마포구": "AIR_OK", "성북구": "MISSING", "중구": "STALE"}
    assert cards["송파구"]["pm25"] == 55.0 and cards["송파구"]["state_label"] == "공기 나쁨"
    store.conn.execute("DROP TABLE districts")
    assert build_state(cfg, store, dialogue, T)["districts"] is None
    assert "구별 값을 읽지 못함" in capsys.readouterr().err


def test_headline_when_collection_stopped(cfg, store):
    add_round(store, T - timedelta(hours=3), 종로구=[True])
    assert build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)["headline"].startswith("수집이 멈췄어요")


# ---- 24시간 그래프 ----
def test_pm25_history_keeps_gaps(cfg, any_store):
    any_store.upsert_records([
        Record("종로구", T - timedelta(hours=25), 1.0, 99.0, 1),  # 24시간 밖
        Record("종로구", T - timedelta(hours=24), 1.0, 11.0, 1),
        Record("종로구", T - timedelta(hours=2), 1.0, None, None),  # 결측
        Record("종로구", T, 1.0, 20.0, 2),
    ])
    h = pm25_history(cfg, any_store, T + timedelta(minutes=40))
    assert len(h["hours"]) == 25 and h["hours"][0] == "2026-12-22T16:00:00+09:00" and h["hours"][-1] == "2026-12-23T16:00:00+09:00"
    assert [s["animal"] for s in h["series"]] == [st.animal for st in cfg.stations]
    assert h["series"][0]["values"] == [11.0] + [None] * 23 + [20.0]
    assert h["series"][1]["values"] == [None] * 25


# ---- 최근 24시간 수집 기록 ----
def add_round(s, at, **attempts):
    """한 회차. attempts: 측정소 → 시도별 성공 여부 (예: 종로구=[False, True])."""
    for station, oks in attempts.items():
        for i, ok in enumerate(oks):
            s.add_call(CallResult(station, at + timedelta(seconds=13 * i), 200 if ok else None, 300.0,
                                  None if ok else "타임아웃: ConnectTimeout: x", [], attempt=i + 1))


def test_collect_stats_counts_final_result(any_store):
    s = any_store
    add_round(s, T - timedelta(hours=25), 종로구=[False, False])  # 24시간 밖
    add_round(s, T - timedelta(hours=2), 종로구=[True], 강남구=[False, True], 영등포구=[False, False])
    add_round(s, T - timedelta(hours=1), 종로구=[False, False], 강남구=[False, False], 영등포구=[False])
    assert collect_stats(s, T) == {"total": 6, "ok": 2, "ok_pct": 33, "rounds": 2, "all_failed_rounds": 1}


def test_collect_stats_skips_retry_whose_first_try_is_outside(store):
    add_round(store, T - timedelta(hours=24, seconds=5), 종로구=[False, True])
    assert collect_stats(store, T) is None


def test_collect_is_none_without_calls(cfg, store):
    assert build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)["collect"] is None


def test_page_survives_when_calls_is_unreadable(cfg, any_store, capsys):
    """화면용 계정에 calls 읽기 권한이 아직 없을 때: 수집 기록만 비고 나머지는 그대로."""
    seed(any_store)
    any_store.conn.execute("DROP TABLE calls")
    any_store.conn.commit()
    data = build_state(cfg, any_store, Dialogue(ROOT / "dialogue.yaml"), T)
    assert data["collect"] is None and data["stopped_notice"] is None
    assert data["cards"][0]["pm10"] == 40.0 and len(data["chat"]) == 2
    assert "수집 기록을 읽지 못함" in capsys.readouterr().err


# ---- 수집 멈춤 안내 ----
def test_stopped_notice_after_three_rounds(cfg, any_store):
    add_round(any_store, T, 종로구=[True])
    assert stopped_notice(cfg, any_store, T + timedelta(minutes=45)) is None
    text = "수집이 멈췄어요. 마지막 수집 12-23 16:00. 아래 값은 지금 공기와 다를 수 있어요."
    assert stopped_notice(cfg, any_store, T + timedelta(minutes=46)) == text
    assert stopped_notice(cfg, any_store, T + timedelta(days=8)) == text  # 24시간이 지나도 계속 알림


def test_failed_calls_are_not_stopped(cfg, store):
    """접속이 계속 실패해도 수집은 돌고 있는 것이므로 멈춤 안내를 띄우지 않음."""
    add_round(store, T - timedelta(hours=3), 종로구=[True])
    add_round(store, T - timedelta(minutes=10), 종로구=[False, False])
    assert stopped_notice(cfg, store, T) is None


def test_no_stopped_notice_without_calls(cfg, store):
    assert build_state(cfg, store, Dialogue(ROOT / "dialogue.yaml"), T)["stopped_notice"] is None


# ---- state_response ----
def test_state_response_ok(store):
    status, headers, body = state_response(lambda: store, now=T)
    assert status == 200 and headers["Cache-Control"] == OK_CACHE
    assert headers["Content-Type"] == "application/json; charset=utf-8"
    assert json.loads(body)["cards"][0]["animal"] == "곰"


def test_state_response_without_read_url(monkeypatch, capsys):
    from src.web_api import open_reader

    monkeypatch.delenv(READ_URL_ENV, raising=False)
    status, headers, body = state_response(open_reader)
    assert status == 503 and headers["Cache-Control"] == "no-store"
    assert "error" in json.loads(body)
    assert READ_URL_ENV in capsys.readouterr().err  # 이유는 로그에만


def test_state_response_hides_unknown_error_text(capsys):
    def boom():
        raise RuntimeError(f"postgresql://zoo_reader:{PW}@host/db 실패")

    status, _, body = state_response(boom)
    err = capsys.readouterr().err
    assert status == 503 and PW not in body.decode("utf-8") and PW not in err
    assert "RuntimeError" in err


def test_readonly_connect_error_is_masked():
    pytest.importorskip("psycopg")
    url = f"postgresql://zoo_reader:{PW}@127.0.0.1:1/postgres"
    with pytest.raises(StoreConnectionError) as e:
        Store.postgres_readonly(url, connect_timeout=2)
    assert PW not in str(e.value)


# ---- 읽기 전용 연결 (PostgreSQL) ----
@needs_postgres
def test_postgres_readonly_reads_but_cannot_write(cfg, pg_store_factory):
    import psycopg

    writer = pg_store_factory()
    seed(writer)
    schema = writer.conn.execute("SELECT current_schema()").fetchone()[0]
    reader = Store.postgres_readonly(TEST_DATABASE_URL, schema_name=schema)
    try:
        data = build_state(cfg, reader, Dialogue(ROOT / "dialogue.yaml"), T)
        assert data["cards"][0]["pm10"] == 40.0 and len(data["chat"]) == 2
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            reader.add_message(Message("종로구", T, State.AIR_OK, "쓰기", "normal"))
    finally:
        reader.close()


# ---- 서버 함수 api/state.py ----
def _serve(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_vercel_handler_without_env_is_503(monkeypatch):
    monkeypatch.delenv(READ_URL_ENV, raising=False)
    spec = importlib.util.spec_from_file_location("vercel_api_state", ROOT / "api" / "state.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert issubclass(mod.handler, BaseHTTPRequestHandler)
    server, base = _serve(mod.handler)
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/state", timeout=10)
        assert e.value.code == 503 and e.value.headers["Cache-Control"] == "no-store"
    finally:
        server.shutdown()
        server.server_close()


def test_preview_serves_page_and_api(tmp_path, monkeypatch):
    import yaml

    from src.web_preview import PreviewHandler

    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["db_path"] = str(tmp_path / "zoo.db")
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    s = Store(tmp_path / "zoo.db")
    seed(s)
    s.close()
    monkeypatch.setenv("ZOO_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    server, base = _serve(partial(PreviewHandler, directory=str(PUBLIC)))
    try:
        page = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        assert '<link rel="manifest" href="/manifest.webmanifest">' in page
        api = json.loads(urllib.request.urlopen(base + "/api/state", timeout=30).read())
        assert api["cards"][0]["pm10"] == 40.0
    finally:
        server.shutdown()
        server.server_close()


# ---- 정적 파일 · 설정 ----
def _png_size(path):
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", head[16:24])


def test_manifest_and_icons():
    m = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert m["display"] == "standalone" and m["start_url"] == "/"
    assert m["short_name"] == load_config(ROOT / "config.example.yaml").service_name  # 앱 이름 = 화면 제목
    sizes = {i["sizes"]: i["src"] for i in m["icons"]}
    for size in (192, 512):
        assert _png_size(PUBLIC / sizes[f"{size}x{size}"].lstrip("/")) == (size, size)


def test_service_worker_never_caches_api():
    sw = (PUBLIC / "sw.js").read_text(encoding="utf-8")
    assert 'url.pathname.startsWith("/api/")' in sw
    shell = sw.split("const SHELL = [", 1)[1].split("]", 1)[0]
    assert "/api" not in shell
    for f in json.loads("[" + shell + "]"):
        assert (PUBLIC / ("index.html" if f == "/" else f.lstrip("/"))).exists(), f


def test_page_puts_message_text_as_text_only():
    js = (PUBLIC / "app.js").read_text(encoding="utf-8")
    assert 'el("p", "text", r.text)' in js  # el(..., text) → textContent
    sinks = [line.strip() for line in js.splitlines() if "innerHTML =" in line]
    assert sinks == ["pic.innerHTML = animalSvg(c.animal, c.state);", "if (!more) face.innerHTML = faceSvg(card.animal, card.state);",
                     '$("forecast-face").innerHTML = faceSvg("토끼", null);',
                     "face.innerHTML = faceSvg(it.animal, null);", "face.innerHTML = crySvg(q.animal);",
                     'pic.innerHTML = animalSvg("곰", state);']
    chart = (PUBLIC / "chart.js").read_text(encoding="utf-8")
    assert [x.strip() for x in chart.splitlines() if "innerHTML" in x] == ["face.innerHTML = faceSvg(s.animal, null);"]


def test_web_draws_every_animal_and_state(cfg):
    js, css, app, chart = ((PUBLIC / f).read_text(encoding="utf-8") for f in ("animals.js", "style.css", "app.js", "chart.js"))
    assert len(DISTRICT_ANIMALS) == 25
    for animal in {st.animal for st in cfg.stations} | set(DISTRICT_ANIMALS.values()):
        assert f"  {animal}: {{ body:" in js
    for state in State:
        assert f".s-{state.name.lower()} {{" in css
        assert f'["{state.name}", ' in app  # 표정 안내
    for st in cfg.stations:
        assert f'{st.animal}: "#' in chart  # 그래프 선 색


def test_vercel_json():
    v = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert v["regions"] == ["icn1"]  # DB(서울)와 같은 곳에서 함수 실행
    assert v["outputDirectory"] == "public"
    # Python 프리셋이 잡히면 src/app.py·src/main.py에서 시작점을 찾다가 실패함(PYTHON_ENTRYPOINT_NOT_FOUND) → Other로 고정
    assert "framework" in v and v["framework"] is None
    assert "tests/**" in v["functions"]["api/**/*.py"]["excludeFiles"]


def test_runtime_requirements_are_small():
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for heavy in ("streamlit", "openpyxl", "pytest"):
        assert heavy not in runtime
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in dev and "streamlit" in dev and "pytest" in dev
