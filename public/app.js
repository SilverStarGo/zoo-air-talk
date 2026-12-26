// 숨톡 화면: /api/state를 1분마다 읽어 동물 풍경과 단톡방을 그립니다.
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
let chatOpen = false;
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

function renderCards(cards, asOf) {
  const box = $("animals");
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
    box.append(place);
  });
}

function renderChat(rows, cards) {
  const box = $("chat");
  box.replaceChildren();
  if (!rows.length) {
    box.append(el("li", "empty", "아직 메시지가 없어요"));
    return;
  }
  $("more").hidden = chatOpen || rows.length <= CHAT_FIRST;
  $("more").textContent = `이전 대화 ${rows.length - CHAT_FIRST}개 더 보기`;
  $("more").onclick = () => { chatOpen = true; renderChat(rows, cards); };
  for (const r of chatOpen ? rows : rows.slice(0, CHAT_FIRST)) {
    const li = el("li", "msg k-" + r.kind);
    const time = el("span", "time");
    if (r.unread) time.append(el("span", "unread", String(r.unread)));
    time.append(r.time);
    const card = cards.find((c) => c.station === r.station);
    if (!card || r.kind === "award") { // 알림과 상 발표는 가운데에
      li.append(el("span", "", r.text), time);
    } else {
      const face = el("span", "face");
      face.innerHTML = faceSvg(card.animal, card.state);
      const bubble = el("div");
      bubble.append(el("p", "who", `${card.animal} · ${card.station}`), el("p", "text", r.text));
      li.append(face, bubble, time);
    }
    box.append(li);
  }
}

function renderPrediction(p) {
  $("prediction").hidden = !p; // 서울 전체 기록이 아직 없으면 칸을 숨김
  if (!p) return;
  const when = p.target_time ? `${Number(p.target_time.slice(11, 13))}시 예상` : "몇 시간 뒤 예상";
  $("prediction-title").replaceChildren(when + " PM2.5 ", el("span", "hint", "참고용 · 직접 계산"));
  $("prediction-cells").replaceChildren(...p.items.map((it) => {
    const cell = el("span", "", it.station);
    cell.append(it.pm25 === null ? el("span", "rest", "예상 쉬는 중") : el("b", "", it.pm25));
    return cell;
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

function renderAwards(a) {
  $("awards").hidden = !a; // 아직 발표한 상이 없으면 칸을 숨김
  if (!a || $("awards-list").dataset.shown === JSON.stringify(a)) return; // 같은 내용이면 그대로 둠(펴지는 움직임이 1분마다 되풀이되지 않게)
  $("awards-list").dataset.shown = JSON.stringify(a);
  $("awards-date").textContent = `${a.date.slice(5)} 하루 기록`;
  $("awards-list").replaceChildren(...a.items.map((it) => {
    const li = el("li");
    li.append(el("b", "", "🏆 " + it.name));
    const winners = el("span", "winners");
    for (const s of it.stations) {
      const who = el("span", "winner");
      const face = el("span", "head");
      face.innerHTML = faceSvg(s.animal, null);
      who.append(face, `${s.animal} · ${s.station}`);
      winners.append(who);
    }
    li.append(winners, el("span", "hint", it.stations.length ? it.reason : "받은 동물이 없어요"));
    return li;
  }));
}

$("awards-button").onclick = () => { // 누를 때마다 펴고 접음
  const open = $("awards").classList.toggle("open");
  $("awards-button").setAttribute("aria-expanded", open);
  $("awards-button").textContent = open ? "순위 닫기" : "🏆";
  $("awards-button").setAttribute("aria-label", open ? "순위 닫기" : "순위 확인하기"); // 아이콘만 있을 때 화면 낭독기가 읽을 이름
};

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
  $("collect-main").textContent = `최근 24시간 수집 성공률 ${c.ok_pct}%`;
  $("collect-detail").textContent = `${c.total}번 중 ${c.ok}번 성공 · 모든 측정소 실패 ${c.all_failed_rounds}회 (${c.rounds}회차 중)`;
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
    $("headline").textContent = data.headline || "";
    renderCards(data.cards, data.as_of);
    $("animals").classList.toggle("paused", !!data.stopped_notice);
    renderPrediction(data.prediction);
    renderForecast(data.forecast);
    renderAwards(data.awards);
    renderChart(data.history);
    renderCollect(data.collect);
    renderChat(data.chat, data.cards);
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
