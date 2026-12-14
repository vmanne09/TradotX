"""Customizable dashboard: every section is a widget on a 12-column grid, laid out the way the user wants.

Click **Customize** in the sidebar to edit: drag a widget by its grip to move it, drag its bottom-right corner
to resize it (width snaps to the 12 columns, height is free or auto), remove it with x, and bring removed widgets
back from **Add widget**. Outside edit mode each widget keeps a minimize/expand chevron.

All of it happens in the browser. Moving, resizing, minimizing, removing and adding only rewrite one CSS
stylesheet, so nothing reruns on the server and nothing is rescanned. Widgets pack upward to fill gaps (a CSS
masonry grid with 4px rows; a ResizeObserver keeps each widget's row span equal to its height). The layout is
saved in the browser's localStorage, per tab, so each browser keeps its own.

Python only draws the widgets, in the order their data needs (a widget can feed another: the lookup feeds the
checklist); where they appear is up to the stylesheet.
"""
import html
import json
from dataclasses import dataclass
from typing import Callable

import streamlit as st

import theme

COLS = {"S": 4, "M": 6, "L": 8, "F": 12}  # default widths, in grid columns out of 12


@dataclass
class Tile:
    id: str
    title: str                      # widget name: minimized bar and the Add widget menu
    body: Callable[[], None]
    size: str = "F"                 # default width: S (1/3), M (1/2), L (2/3) or F (full)
    frame: bool = False             # True: the widget draws the bordered card (for sections that don't have one)
    first: bool = False             # True: its body runs before the others (it feeds them)
    show: bool = True               # False: left off the dashboard this run (e.g. a feature that's turned off)


