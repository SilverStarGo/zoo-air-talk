// 동물 그림: 상태마다 다른 자세를 SVG로 그립니다. 바탕화면 위젯과 Streamlit 화면은 픽셀 그림(src/sprites.py)을 씁니다.
// 설정(config)에 새 동물을 넣으면 ANIMALS에 색을, head()에 귀를 더합니다. 없는 동물은 빈 그림입니다.
"use strict";

const INK = "#39324a";
const ANIMALS = {
  곰: { body: "#c59a7a", light: "#ecd6c2", dark: "#b28565" },
  토끼: { body: "#ffffff", light: "#ffe3e6", dark: "#eceaf4" },
  여우: { body: "#f0a06a", light: "#fff3e6", dark: "#dd8a53" },
  // 아래는 사용자가 더한 구의 동물
  고양이: { body: "#a9b0c0", light: "#f1f2f6", dark: "#8b93a6" },
  강아지: { body: "#f3dcb0", light: "#fffaf0", dark: "#c99a63" },
  판다: { body: "#ffffff", light: "#f1f1f6", dark: "#4b4759" },
  코알라: { body: "#b5b2c9", light: "#f6f1f5", dark: "#9793b0" },
  돼지: { body: "#f8bcc6", light: "#f39fae", dark: "#e998a7" },
  호랑이: { body: "#f7bd55", light: "#fff6e2", dark: "#e0a03a" },
};

function ears(animal, c) {
  if (animal === "토끼") {
    const ear = (x, turn) => `<g transform="rotate(${turn} ${x} 20)"><ellipse cx="${x}" cy="17" rx="8" ry="21" fill="${c.body}"/>` +
      `<ellipse cx="${x}" cy="18" rx="4" ry="14" fill="#ffc9d0"/></g>`;
    return ear(48, -9) + ear(72, 9);
  }
  if (animal === "여우") {
    return `<path d="M33 46L34 17q1-4 5-1L56 32Z M87 46L86 17q-1-4-5-1L64 32Z" fill="${c.body}"/>` +
      `<path d="M38 35V23l9 9Z M82 35V23l-9 9Z" fill="#5a4048"/>`;
  }
  if (animal === "고양이" || animal === "돼지") {
    return `<path d="M33 46L35 20q1-4 5-2L56 30Z M87 46L85 20q-1-4-5-2L64 30Z" fill="${c.body}"/>` +
      `<path d="M39 35l1-10 8 7Z M81 35l-1-10-8 7Z" fill="${animal === "돼지" ? c.dark : "#f5b8c0"}"/>`;
  }
  if (animal === "강아지") { // 늘어진 귀
    return `<g fill="${c.dark}"><ellipse cx="29" cy="46" rx="9" ry="18" transform="rotate(12 29 46)"/><ellipse cx="91" cy="46" rx="9" ry="18" transform="rotate(-12 91 46)"/></g>`;
  }
  if (animal === "코알라") {
    return [32, 88].map((x) => `<circle cx="${x}" cy="35" r="15" fill="${c.body}"/><circle cx="${x}" cy="36" r="9" fill="${c.light}"/>`).join("");
  }
  if (animal === "판다") return [37, 83].map((x) => `<circle cx="${x}" cy="30" r="10" fill="${c.dark}"/>`).join("");
  return [38, 82].map((x) => `<circle cx="${x}" cy="31" r="10" fill="${c.body}"/><circle cx="${x}" cy="31" r="5" fill="${c.light}"/>`).join("");
}

function eyes(state) {
  const line = (d) => `<path d="${d}" fill="none" stroke="${INK}" stroke-width="2.6" stroke-linecap="round"/>`;
  const dots = `<circle cx="49" cy="48" r="3" fill="${INK}"/><circle cx="71" cy="48" r="3" fill="${INK}"/>`;
  if (state === "AIR_OK") return line("M44 50q5-6 10 0M66 50q5-6 10 0");   // 웃는 눈
  if (state === "STALE") return line("M44 49q5 5 10 0M66 49q5 5 10 0");    // 감은 눈
  if (state === "LATENCY") return dots + line("M44 46h10M66 46h10");       // 반쯤 감은 눈
  if (state === "AIR_BAD" || state === "MISSING") {                        // 걱정하는 눈썹
    return dots + `<path d="M44 42l7-2M76 42l-7-2" stroke="${INK}" stroke-width="2" stroke-linecap="round"/>`;
  }
  return dots;
}

