// 숨동네 화면: /api/state를 1분마다 읽어 동물 풍경과 단톡방을 그립니다.
// 메시지 글은 textContent로만 넣습니다(HTML로 해석하지 않음). innerHTML에는 animals.js가 만든 그림만 넣습니다.
"use strict";

const REFRESH_MS = 60 * 1000;
const CHAT_FIRST = 6; // 처음에 보여 줄 메시지 수
const GRADE = { 1: "좋음", 2: "보통", 3: "나쁨", 4: "매우 나쁨" }; // 에어코리아 통합대기환경등급
const POSES = [
  ["AIR_OK", "만세", "공기가 좋거나 보통이에요"],
  ["AIR_BAD", "마스크", "공기가 나쁘거나 매우 나빠요"],
  ["MISSING", "빈 밥그릇", "측정값이 비어 있어요"],
  ["STALE", "쿨쿨", "새 측정값이 한동안 안 왔어요"],
  ["LATENCY", "졸린 눈", "답이 평소보다 느려요"],
];
const PLACES_KEY = "zoo-places"; // 이 기기에만 저장: 뺀 기본 측정소(hidden)와 더한 구(added)
let chatOpen = false;
let editing = false;
let last = null; // 마지막으로 받은 내용
let places = { hidden: [], added: [] };
try {
  const saved = JSON.parse(localStorage.getItem(PLACES_KEY));
  if (Array.isArray(saved?.hidden) && Array.isArray(saved?.added)) places = saved;
} catch { /* 저장을 못 쓰는 브라우저에서는 기본 3곳 */ }
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

// "14:00", 오늘 값이 아니면 "12-23 23:00" (시각은 모두 한국 시간 글자로 옴)
function measuredAt(c, asOf) {
  if (!c.data_time) return "-";
  const day = c.data_time.slice(0, 10) === asOf.slice(0, 10) ? "" : c.data_time.slice(5, 10) + " ";
  return day + c.data_time.slice(11, 16);
}

const MAX_PLACES = 5; // 언덕에 둘 수 있는 동네 수