A = theme.ACCENT
CSS = f"""<style>
[class*="st-key-txboard-"] {{ display:grid !important; grid-template-columns:repeat(12, minmax(0, 1fr));
  column-gap:16px; row-gap:16px; grid-auto-flow:row dense; align-items:start; }}
[class*="st-key-txboard-"] > div {{ grid-column:span 12; min-width:0; width:auto !important; }}
@media (max-width: 900px) {{ [class*="st-key-txboard-"] > div {{ grid-column:span 12 !important; }} }}
[class*="st-key-txt-"] {{ position:relative; gap:0 !important; }}
[class*="st-key-txt-"] > div:first-child, [class*="st-key-txt-"] > div:first-child *:not(.tx-notch):not(.tx-rs) {{
  position:static !important; }}
.tx-notch {{ position:absolute !important; top:-13px; right:16px; z-index:20; display:flex; align-items:center;
  gap:2px; padding:1px 4px; background:{theme.BG}; border:1px solid {theme.BORDER}; border-radius:8px;
  opacity:0; transition:opacity .15s; }}
[class*="st-key-txt-"]:hover .tx-notch, html[data-tx-edit] .tx-notch {{ opacity:1; }}
.tx-notch button, .tx-notch .tx-grip {{ all:unset; cursor:pointer; color:{theme.MUTED}; font-size:13px; line-height:20px;
  min-width:20px; text-align:center; border-radius:4px; }}
.tx-notch button:hover, .tx-notch .tx-grip:hover {{ color:{A}; background:{theme.ACCENT_SOFT}; }}
.tx-notch .tx-grip {{ cursor:grab; letter-spacing:-2px; }}
.tx-chev {{ display:inline-block; transition:transform .15s; }}
.tx-ed {{ display:none !important; }}
html[data-tx-edit] .tx-ed {{ display:inline-block !important; }}
html[data-tx-edit] .tx-noed {{ display:none !important; }}
.tx-min-title {{ display:none; align-items:center; font-family:'{theme.FONT_DISPLAY}', sans-serif; font-size:.78rem;
  font-weight:700; letter-spacing:.09em; text-transform:uppercase; color:{theme.MUTED}; padding:14px 18px;
  background:{theme.SURFACE}; border:1px solid {theme.BORDER}; border-radius:12px; }}
.tx-min-title::before {{ content:""; width:6px; height:6px; margin-right:9px; border:1px solid {A};
  transform:rotate(45deg); }}
.tx-rs {{ position:absolute !important; right:-3px; bottom:-3px; width:18px; height:18px; z-index:20;
  cursor:nwse-resize; border-right:3px solid {A}; border-bottom:3px solid {A}; border-bottom-right-radius:12px; }}
html[data-tx-edit] [class*="st-key-txt-"] {{ outline:1px dashed {theme.BORDER_HI}; outline-offset:5px; border-radius:12px; }}
html[data-tx-edit] [class*="st-key-txt-"]:hover {{ outline-color:{A}; }}
html[data-tx-drag], html[data-tx-drag] * {{ user-select:none !important; }}
.tx-board-bar {{ display:none; align-items:center; gap:8px; flex-wrap:wrap; padding:8px 12px; margin-bottom:6px;
  border:1px dashed {A}; border-radius:10px; background:{theme.ACCENT_SOFT}; color:{theme.TEXT}; font-size:.82rem; }}
html[data-tx-edit] .tx-board-bar {{ display:flex; }}
.tx-board-bar span {{ flex:1; color:{theme.MUTED}; }}
.tx-board-bar button, .tx-side-btn {{ all:unset; cursor:pointer; padding:5px 12px; border-radius:8px;
  border:1px solid {theme.BORDER_HI}; color:{theme.TEXT}; font-size:.82rem; background:{theme.SURFACE}; }}
.tx-board-bar button:hover, .tx-side-btn:hover {{ border-color:{A}; color:{A}; }}
.tx-board-bar button.tx-primary {{ background:{A}; color:#111; border-color:{A}; font-weight:600; }}
.tx-side-btn {{ display:flex; justify-content:center; gap:8px; box-sizing:border-box; width:100%; padding:8px 12px;
  border-radius:10px; }}
.tx-side-btn .on {{ display:none; }}
html[data-tx-edit] .tx-side-btn {{ background:{A}; color:#111; border-color:{A}; font-weight:600; }}
html[data-tx-edit] .tx-side-btn .on {{ display:inline; }}
html[data-tx-edit] .tx-side-btn .off {{ display:none; }}
#tx-add-menu {{ position:fixed; z-index:10000; min-width:240px; max-height:60vh; overflow:auto; padding:6px;
  background:{theme.SURFACE}; border:1px solid {theme.BORDER_HI}; border-radius:10px;
  box-shadow:0 12px 40px rgba(0,0,0,.6); font-family:Inter, sans-serif; font-size:.85rem; color:{theme.TEXT}; }}
#tx-add-menu button {{ all:unset; display:block; box-sizing:border-box; width:100%; padding:7px 10px; border-radius:6px;
  cursor:pointer; }}
#tx-add-menu button:hover {{ background:{theme.ACCENT_SOFT}; color:{A}; }}
#tx-add-menu .tx-empty-menu {{ padding:7px 10px; color:{theme.MUTED}; }}
</style>"""

SIDEBAR_BUTTON = ('<button class="tx-side-btn" data-tx="edit" title="Arrange the dashboard: move, resize, remove '
                  'and add widgets"><span class="off">⊞ Customize dashboard</span><span class="on">✓ Done '
                  'customizing</span></button>')


def defaults(tiles: list[Tile]) -> list[dict]:
    """The default layout the browser starts from: widgets in the listed order at their default widths."""
    return [{"id": t.id, "title": t.title, "w": COLS.get(t.size, 12)} for t in tiles if t.show]


