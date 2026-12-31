/* Chess rules + search for Filed's "play the computer" mode.  Runs in the browser (and inside a Web Worker for the
   search), never on the server.  The rules mirror filed/chesslib.py and are checked against it in the tests.

   Squares are 0..63 with a1 = 0.  Pieces: +1..+6 white P N B R Q K, -1..-6 black.  A move is an int:
   from | to << 6 | promotionPiece << 12 (promotionPiece 2..5 or 0). */
(function (root) {
  "use strict";
  var P = 1, N = 2, B = 3, R = 4, Q = 5, K = 6;
  var FILES = "abcdefgh", PIECE_CHARS = " PNBRQK", START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
  var KNIGHT = [[1, 2], [2, 1], [2, -1], [1, -2], [-1, -2], [-2, -1], [-2, 1], [-1, 2]];
  var KING = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]];
  var DIAG = [[1, 1], [1, -1], [-1, 1], [-1, -1]], ORTHO = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  var MATE = 30000, INF = 32000;

  // ---- precomputed tables --------------------------------------------------------------
  var KNIGHT_TO = [], KING_TO = [], RAYS_DIAG = [], RAYS_ORTHO = [];
  (function () {
    function jumps(steps, f, r) {
      var out = [];
      steps.forEach(function (d) { var nf = f + d[0], nr = r + d[1]; if (nf >= 0 && nf < 8 && nr >= 0 && nr < 8) out.push(nr * 8 + nf); });
      return out;
    }
    function rays(dirs, f, r) {
      return dirs.map(function (d) {
        var line = [], nf = f + d[0], nr = r + d[1];
        while (nf >= 0 && nf < 8 && nr >= 0 && nr < 8) { line.push(nr * 8 + nf); nf += d[0]; nr += d[1]; }
        return line;
      });
    }
    for (var sq = 0; sq < 64; sq++) {
      var f = sq & 7, r = sq >> 3;
      KNIGHT_TO.push(jumps(KNIGHT, f, r)); KING_TO.push(jumps(KING, f, r));
      RAYS_DIAG.push(rays(DIAG, f, r)); RAYS_ORTHO.push(rays(ORTHO, f, r));
    }
  })();
  var ZOBRIST = new Int32Array(64 * 13 + 40);
  (function () { var s = 123456789; for (var i = 0; i < ZOBRIST.length; i++) { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; ZOBRIST[i] = s | 0; } })();

  function squareName(sq) { return FILES[sq & 7] + ((sq >> 3) + 1); }
  function parseSquare(t) {
    if (t.length !== 2 || FILES.indexOf(t[0]) < 0 || "12345678".indexOf(t[1]) < 0) throw new Error("bad square");
    return (t.charCodeAt(1) - 49) * 8 + FILES.indexOf(t[0]);
  }
  function moveFrom(m) { return m & 63; }
  function moveTo(m) { return (m >> 6) & 63; }
  function movePromo(m) { return (m >> 12) & 7; }
  function uciOf(m) { var p = movePromo(m); return squareName(moveFrom(m)) + squareName(moveTo(m)) + (p ? "xnbrq"[p - 1] : ""); }

  // ---- position --------------------------------------------------------------------------
  function Pos(board, turn, castle, ep, half, full) {
    this.board = board; this.turn = turn; this.castle = castle; this.ep = ep; this.half = half; this.full = full;
    this.wk = -1; this.bk = -1;
    for (var i = 0; i < 64; i++) { if (board[i] === K) this.wk = i; else if (board[i] === -K) this.bk = i; }
  }
  Pos.fromFen = function (fen) {
    var parts = fen.trim().split(/\s+/);
    if (parts.length < 4) throw new Error("bad FEN");
    var board = new Int8Array(64), rows = parts[0].split("/");
    if (rows.length !== 8) throw new Error("bad FEN");
    for (var i = 0; i < 8; i++) {
      var rank = 7 - i, file = 0;
      for (var j = 0; j < rows[i].length; j++) {
        var c = rows[i][j];
        if (c >= "1" && c <= "8") file += +c;
        else {
          var kind = PIECE_CHARS.indexOf(c.toUpperCase());
          if (kind < 1 || file > 7) throw new Error("bad FEN");
          board[rank * 8 + file++] = c === c.toUpperCase() ? kind : -kind;
        }
      }
      if (file !== 8) throw new Error("bad FEN");
    }
    var castle = (parts[2].indexOf("K") >= 0 ? 1 : 0) | (parts[2].indexOf("Q") >= 0 ? 2 : 0) | (parts[2].indexOf("k") >= 0 ? 4 : 0) | (parts[2].indexOf("q") >= 0 ? 8 : 0);
    return new Pos(board, parts[1] === "w" ? 1 : -1, castle, parts[3] === "-" ? -1 : parseSquare(parts[3]), +(parts[4] || 0), +(parts[5] || 1));
  };
  Pos.prototype.fen = function () {
    var rows = [];
    for (var rank = 7; rank >= 0; rank--) {
      var row = "", empty = 0;
      for (var file = 0; file < 8; file++) {
        var p = this.board[rank * 8 + file];
        if (!p) { empty++; continue; }
        if (empty) { row += empty; empty = 0; }
        var ch = PIECE_CHARS[Math.abs(p)]; row += p > 0 ? ch : ch.toLowerCase();
      }
      rows.push(row + (empty || ""));
    }
    var c = (this.castle & 1 ? "K" : "") + (this.castle & 2 ? "Q" : "") + (this.castle & 4 ? "k" : "") + (this.castle & 8 ? "q" : "");
    return rows.join("/") + " " + (this.turn === 1 ? "w" : "b") + " " + (c || "-") + " " + (this.ep >= 0 ? squareName(this.ep) : "-") + " " + this.half + " " + this.full;
  };
  Pos.prototype.usableEp = function () {
    if (this.ep < 0) return -1;
    var file = this.ep & 7, rank = this.ep >> 3, behind = this.turn === 1 ? rank - 1 : rank + 1;
    for (var d = -1; d <= 1; d += 2) { var f = file + d; if (f >= 0 && f < 8 && this.board[behind * 8 + f] === this.turn * P) return this.ep; }
    return -1;
  };
  /* Identity of a position for threefold repetition (same rule as chesslib.Position.key). */
  Pos.prototype.key = function () { return this.fen().split(" ").slice(0, 3).join(" ") + " " + (this.usableEp() >= 0 ? squareName(this.ep) : "-"); };
  Pos.prototype.hash = function () {
    var h = this.turn === 1 ? 0x5bd1e995 : 0, b = this.board;
    for (var i = 0; i < 64; i++) { var p = b[i]; if (p) h ^= ZOBRIST[i * 13 + p + 6]; }
    return (h ^ ZOBRIST[64 * 13 + this.castle] ^ (this.ep >= 0 ? ZOBRIST[64 * 13 + 16 + (this.ep & 7)] : 0)) | 0;
  };

  Pos.prototype.attacked = function (sq, by) {   // by: 1 white, -1 black
    var b = this.board, f = sq & 7, r = sq >> 3, i, j, line, p;
    var pr = by === 1 ? r - 1 : r + 1;
    if (pr >= 0 && pr < 8) { if (f > 0 && b[pr * 8 + f - 1] === by * P) return true; if (f < 7 && b[pr * 8 + f + 1] === by * P) return true; }
    var kn = KNIGHT_TO[sq]; for (i = 0; i < kn.length; i++) if (b[kn[i]] === by * N) return true;
    var kg = KING_TO[sq]; for (i = 0; i < kg.length; i++) if (b[kg[i]] === by * K) return true;
    var d = RAYS_DIAG[sq];
    for (i = 0; i < d.length; i++) { line = d[i]; for (j = 0; j < line.length; j++) { p = b[line[j]]; if (p) { if (p === by * B || p === by * Q) return true; break; } } }
    var o = RAYS_ORTHO[sq];
    for (i = 0; i < o.length; i++) { line = o[i]; for (j = 0; j < line.length; j++) { p = b[line[j]]; if (p) { if (p === by * R || p === by * Q) return true; break; } } }
    return false;
  };
  Pos.prototype.inCheck = function (color) {
    color = color || this.turn;
    return this.attacked(color === 1 ? this.wk : this.bk, -color);
  };

  /* Pseudo-legal moves (the king may be left in check).  capturesOnly: captures, en passant and promotions. */
  Pos.prototype.pseudo = function (capturesOnly) {
    var b = this.board, turn = this.turn, moves = [], sq, p, kind, f, r, i, j, line, to, t, list;
    for (sq = 0; sq < 64; sq++) {
      p = b[sq];
      if (!p || (p > 0) !== (turn === 1)) continue;
      kind = p > 0 ? p : -p; f = sq & 7; r = sq >> 3;
      if (kind === P) {
        var step = turn === 1 ? 1 : -1, nr = r + step, last = turn === 1 ? 7 : 0, startRank = turn === 1 ? 1 : 6;
        if (nr < 0 || nr > 7) continue;
        to = nr * 8 + f;
        if (!b[to]) {
          if (nr === last) { moves.push(sq | (to << 6) | (Q << 12)); if (!capturesOnly) for (j = N; j < Q; j++) moves.push(sq | (to << 6) | (j << 12)); }
          else if (!capturesOnly) {
            moves.push(sq | (to << 6));
            if (r === startRank && !b[(r + 2 * step) * 8 + f]) moves.push(sq | (((r + 2 * step) * 8 + f) << 6));
          }
        }
        for (i = -1; i <= 1; i += 2) {
          if (f + i < 0 || f + i > 7) continue;
          to = nr * 8 + f + i; t = b[to];
          if ((t && (t > 0) !== (turn === 1)) || to === this.ep) {
            if (nr === last) { for (j = N; j <= Q; j++) { if (capturesOnly && j !== Q) continue; moves.push(sq | (to << 6) | (j << 12)); } }
            else moves.push(sq | (to << 6));
          }
        }
      } else if (kind === N || kind === K) {
        list = kind === N ? KNIGHT_TO[sq] : KING_TO[sq];
        for (i = 0; i < list.length; i++) { t = b[list[i]]; if (!t ? !capturesOnly : (t > 0) !== (turn === 1)) moves.push(sq | (list[i] << 6)); }
      } else {
        for (var pass = 0; pass < 2; pass++) {
          if (pass === 0 && kind === R) continue;
          if (pass === 1 && kind === B) continue;
          var rays = pass === 0 ? RAYS_DIAG[sq] : RAYS_ORTHO[sq];
          for (i = 0; i < rays.length; i++) {
            line = rays[i];
            for (j = 0; j < line.length; j++) {
              t = b[line[j]];
              if (!t) { if (!capturesOnly) moves.push(sq | (line[j] << 6)); }
              else { if ((t > 0) !== (turn === 1)) moves.push(sq | (line[j] << 6)); break; }
            }
          }
        }
      }
    }
    if (!capturesOnly) this.castlingMoves(moves);
    return moves;
  };
  Pos.prototype.castlingMoves = function (moves) {
    var b = this.board, w = this.turn === 1, home = w ? 0 : 56, enemy = -this.turn, king = w ? K : -K, rook = w ? R : -R;
    if (b[home + 4] !== king || !(this.castle & (w ? 3 : 12)) || this.attacked(home + 4, enemy)) return;
    if ((this.castle & (w ? 1 : 4)) && b[home + 7] === rook && !b[home + 5] && !b[home + 6] && !this.attacked(home + 5, enemy) && !this.attacked(home + 6, enemy))
      moves.push((home + 4) | ((home + 6) << 6));
    if ((this.castle & (w ? 2 : 8)) && b[home] === rook && !b[home + 1] && !b[home + 2] && !b[home + 3] && !this.attacked(home + 3, enemy) && !this.attacked(home + 2, enemy))
      moves.push((home + 4) | ((home + 2) << 6));
  };
  Pos.prototype.apply = function (m) {
    var from = m & 63, to = (m >> 6) & 63, promo = (m >> 12) & 7, board = this.board.slice(), piece = board[from], white = piece > 0;
    var kind = white ? piece : -piece, castle = this.castle, ep = -1, captured = board[to];
    board[from] = 0;
    if (kind === P && to === this.ep && !captured && (from & 7) !== (to & 7)) { board[white ? to - 8 : to + 8] = 0; captured = 1; }
    if (kind === P && (to - from === 16 || from - to === 16)) ep = (from + to) >> 1;
    if (kind === K && (to - from === 2 || from - to === 2)) {
      if (to > from) { board[from + 1] = board[from + 3]; board[from + 3] = 0; } else { board[from - 1] = board[from - 4]; board[from - 4] = 0; }
    }
    board[to] = promo ? (white ? promo : -promo) : piece;
    if (kind === K) castle &= white ? ~3 : ~12;
    if (from === 0 || to === 0) castle &= ~2;
    if (from === 7 || to === 7) castle &= ~1;
    if (from === 56 || to === 56) castle &= ~8;
    if (from === 63 || to === 63) castle &= ~4;
    return new Pos(board, -this.turn, castle, ep, (kind === P || captured) ? 0 : this.half + 1, this.full + (white ? 0 : 1));
  };
  Pos.prototype.legalMoves = function () {
    var pseudo = this.pseudo(false), out = [], me = this.turn;
    for (var i = 0; i < pseudo.length; i++) {
      var after = this.apply(pseudo[i]);
      if (!after.attacked(me === 1 ? after.wk : after.bk, -me)) out.push(pseudo[i]);
    }
    return out;
  };
  Pos.prototype.parseUci = function (text, legal) {
    text = String(text || "").toLowerCase();
    legal = legal || this.legalMoves();
    for (var i = 0; i < legal.length; i++) if (uciOf(legal[i]) === text) return legal[i];
    return -1;
  };
  Pos.prototype.san = function (m, legal) {
    var from = moveFrom(m), to = moveTo(m), promo = movePromo(m), piece = this.board[from], kind = Math.abs(piece), text;
    legal = legal || this.legalMoves();
    if (kind === K && Math.abs(to - from) === 2) text = to > from ? "O-O" : "O-O-O";
    else {
      var capture = !!this.board[to] || (kind === P && (from & 7) !== (to & 7));
      if (kind === P) text = (capture ? FILES[from & 7] + "x" : "") + squareName(to);
      else {
        text = PIECE_CHARS[kind];
        var others = legal.filter(function (o) { return moveTo(o) === to && moveFrom(o) !== from && this.board[moveFrom(o)] === piece; }, this);
        if (others.length) {
          var sameFile = others.some(function (o) { return (moveFrom(o) & 7) === (from & 7); }), sameRank = others.some(function (o) { return (moveFrom(o) >> 3) === (from >> 3); });
          if (!sameFile) text += FILES[from & 7]; else if (!sameRank) text += (from >> 3) + 1; else text += squareName(from);
        }
        text += (capture ? "x" : "") + squareName(to);
      }
      if (promo) text += "=" + PIECE_CHARS[promo];
    }
    var after = this.apply(m);
    if (after.inCheck()) text += after.legalMoves().length ? "+" : "#";
    return text;
  };
  Pos.prototype.insufficientMaterial = function () {
    var minors = [];
    for (var sq = 0; sq < 64; sq++) {
      var k = Math.abs(this.board[sq]);
      if (k === P || k === R || k === Q) return false;
      if (k === N || k === B) minors.push([k, ((sq & 7) + (sq >> 3)) % 2]);
    }
    if (minors.length <= 1) return true;
    return minors.every(function (m) { return m[0] === B; }) && minors.every(function (m) { return m[1] === minors[0][1]; });
  };
  /* ["1-0"|"0-1"|"1/2-1/2"|"", reason] after the last move; ``keys`` are the key() strings of every position so far. */
  function outcome(pos, keys) {
    var legal = pos.legalMoves();
    if (!legal.length) return pos.inCheck() ? [pos.turn === 1 ? "0-1" : "1-0", "checkmate"] : ["1/2-1/2", "stalemate"];
    if (pos.insufficientMaterial()) return ["1/2-1/2", "insufficient material"];
    var k = pos.key(), n = 0; for (var i = 0; i < keys.length; i++) if (keys[i] === k) n++;
    if (n >= 3) return ["1/2-1/2", "threefold repetition"];
    if (pos.half >= 100) return ["1/2-1/2", "fifty-move rule"];
    return ["", ""];
  }
  function perft(pos, depth) {
    if (!depth) return 1;
    var legal = pos.legalMoves(), total = 0;
    for (var i = 0; i < legal.length; i++) total += depth > 1 ? perft(pos.apply(legal[i]), depth - 1) : 1;
    return total;
  }

  // ---- evaluation -------------------------------------------------------------------------
  var VALUE = [0, 100, 320, 330, 500, 900, 0];
  // Piece-square tables (Tomasz Michniewski's "simplified evaluation function"), written from White's side, rank 8 first.
  var PST = {
    1: [0, 0, 0, 0, 0, 0, 0, 0, 50, 50, 50, 50, 50, 50, 50, 50, 10, 10, 20, 30, 30, 20, 10, 10, 5, 5, 10, 25, 25, 10, 5, 5, 0, 0, 0, 20, 20, 0, 0, 0, 5, -5, -10, 0, 0, -10, -5, 5, 5, 10, 10, -20, -20, 10, 10, 5, 0, 0, 0, 0, 0, 0, 0, 0],
    2: [-50, -40, -30, -30, -30, -30, -40, -50, -40, -20, 0, 0, 0, 0, -20, -40, -30, 0, 10, 15, 15, 10, 0, -30, -30, 5, 15, 20, 20, 15, 5, -30, -30, 0, 15, 20, 20, 15, 0, -30, -30, 5, 10, 15, 15, 10, 5, -30, -40, -20, 0, 5, 5, 0, -20, -40, -50, -40, -30, -30, -30, -30, -40, -50],
    3: [-20, -10, -10, -10, -10, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 10, 10, 5, 0, -10, -10, 5, 5, 10, 10, 5, 5, -10, -10, 0, 10, 10, 10, 10, 0, -10, -10, 10, 10, 10, 10, 10, 10, -10, -10, 5, 0, 0, 0, 0, 5, -10, -20, -10, -10, -10, -10, -10, -10, -20],
    4: [0, 0, 0, 0, 0, 0, 0, 0, 5, 10, 10, 10, 10, 10, 10, 5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, 0, 0, 0, 5, 5, 0, 0, 0],
    5: [-20, -10, -10, -5, -5, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 5, 5, 5, 0, -10, -5, 0, 5, 5, 5, 5, 0, -5, 0, 0, 5, 5, 5, 5, 0, -5, -10, 5, 5, 5, 5, 5, 0, -10, -10, 0, 5, 0, 0, 0, 0, -10, -20, -10, -10, -5, -5, -10, -10, -20],
    6: [-30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -20, -30, -30, -40, -40, -30, -30, -20, -10, -20, -20, -20, -20, -20, -20, -10, 20, 20, 0, 0, 0, 0, 20, 20, 20, 30, 10, 0, 0, 10, 30, 20],
    7: [-50, -40, -30, -20, -20, -30, -40, -50, -30, -20, -10, 0, 0, -10, -20, -30, -30, -10, 20, 30, 30, 20, -10, -30, -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 20, 30, 30, 20, -10, -30, -30, -30, 0, 0, 0, 0, -30, -30, -50, -30, -30, -30, -30, -30, -30, -50]   // king, endgame
  };
  /* Score in centipawns from the side to move's point of view. */
  function evaluate(pos) {
    var b = pos.board, score = 0, material = 0, bishops = [0, 0], minor = 0, heavy = 0, pawns = 0, sq, p, kind, side, idx;
    for (sq = 0; sq < 64; sq++) {
      p = b[sq]; if (!p) continue;
      kind = p > 0 ? p : -p;
      if (kind === P) pawns++; else if (kind === N || kind === B) minor++; else if (kind === R || kind === Q) heavy++;
      if (kind !== K && kind !== P) material += VALUE[kind];
    }
    if (!pawns && !heavy && minor <= 1) return 0;                 // dead draw
    var endgame = material <= 2600;
    for (sq = 0; sq < 64; sq++) {
      p = b[sq]; if (!p) continue;
      side = p > 0 ? 1 : -1; kind = p * side;
      idx = side === 1 ? (7 - (sq >> 3)) * 8 + (sq & 7) : (sq >> 3) * 8 + (sq & 7);
      var s = VALUE[kind] + PST[kind === K && endgame ? 7 : kind][idx];
      if (kind === B) { bishops[side === 1 ? 0 : 1]++; }
      score += side * s;
    }
    if (bishops[0] > 1) score += 30;
    if (bishops[1] > 1) score -= 30;
    return pos.turn === 1 ? score : -score;
  }

  // ---- search --------------------------------------------------------------------------------
  /* opts: depth (max), timeMs, margin (centipawns: pick randomly among root moves within this of the best), qs (quiescence on/off). */
  function search(pos, historyHashes, opts) {
    var started = Date.now(), nodes = 0, stopped = false, timeMs = opts.timeMs || 1000, useQs = opts.qs !== false, margin = opts.margin || 0;
    var path = historyHashes ? historyHashes.slice() : [], killers = [];
    for (var k = 0; k < 80; k++) killers.push([0, 0]);

    function order(position, moves, ply) {
      var b = position.board, scored = new Array(moves.length);
      for (var i = 0; i < moves.length; i++) {
        var m = moves[i], target = b[moveTo(m)], s = 0;
        if (target) s = 10000 + 10 * Math.abs(target) - Math.abs(b[moveFrom(m)]);
        else if (Math.abs(b[moveFrom(m)]) === P && (moveFrom(m) & 7) !== (moveTo(m) & 7)) s = 10000 + 9;
        else if (killers[ply] && (killers[ply][0] === m || killers[ply][1] === m)) s = 9000;
        if (movePromo(m)) s += 8000 + movePromo(m);
        scored[i] = [s, m];
      }
      scored.sort(function (a, c) { return c[0] - a[0]; });
      return scored.map(function (x) { return x[1]; });
    }
    function tick() { if ((++nodes & 2047) === 0 && Date.now() - started > timeMs) stopped = true; }
    function repeated(position) {
      var h = position.hash(), n = Math.min(position.half, path.length);
      for (var i = path.length - 2, c = 0; c < n && i >= 0; i -= 2, c += 2) if (path[i] === h) return true;
      return false;
    }
    function quiesce(position, alpha, beta, ply) {
      tick(); if (stopped) return 0;
      var stand = evaluate(position);
      if (stand >= beta) return beta;
      if (stand > alpha) alpha = stand;
      if (ply > 40) return stand;
      var me = position.turn, moves = order(position, position.pseudo(true), ply);
      for (var i = 0; i < moves.length; i++) {
        var after = position.apply(moves[i]);
        if (after.attacked(me === 1 ? after.wk : after.bk, -me)) continue;
        var score = -quiesce(after, -beta, -alpha, ply + 1);
        if (stopped) return 0;
        if (score >= beta) return beta;
        if (score > alpha) alpha = score;
      }
      return alpha;
    }
    function negamax(position, depth, alpha, beta, ply) {
      tick(); if (stopped) return 0;
      if (ply > 0 && (position.half >= 100 || repeated(position))) return 0;
      var check = position.inCheck();
      if (check && ply < 60) depth++;
      if (depth <= 0) return useQs ? quiesce(position, alpha, beta, ply) : evaluate(position);
      var me = position.turn, moves = order(position, position.pseudo(false), ply), legal = 0;
      path.push(position.hash());
      for (var i = 0; i < moves.length; i++) {
        var after = position.apply(moves[i]);
        if (after.attacked(me === 1 ? after.wk : after.bk, -me)) continue;
        legal++;
        var score = -negamax(after, depth - 1, -beta, -alpha, ply + 1);
        if (stopped) { path.pop(); return 0; }
        if (score >= beta) {
          if (!position.board[moveTo(moves[i])] && ply < 80) { killers[ply][1] = killers[ply][0]; killers[ply][0] = moves[i]; }
          path.pop(); return beta;
        }
        if (score > alpha) alpha = score;
      }
      path.pop();
      if (!legal) return check ? -MATE + ply : 0;
      return alpha;
    }

    var rootMoves = order(pos, pos.legalMoves(), 0);
    if (!rootMoves.length) return { move: -1, score: 0, depth: 0, nodes: 0 };
    if (rootMoves.length === 1) return { move: rootMoves[0], score: 0, depth: 0, nodes: 0 };
    var chosen = rootMoves[0], chosenScore = 0, reached = 0;
    path.push(pos.hash());
    for (var depth = 1; depth <= (opts.depth || 4); depth++) {
      var best = -INF, results = [];
      for (var i = 0; i < rootMoves.length; i++) {
        var child = pos.apply(rootMoves[i]);
        var low = margin && best > -INF ? best - margin : best;
        var score = -negamax(child, depth - 1, -INF, -low, 1);
        if (stopped) break;
        results.push([rootMoves[i], score]);
        if (score > best) best = score;
      }
      if (stopped && depth > 1) break;
      if (!results.length) break;
      var pool = results.filter(function (r) { return r[1] >= best - margin; });
      var pick = pool[margin ? Math.floor(Math.random() * pool.length) : 0];
      if (!margin) { pick = results.reduce(function (a, c) { return c[1] > a[1] ? c : a; }); }
      chosen = pick[0]; chosenScore = pick[1]; reached = depth;
      rootMoves = [chosen].concat(rootMoves.filter(function (m) { return m !== chosen; }));
      if (best > MATE - 100 || best < -MATE + 100) break;           // forced mate found (or suffered): nothing deeper to learn
      if (stopped) break;
    }
    return { move: chosen, score: chosenScore, depth: reached, nodes: nodes };
  }

  /* Strength levels shown in the lobby. */
  var LEVELS = [
    { id: 1, name: "Beginner", depth: 1, qs: false, margin: 180, timeMs: 400 },
    { id: 2, name: "Easy", depth: 2, qs: true, margin: 70, timeMs: 700 },
    { id: 3, name: "Medium", depth: 3, qs: true, margin: 25, timeMs: 1500 },
    { id: 4, name: "Hard", depth: 5, qs: true, margin: 0, timeMs: 2500 },
    { id: 5, name: "Expert", depth: 9, qs: true, margin: 0, timeMs: 6000 }
  ];

  /* Replays UCI moves from the start: {pos, hashes: search hashes before each move, keys: key() of every position}. */
  function replay(moves) {
    var pos = Pos.fromFen(START_FEN), hashes = [], keys = [pos.key()];
    for (var i = 0; i < moves.length; i++) {
      var m = pos.parseUci(moves[i]);
      if (m < 0) throw new Error("illegal move " + moves[i]);
      hashes.push(pos.hash()); pos = pos.apply(m); keys.push(pos.key());
    }
    return { pos: pos, hashes: hashes, keys: keys };
  }

  root.ChessEngine = { Pos: Pos, START_FEN: START_FEN, uci: uciOf, outcome: outcome, perft: perft, evaluate: evaluate, search: search, LEVELS: LEVELS, replay: replay, squareName: squareName, parseSquare: parseSquare };
  if (typeof module !== "undefined" && module.exports) module.exports = root.ChessEngine;
})(typeof self !== "undefined" ? self : this);
