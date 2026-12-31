/* Filed chess: lobby, online games and games against the computer.
   Online: all rules and matchmaking live on the server; this page draws what it is told and sends moves through its own
   signed play address ("__chess/<action>").  Computer games and the move coach run entirely in this page (engine.js,
   analysis.js).  The coach is deliberately switched off for games in progress against other people. */
(function () {
  "use strict";
  var E = window.ChessEngine, C = window.ChessCoach;
  var API = "__chess/", PIECE_URL = "pieces/";
  var SAVE_KEY = "filed.chess.ai", COACH_KEY = "filed.chess.coach";
  var $ = function (id) { return document.getElementById(id); };
  var lobbyEl = $("lobby"), gameEl = $("game"), msgEl = $("message"), boardEl = $("board");
  var lobbyTimer = null, gameTimer = null;
  var lobbyData = null, view = null;      // view: the open game screen
  var flipped = false, flippedByUser = false;
  var squares = [], selected = -1, targets = {}, dragging = null, busy = false, pieces = [], lastMove = null, kingInCheck = false;

  /* ---------- helpers ---------- */
  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    for (var k in (attrs || {})) {
      if (k === "text") el.textContent = attrs[k];
      else if (k === "class") el.className = attrs[k];
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), attrs[k]);
      else if (attrs[k] !== false && attrs[k] != null) el.setAttribute(k, attrs[k] === true ? "" : attrs[k]);
    }
    (kids || []).forEach(function (kid) { if (kid != null) el.appendChild(typeof kid === "string" ? document.createTextNode(kid) : kid); });
    return el;
  }
  function link(text, fn, cls) { return h("a", { href: "#", "class": cls || "", text: text, onclick: function (e) { e.preventDefault(); if (!this.classList.contains("off")) fn(e); } }); }
  function say(text) { if (text) { msgEl.textContent = text; msgEl.hidden = false; } else { msgEl.hidden = true; } }
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  function lsDel(k) { try { localStorage.removeItem(k); } catch (e) {} }
  function call(action, body, query) {
    var url = API + action + (query ? "?" + query : "");
    var opts = { cache: "no-store" };
    if (body) { opts.method = "POST"; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "The server sent something unexpected." }; }).then(function (d) {
        if (r.status === 404 && !d.error) d.error = "Your session ended. Reload this page.";
        if (!r.ok && !d.error) d.error = "Request failed (" + r.status + ").";
        return d;
      });
    }, function () { return { ok: false, error: "Cannot reach the server." }; });
  }
  function timeLabel(g) { return g.base_ms ? (g.base_ms / 60000) + "+" + (g.inc_ms / 1000) : "untimed"; }
  function fmtClock(ms) {
    ms = Math.max(0, ms);
    if (ms < 20000) { var t = Math.floor(ms / 100); return Math.floor(t / 600) + ":" + ("0" + Math.floor((t % 600) / 10)).slice(-2) + "." + (t % 10); }
    var s = Math.floor(ms / 1000), hr = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (hr ? hr + ":" + ("0" + m).slice(-2) : m) + ":" + ("0" + sec).slice(-2);
  }
  function sideName(p) { return p ? p.name : "?"; }
  function resultText(g) {
    var you = g.you, r = g.result, why = g.reason ? " (" + g.reason + ")" : "";
    if (g.status === "cancelled") return g.reason === "aborted" ? "Game aborted" : "Game cancelled";
    if (r === "1/2-1/2") return "Draw" + why;
    var winner = r === "1-0" ? "w" : "b";
    if (you) return (you === winner ? "You won" : "You lost") + why;
    return sideName(winner === "w" ? g.white : g.black) + " won" + why;
  }
  function myName() { return lobbyData && lobbyData.me && lobbyData.me.name || "You"; }
  function coachOn() { return lsGet(COACH_KEY) !== "0"; }
  function sqIndex(name) { return (parseInt(name[1], 10) - 1) * 8 + "abcdefgh".indexOf(name[0]); }
  function pieceFile(p) { return PIECE_URL + (p === p.toUpperCase() ? "w" : "b") + p.toUpperCase() + ".svg"; }

  /* ---------- positions (engine side, works for every game) ---------- */
  function buildPositions(moves) {
    var pos = E.Pos.fromFen(E.START_FEN), list = [pos], sans = [];
    for (var i = 0; i < moves.length; i++) {
      var legal = pos.legalMoves(), m = pos.parseUci(moves[i], legal);
      if (m < 0) break;
      sans.push(pos.san(m, legal)); pos = pos.apply(m); list.push(pos);
    }
    return { positions: list, sans: sans };
  }
  function letters(pos) {
    var out = new Array(64);
    for (var i = 0; i < 64; i++) { var v = pos.board[i]; if (v) { var c = "PNBRQK"[Math.abs(v) - 1]; out[i] = v > 0 ? c : c.toLowerCase(); } }
    return out;
  }
  function shownPly() { return view.viewPly == null ? view.state.moves.length : view.viewPly; }
  function isLive() { return view.viewPly == null; }
  function posAt(ply) { return view.positions[Math.min(ply, view.positions.length - 1)]; }

  /* ---------- routing ---------- */
  function route() {
    leaveView();
    say("");
    var m = /^#g=(\d+)/.exec(location.hash || "");
    if (m) openGame(parseInt(m[1], 10));
    else if (location.hash === "#ai") openLocal();
    else openLobby();
  }
  function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }
  function leaveView() {
    clearTimeout(lobbyTimer); clearTimeout(gameTimer); lobbyTimer = gameTimer = null;
    if (view) {
      if (view.an && view.an.runner) view.an.runner.stop();
      if (view.ai && view.ai.runner) view.ai.runner.stop();
    }
    view = null; dragging = null; busy = false;
    var g = $("ghost"); if (g) g.remove();
  }
  window.addEventListener("hashchange", route);

  /* ---------- lobby ---------- */
  function openLobby() {
    gameEl.hidden = true; lobbyEl.hidden = false;
    loadLobby();
  }
  function offlineData() {
    return { ok: true, offline: true, me: { id: 0, name: "You" }, players: [], mine: [], open: [], live: [], recent: [], record: { w: 0, d: 0, l: 0 }, standings: [],
             time_controls: { minutes: [0, 1, 3, 5, 10, 15, 30], increments: [0, 2, 5] } };
  }
  function loadLobby() {
    call("lobby").then(function (d) {
      if (location.hash === "#ai" || location.hash.indexOf("#g=") === 0) return;
      if (!d.ok) { say(d.error); if (!form || !lobbyData) { lobbyData = offlineData(); drawLobby(lobbyData); } else drawLobby(lobbyData); lobbyTimer = setTimeout(loadLobby, 6000); return; }
      say("");
      lobbyData = d;
      drawLobby(d);
      lobbyTimer = setTimeout(loadLobby, 4000);
    });
  }
  function gameRow(g) {
    var vs = g.you === "w" ? g.black : g.you === "b" ? g.white : null;
    if (g.status === "open") return g.invited ? "Private challenge" : "Open game";
    return g.you ? "vs " + sideName(vs) : sideName(g.white) + " vs " + sideName(g.black);
  }
  function loadSaved() {
    var raw = lsGet(SAVE_KEY);
    if (!raw) return null;
    try {
      var g = JSON.parse(raw);
      if (!g || !Array.isArray(g.moves) || (g.you !== "w" && g.you !== "b") || !(g.level >= 1 && g.level <= E.LEVELS.length)) return null;
      E.replay(g.moves);
      return { level: g.level | 0, you: g.you, moves: g.moves.map(String), resigned: g.resigned === "w" || g.resigned === "b" ? g.resigned : "" };
    } catch (e) { return null; }
  }
  function saveGame(g) { lsSet(SAVE_KEY, JSON.stringify({ v: 1, level: g.level, you: g.you, moves: g.moves, resigned: g.resigned || "" })); }
  function startComputer(level, color) {
    if (color === "random") color = Math.random() < 0.5 ? "white" : "black";
    saveGame({ level: level, you: color === "white" ? "w" : "b", moves: [], resigned: "" });
    go("#ai");
  }

  var form = null;   // the "new game" forms are built once so a refresh never resets what you picked
  function option(value, text, selectedFlag) { return h("option", { value: value, text: text, selected: !!selectedFlag }); }
  function buildForm(d) {
    var f = { color: h("select", {}, [option("random", "Random"), option("white", "White"), option("black", "Black")]) };
    f.minutes = h("select", {}, d.time_controls.minutes.map(function (m) { return option(m, m ? m + " min" : "No clock", m === 10); }));
    f.incr = h("select", {}, d.time_controls.increments.map(function (n) { return option(n, "+" + n + " s"); }));
    f.who = h("select", {});
    f.minutes.addEventListener("change", function () { f.incr.disabled = !parseInt(f.minutes.value, 10); });
    f.create = h("button", { "class": "link", text: "Create game", onclick: function () {
      f.create.disabled = true;
      call("create", { color: f.color.value, minutes: parseInt(f.minutes.value, 10), increment: parseInt(f.incr.value, 10), opponent: f.who.value || null }).then(function (r) {
        f.create.disabled = false;
        if (!r.ok) { say(r.error); return; }
        go("#g=" + r.id);
      });
    } });
    f.box = h("div", { "class": "row" }, [h("label", {}, ["You play ", f.color]), h("label", {}, ["Clock ", f.minutes, " ", f.incr]), h("label", {}, ["Against ", f.who]), f.create]);
    f.aiColor = h("select", {}, [option("random", "Random"), option("white", "White"), option("black", "Black")]);
    f.aiLevel = h("select", {}, E.LEVELS.map(function (lv) { return option(lv.id, lv.name, lv.id === 3); }));
    f.aiBox = h("div", { "class": "row" }, [h("label", {}, ["You play ", f.aiColor]), h("label", {}, ["Level ", f.aiLevel]),
      h("button", { "class": "link", text: "Start game", onclick: function () {
        var saved = loadSaved();
        if (saved && !(saved.resigned || E.outcome(E.replay(saved.moves).pos, E.replay(saved.moves).keys)[0]) && saved.moves.length && !confirm("Replace your unfinished game against the computer?")) return;
        startComputer(parseInt(f.aiLevel.value, 10), f.aiColor.value);
      } })]);
    f.sig = "";
    return f;
  }
  function drawLobby(d) {
    if (!form) {
      form = buildForm(d);
      lobbyEl.textContent = "";
      form.title = h("div", { "class": "small" });
      form.lists = h("div", {});
      lobbyEl.appendChild(h("h1", { text: "Chess" }));
      lobbyEl.appendChild(form.title);
      lobbyEl.appendChild(h("h2", { text: "Play a person" }));
      lobbyEl.appendChild(form.box);
      lobbyEl.appendChild(h("h2", { text: "Play the computer" }));
      lobbyEl.appendChild(form.aiBox);
      lobbyEl.appendChild(form.lists);
    }
    var rec = d.record;
    form.title.textContent = "Playing as " + d.me.name + ", " + rec.w + " won, " + rec.d + " drawn, " + rec.l + " lost against people";
    var sig = d.players.map(function (p) { return p.id + ":" + p.name; }).join("|");
    if (sig !== form.sig) {   // refill the opponent list, keeping the current choice
      var keep = form.who.value;
      form.who.textContent = "";
      form.who.appendChild(option("", "Anyone (open game)"));
      d.players.forEach(function (p) { form.who.appendChild(option(p.id, p.name)); });
      form.who.value = keep; form.sig = sig;
    }
    form.incr.disabled = !parseInt(form.minutes.value, 10);
    form.lists.textContent = "";
    drawLists(d, form.lists);
  }
  function savedRow() {
    var saved = loadSaved();
    if (!saved) return null;
    var r = E.replay(saved.moves), out = saved.resigned ? [saved.resigned === "w" ? "0-1" : "1-0", "resignation"] : E.outcome(r.pos, r.keys);
    var status, cls = "", turn = r.pos.turn === 1 ? "w" : "b";
    if (out[0]) status = out[0] === "1/2-1/2" ? "Draw (" + out[1] + ")" : ((out[0] === "1-0" ? "w" : "b") === saved.you ? "You won" : "You lost") + " (" + out[1] + ")";
    else if (turn === saved.you) { status = "Your move"; cls = "yourmove"; } else status = "Computer’s move";
    return h("tr", {}, [h("td", { text: "vs Computer (" + E.LEVELS[saved.level - 1].name + "), you are " + (saved.you === "w" ? "White" : "Black") }), h("td", { text: "untimed" }), h("td", { "class": cls, text: status }),
      h("td", { "class": "r" }, [link("Resume", function () { go("#ai"); }), " ", link("Discard", function () { if (confirm("Discard this game against the computer?")) { lsDel(SAVE_KEY); drawLobby(lobbyData); } })])]);
  }
  function drawLists(d, root) {
    root.appendChild(h("h2", { text: "Your games" }));
    var mineRow = savedRow();
    if (!d.mine.length && !mineRow) root.appendChild(h("div", { "class": "small", text: "Nothing running. Create a game above or join an open one." }));
    else {
      var t = h("table", {}, [h("tr", {}, [h("th", { text: "Game" }), h("th", { text: "Clock" }), h("th", { text: "Status" }), h("th", { text: "" })])]);
      if (mineRow) t.appendChild(mineRow);
      d.mine.forEach(function (g) {
        var status, cls = "";
        if (g.status === "open") status = g.invited ? "Waiting for the invited player" : "Waiting for an opponent";
        else if (g.turn === g.you) { status = "Your move"; cls = "yourmove"; }
        else status = "Their move";
        var tools = [link(g.status === "open" ? "Open" : "Resume", function () { go("#g=" + g.id); })];
        if (g.status === "open") tools.push(" ", link("Cancel", function () { call("cancel", { id: g.id }).then(function (r) { if (!r.ok) say(r.error); loadLobby(); }); }));
        t.appendChild(h("tr", {}, [h("td", { text: gameRow(g) }), h("td", { text: timeLabel(g) }), h("td", { "class": cls, text: status }), h("td", { "class": "r" }, tools)]));
      });
      root.appendChild(t);
    }
    root.appendChild(h("h2", { text: "Open games" }));
    if (!d.open.length) root.appendChild(h("div", { "class": "small", text: "Nobody is waiting right now." }));
    else {
      var o = h("table", {}, [h("tr", {}, [h("th", { text: "Player" }), h("th", { text: "Plays" }), h("th", { text: "Clock" }), h("th", { text: "" })])]);
      d.open.forEach(function (g) {
        var plays = g.color === "random" ? "Random" : g.color === "white" ? "White" : "Black";
        o.appendChild(h("tr", {}, [
          h("td", { text: g.creator.name + (g.invited ? " (challenged you)" : "") }), h("td", { text: plays }), h("td", { text: timeLabel(g) }),
          h("td", { "class": "r" }, [link("Join", function () { call("join", { id: g.id }).then(function (r) { if (!r.ok) { say(r.error); loadLobby(); } else go("#g=" + g.id); }); })])]));
      });
      root.appendChild(o);
    }
    if (d.live.length) {
      root.appendChild(h("h2", { text: "Live games" }));
      var l = h("table", {});
      d.live.forEach(function (g) {
        l.appendChild(h("tr", {}, [h("td", { text: sideName(g.white) + " vs " + sideName(g.black) }), h("td", { text: timeLabel(g) }), h("td", { text: "move " + (Math.floor(g.ply / 2) + 1) }), h("td", { "class": "r" }, [link("Watch", function () { go("#g=" + g.id); })])]));
      });
      root.appendChild(l);
    }
    if (d.recent.length) {
      root.appendChild(h("h2", { text: "Your recent games" }));
      var rc = h("table", {});
      d.recent.forEach(function (g) {
        rc.appendChild(h("tr", {}, [h("td", { text: gameRow(g) }), h("td", { text: resultText(g) }), h("td", { "class": "r" }, [link("Review", function () { go("#g=" + g.id); })])]));
      });
      root.appendChild(rc);
    }
    if (d.standings.length) {
      root.appendChild(h("h2", { text: "Standings" }));
      var st = h("table", {}, [h("tr", {}, [h("th", { text: "Player" }), h("th", { "class": "r", text: "Won" }), h("th", { "class": "r", text: "Drawn" }), h("th", { "class": "r", text: "Lost" })])]);
      d.standings.forEach(function (p) {
        st.appendChild(h("tr", {}, [h("td", { text: p.name }), h("td", { "class": "r", text: p.w }), h("td", { "class": "r", text: p.d }), h("td", { "class": "r", text: p.l })]));
      });
      root.appendChild(st);
    }
  }

  /* ---------- game screen: shared ---------- */
  function newView(kind, id) {
    lobbyEl.hidden = true; gameEl.hidden = false;
    view = { kind: kind, id: id, state: null, positions: [E.Pos.fromFen(E.START_FEN)], sans: [], posKey: "", viewPly: null, dirty: true,
             an: { evals: {}, started: false, running: false, runner: new C.Runner() }, ai: null, hint: false };
    flippedByUser = false; selected = -1; targets = {}; pieces = []; lastMove = null;
    buildBoard();
    $("status").textContent = "Loading…";
    ["actions", "moves", "review", "nav"].forEach(function (id) { $(id).textContent = ""; });
    $("result").hidden = true; $("coach").hidden = true; $("evalbar").hidden = true; $("board-wrap").classList.remove("has-eval");
    return view;
  }
  function applyState(g) {
    g.gotAt = performance.now();
    var prev = view.state, key = g.moves.join(" ");
    var changed = !prev || prev.ply !== g.ply || prev.status !== g.status || prev.draw_offer !== g.draw_offer || prev.you !== g.you || prev.check !== g.check ||
                  key !== view.posKey || (prev.white || {}).id !== (g.white || {}).id || (prev.black || {}).id !== (g.black || {}).id;
    if (key !== view.posKey) {
      try { var b = buildPositions(g.moves); view.positions = b.positions; view.sans = b.sans; } catch (e) { view.positions = [E.Pos.fromFen(E.START_FEN)]; view.sans = g.san || []; }
      view.posKey = key;
      for (var p in view.an.evals) if (+p > g.moves.length) delete view.an.evals[p];   // a take-back can shorten the game
    }
    view.state = g;
    if (!flippedByUser) flipped = g.you === "b";
    if (!changed && !view.dirty) return;   // nothing new: keep the board (and any piece being dragged) untouched
    view.dirty = false;
    if (prev && (prev.ply !== g.ply || prev.status !== g.status)) { selected = -1; view.hint = false; }
    if (view.viewPly != null && view.viewPly >= g.moves.length) view.viewPly = null;
    renderAll();
    maybeAnalyze();
  }
  function renderAll() {
    if (!view || !view.state) return;
    syncBoardData();
    if (selected >= 0 && !targets[selected]) selected = -1;
    drawBoard(); drawMeta(); drawMoves(); drawCoach(); drawNav(); drawReview(); drawActions(); drawEvalBar();
  }
  function syncBoardData() {
    var s = view.state, ply = shownPly(), pos = posAt(ply);
    pieces = letters(pos);
    lastMove = ply > 0 ? s.moves[ply - 1] : null;
    kingInCheck = pos.inCheck();
    targets = {};
    if (isLive()) (s.legal || []).forEach(function (u) {
      var from = sqIndex(u.slice(0, 2)), to = sqIndex(u.slice(2, 4));
      (targets[from] = targets[from] || {})[to] = (targets[from][to] || []).concat(u);
    });
  }

  /* ---------- board ---------- */
  function buildBoard() {
    boardEl.textContent = ""; squares = [];
    for (var i = 0; i < 64; i++) { var el = h("div", { "class": "sq" }); boardEl.appendChild(el); squares.push(el); }
  }
  function displaySquare(i) {   // display cell -> board square
    var row = Math.floor(i / 8), col = i % 8;
    return flipped ? row * 8 + (7 - col) : (7 - row) * 8 + col;
  }
  function hintSquares() {
    if (!view.hint || !isLive() || view.kind !== "local") return [];
    var ev = view.an.evals[view.state.moves.length];
    return ev && ev.best ? [sqIndex(ev.best.slice(0, 2)), sqIndex(ev.best.slice(2, 4))] : [];
  }
  function drawBoard() {
    if (!view || !view.state) return;
    var ply = shownPly(), turn = ply % 2 === 0 ? "w" : "b", kingSq = kingInCheck ? pieces.indexOf(turn === "w" ? "K" : "k") : -1;
    var lm = lastMove ? [sqIndex(lastMove.slice(0, 2)), sqIndex(lastMove.slice(2, 4))] : [], hint = hintSquares();
    for (var i = 0; i < 64; i++) {
      var sq = displaySquare(i), el = squares[i], p = pieces[sq], file = sq & 7, rank = sq >> 3;
      var cls = "sq " + (((file + rank) % 2) ? "light" : "dark");
      if (lm.indexOf(sq) >= 0) cls += " last";
      if (sq === kingSq) cls += " check";
      if (sq === selected) cls += " sel";
      if (hint.indexOf(sq) >= 0) cls += " hint";
      if (selected >= 0 && targets[selected] && targets[selected][sq]) cls += " target" + (p ? " has" : "");
      if (dragging && dragging.from === sq) cls += " drag";
      el.className = cls;
      el.textContent = "";
      if (p) el.appendChild(h("img", { src: pieceFile(p), alt: p, draggable: "false" }));
      var row = Math.floor(i / 8), col = i % 8;
      if (col === 0) el.appendChild(h("span", { "class": "coord r", text: String(rank + 1) }));
      if (row === 7) el.appendChild(h("span", { "class": "coord f", text: "abcdefgh"[file] }));
    }
  }
  var VALUE = { P: 1, N: 3, B: 3, R: 5, Q: 9 };
  function material() {
    var have = { w: 0, b: 0 };
    pieces.forEach(function (p) { if (p && p.toUpperCase() !== "K") have[p === p.toUpperCase() ? "w" : "b"] += VALUE[p.toUpperCase()]; });
    return have.w - have.b;
  }
  function drawMeta() {
    var s = view.state, bottom = flipped ? "b" : "w", top = flipped ? "w" : "b";
    var strips = { top: $("strip-top"), bottom: $("strip-bottom") };
    [["top", top], ["bottom", bottom]].forEach(function (pair) {
      var el = strips[pair[0]], color = pair[1], player = color === "w" ? s.white : s.black;
      var who = el.querySelector(".who");
      who.textContent = (player ? player.name : "Waiting for an opponent…") + (s.you === color && !s.local ? " (you)" : "");
      who.className = "who" + (s.status === "active" && s.turn === color ? " turn" : "");
      var diff = material(), mine = color === "w" ? diff : -diff;
      el.querySelector(".mat").textContent = mine > 0 ? "+" + mine : "";
      el.querySelector(".clock").style.display = s.clock.timed ? "" : "none";
      el.querySelector(".clock").dataset.color = color;
    });
    var text;
    if (s.status === "open") text = s.creator.id === s.me ? "Waiting for an opponent" : "Open game";
    else if (s.status === "active") {
      if (view.ai && view.ai.thinking) text = "Computer is thinking…";
      else text = !s.you ? "Watching, " + (s.turn === "w" ? "White" : "Black") + " to move" : s.turn === s.you ? "Your move" : "Waiting for " + sideName(s.turn === "w" ? s.white : s.black);
    } else text = resultText(s);
    if (s.status === "active" && s.check) text += ", check";
    if (!isLive()) text = "Viewing the position after move " + view.viewPly + " of " + s.moves.length;
    $("status").textContent = text;
    $("status").className = isLive() && s.status === "active" && s.you && s.turn === s.you ? "yourmove" : "";
    var res = $("result");
    if (s.status === "finished" || s.status === "cancelled") { res.hidden = false; res.textContent = resultText(s); } else res.hidden = true;
  }

  /* ---------- coach: evaluation, feedback, graph, review ---------- */
  function analysisVisible() {
    var s = view && view.state;
    if (!s || s.status === "open" || s.status === "cancelled" || !s.moves) return false;
    if (view.kind === "local") return coachOn() || view.an.started;
    return s.status === "finished" && view.an.started;    // never during a live game against another person
  }
  function canAnalyze() {   // may this game be analysed right now?
    var s = view && view.state;
    return !!s && s.moves.length > 0 && (view.kind === "local" ? true : s.status === "finished");
  }
  function maybeAnalyze() {
    if (!view || !view.state) return;
    if (view.kind === "local" && coachOn() && !view.an.started) view.an.started = true;
    pump();
  }
  function pump() {
    var an = view && view.an;
    if (!an || !an.started || an.running || !canAnalyze()) return;
    if (view.kind === "local" && (!coachOn() && view.state.status === "active")) return;
    if (view.ai && view.ai.thinking) return;               // keep the computer's own search at full speed
    var s = view.state, n = s.moves.length, ply = -1;
    if (an.evals[n] === undefined) ply = n; else for (var p = 0; p <= n; p++) if (an.evals[p] === undefined) { ply = p; break; }
    if (ply < 0) { drawCoach(); return; }
    var v = view, prefix = s.moves.slice(0, ply), key = prefix.join(" ");
    an.running = true;
    an.runner.run(prefix, { depth: 7, timeMs: ply === n ? 1200 : 600, qs: true, margin: 0 }).then(function (res) {
      if (view !== v) return;
      an.running = false;
      if (v.state.moves.slice(0, ply).join(" ") === key) an.evals[ply] = { score: res.score, best: res.move, depth: res.depth };
      drawBoard(); drawCoach(); drawMoves(); drawReview(); drawEvalBar(); drawActions();
      pump();
    }, function () { if (view === v) an.running = false; });
  }
  function whiteCp(ply) {   // engine score of the position after ``ply`` moves, from White's side; null when not analysed
    var ev = view.an.evals[ply];
    return ev ? (ply % 2 === 0 ? ev.score : -ev.score) : null;
  }
  function nearestCp(ply) {
    for (var p = ply; p >= 0; p--) { var cp = whiteCp(p); if (cp !== null) return cp; }
    return null;
  }
  function reviews() { return C.review(view.an.evals, view.state.moves); }
  function drawEvalBar() {
    var bar = $("evalbar"), wrap = $("board-wrap"), on = analysisVisible();
    bar.hidden = !on; wrap.classList.toggle("has-eval", on);
    if (!on) return;
    var cp = nearestCp(shownPly()), pct = cp === null ? 50 : C.winPct(cp);
    bar.querySelector(".ew").style.flexBasis = pct + "%"; bar.querySelector(".eb").style.flexBasis = (100 - pct) + "%";
    bar.classList.toggle("flip", flipped);
    var label = cp === null ? "" : C.fmtEval(cp).replace(/^\+/, ""), wn = bar.querySelector(flipped ? ".top" : ".bottom"), bn = bar.querySelector(flipped ? ".bottom" : ".top");
    wn.textContent = cp !== null && cp >= 0 ? label : ""; wn.style.color = "#111111";
    bn.textContent = cp !== null && cp < 0 ? label.replace(/^-/, "") : ""; bn.style.color = "#eeeeee";
  }
  function quality(i) { var r = reviews()[i]; return r ? r.quality : null; }
  function drawCoach() {
    var box = $("coach");
    if (!analysisVisible()) { box.hidden = true; return; }
    var s = view.state, ply = shownPly(), mine = s.you === "b" ? -1 : 1, cp = whiteCp(ply);
    box.hidden = false; box.textContent = "";
    if (cp === null) {
      var near = nearestCp(ply);
      box.appendChild(h("div", { "class": "big", text: near === null ? "Analyzing…" : "Analyzing this position…" }));
    } else {
      var w = C.winPct(cp);
      box.appendChild(h("div", { "class": "big", text: C.fmtEval(cp) + ", " + C.describe(cp, mine, !s.you) }));
      box.appendChild(h("div", { "class": "sub", text: "Winning chances: White " + Math.round(w) + "%, Black " + Math.round(100 - w) + "%" }));
    }
    // feedback about one move: the one just shown, or (live, against the computer) your latest move
    var rv = reviews(), idx = -1;
    if (!isLive()) idx = ply - 1;
    else if (view.kind === "local" && s.you) { for (var i = s.moves.length - 1; i >= 0; i--) if ((i % 2 === 0 ? "w" : "b") === s.you) { idx = i; break; } }
    else idx = s.moves.length - 1;
    if (idx >= 0) {
      var r = rv[idx], san = view.sans[idx] || s.moves[idx], mover = idx % 2 === 0 ? "w" : "b";
      var who = s.local ? (mover === s.you ? "You" : "The computer") : sideName(mover === "w" ? s.white : s.black);
      var line = h("div", { "class": "feedback" });
      line.appendChild(document.createTextNode(Math.floor(idx / 2) + 1 + (mover === "w" ? ". " : "… ") + san + ": "));
      if (!r) line.appendChild(h("span", { "class": "sub", text: "analyzing…" }));
      else {
        line.appendChild(h("span", { "class": "q q-" + r.quality.id, text: r.quality.label }));
        if (r.loss >= 2) line.appendChild(h("span", { "class": "sub", text: " (" + who + " gave up " + Math.round(r.loss) + "% of the winning chances)" }));
        if (r.quality.id !== "best" && r.best) {
          try { var before = posAt(idx), bm = before.parseUci(r.best); if (bm >= 0) line.appendChild(h("div", { "class": "sub", text: "Best was " + before.san(bm) + " (" + C.fmtEval((idx % 2 === 0 ? 1 : -1) * r.before) + ")" })); } catch (e) {}
        }
      }
      box.appendChild(h("div", { "style": "margin-top:6px" }, [line]));
    }
    if (view.hint && isLive() && view.kind === "local") {
      var ev = view.an.evals[s.moves.length];
      if (ev && ev.best) { try { var here = posAt(s.moves.length); box.appendChild(h("div", { "class": "sub", text: "Suggested move: " + here.san(here.parseUci(ev.best)) })); } catch (e) {} }
    }
    var done = 0, total = s.moves.length + 1; for (var p = 0; p < total; p++) if (view.an.evals[p] !== undefined) done++;
    if (done < total && view.an.started) box.appendChild(h("div", { "class": "sub", text: "Analyzing… " + done + " of " + total + " positions" }));
    drawGraph(box);
  }
  function drawGraph(box) {
    var s = view.state, n = s.moves.length, pts = [];
    for (var p = 0; p <= n; p++) { var cp = whiteCp(p); if (cp !== null) pts.push([p, C.winPct(cp)]); }
    if (pts.length < 2) return;
    var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("id", "graph"); svg.setAttribute("viewBox", "0 0 100 40"); svg.setAttribute("preserveAspectRatio", "none");
    function el(tag, attrs) { var e = document.createElementNS(NS, tag); for (var k in attrs) e.setAttribute(k, attrs[k]); svg.appendChild(e); return e; }
    el("line", { "class": "mid", x1: 0, y1: 20, x2: 100, y2: 20 });
    var x = function (p) { return n ? p / n * 100 : 0; }, y = function (w) { return 40 - w * 0.4; };
    el("polyline", { "class": "line", points: pts.map(function (q) { return x(q[0]).toFixed(2) + "," + y(q[1]).toFixed(2); }).join(" ") });
    var cur = shownPly(); el("line", { "class": "cur", x1: x(cur), y1: 0, x2: x(cur), y2: 40 });
    svg.addEventListener("click", function (e) {
      var rect = svg.getBoundingClientRect(), ply = Math.round((e.clientX - rect.left) / rect.width * n);
      setView(Math.max(0, Math.min(n, ply)));
    });
    box.appendChild(svg);
  }
  var QUALITY_ORDER = ["best", "excellent", "good", "inaccuracy", "mistake", "blunder"];
  function drawReview() {
    var box = $("review"); box.textContent = "";
    if (!analysisVisible() || view.state.status === "active") return;
    var sum = C.summarize(reviews());
    if (!sum.w.moves && !sum.b.moves) return;
    var s = view.state, names = [s.local ? (s.you === "w" ? "You" : "Computer") : sideName(s.white), s.local ? (s.you === "b" ? "You" : "Computer") : sideName(s.black)];
    var t = h("table", {}, [h("tr", {}, [h("th", { text: "Review" }), h("th", { "class": "r", text: names[0] }), h("th", { "class": "r", text: names[1] })])]);
    t.appendChild(h("tr", {}, [h("td", { text: "Accuracy" }), h("td", { "class": "r", text: sum.w.accuracy === null ? "-" : Math.round(sum.w.accuracy) + "%" }), h("td", { "class": "r", text: sum.b.accuracy === null ? "-" : Math.round(sum.b.accuracy) + "%" })]));
    C.QUALITY.forEach(function (q) {
      t.appendChild(h("tr", {}, [h("td", { "class": "q-" + q.id, text: q.label }), h("td", { "class": "r", text: sum.w.counts[q.id] || 0 }), h("td", { "class": "r", text: sum.b.counts[q.id] || 0 })]));
    });
    box.appendChild(t);
  }

  /* ---------- move list + navigation ---------- */
  var MARKS = { inaccuracy: "?!", mistake: "?", blunder: "??" };
  function setView(ply) {
    var n = view.state.moves.length;
    view.viewPly = ply >= n ? null : Math.max(0, ply);
    selected = -1;
    renderAll();
  }
  function drawMoves() {
    var s = view.state, box = $("moves"), sans = view.sans.length === s.moves.length ? view.sans : (s.san || []), shown = analysisVisible();
    var rv = shown ? reviews() : [], cur = shownPly();
    var atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
    box.textContent = "";
    function cell(i) {
      if (i >= sans.length) return h("td", { text: "" });
      var q = rv[i] && rv[i].quality, kids = [sans[i]];
      if (q && MARKS[q.id]) kids.push(h("span", { "class": "mk q-" + q.id, text: MARKS[q.id] }));
      var td = h("td", { "class": "m" + (i + 1 === cur ? " cur" : ""), onclick: function () { setView(i + 1); } }, kids);
      return td;
    }
    var t = h("table", {});
    for (var i = 0; i < sans.length; i += 2) t.appendChild(h("tr", {}, [h("td", { "class": "n", text: (i / 2 + 1) + "." }), cell(i), cell(i + 1)]));
    box.appendChild(t);
    if (atBottom && isLive()) box.scrollTop = box.scrollHeight;
    var curCell = box.querySelector(".cur"); if (curCell && !isLive()) curCell.scrollIntoView({ block: "nearest" });
  }
  function drawNav() {
    var nav = $("nav"), n = view.state.moves.length, cur = shownPly();
    nav.textContent = "";
    if (!n) return;
    nav.appendChild(link("Start", function () { setView(0); }, cur === 0 ? "off" : ""));
    nav.appendChild(link("Prev", function () { setView(cur - 1); }, cur === 0 ? "off" : ""));
    nav.appendChild(link("Next", function () { setView(cur + 1); }, isLive() ? "off" : ""));
    nav.appendChild(link("Live", function () { setView(n); }, isLive() ? "off" : ""));
  }

  /* ---------- actions ---------- */
  function drawActions() {
    var s = view.state, box = $("actions");
    box.textContent = "";
    if (view.kind === "local") return drawLocalActions(box);
    if (s.status === "open") {
      if (s.creator.id === s.me) box.appendChild(link("Cancel game", function () { call("cancel", { id: s.id }).then(function () { go("#"); }); }));
      else box.appendChild(link("Join this game", function () { act("join"); }));
    } else if (s.status === "active" && s.you) {
      var early = s.ply < 2;
      box.appendChild(link(early ? "Abort game" : "Resign", function () { if (confirm(early ? "Abort this game?" : "Resign this game?")) act("resign"); }));
      var other = s.you === "w" ? "b" : "w";
      if (s.draw_offer === other) {
        box.appendChild(link("Accept draw", function () { act("draw", { "do": "accept" }); }));
        box.appendChild(link("Decline draw", function () { act("draw", { "do": "decline" }); }));
      } else if (s.draw_offer === s.you) box.appendChild(link("Withdraw draw offer", function () { act("draw", { "do": "withdraw" }); }));
      else box.appendChild(link("Offer draw", function () { act("draw", { "do": "offer" }); }, early ? "off" : ""));
    } else if (s.status === "finished" && s.moves.length && !view.an.started) {
      box.appendChild(link("Analyze game", function () { view.an.started = true; renderAll(); pump(); }));
    }
    box.appendChild(link("Back to lobby", function () { go("#"); }));
  }
  function act(action, body) {
    return call(action, Object.assign({ id: view.id }, body || {})).then(function (d) {
      if (!view) return d;
      if (!d.ok) { say(d.error); pollNow(); return d; }
      say(""); applyState(d.game); return d;
    });
  }

  /* ---------- online games ---------- */
  function openGame(id) {
    newView("online", id);
    poll(id, true);
    tickClocks();
  }
  function poll(id, first) {
    call("game", null, "id=" + id).then(function (d) {
      if (!view || view.id !== id) return;
      if (!d.ok) {
        say(d.error);
        if (first) { $("status").textContent = ""; return; }
      } else { say(""); applyState(d.game); }
      var s = view.state, delay = !s ? 5000 : s.status === "active" ? 1200 : s.status === "open" ? 2000 : 15000;
      if (document.hidden) delay = Math.max(delay, 4000);
      gameTimer = setTimeout(function () { poll(id, false); }, delay);
    });
  }
  function pollNow() { if (!view || view.kind !== "online") return; clearTimeout(gameTimer); var id = view.id; call("game", null, "id=" + id).then(function (d) { if (view && view.id === id && d.ok) applyState(d.game); gameTimer = setTimeout(function () { poll(id, false); }, 1200); }); }
  function tickClocks() {
    if (!view || view.kind !== "online") return;
    var s = view.state;
    if (s && s.clock && s.clock.timed) {
      var elapsed = performance.now() - s.gotAt;
      ["strip-top", "strip-bottom"].forEach(function (id) {
        var el = $(id).querySelector(".clock"), color = el.dataset.color;
        if (!color) return;
        var ms = color === "w" ? s.clock.white : s.clock.black, run = s.clock.running === color;
        if (run) ms -= elapsed;
        el.textContent = fmtClock(ms);
        el.className = "clock" + (run ? " run" : s.status === "active" ? "" : " idle") + (ms < 20000 && s.status === "active" ? " low" : "");
      });
      if (s.status === "active" && s.clock.running && ((s.clock.running === "w" ? s.clock.white : s.clock.black) - elapsed) <= 0 && !view.flagPoll) {
        view.flagPoll = true; setTimeout(function () { if (view) { view.flagPoll = false; pollNow(); } }, 400);
      }
    }
    requestAnimationFrame(function () { setTimeout(tickClocks, 100); });
  }

  /* ---------- games against the computer ---------- */
  function openLocal() {
    var saved = loadSaved();
    if (!saved) { go("#"); return; }
    newView("local", "ai");
    view.ai = { level: saved.level, you: saved.you, moves: saved.moves, resigned: saved.resigned, thinking: false, runner: new C.Runner() };
    refreshLocal();
  }
  function refreshLocal() {
    var g = view.ai, r = E.replay(g.moves), pos = r.pos, out = g.resigned ? [g.resigned === "w" ? "0-1" : "1-0", "resignation"] : E.outcome(pos, r.keys);
    var level = E.LEVELS[g.level - 1], active = !out[0], turn = pos.turn === 1 ? "w" : "b";
    var me = { id: 1, name: myName() }, cpu = { id: 0, name: "Computer (" + level.name + ")" };
    var state = {
      id: 0, status: active ? "active" : "finished", ply: g.moves.length, local: true, me: 1, creator: me,
      white: g.you === "w" ? me : cpu, black: g.you === "b" ? me : cpu, you: g.you, turn: turn, result: out[0], reason: out[1],
      fen: pos.fen(), moves: g.moves.slice(), san: [], check: pos.inCheck(), draw_offer: "", base_ms: 0, inc_ms: 0,
      clock: { white: 0, black: 0, running: "", now: 0, timed: false },
      legal: active && turn === g.you ? pos.legalMoves().map(E.uci) : []
    };
    g.thinking = active && turn !== g.you;      // set first, so background analysis waits and the computer gets the whole CPU
    g.job = (g.job || 0) + 1;                   // any search still running for an older position is now stale
    view.dirty = true;
    applyState(state);
    if (g.thinking) aiTurn();
  }
  function aiTurn() {
    var g = view.ai, s = view.state, v = view, job = g.job, level = E.LEVELS[g.level - 1], started = performance.now();
    g.runner.run(s.moves, { depth: level.depth, timeMs: level.timeMs, qs: level.qs, margin: level.margin }).then(function (res) {
      setTimeout(function () {
        if (view !== v || g.job !== job || v.state.status !== "active") return;   // the game moved on (resigned, taken back, left)
        if (res.move) localPlay(res.move); else { g.thinking = false; drawMeta(); pump(); }
      }, Math.max(0, 450 - (performance.now() - started)));
    }, function () { if (view === v && g.job === job) { g.thinking = false; drawMeta(); } });
  }
  function localPlay(uci) {
    var g = view.ai;
    g.moves.push(uci); saveGame(g);
    view.hint = false;
    refreshLocal();
  }
  function takeBack() {
    var g = view.ai;
    if (g.thinking) return;
    var moves = g.moves.slice(), mine = g.you;
    while (moves.length) { moves.pop(); if ((moves.length % 2 === 0 ? "w" : "b") === mine) break; }
    if (!moves.length && mine === "b") return;
    if (moves.length >= g.moves.length) return;
    g.moves = moves; g.resigned = ""; saveGame(g); view.viewPly = null; view.hint = false;
    refreshLocal();
  }
  function takeBackPossible() {
    var g = view.ai; if (g.thinking || !g.moves.length) return false;
    if (g.you === "b" && g.moves.length < 2) return false;
    return true;
  }
  function drawLocalActions(box) {
    var s = view.state, g = view.ai;
    if (s.status === "active") {
      box.appendChild(link("Resign", function () { if (confirm("Resign this game?")) { g.resigned = g.you; saveGame(g); refreshLocal(); } }));
      box.appendChild(link("Take back", takeBack, takeBackPossible() ? "" : "off"));
      if (coachOn()) box.appendChild(link(view.hint ? "Hide suggestion" : "Suggest a move", function () { view.hint = !view.hint; view.an.started = true; renderAll(); pump(); }, s.turn === g.you ? "" : "off"));
    } else {
      box.appendChild(link("Play again", function () { startComputer(g.level, g.you === "w" ? "black" : "white"); }));
      if (takeBackPossible() && !g.resigned) box.appendChild(link("Take back", takeBack));
      if (!view.an.started) box.appendChild(link("Analyze game", function () { view.an.started = true; renderAll(); pump(); }));
    }
    box.appendChild(link(coachOn() ? "Coach: on" : "Coach: off", function () {
      lsSet(COACH_KEY, coachOn() ? "0" : "1"); view.hint = false;
      if (coachOn()) view.an.started = true;
      else if (view.state.status === "active") view.an.started = false;
      renderAll(); pump();
    }));
    box.appendChild(link("Back to lobby", function () { go("#"); }));
  }

  /* ---------- input: click or drag ---------- */
  function cellFromEvent(e) {
    var rect = boardEl.getBoundingClientRect();
    var col = Math.floor((e.clientX - rect.left) / rect.width * 8), row = Math.floor((e.clientY - rect.top) / rect.height * 8);
    if (col < 0 || col > 7 || row < 0 || row > 7) return -1;
    return displaySquare(row * 8 + col);
  }
  function mine(sq) {
    var s = view && view.state, p = pieces[sq];
    return !!(s && isLive() && s.status === "active" && s.you && s.turn === s.you && p && (p === p.toUpperCase()) === (s.you === "w") && !(view.ai && view.ai.thinking));
  }
  boardEl.addEventListener("pointerdown", function (e) {
    if (!view || !view.state || busy || e.button > 0) return;
    var sq = cellFromEvent(e);
    if (sq < 0) return;
    if (selected >= 0 && targets[selected] && targets[selected][sq]) { attempt(selected, sq); return; }
    if (mine(sq) && targets[sq]) {
      selected = sq; dragging = { from: sq, moved: false, x: e.clientX, y: e.clientY };
      var img = h("img", { id: "ghost", src: pieceFile(pieces[sq]), alt: "" });
      img.style.left = e.clientX + "px"; img.style.top = e.clientY + "px"; img.style.display = "none";
      document.body.appendChild(img);
      try { boardEl.setPointerCapture(e.pointerId); } catch (x) {}
      drawBoard();
    } else if (selected >= 0) { selected = -1; drawBoard(); }
  });
  boardEl.addEventListener("pointermove", function (e) {
    if (!dragging) return;
    if (!dragging.moved && Math.abs(e.clientX - dragging.x) + Math.abs(e.clientY - dragging.y) < 6) return;
    dragging.moved = true;
    var g = $("ghost"), size = boardEl.getBoundingClientRect().width / 8;
    if (g) { g.style.display = ""; g.style.left = e.clientX + "px"; g.style.top = e.clientY + "px"; g.style.width = size + "px"; g.style.height = size + "px"; g.style.margin = (-size / 2) + "px 0 0 " + (-size / 2) + "px"; }
    if (!dragging.painted) { dragging.painted = true; drawBoard(); }
  });
  function endDrag(e, cancel) {
    if (!dragging) return;
    var d = dragging; dragging = null;
    var g = $("ghost"); if (g) g.remove();
    try { boardEl.releasePointerCapture(e.pointerId); } catch (x) {}
    var sq = cancel ? -1 : cellFromEvent(e);
    if (d.moved && sq >= 0 && sq !== d.from && targets[d.from] && targets[d.from][sq]) { attempt(d.from, sq); return; }
    if (d.moved) selected = -1;   // dropped somewhere else: cancel; a plain click keeps the piece selected
    drawBoard();
  }
  boardEl.addEventListener("pointerup", function (e) { endDrag(e, false); });
  boardEl.addEventListener("pointercancel", function (e) { endDrag(e, true); });

  function attempt(from, to) {
    var options = targets[from][to];
    if (options.length > 1) { askPromotion(options, function (uci) { send(from, to, uci); }); return; }
    send(from, to, options[0]);
  }
  function send(from, to, uci) {
    if (view.kind === "local") { selected = -1; localPlay(uci); return; }
    var s = view.state, moved = pieces[from];
    busy = true; selected = -1; view.dirty = true;
    pieces[to] = uci.length === 5 ? (s.you === "w" ? uci[4].toUpperCase() : uci[4]) : moved; pieces[from] = undefined;   // show it at once
    lastMove = uci; targets = {}; drawBoard();
    act("move", { move: uci }).then(function () { busy = false; });
  }
  function askPromotion(options, done) {
    var box = h("div", { "class": "box" }), mount = $("promo"), s = view.state;
    mount.textContent = "";
    ["q", "r", "b", "n"].forEach(function (c) {
      var uci = options.filter(function (o) { return o[4] === c; })[0];
      if (!uci) return;
      box.appendChild(h("button", { type: "button", title: c, onclick: function (e) { e.stopPropagation(); mount.hidden = true; done(uci); } },
        [h("img", { src: PIECE_URL + s.you + c.toUpperCase() + ".svg", alt: c })]));
    });
    mount.appendChild(box); mount.hidden = false;
    mount.onclick = function () { mount.hidden = true; };
  }

  $("back").addEventListener("click", function (e) { e.preventDefault(); go("#"); });
  $("flip").addEventListener("click", function (e) { e.preventDefault(); flipped = !flipped; flippedByUser = true; if (view && view.state) renderAll(); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { selected = -1; $("promo").hidden = true; if (view && view.state) drawBoard(); return; }
    if (!view || !view.state || !view.state.moves.length || /^(SELECT|INPUT|TEXTAREA)$/.test((e.target || {}).tagName || "")) return;
    var n = view.state.moves.length, cur = shownPly();
    if (e.key === "ArrowLeft") { setView(cur - 1); e.preventDefault(); }
    else if (e.key === "ArrowRight") { setView(cur + 1); e.preventDefault(); }
    else if (e.key === "Home") { setView(0); e.preventDefault(); }
    else if (e.key === "End") { setView(n); e.preventDefault(); }
  });

  route();
})();