def _notch(page: str, t: Tile) -> str:
    title = html.escape(t.title)
    return (f'<div class="tx-notch" data-page="{page}" data-tile="{t.id}">'
            f'<span class="tx-grip tx-ed" title="Drag to move">⠿⠿</span>'
            f'<button class="tx-ed" data-tx="auto" title="Auto height (fit the content)">↕</button>'
            f'<button data-tx="min" title="Minimize / expand"><span class="tx-chev">▾</span></button>'
            f'<button class="tx-ed" data-tx="hide" title="Remove from this tab (Add widget brings it back)">✕</button>'
            f'</div><div class="tx-min-title">{title}</div>'
            f'<div class="tx-rs tx-ed" data-page="{page}" data-tile="{t.id}" title="Drag to resize"></div>')


def _bar(page: str, tiles: list[Tile]) -> str:
    data = html.escape(json.dumps(defaults(tiles)))
    return (f'<div class="tx-board-bar" data-page="{page}" data-def="{data}"><span>Drag ⠿⠿ to move · drag the '
            f'yellow corner to resize · ✕ removes · ↕ fits the height to the content</span>'
            f'<button data-tx="add">＋ Add widget</button><button data-tx="reset">Reset this tab</button>'
            f'<button class="tx-primary" data-tx="done">Done</button></div>')


def board(page: str, tiles: list[Tile]):
    """Draw `tiles` as tab `page`'s dashboard. Layout (order, size, minimized, removed) is applied in the browser."""
    tiles = [t for t in tiles if t.show]
    if not tiles:
        return
    st.markdown(CSS + _bar(page, tiles), unsafe_allow_html=True)
    with st.container(key=f"txboard-{page}"):
        for t in sorted(tiles, key=lambda t: not t.first):  # data order; the stylesheet sets the visual order
            with st.container(key=f"txt-{page}-{t.id}"):
                st.markdown(_notch(page, t), unsafe_allow_html=True)
                with st.container(border=t.frame):
                    t.body()


