"""Small, dependency-free chess rules engine used by the arcade's online chess (see arcade_chess.py).

Squares are 0..63 with a1 = 0, b1 = 1 ... h8 = 63.  Pieces are the FEN letters ("P" white pawn, "n" black knight).
Moves are UCI strings such as "e2e4" or "e7e8q".  Everything is a pure function of a ``Position``; nothing here
touches the network or the disk, so the server can replay any stored game to rebuild its state.
"""

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
FILES = "abcdefgh"
KNIGHT_STEPS = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING_STEPS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
BISHOP_DIRS = ((1, 1), (1, -1), (-1, 1), (-1, -1))
ROOK_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
PROMOTIONS = "qrbn"


def square_name(sq):
    return FILES[sq & 7] + str((sq >> 3) + 1)


def parse_square(text):
    if len(text) != 2 or text[0] not in FILES or text[1] not in "12345678":
        raise ValueError("bad square %r" % text)
    return (int(text[1]) - 1) * 8 + FILES.index(text[0])


def is_white(piece):
    return piece.isupper()


class Position:
    __slots__ = ("board", "turn", "castle", "ep", "half", "full")

    def __init__(self, board, turn, castle, ep, half, full):
        self.board = board      # list of 64: piece letter or ""
        self.turn = turn        # "w" or "b"
        self.castle = castle    # subset of "KQkq" as a string
        self.ep = ep            # en-passant target square or -1
        self.half = half        # half-moves since a pawn move or capture
        self.full = full

    # ---- FEN -------------------------------------------------------------------------
    @classmethod
    def from_fen(cls, fen=START_FEN):
        parts = fen.split()
        if len(parts) < 4:
            raise ValueError("bad FEN")
        board = [""] * 64
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise ValueError("bad FEN")
        for i, row in enumerate(rows):
            rank, file = 7 - i, 0
            for ch in row:
                if ch.isdigit():
                    file += int(ch)
                elif ch in "PNBRQKpnbrqk" and file < 8:
                    board[rank * 8 + file] = ch
                    file += 1
                else:
                    raise ValueError("bad FEN")
            if file != 8:
                raise ValueError("bad FEN")
        if parts[1] not in ("w", "b"):
            raise ValueError("bad FEN")
        castle = "".join(c for c in "KQkq" if c in parts[2])
        ep = -1 if parts[3] == "-" else parse_square(parts[3])
        half = int(parts[4]) if len(parts) > 4 else 0
        full = int(parts[5]) if len(parts) > 5 else 1
        return cls(board, parts[1], castle, ep, half, full)

    def fen(self):
        rows = []
        for rank in range(7, -1, -1):
            row, empty = "", 0
            for file in range(8):
                piece = self.board[rank * 8 + file]
                if piece:
                    row += (str(empty) if empty else "") + piece
                    empty = 0
                else:
                    empty += 1
            rows.append(row + (str(empty) if empty else ""))
        return "%s %s %s %s %d %d" % ("/".join(rows), self.turn, self.castle or "-",
                                      square_name(self.ep) if self.ep >= 0 else "-", self.half, self.full)

    def key(self):
        """Identity of the position for repetition: pieces, side to move, castling and a *usable* en-passant square."""
        ep = -1
        if self.ep >= 0:
            pawn = "P" if self.turn == "w" else "p"
            file, rank = self.ep & 7, self.ep >> 3
            behind = rank - 1 if self.turn == "w" else rank + 1
            for df in (-1, 1):
                f = file + df
                if 0 <= f < 8 and self.board[behind * 8 + f] == pawn:
                    ep = self.ep
        return ("".join(p or "." for p in self.board), self.turn, self.castle, ep)

    # ---- attacks ---------------------------------------------------------------------
    def attacked(self, sq, by):
        """True when a piece of colour ``by`` ("w"/"b") attacks ``sq``."""
        board = self.board
        file, rank = sq & 7, sq >> 3
        white = by == "w"
        pawn, knight, king = ("P", "N", "K") if white else ("p", "n", "k")
        bishop, rook, queen = ("B", "R", "Q") if white else ("b", "r", "q")
        pawn_rank = rank - 1 if white else rank + 1
        if 0 <= pawn_rank < 8:
            for df in (-1, 1):
                f = file + df
                if 0 <= f < 8 and board[pawn_rank * 8 + f] == pawn:
                    return True
        for df, dr in KNIGHT_STEPS:
            f, r = file + df, rank + dr
            if 0 <= f < 8 and 0 <= r < 8 and board[r * 8 + f] == knight:
                return True
        for df, dr in KING_STEPS:
            f, r = file + df, rank + dr
            if 0 <= f < 8 and 0 <= r < 8 and board[r * 8 + f] == king:
                return True
        for dirs, (a, b) in ((BISHOP_DIRS, (bishop, queen)), (ROOK_DIRS, (rook, queen))):
            for df, dr in dirs:
                f, r = file + df, rank + dr
                while 0 <= f < 8 and 0 <= r < 8:
                    piece = board[r * 8 + f]
                    if piece:
                        if piece == a or piece == b:
                            return True
                        break
                    f += df
                    r += dr
        return False

    def king_square(self, color):
        king = "K" if color == "w" else "k"
        for sq in range(64):
            if self.board[sq] == king:
                return sq
        return -1

    def in_check(self, color=None):
        color = color or self.turn
        sq = self.king_square(color)
        return sq >= 0 and self.attacked(sq, "b" if color == "w" else "w")

    # ---- move generation -------------------------------------------------------------
    def pseudo_moves(self):
        board, white = self.board, self.turn == "w"
        moves = []
        enemy = "b" if white else "w"
        for sq in range(64):
            piece = board[sq]
            if not piece or is_white(piece) != white:
                continue
            kind = piece.upper()
            file, rank = sq & 7, sq >> 3
            if kind == "P":
                step = 1 if white else -1
                start, last = (1, 7) if white else (6, 0)
                r = rank + step
                if 0 <= r < 8:
                    to = r * 8 + file
                    if not board[to]:
                        self._pawn_move(moves, sq, to, r == last)
                        if rank == start and not board[(rank + 2 * step) * 8 + file]:
                            moves.append((sq, (rank + 2 * step) * 8 + file, ""))
                    for df in (-1, 1):
                        f = file + df
                        if not 0 <= f < 8:
                            continue
                        to = r * 8 + f
                        target = board[to]
                        if (target and is_white(target) != white) or to == self.ep:
                            self._pawn_move(moves, sq, to, r == last)
            elif kind in "NK":
                for df, dr in (KNIGHT_STEPS if kind == "N" else KING_STEPS):
                    f, r = file + df, rank + dr
                    if 0 <= f < 8 and 0 <= r < 8:
                        target = board[r * 8 + f]
                        if not target or is_white(target) != white:
                            moves.append((sq, r * 8 + f, ""))
            else:
                dirs = BISHOP_DIRS if kind == "B" else ROOK_DIRS if kind == "R" else BISHOP_DIRS + ROOK_DIRS
                for df, dr in dirs:
                    f, r = file + df, rank + dr
                    while 0 <= f < 8 and 0 <= r < 8:
                        target = board[r * 8 + f]
                        if not target:
                            moves.append((sq, r * 8 + f, ""))
                        else:
                            if is_white(target) != white:
                                moves.append((sq, r * 8 + f, ""))
                            break
                        f += df
                        r += dr
        self._castling_moves(moves, enemy)
        return moves

    @staticmethod
    def _pawn_move(moves, frm, to, promotes):
        if promotes:
            for p in PROMOTIONS:
                moves.append((frm, to, p))
        else:
            moves.append((frm, to, ""))

    def _castling_moves(self, moves, enemy):
        board = self.board
        if self.turn == "w":
            home, king, rights = 0, "K", ("K", "Q")
            rook = "R"
        else:
            home, king, rights = 56, "k", ("k", "q")
            rook = "r"
        if board[home + 4] != king or not any(c in self.castle for c in rights):
            return
        if self.attacked(home + 4, enemy):
            return
        if rights[0] in self.castle and board[home + 7] == rook and not board[home + 5] and not board[home + 6] \
                and not self.attacked(home + 5, enemy) and not self.attacked(home + 6, enemy):
            moves.append((home + 4, home + 6, ""))
        if rights[1] in self.castle and board[home] == rook and not board[home + 1] and not board[home + 2] \
                and not board[home + 3] and not self.attacked(home + 3, enemy) and not self.attacked(home + 2, enemy):
            moves.append((home + 4, home + 2, ""))

    def apply(self, move):
        """The position after ``move`` (a (from, to, promotion) tuple).  Does not check legality."""
        frm, to, promo = move
        board = list(self.board)
        piece = board[frm]
        white = piece.isupper()
        kind = piece.upper()
        capture = board[to]
        castle = self.castle
        ep = -1
        board[frm] = ""
        if kind == "P" and to == self.ep and not capture and (frm & 7) != (to & 7):
            board[to + (-8 if white else 8)] = ""  # en passant removes the pawn behind the target square
            capture = "p" if white else "P"
        if kind == "P" and abs(to - frm) == 16:
            ep = (frm + to) // 2
        if kind == "K" and abs(to - frm) == 2:  # castling moves the rook too
            if to > frm:
                board[frm + 1], board[frm + 3] = board[frm + 3], ""
            else:
                board[frm - 1], board[frm - 4] = board[frm - 4], ""
        board[to] = (promo.upper() if white else promo.lower()) if promo else piece
        if kind == "K":
            castle = castle.replace("K", "").replace("Q", "") if white else castle.replace("k", "").replace("q", "")
        for corner, right in ((0, "Q"), (7, "K"), (56, "q"), (63, "k")):
            if frm == corner or to == corner:
                castle = castle.replace(right, "")
        half = 0 if (kind == "P" or capture) else self.half + 1
        return Position(board, "b" if white else "w", castle, ep, half, self.full + (0 if white else 1))

    def legal_moves(self):
        mover = self.turn
        result = []
        for move in self.pseudo_moves():
            after = self.apply(move)
            king = after.king_square(mover)
            if king >= 0 and not after.attacked(king, after.turn):
                result.append(move)
        return result

    # ---- helpers for notation --------------------------------------------------------
    @staticmethod
    def uci(move):
        return square_name(move[0]) + square_name(move[1]) + move[2]

    @staticmethod
    def parse_uci(text):
        text = str(text or "").strip().lower()
        if len(text) not in (4, 5):
            raise ValueError("bad move")
        promo = text[4] if len(text) == 5 else ""
        if promo and promo not in PROMOTIONS:
            raise ValueError("bad move")
        return (parse_square(text[0:2]), parse_square(text[2:4]), promo)

    def san(self, move, legal=None):
        """Standard algebraic notation of ``move`` (which must be legal here), with +/# marks."""
        frm, to, promo = move
        piece = self.board[frm]
        kind = piece.upper()
        if kind == "K" and abs(to - frm) == 2:
            text = "O-O" if to > frm else "O-O-O"
        else:
            capture = bool(self.board[to]) or (kind == "P" and (frm & 7) != (to & 7))
            if kind == "P":
                text = (FILES[frm & 7] + "x" if capture else "") + square_name(to)
            else:
                text = kind
                others = [m for m in (legal if legal is not None else self.legal_moves())
                          if m[1] == to and m[0] != frm and self.board[m[0]] == piece]
                if others:
                    same_file = any((m[0] & 7) == (frm & 7) for m in others)
                    same_rank = any((m[0] >> 3) == (frm >> 3) for m in others)
                    if not same_file:
                        text += FILES[frm & 7]
                    elif not same_rank:
                        text += str((frm >> 3) + 1)
                    else:
                        text += square_name(frm)
                text += ("x" if capture else "") + square_name(to)
            if promo:
                text += "=" + promo.upper()
        after = self.apply(move)
        if after.in_check():
            text += "#" if not after.legal_moves() else "+"
        return text

    # ---- draws -----------------------------------------------------------------------
    def insufficient_material(self):
        minors = []
        for sq, piece in enumerate(self.board):
            kind = piece.upper() if piece else ""
            if kind in ("P", "R", "Q"):
                return False
            if kind in ("N", "B"):
                minors.append((kind, (sq & 7) + (sq >> 3)))
        if len(minors) <= 1:
            return True
        if all(kind == "B" for kind, _ in minors) and len({colour % 2 for _, colour in minors}) == 1:
            return True  # only bishops, all on the same colour of square
        return False