let toastTimer;
function toast(text) { // 잠깐 떴다 사라지는 알림
  $("toast").textContent = text;
  $("toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("on"), 4000);
}

function changePlaces(key, station, on) {
  places[key] = places[key].filter((s) => s !== station).concat(on ? station : []);
  try { localStorage.setItem(PLACES_KEY, JSON.stringify(places)); } catch { /* 저장하지 못해도 지금 화면에는 반영 */ }
  draw(last);
}

function minus(station, onclick) {
  const b = el("button", "minus", "−");
  b.type = "button";
  b.setAttribute("aria-label", station + " 빼기");
  b.onclick = onclick;
  return b;
}

// 언덕 아래 한 줄: 추가, 편집
function renderPlaces(cards, shown, districts) {
  $("mine").hidden = false;
  $("mine-base").replaceChildren(`기본 ${cards.length}곳`, el("br"), cards.map((c) => c.station).join(" · "));
  const open = $("place-add").getAttribute("aria-expanded") === "true";
  $("mine-note").textContent = editing && shown.length === 1 ? "동물은 한 마리 이상 있어야 해요."
    : open || shown.some((c) => districts.includes(c)) ? "추가한 동네는 한 시간에 한 번 받은 값으로 말해요." : "";
  const pick = (label, onclick) => {
    const b = el("button", "", label);
    b.type = "button";
    b.onclick = () => shown.length < MAX_PLACES ? onclick()
      : toast(`동네는 ${MAX_PLACES}곳까지만 둘 수 있어요. "편집"에서 다른 동네를 빼면 추가할 수 있어요.`);
    return b;
  };
  const rest = [
    ...cards.filter((c) => !shown.includes(c)).map((c) => pick(`${c.station} (기본)`, () => changePlaces("hidden", c.station, false))),
    ...districts.filter((d) => !shown.includes(d)).map((d) => pick(d.station, () => { changePlaces("added", d.station, true); $("animals").scrollLeft = 1e6; })),
  ];
  $("picker").hidden = !open;
  $("picker").replaceChildren(...(rest.length ? rest : [el("p", "hint", "더할 수 있는 동네가 없어요")]));
}

$("place-add").onclick = () => {
  const open = $("place-add").getAttribute("aria-expanded") !== "true";
  $("place-add").setAttribute("aria-expanded", open);
  $("place-add").textContent = open ? "－ 동네 추가" : "＋ 동네 추가"; // 펴져 있을 때 누르면 닫힘
  draw(last);
};
$("place-edit").onclick = () => {
  editing = !editing;
  $("place-edit").setAttribute("aria-pressed", editing);
  $("place-edit").textContent = editing ? "완료" : "편집";
  draw(last);
};

// 동물을 더하거나 뺐을 때의 제목. 규칙은 src/web_api.py의 headline과 같고, 한 상태가 3곳 이상이면 수로 적음
function headlineFor(cards, words) {
  const states = Object.keys(words).filter((s) => cards.some((c) => c.state === s)); // 우선순위 순서
  if (!states.length) return "동물들의 소식을\n기다리고 있어요";
  const who = (state) => {
    const names = cards.filter((c) => c.state === state).map((c) => c.station);
    if (names.length > 2) return `${names.length}곳은`;
    const text = names.join("·");
    return text + ((text.charCodeAt(text.length - 1) - 0xac00) % 28 ? "은" : "는");
  };
  const [first, second] = states;
  if (cards.length > 1 && cards.every((c) => c.state === first)) return `${cards.length}곳 모두\n${words[first][1]}`;
  return second ? `${who(first)} ${words[first][0]}\n${who(second)} ${words[second][1]}` : `${who(first)}\n${words[first][1]}`;
}

function renderCards(cards, asOf) {
  const box = $("animals");
  const left = box.scrollLeft;
  box.replaceChildren();
  box.style.setProperty("--n", cards.length);
  cards.forEach((c, i) => {
    const place = el("article", "place" + (c.state ? " s-" + c.state.toLowerCase() : ""));
    if (i && c.state !== cards[i - 1].state) place.classList.add("cut");
    place.style.setProperty("--i", i);
    const pic = el("div", "pic");
    pic.innerHTML = animalSvg(c.animal, c.state);
    pic.setAttribute("role", "img");
    pic.setAttribute("aria-label", `${c.animal}: ${c.status_line}`);
    place.append(el("div", "hill"), el("h2", "", c.station), el("p", "state", c.state_label || c.status_line),
      el("p", "pm", c.pm25 ?? "-"), el("p", "meta", "PM2.5"),
      el("p", "meta", `PM10 ${c.pm10 ?? "-"}`), el("p", "meta", `등급 ${GRADE[c.khai_grade] ?? "-"}`),
      el("p", "meta", measuredAt(c, asOf) + (c.state === "STALE" ? " 멈춤" : " 측정")), pic);
    if (editing && cards.length > 1) place.append(minus(c.station, () => (last.cards.includes(c) ? changePlaces("hidden", c.station, true) : changePlaces("added", c.station, false))));
    box.append(place);
  });
  box.scrollLeft = left; // 1분마다 다시 그려도 보던 자리 유지
}

// "2026-12-27T17:07:00+09:00" → "오후 5:07"
function clock(iso) {
  const h = Number(iso.slice(11, 13));
  return `${h < 12 ? "오전" : "오후"} ${h % 12 || 12}:${iso.slice(14, 16)}`;
}

// 최근 메시지가 맨 위. rows도 최근 것부터 옴
function renderChat(rows, cards) {
  const box = $("chat");
  const top = box.scrollTop;
  const height = box.scrollHeight;
  box.replaceChildren();
  box.classList.toggle("open", chatOpen);
  $("room-count").textContent = `동물 ${cards.length}마리 · 일부 대사는 AI가 써요`;
  $("more").hidden = rows.length <= CHAT_FIRST;
  if (!rows.length) {
    box.append(el("li", "empty", "아직 메시지가 없어요"));
    return;
  }
  $("more").textContent = chatOpen ? "대화 접기" : `이전 대화 ${rows.length - CHAT_FIRST}개 더 보기`;
  $("more").setAttribute("aria-expanded", chatOpen);
  $("more").onclick = () => {
    chatOpen = !chatOpen;
    renderChat(rows, cards);
  };
  const list = chatOpen ? rows : rows.slice(0, CHAT_FIRST);
  list.forEach((r, i) => {
    const before = list[i - 1], after = list[i + 1];
    const day = r.posted_at.slice(0, 10);
    const newDay = before?.posted_at.slice(0, 10) !== day;
    if (newDay) box.append(el("li", "day", new Date(day + "T00:00:00").toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "long" })));
    const more = !newDay && r.station && before.station === r.station; // 같은 동물이 이어서 말하면 얼굴과 이름은 한 번만
    const li = el("li", "msg k-" + r.kind + (more ? " again" : ""));
    const time = el("span", "time");
    const unread = r.unread_by.filter((s) => cards.some((c) => c.station === s)).length;
    if (unread) time.append(el("span", "unread", String(unread)));
    if (!r.station || after?.station !== r.station || after.posted_at !== r.posted_at) time.append(clock(r.posted_at));
    const card = cards.find((c) => c.station === r.station);
    if (!card || r.kind === "award") { // 알림과 상 발표는 가운데에
      li.append(el("span", "", r.text), time);
    } else {
      const face = el("span", "face");
      if (!more) face.innerHTML = faceSvg(card.animal, card.state);
      const bubble = el("div");
      if (!more) bubble.append(el("p", "who", `${card.station} ${card.animal}`));
      bubble.append(el("p", "text", r.text));
      li.append(face, bubble, time);
    }
    box.append(li);
  });
  box.scrollTop = top && top + box.scrollHeight - height; // 이전 대화를 읽는 중에 새 메시지가 위에 붙어도 보던 자리 유지
}

