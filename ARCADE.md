# Filed arcade

`/arcade` redirects to the **`games/arcade/`** folder, which contains the browser games and the **`scoreboard/`** directory.
A game is just a folder in **`games/arcade/<id>/`** (inside Filed's files)
holding the game's own files plus a `game.json` that tells Filed how to show it. Filed's code never changes to add one.

## Adding a game

1. Download an open-source HTML5 game (check its license allows sharing it, and keep its LICENSE file).
2. Put it in `games/arcade/<id>/` (the id is the folder name: lowercase letters, digits, `-` and `_`).
3. Add `game.json` next to its `index.html`. It shows up in the arcade immediately.

Only **superusers** (default: alice) and the Admin tab can change `games/arcade`; everyone else can only play.
Games that Filed ships are installed once on the first start after an upgrade. Deleting one keeps it deleted
(the ids are remembered in `games/arcade/.seeded`); delete that file to get them back on the next restart.

## game.json

```json
{
  "title": "2048",
  "description": "Slide tiles and merge matching numbers.",
  "entry": "index.html",
  "author": "Gabriele Cirulli",
  "license": "MIT",
  "source": "https://github.com/gabrielecirulli/2048",
  "tags": ["puzzle"],
  "controls": "Arrow keys or swipe",
  "thumbnail": "thumb.png",
  "order": 10,
  "height": 720,
  "patches": ["what you changed to make it run offline, if anything"],
  "allow_remote": [],
  "save_data": true,
  "enabled": true
}
```

| key | meaning |
| --- | --- |
| `title`, `entry` | required. `entry` is the game's HTML file inside the folder (default `index.html`) |
| `description`, `author`, `license`, `source`, `controls`, `tags` | shown on the game page; `source` must be an http(s) link |
| `thumbnail` | image in the folder (png/jpg/gif/webp), default `thumb.png`; optional |
| `order` | lower numbers come first (default 1000) |
| `height` | height of the game frame in pixels, 300-1400 (default 720) |
| `patches` | optional notes about changes made for Filed, listed on the game page |
| `allow_remote` | optional HTTPS origins the game may load things from, e.g. `["https://fonts.googleapis.com"]`. Default: none, so games run fully from Filed |
| `save_data` | keep the game's `localStorage` (high scores, settings) per account, default true |
| `chess` | optional. `true` lets the game use the online chess match server (see "Online chess"). Default false |
| `filedle` | optional. `true` lets the game use the Filedle daily-word server (see "Filedle"). Default false |
| `score` | optional. Makes the game report scores to the leaderboard shown under the game. See "Scores" below |
| `enabled` | `false` hides the game without deleting it |

## How games run (safety)

Games are untrusted code, so each one runs in a sandboxed iframe with **no access to Filed**: no cookies, no Filed pages or API, and
no network except Filed itself (plus `allow_remote`). Its files are served from `/arcade/play/<signed token>/<id>/...`, so no login
cookie is needed or sent. Filed adds a small shim to each game's HTML so `localStorage`, `sessionStorage`, cookies and Web Workers
work inside the sandbox; the saved values live in your account (Reset saved data on the game page clears them).

## Pause menus and keybinds

Every game gets a small **Ⅱ MENU** control in the upper-right corner and an **Escape** shortcut. The pause screen has Resume and
Keybinds & settings. Choose any action's key, press the replacement key, and it is saved separately for that game in your account's
saved game data. Reset saved data also resets that game's custom keybinds. Games without keyboard gameplay actions say so in the
controls panel; Chess also lets you remap move-history navigation. Pausing an online Chess view is local only: match clocks on the
server continue to run.

## Scores

Add a `score` object to `game.json` and the game gets a leaderboard under it, on its own page. Its results also contribute to the shared scoreboard at **`games/arcade/scoreboard/`** (also available at `/arcade/scoreboard`).

```json
"score": {
  "order": "high",                       // "high" (default) or "low" (times: lowest wins)
  "unit": "points",                      // or "seconds", shown as m:ss.cc
  "label": "Score",                      // column title
  "read": "player.score",                // JS expression evaluated in the game every 0.5 s -> the current score
  "over": "state === 'ended'",           // JS expression -> true once the run is over (optional)
  "boards": [{"id": "easy", "label": "Easy"}],  // optional separate leaderboards, e.g. difficulties or levels
  "board": "document.title",             // optional JS expression naming the current board when a game has several
  "max": 1000000                         // optional: reject anything above this
}
```

Without `read`, the game reports by itself: call `window.FiledArcade.score(value, over, board)` (`over` true when the run has ended,
`board` only for games with several boards). Games with a `low` order only count a result when `over` is true. If a game is opened
with `?board=<id>` in its address it can start straight on that board (TerminalFormer 2 does).
Scores come from the player's browser, so a determined player can fake one

Overall points: on every board 10 / 7 / 5 / 3 / 2 for places 1-5 and 1 for everyone else who played; a game counts once, at your best
rank on any of its boards. The shared page shows the overall champion, points, board wins, player/run counts and the record holder on each board.
Configured root users also get **Reset record** controls beside individual player entries. Resetting removes that player's runs for
that one game and board only; their scores on other games and boards are left alone. The server checks root permission and the CSRF
token for every reset request.

## Duels

From a scored game's page, choose another approved player and send a challenge (chess is excluded — its matches are created and
settled in the chess lobby itself). The shared scoreboard and `/arcade/duels` page
also have a challenge form and show incoming, outgoing, active and completed matches. The invited player must accept before either
person can submit a duel result. Both players then open the same game's same board using the **Play duel** link. The game page
relays that match's ID with its normal score reports; scores are hidden from the other player until both have finished. Filed then
compares the results using the game's configured order (`high` or `low`) and records the winner or a tie. Challenges expire after
seven days. A player can only submit one finished result for a duel. Both scores are withheld from the normal public game leaderboard until both players finish, then both results are published together.

