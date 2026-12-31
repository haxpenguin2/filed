/* Chess coach for Filed: runs the engine in a Web Worker, turns its scores into "how good was that move" feedback.
   Needs engine.js.  Everything here runs in the browser; nothing is sent anywhere.

   Scores are centipawns from the side to move's point of view (what the engine returns).  Mate is +/-30000 minus the
   distance, so anything beyond +/-29000 is shown as a mate.  Win chance uses the same logistic curve lichess uses. */
(function (root) {
  "use strict";
  var E = root.ChessEngine;
  var MATE = 30000;

  var GLUE = [
    "self.onmessage = function (e) {",
    "  var d = e.data;",
    "  try {",
    "    var r = ChessEngine.replay(d.moves), pos = r.pos;",
    "    if (!pos.legalMoves().length) { self.postMessage({ id: d.id, move: null, score: pos.inCheck() ? -30000 : 0, depth: 0, nodes: 0 }); return; }",
    "    var res = ChessEngine.search(pos, r.hashes, d.opts);",
    "    self.postMessage({ id: d.id, move: ChessEngine.uci(res.move), score: res.score, depth: res.depth, nodes: res.nodes });",
    "  } catch (err) { self.postMessage({ id: d.id, error: String(err && err.message || err) }); }",
    "};"
  ].join("\n");

  var sourcePromise = null;
  function engineSource() {
    // The worker is built from a Blob (the sandboxed game page has no origin of its own to load a script from).
    if (!sourcePromise) sourcePromise = fetch("engine.js", { cache: "force-cache" }).then(function (r) { if (!r.ok) throw new Error("engine"); return r.text(); });
    return sourcePromise;
  }

  /* One background engine.  run() resolves {move, score, depth, nodes}; stop() abandons everything in flight. */
  function Runner() { this.worker = null; this.starting = null; this.jobs = {}; this.next = 1; this.stopped = false; this.broken = false; }
  Runner.prototype.ensure = function () {
    var self = this;
    if (this.worker || this.broken) return Promise.resolve(this.worker);
    if (!this.starting) {
      this.starting = engineSource().then(function (src) {
        if (self.stopped) return null;
        var url = URL.createObjectURL(new Blob([src, "\n", GLUE], { type: "text/javascript" }));
        var w = new Worker(url);
        w.onmessage = function (e) {
          var job = self.jobs[e.data.id]; if (!job) return;
          delete self.jobs[e.data.id];
          if (e.data.error) job.reject(new Error(e.data.error)); else job.resolve(e.data);
        };
        w.onerror = function () { self.fail(); };
        self.worker = w;
        return w;
      }).catch(function () { self.broken = true; return null; });
    }
    return this.starting;
  };
  Runner.prototype.fail = function () {
    this.broken = true;
    if (this.worker) { try { this.worker.terminate(); } catch (e) {} this.worker = null; }
    var jobs = this.jobs; this.jobs = {};
    for (var id in jobs) jobs[id].redo();
  };
  Runner.prototype.run = function (moves, opts) {
    var self = this;
    if (this.stopped) return Promise.reject(new Error("stopped"));
    return this.ensure().then(function (worker) {
      if (self.stopped) throw new Error("stopped");
      return new Promise(function (resolve, reject) {
        function sync() {   // no worker available: search on this thread, shorter so the page stays responsive
          setTimeout(function () {
            try {
              var r = E.replay(moves), pos = r.pos;
              if (!pos.legalMoves().length) { resolve({ move: null, score: pos.inCheck() ? -MATE : 0, depth: 0, nodes: 0 }); return; }
              var small = { depth: Math.min(opts.depth || 4, 4), timeMs: Math.min(opts.timeMs || 400, 400), qs: opts.qs, margin: opts.margin };
              var res = E.search(pos, r.hashes, small);
              resolve({ move: E.uci(res.move), score: res.score, depth: res.depth, nodes: res.nodes });
            } catch (err) { reject(err); }
          }, 15);
        }
        if (!worker) { sync(); return; }
        var id = self.next++;
        self.jobs[id] = { resolve: resolve, reject: reject, redo: sync };
        worker.postMessage({ id: id, moves: moves, opts: opts });
      });
    });
  };
  Runner.prototype.stop = function () {
    this.stopped = true;
    if (this.worker) { try { this.worker.terminate(); } catch (e) {} this.worker = null; }
    var jobs = this.jobs; this.jobs = {};
    for (var id in jobs) jobs[id].reject(new Error("stopped"));
  };

  // ---- numbers people can read ---------------------------------------------------------
  function clip(cp) { return Math.max(-1500, Math.min(1500, cp)); }
  /* Chance (0-100) that the side the score is for ends up winning. */
  function winPct(cp) { return 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * clip(cp))) - 1); }
  function isMate(cp) { return Math.abs(cp) >= MATE - 1000; }
  function mateIn(cp) { return Math.max(1, Math.ceil((MATE - Math.abs(cp)) / 2)); }
  /* "+0.4", "-1.2", "M3" (White mates in 3), "-M2" */
  function fmtEval(cpWhite) {
    if (isMate(cpWhite)) return (cpWhite > 0 ? "+" : "-") + "M" + mateIn(cpWhite);
    var v = Math.round(cpWhite / 10) / 10;
    return (v > 0 ? "+" : v < 0 ? "-" : "") + Math.abs(v).toFixed(1);
  }
  /* A sentence about who is ahead.  ``mine`` is 1 (you play White), -1 (Black); ``spectator`` names the colours instead of "you". */
  function describe(cpWhite, mine, spectator) {
    var cp = cpWhite * mine, a = Math.abs(cp), who;
    if (spectator) who = cpWhite > 0 ? "White" : "Black"; else who = cp > 0 ? "You" : "The opponent";
    if (isMate(cp)) return who + " " + (spectator ? "has" : (cp > 0 ? "have" : "has")) + " a forced mate";
    if (a < 30) return "Equal position";
    var verb = (spectator || cp < 0) ? " is " : (who === "You" ? " are " : " is ");
    if (a < 100) return who + verb + "slightly better";
    if (a < 250) return who + verb + "better";
    if (a < 600) return who + verb + "clearly better";
    return who + verb + "winning";
  }
  var QUALITY = [
    { id: "best", label: "Best move", max: 0.5 },
    { id: "excellent", label: "Excellent", max: 2 },
    { id: "good", label: "Good", max: 5 },
    { id: "inaccuracy", label: "Inaccuracy", max: 12 },
    { id: "mistake", label: "Mistake", max: 25 },
    { id: "blunder", label: "Blunder", max: Infinity }
  ];
  function classify(loss, wasEngineMove) {
    if (wasEngineMove && loss < QUALITY[2].max) return QUALITY[0];   // the engine's own choice, unless the next search disagrees badly
    for (var i = 0; i < QUALITY.length; i++) if (loss < QUALITY[i].max) return QUALITY[i];
    return QUALITY[QUALITY.length - 1];
  }
  function accuracy(loss) { return Math.max(0, Math.min(100, 103.1668 * Math.exp(-0.04354 * loss) - 3.1669)); }

  /* evals[p] = {score, best} for the position after p moves (score for the side to move there).
     Returns one entry per move that has both neighbouring evaluations:
       {loss (win-chance points lost), quality, best, before, after, accuracy}  - before/after are for the mover. */
  function review(evals, moves) {
    var out = [];
    for (var i = 0; i < moves.length; i++) {
      var a = evals[i], b = evals[i + 1];
      if (!a || !b) { out.push(null); continue; }
      var before = a.score, after = -b.score;
      var loss = Math.max(0, winPct(before) - winPct(after));
      out.push({ loss: loss, quality: classify(loss, a.best === moves[i]), best: a.best, before: before, after: after, accuracy: accuracy(loss) });
    }
    return out;
  }
  /* {w: {accuracy, counts, moves}, b: {...}} over the moves that have been judged. */
  function summarize(reviews) {
    var side = { w: { sum: 0, n: 0, counts: {} }, b: { sum: 0, n: 0, counts: {} } };
    reviews.forEach(function (r, i) {
      if (!r) return;
      var s = side[i % 2 === 0 ? "w" : "b"];
      s.sum += r.accuracy; s.n++; s.counts[r.quality.id] = (s.counts[r.quality.id] || 0) + 1;
    });
    return {
      w: { accuracy: side.w.n ? side.w.sum / side.w.n : null, counts: side.w.counts, moves: side.w.n },
      b: { accuracy: side.b.n ? side.b.sum / side.b.n : null, counts: side.b.counts, moves: side.b.n }
    };
  }

  root.ChessCoach = { Runner: Runner, winPct: winPct, fmtEval: fmtEval, describe: describe, isMate: isMate, QUALITY: QUALITY, classify: classify,
                      accuracy: accuracy, review: review, summarize: summarize, MATE: MATE };
  if (typeof module !== "undefined" && module.exports) module.exports = root.ChessCoach;
})(typeof self !== "undefined" ? self : this);