function mouth(state) {
  if (state === "AIR_BAD") { // 마스크는 공기 나쁨일 때만
    return `<path d="M34 53l13 3M86 53l-13 3" stroke="#b9c8dc" stroke-width="2"/>` +
      `<rect x="45" y="52" width="30" height="17" rx="7" fill="#eef5ff" stroke="#c6d5ea"/><path d="M50 58h20M50 63h20" stroke="#c6d5ea" stroke-width="1.5"/>`;
  }
  const shape = state === "MISSING" ? "M55 63q5-5 10 0" : state === "LATENCY" ? "M56 61h8" : "M60 57q-4 5-7 2M60 57q4 5 7 2";
  return `<ellipse cx="60" cy="55" rx="3.6" ry="2.6" fill="${INK}"/>` +
    `<path d="${shape}" fill="none" stroke="${INK}" stroke-width="1.8" stroke-linecap="round"/>`;
}

// 얼굴 무늬: 판다의 연한 눈 테두리(눈 표정이 보이게), 호랑이 줄무늬, 고양이 수염
const MARKS = {
  판다: `<g fill="#c9c7d6"><ellipse cx="48" cy="48" rx="8.5" ry="9.5" transform="rotate(20 48 48)"/><ellipse cx="72" cy="48" rx="8.5" ry="9.5" transform="rotate(-20 72 48)"/></g>`,
  호랑이: `<g fill="none" stroke="#7a5230" stroke-width="3" stroke-linecap="round"><path d="M60 28v8M51 29l1 6M69 29l-1 6M32 45l5 1M88 45l-5 1M31 53l5-1M89 53l-5-1"/></g>`,
  고양이: `<g stroke="#8b93a6" stroke-width="1.6" stroke-linecap="round"><path d="M35 60l-10-2M36 64l-10 2M85 60l10-2M84 64l10 2"/></g>`,
};

function head(animal, state) {
  const c = ANIMALS[animal];
  const muzzle = animal === "여우"
    ? `<path d="M31 53q14 0 21 1 8 2 16 0 7-1 21-1-3 22-29 22T31 53Z" fill="${c.light}"/>`
    : `<ellipse cx="60" cy="58" rx="12" ry="8.5" fill="${c.light}"/>`;
  const cheeks = [41, 79].map((x) => `<ellipse cx="${x}" cy="56" rx="4.5" ry="3" fill="#ff9c9c" opacity=".55"/>`).join("");
  return ears(animal, c) + `<ellipse cx="60" cy="50" rx="30" ry="25" fill="${c.body}"/>` + (MARKS[animal] || "") + muzzle + eyes(state) + cheeks + mouth(state);
}

function sleeping(animal) {
  const c = ANIMALS[animal];
  return `<g fill="#fff"><ellipse cx="60" cy="109" rx="54" ry="11"/><circle cx="28" cy="103" r="12"/><circle cx="94" cy="103" r="13"/></g>` +
    `<g class="breathe"><ellipse cx="74" cy="88" rx="35" ry="21" fill="${c.body}"/><circle cx="106" cy="84" r="7" fill="${c.dark}"/>` +
    `<g transform="translate(-19 33) rotate(-5 60 50)">${head(animal, "STALE")}</g><ellipse cx="66" cy="104" rx="12" ry="6" fill="${c.dark}"/></g>` +
    `<g class="zz" fill="#fff" font-weight="800"><text x="80" y="52" font-size="17">z</text><text x="93" y="37" font-size="23">z</text></g>`;
}

