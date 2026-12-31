/* Filed Map: interactive picture of the file tree. Data: GET /api/map. Colours come from the account theme (--theme-*).
   Everything can be measured by size or by number of files (the "Measure by" box); dates are when files were ADDED to
   Filed, not the modified date they carry from wherever they were copied from. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var canvas = $("atlas-canvas"), stage = $("atlas-stage");
  if (!canvas || !stage) { return; }
  var ctx = canvas.getContext("2d");
  var tip = $("atlas-tip"), status = $("atlas-status");
  var TYPE_NAMES = ["Video", "Audio", "Images", "Documents", "Code", "Archives", "Data", "Other"];
  var HEADER = 16;

  var S = { data: null, root: null, stack: [], view: "treemap", color: "type", measure: "bytes", range: 30, hover: null,
            selected: null, hits: [], arcs: [], geo: null, ageMin: 0, ageMax: 1, anim: 1 };
  var P = null;       // palette, rebuilt from the theme on every full render

  /* ---------- small helpers ---------- */
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function grouped(n) { return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ","); }
  function sizeLabel(value) {
    var units = ["B", "KB", "MB", "GB", "TB", "PB"], amount = Math.max(0, Number(value) || 0), i = 0;
    while (amount >= 1024 && i < units.length - 1) { amount /= 1024; i += 1; }
    return i === 0 ? grouped(amount) + " B" : amount.toFixed(amount >= 100 ? 0 : 1) + " " + units[i];
  }
  /* the measure: every size in the picture is either bytes or a number of files */
  function val(node) { return S.measure === "count" ? (node.f !== undefined ? node.f : 1) : (node.s || 0); }
  function countLabel(n) { return grouped(n) + (Math.round(n) === 1 ? " file" : " files"); }
  function fmtVal(node) { return S.measure === "count" ? countLabel(val(node)) : sizeLabel(node.s); }
  function fmtNum(n) { return S.measure === "count" ? countLabel(n) : sizeLabel(n); }
  function dateShort(ts) {
    return ts ? new Date(ts * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "—";
  }
  function dateLabel(ts) {
    if (!ts) { return "—"; }
    var d = new Date(ts * 1000), ms = Date.now() - d.getTime(), days = Math.floor(ms / 86400000), hrs = Math.floor(ms / 3600000);
    var rel = hrs < 1 ? "just now" : days < 1 ? hrs + (hrs === 1 ? " hour ago" : " hours ago") : days === 1 ? "yesterday" :
      days < 60 ? days + " days ago" : days < 730 ? Math.round(days / 30) + " months ago" : Math.round(days / 365) + " years ago";
    return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) + " (" + rel + ")";
  }
  function themeVar(name, fallback) {
    var value = getComputedStyle(document.documentElement).getPropertyValue(name);
    return value && value.trim() ? value.trim() : fallback;
  }
  function parseColor(text, fallback) {
    var m = /^#([0-9a-f]{3})$/i.exec(text) || /^#([0-9a-f]{6})$/i.exec(text), v;
    if (m) {
      v = m[1].length === 3 ? m[1].replace(/(.)/g, "$1$1") : m[1];
      return [parseInt(v.slice(0, 2), 16), parseInt(v.slice(2, 4), 16), parseInt(v.slice(4, 6), 16)];
    }
    m = /^rgba?\(\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)/i.exec(text);
    if (m) { return [Math.round(+m[1]), Math.round(+m[2]), Math.round(+m[3])]; }
    return fallback;
  }
  function rgb(c, a) { return a === undefined ? "rgb(" + c[0] + "," + c[1] + "," + c[2] + ")" : "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + a + ")"; }
  function mix(a, b, t) { return [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t), Math.round(a[2] + (b[2] - a[2]) * t)]; }
  function luminance(c) { return (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255; }
  function toHsl(c) {
    var r = c[0] / 255, g = c[1] / 255, b = c[2] / 255, mx = Math.max(r, g, b), mn = Math.min(r, g, b), h = 0, s = 0, l = (mx + mn) / 2, d = mx - mn;
    if (d) {
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      h *= 60;
    }
    return [h, s, l];
  }
  function fromHsl(h, s, l) {
    h = ((h % 360) + 360) % 360;
    var c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs((h / 60) % 2 - 1)), m = l - c / 2, r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; } else if (h < 120) { r = x; g = c; } else if (h < 180) { g = c; b = x; }
    else if (h < 240) { g = x; b = c; } else if (h < 300) { r = x; b = c; } else { r = c; b = x; }
    return [Math.round((r + m) * 255), Math.round((g + m) * 255), Math.round((b + m) * 255)];
  }

  /* The palette is derived from the account theme: the type colours are rotations of the accent hue, tuned for a
     light or dark page, so the map always looks like part of whichever Filed theme is active. */
  function buildPalette() {
    var bg = parseColor(themeVar("--theme-page-bg", "#111111"), [17, 17, 17]);
    var panel = parseColor(themeVar("--theme-panel-bg", "#181818"), [24, 24, 24]);
    var text = parseColor(themeVar("--theme-text", "#dddddd"), [221, 221, 221]);
    var muted = parseColor(themeVar("--theme-muted", "#888888"), [136, 136, 136]);
    var accent = parseColor(themeVar("--theme-accent", "#8db8ff"), [141, 184, 255]);
    var border = parseColor(themeVar("--theme-subtle-border", "#333333"), [51, 51, 51]);
    var dark = luminance(bg) < 0.5, hsl = toHsl(accent), cats = [], dim = [], i;
    var sat = Math.min(0.58, Math.max(0.36, hsl[1] * 0.75)), light = dark ? 0.55 : 0.5;
    for (i = 0; i < 8; i++) {
      cats.push(i === 7 ? mix(muted, bg, dark ? 0.15 : 0.1) : fromHsl(hsl[0] + i * 47, sat, light));
      dim.push(mix(cats[i], bg, 0.35));
    }
    P = { bg: bg, panel: panel, text: text, muted: muted, accent: accent, border: border, dark: dark, cats: cats, dim: dim,
          font: getComputedStyle(document.body).fontFamily || "sans-serif" };
  }
  function ageColor(ts, soft) {
    var span = Math.max(1, S.ageMax - S.ageMin), t = Math.pow(Math.min(1, Math.max(0, (ts - S.ageMin) / span)), 0.7);
    var old = mix(P.muted, P.bg, 0.45), col = mix(old, P.accent, t);
    return soft ? mix(col, P.bg, 0.3) : col;
  }
  function nodeColor(node, soft) {
    if (S.color === "age") { return ageColor(node.m || 0, soft); }
    var t = node.t == null ? 7 : node.t;
    return soft ? P.dim[t] : P.cats[t];
  }

  /* ---------- tree helpers ---------- */
  function isFolder(n) { return n.f !== undefined && !n.o; }
  function prepare(node, parent) {
    node._p = parent;
    if (node.c) { for (var i = 0; i < node.c.length; i++) { prepare(node.c[i], node); } }
  }
  function pathOf(node) {
    var parts = [];
    while (node && node._p) { parts.unshift(node.n); node = node._p; }
    return parts.join("/");
  }
  function current() { return S.stack[S.stack.length - 1]; }
  function setRoot(node) {
    var chain = [];
    while (node) { chain.unshift(node); node = node._p; }
    S.stack = chain; S.selected = null; S.hover = null;
    crumbs(); selectedPanel(); animate(); syncUrl();
  }
  function up() { if (S.stack.length > 1) { setRoot(S.stack[S.stack.length - 2]); } }
  function openUrl(path) { return "/?path=" + encodeURIComponent(path); }
  function parentDir(path) { var i = path.lastIndexOf("/"); return i < 0 ? "" : path.slice(0, i); }

  /* ---------- squarified treemap layout ---------- */
  function squarify(items, x, y, w, h) {
    var out = [], total = 0, i;
    items = items.filter(function (n) { return val(n) > 0; });
    for (i = 0; i < items.length; i++) { total += val(items[i]); }
    if (total <= 0 || w <= 0 || h <= 0) { return out; }
    var scale = (w * h) / total, list = items.map(function (n) { return { node: n, area: val(n) * scale }; });
    var row = [], rowArea = 0, idx = 0;
    function worst(areas, sum, side) {
      var mx = 0, mn = Infinity, j, s2 = side * side, sum2 = sum * sum;
      for (j = 0; j < areas.length; j++) { if (areas[j] > mx) { mx = areas[j]; } if (areas[j] < mn) { mn = areas[j]; } }
      return Math.max(s2 * mx / sum2, sum2 / (s2 * mn));
    }
    function flush() {
      var side = Math.min(w, h), thick = side > 0 ? rowArea / side : 0, offset = 0, j, r, len;
      for (j = 0; j < row.length; j++) {
        r = row[j];
        if (w >= h) { len = thick > 0 ? r.area / thick : 0; out.push({ node: r.node, x: x, y: y + offset, w: thick, h: len }); }
        else { len = thick > 0 ? r.area / thick : 0; out.push({ node: r.node, x: x + offset, y: y, w: len, h: thick }); }
        offset += len;
      }
      if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
      row = []; rowArea = 0;
    }
    while (idx < list.length) {
      var item = list[idx], side = Math.min(w, h);
      if (side <= 0) { break; }
      var areas = row.map(function (r) { return r.area; });
      if (!row.length || worst(areas.concat(item.area), rowArea + item.area, side) <= worst(areas, rowArea, side)) {
        row.push(item); rowArea += item.area; idx += 1;
      } else { flush(); }
    }
    if (row.length) { flush(); }
    return out;
  }

  /* ---------- canvas plumbing ---------- */
  var W = 0, H = 0, raf = 0, animStart = 0;
  function resize() {
    var rect = stage.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    W = Math.max(200, Math.floor(rect.width)); H = Math.max(200, Math.floor(rect.height));
    canvas.width = Math.floor(W * dpr); canvas.height = Math.floor(H * dpr);
    canvas.style.width = W + "px"; canvas.style.height = H + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function animate() {
    S.anim = 0; animStart = 0;
    if (!raf) { raf = requestAnimationFrame(frame); }
  }
  function frame(ts) {
    raf = 0;
    if (!animStart) { animStart = ts; }
    S.anim = Math.min(1, (ts - animStart) / 260);
    draw(true);
    if (S.anim < 1) { raf = requestAnimationFrame(frame); }
  }
  function ease(t) { return 1 - Math.pow(1 - t, 3); }

  function draw(rebuild) {
    if (!S.data || (S.view !== "treemap" && S.view !== "sunburst")) { return; }
    if (!P || rebuild) { buildPalette(); }
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = rgb(P.bg); ctx.fillRect(0, 0, W, H);
    ctx.save();
    var k = ease(S.anim);
    ctx.globalAlpha = 0.25 + 0.75 * k;
    if (k < 1) { ctx.translate(W / 2, H / 2); ctx.scale(0.97 + 0.03 * k, 0.97 + 0.03 * k); ctx.translate(-W / 2, -H / 2); }
    if (S.view === "treemap") { drawTreemap(); } else { drawSunburst(); }
    ctx.restore();
    drawOutline(S.selected, 2, rgb(P.accent));
    if (S.hover && S.hover !== S.selected) { drawOutline(S.hover, 1.5, rgb(P.text)); }
  }

  function fitText(text, maxWidth) {
    if (ctx.measureText(text).width <= maxWidth) { return text; }
    var lo = 0, hi = text.length;
    while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (ctx.measureText(text.slice(0, mid) + "…").width <= maxWidth) { lo = mid; } else { hi = mid - 1; } }
    return lo > 0 ? text.slice(0, lo) + "…" : "";
  }
  function textOn(col) { return luminance(col) > 0.58 ? "rgba(10,10,10,0.88)" : "rgba(255,255,255,0.94)"; }

  /* ---------- treemap ---------- */
  function drawTreemap() {
    S.hits = [];
    var root = current();
    ctx.font = "12px " + P.font; ctx.textBaseline = "middle";
    lay(root, 0, 0, W, H, 0);
    function lay(node, x, y, w, h, depth) {
      if (!node.c) { return; }
      var rects = squarify(node.c, x, y, w, h), i, r, k, col, inner;
      for (i = 0; i < rects.length; i++) {
        r = rects[i]; k = r.node;
        if (r.w < 1.5 || r.h < 1.5) { continue; }
        S.hits.push({ x: r.x, y: r.y, w: r.w, h: r.h, node: k });
        if (k.c && r.w > 34 && r.h > HEADER + 10 && depth < 6) {
          ctx.fillStyle = rgb(mix(P.panel, P.bg, 0.2)); ctx.fillRect(r.x, r.y, r.w, r.h);
          col = nodeColor(k, true);
          ctx.fillStyle = rgb(col, 0.9); ctx.fillRect(r.x, r.y, r.w, HEADER);
          ctx.fillStyle = textOn(col);
          ctx.save(); ctx.beginPath(); ctx.rect(r.x, r.y, r.w, HEADER); ctx.clip();
          ctx.font = "600 11px " + P.font;
          ctx.fillText(fitText(k.n + "  " + fmtVal(k), r.w - 8), r.x + 5, r.y + HEADER / 2 + 0.5);
          ctx.restore(); ctx.font = "12px " + P.font;
          ctx.strokeStyle = rgb(P.bg); ctx.lineWidth = 1; ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
          lay(k, r.x + 2, r.y + HEADER, r.w - 4, r.h - HEADER - 2, depth + 1);
        } else {
          col = nodeColor(k, !!k.o || (isFolder(k)));
          ctx.fillStyle = rgb(col); ctx.fillRect(r.x, r.y, r.w, r.h);
          ctx.strokeStyle = rgb(P.bg); ctx.lineWidth = 1; ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
          if (r.w > 46 && r.h > 16) {
            ctx.save(); ctx.beginPath(); ctx.rect(r.x, r.y, r.w, r.h); ctx.clip();
            ctx.fillStyle = textOn(col);
            ctx.fillText(fitText(k.n, r.w - 8), r.x + 5, r.y + 9);
            if (r.h > 32) { ctx.globalAlpha *= 0.72; ctx.fillText(fitText(fmtVal(k), r.w - 8), r.x + 5, r.y + 24); }
            ctx.restore();
          }
        }
      }
    }
  }

  /* ---------- sunburst ---------- */
  var RINGS = 5;
  function drawSunburst() {
    S.arcs = [];
    var root = current(), cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 - 8, r0 = R * 0.2, ringW = (R - r0) / RINGS;
    S.geo = { cx: cx, cy: cy, r0: r0, ringW: ringW, R: R };
    var start = -Math.PI / 2;
    (function walk(node, a0, a1, level) {
      if (level >= RINGS || !node.c || val(node) <= 0) { return; }
      var a = a0, i, k, span, inner, outer, col;
      for (i = 0; i < node.c.length; i++) {
        k = node.c[i]; span = (a1 - a0) * val(k) / val(node);
        if (span > 0.004) {
          inner = r0 + level * ringW; outer = inner + ringW - 1;
          col = nodeColor(k, !!k.o || (isFolder(k) && !k.c));
          ctx.beginPath(); ctx.arc(cx, cy, outer, a, a + span, false); ctx.arc(cx, cy, inner, a + span, a, true); ctx.closePath();
          ctx.fillStyle = rgb(col); ctx.fill(); ctx.strokeStyle = rgb(P.bg); ctx.lineWidth = 1; ctx.stroke();
          S.arcs.push({ node: k, a0: a, a1: a + span, level: level, inner: inner, outer: outer });
          walk(k, a, a + span, level + 1);
        }
        a += span;
      }
    })(root, start, start + Math.PI * 2, 0);
    ctx.beginPath(); ctx.arc(cx, cy, r0 - 3, 0, Math.PI * 2); ctx.fillStyle = rgb(P.panel); ctx.fill();
    ctx.strokeStyle = rgb(P.border); ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = rgb(P.text); ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.font = "600 14px " + P.font; ctx.fillText(fitText(root.n || "All files", r0 * 1.6), cx, cy - 9);
    ctx.font = "12px " + P.font; ctx.fillStyle = rgb(P.muted); ctx.fillText(fmtVal(root), cx, cy + 10);
    ctx.fillText(S.stack.length > 1 ? "click to go up" : "", cx, cy + 26);
    ctx.textAlign = "start";
  }

  function drawOutline(node, width, color) {
    if (!node) { return; }
    var i, h, a;
    ctx.save(); ctx.strokeStyle = color; ctx.lineWidth = width;
    if (S.view === "treemap") {
      for (i = S.hits.length - 1; i >= 0; i--) {
        h = S.hits[i];
        if (h.node === node) { ctx.strokeRect(h.x + 1, h.y + 1, Math.max(0, h.w - 2), Math.max(0, h.h - 2)); break; }
      }
    } else if (S.geo) {
      for (i = 0; i < S.arcs.length; i++) {
        a = S.arcs[i];
        if (a.node === node) {
          ctx.beginPath(); ctx.arc(S.geo.cx, S.geo.cy, a.outer, a.a0, a.a1, false); ctx.arc(S.geo.cx, S.geo.cy, a.inner, a.a1, a.a0, true);
          ctx.closePath(); ctx.stroke(); break;
        }
      }
    }
    ctx.restore();
  }

  /* ---------- hit testing and interaction ---------- */
  function pick(x, y) {
    var i, h, a, dx, dy, r, ang;
    if (S.view === "treemap") {
      for (i = S.hits.length - 1; i >= 0; i--) {
        h = S.hits[i];
        if (x >= h.x && x < h.x + h.w && y >= h.y && y < h.y + h.h) { return h.node; }
      }
      return null;
    }
    if (!S.geo) { return null; }
    dx = x - S.geo.cx; dy = y - S.geo.cy; r = Math.sqrt(dx * dx + dy * dy);
    if (r < S.geo.r0) { return "center"; }
    ang = Math.atan2(dy, dx); if (ang < -Math.PI / 2) { ang += Math.PI * 2; }
    for (i = 0; i < S.arcs.length; i++) {
      a = S.arcs[i];
      if (r >= a.inner && r <= a.outer + 1 && ang >= a.a0 && ang < a.a1) { return a.node; }
    }
    return null;
  }
  function pointer(evt) {
    var rect = canvas.getBoundingClientRect();
    return { x: evt.clientX - rect.left, y: evt.clientY - rect.top };
  }
  function showTip(node, evt) {
    if (!node || node === "center") { tip.hidden = true; return; }
    clear(tip);
    tip.appendChild(el("strong", "", node.o ? node.n : (node.n || "All files")));
    var path = pathOf(node);
    if (path && !node.o) { tip.appendChild(el("span", "atlas-tip-path", "/" + path)); }
    var whole = val(current()), share = whole > 0 ? (val(node) / whole * 100) : 0;
    tip.appendChild(el("span", "", fmtVal(node) + "  ·  " + (share >= 10 ? share.toFixed(0) : share.toFixed(1)) + "% of view"));
    tip.appendChild(el("span", "", S.measure === "count" ? sizeLabel(node.s) : (node.f !== undefined ? countLabel(node.f) : "")));
    if (node.m) { tip.appendChild(el("span", "", (node.f !== undefined ? "Last added " : "Added ") + dateLabel(node.m))); }
    if (node.d && Math.abs(node.d - node.m) > 86400) { tip.appendChild(el("span", "atlas-tip-path", "File's own date " + dateShort(node.d))); }
    if (isFolder(node) && !node.c) { tip.appendChild(el("span", "atlas-tip-path", "Too small to expand; open it in Files")); }
    tip.hidden = false;
    var rect = stage.getBoundingClientRect(), x = evt.clientX - rect.left + 14, y = evt.clientY - rect.top + 14;
    if (x + tip.offsetWidth > rect.width - 6) { x = evt.clientX - rect.left - tip.offsetWidth - 14; }
    if (y + tip.offsetHeight > rect.height - 6) { y = evt.clientY - rect.top - tip.offsetHeight - 14; }
    tip.style.left = Math.max(4, x) + "px"; tip.style.top = Math.max(4, y) + "px";
  }
  canvas.addEventListener("mousemove", function (evt) {
    var p = pointer(evt), node = pick(p.x, p.y);
    canvas.style.cursor = node ? "pointer" : "default";
    var next = node === "center" ? null : node;
    if (next !== S.hover) { S.hover = next; draw(false); }
    showTip(node, evt);
  });
  canvas.addEventListener("mouseleave", function () { tip.hidden = true; if (S.hover) { S.hover = null; draw(false); } });
  canvas.addEventListener("click", function (evt) {
    var p = pointer(evt), node = pick(p.x, p.y);
    if (node === "center") { up(); return; }
    if (!node) { return; }
    // Click drills into the folder block under the cursor one level at a time; Shift-click (or a block with nothing
    // to expand) inspects exactly what is under the cursor.
    var top = node;
    while (top._p && top._p !== current()) { top = top._p; }
    if (!evt.shiftKey && top.c) { setRoot(top); tip.hidden = true; return; }
    S.selected = evt.shiftKey ? node : top; selectedPanel(); draw(false);
  });
  canvas.addEventListener("contextmenu", function (evt) { evt.preventDefault(); up(); });
  stage.setAttribute("tabindex", "0");
  stage.addEventListener("keydown", function (evt) {
    if (evt.key === "Escape" || evt.key === "Backspace") { evt.preventDefault(); up(); }
  });

  /* ---------- panels ---------- */
  function crumbs() {
    var box = $("atlas-crumbs"), i;
    clear(box);
    S.stack.forEach(function (node, i) {
      if (i > 0) { box.appendChild(el("span", "atlas-sep", "/")); }
      var last = i === S.stack.length - 1, btn = el("button", "atlas-crumb" + (last ? " atlas-crumb-last" : ""), node.n || "All files");
      btn.type = "button";
      if (!last) { btn.addEventListener("click", function () { setRoot(node); }); } else { btn.disabled = true; }
      box.appendChild(btn);
    });
    if (S.data && S.data.truncated) { box.appendChild(el("span", "atlas-note", "Scan stopped early: showing part of the tree")); }
  }
  function selectedPanel() {
    var box = $("atlas-selected"), node = S.selected || current(), path = pathOf(node);
    clear(box);
    box.appendChild(el("strong", "atlas-sel-name", node.o ? node.n : (node.n || "All files")));
    box.appendChild(el("div", "atlas-sel-path", "/" + path));
    var rows = [["Size", sizeLabel(node.s)]];
    if (node.f !== undefined) { rows.push(["Files", grouped(node.f)]); }
    if (node.m) { rows.push([node.f !== undefined ? "Last added" : "Added", dateLabel(node.m)]); }
    if (node.d && Math.abs(node.d - node.m) > 86400) { rows.push(["File's own date", dateShort(node.d)]); }
    if (node.t != null && !node.o) { rows.push(["Mostly", TYPE_NAMES[node.t] || "Other"]); }
    var list = el("dl", "atlas-sel-list");
    rows.forEach(function (row) { list.appendChild(el("dt", "", row[0])); list.appendChild(el("dd", "", row[1])); });
    box.appendChild(list);
    var actions = el("div", "atlas-sel-actions");
    if (node.c && node !== current()) {
      var zoom = el("button", "atlas-btn", "Zoom in"); zoom.type = "button";
      zoom.addEventListener("click", function () { setRoot(node); }); actions.appendChild(zoom);
    }
    if (!node.o) {
      var link = el("a", "atlas-btn", isFolder(node) || !node._p ? "Open in Files" : "Show in Files");
      link.href = openUrl(isFolder(node) || !node._p ? path : parentDir(path)); actions.appendChild(link);
    }
    box.appendChild(actions);
  }
  function legend() {
    var box = $("atlas-legend"), stats = S.data.stats, names = S.data.categories;
    clear(box);
    if (S.color === "age") {
      var bar = el("div", "atlas-age-bar"); bar.style.background = "linear-gradient(90deg," + rgb(ageColor(S.ageMin)) + "," + rgb(ageColor(S.ageMax)) + ")";
      box.appendChild(bar);
      var labels = el("div", "atlas-age-labels"); labels.appendChild(el("span", "", dateShort(S.ageMin)));
      labels.appendChild(el("span", "", dateShort(S.ageMax))); box.appendChild(labels);
      return;
    }
    names.forEach(function (name, i) {
      var total = (stats.types[name] || [0, 0]);
      if (!total[1]) { return; }
      var row = el("div", "atlas-legend-row"), sw = el("span", "atlas-swatch");
      sw.style.background = rgb(P.cats[i]);
      row.appendChild(sw); row.appendChild(el("span", "atlas-legend-name", TYPE_NAMES[i]));
      row.appendChild(el("span", "atlas-legend-size", S.measure === "count" ? countLabel(total[1]) : sizeLabel(total[0])));
      box.appendChild(row);
    });
  }
  function sideLists() {
    var st = S.data.stats, list = $("atlas-biggest"), items, recent = $("atlas-recent");
    clear(list); clear(recent);
    if (S.measure === "count") {
      $("atlas-biggest-title").textContent = "Busiest folders";
      items = st.busiest || [];
      items.forEach(function (item) {
        var li = el("li"), name = item[0] ? item[0].slice(item[0].lastIndexOf("/") + 1) : "All files", a = el("a", "", name);
        a.href = openUrl(item[0]); a.title = "/" + item[0];
        li.appendChild(a); li.appendChild(el("span", "", countLabel(item[1]))); list.appendChild(li);
      });
    } else {
      $("atlas-biggest-title").textContent = "Biggest files";
      items = st.biggest;
      items.slice(0, 12).forEach(function (item) {
        var li = el("li"), a = el("a", "", item[0].slice(item[0].lastIndexOf("/") + 1));
        a.href = openUrl(parentDir(item[0])); a.title = "/" + item[0];
        li.appendChild(a); li.appendChild(el("span", "", sizeLabel(item[1]))); list.appendChild(li);
      });
    }
    if (!items.length) { list.appendChild(el("li", "atlas-muted", "No files yet")); }
    (st.recent || []).slice(0, 10).forEach(function (item) {
      var li = el("li"), a = el("a", "", item[0].slice(item[0].lastIndexOf("/") + 1));
      a.href = openUrl(parentDir(item[0])); a.title = "/" + item[0] + " (" + dateLabel(item[2]) + ")";
      li.appendChild(a); li.appendChild(el("span", "", dateLabel(item[2]).split(" (")[1].replace(")", ""))); recent.appendChild(li);
    });
    if (!(st.recent || []).length) { recent.appendChild(el("li", "atlas-muted", "No files yet")); }
  }
  function kpis() {
    var st = S.data.stats;
    $("atlas-k-bytes").textContent = sizeLabel(st.bytes);
    $("atlas-k-files").textContent = grouped(st.files);
    $("atlas-k-folders").textContent = grouped(st.folders);
    $("atlas-k-depth").textContent = st.depth + (st.depth === 1 ? " level" : " levels");
    $("atlas-k-newest").textContent = st.newest ? dateLabel(st.newest[0]).split(" (")[1].replace(")", "") : "—";
  }


  /* ---------- file types view ---------- */
  function barRow(label, share, color, text) {
    var row = el("div", "atlas-bar-row"), track = el("div", "atlas-bar-track"), fill = el("div", "atlas-bar-fill");
    fill.style.width = Math.max(share > 0 ? 0.6 : 0, share * 100) + "%"; fill.style.background = rgb(color);
    track.appendChild(fill); row.appendChild(el("span", "atlas-bar-label", label)); row.appendChild(track);
    row.appendChild(el("span", "atlas-bar-num", text));
    return row;
  }
  function typesView() {
    var box = $("atlas-types"), st = S.data.stats, rows = [], max = 1, k = S.measure === "count" ? 1 : 0;
    clear(box);
    S.data.categories.forEach(function (name, i) {
      var t = st.types[name] || [0, 0]; rows.push({ i: i, bytes: t[0], count: t[1], v: t[k] }); if (t[k] > max) { max = t[k]; }
    });
    rows.sort(function (a, b) { return b.v - a.v; });
    var card = el("div", "atlas-card atlas-wide");
    card.appendChild(el("h3", "", S.measure === "count" ? "Files by type" : "Storage by type"));
    rows.forEach(function (r) {
      card.appendChild(barRow(TYPE_NAMES[r.i], r.v / max, P.cats[r.i],
        S.measure === "count" ? countLabel(r.count) + "  ·  " + sizeLabel(r.bytes) : sizeLabel(r.bytes) + "  ·  " + countLabel(r.count)));
    });
    box.appendChild(card);
    var ext = el("div", "atlas-card atlas-wide");
    ext.appendChild(el("h3", "", S.measure === "count" ? "Most files by extension" : "Most space by extension"));
    var list = st.extensions.slice().sort(function (a, b) { return S.measure === "count" ? b[2] - a[2] : b[1] - a[1]; }).slice(0, 14);
    var emax = list.length ? (S.measure === "count" ? list[0][2] : list[0][1]) || 1 : 1;
    list.forEach(function (e) {
      ext.appendChild(barRow(e[0] === "(none)" ? "(no extension)" : "." + e[0], (S.measure === "count" ? e[2] : e[1]) / emax, P.accent,
        S.measure === "count" ? countLabel(e[2]) + "  ·  " + sizeLabel(e[1]) : sizeLabel(e[1]) + "  ·  " + countLabel(e[2])));
    });
    box.appendChild(ext);
  }

  /* ---------- uploads view: when files were added, in the viewer's own time zone ---------- */
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  function pad(n) { return n < 10 ? "0" + n : String(n); }
  function dayKey(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function dayTitle(d) { return WEEKDAYS[d.getDay()] + " " + MONTHS[d.getMonth()] + " " + d.getDate() + ", " + d.getFullYear(); }
  function card(title, extra) {
    var c = el("div", "atlas-card atlas-wide"), head = el("div", "atlas-card-head");
    head.appendChild(el("h3", "", title));
    if (extra) { head.appendChild(extra); }
    c.appendChild(head);
    return c;
  }
  /* Columns chart. cols: [{ label, tip, segs: [[category, value], ...] }]. Stacked by file type when `stack` is set. */
  function columns(cols, opts) {
    var wrap = el("div", "atlas-chart"), plot = el("div", "atlas-timeline-chart"), axis = el("div", "atlas-timeline-axis"), max = 1;
    cols.forEach(function (c) { c.total = c.segs.reduce(function (a, s) { return a + s[1]; }, 0); if (c.total > max) { max = c.total; } });
    var yAxis = el("div", "atlas-yaxis"); yAxis.appendChild(el("span", "", fmtNum(max))); yAxis.appendChild(el("span", "", "0"));
    cols.forEach(function (c, i) {
      var col = el("div", "atlas-tl-col"), stack = el("div", "atlas-tl-stack");
      stack.style.height = (c.total ? Math.max(1.5, c.total / max * 100) : 0) + "%";
      c.segs.forEach(function (sg) {
        if (sg[1] <= 0) { return; }
        var bar = el("div", "atlas-tl-bar");
        bar.style.height = (sg[1] / c.total * 100) + "%";
        bar.style.background = opts.stack ? rgb(P.cats[sg[0]]) : rgb(opts.color || P.accent);
        stack.appendChild(bar);
      });
      col.title = c.tip; col.appendChild(stack); plot.appendChild(col);
      axis.appendChild(el("div", "atlas-tl-tick", c.label || ""));
    });
    var area = el("div", "atlas-chart-area"); area.appendChild(yAxis);
    var inner = el("div", "atlas-chart-inner"); inner.appendChild(plot); inner.appendChild(axis); area.appendChild(inner);
    wrap.appendChild(area);
    return wrap;
  }
  function typeKey() { return S.measure === "count" ? 3 : 2; }
  function pickRange() {
    var sel = el("select", "atlas-mini"), opts = [[14, "Last 14 days"], [30, "Last 30 days"], [90, "Last 90 days"], [0, "Everything"]];
    opts.forEach(function (o) { var op = el("option", "", o[1]); op.value = o[0]; if (S.range === o[0]) { op.selected = true; } sel.appendChild(op); });
    sel.addEventListener("change", function () { S.range = parseInt(sel.value, 10); uploadsView(); });
    return sel;
  }
  function uploadsView() {
    var box = $("atlas-timeline"), st = S.data.stats, rows = st.hours || [], k = typeKey(), i;
    clear(box);
    if (!rows.length) { var empty = card("When files were added"); empty.appendChild(el("p", "atlas-muted", "No files yet")); box.appendChild(empty); return; }
    // bucket the hourly rows by local day, hour of day and weekday
    var days = {}, hod = [], dow = [], heat = [], first = Infinity;
    for (i = 0; i < 24; i++) { hod.push(0); }
    for (i = 0; i < 7; i++) { dow.push(0); heat.push(hod.slice()); }
    rows.forEach(function (r) {
      var d = new Date(r[0] * 3600000), key = dayKey(d), day = days[key];
      if (!day) { day = days[key] = { date: new Date(d.getFullYear(), d.getMonth(), d.getDate()), types: {}, bytes: 0, files: 0 }; }
      day.types[r[1]] = (day.types[r[1]] || 0) + r[k]; day.bytes += r[2]; day.files += r[3];
      hod[d.getHours()] += r[k]; dow[d.getDay()] += r[k]; heat[d.getDay()][d.getHours()] += r[k];
      if (day.date.getTime() < first) { first = day.date.getTime(); }
    });
    var today = new Date(); today = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    var start = S.range ? new Date(today.getFullYear(), today.getMonth(), today.getDate() - S.range + 1) : new Date(first);
    if (start.getTime() < first && S.range) { start = new Date(first); }
    var list = [], cur = new Date(start), lastMonth = -1;
    while (cur.getTime() <= today.getTime()) {
      var key = dayKey(cur), day = days[key], segs = [], tip, label = "";
      if (day) { Object.keys(day.types).forEach(function (c) { segs.push([+c, day.types[c]]); }); segs.sort(function (a, b) { return a[0] - b[0]; }); }
      tip = dayTitle(cur) + ": " + (day ? countLabel(day.files) + ", " + sizeLabel(day.bytes) : "nothing added");
      if (cur.getMonth() !== lastMonth || cur.getDate() === 1) { label = MONTHS[cur.getMonth()] + (cur.getMonth() === 0 || !list.length ? " " + cur.getFullYear() : ""); lastMonth = cur.getMonth(); }
      else if (list.length && list.length % 7 === 0 && (!S.range || S.range <= 30)) { label = String(cur.getDate()); }
      list.push({ label: label, tip: tip, segs: segs });
      cur = new Date(cur.getFullYear(), cur.getMonth(), cur.getDate() + 1);
    }
    var perDay = card((S.measure === "count" ? "Files added per day" : "Data added per day"), pickRange());
    perDay.appendChild(columns(list, { stack: true }));
    var key2 = el("div", "atlas-chart-key");
    S.data.categories.forEach(function (name, idx) {
      var used = list.some(function (c) { return c.segs.some(function (sg) { return sg[0] === idx && sg[1] > 0; }); });
      if (!used) { return; }
      var item = el("span", "atlas-key-item"), sw = el("span", "atlas-swatch"); sw.style.background = rgb(P.cats[idx]);
      item.appendChild(sw); item.appendChild(document.createTextNode(TYPE_NAMES[idx])); key2.appendChild(item);
    });
    perDay.appendChild(key2);
    box.appendChild(perDay);

    // running total
    var total = card(S.measure === "count" ? "Total files over time" : "Total size over time"), run = (S.measure === "count" ? st.older[1] : st.older[0]) || 0, pts = [], sum;
    var allKeys = Object.keys(days).sort(), d0 = new Date(first), d1 = today, c2 = new Date(d0);
    while (c2.getTime() <= d1.getTime()) {
      sum = days[dayKey(c2)]; run += sum ? (S.measure === "count" ? sum.files : sum.bytes) : 0; pts.push([new Date(c2), run]);
      c2 = new Date(c2.getFullYear(), c2.getMonth(), c2.getDate() + 1);
    }
    total.appendChild(growth(pts));
    box.appendChild(total);

    // when in the day / week
    var grid = el("div", "atlas-chart-pair");
    var hc = card("Time of day"), hcols = hod.map(function (v, h) {
      return { label: h % 3 === 0 ? (h === 0 ? "12am" : h < 12 ? h + "am" : h === 12 ? "12pm" : (h - 12) + "pm") : "", tip: (h === 0 ? "12" : h > 12 ? h - 12 : h) + (h < 12 ? " am" : " pm") + ": " + fmtNum(v), segs: [[0, v]] };
    });
    hc.appendChild(columns(hcols, {})); grid.appendChild(hc);
    var wc = card("Day of week"), wcols = dow.map(function (v, d) { return { label: WEEKDAYS[d], tip: WEEKDAYS[d] + ": " + fmtNum(v), segs: [[0, v]] }; });
    wc.appendChild(columns(wcols, {})); grid.appendChild(wc);
    box.appendChild(grid);

    // heat map: weekday x hour
    var hm = card("Busiest times"), hmax = 1, grid2 = el("div", "atlas-heat");
    heat.forEach(function (row) { row.forEach(function (v) { if (v > hmax) { hmax = v; } }); });
    grid2.appendChild(el("span", "atlas-heat-label", ""));
    for (i = 0; i < 24; i++) { grid2.appendChild(el("span", "atlas-heat-hour", i % 3 === 0 ? String(i) : "")); }
    for (var dd = 0; dd < 7; dd++) {
      grid2.appendChild(el("span", "atlas-heat-label", WEEKDAYS[dd]));
      for (var hh = 0; hh < 24; hh++) {
        var cell = el("span", "atlas-heat-cell"), v = heat[dd][hh];
        cell.style.background = v ? rgb(mix(P.bg, P.accent, 0.18 + 0.82 * Math.sqrt(v / hmax))) : rgb(mix(P.panel, P.bg, 0.4));
        cell.title = WEEKDAYS[dd] + " " + hh + ":00 – " + fmtNum(v); grid2.appendChild(cell);
      }
    }
    hm.appendChild(grid2); box.appendChild(hm);

    // the dates the files themselves carry (explains why they differ from "added")
    var mm = S.data.stats.modified_months || [];
    if (mm.length) {
      var mc = card("Dates stored on the files"), mkey = S.measure === "count" ? 2 : 1, byKey = {}, mcols = [], y = +mm[0][0].slice(0, 4), mo = +mm[0][0].slice(5, 7), lastId = mm[mm.length - 1][0];
      mm.forEach(function (r) { byKey[r[0]] = r; });
      while (true) {
        var id = y + "-" + pad(mo), r = byKey[id], v = r ? r[mkey] : 0;
        mcols.push({ label: mo === 1 ? String(y) : "", tip: MONTHS[mo - 1] + " " + y + ": " + (r ? countLabel(r[2]) + ", " + sizeLabel(r[1]) : "nothing"), segs: [[0, v]] });
        if (id >= lastId) { break; }
        mo += 1; if (mo > 12) { mo = 1; y += 1; }
      }
      mc.appendChild(columns(mcols, {}));
      box.appendChild(mc);
    }
    var st2 = S.data.stats;
    if (st2.oldest && st2.newest) {
      box.appendChild(el("p", "atlas-muted atlas-foot", "First added: /" + st2.oldest[1] + " (" + dateShort(st2.oldest[0]) + ")   ·   Last added: /" + st2.newest[1] + " (" + dateShort(st2.newest[0]) + ")"));
    }
  }
  /* running-total line (inline SVG so it stays sharp and follows the theme) */
  function growth(pts) {
    var NS = "http://www.w3.org/2000/svg", wrap = el("div", "atlas-chart"), area = el("div", "atlas-chart-area"), max = 1, i;
    pts.forEach(function (p) { if (p[1] > max) { max = p[1]; } });
    var yAxis = el("div", "atlas-yaxis"); yAxis.appendChild(el("span", "", fmtNum(max))); yAxis.appendChild(el("span", "", "0"));
    var svg = document.createElementNS(NS, "svg"); svg.setAttribute("viewBox", "0 0 1000 200"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("class", "atlas-growth");
    var n = Math.max(1, pts.length - 1), line = "", fill = "M0,200 ";
    pts.forEach(function (p, idx) { var x = idx / n * 1000, y = 200 - p[1] / max * 196; line += (idx ? "L" : "M") + x.toFixed(1) + "," + y.toFixed(1) + " "; fill += "L" + x.toFixed(1) + "," + y.toFixed(1) + " "; });
    fill += "L1000,200 Z";
    var a = document.createElementNS(NS, "path"); a.setAttribute("d", fill); a.setAttribute("class", "atlas-growth-fill");
    var l = document.createElementNS(NS, "path"); l.setAttribute("d", line); l.setAttribute("class", "atlas-growth-line"); l.setAttribute("vector-effect", "non-scaling-stroke");
    svg.appendChild(a); svg.appendChild(l);
    var inner = el("div", "atlas-chart-inner"); inner.appendChild(svg);
    var axis = el("div", "atlas-growth-axis");
    axis.appendChild(el("span", "", dateShort(pts[0][0].getTime() / 1000))); axis.appendChild(el("span", "", dateShort(pts[pts.length - 1][0].getTime() / 1000)));
    inner.appendChild(axis); area.appendChild(yAxis); area.appendChild(inner); wrap.appendChild(area);
    return wrap;
  }

  /* ---------- view switching, measure and URL state ---------- */
  function syncUrl() {
    if (!window.history || !history.replaceState || !S.data) { return; }
    var path = pathOf(current()), parts = [];
    var url = "/map" + (path ? "/" + path.split("/").map(encodeURIComponent).join("/") : "");
    if (S.view !== "treemap") { parts.push("view=" + S.view); }
    if (S.measure !== "bytes") { parts.push("by=" + S.measure); }
    if (S.color !== "type") { parts.push("color=" + S.color); }
    try { history.replaceState(null, "", url + (parts.length ? "#" + parts.join("&") : "")); } catch (e) { /* ignore */ }
  }
  function readHash() {
    var raw = (location.hash || "").replace(/^#/, ""), out = {};
    raw.split("&").forEach(function (pair) { var kv = pair.split("="); if (kv[0]) { out[kv[0]] = decodeURIComponent(kv[1] || ""); } });
    return out;
  }
  function renderAll() {
    if (!S.data) { return; }
    buildPalette(); legend(); sideLists(); selectedPanel();
    if (S.view === "types") { typesView(); }
    else if (S.view === "uploads") { uploadsView(); }
    else { resize(); draw(false); }
  }
  function showView(name) {
    S.view = name;
    Array.prototype.forEach.call(document.querySelectorAll(".atlas-tabs .atlas-tab"), function (tab) {
      tab.setAttribute("aria-selected", tab.getAttribute("data-view") === name ? "true" : "false");
    });
    var map = name === "treemap" || name === "sunburst";
    stage.hidden = !map; $("atlas-types").hidden = name !== "types"; $("atlas-timeline").hidden = name !== "uploads";
    $("atlas-crumbs").style.visibility = map ? "visible" : "hidden";
    $("atlas-color-wrap").style.visibility = map ? "visible" : "hidden";
    $("atlas-side").hidden = !map;
    $("atlas-page").className = "atlas-page" + (map ? "" : " atlas-wide-view");
    tip.hidden = true;
    if (!S.data) { return; }
    if (map) { resize(); animate(); }
    else { buildPalette(); if (name === "types") { typesView(); } else { uploadsView(); } }
    syncUrl();
  }
  Array.prototype.forEach.call(document.querySelectorAll(".atlas-tabs .atlas-tab"), function (tab) {
    tab.addEventListener("click", function () { showView(tab.getAttribute("data-view")); });
  });
  $("atlas-color").addEventListener("change", function () { S.color = this.value; if (S.data) { buildPalette(); legend(); draw(false); syncUrl(); } });
  $("atlas-measure").addEventListener("change", function () { S.measure = this.value; if (S.data) { renderAll(); syncUrl(); } });
  var resizeTimer = 0;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (S.view === "treemap" || S.view === "sunburst") { resize(); draw(false); } }, 80);
  });
  if (window.ResizeObserver) {
    new ResizeObserver(function () { if (S.data && !stage.hidden) { resize(); draw(false); } }).observe(stage);
  }

  /* ---------- load ---------- */
  function findByPath(path) {
    var node = S.root, parts = path ? path.split("/") : [], i, next;
    for (i = 0; i < parts.length && node.c; i++) {
      next = null;
      node.c.forEach(function (c) { if (c.n === parts[i] && c.c) { next = c; } });
      if (!next) { break; }
      node = next;
    }
    return node;
  }
  function ready(data) {
    S.data = data; S.root = data.root; prepare(S.root, null);
    S.ageMin = data.stats.oldest ? data.stats.oldest[0] : 0; S.ageMax = data.stats.newest ? data.stats.newest[0] : 1;
    S.stack = [S.root];
    var hash = readHash(), page = $("atlas-page"), focus = page ? page.getAttribute("data-focus") || "" : "";
    if (hash.by === "count") { S.measure = "count"; $("atlas-measure").value = "count"; }
    if (hash.color === "age") { S.color = "age"; $("atlas-color").value = "age"; }
    if (focus) { var node = findByPath(focus), chain = []; while (node) { chain.unshift(node); node = node._p; } S.stack = chain; }
    status.hidden = true;
    buildPalette(); kpis(); legend(); sideLists(); crumbs(); selectedPanel();
    showView(hash.view === "sunburst" || hash.view === "types" || hash.view === "uploads" ? hash.view : "treemap");
  }
  function fail(message) { status.hidden = false; status.textContent = message; }
  var request = new XMLHttpRequest();
  request.open("GET", "/api/map", true);
  request.onreadystatechange = function () {
    if (request.readyState !== 4) { return; }
    var data = null;
    try { data = JSON.parse(request.responseText); } catch (e) { data = null; }
    if (request.status === 200 && data && data.ok) {
      if (!data.stats.files) { fail("No files to map yet."); S.data = null; return; }
      ready(data);
    } else if (request.status === 401) { window.location.href = "/chat?next=" + encodeURIComponent(location.pathname); }
    else { fail((data && data.error) || "The map could not be built right now."); }
  };
  request.send(null);
})();
