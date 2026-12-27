// 최근 24시간 PM2.5 선 그래프. 값이 없는 시간은 선을 끊습니다(이어서 추측하지 않음).
// 가리키거나 누르면, 또는 좌우 화살표로 그 시각의 값을 보여 주고, 같은 값을 표로도 볼 수 있습니다.
"use strict";

const LINE_COLOR = { 곰: "#9a5b2e", 토끼: "#7a5cd6", 여우: "#e07a1a" }; // 기본 3곳의 색
const COLORS = [...Object.values(LINE_COLOR), "#12a87a", "#bf2a7c"]; // 한 번에 5곳까지. 색각 이상에서도 구분되는지 검사한 다섯 색
const CHART_H = 172;
const PAD = { left: 30, right: 12, top: 10, bottom: 22 };

let chartData = null;
let chartWidth = 0;
let colorOf = {}; // 구 이름 → 선 색
let picked = []; // 범례에서 누른 구. 비어 있으면 모두 그림

function svgEl(tag, attrs, text) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}

// 세로축 간격: 눈금이 4칸을 넘지 않는 가장 작은 값
function axisStep(max) {
  return [5, 10, 20, 25, 50, 100, 200].find((s) => max <= s * 4) || Math.ceil(max / 4);
}

// 이어진 값끼리 묶음: [[[0, 12], [1, 13]], [[5, 20]]]
function segments(values) {
  const out = [];
  values.forEach((v, i) => {
    if (v === null) return;
    if (i && values[i - 1] !== null) out[out.length - 1].push([i, v]);
    else out.push([[i, v]]);
  });
  return out;
}

const hourText = (iso) => iso.slice(11, 13) + "시";

function renderChart(history) {
  const empty = !history || !history.series.some((s) => s.values.some((v) => v !== null));
  $("trend").hidden = empty;
  const width = $("plot").clientWidth;
  if (empty || (width === chartWidth && JSON.stringify(history) === JSON.stringify(chartData))) return; // 그대로면 다시 그리지 않음
  chartData = history;
  chartWidth = width;
  pickColors(history.series);

  $("legend").replaceChildren(...history.series.map((s) => {
    const li = el("li");
    const key = el("span", "key");
    key.style.background = colorOf[s.station];
    const face = el("span", "head");
    face.innerHTML = faceSvg(s.animal, null);
    const name = el("span");
    name.append(key, `(${s.animal})`, el("br"), s.station);
    const button = el("button");
    button.type = "button";
    button.dataset.station = s.station;
    button.onclick = () => {
      picked = picked.includes(s.station) ? picked.filter((x) => x !== s.station) : [...picked, s.station];
      drawPicked();
    };
    button.append(face, name);
    li.append(button);
    return li;
  }));
  picked = picked.filter((x) => history.series.some((s) => s.station === x)); // 언덕에서 뺀 구는 잊음
  drawPicked();
}

// 누른 동물의 선만. 하나도 누르지 않았으면 모두
function drawPicked() {
  for (const b of $("legend").querySelectorAll("button")) b.setAttribute("aria-pressed", picked.includes(b.dataset.station));
  $("legend").classList.toggle("picking", picked.length > 0);
  const shown = { ...chartData, series: chartData.series.filter((s) => !picked.length || picked.includes(s.station)) };
  drawPlot(shown, chartWidth);
  drawTable(shown);
}

// 이미 그린 구는 색을 그대로 두고, 새로 들어온 구에 남은 색을 줌
function pickColors(series) {
  const kept = Object.fromEntries(series.filter((s) => colorOf[s.station]).map((s) => [s.station, colorOf[s.station]]));
  for (const s of series) {
    const free = COLORS.filter((c) => !Object.values(kept).includes(c));
    kept[s.station] ??= free.includes(LINE_COLOR[s.animal]) ? LINE_COLOR[s.animal] : free.pop();
  }
  colorOf = kept;
}

