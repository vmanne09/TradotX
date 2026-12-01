"""Minimal "scrub" line chart: big value on top, one clean line, no axes or grid.

Dragging or hovering across the line moves a crosshair and rewrites the headline value
and change for that moment; leaving the chart snaps back to the latest value. The line
is green when the window is up versus its baseline and red when it's down, and a dotted
rule marks the baseline (previous close on 1D, window start otherwise).

Rendered as a self-contained HTML component (inline SVG + JS), so scrubbing is instant
and never round-trips to the Python server.
"""
import json

import streamlit as st

UP = "#2ee59d"
DOWN = "#ff4d6d"
NEUTRAL = "#a6a18c"

_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600;700&display=swap" rel="stylesheet">
<style>
  :root { --bg: __BG__; --text: #f6f3e6; --muted: #a6a18c; --rule: #3a382c; }
  html, body { margin: 0; background: var(--bg); color: var(--text);
    font-family: Inter, system-ui, sans-serif; overflow: hidden; user-select: none; }
  .head { padding: 2px 2px 0; }
  .label { font-size: 13px; color: var(--muted); font-weight: 500; letter-spacing: .02em; }
  .value { font-family: "JetBrains Mono", monospace; font-size: __VALUE_SIZE__px; font-weight: 700; letter-spacing: -0.02em; line-height: 1.15;
    font-variant-numeric: tabular-nums; margin-top: 2px; }
  .change { font-family: "JetBrains Mono", monospace; font-size: 14px; font-weight: 600; margin-top: 4px; font-variant-numeric: tabular-nums; }
  .change .when { color: var(--muted); font-weight: 500; margin-left: 6px; }
  .wrap { position: relative; margin-top: 14px; }
  svg { display: block; width: 100%; touch-action: none; cursor: crosshair; }
  .stamp { position: absolute; top: -2px; font-size: 12px; color: var(--muted); white-space: nowrap;
    transform: translateX(-50%); pointer-events: none; opacity: 0; transition: opacity .12s; }
  .empty { color: var(--muted); font-size: 14px; padding: 60px 0; text-align: center; }
</style></head>
<body>
  <div class="head">
    <div class="label" id="label"></div>
    <div class="value" id="value"></div>
    <div class="change" id="change"><span id="delta"></span><span class="when" id="when"></span></div>
  </div>
  <div class="wrap" id="wrap">
    <div class="stamp" id="stamp"></div>
    <svg id="svg" height="__CHART_H__" role="img"></svg>
  </div>
<script>
const D = __DATA__;
const UP = "__UP__", DOWN = "__DOWN__", NEUTRAL = "__NEUTRAL__";
const svg = document.getElementById("svg"), wrap = document.getElementById("wrap");
const valueEl = document.getElementById("value"), deltaEl = document.getElementById("delta");
const whenEl = document.getElementById("when"), stamp = document.getElementById("stamp");
document.getElementById("label").textContent = D.label || "";
const fmtMoney = v => (v < 0 ? "-" : "") + "$" + Math.abs(v).toLocaleString("en-US",
  {minimumFractionDigits: 2, maximumFractionDigits: 2});
const fmtDelta = (v, base) => {
  const pct = base ? (v - base) / base * 100 : 0, d = v - base;
  return (d >= 0 ? "+" : "-") + fmtMoney(Math.abs(d)).replace("-", "") +
         " (" + (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%)";
};
const NS = "http://www.w3.org/2000/svg";
const el = (tag, attrs) => { const n = document.createElementNS(NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };

function setHead(i) {
  const v = D.values[i], base = D.baseline, last = i === D.values.length - 1;
  valueEl.textContent = fmtMoney(v);
  deltaEl.textContent = fmtDelta(v, base);
  const up = v > base, flat = Math.abs(v - base) < 1e-9;
  deltaEl.style.color = flat ? NEUTRAL : (up ? UP : DOWN);
  whenEl.textContent = last ? D.period_label : D.labels[i];
}

function draw() {
  svg.innerHTML = "";
  const n = D.values.length;
  if (n < 2) {
    wrap.innerHTML = '<div class="empty">' + (D.empty || "Not enough data for this range yet.") + '</div>';
    if (n === 1) setHead(0); return;
  }
  const W = wrap.clientWidth, H = +svg.getAttribute("height"), padT = 18, padB = 6;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const all = D.values.concat([D.baseline]);
  let lo = Math.min(...all), hi = Math.max(...all);
  if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  // Fixed x slots for intraday sessions so the line grows left-to-right through the day.
  // Intraday points sit at their time-of-day slot (D.xs), so gaps in thin stocks don't squash the line.
  const slots = Math.max(n, D.slots || n, D.xs ? Math.max(...D.xs) + 1 : 0);
  const xs = D.xs || D.values.map((_, i) => i);
  const x = i => (xs[i] / (slots - 1)) * W;
  const y = v => padT + (1 - (v - lo) / (hi - lo)) * (H - padT - padB);
  const lastV = D.values[n - 1];
  const color = Math.abs(lastV - D.baseline) < 1e-9 ? NEUTRAL : (lastV > D.baseline ? UP : DOWN);

  svg.appendChild(el("line", {x1: 0, x2: W, y1: y(D.baseline), y2: y(D.baseline),
    stroke: "var(--rule)", "stroke-width": 1.5, "stroke-dasharray": "1 5", "stroke-linecap": "round"}));
  let d = "";
  D.values.forEach((v, i) => { d += (i ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); });
  svg.appendChild(el("path", {d, fill: "none", stroke: color, "stroke-width": 2,
    "stroke-linejoin": "round", "stroke-linecap": "round"}));
  // Live end-point pulse.
  const end = el("circle", {cx: x(n - 1), cy: y(lastV), r: 4, fill: color});
  svg.appendChild(end);
  if (D.live) {
    const ring = el("circle", {cx: x(n - 1), cy: y(lastV), r: 4, fill: "none", stroke: color, "stroke-width": 2});
    ring.innerHTML = '<animate attributeName="r" from="4" to="12" dur="1.6s" repeatCount="indefinite"/>' +
                     '<animate attributeName="opacity" from="0.7" to="0" dur="1.6s" repeatCount="indefinite"/>';
    svg.appendChild(ring);
  }
  const cross = el("line", {y1: padT - 4, y2: H, stroke: "var(--muted)", "stroke-width": 1, opacity: 0});
  const dot = el("circle", {r: 5, fill: color, stroke: "var(--bg)", "stroke-width": 2, opacity: 0});
  svg.appendChild(cross); svg.appendChild(dot);

  const move = ev => {
    const r = svg.getBoundingClientRect();
    const px = Math.max(0, Math.min(W, (ev.clientX - r.left) * W / r.width));
    const slot = px / W * (slots - 1);
    let i = 0, best = Infinity;
    for (let k = 0; k < n; k++) { const dd = Math.abs(xs[k] - slot); if (dd < best) { best = dd; i = k; } }
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("opacity", 1);
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(D.values[i])); dot.setAttribute("opacity", 1);
    stamp.textContent = D.labels[i];
    stamp.style.left = Math.max(40, Math.min(W - 40, x(i))) + "px"; stamp.style.opacity = 1;
    setHead(i);
  };
  const leave = () => { cross.setAttribute("opacity", 0); dot.setAttribute("opacity", 0);
    stamp.style.opacity = 0; setHead(n - 1); };
  svg.onpointermove = move; svg.onpointerdown = move; svg.onpointerleave = leave;
  setHead(n - 1);
}
draw();
new ResizeObserver(() => draw()).observe(wrap);
</script></body></html>"""


def scrub_chart(values, labels, baseline, *, label="", period_label="", slots=None, xs=None, live=False,
                empty="", height=260, value_size=40, bg="#060606"):
    """Render the chart. `labels` are the per-point strings shown while scrubbing."""
    data = {
        "values": [round(float(v), 4) for v in values],
        "labels": list(labels),
        "baseline": float(baseline),
        "label": label,
        "period_label": period_label,
        "slots": slots,
        "xs": xs,
        "live": live,
        "empty": empty,
    }
    html = (_TEMPLATE.replace("__DATA__", json.dumps(data))
            .replace("__UP__", UP).replace("__DOWN__", DOWN).replace("__NEUTRAL__", NEUTRAL)
            .replace("__BG__", bg).replace("__CHART_H__", str(height))
            .replace("__VALUE_SIZE__", str(value_size)))
    st.iframe(html, height=height + value_size + 70)
