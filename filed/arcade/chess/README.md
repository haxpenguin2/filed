# Chess

Chess for the Filed arcade, against other people on the server or against the computer, with a move coach. Open the game, press **Create game** (open to anyone, or pick a player to challenge),
or **Join** a game someone else made. Games are kept on the server, so you can close the page and come back; the
**Your games** list shows what is waiting for you.

* Full rules: castling, en passant, promotion, check, checkmate, stalemate, insufficient material, threefold
  repetition and the fifty-move rule (draws by those rules are declared automatically).
* Optional clocks (minutes + increment). The clock starts after each side has moved once. Running out of time loses,
  unless the opponent only has a king, which is a draw.
* Offer / accept / decline a draw, resign, or abort before move 2.
* A running game nobody has touched for 14 days is called a draw; an unanswered open game disappears after a day.
* Every move is checked by the server, so a modified browser cannot cheat.

## Computer and coach

* **Play the computer** from the lobby: five levels, runs entirely in your browser (`engine.js`), saved between visits.
* **Coach** (`analysis.js`): evaluation bar, who is ahead, a verdict on every move, an evaluation graph and an accuracy review.
  Available against the computer and for finished games against people; never during a live game against a person.
  It is a small home-made engine, not Stockfish, so it is a guide rather than a verdict.
* Colours come from your Filed account theme (`__theme.css`).