function drawPlot({ hours, series }, width) {
  const step = axisStep(Math.max(1, ...series.flatMap((s) => s.values.filter((v) => v !== null))));
  const top = step * 4;
  const x = (i) => PAD.left + (i / (hours.length - 1)) * (width - PAD.left - PAD.right);
  const y = (v) => PAD.top + (1 - v / top) * (CHART_H - PAD.top - PAD.bottom);
  const svg = svgEl("svg", { width, height: CHART_H, "aria-hidden": "true" });

  for (let v = 0; v <= top; v += step) {
    svg.append(svgEl("line", { x1: PAD.left, x2: width - PAD.right, y1: y(v), y2: y(v), class: "grid" }),
      svgEl("text", { x: PAD.left - 6, y: y(v) + 4, "text-anchor": "end" }, v));
  }
  hours.forEach((h, i) => {
    if (Number(h.slice(11, 13)) % 6 === 0) svg.append(svgEl("text", { x: x(i), y: CHART_H - 5, "text-anchor": "middle" }, hourText(h)));
  });
  for (const s of series) {
    const color = colorOf[s.station];
    for (const seg of segments(s.values)) {
      if (seg.length > 1) svg.append(svgEl("polyline", { points: seg.map(([i, v]) => `${x(i)},${y(v)}`).join(" "), class: "line", stroke: color }));
      else svg.append(svgEl("circle", { cx: x(seg[0][0]), cy: y(seg[0][1]), r: 3, fill: color })); // 앞뒤가 빈 값 하나
    }
  }
  const cross = svgEl("line", { y1: PAD.top, y2: CHART_H - PAD.bottom, class: "cross", visibility: "hidden" });
  const dots = svgEl("g", {});
  svg.append(cross, dots);

  const tip = el("div", "tip");
  tip.hidden = true;
  const plot = $("plot");
  plot.replaceChildren(svg, tip);

  let at = hours.length - 1;
  const show = (i) => {
    at = Math.max(0, Math.min(hours.length - 1, i));
    cross.setAttribute("x1", x(at));
    cross.setAttribute("x2", x(at));
    cross.setAttribute("visibility", "visible");
    dots.replaceChildren(...series.filter((s) => s.values[at] !== null).map((s) =>
      svgEl("circle", { cx: x(at), cy: y(s.values[at]), r: 4.5, class: "dot", fill: colorOf[s.station] })));
    tip.replaceChildren(el("p", "", `${hours[at].slice(5, 10)} ${hourText(hours[at])}`), ...series.map((s) => {
      const row = el("p");
      const key = el("span", "key");
      key.style.background = colorOf[s.station];
      row.append(key, el("b", "", s.values[at] ?? "값 없음"), " " + s.station);
      return row;
    }));
    tip.hidden = false;
    const right = x(at) + 10;
    tip.style.left = (right + tip.offsetWidth > width ? x(at) - 10 - tip.offsetWidth : right) + "px";
  };
  const hide = () => {
    tip.hidden = true;
    cross.setAttribute("visibility", "hidden");
    dots.replaceChildren();
  };
  plot.onpointermove = plot.onpointerdown = (e) => {
    const px = e.clientX - plot.getBoundingClientRect().left;
    show(Math.round(((px - PAD.left) / (width - PAD.left - PAD.right)) * (hours.length - 1)));
  };
  plot.onpointerleave = (e) => { if (e.pointerType === "mouse") hide(); }; // 손가락은 떼어도 값이 남음
  plot.onfocus = () => { if (tip.hidden) show(at); };
  plot.onblur = hide;
  plot.onkeydown = (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    show(at + (e.key === "ArrowLeft" ? -1 : 1));
  };
}

function drawTable({ hours, series }) {
  const head = el("tr");
  head.append(el("th", "", "시각"), ...series.map((s) => el("th", "", s.station)));
  const rows = hours.map((h, i) => {
    const tr = el("tr");
    tr.append(el("td", "", `${h.slice(5, 10)} ${hourText(h)}`), ...series.map((s) => el("td", "", s.values[i] ?? "-")));
    return tr;
  });
  $("trend-table").replaceChildren(head, ...rows.reverse()); // 최근 시각이 위
}

window.addEventListener("resize", () => { if (chartData) renderChart(chartData); });
