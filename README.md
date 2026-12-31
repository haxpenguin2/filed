# Filed

Filed is a self-hosted file browser and small friends chat/voice room. It uses Python's standard library (plus the optional `python3-cryptography` package, needed only for encrypting Filed's secrets at rest, see SECURITY.md); FFmpeg is optional and required for live MP4 screen-share recordings, video transcoding and chat audio compatibility conversion. A configured cluster GPU worker can handle MP4 transcoding on another node, while the main node keeps proxying the normal Filed stream URL. Non-MP4 formats are converted to H.264/AAC MP4 when the browser cannot play the original; MP4-to-WebM compatibility fallback needs FFmpeg built with `libvpx` and `libvorbis`. WAV conversion uses the standard `pcm_s16le` encoder.

Current release: **1.2.214**.

## 1.2.214 — chat message permalinks

- **Every chat message has a Link button.** It copies a direct URL (`?msg=<id>`) to the clipboard; if clipboard access is blocked the URL is shown in the chat notice instead.
- **Permalink links jump straight to the message.** Opening a `?msg=<id>` URL scrolls the chat to that message and flashes it. If the message is older than the loaded history, Filed keeps loading older pages until it finds the message; if it was deleted or never existed, the chat says so.
- **The jump is a one-time visit.** Once the message is shown the `msg` parameter is removed from the address bar, so scrolling away and back doesn't re-jump.

## 1.2.213 — root arcade record controls

- **Root users can reset individual arcade records.** Reset controls appear beside every player's entry on each game board and beside current records on the shared scoreboard. A reset removes only that player's runs for the selected game and board.
- **Resets are server-authorized.** The endpoint checks the configured superuser/root permission and a CSRF token, and validates the game, board and player before deleting anything.

## 1.2.212 — logout fix

- **Log out works from the file browser.** The `/logout` handler read its form body as raw bytes, so the CSRF token was never found and every attempt failed with "Invalid request token". The body is now decoded first.
- **Chat page has a Log out button.** A hidden logout form existed but nothing submitted it; a "Log out" button now sits in the chat action toolbar.

## 1.2.211 — link-style arcade controls

- **Arcade controls now look like Filed links.** The in-game Menu, Resume, settings, navigation, reset, cancel and keybind controls use the account theme’s link and link-hover colors with link underlines, rather than boxed button styling.
- **Removed the symbol beside Menu.** The in-game control is now plain text: “Menu”.

## 1.2.210 — themed arcade pause menus

- **Pause and keybind menus now use Filed's interface style.** Removed the hard-coded navy/red/white palette, rounded styling and shadow treatment. The menu uses Filed's flat controls, typography, borders, panel surfaces and muted text.
- **Every game loads the signed-in player's theme.** The arcade now loads its existing `__theme.css` endpoint into each sandboxed game, so pause menus and keybinds follow the same account theme colors as the rest of Filed.

The built-in Age page requires the `age` command-line package on the server. It is optional for the rest of Filed.

## 1.2.209 — arcade pause menus and custom controls

- **Every arcade game now has a pause menu.** Use the upper-right **Ⅱ MENU** control or press Escape. Resume returns to the game, while Keybinds & settings opens that game's controls.
- **Custom per-game keybinds.** Choose an action, press the replacement key, and the setting is saved separately for that game in the player's saved arcade data. Defaults can be restored at any time. The pause-menu key can also be changed.
- **Pausing freezes play.** Game timers, animation frames, CSS motion and active game audio pause and resume with the menu. Games without keyboard gameplay actions still get the pause menu and a remappable pause key; Chess also supports remapping its move-history navigation.
- **Online Chess clocks are server-side.** Pausing the local Chess view does not stop an online match clock; the menu explains this.
- New arcade-control tests cover every bundled game, the injected pause layer and JavaScript syntax for all game profiles.

## 1.2.208 — golden champion and shiny usernames

- **The best arcade player is golden.** Whoever is first in the overall arcade standings (the same "Overall champion" as on the
  Scoreboard) gets a gold glowy username, plus a **Best Arcade Player** role
  badge with a glowing gold outline. It shows in chat messages (old ones too), the online list, profile cards, the voice roster and the scoreboard pages.
  It is never stored: it is recomputed from the scores, so it moves to the new #1 within seconds of a new best score.
- **Shiny usernames by hand.** A superuser (default `alice`) opens `/chat/shiny`, and the admin tab has **Shiny names**
  (`/admin/shiny`). Type an account name, or use Make shiny / Remove shiny in the list. Shiny names are the same gold shimmer
  without the crown and role. If a shiny account becomes the champion it gets the full champion look.
- Respects reduced-motion settings; works in every account theme.

## 1.2.203 — native Age encryption and temporary opens

- **Age encryption is built into the file browser.** Open the Age page from the top navigation or an item's actions menu. Encrypt an existing file to a standard passphrase-protected `.age` file, or upload up to 32 files and encrypt them as they arrive.
- **Decrypt existing and newly uploaded `.age` files.** Permanent decryption writes the original filename beside the encrypted file (or into the chosen upload folder), never overwrites an existing file, and leaves the encrypted source in place.
- **Temporary open.** Decrypt privately and use the normal previewer for the decrypted filetype without adding a plaintext copy to the Filed file tree. Temporary views are restricted to the exact login session, expire after 15 minutes of inactivity, can be closed immediately, and are cleaned up when Filed exits. Stale temporary folders from an unclean process exit are removed on the next start.
- Passphrases are not saved, placed in command-line arguments, or written to password files. Filed drives the system `age` command through a no-echo pseudo-terminal. Install the `age` package on the Filed host to enable the feature (Arch: `sudo pacman -S age`; Debian/Ubuntu: `sudo apt install age`).
- New tests cover CLI prompt handling, successful round trips, wrong passphrases, no-overwrite behavior, batched uploads, temporary-view access and cleanup.

## 1.2.202 — Dino in the arcade

- **Dino**, the endless runner from Chrome's offline page, is now in the arcade (`games/arcade/dino`, installed on the first
  start after upgrading). Space or Up jumps, Down ducks, tap on a phone. It reports your distance to the leaderboard and the
  shared scoreboard. It is the open-source extraction of the Chromium game (BSD-3-Clause, licence included), with the demo
  page's web-font link and extra overlay removed so everything loads from Filed.
- New tests: 985 total, all passing (the bundled-game audit and score checks now cover Dino).

## 1.2.201 — Chess: play the computer, a move coach, and Filed's look

- **Play the computer.** The lobby has a "Play the computer" section: pick a colour and one of five levels (Beginner to
  Expert). The engine runs in your browser, the game is saved and resumes after a reload, and you can take moves back.
- **Move coach.** An evaluation bar, a plain-language "who is ahead", and a verdict on each move you play (Best move,
  Excellent, Good, Inaccuracy, Mistake, Blunder) based on how much of your winning chances it gave away, with the better move
  named. There is a graph, clickable move list (arrow keys too), a "Suggest a move" button and an accuracy review. It also
  analyses finished games against people ("Analyze game"), and is switched off during live games against people. It is Filed's
  own small engine, not Stockfish.
- **Themed like the rest of Filed.** Chess now uses your account theme, square corners and link-style controls. Games can load
  the theme from `__theme.css` on their play address (ARCADE.md).
- Fixed flaky test expectations in the chess tests. New tests: 985 total, all passing (the engine is cross-checked against the
  Python rules engine when `node` is installed).

## 1.2.200 — Online chess in the arcade

- **Chess** is now in the arcade (`games/arcade/chess`, installed on the first start after upgrading, like the other
  bundled games). Create an open game (pick colour and an optional clock), challenge a player by name, or join someone
  else's open game. Games live on the server, so you can leave and come back; the lobby lists your running games and whose
  move it is, live games to watch, your recent results and a small standings table.
- **The server is the referee.** Every move is checked by a full rules engine (`filed/chesslib.py`: castling, en passant,
  promotion, check, checkmate, stalemate, insufficient material, threefold repetition, fifty-move rule; verified against
  standard perft counts) and the clocks run on the server, so a modified browser cannot play an illegal move or stop its clock.
- **Still sandboxed.** The game page has no access to Filed itself. It reaches the match server only through its own signed
  play address, and only because its `game.json` says `"chess": true` (see ARCADE.md, "Online chess").
- Pieces are the open-source "cburnett" set from lichess (GPL-2.0-or-later), shipped with its licence note.
- New tests: 979 total, all passing.

## 1.2.199 — Security hardening (full details in SECURITY.md)

- **No more built-in administrator.** Releases up to 1.2.198 treated an account named `alice` as the
  admin by default, so anyone who had read the source could register that name and take over. Superusers
  now exist only via `FILED_SUPERUSERS`, sign-up refuses those names and look-alikes (`admin`, `adm1n`,
  `root`, ...), and `python3 -m filed --create-user NAME` creates them locally. **After upgrading, set
  `FILED_SUPERUSERS=<your username>`.**
- **Encryption at rest.** Password verifiers and the login-signing keys are sealed with AES-256-GCM under a
  master key kept off the data drives (`--gen-master-key`, systemd credential). Bulk data is encrypted at the
  drive level (LUKS; `tools/encrypt-drives.sh`), and Filed verifies it: `--security-check`, and
  `FILED_REQUIRE_ENCRYPTED_STORAGE=enforce` refuses to start on an unencrypted drive or mirror.
- **HTTPS built in** (`FILED_TLS_CERT` / `FILED_TLS_KEY`, TLS 1.2+, live certificate reload, HSTS). The
  unencrypted listener on port 8081 is now **off by default** (remove `FILED_HTTP_PORT=8081` from your service file).
- **Login hardening.** scrypt password hashing with automatic upgrade; 12+ character new passwords; constant-time
  handling of unknown usernames; exponential back-off per address and per account; logout and password change
  really end sessions; admin console sessions last 8 hours instead of 30 days.
- **Smaller leaks closed.** Generic `Server` banner, baseline security headers on every reply, deploy scripts no
  longer contain server addresses (`deploy.env.example`), hardened `filed.service.example`.
- New tests: 959 total, all passing. Back up your chat database before upgrading: accounts that upgrade to scrypt
  cannot be read by 1.2.198.

## 1.2.198 — Map: /map, real dates, upload graphs, count mode

- **Opens from `/map`.** The page is now **Map** at `/map` (`/atlas` redirects there). Filed also creates a real `map` folder in your files root (only if there is no `map` folder with your own files in it) and opening that folder shows the map, the same way `games/arcade/scoreboard` shows the scoreboard. `/map/<folder>` opens zoomed into a folder, and the address follows you as you zoom; the view, measure and colour are kept in the `#...` part so a link reopens the same picture. Add `&browse=1` to `/?path=map` to see the folder's files.
- **Dates fixed.** The map used each file's *modified* date, and files copied in from an older drive keep their old modified date (hence "14 years ago" on a 2-week-old server). It now uses when the file was **added**: birth time where the system reports it, otherwise the inode change time, which a copy or upload always sets to now. The modified date is still shown as "File's own date" and in its own chart. `FILED_ATLAS_DATES=modified` restores the old behaviour. Colour by **Date added**.
- **Uploads view** (replaces Timeline), in your own time zone: files/data added per day, stacked by type (14 / 30 / 90 days or everything), total over time, time of day, day of week, a weekday x hour heat map, and the dates stored on the files. The side lists add **Recently added**.
- **Measure by size or number of files.** A "Measure by" box switches the treemap, sunburst, file types, extensions and every upload chart between bytes and file count. In count mode the side list becomes **Busiest folders**. Which folders the map expands is now judged by both size and file count, so a folder of thousands of tiny files is no longer squashed into "+N smaller".
- API: `GET /api/map` (`/api/atlas` still works). New fields: per-hour `hours`, `modified_months`, `recent`, `busiest`, `older`, and a `d` (own date) on files.

## 1.2.197 — Atlas

- New **Atlas** page (`/atlas`, linked from the top bar): an interactive map of the shared tree with a treemap, a sunburst, a file-type breakdown and a modified-date timeline. Click a block to drill in, Shift-click to inspect, right-click or Esc to go up; colour by file type or age.
- Colours are derived from the account theme, so Atlas follows every Filed theme. Data comes from `GET /api/atlas` (`filed/atlas.py`): dot-files and symbolic links are skipped and private chat files a viewer is not a member of are left out. Results are cached for two minutes per account.

## 1.2.196 — full-window arcade

- The arcade game frame now fills the browser window under the top bar, and the scoreboard, duels and game-page panels use the full width instead of a narrow centered column.

## 1.2.195 — arcade theming, duel pings

- Reworked the arcade stylesheet so every arcade page (scoreboard, champion card, duels, game pages) follows the account theme instead of hardcoded blue/black colours.
- Added duel pings: challenges, accepts, declines, cancels and finished duels now play the chat ping sound, show a corner toast and put a count on the Arcade / Duels links. The notification poller now also runs on arcade pages.
- Removed the explanatory blurbs from the arcade pages (page subtitles, challenge instructions, game description and controls, duel banner text).
- The Duels page no longer lists completed or cancelled duels.
- Added `ARCADE_RULES.txt` (arcade and duel rules).
- Bumped the asset version so browsers fetch the new stylesheet.
- Removed the explanatory text blurbs from the scoreboard, duels and game pages (subtitles, "pick a game..." hints, duel instructions, game description and controls lines, shortened empty states). Added ARCADE_RULES.txt with the arcade and duel rules.

## 1.2.194 — fix Alice's username in the full chat view

- Corrected the missing Root-name fallback on the normal `/chat` page. The earlier fallback only covered embedded ChatFile panels, so the main chat view could still leave the username blank while role badges and timestamps remained visible.
- The chat renderer now applies a solid pink fallback directly to the actual username element, including an inline important fallback for browsers or custom CSS that would otherwise make the text transparent. The pink/blue shimmer remains a separate overlay.
- Kept the same behavior in embedded ChatFile panels and profile cards, and added regression checks for both chat layouts.

## 1.2.193 — protect the animated username in embedded chat

- Added a solid pink text fallback beneath the animated gradient overlay for embedded ChatFile messages, online names, profile cards and voice participants. This did not cover the separate full `/chat` page; that gap is fixed in 1.2.194.

## 1.2.192 — restore the arcade scoreboard and duels

- **Scoreboard directory:** `games/arcade/scoreboard/` now opens the shared arcade scoreboard directly from the normal file browser. It shows the overall champion, ranked players, points, board wins, game coverage, runs, and the best result on each scored game board.
- **Player duels:** any player can challenge another approved account from a scored game's page, the scoreboard, or the Duels page. Challenges must be accepted; both players then use a shared game-and-board link. Each player submits one finished result, which stays hidden from the other player and the public game leaderboard until both finish. Filed settles the duel using that game's high-score or low-time rule, then publishes both scores together to the normal leaderboard. Challenges expire after seven days.
- Duel results continue to count toward the ordinary shared game leaderboards. The duel record is stored separately so it does not alter or erase existing player scores. Challenge and score submissions are authenticated and CSRF-protected; only the two players can submit to a match.
- Polished responsive standings, champion, record and duel cards using Filed's square-corner arcade styling.
- Tests cover challenge creation, acceptance, participant checks, score settlement, tie/winner logic, the scoreboard and duel pages, and legacy arcade behavior.

## 1.2.191 — arcade scores, the Scoreboard, duels and TerminalFormer 2

