/* TerminalFormer 2 - browser port of https://github.com/haxpenguin2/TerminalFormer2 (game.py + plugins).
 * Same physics constants, level format and plugin behaviour (breakable blocks, high-jump coins, jump pads, speed portals);
 * drawn as a character grid on a canvas.  The Python/curses/evdev program itself cannot run in a browser.
 * Scores: campaign total time (board "campaign") and per-level time (boards "level-1" ... "level-17"), lowest wins. */
(function () {
  "use strict";
  var GRAVITY = 90.0, JUMP0 = -28.0, MOVE0 = 24.0, SUB = 0.02, HW = 0.4, HH = 0.5, TOL = 0.001, EPS = 1e-6;
  var BR_DEFAULT = 1.0, COIN_TIME = 5.0, COIN_MULT = 2.5, COIN_RESPAWN = 5.0, PAD_BOOST = -40.0, PAD_COOLDOWN = 0.12;
  var SPEED_MULT = 2.0, SPEED_DUR = 1.5;
  var LEVELS = window.TF2_LEVELS || [];
  var canvas = document.getElementById("term"), ctx = canvas.getContext("2d");
  var FG = "#d8d8d8", BG = "#0b0b0b", DIM = "#7a7a7a";
  var cw = 10, ch = 18, cols = 80, rows = 24, dpr = 1, fontPx = 15;

  function now() { return performance.now() / 1000; }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function fmt(t) { var m = Math.floor(t / 60), s = t - m * 60; return m > 0 ? m + ":" + (s < 10 ? "0" : "") + s.toFixed(2) : s.toFixed(2) + "s"; }
  function store(key, val) { try { if (val === undefined) { return window.localStorage.getItem(key); } window.localStorage.setItem(key, val); } catch (e) {} return null; }
  function bestTimes() { try { return JSON.parse(store("tf2_best") || "{}") || {}; } catch (e) { return {}; } }
  function saveBest(board, t) { var b = bestTimes(); if (!b[board] || t < b[board]) { b[board] = Math.round(t * 1000) / 1000; store("tf2_best", JSON.stringify(b)); } }

  // ---- input ---------------------------------------------------------------------------
  var MAP = { ArrowLeft: "LEFT", KeyA: "LEFT", KeyH: "LEFT", ArrowRight: "RIGHT", KeyD: "RIGHT", ArrowUp: "JUMP", KeyW: "JUMP", Space: "JUMP", KeyZ: "JUMP",
              ArrowDown: "DOWN", KeyS: "DOWN", KeyR: "RESET", KeyM: "MENU", KeyQ: "MENU", Escape: "MENU", Enter: "ENTER", NumpadEnter: "ENTER" };
  var held = {}, pressed = {};
  function press(a) { if (!held[a]) { pressed[a] = true; } held[a] = true; }
  function release(a) { held[a] = false; }
  window.addEventListener("keydown", function (e) {
    var a = MAP[e.code]; if (!a) { return; }
    e.preventDefault(); if (e.repeat) { return; } press(a);
    if (a === "LEFT" || a === "RIGHT" || a === "JUMP" || a === "DOWN") { menuKey(a); }
  });
  window.addEventListener("keyup", function (e) { var a = MAP[e.code]; if (a) { e.preventDefault(); release(a); } });
  window.addEventListener("blur", function () { held = {}; });
  function bindTouch(id, a) {
    var el = document.getElementById(id);
    el.addEventListener("touchstart", function (e) { e.preventDefault(); press(a); menuKey(a); }, { passive: false });
    el.addEventListener("touchend", function (e) { e.preventDefault(); release(a); }, { passive: false });
    el.addEventListener("touchcancel", function () { release(a); });
  }
  bindTouch("tl", "LEFT"); bindTouch("tr", "RIGHT"); bindTouch("tj", "JUMP");
  canvas.addEventListener("click", function () { canvas.focus(); });

  // ---- level ---------------------------------------------------------------------------
  function loadLevel(index) {
    var d = LEVELS[index], grid = [], y, x, L;
    for (y = 0; y < d.rows.length; y++) { grid.push(d.rows[y].split("")); }
    L = { index: index, n: d.n, title: d.title, grid: grid, h: grid.length, w: grid[0].length, plats: [], ov: d.overrides || {}, br: {}, coins: [],
          hjUntil: 0, hjMult: COIN_MULT, spUntil: 0, spMult: 1, pads: {}, px: 1.5, py: 1.5, cp: null };
    for (y = 0; y < L.h; y++) {
      for (x = 0; x < L.w; x++) { if (grid[y][x] === "S") { L.px = x + 0.5; L.py = y + 0.5; L.cp = [x + 0.5, y + 0.5]; grid[y][x] = " "; } }
    }
    if (!L.cp) { L.cp = [L.px, L.py]; }
    (d.platforms || []).forEach(function (p) {
      var pl = { ox: p.x, oy: p.y, w: p.w, lx: p.lx || 0, ly: p.ly || 0, spd: p.spd === undefined ? 1.0 : p.spd, ease: p.ease || "SINE", x: p.x, y: p.y, t: 0 };
      platUpdate(pl, 0); L.plats.push(pl);
      for (var j = 0; j < p.w; j++) { var gy = Math.trunc(p.y), gx = Math.trunc(p.x) + j; if (gy >= 0 && gy < L.h && gx >= 0 && gx < L.w) { grid[gy][gx] = " "; } }
    });
    return L;
  }
  function platUpdate(p, dt) {
    var off;
    p.t += dt * p.spd;
    if (p.ease === "SINE") { off = Math.sin(p.t); } else { var norm = ((p.t / Math.PI) % 2 + 2) % 2; off = norm > 1 ? norm - 1 : 1 - norm; }
    p.x = p.ox + off * (p.lx / 2); p.y = p.oy + off * (p.ly / 2);
  }
  function brState(L, x, y) {
    var k = x + "," + y, s = L.br[k], o;
    if (!s) {
      o = L.ov[k]; s = L.br[k] = { accum: 0, removed: false, last: 0, frame: now(), stand: (o && typeof o.stand_time === "number") ? o.stand_time : BR_DEFAULT };
    }
    return s;
  }
  function isSolid(L, x, y) {
    if (y >= 0 && y < L.h && x >= 0 && x < L.w) {
      var c = L.grid[y][x];
      if (c === " " || c === "C" || c === "S" || c === "G") { return false; }
      if (c === "B") { return !brState(L, x, y).removed; }
      return c === "█";
    }
    return true;
  }
  function checkRect(L, l, t, r, b) {
    var minY = Math.floor(t), maxY = Math.ceil(b), minX = Math.floor(l), maxX = Math.ceil(r), yy, xx;
    if (minX < 0) { minX = 0; } if (minY < 0) { minY = 0; } if (maxX > L.w) { maxX = L.w; } if (maxY > L.h) { maxY = L.h; }
    if (minX >= maxX || minY >= maxY) { return false; }
    for (yy = minY; yy < maxY; yy++) { for (xx = minX; xx < maxX; xx++) { if (isSolid(L, xx, yy)) { return true; } } }
    return false;
  }
  function rectCollides(L, l, t, r, b) { return checkRect(L, l + EPS, t + EPS, r - EPS, b - EPS); }
  function checkPlat(L, l, t, r, b) {
    for (var i = 0; i < L.plats.length; i++) { var p = L.plats[i]; if (l < p.x + p.w && r > p.x && t < p.y + 1 && b > p.y) { return p; } }
    return null;
  }
  function supported(L, lx, ly, dt) {
    if (ly < 0 || ly >= L.h || lx < 0 || lx >= L.w || L.grid[ly][lx] !== "B") { return; }
    var s = brState(L, lx, ly);
    if (s.removed) { return; }
    s.accum += dt; s.last = now();
    if (s.accum >= (s.stand > 0 ? s.stand : BR_DEFAULT)) { s.removed = true; }
  }
  function updateBreakables(L) {
    var t = now(), k, s, d;
    for (k in L.br) {
      if (!L.br.hasOwnProperty(k)) { continue; }
      s = L.br[k]; d = Math.min(t - s.frame, 0.1); s.frame = t;
      if (t - s.last > 2.0 && s.accum > 0) { s.accum = Math.max(0, s.accum - d * 0.5); if (s.removed && s.accum <= 0) { s.removed = false; s.accum = 0; } }
    }
  }
  function normMult(v) { var m = parseFloat(v); if (isNaN(m)) { return COIN_MULT; } if (m >= 10) { m = m / 10; } return clamp(m, 0.1, 50); }
  function coinTouch(L, tx, ty, P) {
    var o = L.ov[tx + "," + ty] || {}, extra = o.time !== undefined ? parseFloat(o.time) : COIN_TIME, mult = COIN_MULT, resp = o.respawn !== undefined ? parseFloat(o.respawn) : COIN_RESPAWN, t = now(), i, base;
    if (isNaN(extra)) { extra = COIN_TIME; } if (isNaN(resp)) { resp = COIN_RESPAWN; }
    if (o.mult_input !== undefined) { mult = normMult(o.mult_input); } else if (o.mult !== undefined) { mult = normMult(o.mult); }
    L.grid[ty][tx] = " ";
    for (i = L.coins.length - 1; i >= 0; i--) { if (L.coins[i].x === tx && L.coins[i].y === ty) { L.coins.splice(i, 1); } }
    L.coins.push({ x: tx, y: ty, at: t + resp });
    if (o.force !== undefined && o.force !== null && o.force !== "") { var f = parseFloat(o.force); if (!isNaN(f)) { P.vy = f; } }
    base = L.hjUntil > t ? L.hjUntil : t; L.hjUntil = base + extra; L.hjMult = clamp(mult, 0.1, 50);
  }
  function updateCoins(L) {
    var t = now(), i;
    for (i = L.coins.length - 1; i >= 0; i--) { if (t >= L.coins[i].at) { L.grid[L.coins[i].y][L.coins[i].x] = "o"; L.coins.splice(i, 1); } }
  }
  function onDeath(L) {
    var i; for (i = 0; i < L.coins.length; i++) { L.grid[L.coins[i].y][L.coins[i].x] = "o"; }
    L.coins = []; L.hjUntil = 0; L.spUntil = 0; L.spMult = 1;
    for (var k in L.br) { if (L.br.hasOwnProperty(k)) { L.br[k].accum = 0; L.br[k].removed = false; } }
  }
  function touchTile(L, c, tx, ty, P) {
    var t = now(), o;
    if (c === "o") { coinTouch(L, tx, ty, P); coinTouch(L, tx, ty, P); }  // game.py fires touch and then collide: a coin counts twice
    else if (c === "≡") {
      var key = tx + "," + ty, last = L.pads[key] || 0;
      if (t - last >= PAD_COOLDOWN) { L.pads[key] = t; o = L.ov[key] || {}; var b = parseFloat(o.boost); P.vy = isNaN(b) ? PAD_BOOST : b; }
    } else if (c === ">") {
      o = L.ov[tx + "," + ty] || {};
      var m = parseFloat(o.multiplier), d = parseFloat(o.duration);
      if (isNaN(m)) { m = SPEED_MULT; } if (isNaN(d)) { d = SPEED_DUR; }
      if (L.spUntil > t) { L.spMult = Math.max(L.spMult, m); L.spUntil = Math.max(L.spUntil, t + d); } else { L.spMult = m; L.spUntil = t + d; }
    }
  }

  // ---- game state ----------------------------------------------------------------------
  var S = { scene: "menu", sel: 0, mode: "campaign", lv: 0, total: 0, board: "", locked: false, res: null, L: null, P: null, start: 0, last: 0, msg: "", msgEnd: 0,
            camX: 0, camY: 0, dying: 0, pauseSel: 0, between: 0, lastTime: 0, posted: false };
  var params = {};
  try { (window.location.search || "").replace(/^\?/, "").split("&").forEach(function (kv) { var p = kv.split("="); if (p[0]) { params[p[0]] = decodeURIComponent(p[1] || ""); } }); } catch (e) {}

  function startLevel(index) {
    S.L = loadLevel(index); S.lv = index;
    S.P = { x: S.L.px, y: S.L.py, vx: 0, vy: 0, ap: null, apOff: 0, cp: S.L.cp.slice() };
    S.start = now(); S.last = now(); S.camX = 0; S.camY = 0; S.dying = 0; S.msg = ""; S.scene = "play"; pressed = {};
  }
  function startCampaign() { S.mode = "campaign"; S.total = 0; S.posted = false; startLevel(0); }
  function startSingle(index) { S.mode = "level"; S.total = 0; S.posted = false; startLevel(index); }
  function startBoard(board) {
    if (board === "campaign") { startCampaign(); return true; }
    var m = /^level-(\d+)$/.exec(board || "");
    if (m && +m[1] >= 1 && +m[1] <= LEVELS.length) { startSingle(+m[1] - 1); return true; }
    return false;
  }
  function finish(board, t) {
    saveBest(board, t);
    if (window.FiledArcade) { try { window.FiledArcade.score(Math.max(0.001, t), true, board); } catch (e) {} }
    S.res = { board: board, time: t }; S.scene = "result";
  }
  function levelDone(curT) {
    if (S.mode === "campaign") {
      S.total += curT;
      if (S.lv + 1 < LEVELS.length) { S.between = now() + 0.8; S.lastTime = curT; S.scene = "between"; return; }
      finish("campaign", S.total);
    } else { finish("level-" + (S.lv + 1), curT); }
  }

  function step() {
    var L = S.L, P = S.P, t = now(), dt, curT, i, idir, ground, rem, st, nx, ny, hit, ly, lx, sy;
    if (pressed.MENU) { S.scene = "pause"; S.pauseSel = 0; pressed = {}; return; }
    dt = Math.min(t - S.last, 0.1); if (dt < 0) { dt = 1 / 60; } S.last = t; curT = t - S.start;
    L.plats.forEach(function (p) { platUpdate(p, dt); });
    updateBreakables(L); updateCoins(L);
    if (S.dying) {
      if (t >= S.dying) { S.dying = 0; onDeath(L); P.x = P.cp[0]; P.y = P.cp[1] - 0.1; P.vx = 0; P.vy = 0; P.ap = null; pressed = {}; }
      return;
    }
    if (pressed.RESET) { P.x = P.cp[0]; P.y = P.cp[1] - 0.1; P.vx = 0; P.vy = 0; P.ap = null; onDeath(L); }
    var jumpV = t < L.hjUntil ? JUMP0 * L.hjMult : JUMP0, moveV = t < L.spUntil ? MOVE0 * L.spMult : MOVE0;
    ground = rectCollides(L, P.x - HW, P.y + HH, P.x + HW, P.y + HH + 0.05);
    idir = (held.RIGHT ? 1 : 0) - (held.LEFT ? 1 : 0);
    if (P.ap) {
      if (pressed.JUMP) { P.vy = jumpV; P.x = P.ap.x + P.apOff; P.ap = null; }
      else {
        rem = dt; var cur = P.apOff;
        while (rem > 0) {
          st = Math.min(rem, SUB); rem -= st;
          nx = cur + idir * moveV * st;
          var wx = P.ap.x + nx, wy = P.ap.y - HH - TOL;
          if (rectCollides(L, wx - HW, wy - HH + 0.1, wx + HW, wy + HH - 0.1)) { break; }
          cur = nx;
        }
        P.apOff = cur; P.x = P.ap.x + cur; P.y = P.ap.y - HH - TOL; P.vy = 0;
        if (P.apOff + HW <= 0 || P.apOff - HW >= P.ap.w) { P.ap = null; }
        sy = Math.trunc(P.y + HH + 0.05);
        [Math.trunc(P.x), Math.trunc(P.x - HW + 0.1), Math.trunc(P.x + HW - 0.1)].forEach(function (cx2) { supported(L, cx2, sy, dt); });
      }
    } else {
      if (pressed.JUMP && ground) { P.vy = jumpV; } else { P.vy += GRAVITY * dt; }
      P.vx = idir * moveV;
      rem = dt;
      while (rem > 0) {
        st = Math.min(rem, SUB); rem -= st;
        if (P.vx !== 0) {
          nx = P.x + P.vx * st;
          if (rectCollides(L, nx - HW, P.y - HH + 0.01, nx + HW, P.y + HH - 0.01)) { P.vx = 0; }
          else if (checkPlat(L, nx - HW, P.y - HH + 0.1, nx + HW, P.y + HH - 0.1)) { P.vx = 0; }
          else { P.x = nx; }
        }
        ny = P.y + P.vy * st;
        if (rectCollides(L, P.x - HW, ny - HH, P.x + HW, ny + HH)) {
          if (P.vy > 0) {
            ly = Math.floor(ny + HH); P.y = ly - HH - 0.001; P.vy = 0;
            [Math.trunc(P.x), Math.trunc(P.x - HW + 0.01), Math.trunc(P.x + HW - 0.01)].forEach(function (cx2) { supported(L, cx2, ly, st); });
          } else if (P.vy < 0) { P.y = Math.floor(ny - HH) + HH + 1.001; P.vy = 0; }
        } else {
          hit = checkPlat(L, P.x - HW, ny - HH, P.x + HW, ny + HH);
          if (hit) {
            if (P.vy > 0) { P.ap = hit; P.apOff = P.x - hit.x; P.y = hit.y - HH - TOL; P.vy = 0; }
            else if (P.vy < 0) { P.y = hit.y + 1.0 + HH + TOL; P.vy = 0; }
          } else { P.y = ny; }
        }
      }
    }
    // after physics
    var icx = Math.trunc(P.x), icy = Math.trunc(P.y);
    var crush = rectCollides(L, P.x - HW + EPS, P.y - HH + EPS, P.x + HW - EPS, P.y + HH - EPS);
    var safe = Math.sqrt(Math.pow(P.x - P.cp[0], 2) + Math.pow(P.y - P.cp[1], 2)) < 1.0;
    var tile = (icy >= 0 && icy < L.h && icx >= 0 && icx < L.w) ? L.grid[icy][icx] : " ";
    if (tile === "G") { levelDone(curT); return; }
    touchTile(L, tile, icx, icy, P);
    var die = (crush && !safe) || tile === "▲" || tile === "▼";
    if (die) { S.dying = t + 0.5; S.msg = "DEAD!"; S.msgEnd = t + 0.5; }
    else if (tile === "C" && (icx + 0.5 !== P.cp[0] || icy + 0.5 !== P.cp[1])) { P.cp = [icx + 0.5, icy + 0.5]; S.msg = "CHECKPOINT"; S.msgEnd = t + 1.5; }
    pressed = {};
  }

  // ---- drawing -------------------------------------------------------------------------
  function resize() {
    dpr = window.devicePixelRatio || 1;
    var W = window.innerWidth, H = window.innerHeight;
    canvas.width = Math.floor(W * dpr); canvas.height = Math.floor(H * dpr);
    fontPx = clamp(Math.floor(H / 30), 11, 26);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.font = fontPx + "px 'DejaVu Sans Mono', Menlo, Consolas, monospace";
    cw = ctx.measureText("M").width || fontPx * 0.6; ch = Math.round(fontPx * 1.2);
    cols = Math.max(20, Math.floor(W / cw)); rows = Math.max(8, Math.floor(H / ch));
  }
  window.addEventListener("resize", resize);
  function put(x, y, s, bold, inverse, color) {
    var i, c;
    for (i = 0; i < s.length; i++) {
      c = s.charAt(i);
      if (inverse) { ctx.fillStyle = FG; ctx.fillRect((x + i) * cw, y * ch, cw + 0.5, ch); ctx.fillStyle = BG; } else { ctx.fillStyle = color || FG; }
      if (c !== " ") { ctx.font = (bold ? "bold " : "") + fontPx + "px 'DejaVu Sans Mono', Menlo, Consolas, monospace"; ctx.fillText(c, (x + i) * cw, y * ch + ch * 0.8); }
    }
  }
  function cell(x, y, c, bold) {
    var px = x * cw, py = y * ch;
    if (c === "█") { ctx.fillStyle = FG; ctx.fillRect(px, py, cw + 0.5, ch + 0.5); }
    else if (c === "▓" || c === "▒" || c === "░") { ctx.globalAlpha = c === "▓" ? 0.75 : c === "▒" ? 0.5 : 0.25; ctx.fillStyle = FG; ctx.fillRect(px, py, cw + 0.5, ch + 0.5); ctx.globalAlpha = 1; }
    else if (c === "▲" || c === "▼") {
      ctx.fillStyle = FG; ctx.beginPath();
      if (c === "▲") { ctx.moveTo(px, py + ch); ctx.lineTo(px + cw / 2, py + ch * 0.12); ctx.lineTo(px + cw, py + ch); } else { ctx.moveTo(px, py); ctx.lineTo(px + cw / 2, py + ch * 0.88); ctx.lineTo(px + cw, py); }
      ctx.closePath(); ctx.fill();
    } else if (c !== " ") { put(x, y, c, bold); }
  }
  function displayChar(L, x, y, c, t) {
    if (c === "B") {
      var s = brState(L, x, y), lim = s.stand > 0 ? s.stand : BR_DEFAULT, pct = clamp(s.accum / lim, 0, 1);
      if (s.removed) { return pct > 0.5 ? "░" : "▒"; }
      return pct < 0.3 ? "▓" : "▒";
    }
    if (c === "o") { return ["O", "0", "|", "0", "O"][Math.floor(t * 6) % 5]; }
    return c;
  }
  function drawScene(vis) {
    var L = S.L, P = S.P, t = now(), gw = L.w, gh = L.h, ox = gw < cols ? Math.floor((cols - gw) / 2) : 0, oy = gh < rows ? Math.floor((rows - gh) / 2) : 0;
    var sx = gw >= cols ? Math.trunc(Math.max(0, Math.min(S.camX, Math.max(0, gw - cols)))) : 0, sy = gh >= rows ? Math.trunc(Math.max(0, Math.min(S.camY, Math.max(0, gh - rows)))) : 0;
    var sr, my, x, row, c, tt;
    ctx.fillStyle = BG; ctx.fillRect(0, 0, canvas.width, canvas.height);
    for (sr = 0; sr < rows; sr++) {
      my = sr - oy + sy; if (my < 0 || my >= gh) { continue; }
      row = L.grid[my];
      for (x = sx; x < Math.min(sx + cols, row.length); x++) { c = row[x]; if (c !== " ") { cell(x - sx + ox, sr, displayChar(L, x, my, c, t), false); } }
    }
    L.plats.forEach(function (p) {
      var spx = Math.trunc(p.x - sx) + ox, spy = Math.trunc(p.y - sy) + oy, i;
      if (spy >= 0 && spy < rows) { for (i = 0; i < p.w; i++) { if (spx + i >= 0 && spx + i < cols) { cell(spx + i, spy, "█"); } } }
    });
    var rpy = P.ap ? Math.trunc(P.ap.y) - 0.5 : P.y, ppx = Math.trunc(P.x - sx) + ox, ppy = Math.trunc(rpy - sy) + oy;
    if (vis && ppx >= 0 && ppx < cols && ppy >= 0 && ppy < rows) { put(ppx, ppy, "#", true, false, "#ffffff"); }
    var curT = S.scene === "play" || S.scene === "pause" ? t - S.start : 0, shown = (S.mode === "campaign" ? S.total : 0) + curT;
    var label = (S.mode === "campaign" ? "SPEEDRUN" : "LEVEL " + L.n) + ' "' + L.title + '"';
    if (S.msg && t > S.msgEnd) { S.msg = ""; }
    ctx.fillStyle = BG; ctx.fillRect(0, 0, (label.length + 1) * cw, ch);
    if (S.msg) { put(1, 0, S.msg, true, true); } else { put(0, 0, label, true); }
    var extra = "";
    if (t < L.hjUntil) { extra += "HJ:" + (L.hjUntil - t).toFixed(1) + "s  "; }
    if (t < L.spUntil) { extra += "SPEED x" + L.spMult + "  "; }
    tt = extra + "TIME: " + shown.toFixed(2) + "s";
    ctx.fillStyle = BG; ctx.fillRect(Math.max(0, cols - tt.length - 1) * cw, 0, (tt.length + 1) * cw, ch);
    put(Math.max(0, cols - tt.length - 1), 0, tt, true);
  }
  function box(title, opts, sel, footer) {
    var bw = Math.max(40, Math.min(60, Math.max(title.length + 4, opts.reduce(function (m, o) { return Math.max(m, o.length + 6); }, 0)))), bh = opts.length + 4;
    var bx = Math.floor((cols - bw) / 2), by = Math.floor((rows - bh) / 2), i;
    ctx.fillStyle = BG; ctx.fillRect(bx * cw, by * ch, bw * cw, bh * ch);
    ctx.strokeStyle = DIM; ctx.strokeRect(bx * cw, by * ch, bw * cw, bh * ch);
    put(bx + 2, by, title, true);
    ctx.fillStyle = FG; ctx.fillRect((bx + 2) * cw, (by + 1) * ch - 3, title.length * cw, 1);
    for (i = 0; i < opts.length; i++) { put(bx + 2, by + 2 + i, i === sel ? "> " + opts[i] + " <" : "   " + opts[i] + "   ", false, i === sel); }
    put(bx + 2, by + bh - 1, footer || "UP/DOWN: Navigate  ENTER: Select", false, false, DIM);
  }
  var LOGO = ["TERMINALFORMER 2", "================", "", "Reach G. Avoid ▲ ▼. C saves your spot."];
  function draw() {
    var t = now(), best = bestTimes(), i, opts;
    if (!S.L || S.scene === "menu" || S.scene === "levels") { ctx.fillStyle = BG; ctx.fillRect(0, 0, canvas.width, canvas.height); }
    if (S.scene === "menu") {
      for (i = 0; i < LOGO.length; i++) { put(Math.floor((cols - LOGO[i].length) / 2), Math.max(1, Math.floor(rows / 2) - 8 + i), LOGO[i], i < 2); }
      opts = ["Campaign (speedrun)", "Level select", "Controls"];
      box("MAIN MENU", opts, S.sel, "UP/DOWN: Navigate  ENTER: Select");
      if (best.campaign) { put(Math.floor((cols - 28) / 2), Math.floor(rows / 2) + 5, "Your best campaign: " + fmt(best.campaign), false, false, DIM); }
    } else if (S.scene === "levels") {
      opts = LEVELS.map(function (l) { return ("Level " + l.n + ' "' + l.title + '"') + (best["level-" + l.n] ? "  " + fmt(best["level-" + l.n]) : ""); });
      var per = Math.max(3, rows - 8), top = clamp(S.sel - Math.floor(per / 2), 0, Math.max(0, opts.length - per));
      box("LEVEL SELECT", opts.slice(top, top + per), S.sel - top, "ENTER: Play  M: Back");
    } else if (S.scene === "controls") {
      ctx.fillStyle = BG; ctx.fillRect(0, 0, canvas.width, canvas.height);
      ["CONTROLS", "", "Left / Right, A / D, H   Move", "Up, W, Space, Z        Jump", "R                      Respawn at checkpoint", "M, Q, Esc              Pause menu", "",
       "The clock keeps running while paused.", "", "Press Enter to go back"].forEach(function (s, i) { put(Math.floor(cols / 2) - 22, Math.floor(rows / 2) - 6 + i, s, i === 0); });
    } else if (S.scene === "result") {
      draw0(); var r = S.res;
      box(r.board === "campaign" ? "CAMPAIGN COMPLETE" : "LEVEL COMPLETE", ["Time: " + fmt(r.time), best[r.board] ? "Your best: " + fmt(best[r.board]) : "", "Back to menu"], 2, "ENTER: Continue");
    } else if (S.scene === "between") {
      draw0(); box("LEVEL " + S.L.n + " COMPLETE", [fmt(S.lastTime), "Total: " + fmt(S.total)], -1, "");
    } else if (S.scene === "pause") {
      draw0(); box("PAUSE MENU", ["Resume", "Quit to menu (progress lost)"], S.pauseSel, "UP/DOWN: Navigate  ENTER: Select  M: Close");
    } else { draw0(); }
  }
  function draw0() { drawScene(!(S.dying && Math.floor((S.dying - now()) / 0.05) % 2 === 0)); }

  // ---- menus ---------------------------------------------------------------------------
  function menuKey(a) {
    if (S.scene === "menu") { S.sel = (S.sel + (a === "DOWN" ? 1 : a === "JUMP" ? -1 : 0) + 3) % 3; }
    else if (S.scene === "levels") { S.sel = (S.sel + (a === "DOWN" ? 1 : a === "JUMP" ? -1 : 0) + LEVELS.length) % LEVELS.length; }
    else if (S.scene === "pause") { S.pauseSel = (S.pauseSel + (a === "DOWN" || a === "JUMP" ? 1 : 0)) % 2; }
  }
  function menuEnter() {
    if (S.scene === "menu") { if (S.sel === 0) { startCampaign(); } else if (S.sel === 1) { S.scene = "levels"; S.sel = 0; } else { S.scene = "controls"; } }
    else if (S.scene === "levels") { startSingle(S.sel); }
    else if (S.scene === "controls" || S.scene === "result") { S.scene = "menu"; S.sel = 0; }
    else if (S.scene === "pause") { if (S.pauseSel === 0) { S.scene = "play"; S.last = now(); } else { S.scene = "menu"; S.sel = 0; } }
  }
  function frame() {
    window.requestAnimationFrame(frame);
    // The frame can report a 0 size while it loads; re-measure until it has a real one.
    if (window.innerWidth > 0 && window.innerHeight > 0 &&
        (canvas.width !== Math.floor(window.innerWidth * (window.devicePixelRatio || 1)) ||
         canvas.height !== Math.floor(window.innerHeight * (window.devicePixelRatio || 1)))) { resize(); }
    if (S.scene === "play") { step(); }
    else {
      if (S.scene === "between" && now() >= S.between) { startLevel(S.lv + 1); }
      else if (pressed.ENTER) { menuEnter(); }
      else if (pressed.MENU) {
        if (S.scene === "levels" || S.scene === "controls") { S.scene = "menu"; } else if (S.scene === "pause") { S.scene = "play"; S.last = now(); }
      }
      pressed = {};
    }
    draw();
  }
  resize();
  if (params.board && LEVELS.length && startBoard(params.board)) { /* started straight into a leaderboard board */ }
  canvas.focus();
  window.requestAnimationFrame(frame);
})();
