"use strict";
/* Sudoku for the Filed arcade.  Puzzles are generated here and always have exactly one solution. */
(function () {
  var TARGET_CLUES = { easy: 40, medium: 33, hard: 27, expert: 23 };
  var LEVELS = ["easy", "medium", "hard", "expert"];
  var store = window.localStorage || { getItem: function () { return null; }, setItem: function () {} };

  // ---- bit helpers -----------------------------------------------------------------
  function popcount(x) { var n = 0; while (x) { x &= x - 1; n++; } return n; }
  function bitIndexOf(m) { return 31 - Math.clz32(m); }
  function shuffle(arr) {
    for (var i = arr.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var t = arr[i]; arr[i] = arr[j]; arr[j] = t;
    }
    return arr;
  }

  // ---- solver ----------------------------------------------------------------------
  function availMask(grid, i) {
    var r = (i / 9) | 0, c = i % 9, br = ((r / 3) | 0) * 3, bc = ((c / 3) | 0) * 3;
    var used = 0;
    for (var k = 0; k < 9; k++) {
      var v = grid[r * 9 + k]; if (v) used |= 1 << (v - 1);
      v = grid[k * 9 + c]; if (v) used |= 1 << (v - 1);
      v = grid[(br + ((k / 3) | 0)) * 9 + bc + (k % 3)]; if (v) used |= 1 << (v - 1);
    }
    return (~used) & 0x1ff;
  }

  function countSolutions(grid, limit) {
    var total = 0;
    function rec() {
      if (total >= limit) return;
      var best = -1, bestMask = 0, fewest = 10;
      for (var i = 0; i < 81; i++) {
        if (grid[i]) continue;
        var m = availMask(grid, i), c = popcount(m);
        if (c === 0) return;
        if (c < fewest) { fewest = c; best = i; bestMask = m; if (c === 1) break; }
      }
      if (best === -1) { total++; return; }
      var m = bestMask;
      while (m && total < limit) {
        var d = bitIndexOf(m); m &= m - 1;
        grid[best] = d + 1; rec(); grid[best] = 0;
      }
    }
    rec();
    return total;
  }

  // ---- generator -------------------------------------------------------------------
  function fullGrid() {
    var grid = new Array(81).fill(0);
    function rec() {
      var best = -1, bestMask = 0, fewest = 10;
      for (var i = 0; i < 81; i++) {
        if (grid[i]) continue;
        var m = availMask(grid, i), c = popcount(m);
        if (c < fewest) { fewest = c; best = i; bestMask = m; if (c === 1) break; }
      }
      if (best === -1) return true;                 // grid complete
      if (!fewest) return false;                    // a cell has no candidates left: dead end
      var order = shuffle(range(9));                // random digit order, so every grid comes out different
      for (var q = 0; q < 9; q++) {
        var d = order[q] + 1;
        if (!(bestMask & (1 << (d - 1)))) continue;
        grid[best] = d;
        if (rec()) return true;
        grid[best] = 0;
      }
      return false;
    }
    rec();
    return grid;
  }

  function digPuzzle(solution, target) {
    var grid = solution.slice();
    var order = shuffle(range(81));
    var clues = 81;
    for (var k = 0; k < order.length && clues > target; k++) {
      var i = order[k], keep = grid[i];
      grid[i] = 0;
      if (countSolutions(grid, 2) === 1) clues--;
      else grid[i] = keep;
    }
    return { grid: grid, clues: clues };
  }

  function makePuzzle(level) {
    var solution = fullGrid();
    var target = TARGET_CLUES[level] || TARGET_CLUES.medium;
    var best = digPuzzle(solution, target);
    // a random dig order usually cannot reach the clue target; dig again and keep the sparsest grid
    for (var attempt = 1; attempt < 6 && best.clues > target; attempt++) {
      var again = digPuzzle(solution, target);
      if (again.clues < best.clues) best = again;
    }
    return { solution: solution, grid: best.grid };
  }

  function range(n) { var a = []; for (var i = 0; i < n; i++) a.push(i); return a; }

  // ---- state -------------------------------------------------------------------------
  var urlBoard = "";
  try { urlBoard = new URLSearchParams(window.location.search).get("board") || ""; } catch (e) {}
  var level = LEVELS.indexOf(urlBoard) >= 0 ? urlBoard : (store.getItem("sudoku.level") || "easy");
  if (LEVELS.indexOf(level) < 0) level = "easy";
  var pinned = LEVELS.indexOf(urlBoard) >= 0;   // ?board= fixes the difficulty (duel / direct link)

  var puzzle = null;                            // {solution, grid}
  var board = new Array(81).fill(0);            // current values, 0 = empty
  var notes = [];                               // bitmask of pencil marks per cell
  for (var n0 = 0; n0 < 81; n0++) notes.push(0);
  var sel = -1;
  var notesMode = false;
  var history = [];                             // [{i, was, hadNotes}]
  var seconds = 0;
  var timer = null;
  var finished = false;
  var started = false;

  // ---- dom references -----------------------------------------------------------------
  var $board = document.getElementById("board");
  var $time = document.getElementById("time");
  var $levelLabel = document.getElementById("level-label");
  var $levels = document.getElementById("levels");
  var $status = document.getElementById("status");
  var $pad = document.getElementById("pad");
  var $done = document.getElementById("done");
  var $doneTime = document.getElementById("done-time");
  var $doneNote = document.getElementById("done-note");
  var $btnNotes = document.getElementById("btn-notes");
  var $btnHint = document.getElementById("btn-hint");
  var $btnUndo = document.getElementById("btn-undo");
  var cells = [];

  function buildBoard() {
    for (var i = 0; i < 81; i++) {
      var r = (i / 9) | 0, c = i % 9;
      var cell = document.createElement("div");
      cell.className = "cell";
      if (c % 3 === 0) cell.classList.add("br-left");
      if (c % 3 === 2) cell.classList.add("br-right");
      if (r % 3 === 0) cell.classList.add("br-top");
      if (r % 3 === 2) cell.classList.add("br-bottom");
      var val = document.createElement("span");
      val.className = "val";
      cell.appendChild(val);
      var noteBox = document.createElement("div");
      noteBox.className = "notes";
      noteBox.hidden = true;
      for (var d = 1; d <= 9; d++) {
        var s = document.createElement("span");
        s.textContent = "";
        noteBox.appendChild(s);
      }
      cell.appendChild(noteBox);
      $board.appendChild(cell);
      cells.push({ root: cell, val: val, notes: noteBox });
    }
    for (var d2 = 1; d2 <= 9; d2++) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = String(d2);
      b.dataset.digit = String(d2);
      b.addEventListener("click", onPadClick);
      $pad.appendChild(b);
    }
  }

  // ---- rendering ------------------------------------------------------------------------
  function conflicts() {
    var groups = [];
    for (var r = 0; r < 9; r++) groups.push(range(9).map(function (c) { return r * 9 + c; }));
    for (var c2 = 0; c2 < 9; c2++) groups.push(range(9).map(function (r) { return r * 9 + c2; }));
    for (var br = 0; br < 3; br++) for (var bc = 0; bc < 3; bc++) {
      groups.push([br * 27 + bc * 3, br * 27 + bc * 3 + 1, br * 27 + bc * 3 + 2,
                   (br * 3 + 1) * 9 + bc * 3, (br * 3 + 1) * 9 + bc * 3 + 1, (br * 3 + 1) * 9 + bc * 3 + 2,
                   (br * 3 + 2) * 9 + bc * 3, (br * 3 + 2) * 9 + bc * 3 + 1, (br * 3 + 2) * 9 + bc * 3 + 2]);
    }
    var badSet = {};
    groups.forEach(function (g) {
      var seen = {};
      g.forEach(function (i) {
        var v = board[i];
        if (!v) return;
        if (seen[v]) { badSet[i] = true; badSet[seen[v]] = true; }
        else seen[v] = i;
      });
    });
    return badSet;
  }

  function update() {
    var bad = conflicts();
    var rel = {};
    if (sel >= 0) {
      var r = (sel / 9) | 0, c = sel % 9;
      for (var k = 0; k < 9; k++) { rel[r * 9 + k] = true; rel[k * 9 + c] = true; }
      var br = ((r / 3) | 0) * 3, bc = ((c / 3) | 0) * 3;
      for (var rr = 0; rr < 3; rr++) for (var cc = 0; cc < 3; cc++) rel[(br + rr) * 9 + bc + cc] = true;
    }
    var counts = {};
    for (var i = 0; i < 81; i++) if (board[i]) counts[board[i]] = (counts[board[i]] || 0) + 1;
    for (var j = 0; j < 81; j++) {
      var cell = cells[j], v = board[j];
      cell.root.classList.toggle("given", !!puzzle.grid[j]);
      cell.root.classList.toggle("sel", j === sel);
      cell.root.classList.toggle("rel", j !== sel && !!rel[j]);
      cell.root.classList.toggle("bad", !!bad[j]);
      cell.val.textContent = v ? String(v) : "";
      var mask = notes[j];
      cell.notes.hidden = !mask || !!v;
      if (mask && !v) {
        for (var d = 1; d <= 9; d++) cell.notes.children[d - 1].textContent = (mask & (1 << (d - 1))) ? String(d) : "";
      }
    }
    var padBtns = $pad.children;
    for (var p = 0; p < 9; p++) padBtns[p].classList.toggle("done", (counts[p + 1] || 0) >= 9);
    $btnUndo.disabled = history.length === 0;
    $btnNotes.classList.toggle("on", notesMode);
  }

  function fmtTime(s) {
    var m = Math.floor(s / 60), sec = s % 60;
    if (m >= 60) { var h = Math.floor(m / 60); m -= h * 60; return h + ":" + pad2(m) + ":" + pad2(sec); }
    return m + ":" + pad2(sec);
  }
  function pad2(x) { return x < 10 ? "0" + x : String(x); }

  function status(msg) {
    $status.textContent = msg || "";
    $status.hidden = !msg;
  }

  // ---- game flow ------------------------------------------------------------------------
  function newGame(keepSel) {
    stopTimer();
    puzzle = makePuzzle(level);
    board = puzzle.grid.slice();
    for (var i = 0; i < 81; i++) notes[i] = 0;
    history = [];
    sel = -1;
    finished = false;
    started = false;
    seconds = 0;
    $time.textContent = "0:00";
    $done.hidden = true;
    if (!keepSel) store.setItem("sudoku.level", level);
    renderLevels();
    $levelLabel.textContent = level.charAt(0).toUpperCase() + level.slice(1);
    status("");
    update();
  }

  function renderLevels() {
    $levels.textContent = "";
    if (pinned) return;                      // ?board= pins the difficulty; picker hidden
    LEVELS.forEach(function (lv) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = lv.charAt(0).toUpperCase() + lv.slice(1);
      if (lv === level) b.classList.add("on");
      b.addEventListener("click", function () {
        if (lv === level) return;
        level = lv;
        newGame();
      });
      $levels.appendChild(b);
    });
  }

  function startTimer() {
    if (started || finished) return;
    started = true;
    var t0 = Date.now();
    timer = setInterval(function () {
      seconds = Math.floor((Date.now() - t0) / 1000);
      $time.textContent = fmtTime(seconds);
    }, 1000);
  }
  function stopTimer() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  function placeDigit(d) {
    if (sel < 0 || finished) return;
    if (puzzle.grid[sel]) { status("That cell is part of the puzzle."); return; }
    startTimer();
    if (notesMode) {
      history.push({ i: sel, was: board[sel], hadNotes: notes[sel] });
      if (board[sel]) board[sel] = 0;
      notes[sel] ^= 1 << (d - 1);
    } else {
      history.push({ i: sel, was: board[sel], hadNotes: notes[sel] });
      board[sel] = d;
      notes[sel] = 0;
    }
    afterChange();
  }

  function eraseCell() {
    if (sel < 0 || finished) return;
    if (puzzle.grid[sel]) { status("That cell is part of the puzzle."); return; }
    if (!board[sel] && !notes[sel]) return;
    history.push({ i: sel, was: board[sel], hadNotes: notes[sel] });
    board[sel] = 0;
    notes[sel] = 0;
    afterChange();
  }

  function hint() {
    if (finished) return;
    var target = -1;
    if (sel >= 0 && !puzzle.grid[sel] && !board[sel]) target = sel;
    else {
      var empties = [];
      for (var i = 0; i < 81; i++) if (!puzzle.grid[i] && !board[i]) empties.push(i);
      if (!empties.length) return;
      target = empties[Math.floor(Math.random() * empties.length)];
    }
    startTimer();
    history.push({ i: target, was: board[target], hadNotes: notes[target] });
    board[target] = puzzle.solution[target];
    notes[target] = 0;
    status("Hint: " + puzzle.solution[target] + " placed.");
    afterChange();
  }

  function undo() {
    if (finished || !history.length) return;
    var h = history.pop();
    board[h.i] = h.was;
    notes[h.i] = h.hadNotes;
    status("");
    update();
  }

  function afterChange() {
    var done = true;
    for (var i = 0; i < 81; i++) if (!board[i]) { done = false; break; }
    update();
    if (done && !Object.keys(conflicts()).length) onSolved();
  }

  // ---- solving and scoring ----------------------------------------------------------------
  function onSolved() {
    finished = true;
    stopTimer();
    seconds = Math.max(1, seconds);
    $time.textContent = fmtTime(seconds);
    var bestKey = "sudoku.best." + level;
    var best = parseInt(store.getItem(bestKey) || "0", 10) || 0;
    var note;
    if (!best || seconds < best) {
      store.setItem(bestKey, String(seconds));
      note = "New best for " + level + "!";
    } else {
      note = "Best " + level + " time: " + fmtTime(best) + ".";
    }
    $doneTime.textContent = "Solved in " + fmtTime(seconds);
    $doneNote.textContent = note;
    $done.hidden = false;
    reportScore();
  }

  function reportScore() {
    var api = window.FiledArcade;
    if (!api || typeof api.score !== "function") return;
    api.score(seconds, true, level);
  }

  // ---- input ---------------------------------------------------------------------------------
  function onPadClick(ev) {
    var d = parseInt(ev.currentTarget.dataset.digit, 10);
    if (sel < 0) { status("Click a cell first."); return; }
    placeDigit(d);
  }

  function moveSel(dr, dc) {
    if (sel < 0) { sel = 40; update(); return; }
    var r = (sel / 9) | 0, c = sel % 9;
    r = (r + dr + 9) % 9;
    c = (c + dc + 9) % 9;
    sel = r * 9 + c;
    update();
  }

  function onKey(ev) {
    if (!$done.hidden) {
      if (ev.key === "Enter" || ev.key === "Escape") { ev.preventDefault(); newGame(); }
      return;
    }
    var k = ev.key;
    if (k >= "1" && k <= "9") { ev.preventDefault(); placeDigit(parseInt(k, 10)); return; }
    switch (k) {
      case "ArrowUp": case "w": ev.preventDefault(); moveSel(-1, 0); break;
      case "ArrowDown": case "s": ev.preventDefault(); moveSel(1, 0); break;
      case "ArrowLeft": case "a": ev.preventDefault(); moveSel(0, -1); break;
      case "ArrowRight": case "d": ev.preventDefault(); moveSel(0, 1); break;
      case "n": case "N": notesMode = !notesMode; status(notesMode ? "Notes mode: digits are pencil marks." : ""); update(); break;
      case "h": case "H": hint(); break;
      case "u": case "U": undo(); break;
      case "Backspace": case "Delete": ev.preventDefault(); eraseCell(); break;
      case "Escape": sel = -1; update(); break;
    }
  }

  // ---- wiring -------------------------------------------------------------------------------
  function wire() {
    cells.forEach(function (cell, i) {
      cell.root.addEventListener("click", function () { sel = i; update(); });
    });
    $btnNotes.addEventListener("click", function () {
      notesMode = !notesMode;
      status(notesMode ? "Notes mode: digits are pencil marks." : "");
      update();
    });
    $btnHint.addEventListener("click", hint);
    $btnUndo.addEventListener("click", undo);
    document.getElementById("btn-erase").addEventListener("click", eraseCell);
    document.getElementById("btn-new").addEventListener("click", function () { newGame(); });
    document.getElementById("done-new").addEventListener("click", function () { newGame(); });
    document.addEventListener("keydown", onKey);
  }

  buildBoard();
  wire();
  newGame();
})();