- **Global high scores.** Games can report scores (new optional `score` block in `game.json`, see `ARCADE.md`). Every scoring game now has a leaderboard under it, shared by everyone on the server. 2048, Blocks, Snake, Minesweeper (time, per difficulty), Breakout, Invaders, Hextris and Road Hopper report scores; Paddles and Sudoku have no score. Games installed by an older Filed gain scoring automatically the next time Filed starts (Minesweeper also gets a one-line hook that reports your winning time).
- **Scoreboard** (`/arcade/scoreboard`), laid out like Diagnostics with clickable tiles: best players overall (points for every board: 10/7/5/3/2/1), the champion at each game, most records, most played game, duel records and win streaks. Each game has a full leaderboard page; superusers get a **remove** link per row.
- **Duels** (`/arcade/duels`): challenge any account to a game and board. They accept, you each play one run (your first run counts, and the other score stays hidden until you are both done), and the better score wins (lowest for time games). Challenges for you show as **Duels (N)** in the arcade menu. Unplayed runs time out after an hour, duels after 7 days.
- **TerminalFormer 2** (haxpenguin2's platformer) is in the arcade. The original needs a real terminal and raw keyboard access (evdev), so it cannot run in a web page; this is a browser port of its engine (same physics constants, level format and plugins: breakable blocks, high-jump coins, jump pads, speed portals) drawn as a character grid, with all 17 campaign levels. Scores are times: one board for the full campaign and one for each level, and `?board=level-3` starts straight into that level (used by duels). Custom Python plugins, the editor and save slots are not part of the port. `tools/import-terminalformer2.py` regenerates `levels.js` from the repo.
- **Reordering:** in Manual sort you can now drag a folder to the top or bottom edge of another folder to reorder it (the middle of a folder row still moves the item into it), so a list made only of folders can be sorted by dragging.
- **Arcade pages removed:** there is no Arcade launcher, Scoreboard or Duels page any more. A game's leaderboard shows under the game itself.
- **Fixes:** the arcade is just the `games/arcade` folder: `/arcade` no longer renders a launcher page (it redirects to the folder) and every arcade link points at the folder. Game pages no longer crash (502) when an older build left `arcade_scores`/`arcade_duels` tables with a different layout: they are renamed to `*_old_<time>` and recreated. TerminalFormer 2 re-measures its canvas every frame so it can't stay blank when the frame loads at size 0.
- API: `GET /arcade/api/scores`, `GET /arcade/api/scoreboard`, `POST /arcade/<id>/score`.
- Tests: new `tests/test_arcade_scores.py`; version assertions updated.

## 1.2.190 — the arcade

- Games are part of the folder system: open the `games/arcade` folder and click a game's folder to play it. The address stays the real folder path (`/?path=games/arcade/<id>`), and the path bar at the top of the game goes back to `games` and `arcade`. Add `&browse=1` to a game's URL to see its files instead. Old `/arcade/<id>` links redirect there.
- **Events are in the folder system too.** Filed now creates an `events` folder in your files root if there isn't one (and installs the bundled events into it once), and event pages open at `/?path=events` and `/?path=events/<slug>` with a normal `Files / events / <event>` path bar. Event folders hold code, so only superusers and the Admin tab can change `events/`. `FILED_EVENTS_DIR` still overrides the location. Add `&browse=1` to see an event's files.

- New **Arcade** (`/arcade`, linked from the top bar): ten open-source browser games that Filed installs into `games/arcade` the first time it starts: 2048, Blocks, Snake, Minesweeper, Breakout, Paddles, Invaders, Hextris, Sudoku and Road Hopper. They are copies of the original GitHub projects (MIT or GPL-3.0, license files included), not code written for Filed.
- **Games API.** A game is a folder with a small `game.json` (title, entry file, license, source link, controls, thumbnail, ...) next to the game's own files, so you can add more by dropping a folder in. `GET /arcade/api` lists them as JSON. See `ARCADE.md`.
- Games run in a **sandboxed iframe** with no cookies and no access to Filed, load only from Filed itself, and keep high scores and settings per account (**Reset saved data** on each game page). Only superusers and the Admin tab can change `games/arcade`.

## 1.2.189 — multiple pinned messages and default admin powers for alice

- Chat now supports **pinning several messages**. Moderators (any role with the moderation permission), the owner of a chat file and superusers get a **Pin** / **Unpin** action in each message's menu. Pinned messages appear in a **Pinned messages (N)** bar above the transcript; expand it and click an entry to jump to the message, or **Unpin** it there. A chat can hold up to 50 pins; deleting a message removes its pin. New API: `POST /chat/pin` (`path`, `message_id`, `pin=1|0`); `/chat/api` now also returns `pins` and `can_pin`.
- Added **superusers**: accounts named in `FILED_SUPERUSERS` (comma-separated, default `alice`; set it empty to turn the feature off) always have admin powers in the normal site, without visiting the Admin tab. They can delete any chat message, remove or edit custom emoji, edit, rename, move and delete any file or folder (including other users' and hidden files), and write into any folder. The shared root, symbolic links and private-chat membership are not affected, and activity is still logged under the superuser's own name.
- Tests: new `tests/test_chat_pins_and_superuser.py`. The folder-permission performance test now disables the superuser lookup so it keeps counting only the owner query.

## 1.2.188 — events API and the File Hunt event

- Added a modular events system. Drop a folder into `events/` (next to the `filed` package, or set `FILED_EVENTS_DIR`) with an `event.py` and Filed serves it at `/events/<folder>`; no change to Filed itself is needed. See `EVENTS.md`.
- Events get sign-in, CSRF, their own SQLite file, `config.json`, an opens/ends window that admins can change live, and optional timed sessions that lock a player into the file browser (no chat, voice, uploads or edits) with a countdown side panel.
- Typing `/events/<name>` in a text file or chat message links to the event.
- Included event: **File Hunt** (`events/file-hunt/`): find as many files from a handpicked list (`files.txt`) as you can in 5 minutes, one attempt per account, with a leaderboard on the event page.
- Event data is stored in `FILED_EVENTS_DATA` (default `.filed-events` beside the public folder). `FILED_EVENT_ADMINS` lists usernames who administer every event.

## 1.2.185 — About Me no longer cut off under a sona image

- Fixed the profile card clipping a long About Me when a sona image is shown: the card body now scrolls as one piece (sona image, then the text), so everything stays reachable. The About Me text itself no longer has its own inner scrollbar.

## 1.2.184 — chat path suggestions are back

- Restored the live file and folder suggestion popup while typing a path in chat (it had been removed in 1.2.180). Select with the mouse, ArrowUp/ArrowDown, Enter or Tab; Escape dismisses it. Folder suggestions keep the trailing slash so you can keep going; file suggestions add a space.
- It now understands paths with spaces: typing `/My Videos/co` suggests inside `/My Videos/`. The longest typed path is tried first, then shorter ones, so ordinary sentences containing a `/` do not get in the way.
- Suggestions reuse the Hyperlinks path lookup, so hidden files and per-user file access checks are unchanged. Typed paths still link and embed in sent messages exactly as in 1.2.180–1.2.183.

## 1.2.183 — fix sona cropper not opening

- Fixed the Sona image cropper never appearing: Filed's Content-Security-Policy blocks `blob:` images, so the chosen picture could not load. The cropper now reads the file as a data URL.
- Bumped the version so browsers fetch the fixed script instead of the cached 1.2.182 one.

## 1.2.182 — About Me sona image with cropping

- Account → About Me now has a **Sona image** picker: choose any picture (your OC, or anything else) and it is shown at the top of your profile card when someone clicks your name in chat.
- The picker has a built-in cropper: drag the picture to position it, zoom (slider or mouse wheel), rotate (slider or 90° turns), flip, and reset. The square preview is exactly what gets saved, as a 512×512 PNG. Touch dragging works on phones.
- "Skip cropping and upload the original" keeps the file as-is, which is the way to keep an animated GIF (cropping saves a still picture).
- PNG, JPG, GIF and WebP up to 8 MB; **Remove sona** deletes it. Replacing or removing a sona deletes the old file. Other profile settings, the avatar and the About Me text file are unchanged.
- Stored privately under the chat storage folder (`sonas/`) and served through `/chat/sona?id=N` to signed-in chat users only. The profile API returns a `sona_url` field.

## 1.2.181 — chat paths with punctuation in the name

- Fixed paths whose names contain marks such as `!!` or parentheses, e.g. `/folder/yt_vids!! (dont fw this)/`. Punctuation that looks like sentence punctuation no longer stops the path from continuing across spaces.

## 1.2.180 — spaces in chat paths, inline path embeds, no path autocomplete

- Typed Filed paths with spaces now link correctly: `/My Videos/cool clip.mp4 is great` links `/My Videos/cool clip.mp4` and leaves the rest as text. The server picks the longest existing path on the line, so no quoting or escaping is needed. Absolute paths (starting with `/`) may contain spaces; relative paths stay a single word.
- A typed path to an image, video or audio file now shows an inline embed under the link in chat messages. Images load lazily, videos stay a click-to-load placeholder and audio does not preload or autoplay. Folders, other files and About Me profiles still render as plain links. Private chat-file access checks are unchanged.
- Removed the live file and folder suggestion popup that appeared while typing a path in chat. The path lookup endpoint used by the Hyperlinks page is unchanged.
- Removed a stray empty `None` SQLite file that had been packed into the release.

## 1.2.179 — older-browser song details fallback

- Made the song details popup usable in older browser engines by adding a block/float layout fallback behind the modern flex/grid layout.
- Removed reliance on the HTML `hidden` property for the now-playing label; it is also shown/hidden with ordinary inline `display`, which older browsers understand.
- Added Enter/Space/Escape key-code fallbacks for browsers that do not expose `KeyboardEvent.key`. Added legacy event bubbling and text-setting fallbacks for the popup controls.
- Kept same-origin Listen/Open album links and the modern layout unchanged in browsers that support the newer CSS.
- Note: this does not add missing browser platform features. Voice chat, screen sharing, advanced video preloading and some media formats still depend on WebRTC, MediaRecorder, fetch/Promise, and codec support from the browser.


## 1.2.178 — song details in chat

- Clicking a song shown beside someone's name in chat, or beside their name in the Online list, opens a compact Filed-style song details window.
- The window shows the title, artist, album, year, genre and Filed file location, plus album artwork when available.
- Public library tracks provide a direct Listen link and an Open album link. Tracks behind private chat/file access controls show their details and location but do not expose public playback or album URLs.
- The player now shares song metadata and its path with chat presence while playback is active. Pausing or stopping playback clears the status as before.
- Added regression tests for album identity, public-link eligibility, presence metadata and the clickable chat UI.

## 1.2.177 — chat path autocomplete

- Added live Filed file and folder suggestions while typing paths in chat messages. Suggestions reuse the hyperlink path lookup, including hidden-file filtering and per-user file access checks.
- Select a suggestion with the mouse, ArrowUp/ArrowDown, Enter or Tab. Folder suggestions keep the trailing slash so a nested path can be entered; file suggestions add a separating space.
- Kept existing path-link rendering and hyperlink behavior unchanged.

## 1.2.176 — account-only moderation

- Removed IP-based banning from chat moderation. Banning or unbanning an account now affects only that account; it no longer blocks other people who share an address.
- Removed IP-history collection used by moderation. On startup, Filed drops the old `chat_user_ips` and `chat_ip_bans` tables from existing chat databases.
- Kept connection-aware sign-up rate limiting, account bans, account approval and slowmode.

## 1.2.175 — persisted voice diagnostics

- Moved voice diagnostics out of the VC channel UI and into the account's existing Diagnostics page as a timestamped, persistent log.
- Logged voice joins/leaves, participant changes, peer and ICE state transitions, reconnects, network interruptions, microphone/speaker changes, mute changes and screen-share events.
- Added aggregate WebRTC quality snapshots every 30 seconds while a call has peer connections: connected-peer count, average RTT/jitter/packet loss, combined send/receive bitrate, TURN relay count and active remote audio tracks.
- Stored logs in the private chat database, scoped to the signed-in account and voice channel. The log retains up to 1,000 recent entries per account and removes entries older than 30 days.
- Candidate IP addresses, SDP, and device IDs are not stored. The Diagnostics page refreshes the log automatically and uses the active theme.
- Added backend validation, CSRF protection, event rate limiting, metric allowlisting and regression tests for storage isolation and the removal of the VC diagnostics panel.

## 1.2.174 — live voice connection diagnostics

- Added a collapsible **Connection diagnostics** panel to VC. It shows call duration, connected-peer count, average WebRTC round-trip time, TURN relay count, current network estimate, microphone state and selected audio output.
- Added per-peer live WebRTC stats: connection/ICE/signaling state, audio codec, RTT, jitter, packet loss, receive/send bitrate, and direct-versus-TURN route. Values remain unavailable rather than guessed when the browser does not expose a metric.
- Added a timestamped local event timeline for joins, participants joining/leaving, peer state changes, ICE restarts/rebuilds, mute changes, device switches, screen sharing and network changes.
- Added **Copy report** for a user-initiated diagnostic snapshot. No stats are uploaded to the Filed server; candidate IP addresses and raw device IDs are not included.
- Diagnostics poll every 2.5 seconds only while the panel is open and the user is in a call. Styling follows the active theme and adapts to narrow screens.
- Added regression tests for stats fields, candidate-route detection, local-only reporting, event tracking and panel lifecycle.

## 1.2.173 — local-calendar diagnostics day bars

- Fixed the Messages per day chart being offset for viewers outside UTC. Daily message buckets now follow the browser's IANA timezone and run from local midnight to local midnight instead of UTC midnight.
- Applied the same local calendar-day boundaries to the 60-day chart, busiest-day ranking, top-day ranking, per-user active-day counts and streak dates.
- Used timezone-aware date arithmetic so daylight-saving transitions do not create shifted or partial day bars.
- Updated the daily average and first-message date to use inclusive local calendar days, keeping the diagnostic numbers consistent with the chart.
- Added regression tests for the America/Denver UTC-midnight offset, the spring daylight-saving transition, and invalid timezone fallback.


## 1.2.172 — ChatFile backend message delivery

- Fixed ChatFile message delivery at the backend: `/chat/api` now pages directly from the SQLite `chat_messages` table and filters every query by the requested canonical `chat_path`. The JSONL transcript remains a durable mirror, not the source used to decide what appears in the browser.
- Replaced inode/byte-offset polling cursors with database message-ID cursors. Atomic transcript rewrites from edits, deletions or maintenance no longer make the API replay the recent transcript tail to connected users.
- Existing message edits are refreshed from SQLite for the recent visible page without creating new message rows.
- Corrected startup migration so rows from separate ChatFiles are restored only to their own transcripts and foreign-path records are removed from the public `chat/chat.txt` transcript.
- Added regression tests that mix public, private-DM and unrelated-room rows, rewrite the transcript during polling, and verify that the next poll returns only newly inserted database messages.

## 1.2.171 — ChatFile instance isolation and duplicate-render fix

- Fixed a missed lifecycle case: when a ChatFile panel is replaced, its old polling timer and in-flight callbacks could keep running. Since chat code resolves transcript elements by document-wide IDs, a stale DM poll could write into the newly opened ChatFile.
- Added a single active ChatFile instance per page, explicit teardown of the previous poll/typing timers and history observer, and guards on asynchronous callbacks so an old panel cannot update the current transcript.
- Track the initialized ChatFile path, allowing a reused panel element to safely initialize again when its path changes.
- Added DOM-level message-ID checks in addition to in-memory tracking. Existing transcript nodes are reused rather than appended, and duplicate message nodes/orphaned message groups are cleaned up.
- Retained the transcript-rewrite replay handling: edits can refresh the existing message, and history pagination uses the same message-ID guard.
- Added regression coverage for stale ChatFile instances and DOM-level deduplication.

## 1.2.169 — in-call audio device selection

- Added in-call microphone and speaker selectors to the voice channel. Microphone changes replace active WebRTC sender tracks without leaving the call; speaker changes route existing and newly received audio/video through the selected output where the browser supports `setSinkId`.
- Remembered input and output preferences per browser, refreshed device lists on hardware changes, and fall back to the system microphone if a saved device is unavailable.
- Added compact, theme-aware controls for the persistent voice dock.

## 1.2.168 — individual meme text sizing and Aero Glass palette support

- Top and bottom captions now have independent font-size sliders, and every extra text layer has its own size slider. Adjusting one text box no longer changes the others.
- Aero Glass now uses the account's selected theme colors for its glass tints, text, links, borders, controls, tables, overlays and meme creator, while retaining translucent surfaces, blur and glossy highlights.
- In the meme creator you can now click and drag any caption (top, bottom or an extra text layer) directly on the preview to place it anywhere. A dashed outline shows which caption you are about to move, the cursor turns into a grab hand, and it works with a mouse, finger or pen. Captions are kept on the image so they cannot be dragged out of reach.
- Positions are saved as a fraction of the image size, so they stay put when you switch to a different source image. PNG and GIF exports contain only the caption text, never the outline, and animated GIFs keep the moved captions on every frame.
- New "Drag captions on the image" checkbox (turn it off to scroll the page with a finger over the preview) and a "Reset positions" button. Changing an extra text layer's Top/Middle/Bottom setting snaps it back to that spot.
- Applying a creator theme on the account page now carries your custom colors over: adapt them to the new theme (default), keep the exact colors, or start clean.
- Bumped the asset version so browsers load the new meme creator script.

## 1.2.166 — emoji picker layout fix

- Fixed the emoji picker layout. Older chat-page and document-panel rules forced the grid back to a flex row-wrap, so built-in emoji in the Recent tab were stretched into full-width bars and custom emoji tiles were sized by their "Edit image" text. The picker is now a single uniform grid in every chat surface.
- The custom emoji "Edit image" link is now a small pencil badge in the corner of the tile (still labelled "Edit image" for screen readers and tooltips).
- "Load more" and the "No recent reactions yet" message span the full grid width.
- Bumped the asset version so browsers drop the cached stylesheet and chat script.

## 1.2.165 — meme creator GIFs

- The meme creator now opens animated GIFs from the image library or Choose image. The preview animates, captions and extra text layers are drawn on every frame, and the format label and download button switch to GIF.
- Download GIF and Save to Filed export a real animated GIF (loop forever, original frame timing, shared palette, only changed regions stored per frame). Transparent GIFs keep their transparency. Done in the chat editor attaches the GIF to the message.
- Copy image copies the current frame as a PNG, since browsers cannot put animated GIFs on the clipboard.
- All decoding and encoding runs in the browser inside meme-maker.js with no new dependencies. GIFs are scaled to at most 720 px on the long side, up to 600 frames; still images are unchanged.

## 1.2.164 — complete creator-theme coverage

- The chat sound-effect chooser now themes its popup, search field, result rows, names, paths, Preview and Insert controls, including the previously black legacy surfaces.
- Extended active creator/custom palettes across secondary UI: context menus, notification and server-file panels, profile dialogs, soundboard rows, account sound settings, text-editor chrome, book-reader controls, role-file surfaces, diagnostics, progress indicators, table rows and form controls.
- Windows 95 keeps raised/inset controls; Light Mode and Modern use their own palette; Aero Glass extends its translucent treatment to secondary panels and chooser rows.
- Filed Default remains explicitly excluded from the new override layer and keeps the original appearance. Uploaded document contents and media payloads remain unchanged.

## 1.2.163

- Added subtle, theme-aware text shadows to ordinary usernames in opened ChatFiles, online-user lists, and profile headings so names remain legible against brighter creator themes and custom palettes.
- Preserved the animated Root and HaxCat username glow treatments by explicitly excluding those identities.
- Left Filed Default unchanged.
- Added regression tests for all five non-default theme modes and the protected glow/default styles.

## 1.2.162

- Fixed Aero Glass context-menu placement by moving opened item and background menus to the page layer, outside backdrop-blurred tables and panels that were shifting or clipping viewport-fixed menus.
- Preserved the original menu trigger association, accessibility state, outside-click dismissal, and resize repositioning after menus are moved.
- Added a continuous bright glass outline and stronger edge contrast around Aero context-menu windows so all four sides remain visible.
- Added regression coverage for Aero menu portaling, click behavior, resize anchoring, and the full menu outline.

## 1.2.161

- Refined Aero Glass top navigation: the breadcrumb strip stays transparent, while Account and custom hyperlink actions receive consistently sized glass tabs with responsive spacing.
- The inline `.txt` previews shown directly in file listings now follow the selected account theme: Windows 95, Light Mode, Modern, Aero Glass, and custom palettes. Filed Default retains its original preview appearance.
- Added regression coverage for Aero navigation sizing/styling and theme-aware inline text previews.


## 1.2.161
- Adds **Aero Glass**, a translucent blue glass theme inspired by Windows XP/Vista/7 Aero, with glossy window chrome, blurred glass panels, and transparent workspace surfaces.
- Restores the original Filed chat and ChatFile workspace colors when **Filed Default** is selected (or when an account has never customized its theme). New workspace palette overrides apply only to custom/creator themes, so the default chat no longer inherits the theme editor's generic panel colors.
- Custom color palettes continue to theme opened workspaces, and Aero applies throughout account pages, file browsing, chat, ChatFiles, editor chrome, menus, and reader controls.


## 1.2.159
- Extends account themes into opened ChatFiles and standalone chat-file pages, including their toolbars, transcript areas, message surfaces, composer, pickers, and action controls.
- Applies the selected palette to text-editor workspace chrome, file-preview controls, split-pane toolbars, and reader controls without recoloring the actual contents of uploaded documents.
- Adds **Filed Default** as a selectable creator theme alongside Windows 95, Light Mode and Modern. The original Filed look is also shown as selected for accounts that have not customized their theme.
- Keeps the existing Reset to Filed defaults action and all account color editing.

## 1.2.158
- Adds three built-in creator-made account themes: Windows 95, Light Mode and Modern.
- Creator themes save to the signed-in account and apply across authenticated Filed pages; the existing per-color editor remains available for custom palettes.
- Windows 95 gets classic teal/gray colors and beveled controls, Light Mode gets bright high-contrast surfaces, and Modern gets graphite surfaces with restrained system typography and corner treatment.

## 1.2.157
- Corrects the previous incomplete chat-style restoration. The Links UI layer had overridden actual chat profile-name buttons, inline message action labels, the Send button's height, and emoji/search controls.
- Restores the 1.2.146 computed styling for profile usernames (including Root and HaxCat), chat action controls, emoji search, composer, and message action labels without changing the non-chat Links UI.
- Rechecked the embedded ChatFile structure in Chromium against the 1.2.146 stylesheet at 1200px, 800px, 500px, and 390px widths. The tested chat elements now have matching computed styles at all four widths.
- Keeps newer chat functionality and the Meme creator features.

## 1.2.156
- Attempted to restore the original 1.2.146 chat styles, but the browser comparison did not load the local stylesheet and therefore did not detect remaining differences. The missing username and control overrides are fixed in 1.2.157.

## 1.2.155
- Attempted to restore the 1.2.146 chat by replaying a broad set of declarations with `!important`. That changed the original CSS cascade and is corrected in 1.2.156.

## 1.2.154
- Attempted to port the pre-1.2.47 active-file styling onto the newer ChatFile wrapper. That visual port did not match 1.2.146 and is superseded by the 1.2.156 exact-cascade restoration.

## 1.2.148
- One rule for buttons vs links: a real form submit (Save, Log in, Search, Send) is the charcoal box; every other action is a plain underlined link. No more half-button, half-link controls.
- Meme creator: Choose image, Image folder, Refresh, Add text, Download PNG, Copy image, Save to Filed, Remove, and the chat editor's Done and Close all share the same link style and size, and stay lit (not greyed) even before an image is chosen.
- Site-wide: non-submit buttons that were boxed (+ Create, + Create ticket, Play all, chat sound Insert, message-edit Save/Cancel, profile-card action, archive-extract Close) now use the same link style.
- Meme creator image library shows real thumbnails (about 160px wide, taller grid) instead of a tiny strip.
- Saving a finished meme from the Meme creator now always goes to `/memes/images/edited` (created at startup, shared and writable by everyone, kept out of the source-image library). The chat Done button still attaches to the message as before.

## 1.2.147
- Dedicated Links-theme consistency pass: unified type scale, field/button sizing, keyboard focus, divider colors and flat surface treatment across secondary pages and chat utilities.
- Reworked the Meme creator layout into a compact caption/style/export control column, a quiet shared-image strip and a larger preview. Removed the duplicate upload/drop area and simplified the hierarchy.
- Applied the same compact, sharp Links styling to the fullscreen chat Meme creator, including mobile layouts. No feature behavior changed.

## 1.2.146
- Added a working **Add text** control to the Meme creator. Each extra text layer can be edited, positioned at the top/middle/bottom, removed, and is included in PNG and chat exports.
- Polished meme editor controls to use Filed theme colors, compact spacing, square corners, and consistent button/input styling.


## 1.2.145
- The chat Meme creator now opens in a fullscreen workspace that uses the full viewport, handles mobile safe areas, and locks background scrolling while open.
- Added a **Done** button that exports the finished meme, uploads it through the normal chat attachment pipeline, and adds it to the pending message without sending prematurely. Successful attachment closes the editor and focuses the chat composer; failed uploads leave the editor open with an error.
- Set **Anton** as the default meme caption font and load it from Google Fonts with Impact/Arial Black fallbacks.

## 1.2.144
- Fixed the chat Meme creator utility tray closing when interacting with its controls. Clicks inside the editor are now treated as internal panel interactions, including nested controls and canvas/gallery elements; the outside-click dismiss handler only closes it for genuine outside clicks.
- Prevented the temporary programmatic PNG download link from being treated as an outside click that dismisses the Meme creator.


## 1.2.142
- Removed the standalone Meme maker link from the global file-browser top navigation. The direct `/meme` route remains available, but the normal entry point is the Meme button in chat.
- Kept the Meme button directly beside Emoji and Sound effect in the chat action toolbar; it opens the existing meme editor in the same anchored utility tray.
- Added accessible `aria-controls` and live `aria-expanded` state to the chat utility buttons.
- Added a version query to chat and meme-maker scripts so browsers do not keep using a cached pre-embedding version.

## 1.2.140
- Added a shared **meme image library** at `/memes/images`. Filed creates the folder at startup, marks `/memes` and `/memes/images` as shared folders, and makes the image directory writable by every signed-in user.
- The Meme creator now has a searchable thumbnail gallery populated from `/memes/images`, plus an Upload image action and drag/drop. New images are uploaded directly into the shared library, validated by file signature and extension, and selected for the current meme as soon as the upload completes.
- Existing images placed in `/memes/images` through the regular Filed file browser automatically appear in the Meme creator after Refresh. Duplicate names are made unique instead of overwriting an existing image. Symbolic links, hidden files, unsupported formats and oversized direct meme uploads are rejected.
- The ordinary file browser remains available at `/?path=memes%2Fimages`, so users can upload, organize, rename or remove library images using Filed's normal file tools.

## 1.2.139
- Removed codec/backend labels from the video player; encoder details remain in server logs for diagnostics.
- Added stale stream-job cleanup and video-worker failover. A failed ProDesk worker can hand a stream back to Main's CPU encoder. This is video-job failover, not whole-site high availability; the two instances still have separate file roots, accounts and databases.
- Added a built-in Meme creator with local image import/drop, top and bottom captions, font and color controls, PNG download, clipboard copy, and save-to-current-folder.
- Added a Meme maker link to the main file-browser navigation.
- Added built-in Unicode emoji shortcode rendering in chat and text previews. Examples include `:cry:`, `:sob:`, `:heart:`, `:fire:`, `:thumbsup:` and names derived from the emoji library. Uploaded custom emoji shortcodes continue to work.
- Refined the emoji picker layout and search controls.
- Added `push-both-servers.sh`, which uploads the release to the HP ProDesk and Main OptiPlex, backs up both packages, installs sequentially, and restarts both services.

## 1.2.137
- Reduced the encoded startup buffer to 6 seconds and the browser startup buffer to 6 seconds, avoiding the previous 60-second server wait followed by a 30-second client wait. The browser continues to download as much as its media policy allows.
- Capped Auto quality at 720p on high-bandwidth connections to keep the older Quadro K620 responsive; 1080p remains available as a manual choice.
- Made Auto transcoding fail visibly instead of silently switching to Original when stream startup fails. When a `video_worker` is configured, Main no longer quietly starts a CPU transcode locally if that worker cannot be reached; it reports the worker error instead.
- Switched NVENC to the speed-first `p1` preset at the selected output bitrate. The HP still falls back to its own CPU only if the tested hardware encoder fails.
- Added server output-byte reporting so the paused OPFS background download can advance the grey timeline buffer indicator as media bytes arrive, including while playback is paused.

## 1.2.136
- Paused-video background preloading: once a player is paused, Filed streams the entire active media source to the browser's origin-private storage using a high-priority fetch, independent of playback. The player then switches to that local disk-backed copy at the same timestamp, preserving pause state and playback speed. Preload writes are streamed to disk, quota failures leave normal playback untouched, and quality changes/player removal abort and clean up temporary files.

## 1.2.135
- Increased video preloading for both original and transcoded playback. The player requests browser `preload="auto"` and waits for up to 30 seconds of playable media before starting. Transcoded MP4 streams are staged until up to 60 seconds have been encoded, then continue streaming progressively while transcoding proceeds. Short clips are staged in full when they are shorter than the configured buffer. The larger staging buffer is stored on disk, not held in server RAM.

## 1.2.134
- Added **cluster GPU video offloading**. A main Filed node can designate one configured peer as `video_worker`; MP4 quality conversions are then performed by that peer using a tested NVIDIA NVENC or Intel Quick Sync encoder, with the main node securely proxying the stream to the viewer. If the GPU worker is unavailable, the main node falls back to its local FFmpeg CPU encoder. WebM and WAV compatibility conversions remain local.
- Worker source access uses short-lived, peer-IP-restricted URLs and HMAC-signed cluster RPCs. The worker needs FFmpeg plus an accessible hardware encoder; the encoder is probed on first job, so unsupported hardware/driver combinations are not selected.

## 1.2.132
- Added an optional **multi-server node network**. Each Filed instance can be given a node ID, a shared cluster name/secret, and a list of peer URLs in `cluster.json`. Nodes exchange signed heartbeats every 15 seconds, reject unlisted or incorrectly signed peers, and show online/offline status in `/servers` and Admin → Cluster.
- The server switcher links to the other configured Filed instances. Every node must list the other nodes as peers; the same cluster ID and shared secret must be used throughout the network.
- Nodes remain independent Filed installations. Files, accounts, chat history, voice rooms and databases are **not** replicated or shared. The later video-worker feature is an explicit MP4 transcoding offload only; normal requests are not load-balanced and user sessions do not fail over.

### Configure a Filed node network

The default config path is `~/.config/nasdrive/cluster.json` (the path is resolved as the account running the Filed service). Override it with `FILED_CLUSTER_CONFIG=/path/to/cluster.json`. A template is included as `filed/cluster.example.json`.

Generate one secret and put the exact same value in every node's config:

```sh
openssl rand -hex 32
```

Example config for the first node (replace the IDs and URLs; remove peers you do not use):

```json
{
  "enabled": true,
  "cluster_id": "my-filed-network",
  "node_id": "filed-main",
  "node_name": "Main Filed server",
  "node_url": "https://filed-main.example.net",
  "shared_secret": "PASTE_THE_GENERATED_SECRET_HERE",
  "heartbeat_interval_seconds": 15,
  "allow_insecure_http": false,
  "video_worker": "filed-node-2",
  "peers": [
    {"id": "filed-node-2", "name": "Secondary server", "url": "https://filed-node-2.example.net"}
  ]
}
```

On the second node, use its own unique `node_id`, `node_name` and `node_url`, the same `cluster_id` and `shared_secret`, and list the first node under `peers`. Repeat for every node. Use HTTPS URLs reachable from each other node; the reverse proxy must pass POST requests to `/_filed/cluster/heartbeat`. Keep the config private (mode `600`) because it contains the cluster secret; for example, run `chmod 600 ~/.config/nasdrive/cluster.json`. `allow_insecure_http` is an explicit opt-in for a trusted private network only; do not expose that traffic to the public internet.

To enable GPU video offloading, set `video_worker` on the main node to the ID of one of its configured peers (for example, `filed-node-2`). The selected peer must run this release, have FFmpeg available, and expose a working `h264_nvenc` or `h264_qsv` encoder to the Filed service account. MP4 quality conversions are offloaded to that peer; WebM/WAV compatibility conversions and CPU fallback remain local. Do not set `video_worker` on the worker unless you also intend it to offload to another peer.

Once each Filed service is restarted, **Servers** appears in the main navigation. Admin → **Cluster** shows each peer's last heartbeat. Every node should list every other node or it will not receive heartbeats from peers omitted from its own list. Keep the hosts’ clocks synchronized with NTP; signed heartbeat timestamps tolerate at most 90 seconds of clock skew.

Existing `FILED_MIRRORS` is still local-disk replication/failover and is separate from this node network.

## 1.2.131
- **Music plays progressively instead of preloading tracks.** Playlist audio, chat audio attachments, and the compatibility fallback now use `preload="none"`, so audio is not fetched until playback is requested. The player uses one active audio source at a time; the authenticated `/media` endpoint keeps HTTP byte-range support for progressive transfer and seeking.

- Fixed account wallpapers not appearing behind Filed pages. The main `#page` canvas was still painting an opaque theme background over the wallpaper; authenticated pages now make that canvas transparent while retaining their normal foreground panels and controls.

## 1.2.129
- Added **account wallpapers**. Upload a PNG, JPG, GIF or WebP image in Account → Wallpaper (up to 8 MB) and Filed uses it as a cover background across signed-in pages. The chat canvas lets the wallpaper show through behind the existing panels.
- Wallpaper images are stored in the private chat data directory and served only to the signed-in account that uploaded them. Replacing or removing a wallpaper cleans up its previous stored image without changing avatars or other profile settings.

## 1.2.128
- **Select multiple is now inline.** Selection actions appear beside the Select/Done toggle without hiding Create, sorting, upload, or paste controls. The toolbar no longer becomes a sticky blue panel; selected rows use a subtle neutral highlight.
- **Cut and move multiple items.** Cut saves a move clipboard, and Paste/Move here moves the selected files or folders into the current folder. Cut is disabled when any selected item cannot be moved by the current user. Both user and admin file browsers support it; the server prevalidates the batch, rejects collisions and unsafe folder moves, and rolls back filesystem moves if a later item fails.
- Successful Cut/Paste clears the move clipboard; failed moves keep it available for retry. Existing Copy/Paste remains a separate, repeatable copy operation.

## 1.2.127
- Removed the live transcoding/prebuffer percentage and seconds messages from the video overlay. The loading spinner remains visible while the stream is prepared; actual transcoding and status polling continue unchanged.

## 1.2.126
- **Automatic video quality.** The player now starts in Auto mode and picks a suitable 240p–1080p stream from the browser's estimated connection speed, with a 720p fallback when the browser does not expose network information. Repeated buffering can step Auto down one quality level; manual quality selection remains available.
- **Larger video buffers.** Converted streams are staged until up to 20 seconds of media has been encoded before playback begins. The browser is also asked to preload aggressively, and autoplay waits for about 12 seconds of playable data (or the whole remaining clip) before starting. This buffer is written to the stream cache rather than held in server RAM.
- Chat videos still load only after clicking their Load button; once loaded, they use the same automatic quality and buffering behavior.

## 1.2.125
- **Voice chat stays connected while browsing Filed.** While a call is active, internal page links load the next page without replacing the browser document, so the existing voice panel, microphone stream and WebRTC peer connections keep running instead of disconnecting and reconnecting on every page change. Ordinary browsing when not in a call keeps Filed's normal full-page navigation.
- Browser back/forward navigation is supported. Downloads, external links, normal form submissions, dirty text-editor pages and active uploads keep their regular browser navigation behavior.
- When navigating away from a joined voice-channel page, its panel is promoted to the persistent dock and remains usable. Opening a different voice-channel page still performs a normal navigation so the selected room can initialize cleanly.

## 1.2.124
- The voice-channel roster now shows each member's **display name** (when they enabled one; hover shows the username), their **name color** (custom color or first role color, with the root and HaxCat special styles kept) and their **role badges** with icons, matching chat's online list.
- The same display name is used in connection notes and shared-screen labels.

## 1.2.123
Voice-channel reliability ("it randomly cuts out in VC").
- **A late heartbeat no longer drops a working call.** Peers who briefly vanish from the member list (throttled background tab, slow server) are kept for 25 s while their audio is connected, instead of being hung up on immediately. The presence lease is now 90 s (was 45 s), and signal polling also renews presence.
- **No more ghost members.** State polls, mute/unmute, screen-share flags and the clickable `mute`/`unmute` files only renew someone who is still in the room; they can no longer re-create a member who left. If the server really did forget you (long outage) the client re-joins automatically.
- **Calls that never connected are retried.** A connection stuck in "connecting" with no error (lost offer, stuck ICE) is now rebuilt automatically with growing delays; after two failed rebuilds on a network without TURN the note points at `FILED_ICE_SERVERS`.
- **Screen-share audio no longer replaces someone's voice.** Each remote stream gets its own audio element, and stopped streams are removed.
- **Page navigation is safer.** Resuming after a page change keeps your mute state (it used to unmute you), retries the join on network errors, and works on iOS/back-forward cache (`pagehide`). Signals are tagged per connection, so leftovers aimed at a rebuilt connection are dropped, and a peer that rebuilt makes you rebuild too instead of failing on a changed DTLS identity.
- Hangups always get through, even right after the sender left. Signal rate limit raised from 240 to 600 per minute. A signal that keeps failing is dropped after three tries and the connection is rebuilt. Blocked remote audio resumes on any click, key press or touch. The Join button no longer runs as a "resume".
- STUN-only calling still cannot connect through every NAT; configure a TURN server for those networks.

## 1.2.122
- Filed now reads the tags embedded in audio files and builds playlists and a library from them. Supported: MP3 (ID3v2.2/2.3/2.4 and ID3v1), FLAC, Ogg Vorbis/Opus, and M4A/MP4/AAC. The readers are standard-library only; nothing new to install. Files are never modified.
- **Playlist folders** show each song's tag title instead of its filename, with `Artist · Album` underneath, and fall back to the filename when there are no tags. If every song in a folder has a track number, that folder plays in disc/track order; otherwise the saved folder order is kept.
- **Cover art:** embedded covers (ID3 `APIC`, FLAC/Ogg pictures, MP4 `covr`) appear next to the now-playing title, in the browser/lock-screen media controls, and in the library. Only real JPEG/PNG/GIF/WebP images are ever served, judged by their bytes, not by what the tag claims.
- **Library** (new top-bar link, `/library`): every song on the server grouped by artist and album, with year, genre and song count. Open an album to play it in the same player. Search by title, artist, album or genre. Compilations with no album-artist tag are grouped under "Various artists"; songs without an album tag are grouped by the folder they sit in. Private chats, chat files, `chat/` and `logs/` are left out.
- Tags are read once and cached in a new `audio_tag_cache` table (created automatically), keyed by path, size and modification time, so a changed file is re-read and everything else is instant. The cache follows renames/moves and is cleared on delete. When a large library is opened for the first time the page reads tags for a few seconds at a time and refreshes itself until finished.
- Separate from the 1.2.121 file/folder tags, which are still your own labels.

## 1.2.121
- Added **tags** for files and folders. Open an item's actions menu and use the **Tags** box to type labels separated by commas (for example `work, important`); Save replaces the item's tag list and an empty box clears it. Tags appear next to the name in the same bracketed label style as the existing Playlist/Books labels.
- Up to 8 tags per item, 24 characters each, duplicates ignored without regard to case. A leading `#` is accepted and dropped.
- Works in both the regular file browser (for items you can edit) and the admin file manager. Tag changes are written to the activity log as `CHANGE_TAGS`.
- Tags follow their item when it is renamed or moved (including everything inside a moved folder) and are removed when it is deleted. Stored in a new `file_tags` table that is created automatically on startup, so existing data needs no migration.

## 1.2.120
- Combined file sorting with the existing file operations toolbar in both the regular file browser and admin file manager. There is now one unified toolbar instead of a separate sort strip.
- Tightened spacing, button sizing, upload form layout, and group dividers so Create, Select, Sort, Paste, and Upload controls take less space while keeping the upload methods available.
- The read-only file browser also keeps Select and Sort together in the same toolbar.

## 1.2.119
- Rebuilt the EPUB reading experience with EPUB navigation/TOC labels, cross-chapter search, saved reading position and progress slider, reading themes, font choices, font size, line spacing, reading width, fullscreen, and keyboard shortcuts.
- Improved the PDF reader controls around the browser's native PDF viewer: page navigation, first/previous/next/go, fit-width/fit-page/auto and custom zoom, fullscreen, open separately, and download. The native viewer remains available for text selection, search, outline, and printing, with server-side byte-range support for large PDFs.
- Save reading position when leaving or backgrounding the reader, and restore the last page/chapter and scroll position per account.
- Improved EPUB chapter labels by using EPUB 3 navigation or EPUB 2 NCX titles, falling back to chapter headings when no TOC is present.

## 1.2.118
- Changed the existing top-of-page navigation indicator into a single solid blue line (`#9bbcff`). The color is applied directly to the existing loader element and inline in the page markup; its animated child is disabled so it cannot flash a different color. No second loader or bar is added.

## 1.2.117
- Corrected the existing top-of-page navigation loading indicator to use fixed link blue (`#9bbcff`) instead of the account theme color. The existing indicator is reused; no second bar is added.
- Added **Book folders** to the shared **Mark as** menu in regular and admin file browsers. Marked folders list PDF and EPUB books in a library view without moving or converting the original files.
- Added a native in-app PDF reader using the browser's built-in PDF viewer, with page navigation and saved page position. Added an EPUB reader with chapter navigation, sanitized chapter rendering, in-book images/styles, and saved chapter/scroll position.
- Book reading positions are saved per account on the server, follow books when files/folders are moved or renamed, and are cleaned up when books are deleted.
- Added a thin top-of-page navigation loading indicator in the account's link blue.
- Keeps **Mark as** as a normal context-menu button whose folder-type actions stay hidden until opened, and keeps the redundant “VIDEO SHOW” label removed.

## 1.2.114

- Added TV-show style **video media folders**. Mark a folder as a show, mark its direct child folders as numbered seasons, and browse season groupings from the show page.
- Added per-account episode watch progress stored in Filed's chat database. Playback resumes on other devices, show and season pages show watched status and progress, completed episodes are tracked, and progress follows files when they are renamed or moved.
- The video player's previous/next controls follow a show's episode order across season boundaries, including when an episode ends a season.
- Grouped folder type actions under **Mark as** in both regular and admin file context menus. Playlist, video media, and season folder markers remain mutually exclusive where appropriate.
- Bumped the static asset version so browsers load the new video player and folder styling.

## 1.2.113
- Fix ZIP extraction for archives whose local-header and central-directory UTF-8 filename flags disagree. Filed verifies that both headers contain the same filename bytes, decodes Unicode names consistently, and still rejects real header-name mismatches.


## 1.2.112
- Keep ZIP extraction progress in an in-page overlay rather than navigating to a separate progress page. The current browser tab remains in place until extraction completes, then opens the extracted folder.
- Return clear JSON errors to the overlay instead of replacing the file browser with an error page.
- Accept normal desktop ZIP entries such as `./folder/file.txt`, `.DS_Store`, and other dotfiles while still rejecting absolute paths, `..` traversal, symlinks, and special files.

## 1.2.111
- Set upload, chat upload, ZIP extraction, and media-stream loading bars to the account's link color (`--theme-link`) instead of the general accent color, so progress indicators match Filed's link blue and custom link-color settings.

## 1.2.110
- Fix dragging items into folders: every writable folder row is now highlighted as a full-width drop target, not only a narrow center band. Dropping anywhere on the folder row moves the item into that folder; file rows keep their before/after reorder behavior in Manual sort.
- Separate move dragging from manual ordering, so moving items into folders continues to work when the file browser is sorted by Modified. Applied to the regular and admin file managers.

## 1.2.109
- Expand video playback compatibility across AVI, MKV, MOV, WMV, FLV, MPEG, 3GP/3G2, OGV/OGM, MTS/M2TS, VOB, ASF, DIVX, F4V, MXF, RealMedia and other common containers.
- Detect video MIME types consistently, including extensions missing from Python's MIME database. When a browser cannot play the source container or codec, the player automatically asks the server's FFmpeg converter for a browser-friendly MP4 stream. MP4 sources retain the WebM compatibility fallback when MP4 itself is unsupported.
- Carry the original video MIME type through standalone previews, chat attachments and text-document video embeds, while preserving the 1.2.108 filename drag-and-drop fix.

## 1.2.108
- Fix dragging files into folders: filename links no longer start a browser-native link drag that overrides Filed's row-move drag. Dragging a filename now carries the file's internal path, while a normal click still opens it. Applied to both the regular file browser and admin file manager.

## 1.2.107
- File and folder picker uploads in both the regular browser and admin file manager now run in a separate upload window, so navigating to another folder or another Filed page does not cancel the transfer. The upload window shows its own progress and must remain open until completion.
- If a browser blocks the upload window, Filed now clearly asks the user to allow pop-ups instead of silently starting a page-bound upload that would be cancelled by navigation. The legacy fallback remains for drag-and-drop uploads in browsers that block pop-ups for drop events.

## 1.2.106
- Add live ZIP extraction progress in the regular and admin file browsers. Shows a progress bar, processed item and byte counts, the current entry, and an error if extraction fails; automatically opens the extracted folder when complete.
- Run extraction in a background job so the browser can poll progress without waiting for the full archive to finish.

## 1.2.105
- Fix ZIP extraction and other file-menu actions being sent into the hidden playlist-player iframe while music is playing. Menu actions now submit in the visible page so the extracted folder and any errors are shown normally.

## 1.2.104
- Add an **Unzip** action to ZIP files' context menus in both the regular file browser and admin file manager. Extracts into a new sibling folder named after the archive.
- Admin extraction uses the admin session and preserves the destination folder's ownership for the extracted files.

## 1.2.103
- Add native ZIP extraction from a ZIP file's actions menu. Extracts into a new sibling folder named after the archive.
- Harden ZIP extraction with entry-count and uncompressed-size limits, streamed size checks, and cleanup on failure.

## 1.2.102
- **Music keeps playing while you browse.** When a playlist is playing and you follow a link or submit a form, the playlist page stays alive and the next page opens in a full-screen frame above it. A bottom bar shows the track with Previous, Play/Pause, Next, a seek bar, Playlist and Close; the address bar and tab title follow the framed page.
- **Now listening in chat.** The song you are playing appears next to your name in the online list and on your latest chat message, and clears when you pause or stop.
- The playlist tag now uses exactly the same styling as the voice-channel tag.

## 1.2.101
- **Selection is now a tool, not a permanent column.** The file list is back to its normal layout; there are no checkboxes until you press **Select** (above the list). While selecting, a sticky bar shows the count with Select all/none, **Copy**, Clear and Done. Click anywhere on a row to toggle it (links, drag-and-drop and the row menu are paused), Shift+click selects a range, Ctrl/Cmd+A selects everything, Esc leaves the tool. Copying leaves Select mode and offers **Paste here** as before (up to 100 items; same validation and rollback). Works in both the file browser and the admin file manager.
- **File operations bar restructured** into groups: Create | Select | Paste on the first row, Upload (files, folder, URL) on the second. **Select** now lives in this bar (also in read-only folders, where it is the only item). While selecting, the bar turns into a sticky selection bar and hides the Create/Upload groups.
- Operations bar alignment pass: the three upload forms sit in an aligned grid (stacking on small screens), the sort row is sized identically on the user and admin pages, and the playlist folder marker is now plain muted `[Playlist]` text, styled like the voice-channel marker.
- Fixed the layout break from 1.2.100: the added checkbox column had become the first table column, so the Name column lost its width rules.
- **Playlist player rebuilt.** Seek bar with elapsed/total time, Previous/Play/Next, Repeat Off/All/One, Shuffle, mute and volume, a filterable numbered track list with sub-folder labels, auto-scroll to the current track, auto-skip of unplayable files, keyboard shortcuts (Space/K, left/right arrows to seek 5 s, N, P) while the player has focus, and lock-screen/media-key controls. Volume, repeat, shuffle and the last track and position are remembered per playlist folder in the browser.

## 1.2.100
- Any writable regular folder can be marked or unmarked as a **Playlist folder** from its context menu. Opening a marked folder shows a music queue that scans supported audio files recursively in the saved folder order, with Play/Pause, Previous/Next, seek and volume controls, automatic next-track playback, Repeat Off/All/One, and Shuffle. Playlist state is stored in a hidden folder marker and stays with the folder when copied or moved.
- The file browser and admin file manager support selecting multiple copyable files and folders with row checkboxes or Select all. **Copy selected** stores up to 100 items in the browser clipboard; **Paste here** copies the whole selection as one validated batch. Conflicts, duplicate names, unsafe links/special files and folders containing chat/privacy-managed content are rejected before copying; an unexpected copy failure rolls back the partial batch.

## 1.2.99
- The HaxCat account now has its own animated dark-to-light purple username shimmer and soft purple glow in chat messages, the online list, user profiles and voice-channel roster. The styling follows the account username, not a display name, and does not grant or change any role.

## 1.2.98
- Voice-channel signaling is now acknowledged after the browser processes it instead of being deleted on fetch. Retried signal posts use recipient-scoped idempotency keys, preventing duplicates after lost responses and preventing collisions between different peers.
- Voice peers automatically retry signaling, queue ICE candidates until their matching description is delivered, restart failed ICE connections, and rebuild connections after repeated failures. Polling backs off during server/network errors and resumes promptly after the browser wakes or the network returns.
- Presence leases tolerate browser background throttling, and microphone-device removal triggers automatic track reacquisition and replacement for connected peers. Existing configured ICE servers remain supported; no TURN service or port-forwarding requirement was added.
- Reliability behavior is covered by server/client regression tests; real-world call quality still depends on peer network paths and browser/device support.

## 1.2.97
- Text-file editing now has a live side-by-side preview. Embedded images and videos update as the text changes, without saving first; videos retain the click-to-load player. Admin and regular editors use their matching protected media endpoints.
- Removed the border/outline from embedded text-file images.

## 1.2.96
- Custom emoji images can now be replaced from the chat emoji picker without changing the shortcode or emoji ID, so existing messages and reactions keep using the updated image. The original uploader can edit their own emoji; chat moderators can edit any custom emoji. Image replacement is validated and cache-busted for chat and text-file previews.

## 1.2.95
- Text-file media previews now try paths relative to the text file first, then fall back to the Filed root. Markdown image sizing suffixes therefore work with both document-local paths and root-relative paths such as `![Filed File](dev/filed/filed-file.png){width=320px height=180px}`.

## 1.2.94

- Text-file previews embed local image and video paths, including paths relative to the text file or rooted at the Filed file tree. Images render inline; videos use the click-to-load custom player used by chat, including MP4 compatibility transcoding where available.
- Set the displayed size of any embedded image or video directly in the text file with `{width=640px height=360px}` after the path or Markdown-style image, for example `diagram.png {width=320px height=200px}` or `![diagram](diagram.png){width=50%}`. Supported units are `px`, `%`, `vw`, `vh`, `rem` and `em`; bare numbers mean pixels. Dimensions are capped to the available preview area, and arbitrary CSS is not accepted.
- External URLs and unsafe paths are not embedded. Copy text continues to copy the original `.txt` contents rather than rendered media.

## 1.2.93

- Merged the Site Icons feature from 1.2.88 into the newer 1.2.92 release: admins can upload or remove the Filed logo shown in the top bar and the browser-tab icon. PNG, ICO, JPEG, GIF and WebP images up to 2 MB are validated by file content and stored outside the shared file tree. Cache-busted URLs make icon changes update without relying on browser-cache expiry.
- Preserves the 1.2.92 account approval, account revocation/deletion, Diagnostics/activity dashboard, and the newer chat/video/player and upload fixes.

## 1.2.92

- **The Storage tab is now Diagnostics** (`/diagnostics`, and `/admin/diagnostics` for admin sessions; the old `/storage` and `/admin/storage` addresses still work). The top-bar link reads "Diagnostics: <total size>". Everything from the storage page is still there: total used, files, folders, users, largest folders and storage by user.
- **New activity section**, built only from when messages were sent (all chats, counts and times only, never message text): messages, people, who is online now, the busiest hour, a 24-hour "most likely online" chart, a day-by-hour week grid, a 60-day message chart, a People table (messages, estimated time online, sessions, peak hour, last active) and fun stats (busiest day, night owl, early bird, chattiest, longest streak, longest session, wordiest, most files shared, most replies, longest silence). Hours are shown in each viewer's own time zone.
- Time online is an estimate: someone counts as online while their messages arrive less than 30 minutes apart, plus five minutes of padding for each session. The activity report is cached for 30 seconds.
- **Account approval and deletion.** New sign-ups now wait for the admin: the person picks a username and password, but cannot log in (and gets no access to files or chat) until you press Approve on the admin Users page. Existing accounts keep their access, and any of them can be revoked, which logs that person out at once. The Users page also has Delete account (permanent; messages and files are kept) and a sign-up setting: approval required (default), nobody can sign up, or open to everyone. At most 50 requests can wait at a time.
- The Diagnostics page is now a full-screen dashboard: a stats strip across the top, then storage and people tables, activity charts and the fun stats side by side in three columns on wide screens (two on medium, one on phones).

## 1.2.91

- Removed the small note and instruction blurbs across the site: the video player's keyboard-shortcut list, the editor's markdown/emoji hint, the explanation paragraphs on the admin role, slow-mode and ban pages, the upload window's instruction lines, and the sound picker's "try again / add files" hints. Status messages, errors and empty-state labels are unchanged.

## 1.2.90

- **Chat videos only load when you click them.** A video in chat is now a plain placeholder (file name, "click to load video") with no network request. The player is built, and the video starts, only after you click it. Nothing is fetched or buffered for videos you scroll past, including the compatibility transcode for browsers that cannot play MP4. A video you already loaded stays loaded (and keeps playing) when the chat refreshes after you send a message.
- **Fixed video sound playing at random when sending a message.** Sending a message re-renders the whole transcript, and the old video players were removed from the page without being stopped, so a video you had played kept making sound in the background and its keyboard shortcuts stayed active. Removed players are now paused, unloaded and fully released (timers, key handlers, wake lock, any running transcode), and a player that is merely moved is left alone.
- Space, K, M and the other player shortcuts now act only on the chat video you last clicked or played, instead of on every loaded video at once. Media keys are claimed only by the video that is actually playing.
- **One core design.** The video player's toasts, menus and "Up next" actions, the small chat buttons (reply cancel, remove attachment) and the storage page now follow the homepage look: Arial, underlined links instead of filled boxes, hairline rules instead of cards, square corners and no drop shadows anywhere.

## 1.2.89

- Made the topbar storage indicator a link for every signed-in user. The storage breakdown page is now available to all signed-in accounts.
- Fixed the admin storage report API: admin requests now stay under `/admin`, matching the admin session cookie path, so the browser no longer gets a permanent authorization error.
- Removed the explanatory helper paragraphs, manual rescan button, and verbose load-error text from the storage page.



## 1.2.88

- Added admin-managed Site Icons: a Filed logo for the top bar and a browser-tab favicon, with upload/removal support for PNG, ICO, JPEG, GIF and WebP.

- Fixed chat video playback so chat attachments no longer inherit a muted setting from standalone previews. Chat-player volume and mute preferences are stored separately, and a delayed compatibility transcode no longer silently falls back to muted playback when a browser blocks an asynchronous start.
- Fixed chat video sizing by keeping embedded players inside their responsive 16:9, 480px-wide / 270px-high layout instead of allowing intrinsic video dimensions to override the embed cap.
- Added an admin-only **Storage analysis** page, opened from the topbar Storage indicator. It shows the largest folders (recursive sizes) and the accounts / shared / system / unassigned owners using the most storage, with file counts and usage bars. The detailed report is generated by the existing background inventory worker and can be rescanned on demand.

## 1.2.87

- Added timed global chat slowmode controls to the admin dashboard. Admins can set the message interval and automatic expiry, or turn it off immediately.

## 1.2.86

- Added a compact **Storage** indicator to the Filed topbar. It shows the total logical size of regular files in the shared Filed storage, with the file count in its tooltip.
- Storage totals are calculated in a background worker, refreshed after Filed file operations and every five minutes for changes made outside Filed. The topbar polls a small authenticated JSON endpoint, so opening folders does not trigger a full storage scan.

## 1.2.85

- Added on-demand WAV compatibility conversion for chat audio attachments when the browser reports that it cannot play the original MIME type or raises a playback error. Converted PCM WAV files are cached and served only after the job completes through the authenticated chat-media routes; original uploads are unchanged.
- HTML documents (`.html` / `.htm`) now open in a dedicated raw HTML preview, isolated in a sandboxed iframe with scripts, forms, embedded frames, and connections disabled. Preview size is capped at 16 MiB.
- Added **Upload from URL** to writable file-browser folders and the admin file manager. Imports accept public HTTP(S) URLs on standard ports, check redirects, reject private/local/reserved network destinations, pin connections to verified public DNS answers, and stream to a size-limited staging file before committing it with normal ownership and activity tracking (1 GiB default cap; configurable with `FILED_REMOTE_UPLOAD_MAX_BYTES`).

## 1.2.84

- Chat video attachments now start paused and only play after the user presses Play, regardless of the saved autoplay preference. Standalone video previews keep their existing autoplay setting.

## 1.2.84

- Chat video attachments now use Filed's custom video player, including its playback controls, settings, keyboard shortcuts, resume support and fullscreen controls.
- Browsers that report no MP4 playback support automatically request a cached WebM compatibility copy (VP8 video + Vorbis audio). MP4 decode errors also trigger the fallback; the uploaded original is never changed.
- Added **WebM compatibility** to the player's quality menu for manual conversion. Converted files are served through the same authenticated stream routes and can be seeked after conversion finishes.

## 1.2.82

- The video player's loading indicator is now the site's tab icon (`/favicon.png`, including a custom one) spinning.
- Browser tabs for the file browser, its error pages and untitled share links now read **Filed** instead of **Files**; the admin file manager reads **Filed admin**.

## 1.2.81

- **New video player.** Overlay controls that auto-hide, click-to-play, a draggable timeline with buffered display and hover time, playback speed, volume, picture-in-picture, fullscreen, and keyboard shortcuts (Space/K, J/L, arrows, M, F, I, `<` `>`, 0-9, N/P).
- **Hands-free playback.** Videos autoplay (muted if the browser blocks sound), resume where you left off, show an Up next countdown and continue to the next video in the folder in the same order as the file list, keep the screen awake, and respond to media keys and lock-screen controls.
- **Smarter quality.** If the browser cannot play the original format, the player switches to a streamed copy automatically; repeated buffering drops to 720p with a one-click way back. Seeking inside an already-transcoded range no longer restarts FFmpeg.
- Bumped the asset version so browsers drop the cached player script.

## 1.2.80

- Added **Account → Notification sounds**: pick any `/memes/sounds` file as your new-message sound and your ping sound. Bumped the asset version so browsers drop the cached `chat.js`.

## 1.2.79

- **Spam-role slowmode.** Accounts assigned a role named `Spam` can send one chat message every 3 seconds. The check is enforced atomically on the server and applies across tabs and devices.
- **Account bans.** Admin → Users → Ban logs out the selected account and prevents that account from logging in until it is unbanned.
- **Proxy-aware sign-up rate limiting.** Filed uses the direct connection address, and only honors `X-Forwarded-For` when the connecting peer is trusted. Loopback proxies are trusted by default; add other proxy IPs/CIDRs with `FILED_TRUSTED_PROXIES` (comma-separated). Do not list proxies that are not under your control.
- **Admin moderation.** Admin has **Users** and **Messages** pages. Users lists every chat account with Ban/Unban; banning logs out that account and prevents future logins. Messages lists the latest 100 messages from each chat file with Delete and Ban user actions.
- **Log out is the rightmost top-bar button**, after Split view.
- **Removed instruction blurbs** from the split view pane labels and the Account, Sound effects, Create hyperlink, Folder owners, role files and chat sound picker pages.

## 1.2.78

- **Pasting an image in chat attaches it once.** Browsers expose a pasted screenshot through both `clipboard.files` and `clipboard.items`, and the two copies were treated as different files. The composer now reads `files` first and only falls back to `items` when `files` is empty, and duplicate detection no longer depends on the modified time.

## 1.2.77

- **Much faster, especially on slow links.** Pages, CSS, JavaScript and JSON are gzip-compressed (the stylesheet drops from 231 KB to about 38 KB and the emoji list from 363 KB to about 43 KB). Static assets are cached in memory, pre-compressed once, and get versioned URLs (`?v=1.2.78`) with a one-year `immutable` cache, so after the first visit a page load re-downloads only the HTML. Previously every asset was re-sent in full on every page because it carried both `no-store` and `no-cache`.
- Downloads use zero-copy `sendfile`, send `ETag` / `Last-Modified` and answer `304 Not Modified` (login is still checked on every request); text files are gzip-compressed on the fly. Range requests/seeking are unchanged.
- Folder sizes in listings are cached for 20 s (and cleared on any file change) instead of walking every subfolder on every page view. Login sessions are verified once per 3 s per browser instead of with two SQLite queries per request. SQLite runs in WAL mode with `synchronous=NORMAL` (`FILED_SQLITE_FAST=0` turns this off). TCP_NODELAY, a 256-deep accept queue and 5-minute idle timeouts on keep-alive connections.
- **Multi-drive mirroring (RAID 1 style).** Set `FILED_MIRRORS` to one or more directories (separate several with `:`), e.g. `FILED_MIRRORS=/home/servernas/filed`. Every drive gets a full copy of the shared files, chat (database copied with SQLite's online backup), tickets, site assets, activity log and the two password files, under `<dir>/public`, `chat`, `tickets`, `site`, `manifest`, `config`. Changes reach the mirrors within about a second and a full comparison runs every `FILED_MIRROR_INTERVAL` seconds (default 120). If the main drive is missing or stale at start-up, Filed serves from the mirror holding the newest data, and the old drive is brought back up to date when it returns. A sweep that would delete most of a replica is refused, so an unmounted drive can never wipe the copies. Watch `journalctl -u filed` for "Filed mirror:" lines.

## 1.2.76

- **Plain HTTP now works out of the box.** The HTTP listener added in 1.2.74 is on by default at `http://<server>:8081` (all interfaces), so clients can connect without editing the service file. `FILED_HTTP_PORT=<port>` moves it, `FILED_HTTP_PORT=off` disables it, and `FILED_HTTP_HOST` picks the bind address. If the port is busy or invalid it logs a warning and the main site still starts. Check the first lines of `journalctl -u filed` for "Filed also listening on plain http://...". The main listener on 127.0.0.1:8080 is unchanged and is meant to sit behind your HTTPS proxy. HTTP is unencrypted: keep port 8081 on a trusted LAN/VPN.
- **PDF attachments no longer break chat.** A PDF's viewer was taller than the attachment box it sat in, so it painted over the messages after it. PDFs now get a box that grows with the viewer (max 640px wide, 420px tall, never more than 70% of the window).
- **Consistent flat UI.** Every `border-radius` in the stylesheets is now 0 (including avatars and status dots, which are square), and the last boxed buttons (`+ Create`, `Upload`, `Send`, the `...` menu, admin and account form buttons, the file picker button) are link-style like the rest of the interface. The Theme "button background" colour no longer shows because there are no filled buttons; link colour follows your theme's link colour.
- A built-in favicon is served when none is supplied, which removes a 404 on every page load.

## 1.2.74

- Added an optional plain-HTTP listener so clients can connect over `http://`. Set `FILED_HTTP_PORT` (for example `8081`) to enable it; `FILED_HTTP_HOST` chooses the bind address (default `0.0.0.0`). It runs alongside the normal listener, serves the same site and accounts, and is off unless the port is set.
- On the HTTP listener, login cookies are issued without the `Secure` attribute (browsers and HTTP clients never return `Secure` cookies over `http://`), and generated share links use `http://`. The normal listener is unchanged.
- HTTP is unencrypted: passwords and session cookies travel in clear text, so use it only on a trusted LAN or VPN. Browser features that need a secure context (microphone, screen share, desktop notifications) will not work from non-localhost `http://` pages.

## 1.2.73

- Removed in-site mention and private-chat notification popups and the chat Mentions tray.
- Kept optional native browser/desktop alerts and chat message sounds. When desktop alerts are unavailable, notifications are silently skipped instead of appearing as in-site popups.

## 1.2.72

- The hyperlink editor now suggests visible Filed files and folders as you type, including paths inside the folder already entered. Suggestions are limited to the current directory and respect private-chat access.
- Added **Split view** to the top bar. It opens two authenticated Filed panes: the page you were using on the left and a fresh homepage on the right. Each pane navigates independently; the split link is hidden inside panes to prevent nested split views.
- Chat no longer formats `*single asterisks*` or `_single underscores_` as italics. Bold, strike, code, links, quotes, headings and lists remain available.

## 1.2.71

- The **Create hyperlink** link is now always the leftmost link in the top bar, ahead of your custom links and the built-in ones.

## 1.2.70

- Added custom top-bar hyperlinks. Every page's top bar (next to Sounds, Account and Admin) has a **Create hyperlink** link. It opens a page where you name a link and point it at a file path, a folder path (for example `/memes/sounds`) or a web address. Your links appear in the top bar on every page and follow your account. Up to 12 per account; remove them on the same page.
- The top bar on file previews, the text editor and chat files shows the full path as links: every folder in the path opens that folder.
- Markdown in chat messages: `**bold**`, `*italic*` / `_italic_`, `~~strike~~`, `` `code` ``, fenced code blocks, `> quotes`, `# headings`, `- lists` and `[text](https://link)` / `[text](/file/path)` links. Mentions, emoji, sounds and bare links keep working. File previews are not Markdown-rendered.

## 1.2.68

- Added display name switching. On the Account page, set a display name (1-32 characters) and switch it on or off; the saved name is kept while it is off.
- The display name replaces the username in chat messages, replies, the Online list, typing indicators, mention notifications and profile cards. @mentions still use the username, and mention suggestions match either name.
- A display name cannot match another account's username or active display name.

## 1.2.67

- Chat message headers and the Online list keep usernames at their full natural width; only role-tag groups shrink and truncate with an ellipsis when space runs out.
- Role tags in user profile / About Me cards are not truncated. They wrap onto additional lines so every assigned role remains visible.
- Full role names remain available through the role group's hover title.

## 1.2.65

- Fixed the queued chat-attachment preview so it clears and hides after a successful send or when the last queued file is removed.
- Chat attachment name links now trigger a direct download instead of opening a second tab, and downloads use the original uploaded filename and recorded MIME type.
- Kept inline image, video, audio, and PDF previews, and left normal Filed file-manager downloads unchanged.

## 1.2.64

- Chat messages can now include up to 20 attachments. The composer accepts multi-select, paste, and drag-and-drop batches, uploads files in sequence, lets users remove queued attachments, and renders every attachment in the sent message.
- Added per-message attachment records while preserving compatibility with existing single-attachment messages.
- Added a dedicated × button to cancel a pending reply without using a chat command.


## 1.2.62

- Fixed account color customization overriding chat username colors. The global button palette no longer targets clickable chat usernames, preserving custom account colors, role colors, and the Root username gradient/glow while continuing to theme ordinary buttons.

## 1.2.61

- Added a full account-level Color customization editor with 31 editable colors grouped by page/panels, text/links, controls/borders, chat/status, and other surfaces.
- Color changes preview live and can be saved or reset to Filed defaults.
- Theme colors are stored per account and follow that account across devices and authenticated Filed pages.
- Applied the editable palette to the file browser, chat, account pages, Admin, voice controls, notifications, status indicators, and drag/drop targets without changing layout.

## 1.2.60

- Keep ChatFile pinned to the bottom when image attachments finish loading, without overriding manual upward scrolling.

## 1.2.59

- Mention autocomplete now includes all accounts that can access the current ChatFile, not just users currently online. Offline recipients are labeled and their mentions are queued as persistent notifications for their next Filed visit.
- Added `@all` and `@everyone` broadcast mentions. They notify every other account in the current chat's audience; private ChatFiles are restricted to their owner and current members.
- Broadcast mentions are limited to one per sender every five minutes to prevent accidental notification spam. New-device notification bootstrap surfaces recent unread pings from the last 30 days.

## 1.2.58

- Fixed chat drag-and-drop attachments by handling drops across the entire composer, not only the message textarea.
- Added cross-browser dropped-file extraction from both `DataTransfer.files` and `DataTransfer.items`.
- Added `dragenter` handling and stops chat attachment drops from reaching the page-level folder uploader.
- Kept clipboard image paste and Filed server-file drag attachments intact.

## 1.2.57

- Fixed chat clipboard image pasting. The chat composer is now initialized before paste listeners are registered, and clipboard extraction checks both `clipboard.files` and image-bearing `clipboard.items` instead of skipping one source when the other is present.
- Handles copied PNG/JPEG/GIF/WebP/BMP screenshots without filenames, de-duplicates browser-exposed clipboard copies, and accepts embedded base64 image data from clipboard HTML as a fallback. Ordinary text paste remains untouched.

## 1.2.56

- Chat composers now accept files pasted with Ctrl+V. Clipboard files and screenshots are attached through the existing authenticated ChatFile upload endpoint; ordinary text paste remains unchanged. Clipboard image files without a filename receive a safe extension based on their MIME type. Chat messages continue to support one attachment each, so when multiple files are pasted the first is attached with a clear notice.

## 1.2.55

- Restored the original in-page upload flow for the **Upload files** and **Upload folder** buttons in the regular browser and Admin. Selecting files no longer opens a separate window.
- The separate upload manager is now enabled only for drag-and-drop uploads to folders, so dropped transfers can continue while navigating elsewhere. The selected destination is restored after the handoff, and the existing in-page fallback remains available when a browser blocks the upload window.

## 1.2.54

- Added **Download as ZIP** to folder actions in both the regular file browser and Admin. Filed builds the archive on the server and streams it as a download, preserving nested folder paths and empty directories without loading the archive into browser memory.
- Folder ZIPs skip hidden entries and symbolic links. Non-admin downloads omit private ChatFiles the requester is not a member of; Admin downloads follow the existing admin file access rules.
- ZIP generation uses streaming file reads, ZIP64 support, temporary-file cleanup on success or client cancellation, and safety limits of 50,000 files / 50 GB per archive.

## 1.2.53

- Added drag-and-drop uploads to writable folder rows, the current directory, and breadcrumb destinations in both the regular file browser and Admin. Dropped files use the existing persistent upload manager where supported, so a transfer can continue while navigating elsewhere. If the browser blocks a pop-up during a drop gesture, Filed falls back to an in-page upload and warns that the page must stay open.
- Chat composers now accept files dropped from the desktop as chat attachments, and existing Filed files can be dragged from the file list into the open ChatFile composer to attach them without re-uploading their bytes. Chat drops are isolated from the folder-upload handler so one drop cannot trigger two uploads.
- Moved effective ownership into its own **Owner** column beside **Size** and **Modified** for every file and folder. Removed the inline folder-name ownership badge; nested owner boundaries, shared folders, system files and unassigned items keep their existing labels.
- Isolated the ChatFile workspace below the file table, inside the file-browser shell. Opening a ChatFile no longer converts its file row or table into a chat layout, so the surrounding toolbar, list columns and other controls retain their normal layout.

## 1.2.52

- Normal and admin file-browser uploads now run in a separate Filed upload window. The selected destination and file list are captured before the handoff, so navigating to another folder or page in the main Filed window does not cancel an in-progress upload.
- The upload window shows its own progress and completion/error status, and protects against accidental closure while a transfer is active. The main page is guarded briefly until the upload window has safely taken over the selected files. Allow pop-up windows for Filed; browsers that cannot open the manager fall back to a normal page-bound upload with a clear keep-this-page-open message.
- Multiple-file and folder uploads keep their original destination and relative folder paths. Uploads remain processed by the existing authenticated endpoints and preserve the existing collision/ownership checks.

## 1.2.51

- Fixed intermittent WebRTC voice connection errors caused by crossed offers and late answers. Peers now use one deterministic initial offerer, serialize local and remote SDP state changes, roll back polite offer collisions, and ignore answers that arrive after their offer was discarded.
- ICE candidates are held until their matching session description is delivered, buffered until the remote description is ready, and filtered by ICE username fragment so candidates from an obsolete negotiation cannot break the current call.
- Duplicate signaling messages are ignored, and deferred renegotiation resumes when the peer connection returns to the stable state.

## 1.2.50

- Owners are now able to notify people when they make a ChatFile private and add them as members. Newly invited members receive a browser notification when alerts are enabled, or a Filed-style in-page toast otherwise; clicking it opens the private ChatFile.
- Re-saving the same member list does not send duplicate invitations. Only newly added members are notified, removed members cannot retrieve invitation details, and invite paths follow chat-file renames or are removed when the chat is deleted or made public.

## 1.2.49

- Simplified YouTube chat previews to a single thumbnail with the video title directly underneath. Removed the play badge, channel row and extra metadata. Improved card spacing and responsive sizing. Pipe characters used as pasted-link delimiters are omitted around YouTube previews.

## 1.2.48

- Fixed the About Me profile renderer leaving the temporary “Loading About Me...” message above the fetched bio. Rendering a profile now clears the placeholder and any previous profile content before adding the new text and links.

## 1.2.47

- Filed paths in chat are now simple highlighted links to the file preview or folder. No inline image, audio, video or text previews are created. Invalid and inaccessible paths remain ordinary text.
- About Me content now uses the same safe link treatment: external HTTP(S) URLs and existing accessible Filed paths are clickable and visibly highlighted.
- The path lookup endpoint now returns only the destination and basic path type/name, never file contents or media URLs. The signed-in user's file-access check still runs before a path becomes a link.

## 1.2.46

- Chat now turns recognized Filed file paths into compact, type-aware embeds: image previews, audio and video players, short text previews, and folder/file cards. Each embed keeps the original path clickable and uses the signed-in user's private-file access check before returning preview URLs or content.
- Folder rows now show their effective owner. Added an Admin **Folder owners** page listing folders throughout the visible tree, with inherited ownership and nested owner boundaries displayed correctly.
- Removed the manual **Play with JS Audio** buttons. Native audio players now automatically switch to JavaScript Audio after a playback failure, with a small status message instead of a second button. Chat sound embeds continue to use the Audio API directly.
- Simplified the About Me window slightly: the username and role badges remain at the top, followed by plain About Me text without the extra section heading or inner panel border.

## 1.2.45

- Simplified the About Me popup to just two sections: the user's account name and role badges at the top, followed directly by their About Me text.
- Removed the profile avatar, account-number line, file-type bar, read-only label and footer from the popup.
- Account 1 (Alice) gets the same animated pink/blue shimmer and glow on the profile window border as her Root username. The effect respects reduced-motion preferences.
- Profile role names, role colors and configured role icons are loaded from the existing chat role assignments.

## 1.2.44

- Rebuilt the About Me popup as a visible Filed-style profile/file viewer with an account monogram, account number, `ABOUTME.TXT` file bar, read-only label and a dedicated readable text pane.
- Fixed automatic ChatFile history loading by preserving the true oldest-message cursor during new-message polling. New messages can no longer move the pagination cursor forward and create skipped/duplicated history pages.
- Added a top-of-transcript sentinel with `IntersectionObserver` loading and scroll, mouse-wheel and touch fallbacks for older browsers. Older 100-message chunks load as the reader reaches the top, with scroll position preserved.
- Made embedded and standalone chat transcripts definite flex scrollports, and added resilient scroll-container detection, wheel/touch fallbacks, and an unobtrusive loading indicator so older history continues to load automatically.
- Restored **Read all** specifically for mention notifications; history has no manual loading button.

## 1.2.43

- Native audio controls now have a site-wide JavaScript `Audio` fallback for files, soundboard previews and voice streams when normal playback fails. Chat message alerts fall back to a tiny WAV chime when Web Audio is unavailable; chat sound embeds and sound previews use the JavaScript Audio API.
- About Me profiles use a cleaner square Filed-style profile window with clearer identity and content sections.
- Clicking a reaction chip now adds or removes your own reaction. The chat API tells each viewer which reactions they personally added, without exposing another user's identity.
- ChatFiles automatically fetch 100-message history chunks when the transcript is scrolled near the top, preserving the user's scroll position. The **Read all** button is retained for the Mentions panel only.

## 1.2.42

- YouTube chat previews now use a compact horizontal card with a small 136×77 thumbnail and the video title/channel beside it, rather than a large full-width image. The thumbnail and text scale down further on narrow screens.

## 1.2.42

- YouTube links in chat now resolve to a preview card with the video's thumbnail, title and channel name. Metadata loads through YouTube's public oEmbed endpoint; ordinary links remain usable if metadata cannot be fetched.
- Existing Filed file and folder paths typed in chat are verified against the signed-in user's access, then rendered as links to the file preview or folder. Invalid and inaccessible paths remain plain text.
- Preview rendering uses text nodes for external metadata, keeps YouTube hosts and thumbnail URLs fixed, and does not inject provider HTML.

## 1.2.40

- Audio file attachments now keep the native browser controls and add a **Play with JS Audio** compatibility fallback using `new Audio(url).play()`.
- Sound embeds in chat now use the explicit JavaScript `Audio` API for their Play button instead of relying on a rendered `<audio>` control.
- The fallback reports playback errors clearly and keeps the original attachment download link available.

## 1.2.39

- The regular **Upload files** button now accepts multiple files at once in both the user file browser and the admin file manager.
- The server validates the full batch before writing, rejects duplicate filenames and existing destinations, and removes earlier batch writes if a later commit fails.
- Retains the username-based live typing indicators introduced in 1.2.38, including embedded ChatFile previews and private-chat access checks.

## 1.2.38

- Adds live chat typing indicators that display the actual Filed username (for example, “alice is typing...”).
- Typing status updates automatically, clears after a short idle period or when a message is sent, and works in both the full Chat page and embedded ChatFile previews.
- Private chat typing status is visible only to members who can access that chat.

## 1.2.37

- Restores strict nearest-folder ownership boundaries: user-owned folders inherit through stale child records, while nested admin-shared folders remain shared and other users' explicitly owned folders remain protected.
- Folder uploads now assign ownership only to directories created by that upload; existing unmarked directories inside shared folders are never silently claimed by the uploader.
- Keeps the About Me linking, admin folder ownership transfer, and automatic ChatFile history loading improvements from 1.2.36.

## 1.2.36

- About Me file links resolve reliably inside folders owned by the signed-in account, including when descendant ownership rows are stale or missing.
- Folder ownership is inherited through its contents for normal editing and moving. Nested folders with their own explicit owner remain separate ownership boundaries; recursive deletion keeps its stricter safety checks.
- Administrators can transfer a folder to another account from its context menu. The transfer updates ownership for the entire folder tree and associated chat/preview owner records.
- Chat files automatically load older messages when the transcript is scrolled near the top. The manual Older button has been removed, and the automatic behavior is shared by embedded, regular and admin chat views.

## 1.2.35

The folder context menu (Paste, New folder, uploads, ...) now opens on **right-click** of blank page space instead of left-click; a left-click only dismisses menus. Touch devices open it with a long-press on blank space. Right-clicking a file row now always (re)opens that row's menu, shift+right-click keeps the browser's native menu, and the menus close on Escape, scroll or window blur.


Text previews now turn absolute Filed paths such as `/chats/vc` and `/memes/images` into safe internal links. This hotfix intentionally does not include the experimental Bot API from 1.2.34.

## Layout

- `filed/server.py` — HTTP routes, file browser, accounts, tickets, previews and chat API.
- `filed/chat_store.py` — append-only JSONL transcript writer used by chat files.
- `filed/voice.py` — file-backed voice presence, WebRTC signaling, mute/unmute marker files and MP4 recording process management.
- `filed/assets/` — external CSS, chat/player/voice JavaScript and the emoji library.

Existing file locations, credentials, chat accounts, role assignments, and history are retained for upgrade compatibility. The application and its user-facing messages refer to the service as **Filed**.

## File-backed chat

The default chat is the ordinary public file `chat/chat.txt`. Open it from the file browser to show the current directory listing and the chat document together inside the regular Filed interface. On wide screens the file list sits beside the chat; on narrow screens it stacks above it. The transcript uses the same neutral document surface as ordinary text previews; chat actions are issued from the message field with slash commands rather than a separate toolbar or sidebar. Use `/help` to open the complete command reference and `/help close` to hide it. Each message is stored as one timestamped JSONL record, so the transcript stays a normal file and can be inspected or backed up like other files. Edits and deletions update the relevant record with an atomic rewrite. Large transcripts load from the tail in bounded chunks; polling reads only new bytes, and scrolling near the top automatically loads older history in bounded chunks.

Any directory can contain its own `chat.txt` and it automatically opens as a chat. The file action menu can also mark another existing file as a chat or remove that chat view. Marked files keep their original bytes; their messages are stored in a private sidecar keyed to the file path. Renames and moves preserve the chat history. There is no separate Chat destination in the file-browser navigation.

Voice channels can be created inside any folder where the signed-in account has permission to create content. Choose **Create → New VC folder**, give it a name, then open that folder to enter its voice room. Each VC folder has its own independent presence, signaling and screen-recording state, and the voice panel uses the same dark document surface and toolbar treatment as embedded chat. The original `chat/vc` room remains available for compatibility. Per-user signaling inboxes and presence JSON live in private Filed state; the visible `users/<user-id>/mute` and `unmute` files remain clickable controls inside each channel. Screen recordings are stored inside that VC folder.

## Chat sound picker

The chat composer includes a **Sound effect** button. It opens a searchable picker backed by `/memes/sounds`, lists the audio files the current account can access, and provides a preview and an **Insert** action. Inserting a sound adds a `[[sound:memes/sounds/example.mp3]]` marker at the current cursor position; sending the message shares the sound embed with the chat. Each recipient can disable automatic sound playback under Account settings, and browser autoplay restrictions may still require a prior interaction before audio can play.

## File-backed chat roles

The chat folder contains a real `chat/roles/` directory. Each role is represented by an individual JSON file such as `role-3-moderator.json`, including its badge color, permissions, self-assignment setting and optional role-image reference. The role directory is available from **Admin → Chat roles → Role files directory**. Choose **New role file** to create a role directly from that directory view; the new file is registered with chat immediately, so badges, permission checks and account role choices use it right away. Existing roles are written into the directory automatically on startup, and renames, permission changes, role-image changes and deletions are reflected in the files. The SQLite chat database remains the runtime index for account assignments and authorization; the JSON files are the readable file representation and should be managed through the role directory/settings pages rather than edited as raw text.

## Voice and screen sharing

Voice uses browser WebRTC with STUN discovery. For networks that require a relay, configure your own TURN service with the `FILED_ICE_SERVERS` environment variable. Its value is a JSON array of standard WebRTC ICE server objects, for example:

```sh
FILED_ICE_SERVERS='[{"urls":"turn:turn.example.net:3478","username":"turn-user","credential":"turn-password"}]'
```

The example `filed.service.example` already reads an optional `/etc/filed/voice.env`. Create that file with mode `0600` and add the JSON value above, keeping the outer single quotes. Then run `systemctl daemon-reload` and restart `filed.service`. TURN credentials are delivered to authenticated room participants so their browsers can connect; use restricted or short-lived credentials where your TURN provider supports them. Filed does not bundle or host a TURN relay. STUN-only calling works on many networks but cannot guarantee connectivity through every symmetric NAT, carrier network or restrictive firewall.

Screen sharing uses `getDisplayMedia()` and sends the captured tracks directly to peers over WebRTC. Recording is optional: when the browser supports `MediaRecorder` and the server has FFmpeg, WebM chunks are saved as an MP4 in the ordinary file browser and can be watched while active. If recording is unavailable, screen sharing still continues without saving a recording.

Voice, microphone access and screen sharing require a modern browser with WebRTC, `getUserMedia` and `getDisplayMedia`; browsers generally require HTTPS or localhost for those APIs.

## Run manually

From the parent directory containing the `filed/` package:

```sh
python3 -m filed --setup
python3 -m filed --admin-setup
python3 -m filed
```

The app defaults to the current public file-root directory and `127.0.0.1:8080`. Configure paths and service options with `FILED_ROOT`, `FILED_CONFIG`, `FILED_ADMIN_CONFIG`, `FILED_TICKETS_ROOT`, `FILED_CHAT_ROOT`, `FILED_SITE_ROOT`, `FILED_STREAM_ROOT`, `FILED_PUBLIC_URL`, `FILED_HOST`, `FILED_PORT`, `FILED_SESSION_DAYS`, and `FILED_STREAM_JOBS`. Earlier environment-variable names are still accepted automatically, so existing service configurations continue to work.

### Text-file embeds

Text previews can embed local media and the same custom emoji shortcodes used by chat:

- `images/diagram.png` embeds an image path directly. A relative path starts from the `.txt` file's folder; a leading `/` starts at the Filed file root. PNG, JPEG, GIF, WebP, AVIF and BMP images are supported.
- `videos/clip.mp4` embeds a video with a click-to-load player. Supported video formats use the same player and MP4 compatibility fallback as chat.
- `![description](images/diagram.png)` is also supported for Markdown-style image embeds.
- Add `{width=640px height=360px}` after a media path or Markdown image to set its visual size. For example: `images/diagram.png {width=320px height=200px}` or `![diagram](images/diagram.png){width=50%}`. Supported units are `px`, `%`, `vw`, `vh`, `rem` and `em`; a bare number means pixels. Either width or height may be omitted.
- `:shortcode:` embeds a custom chat emoji, such as `:party_blob:`. Standard Unicode emoji can be typed directly.

Media paths stay inside the Filed file area and use the current account's normal file-access checks. External URLs, parent-directory traversal and arbitrary CSS are not accepted. Copy text copies the original `.txt` contents, not the rendered media or emoji elements.

## Voice action files

When an account joins the voice channel, Filed creates `mute` and `unmute` action files in `/chat/vc/users/<user-id>/`. Both stay present. Clicking either filename in the Filed browser performs the corresponding CSRF-protected action for that signed-in account. The hidden `.state.json` file stores the current state. Screen-share recordings are stored beside those action files as `screenshare.mp4`.

## Upgrade an existing Filed installation

The package is deliberately multi-file and installs as the Python package `filed`. It keeps the existing storage locations, entry/admin credentials, account database, tickets, favicon, stream cache, chat uploads and message history. The Filed systemd unit listens on the same loopback port (`127.0.0.1:8080` by default), so an existing Tailscale Funnel target does not need to change.

Compile-check the package with `python3 -m py_compile filed/*.py`. Install the package directory at `/home/servernas/.local/opt/filed`, then install `filed.service.example` as `/etc/systemd/system/filed.service`. Disable the previous service unit and enable `filed.service`. Do not move or delete the existing data and credentials folders during this code-only update; the new release continues to read them in place.


## Install as a service

The release archive contains the complete `filed/` Python package, separate front-end assets, small storage/voice modules, tests and a systemd unit example. For an upgrade, copy `filed/` to `/home/servernas/.local/opt/filed`, install `filed.service.example` as `/etc/systemd/system/filed.service`, then disable the previous service unit and enable `filed.service`. The app continues to listen on `127.0.0.1:8080`, so an existing Tailscale Funnel that targets that address and port continues working without a Funnel reconfiguration.

The Filed server password and the separate administrator password continue to use the credential files already configured on the server. The private chat database, ticket records, site files, stream cache, and credentials are preserved in place during this code upgrade.

Run the included unit tests from the release folder with:

```sh
PYTHONPATH=. python3 -m unittest discover -s tests -v
```


## Shared folders, activity log and manual ordering

- Every authenticated account can create folders, text files, upload files and upload folder trees inside administrator-created folders. The admin-owned folder marker is preserved when different users add content; items uploaded by regular users remain owned by their creator.
- Existing user ownership protections remain in place: users can edit, rename, move or delete only content they own, and recursive folder deletion is allowed only when the entire folder tree belongs to that user.
- Successful file-browser changes are recorded in `manifest/log.txt`, including uploads, folder and text-file creation, moves, renames, edits, inline-preview changes, ZIP extraction, share-link creation, reordering and deletions. Recursive folder deletions are recorded for the parent and each descendant. Admin ticket file uploads, links and deletions are also recorded.
- Activity history remains available in the read-only `logs/` folder and its existing authenticated routes. The main file-browser navigation no longer has a direct Activity Log shortcut; it now links to **Account** instead.
- The Account page lets signed-in users review their roles, select or remove roles that administrators have marked as self-assignable, and change their own password. Administrator-assigned roles remain under administrator control.
- A file named `chat.txt` opens as a file-backed conversation. Other files can be marked as chat files from their context menu. The chat owner can use `/access` in the chat composer to make a chat private and select exactly which registered accounts can view and post in it. Owners always retain access. Private chat history and uploaded chat attachments are stored outside the public file tree, and file previews, downloads, attachments, and streams enforce the same membership list.
- The file browser defaults to a persistent manual order. Drag an item and drop on the thin line above or below another row to reorder it; dropping in the center of a folder moves the item into that folder. The `...` menu still provides **Move up** and **Move down** as alternatives. **Date modified** switches to newest-first sorting.
- File action menus reposition themselves within the viewport and use compact columns where necessary, keeping their full action list visible without a menu scrollbar.
- The page uses the full available viewport and keeps responsive width constraints, including for long filenames and folder paths.
- Text-file editing includes live line/character counts, unsaved-change status, Tab indentation and Ctrl+S saving. Text previews use a consistent dark document view; embedded text previews in the file list are intentionally compact.
- Manual ordering metadata is saved in `manifest/entry-order.json` and survives service restarts. Existing activity logs and order metadata must be preserved during upgrades.

The upgrade preserves the existing theme and component styling while adding responsive layout and text-editor/document-view polish. The chat access tables are created automatically on startup; no manual database migration or password reset is required.

### Embedded text preview sizing

The compact inline text previews in the file list use 9px text (previously 7px). The full text viewer and editor sizes are unchanged.

## Final visual polish update

- Inline text previews in the file list are restored to normal readable sizing (14px desktop, 13px small screens).
- Embedded previews now use a medium-grey surface with a visible border/outline rather than near-black fill.
- Full text-document views and the text editor use matching softer grey surfaces and outlined edges.
- Text/document toolbars and controls wrap within the available width; long lines wrap unless the user explicitly selects no-wrap.
- Existing colors outside text surfaces, file operations, permissions, manual ordering, and manifest state are unchanged.


Final accent adjustment (2026-11-02): the embedded-text preview left accent now uses the existing purple link-visited color (`#b9a2d6`). The grey surface, border, outline, typography, layout, and application behavior are unchanged.

## Filed 1.2.2 inline chat files

A marked chat file is rendered as an enhanced text-file preview directly inside
its own row in the normal filesystem listing. Selecting the file returns to its
containing folder and expands that row in place. The regular Filed header,
breadcrumbs, file list, create/upload controls, and actions stay on screen.
There is no separate chat page or side-by-side chat pane. The embedded composer
supports slash commands. `/help` adds a command-reference message directly to the transcript; it does not open a popup.


## Filed 1.2.3 chat roles and history

- `/help` appends an in-transcript command reference in the chat preview; it does not open a popup.
- Scrolling the transcript to its top loads the preceding 75 messages for the current chat file.
- `/delete <id|last>` removes your own message. A chat-file owner or a user with a moderation role may delete other messages. Deletion is enforced by the server and removes the transcript record and related message metadata.
- Administrators can create and assign chat roles at `/admin/chat/roles`. Each role has a display name color and may grant avatar upload/use or message moderation. Users can have multiple roles; the most recently created assigned role with a valid color is used for their name.
- Members with an avatar-enabled role can set an avatar with `/avatar <server image path>` or `/avatar-upload`; `/avatar-clear` removes it. Only PNG, JPEG, GIF, and WebP images up to 8 MiB are accepted, and avatar files are stored in the private chat-data directory.
- A username `root`, or an account assigned a role named `Root`, uses a pink/blue animated name treatment on browsers supporting clipped gradient text. Other browsers use a solid pink fallback; reduced-motion settings disable the animation.


## Filesystem logs

Filed creates a read-only `logs/` directory inside the shared file root. It contains:

- `logs/log.txt`: a current mirror of the raw `manifest/log.txt` activity log. New events are mirrored immediately.
- `logs/filedchanges.txt`: a mirror of the release/change notes in `manifest/filedchanges.txt`.
- `logs/active-users.txt`: a username-only snapshot of chat accounts seen within the previous 75 seconds, rewritten every 60 seconds.

The generated files are owned by a reserved server identity in Filed's ownership metadata, so regular accounts can read them but cannot edit, rename, move or delete them through the regular file UI. The files remain under the normal filesystem browser and use ordinary text previews.

## Chat controls

The embedded chat keeps slash commands and also shows buttons for Attach, Browse server files, Emoji, Online, Mentions, Alerts, Help, and Send. Chat history loads automatically as you scroll upward. Individual messages include Reply and React buttons; Delete appears only when the current account has permission.


## Filed 1.2.4 — filesystem controls and logs

The embedded chat offers buttons for common actions as well as slash commands. Per-message controls include Reply, React, and permission-aware Delete. The admin interface now uses the same neutral, flat Filed file-browser styling as the regular account UI rather than its old purple-tinted panels.

The shared file root contains a read-only `logs/` directory:

- `logs/manifest.txt` is an exact text mirror of `manifest/log.txt`.
- `logs/log.txt` is a familiar alias of that same activity log.
- `logs/filedchanges.txt` mirrors the release notes.
- `logs/active-users.txt` is regenerated every 60 seconds and lists account usernames seen in the last 75 seconds. Filesystem and admin pages send an authenticated presence heartbeat every 30 seconds, so active users do not need to be inside chat.

The generated log files are server-owned in Filed's ownership metadata. Regular accounts may read them but cannot edit, rename, move, or delete them through the file browser. Existing user files, credentials, activity history, and manual ordering metadata are preserved during normal code upgrades.


## Role images (1.2.5)

Administrators can attach one shared icon to each existing chat role from **Admin → Chat roles → Role images**. Choose either an image upload or a path to an image already in the shared Files area; the image is validated as PNG, JPEG, GIF or WebP (up to 8 MiB), copied into the private chat storage area, and served to authenticated Filed users. The role icon appears beside that role's badge in chat messages and the online-user list. Replacing or removing an image does not change role IDs, role names, permissions or user assignments.

On upgrade, the existing `chat_roles` table receives two additive columns (`role_image_storage_name` and `role_image_mime`) only when missing. Existing roles and assignments are retained. Role image files are stored in the configured private chat-data directory and are not placed in the public shared-files tree.


## Filed 1.2.9 — navigation-safe voice, fullscreen chat, and UI polish

- Add an **Add custom role** picker to every signed-in Account page. Users can select only roles that administrators have marked self-assignable; administrator-managed roles remain unchanged.
- Keep voice-room membership across same-tab Filed navigation. A tab-scoped room marker restores the active room on the next page, and a compact voice dock exposes voice controls outside the room folder.
- Add a fullscreen control to embedded chat files, with a browser fullscreen mode and a fixed-position fallback.
- Polish Admin navigation, forms, tables, role-file sections, and mobile layouts with clearer spacing and more consistent dark surfaces.
- Preserve existing room storage, role IDs, account assignments, chat history, files, and server configuration.

## Filed 1.2.8 — file-backed chat role directory

- Add a real `chat/roles/` directory with one readable JSON definition file per chat role.
- Add an administrator-only **Role files directory** under Admin → Chat roles, with a file-style listing and **New role file** form.
- Creating a role file registers the role immediately for chat badges, permissions, and account role choices.
- Mirror existing roles and keep role files synchronized when roles are renamed, deleted, or their permissions and images change.
- Preserve existing role IDs, account assignments, database tables, and chat data; reject symlinked role directories and role files.

## Filed 1.2.7 — voice folders, account management and community roles

- Add **Create → New VC folder** inside every writable folder. Opening a VC folder displays its own voice room with the same document-style dark UI as embedded chat.
- Keep voice presence, WebRTC signaling and recording metadata isolated per VC folder. Preserve the original `chat/vc` room and its existing storage paths for compatibility.
- Add a Voice channel label to VC folders in file listings.
- Replace the main navigation's Activity Log shortcut with **Account**. The Account page shows assigned roles, offers self-service password changes, and lets users opt into or out of administrator-approved community roles.
- Let administrators mark new or existing roles as self-assignable. Existing roles default to administrator-managed and retain their IDs and assignments.
- Keep activity recording and the existing logs folder intact; only the direct navigation shortcut is removed.


## Filed 1.2.10 — embedded chat layout fix

- Expand the selected chat-file row across the available file-browser width instead of squeezing the conversation into the filename column.
- Give embedded chat a stable, responsive workspace with a full-height transcript and a composer anchored at the bottom.
- Turn Emoji, Browse server files, Online, and Mentions into one shared, scrollable tool tray above the composer. Only one tool tray can be open at a time, preventing stacked panels and clipped pop-ups.
- Improve toolbar wrapping, file browsing rows, notifications, and emoji layout on narrow screens.
- Preserve existing chat data, messages, role assignments, files, and server configuration.


## Filed 1.2.11

- All interface corners are square; rounded corners are removed globally.
- Startup creates `/memes/sounds` as a shared local sound-effects library. All registered users can upload audio files there using the normal Filed file browser.
- Open **Sounds** in the top navigation to search and preview audio files.
- Copy a sound embed such as `[[sound:memes/sounds/example.mp3]]` into a chat message. Newly received messages can play embedded sounds automatically.
- **Account → Notification sounds** lets each account pick any file from `/memes/sounds` as its **new message** sound and its **ping (@mention / @all / private-chat invite)** sound, with a filter box and Preview buttons. Choices are stored per account in `chat_user_preferences` (`message_sound_path`, `ping_sound_path`; existing databases are migrated on first save), so they follow the account across devices. Leaving a slot on its default keeps the built-in chime (messages) or the system alert only (pings). Custom sounds are capped at 6 seconds of playback, respect the chat toolbar's **Message sound** mute, and fall back to the default if the file is deleted or no longer visible.
- Each account can disable automatic sound playback under **Account → Sound effects**. Manual playback remains available. Browser autoplay restrictions may still require a user gesture.
- Sound files are served only from `/memes/sounds`, with audio-extension checks, no symlinks, and a 25 MB per-file limit.
- This release uses a local library and does not connect to MyInstants.


## Filed 1.2.14 — homepage-led UI consistency

- Rebuild from the 1.2.12 application baseline; the 1.2.13 global override is not included.
- Preserve the homepage's original body, file-browser, table, link, control, typography, and spacing rules unchanged.
- Apply the homepage palette only inside secondary interfaces: embedded and standalone chat, emoji/sound pickers, admin, account, role files, soundboard, and voice.
- Keep existing component layout and positioning rules intact; this is a scoped visual cleanup, not a global layout rewrite.
- Normalize component controls to the homepage's charcoal buttons, simple borders, blue links, muted labels, and square corners.
- Keep user-defined role colors, account data, file storage, chat history, sound library, and voice behavior unchanged.



## Filed 1.2.19 — file copy/paste and folder sizes

- Added a per-item **Copy** action and a persistent browser clipboard with **Paste here** in writable folders, in both the regular and admin file browsers.
- File and folder copies are staged before being published, never overwrite an existing destination, and receive the destination owner's Filed permissions.
- Regular users can copy visible public files; copying folders still requires ownership of the entire tree. Chat-associated files, private chat data, and symbolic links are excluded from copy operations.
- Folder rows now show the combined logical size of all regular files inside the folder tree instead of `—`.
- Ownership assignment for copied folder trees is written in one database transaction.

## Filed 1.2.18 — message action visibility and grouped chat spacing

- Reply, React and Delete controls now appear when hovering a message instead of remaining inline beside the message text.
- Touchscreens use a small ellipsis control to reveal those actions without requiring hover.
- Removed per-message divider lines inside grouped messages while retaining spacing between separate message groups.

## Filed 1.2.17 — chat utility panels and controls

- Chat utility windows now attach directly beneath the control strip as one connected dropdown surface.
- The Online panel now contains only the online-user list; the heading and count are removed.
- Send is styled as a plain underlined link, matching the rest of Filed's action links.

## Filed 1.2.16 — voice dock, chat controls and large folders

- Active voice channels now resume in a full-width bottom dock attached to the browser window, so other page layouts cannot clip the controls.
- The embedded chat toolbar sits above the transcript with wrapping and spacing; online users have a proper heading/count, and utility panels close when the user clicks outside or presses Escape.
- Large folders render 100 rows per page. File ownership checks are batched, and move destinations are filtered with one tree traversal rather than repeated recursive scans.

## Filed 1.2.15 — one site, one look (the "links" theme)

- Every page now follows the homepage: dark, plain, everything a link, boxes only where a form needs a real button.
- One frame (full width, same padding), one top bar (path left, links right, hairline under it) and one set of controls across Admin, Account, Sounds, Theme, chat, voice, text previews, role files and login pages.
- Cards are gone: sections are separated by hairlines, headings are small labels, and sounds, voice people and admin tables are plain rows like the file list.
- Chips became links: chat toolbar actions, message actions, preview actions, voice controls and the "Voice channel" tag. The charcoal button stays for real form submits (Send, Save, Create, Log in, Upload).
- The password page and login pages are now styled. `site.css` and the favicon are served before the entry password; every other asset still requires it.
- Error pages and the Theme/Access/Admin login pages get the same top bar, so there is always a link back.
- The theme lives in one final block at the end of `filed/assets/site.css` ("Filed 1.2.15"). Edit the `--links-*` variables there to retune colours for the whole site.


## Filed 1.2.20 — mention notifications and online suggestions

Chat mentions now create persistent, membership-checked notifications. A short-lived on-page alert appears while browsing Filed, and desktop alerts are delivered when browser notifications are enabled. Clicking an alert returns to the relevant chat. Typing `@` in the message composer offers matching users who are currently online in that chat; choose with the mouse or keyboard to insert the mention. Private chats only suggest and notify their allowed members.


## Filed 1.2.22 — rollback and username styling correction

- Reverts the 1.2.21 About Me profile feature and returns to the 1.2.20 feature set. No About Me account selector or profile popup is included.

## Filed 1.2.23 — normal chat username styling

- Removes all special styling from Root-role usernames. They inherit the same normal chat text color as other users in message headers and the Online list; no pink, gradient, shine, glow, or animation remains.


## Filed 1.2.24 — restore animated Root usernames

- Restores the pink-to-blue animated rainbow gradient and glow for Root usernames in chat headers and the Online list.
- Keeps neighbouring usernames crisp by isolating each message header and online-user row into its own paint layer; no other chat or account features change.


## 1.2.25

- Restored user About Me profiles: users can link one of their own public UTF-8 `.txt` files (32 KiB max) in Account Management.
- Clicking a username in chat messages or the Online list opens that user's profile. About Me content is rendered as plain text.
- About Me links follow file moves/renames and are cleared when their source is deleted.
- Preserved the 1.2.24 animated Root username styling and per-row paint isolation.


## 1.2.26

- Chat video attachments used a compact native browser player at this release. Filed's custom player was restored for chat attachments in 1.2.84.
- Embedded videos are constrained to a 480×270 (16:9) preview area, scale down to fit the chat column, and keep their aspect ratio with `object-fit: contain`.


## 1.2.27

- Added inline message editing for the original sender. Edit is available in that sender's message action menu; saving updates the existing message rather than posting a duplicate and shows an `edited` marker.
- Message edits preserve the original message ID, timestamp, reply target and attachment, and refresh mention notifications to match the edited text. Other users and moderators cannot edit someone else's messages.
- Fixed the React action so it opens the existing emoji picker in reaction mode and leaves the picker open until an emoji is selected. Selecting a built-in or custom emoji toggles that reaction on the original message.


## 1.2.28

- Right-clicking empty space in a writable regular or admin file-browser view now opens a folder context menu with Paste, New folder, New text file, upload actions, and New VC folder where supported. The menu reuses the existing CSRF-protected forms and clipboard state.
- The Copy action now uses the same full-width, borderless menu-item styling as every other action in file context menus.
- Mobile chat action bars stay on one horizontal row and can be swiped sideways instead of wrapping into a tall stack.


## 1.2.29

Incoming chat messages play a short, quiet two-note notification chime. The chat toolbar includes a **Message sound: on/off** control; the preference is saved per chat username in the current browser. The initial transcript and messages sent by the signed-in user do not trigger the chime. Browsers that require an audio gesture unlock the sound after the user first interacts with the page.


## 1.2.30

- Fixed the file-browser background context menu so right-clicking blank page space anywhere on a file-browser page opens it, including the page margins and areas outside the browser shell.
- The actual file/folder listing, item menus, links, buttons, forms, and other interactive controls are excluded, so their normal actions remain unchanged.


## 1.2.31

The persistent voice-channel dock is now a compact bottom strip. Controls and participant names share a single horizontal row, with sideways scrolling on narrow screens. Empty status notes take no space, and optional screen-share previews are reduced to small thumbnails so the dock no longer occupies a large part of the page.


## 1.2.32

The persistent voice dock now sizes itself to the controls and information actually visible. The title/status, voice controls and participant list share one compact row; empty notes, empty participant lists, recordings and audio elements do not reserve space. The page reserves only the measured height of the dock instead of a fixed 144px block.


## 1.2.33

Account Management now includes a server-saved personal username color. A custom color takes precedence over role colors and follows the account across devices; disabling the override restores the assigned role color. Root accounts retain the animated pink/blue name treatment unless they explicitly choose a custom color.

