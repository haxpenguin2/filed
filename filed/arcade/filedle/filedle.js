/* Filedle: the Filed wordle.  The day's word is a 5-letter word someone texted in Filed chat; the server
   picks it, judges every guess and keeps the archive, so this page never sees the word until the game ends.
   All server traffic goes through the page's own signed play address ("__filedle/<action>"). */
(function () {
  "use strict";
  var API = "__filedle/";
  var ROWS = 6, COLS = 5;
  var KEYS = ["qwertyuiop", "asdfghjkl", "zxcvbnm"];
  var $ = function (id) { return document.getElementById(id); };
  var boardEl = $("board"), keysEl = $("keyboard"), msgEl = $("msg"), revealEl = $("reveal"), bylineEl = $("byline");
  var state = { day: "", status: "loading", attribution: [], guesses: [], word: "", row: 0, col: 0, busy: false, over: false };
  var tiles = [], keyEls = {};
  var loaded = { archive: false, stats: false };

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
  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }

  function say(text, good) {
    msgEl.textContent = text || "";
    msgEl.className = "small" + (good ? " good" : "");
    msgEl.hidden = !text;
  }

  function call(action, body, query) {
    var url = API + action + (query ? "?" + query : "");
    var opts = { cache: "no-store" };
    if (body) { opts.method = "POST"; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "The server sent something unexpected." }; }).then(function (d) {
        if (r.status === 404 && !d.error) d.error = "Your session ended. Reload this page.";
        return d;
      });
    });
  }

  /* ---------- board ---------- */
  function buildBoard() {
    boardEl.textContent = "";
    tiles = [];
    for (var r = 0; r < ROWS; r++) {
      var row = h("div", { "class": "row" });
      tiles.push([]);
      for (var c = 0; c < COLS; c++) {
        var tile = h("div", { "class": "tile" });
        tiles[r].push(tile);
        row.appendChild(tile);
      }
      boardEl.appendChild(row);
    }
  }

  function buildKeyboard() {
    keysEl.textContent = "";
    keyEls = {};
    KEYS.forEach(function (letters, i) {
      var row = h("div", { "class": "krow" });
      if (i === 2) row.appendChild(makeKey("enter", "Enter", "wide"));
      letters.split("").forEach(function (ch) { row.appendChild(makeKey(ch, ch)); });
      if (i === 2) row.appendChild(makeKey("back", "⌫", "wide"));
      keysEl.appendChild(row);
    });
  }

  function makeKey(name, label, cls) {
    var el = h("button", { type: "button", "class": "key" + (cls ? " " + cls : ""), "data-key": name, text: label,
      onclick: function () { press(name); } });
    keyEls[name] = el;
    return el;
  }

  function setTile(r, c, letter, color) {
    var tile = tiles[r][c];
    tile.textContent = letter ? letter : "";
    tile.className = "tile" + (letter ? " filled" : "") + (color ? " " + color : "");
  }

  function renderGuesses() {
    state.guesses.forEach(function (g, r) {
      for (var c = 0; c < COLS; c++) setTile(r, c, g.word.charAt(c), g.colors[c]);
    });
    state.row = Math.min(state.guesses.length, ROWS - 1);
    state.col = 0;
  }

  function colorKey(letter, color) {
    var el = keyEls[letter];
    if (!el) return;
    var rank = { gray: 0, yellow: 1, green: 2 };
    var current = el.className.replace("key", "").trim();
    if (current && rank[current] >= rank[color]) return;
    el.className = "key " + color;
  }

  function colorKeysFor(guess, colors) {
    for (var i = 0; i < guess.length; i++) colorKey(guess.charAt(i), colors[i]);
  }

  /* ---------- input ---------- */
  function press(name) {
    if (state.busy || state.over) return;
    if (name === "enter") return submit();
    if (name === "back") return erase();
    if (/^[a-z]$/.test(name)) return type(name);
  }

  function type(letter) {
    if (state.col >= COLS) return;
    setTile(state.row, state.col, letter.toUpperCase());
    tiles[state.row][state.col].classList.add("filled");
    state.col++;
  }

  function erase() {
    if (state.col <= 0) return;
    state.col--;
    setTile(state.row, state.col, "");
  }

  function currentWord() {
    var word = "";
    for (var c = 0; c < COLS; c++) word += (tiles[state.row][c].textContent || "").toLowerCase();
    return word;
  }

  function submit() {
    var word = currentWord();
    if (word.length < COLS) return shake("Not enough letters.");
    if (!/^[a-z]{5}$/.test(word)) return shake("Letters only.");
    state.busy = true;
    say("");
    call("guess", { word: word }).then(function (d) {
      if (!d.ok) { state.busy = false; return shake(d.error || "That guess did not work."); }
      applyGuess(d, word);
    }, function () { state.busy = false; shake("The server did not answer."); });
  }

  function shake(text) {
    say(text);
    var row = boardEl.children[state.row];
    if (row) { row.classList.remove("shake"); void row.offsetWidth; row.classList.add("shake"); }
  }

  function applyGuess(d, letters) {
    var r = d.n - 1;
    state.guesses.push({ n: d.n, word: letters, colors: d.colors });
    for (var c = 0; c < COLS; c++) setTile(r, c, letters.charAt(c).toUpperCase());
    (function flip(i) {
      if (i >= COLS) {
        state.busy = false;
        state.row = Math.min(d.n, ROWS - 1);
        state.col = 0;
        colorKeysFor(letters, d.colors);
        if (d.status !== "playing") finish(d);
        return;
      }
      var tile = tiles[r][i];
      tile.classList.add("reveal");
      setTimeout(function () {
        setTile(r, i, letters.charAt(i).toUpperCase(), d.colors[i]);
        tile.classList.remove("reveal");
        flip(i + 1);
      }, i * 220);
    })(0);
  }

  function finish(d) {
    state.over = true;
    state.word = d.word;
    state.status = d.status;
    var n = d.n || state.guesses.length;          // a reloaded finished game has no d.n
    say(d.status === "won" ? "Solved in " + n + "!" : "No luck today.", d.status === "won");
    showReveal(d);
  }

  /* ---------- reveal + day results ---------- */
  function showReveal(d) {
    revealEl.hidden = false;
    revealEl.textContent = "";
    var who = d.source === "fallback"
      ? "no real words on Filed right now — picked from the dictionary"
      : (d.attribution && d.attribution.length ? "texted in chat by " + d.attribution.join(", ") : "");
    revealEl.appendChild(h("div", { "class": "word", text: (d.word || "").toUpperCase() }));
    revealEl.appendChild(h("div", { "class": "who small", text: who }));
    showBot(d);
    var box = h("div", { "id": "results" });
    revealEl.appendChild(box);
    call("day", null, "id=" + encodeURIComponent(d.day || state.day)).then(function (log) {
      if (!log.ok) return;
      box.appendChild(h("h2", { text: "How everyone did" }));
      var table = h("table");
      table.appendChild(h("tr", null, [h("th", { text: "Player" }), h("th", { "class": "r", text: "Guesses" }), h("th", { text: "" })]));
      log.results.forEach(function (row) {
        table.appendChild(h("tr", null, [
          h("td", { text: row.name }),
          h("td", { "class": "r", text: row.solved ? String(row.guesses) : "—" }),
          h("td", { text: row.solved ? "solved" : "lost" })
        ]));
      });
      box.appendChild(table);
    });
  }

  /* ---------- bot comparison ---------- */
  function exactMatches(answer, word) {
    var n = 0;
    for (var i = 0; i < Math.min(answer.length, word.length); i++) {
      if (answer.charAt(i) === word.charAt(i)) n++;
    }
    return n;
  }

  function showBot(d) {
    var bot = d.bot || {};
    var box = h("div", { "id": "botbox" });
    revealEl.appendChild(box);
    box.appendChild(h("h2", { text: "The Filedle bot" }));
    if (!bot.guesses || !bot.guesses.length) {
      box.appendChild(h("p", { "class": "small", text: "The bot did not play today." }));
      return;
    }
    box.appendChild(h("div", { "class": "small", text: bot.solved
      ? "solved it in " + bot.n + ": " + bot.guesses.join(" → ")
      : "played six and missed: " + bot.guesses.join(" → ") }));
    var answer = (d.word || "").toLowerCase();
    var table = h("table");
    table.appendChild(h("tr", null, [h("th", { text: "Round" }), h("th", { "class": "c", text: "You" }), h("th", { "class": "c", text: "Bot" })]));
    for (var r = 0; r < ROWS; r++) {
      var you = state.guesses[r] ? exactMatches(answer, state.guesses[r].word) : null;
      table.appendChild(h("tr", null, [
        h("td", { text: String(r + 1) }),
        h("td", { "class": "c", text: you == null ? "—" : String(you) }),
        h("td", { "class": "c", text: bot.guesses[r] ? String(exactMatches(answer, bot.guesses[r])) : "—" })
      ]));
    }
    box.appendChild(table);
  }

  /* ---------- tabs ---------- */
  function setTab(name) {
    ["play", "archive", "stats"].forEach(function (t) {
      var btn = document.querySelector('#tabs button[data-tab="' + t + '"]');
      if (btn) btn.className = t === name ? "on" : "";
      var sec = $("tab-" + t);
      if (sec) sec.hidden = t !== name;
    });
    var playing = name === "play";
    boardEl.hidden = !playing;
    keysEl.hidden = !playing;
    revealEl.hidden = !playing || !state.over;
    if (name === "archive") loadArchive();
    if (name === "stats") loadStats();
  }

  Array.prototype.forEach.call(document.querySelectorAll("#tabs button"), function (btn) {
    btn.addEventListener("click", function () { setTab(btn.getAttribute("data-tab")); });
  });

  function loadArchive() {
    if (loaded.archive) return;
    loaded.archive = true;
    var sec = $("tab-archive");
    sec.textContent = "";
    sec.appendChild(h("h2", { text: "Every day's word" }));
    call("archive").then(function (d) {
      if (!d.ok) { sec.appendChild(h("p", { "class": "small", text: d.error || "Nothing yet." })); return; }
      if (!d.days.length) { sec.appendChild(h("p", { "class": "small", text: "No words yet — play tomorrow!" })); return; }
      var table = h("table");
      table.appendChild(h("tr", null, [h("th", { text: "Day" }), h("th", { text: "Word" }), h("th", { text: "Texted by" }), h("th", { "class": "r", text: "Players" }), h("th", { "class": "r", text: "Wins" })]));
      d.days.forEach(function (day) {
        var detail = h("tr", { "class": "daydetail", hidden: true });
        var main = h("tr", { "class": "dayrow" });
        main.appendChild(h("td", { text: day.day }));
        main.appendChild(h("td", { text: day.word.toUpperCase() + (day.solved ? " ✓" : "") }));
        main.appendChild(h("td", { "class": "small", text: day.attribution.length ? day.attribution.join(", ") : "—" }));
        main.appendChild(h("td", { "class": "r", text: String(day.players) }));
        main.appendChild(h("td", { "class": "r", text: String(day.wins) }));
        main.addEventListener("click", function () {
          if (!detail.hidden) { detail.hidden = true; return; }
          if (!detail.childNodes.length) {
            call("day", null, "id=" + encodeURIComponent(day.day)).then(function (log) {
              if (!log.ok) return;
              var rowTable = h("table");
              log.results.forEach(function (row) {
                rowTable.appendChild(h("tr", null, [
                  h("td", { text: row.name }),
                  h("td", { "class": "r", text: row.solved ? String(row.guesses) : "—" }),
                  h("td", { text: row.solved ? "solved" : "lost" })
                ]));
              });
              detail.appendChild(h("td", { colspan: "5" }, [rowTable]));
            });
          }
          detail.hidden = false;
        });
        table.appendChild(main);
        table.appendChild(detail);
      });
      sec.appendChild(table);
    });
  }

  function loadStats() {
    if (loaded.stats) return;
    loaded.stats = true;
    var sec = $("tab-stats");
    sec.textContent = "";
    sec.appendChild(h("h2", { text: "Your stats" }));
    call("stats").then(function (d) {
      if (!d.ok) { sec.appendChild(h("p", { "class": "small", text: d.error || "No stats yet." })); return; }
      renderStats(d, sec);
    });
  }

  function renderStats(d, sec) {
    var grid = h("div", { "class": "statgrid" });
    [["Played", d.played], ["Win %", d.win_pct], ["Streak", d.streak], ["Max streak", d.max_streak]].forEach(function (pair) {
      grid.appendChild(h("div", { "class": "stat" }, [h("b", { text: String(pair[1]) }), h("span", { text: pair[0] })]));
    });
    sec.appendChild(grid);
    sec.appendChild(h("h2", { text: "Guess distribution" }));
    var max = 1;
    Object.keys(d.distribution).forEach(function (k) { max = Math.max(max, d.distribution[k]); });
    for (var n = 1; n <= 6; n++) bar(sec, String(n), d.distribution[String(n)] || 0, max, false);
    bar(sec, "X", d.played - d.wins, max, true);
  }

  function bar(sec, label, value, max, failed) {
    var row = h("div", { "class": "distrow" + (failed ? " failed" : "") });
    row.appendChild(h("span", { text: label, "class": "small" }));
    row.appendChild(h("div", { "class": "bar", style: "width:" + Math.round(120 * value / max) + "px" }));
    row.appendChild(h("span", { text: String(value), "class": "small" }));
    sec.appendChild(row);
  }

  /* ---------- desktop layout: when the embed is wide enough, stats move beside the board ---------- */
  var sideReady = false;

  function applyLayout() {
    var wide = window.innerWidth >= 900 && window.innerHeight >= 640;
    document.body.classList.toggle("wide", wide);
    $("side").hidden = !wide;
    if (wide) loadSide();
  }

  function loadSide() {
    if (sideReady || !state.day) return;
    sideReady = true;
    var side = $("side");
    var statsBox = h("div", { "class": "sidebox" });
    statsBox.appendChild(h("h2", { text: "Your stats" }));
    side.appendChild(statsBox);
    call("stats").then(function (d) { if (d.ok) renderStats(d, statsBox); });
    var todayBox = h("div", { "class": "sidebox" });
    todayBox.appendChild(h("h2", { text: "How everyone did" }));
    side.appendChild(todayBox);
    call("day", null, "id=" + encodeURIComponent(state.day)).then(function (log) {
      if (!log.ok || !log.results.length) {
        todayBox.appendChild(h("p", { "class": "small", text: log.ok ? "Nobody has played yet." : "" }));
        return;
      }
      var table = h("table");
      table.appendChild(h("tr", null, [h("th", { text: "Player" }), h("th", { "class": "r", text: "Guesses" }), h("th", { text: "" })]));
      log.results.forEach(function (row) {
        table.appendChild(h("tr", null, [
          h("td", { text: row.name }),
          h("td", { "class": "r", text: row.solved ? String(row.guesses) : "—" }),
          h("td", { text: row.solved ? "solved" : "lost" })
        ]));
      });
      todayBox.appendChild(table);
    });
    var archBox = h("div", { "class": "sidebox" });
    archBox.appendChild(h("h2", { text: "Recent words" }));
    side.appendChild(archBox);
    call("archive").then(function (d) {
      if (!d.ok || !d.days.length) { archBox.appendChild(h("p", { "class": "small", text: "No words yet." })); return; }
      var table = h("table");
      table.appendChild(h("tr", null, [h("th", { text: "Day" }), h("th", { text: "Word" }), h("th", { "class": "r", text: "Wins" })]));
      d.days.slice(0, 7).forEach(function (day) {
        table.appendChild(h("tr", null, [
          h("td", { "class": "small", text: day.day }),
          h("td", { text: day.word.toUpperCase() + (day.solved ? " ✓" : "") }),
          h("td", { "class": "r small", text: String(day.wins) })
        ]));
      });
      archBox.appendChild(table);
    });
  }

  window.addEventListener("resize", applyLayout);

  /* ---------- keyboard events ---------- */
  document.addEventListener("keydown", function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Enter") { e.preventDefault(); press("enter"); }
    else if (e.key === "Backspace") { e.preventDefault(); press("back"); }
    else if (/^[a-zA-Z]$/.test(e.key)) press(e.key.toLowerCase());
  });

  /* ---------- boot ---------- */
  function byline() {
    bylineEl.textContent = state.source === "fallback"
      ? "no real words on Filed right now — Filedle picked today's word from the dictionary"
      : (state.attribution.length ? "today's word was texted by " + state.attribution.join(", ") : "");
  }

  function start() {
    buildBoard();
    buildKeyboard();
    call("today").then(function (d) {
      if (!d.ok) { say(d.error || "Filedle could not load."); return; }
      state.day = d.day;
      state.status = d.status;
      state.attribution = d.attribution || [];
      state.source = d.source || "chat";
      state.guesses = d.guesses || [];
      if (d.word) state.word = d.word;
      byline();
      applyLayout();
      if (d.status === "rest") {
        say("No word today — nobody texted a new one.");
        boardEl.hidden = true;
        keysEl.hidden = true;
        return;
      }
      renderGuesses();
      if (d.status === "won" || d.status === "lost") {
        state.over = true;
        state.row = state.guesses.length;
        finish(d);
      } else if (!lsGet("filedle.intro")) {
        $("intro").hidden = false;
      }
    }, function () { say("The server did not answer."); });
    $("intro-ok").addEventListener("click", function () {
      lsSet("filedle.intro", "1");
      $("intro").hidden = true;
    });
  }

  applyLayout();
  start();
})();