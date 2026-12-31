// Run by tests/test_chess_engine_js.py:  node tests/chess_engine_check.js < cases.json  ->  JSON report on stdout.
const E = require("../filed/arcade/chess/engine.js");
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const report = { perft: [], games: { checked: 0, mismatches: [] }, search: {} };

for (const c of input.perft) {
  const pos = E.Pos.fromFen(c.fen);
  c.counts.forEach((expected, i) => report.perft.push({ fen: c.fen, depth: i + 1, expected, got: E.perft(pos, i + 1) }));
}

// Each game: list of {uci, san, fen_after, outcome:[result, reason]} computed by the Python engine.
for (const g of input.games) {
  let pos = E.Pos.fromFen(E.START_FEN), keys = [pos.key()];
  g.forEach((step, i) => {
    const m = pos.parseUci(step.uci);
    if (m < 0) { report.games.mismatches.push({ ply: i, what: "illegal in js", uci: step.uci }); return; }
    const san = pos.san(m);
    pos = pos.apply(m); keys.push(pos.key());
    const out = E.outcome(pos, keys);
    if (san !== step.san) report.games.mismatches.push({ ply: i, what: "san", js: san, py: step.san });
    if (pos.fen() !== step.fen) report.games.mismatches.push({ ply: i, what: "fen", js: pos.fen(), py: step.fen });
    if (out[0] !== step.outcome[0] || out[1] !== step.outcome[1]) report.games.mismatches.push({ ply: i, what: "outcome", js: out, py: step.outcome });
    report.games.checked++;
  });
}

function best(fen, opts) {
  const pos = E.Pos.fromFen(fen), t = Date.now();
  const r = E.search(pos, [], opts);
  return { move: r.move >= 0 ? E.uci(r.move) : null, score: r.score, depth: r.depth, ms: Date.now() - t };
}
const hard = { depth: 4, timeMs: 3000, qs: true, margin: 0 };
report.search.mateIn1 = best("6k1/5ppp/8/8/8/8/8/R3K3 w Q - 0 1", hard);                      // Ra8#
report.search.mateIn2 = best("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", hard); // Qxf7#
report.search.winsQueen = best("4k3/8/8/3q4/8/8/3R4/3RK3 w - - 0 1", hard);                    // Rxd5
report.search.avoidsHang = best("rnb1kbnr/pppp1ppp/8/4p3/4P2q/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", { depth: 3, timeMs: 3000, qs: true, margin: 0 }); // must not leave g-pawn/king trouble
report.search.stalemateTrap = best("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1", hard);                    // must not play Qf8?? stalemate... any non-stalemating move
const lone = E.Pos.fromFen("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1");
report.search.stalemateMoves = lone.legalMoves().filter(m => { const a = lone.apply(m); return !a.legalMoves().length && !a.inCheck(); }).map(E.uci);
const timed = best(E.START_FEN, { depth: 9, timeMs: 1000, qs: true, margin: 0 });
report.search.timeBounded = timed;
process.stdout.write(JSON.stringify(report));