// 예상 칸의 배경 표시: note → [색 이름, 왜 그 색인지]
const GUESS_NOTES = {
  "정확도 낮음": ["low", "지난 기록으로 시험했을 때 정확도가 낮았어요"],
  "서울 평균으로": ["city", "측정값이 오래 비어 서울 평균으로 계산했어요"],
};

function renderPrediction(p) {
  $("prediction").hidden = !p?.items.length; // 서울 전체 기록이 없으면 칸을 숨김
  if (!p?.items.length) return;
  const when = p.target_time ? `${Number(p.target_time.slice(11, 13))}시 예상` : "몇 시간 뒤 예상";
  $("prediction-title").replaceChildren(when + " PM2.5 ", el("span", "hint", "참고용 · 직접 계산"));
  $("prediction-cells").style.setProperty("--n", p.items.length);
  $("prediction-cells").replaceChildren(...p.items.map((it) => {
    const cell = el("span", it.note ? "mark " + GUESS_NOTES[it.note][0] : "", it.station);
    cell.append(it.pm25 === null ? el("span", "rest", "예상 쉬는 중") : el("b", "", it.pm25));
    return cell;
  }));
  $("prediction-marks").replaceChildren(...Object.entries(GUESS_NOTES).flatMap(([note, [color, why]]) => {
    const names = p.items.filter((it) => it.note === note).map((it) => it.station).join("·");
    if (!names) return [];
    const line = el("span", "why");
    const text = el("span");
    text.append(el("b", "", names), " " + why);
    line.append(el("span", "swatch mark " + color), text);
    return [line];
  }));
}

function renderForecast(f) {
  $("forecast").hidden = !f; // 내일 예보가 아직 없으면 칸을 숨김
  if (!f) return;
  $("forecast-face").innerHTML = faceSvg("토끼", null);
  $("forecast-line").replaceChildren("내일 서울 초미세먼지 예보는 ", el("b", "", f.grade), "이래");
  $("forecast-by").textContent = `${f.announced_at.slice(5, 10)} ${f.announced_at.slice(11, 13)}시 발표 · 에어코리아`;
  $("forecast-overall").textContent = f.overall;
}

// 5위까지. 언덕에 있는 동물은 색으로 표시
function renderRanking(r, mine) {
  $("ranking-button").hidden = $("ranking-box").hidden = !r; // 서울 전체 값이 아직 없으면 칸을 숨김
  if (!r) return;
  const rows = r.items.filter((it) => it.rank <= 5);
  const key = JSON.stringify([r.time, rows, r.quiet]);
  if ($("ranking-list").dataset.shown === key) return; // 같은 내용이면 그대로 둠(펴지는 움직임이 1분마다 되풀이되지 않게)
  $("ranking-list").dataset.shown = key;
  $("ranking-note").textContent = rows.length ? `${r.time.slice(11, 13)}시 측정 · 서울 ${r.items.length}개 구 · PM2.5 낮은 순(같으면 PM10)` : "지금은 순위를 낼 새 값이 없어요";
  $("ranking-list").replaceChildren(...rows.map((it) => {
    const li = el("li", mine(it) ? "mine-rank" : "");
    const face = el("span", "head");
    face.innerHTML = faceSvg(it.animal, null);
    const rank = el("b", it.rank <= 3 ? "medal" : "", ["🥇", "🥈", "🥉"][it.rank - 1] || it.rank);
    rank.setAttribute("role", "img");
    rank.setAttribute("aria-label", `${it.rank}위`); // 화면 낭독기가 읽을 말
    li.append(rank, face, `${it.station} ${it.animal}`, el("b", "", it.pm25));
    return li;
  }));
  $("ranking-quiet").replaceChildren(...(r.quiet.length ? [el("b", "", "지금 조용한 곳")] : []), ...r.quiet.map((q) => {
    const line = el("span", "quiet-one");
    const face = el("span", "head");
    face.innerHTML = crySvg(q.animal);
    line.append(face, `${q.station} ${q.animal} · ${q.why}`);
    return line;
  }));
}