As with ordinary scores, results are reported by the browser and cannot be considered cheat-proof against a determined player.
Names `api`, `thumb`, `play`, `scoreboard` and `duels` are reserved and cannot be game ids.

## API

* `GET /arcade/api` — `{"ok": true, "games": [{"id", "title", "description", "author", "license", "source", "tags", "controls", "url", "thumbnail"}]}`
* `GET /arcade/api/scores?game=<id>&board=<id>` — a leaderboard: `{"entries": [{"rank", "player", "score", "runs"}]}`
* `GET /arcade/api/scoreboard` — overall players (points, #1 spots) and every board's record
* `POST /arcade/<id>/score` — what the game page sends (JSON with the page's CSRF token): `{"v", "run", "over", "board", "page"}`; duel pages also send `duel_id`.
* `POST /arcade/records/reset` — root-only, CSRF-protected form fields `game`, `board`, and `user`; removes that player's runs from that board.
* `POST /arcade/duels/create` — create a challenge (`csrf`, `opponent`, and `game` plus `board`, or a `game_board` value).
* `POST /arcade/duels/<id>/accept`, `/decline` or `/cancel` — respond to a challenge (CSRF-protected).
* `GET /arcade/<id>` — the game page, `GET /arcade/thumb/<id>` — its thumbnail (both need a Filed login)

## Bundled games

2048 (MIT), Blocks (MIT), Snake (MIT), Minesweeper (GPL-3.0), Breakout (MIT), Paddles (MIT), Invaders (MIT), Hextris (GPL-3.0),
Sudoku (written by Filed, MIT), Road Hopper (MIT), Dino (BSD-3-Clause, the Chrome offline runner), TerminalFormer 2 (by haxpenguin2) and Chess (online, see below). Most are unmodified copies of the open-source projects listed in each `game.json`, except for the
removals noted under `patches` (Minesweeper has one extra line that reports your time; TerminalFormer 2 is a JavaScript port of the
Python game, regenerate its levels with `tools/import-terminalformer2.py`). Paddles has no score. Sudoku is Filed's own: four
difficulty boards (easy, medium, hard, expert) with notes, hints, undo and a timer; every puzzle is generated with a guaranteed
unique solution, and the scoreboard ranks solve times (`low`, seconds) per board. Blocks and Paddles are Tetris-style and Pong-style
clones, named generically on purpose.

## Online chess

`games/arcade/chess` is a normal arcade game with `"chess": true` in its `game.json`. That flag is what lets a game page call the
match server; games without it get a 404. Matches between Filed accounts are stored in the chat database (`arcade_chess_games`) and
judged by the server (`filed/chesslib.py` + `filed/arcade_chess.py`): it replays the stored moves, accepts only legal moves from the
player whose turn it is, keeps the clocks, and ends the game on checkmate, stalemate, insufficient material, threefold repetition,
the fifty-move rule, resignation, agreed draw or a fallen flag.

* Lobby: create an open game (colour white/black/random, optional clock of 1-60 minutes plus increment), challenge one player by name
  (only that player can join), join an open game, watch a live game, see your record and the standings.
* Limits per account: 3 open games waiting for an opponent and 10 running games. An unanswered open game disappears after 24 hours; a
  running game nobody has moved in for 14 days is called a draw.
* The clock starts once both sides have played a move. A flag fall loses, unless the opponent has only a king (draw).
* Abort (resign before move 2) leaves no result and never scores. Moving instead of answering a draw offer declines it.
* Finished matches feed the arcade scoreboard as cumulative match points (win 3, draw 1, loss 0), recorded server-side when the
  match settles — the game page never reports scores, and chess is excluded from generic duels. Abandoned and expired games do not
  score. The lobby keeps its own standings (wins, draws, losses) too.

The game page talks to the server through its signed play address, so no cookie or Filed API access is needed:

* `GET  /arcade/play/<token>/chess/__chess/lobby`
* `GET  /arcade/play/<token>/chess/__chess/game?id=<n>` - full state: position, moves, clocks, legal moves for the side to move
* `POST /arcade/play/<token>/chess/__chess/create` (`color`, `minutes`, `increment`, optional `opponent` id), `join`, `cancel`,
  `move` (`id`, `move` as `e2e4` / `e7e8q`), `resign`, `draw` (`id`, `do`: offer, accept, decline, withdraw)

* `GET  /arcade/play/<token>/<game>/__theme.css` - the player's account theme as `--theme-*` CSS variables (any game may load it;
  empty when the account has no custom theme). Chess uses it so the board and panels match the rest of Filed.

Playing the computer needs no server at all. `engine.js` (a small alpha-beta engine with five levels, Beginner to Expert) runs in the
browser, the game is kept in the game's own save data, and nothing about it is sent anywhere.

The **coach** (`analysis.js`) runs the same engine in a Web Worker built from a Blob (the game is sandboxed and `worker-src` allows
`blob:`). It scores every position, then shows an evaluation bar, who is ahead, how good each move was (Best, Excellent, Good,
Inaccuracy, Mistake, Blunder, from the win-chance the move gave away, using lichess's win-chance curve) and an accuracy figure. It is
available in games against the computer, and in finished games against people ("Analyze game"). It is never shown during a live game
against a person. It is Filed's own small engine, not Stockfish: roughly club strength, so treat its verdicts as a guide.

Piece graphics: the "cburnett" set from lichess (GPL-2.0-or-later, see `games/arcade/chess/LICENSE`).

## Filedle

`games/arcade/filedle` is Filed's own Wordle, with `"filedle": true` in its `game.json` (the flag is what lets a game page call the
server; others get a 404). Each day's word is a 5-letter word **someone texted in the Filed chat**: the first time anyone opens the
game that day (Mountain Time), the server scans the whole public transcript for messages sent before that day began, picks one of the
5-letter words with `secrets`, and stores it (`filedle_days` in the chat database) — so everybody gets the same word, nobody can
steer the pick, and a word that was already a daily word is never picked again. A day with no new candidate words is a rest day
(empty word, "nobody texted a new one").

Guesses are judged by the server (`filed/arcade_filedle.py`), like chess: the word never reaches the browser until the game is over,
guesses must be 5 letters, one win per day, six guesses max (`filedle_guesses`). The game page also shows who texted the day's word,
an archive of every past daily word, and per-day results ("how everyone did"), plus personal stats.

The game page talks to the server through its signed play address:

* `GET  /arcade/play/<token>/filedle/__filedle/today` - day, status, my guesses with colours, attribution; `word` only once won/lost
* `GET  /arcade/play/<token>/filedle/__filedle/archive` - every past daily word, who texted it, players and wins
* `GET  /arcade/play/<token>/filedle/__filedle/day?id=<YYYY-MM-DD>` - one day's per-player results
* `GET  /arcade/play/<token>/filedle/__filedle/stats` - personal played/wins/streak/guess distribution
* `POST /arcade/play/<token>/filedle/__filedle/guess` (`word`)

## Duel pings

Duel changes (a challenge for you, your challenge accepted or declined, a cancelled challenge, a finished duel) are logged in
`arcade_duel_events` and served to the signed-in player from `GET /arcade/api/notifications?after=<id>`. The page script that
already polls chat mentions also polls this endpoint every 8 seconds on file, admin, voice and arcade pages. A new ping plays the
player's chat "ping" sound, shows a small corner toast linking to the duel, raises a desktop notification if the browser allows
it, and puts a count on the Arcade / Duels links while challenges are waiting. A browser that has never polled is told about
challenges still waiting for it (up to 5); older accepted/declined/finished news is not replayed.
