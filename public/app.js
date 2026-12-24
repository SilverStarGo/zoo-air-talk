// 측정소 단톡방 화면: /api/state를 1분마다 읽어 동물 카드와 단톡방을 그립니다.
// 메시지 글은 textContent로만 넣습니다(HTML로 해석하지 않음). animal_html·who_html은 서버가 만든 그림과 이스케이프된 이름입니다.
"use strict";

const REFRESH_MS = 60 * 1000;
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function renderCards(cards) {
  const box = $("animals");
  box.replaceChildren();
  for (const c of cards) {
    const card = el("article", "card" + (c.state ? " s-" + c.state.toLowerCase() : ""));
    const pic = el("div", "pic");
    pic.innerHTML = c.animal_html;
    const name = el("h3", "name", `${c.animal} (${c.station})`);
    if (c.state_label) name.append(el("span", "badge", c.state_label));
    card.append(pic, name, el("p", "line", c.status_line), el("p", "small", c.value_line), el("p", "small", c.time_line));
    box.append(card);
  }
}

function renderChat(rows) {
  const box = $("chat");
  box.replaceChildren();
  if (!rows.length) {
    box.append(el("li", "empty", "아직 메시지가 없어요"));
    return;
  }
  for (const r of rows) {
    const li = el("li", "msg k-" + r.kind);
    const who = el("span", "who");
    who.innerHTML = r.who_html;
    const text = el("span", "text", (r.kind === "award" ? "🏆 " : "") + r.text);
    li.append(el("time", "time", r.time), who, text);
    if (r.unread) li.append(el("span", "unread", String(r.unread)));
    box.append(li);
  }
}

function renderCollect(c) {
  $("collect").hidden = !c; // 기록이 없거나 읽을 권한이 없으면 칸을 숨김
  if (!c) return;
  $("collect-main").textContent =
    `수집 성공률 ${c.ok_pct}% (${c.total}번 중 ${c.ok}번) · 모든 측정소 실패 ${c.all_failed_rounds}회 (${c.rounds}회차 중)`;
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
    renderCards(data.cards);
    renderCollect(data.collect);
    renderChat(data.chat);
    $("footer").textContent = data.footer;
    const t = new Date(data.as_of);
    $("updated").textContent = "마지막 확인 " + t.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
    $("updated").classList.remove("err");
  } catch (e) {
    $("updated").textContent = navigator.onLine ? "데이터를 불러오지 못했어요. 잠시 뒤에 다시 시도합니다." : "인터넷에 연결되어 있지 않아요.";
    $("updated").classList.add("err");
  }
}

load();
setInterval(load, REFRESH_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js"));
}