// 오른쪽 위 버튼: 누를 때마다 펴고 접음. 하나를 펴면 다른 하나는 접힘
const PANELS = [["help", "?", "안내"], ["ranking", "🏆", "순위"]];
function togglePanel(picked) {
  for (const [id, icon, name] of PANELS) {
    const open = $(id + "-box").classList.toggle("open", id === picked && !$(id + "-box").classList.contains("open"));
    $(id + "-button").setAttribute("aria-expanded", open);
    $(id + "-button").textContent = open ? name + " 닫기" : icon;
    $(id + "-button").setAttribute("aria-label", name + (open ? " 닫기" : " 보기")); // 아이콘만 있을 때 화면 낭독기가 읽을 이름
  }
}
for (const [id] of PANELS) $(id + "-button").onclick = () => togglePanel(id);

$("to-top").onclick = () => scrollTo(0, 0);
addEventListener("scroll", () => { $("to-top").hidden = scrollY < 200; }, { passive: true }); // 맨 위에서는 쓸 일이 없어 숨김

function renderPoses() {
  $("poses").replaceChildren(...POSES.map(([state, name, meaning]) => {
    const li = el("li");
    const pic = el("span", "pose s-" + state.toLowerCase());
    pic.innerHTML = animalSvg("곰", state);
    const text = el("span");
    text.append(el("b", "", name), el("br"), meaning);
    li.append(pic, text);
    return li;
  }));
}

function renderCollect(c) {
  $("collect").hidden = !c; // 기록이 없거나 읽을 권한이 없으면 칸을 숨김
  if (!c) return;
  $("collect-main").textContent = `기본 3곳 수집 성공률 ${c.ok_pct}%`;
  $("collect-detail").textContent = `${c.total}번 중 ${c.ok}번 성공 · 모든 측정소 실패 ${c.all_failed_rounds}회 (${c.rounds}회차 중)`;
}

function draw(data) {
  const districts = data.districts || [];
  const chosen = [...data.cards.filter((c) => !places.hidden.includes(c.station)),
    ...places.added.map((name) => districts.find((d) => d.station === name)).filter(Boolean)];
  if (chosen.length > MAX_PLACES) { // 전에 더 많이 골라 둔 기기는 앞의 5곳만 남김
    chosen.length = MAX_PLACES;
    places.added = chosen.filter((c) => districts.includes(c)).map((c) => c.station);
  }
  const shown = chosen.length ? chosen : data.cards;
  const mine = (x) => shown.some((c) => c.station === x.station);
  const same = shown.length === data.cards.length && data.cards.every(mine);
  $("headline").textContent = (same || !data.headline_words ? data.headline : headlineFor(shown, data.headline_words)) || "";
  renderCards(shown, data.as_of);
  renderPlaces(data.cards, shown, districts);
  renderPrediction(data.prediction && { ...data.prediction, items: shown.map((c) => data.prediction.items.find((it) => it.station === c.station)).filter(Boolean) });
  renderChart(data.history && { ...data.history, series: shown.map((c) => data.history.series.find((s) => s.station === c.station)).filter(Boolean) });
  renderRanking(data.ranking, mine);
  // 언덕에 있는 동물의 대화만. 뺀 동물을 알리거나("영등포구 측정소의…") 찾는 말("여우 자?")도 뺌
  const gone = data.cards.filter((c) => !mine(c));
  renderChat(data.chat.filter((r) => (r.station ? mine(r) : gone.length < data.cards.length)
    && !gone.some((c) => r.text.startsWith(c.station + " ") || r.text.startsWith(c.animal + " "))), shown);
}

async function load() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
    $("title").textContent = data.service_name;
    document.title = data.service_name;
    $("stopped").hidden = !data.stopped_notice;
    $("stopped").textContent = data.stopped_notice ? "⚠️ " + data.stopped_notice : "";
    last = data;
    draw(data);
    $("animals").classList.toggle("paused", !!data.stopped_notice);
    renderForecast(data.forecast);
    renderCollect(data.collect);
    $("footer").textContent = data.footer;
    const t = new Date(data.as_of);
    $("updated").textContent = "마지막 확인 " + t.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
    $("updated").classList.remove("err");
  } catch (e) {
    $("updated").textContent = navigator.onLine ? "데이터를 불러오지 못했어요. 잠시 뒤에 다시 시도합니다." : "인터넷에 연결되어 있지 않아요.";
    $("updated").classList.add("err");
  }
}

// 글꼴은 화면이 뜬 뒤에 받습니다. 못 받으면 기기 글꼴로 보입니다.
const font = el("link");
font.rel = "stylesheet";
font.href = "https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css";
document.head.append(font);

renderPoses();
load();
setInterval(load, REFRESH_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js"));
}