# ------------------------------------------------------------------ browser side
# Runs in the app's page (injected once from a same-origin iframe). Delegated listeners, so it keeps working
# while Streamlit re-renders widgets; layout lives in one <style> per tab that React never touches.
JS = r"""
(function () {
  if (window.__txGrid) { window.__txGrid.scan(); return; }
  var D = document, KEY = 'tradotx.layout.v2', ROW = 4, GAP = 16;
  var store = {}; try { store = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  var heights = {}, drag = null, seen = new WeakSet(), queued = {};
  function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) {} }
  function bar(page) { return D.querySelector('.tx-board-bar[data-page="' + page + '"]'); }
  function defs(page) { var b = bar(page); try { return b ? JSON.parse(b.dataset.def) : null; } catch (e) { return null; } }
  function layout(page) {
    var d = defs(page); if (!d) return null;
    var s = store[page] || {}, ids = d.map(function (x) { return x.id; });
    var order = (s.order || []).filter(function (i) { return ids.indexOf(i) >= 0; });
    ids.forEach(function (id, n) {
      if (order.indexOf(id) >= 0) return;
      var at = 0;
      for (var k = n - 1; k >= 0; k--) { var j = order.indexOf(ids[k]); if (j >= 0) { at = j + 1; break; } }
      order.splice(at, 0, id);
    });
    var t = {};
    d.forEach(function (x) { var o = (s.tiles || {})[x.id] || {};
      t[x.id] = {w: o.w || x.w, h: o.h || 0, min: !!o.min, hide: !!o.hide, title: x.title}; });
    return {order: order, t: t};
  }
  function setTile(page, id, patch) {
    var s = store[page] = store[page] || {}; s.tiles = s.tiles || {};
    var o = s.tiles[id] = s.tiles[id] || {};
    for (var k in patch) o[k] = patch[k];
  }
  function styleEl(page) {
    var id = 'tx-layout-' + page, el = D.getElementById(id);
    if (!el) { el = D.createElement('style'); el.id = id; D.head.appendChild(el); }
    return el;
  }
  function render(page) {
    var L = layout(page); if (!L) return;
    var b = '.st-key-txboard-' + page, css = b + '{grid-auto-rows:' + ROW + 'px;row-gap:0 !important}';
    L.order.forEach(function (id, n) {
      var t = L.t[id], tc = '.st-key-txt-' + page + '-' + id, sel = b + '>div:has(>' + tc + ')';
      if (t.hide) { css += sel + '{display:none !important}'; return; }
      var h = heights[page + '/' + id] || 0;
      css += sel + '{grid-column:span ' + t.w + ';order:' + n + ';grid-row-end:span ' + Math.max(1, Math.ceil((h + GAP) / ROW)) + '}';
      if (t.min) css += tc + '>div:not(:first-child){display:none !important}' + tc + ' .tx-min-title{display:flex !important}'
                     + tc + ' .tx-chev{transform:rotate(-90deg)}';
      else if (t.h) css += tc + '>div:last-child{height:' + t.h + 'px;overflow:auto}';
      if (drag && drag.page === page && drag.id === id) css += tc + '{opacity:.55;outline:2px solid #ffd60a !important}';
    });
    css += '@media (max-width:900px){' + b + '>div{grid-column:span 12 !important}}';
    var el = styleEl(page); if (el.textContent !== css) el.textContent = css;
  }
  function later(page) {
    if (queued[page]) return; queued[page] = true;
    requestAnimationFrame(function () { queued[page] = false; render(page); });
  }
  function parse(el) {
    var c = (el.getAttribute && el.getAttribute('class')) || '', m = c.match(/st-key-txt-([a-z0-9_]+)-([a-z0-9_]+)/i);
    return m ? {page: m[1], id: m[2]} : null;
  }
  var ro = new ResizeObserver(function (entries) {
    entries.forEach(function (e) { var p = parse(e.target); if (!p) return;
      var h = Math.round(e.target.getBoundingClientRect().height);
      if (heights[p.page + '/' + p.id] !== h) { heights[p.page + '/' + p.id] = h; later(p.page); } });
  });
  function scan() {
    D.querySelectorAll('[class*="st-key-txt-"]').forEach(function (el) { if (!seen.has(el)) { seen.add(el); ro.observe(el); } });
    D.querySelectorAll('.tx-board-bar[data-page]').forEach(function (b) { render(b.dataset.page); });
  }
  var pending = null;
  new MutationObserver(function () { if (pending) return; pending = setTimeout(function () { pending = null; scan(); }, 120); })
    .observe(D.body, {childList: true, subtree: true});

  function closeMenu() { var m = D.getElementById('tx-add-menu'); if (m) m.remove(); }
  function openMenu(btn, page) {
    closeMenu();
    var L = layout(page), m = D.createElement('div'); m.id = 'tx-add-menu';
    var hidden = L.order.filter(function (id) { return L.t[id].hide; });
    if (!hidden.length) m.innerHTML = '<div class="tx-empty-menu">Every widget is already on this tab.</div>';
    hidden.forEach(function (id) {
      var b = D.createElement('button'); b.textContent = '＋ ' + L.t[id].title;
      b.dataset.tx = 'show'; b.dataset.page = page; b.dataset.tile = id; m.appendChild(b);
    });
    var r = btn.getBoundingClientRect();
    m.style.top = (r.bottom + 6) + 'px'; m.style.left = Math.max(8, Math.min(r.left, innerWidth - 260)) + 'px';
    D.body.appendChild(m);
  }
  function setEdit(on) {
    if (on) D.documentElement.setAttribute('data-tx-edit', ''); else D.documentElement.removeAttribute('data-tx-edit');
    closeMenu();
  }

  D.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('[data-tx]');
    if (!a) { if (!(e.target.closest && e.target.closest('#tx-add-menu'))) closeMenu(); return; }
    e.preventDefault(); e.stopPropagation();
    var act = a.dataset.tx, n = a.closest('.tx-notch'), bb = a.closest('.tx-board-bar');
    var page = (n && n.dataset.page) || (bb && bb.dataset.page) || a.dataset.page, id = (n && n.dataset.tile) || a.dataset.tile;
    if (act === 'edit') return setEdit(!D.documentElement.hasAttribute('data-tx-edit'));
    if (act === 'done') return setEdit(false);
    if (act === 'add') return openMenu(a, page);
    if (act === 'reset') { delete store[page]; save(); return render(page); }
    var L = layout(page); if (!L) return;
    if (act === 'min') setTile(page, id, {min: !L.t[id].min});
    else if (act === 'hide') setTile(page, id, {hide: true, min: false});
    else if (act === 'auto') setTile(page, id, {h: 0});
    else if (act === 'show') { setTile(page, id, {hide: false}); closeMenu(); }
    save(); render(page);
  }, true);

  D.addEventListener('pointerdown', function (e) {
    if (!D.documentElement.hasAttribute('data-tx-edit') || !e.target.closest) return;
    var g = e.target.closest('.tx-grip'), rs = e.target.closest('.tx-rs');
    if (!g && !rs) return;
    var src = g ? g.closest('.tx-notch') : rs, page = src.dataset.page, id = src.dataset.tile;
    var tile = D.querySelector('.st-key-txt-' + page + '-' + id), board = D.querySelector('.st-key-txboard-' + page);
    if (!tile || !board) return;
    e.preventDefault(); e.stopPropagation();
    var L = layout(page), body = tile.lastElementChild;
    drag = {kind: g ? 'move' : 'size', page: page, id: id, x: e.clientX, y: e.clientY, w: L.t[id].w,
            h: L.t[id].h || (body ? body.getBoundingClientRect().height : 200), fixed: !!L.t[id].h,
            col: (board.getBoundingClientRect().width + GAP) / 12, board: board};
    D.documentElement.setAttribute('data-tx-drag', '');
    render(page);
  }, true);

  D.addEventListener('pointermove', function (e) {
    if (!drag) return;
    e.preventDefault();
    var page = drag.page, L = layout(page);
    if (drag.kind === 'size') {
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      var w = Math.max(2, Math.min(12, Math.round(drag.w + dx / drag.col)));
      var patch = {w: w};
      if (drag.fixed || Math.abs(dy) > 14) { drag.fixed = true; patch.h = Math.max(80, Math.round((drag.h + dy) / 10) * 10); }
      setTile(page, drag.id, patch); return later(page);
    }
    var els = D.elementsFromPoint(e.clientX, e.clientY), over = null, overEl = null;
    for (var i = 0; i < els.length; i++) { var p = parse(els[i]);
      if (p && p.page === page) { if (p.id !== drag.id) { over = p.id; overEl = els[i]; } break; } }
    if (!over) return;
    var r = overEl.getBoundingClientRect(), wide = r.width > drag.board.getBoundingClientRect().width * 0.7;
    var after = wide ? e.clientY > r.top + r.height / 2 : e.clientX > r.left + r.width / 2;
    var order = L.order.slice(), from = order.indexOf(drag.id);
    order.splice(from, 1);
    var to = order.indexOf(over) + (after ? 1 : 0);
    order.splice(to, 0, drag.id);
    if (order.join() === L.order.join()) return;
    store[page] = store[page] || {}; store[page].order = order;
    later(page);
  }, true);

  function endDrag() {
    if (!drag) return;
    var page = drag.page; drag = null;
    D.documentElement.removeAttribute('data-tx-drag');
    save(); render(page);
  }
  D.addEventListener('pointerup', endDrag, true);
  D.addEventListener('pointercancel', endDrag, true);
  D.addEventListener('keydown', function (e) { if (e.key === 'Escape') setEdit(false); });

  window.__txGrid = {scan: scan, render: render};
  scan();
})();
"""

SCRIPT = ("<script>(function(){var w=window.parent;if(w.__txGrid){w.__txGrid.scan();return;}"
          "var s=w.document.createElement('script');s.textContent=" + json.dumps(JS).replace("</", "<\\/")
          + ";w.document.head.appendChild(s);})();</script>")