def only_king(position, color):
    """True when ``color`` has nothing but its king (cannot ever deliver mate, so a flag fall is a draw)."""
    own = [p for p in position.board if p and is_white(p) == (color == "w")]
    return all(p.upper() == "K" for p in own)


def replay(moves):
    """Replay UCI moves from the start.  Returns (position, [positions after each move...], keys of every position)."""
    position = Position.from_fen(START_FEN)
    keys = [position.key()]
    for text in moves:
        position = position.apply(Position.parse_uci(text))
        keys.append(position.key())
    return position, keys


def game_outcome(position, keys):
    """('1-0' | '0-1' | '1/2-1/2' | '', reason) for the position after the last move."""
    legal = position.legal_moves()
    if not legal:
        if position.in_check():
            return ("0-1" if position.turn == "w" else "1-0"), "checkmate"
        return "1/2-1/2", "stalemate"
    if position.insufficient_material():
        return "1/2-1/2", "insufficient material"
    if keys.count(position.key()) >= 3:
        return "1/2-1/2", "threefold repetition"
    if position.half >= 100:
        return "1/2-1/2", "fifty-move rule"
    return "", ""


def perft(position, depth):
    if depth == 0:
        return 1
    total = 0
    for move in position.legal_moves():
        total += perft(position.apply(move), depth - 1) if depth > 1 else 1
    return total