function standing(animal, state) {
  const c = ANIMALS[animal];
  const arms = {
    AIR_OK: "M43 80Q27 74 23 57M77 80Q93 74 97 57",    // 만세
    MISSING: "M43 80Q34 90 47 97M77 80Q86 90 73 97",   // 그릇을 듦
  }[state] || "M43 80Q32 90 37 101M77 80Q88 90 83 101";
  const tail = animal === "여우"
    ? `<path d="M80 104q30 4 26-26-13 2-14 13-3 7-14 5Z" fill="${c.body}"/><path d="M106 78q2 12-4 18-8-4-8-9 2-7 12-9Z" fill="${c.light}"/>`
    : animal === "고양이" || animal === "호랑이" ? `<path d="M80 106q22 0 18-22" fill="none" stroke="${c.dark}" stroke-width="8" stroke-linecap="round"/>` : "";
  const limbs = `<path d="${arms}" fill="none" stroke="${c.dark}" stroke-width="12" stroke-linecap="round"/>`;
  const body = `<path d="M42 68Q32 113 48 114H72Q88 113 78 68Z" fill="${c.body}"/><ellipse cx="60" cy="95" rx="13" ry="14" fill="${c.light}"/>`;
  const feet = [48, 72].map((x) => `<ellipse cx="${x}" cy="113" rx="10" ry="5.5" fill="${c.dark}"/>`).join("");
  const bowl = `<path d="M44 92h32q-2 15-16 15T44 92Z" fill="#8aa6d6"/><ellipse cx="60" cy="92" rx="16" ry="4" fill="#5d78a8"/>`; // 빈 밥그릇
  const around = {
    AIR_OK: `<g fill="#f7b733"><path d="M14 38l2 5 5 2-5 2-2 5-2-5-5-2 5-2Z"/><path d="M106 28l2 5 5 2-5 2-2 5-2-5-5-2 5-2Z"/></g>`,
    AIR_BAD: `<g class="dust" fill="#8f867f" opacity=".6"><circle cx="14" cy="44" r="4"/><circle cx="22" cy="66" r="2.5"/><circle cx="105" cy="36" r="5"/><circle cx="111" cy="62" r="3"/><circle cx="98" cy="18" r="2.5"/></g>`,
    LATENCY: `<g class="zz" fill="#5b6b9a"><circle cx="97" cy="30" r="2.6"/><circle cx="105" cy="30" r="2.6"/><circle cx="113" cy="30" r="2.6"/></g>`,
  }[state] || "";
  const move = { AIR_OK: "hop", LATENCY: "sway" }[state] || "breathe";
  return `<ellipse cx="60" cy="117" rx="30" ry="4" fill="#2d2e47" opacity=".1"/>` +
    `<g class="${move}">${tail}${state === "MISSING" ? "" : limbs}${feet}${body}${state === "MISSING" ? limbs + bowl : ""}${head(animal, state)}</g>` + around;
}

// 전신 그림 (state는 서버의 상태 이름, 아직 모르면 null)
function animalSvg(animal, state) {
  if (!ANIMALS[animal]) return "";
  return `<svg viewBox="0 -6 120 128" aria-hidden="true">${state === "STALE" ? sleeping(animal) : standing(animal, state)}</svg>`;
}

// 단톡방 프로필용 얼굴
function faceSvg(animal, state) {
  if (!ANIMALS[animal]) return "";
  return `<svg viewBox="22 ${animal === "토끼" ? 4 : 14} 76 76" aria-hidden="true">${head(animal, state)}</svg>`;
}

// 우는 얼굴: 시무룩한 얼굴에 눈물 줄기와 방울
function crySvg(animal) {
  const tears = `<g fill="#5db4f0"><path d="M45 53h6v13a3 3 0 0 1-6 0Z M69 53h6v13a3 3 0 0 1-6 0Z"/><path d="M36 62q5 7 0 10-5-3 0-10Z M84 62q5 7 0 10-5-3 0-10Z"/></g>`;
  return faceSvg(animal, "MISSING").replace("</svg>", tears + "</svg>");
}
