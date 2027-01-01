"""Filed arcade: browser games described by a ``game.json`` each.

A game is a folder in ``<files>/games/arcade/<id>/`` holding the game's own files plus a small
``game.json`` that tells Filed how to show and run it (see ARCADE.md).  Filed never has to change
to add one.  Games run in a sandboxed iframe on an opaque origin: no cookies, no access to Filed's
pages or API, and no network outside Filed (unless ``allow_remote`` lists specific HTTPS origins).

Routes (all need a Filed account):

    GET  /arcade                          redirects to the games/arcade folder (there is no page of its own)
    GET  /arcade/api                      JSON list of games
    GET  /arcade/thumb/<id>               thumbnail image
    GET  /arcade/<id>                     the game page
    POST /arcade/<id>/reset               forget the viewer's saved data for that game
    GET  /arcade/play/<token>/<id>/<file> the game's files (signed token, so no cookies are needed)
    POST /arcade/play/<token>/<id>/__save the game's localStorage, saved per account
    GET/POST /arcade/play/<token>/<id>/__chess/<action>  online chess matches (only for games with "chess": true)
    GET/POST /arcade/play/<token>/<id>/__filedle/<action>  Filedle daily chat-word game (only for "filedle": true)
    GET /arcade/play/<token>/<id>/__theme.css   the viewer's account theme colours as :root variables
    POST /arcade/<id>/score               a score reported by the game page (JSON)
    POST /arcade/records/reset             reset one player's score record (root only)
    GET  /arcade/scoreboard                       overall standings page
    GET  /arcade/duels                            duel inbox and history
    GET  /arcade/api/scores?game=<id>&board=<b>   leaderboard JSON;  GET /arcade/api/scoreboard   overall JSON
    GET  /arcade/api/notifications?after=<id>     duel pings for the signed-in player (challenge, accepted, declined, finished)
"""
import hashlib
import hmac
import html
import json
import mimetypes
import re
import secrets
import shutil
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .arcade_chess import ChessMatches
from .arcade_draw import DrawRooms
from .arcade_filedle import Filedle
from .arcade_scores import ArcadeScores, clean_score_config, format_value
from .arcade_controls import ARCADE_CONTROLS, PAUSE_SHIM

ARCADE_REL = "games/arcade"
FOLDER_URL = "/?path=games%2Farcade"
BUNDLED_DIR = Path(__file__).resolve().parent / "arcade"
GAME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
# One-line hooks added to bundled games that cannot be read from the outside (see the bundled game.json "patches").
SCORE_HOOKS = {"minesweeper": [("js/MineSweeper.js",
    "      let time = $('#timer').val();\n      alert('You win!",
    "      let time = $('#timer').val();\n      try { let lv = $('#level').val(); if (window.FiledArcade && lv !== 'custom') { window.FiledArcade.score(Math.max(1, parseInt(time, 10) || 1), true, lv); } } catch (e) {} // Filed scoreboard\n      alert('You win!")]}
RESERVED_IDS = {"api", "thumb", "play", "scoreboard", "duels"}  # URL words and virtual directories used by the arcade
ORIGIN_RE = re.compile(r"^https://[a-z0-9.-]{1,120}(:\d{1,5})?$")
ARCADE_PATH_RE = re.compile(r"^/arcade(?:/(.*))?$")
TOKEN_TTL = 6 * 3600
MAX_CONFIG_BYTES = 64 * 1024
MAX_SAVE_BYTES = 64 * 1024
MAX_SAVE_KEYS = 200
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp"}
EXTRA_TYPES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8", ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".wasm": "application/wasm", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
    ".wav": "audio/wav", ".m4a": "audio/mp4", ".mp4": "video/mp4", ".webm": "video/webm",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".txt": "text/plain; charset=utf-8", ".webmanifest": "application/manifest+json",
}


def content_type_for(path):
    suffix = Path(path).suffix.lower()
    return EXTRA_TYPES.get(suffix) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def clean_text(value, limit):
    return " ".join(str(value or "").split())[:limit]


def safe_relative(value):
    """A relative path inside a game folder, or '' when it is not acceptable."""
    value = str(value or "").replace("\\", "/").strip()
    if not value or len(value) > 200 or "\x00" in value or value.startswith("/"):
        return ""
    parts = value.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        return ""
    return "/".join(parts)


def resolve_inside(base, relative):
    """The real file at ``base/relative`` or None.  Rejects symlinks and anything escaping ``base``."""
    relative = safe_relative(relative)
    if not relative:
        return None
    current = Path(base)
    for part in relative.split("/"):
        current = current / part
        try:
            if current.is_symlink():
                return None
        except OSError:
            return None
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(Path(base).resolve())
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_file() else None


def read_game_config(folder):
    """Validate one ``game.json``.  Returns a clean dict, or raises ValueError with the reason."""
    config_path = Path(folder) / "game.json"
    if config_path.is_symlink() or not config_path.is_file():
        raise ValueError("no game.json")
    if config_path.stat().st_size > MAX_CONFIG_BYTES:
        raise ValueError("game.json is too large")
    try:
        raw = json.loads(config_path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("game.json is not valid JSON (%s)" % exc)
    if not isinstance(raw, dict):
        raise ValueError("game.json must be a JSON object")
    title = clean_text(raw.get("title"), 80)
    if not title:
        raise ValueError("game.json needs a title")
    entry = safe_relative(raw.get("entry") or "index.html")
    if not entry or not resolve_inside(folder, entry):
        raise ValueError("entry file %r was not found in the game folder" % str(raw.get("entry") or "index.html"))
    source = str(raw.get("source") or "").strip()
    if not re.match(r"^https?://[^\s<>\"']{1,300}$", source):
        source = ""
    tags = [clean_text(t, 24) for t in (raw.get("tags") if isinstance(raw.get("tags"), list) else [])][:5]
    patches = [clean_text(t, 200) for t in (raw.get("patches") if isinstance(raw.get("patches"), list) else [])][:8]
    remote = []
    for origin in (raw.get("allow_remote") if isinstance(raw.get("allow_remote"), list) else [])[:8]:
        origin = str(origin or "").strip().lower().rstrip("/")
        if ORIGIN_RE.match(origin):
            remote.append(origin)
    try:
        order = int(raw.get("order", 1000))
    except (TypeError, ValueError):
        order = 1000
    try:
        height = max(300, min(1400, int(raw.get("height", 720))))
    except (TypeError, ValueError):
        height = 720
    thumbnail = safe_relative(raw.get("thumbnail") or "thumb.png")
    if not thumbnail or Path(thumbnail).suffix.lower() not in IMAGE_TYPES or not resolve_inside(folder, thumbnail):
        thumbnail = ""
    return {
        "title": title, "description": clean_text(raw.get("description"), 300), "entry": entry,
        "author": clean_text(raw.get("author"), 80), "license": clean_text(raw.get("license"), 40),
        "source": source, "tags": [t for t in tags if t], "controls": clean_text(raw.get("controls"), 200),
        "order": order, "height": height, "thumbnail": thumbnail, "patches": [p for p in patches if p],
        "allow_remote": remote, "enabled": raw.get("enabled", True) is not False,
        "save_data": raw.get("save_data", True) is not False, "score": clean_score_config(raw.get("score")),
        "chess": raw.get("chess") is True, "draw": raw.get("draw") is True,
        "filedle": raw.get("filedle") is True,
    }


def game_csp(remote):
    extra = (" " + " ".join(remote)) if remote else ""
    return ("sandbox allow-scripts allow-pointer-lock allow-modals; "
            "default-src 'self' data: blob:%(x)s; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob: data:%(x)s; "
            "style-src 'self' 'unsafe-inline'%(x)s; img-src 'self' data: blob:%(x)s; "
            "media-src 'self' data: blob:%(x)s; font-src 'self' data:%(x)s; "
            "connect-src 'self' data: blob:%(x)s; worker-src 'self' blob:; frame-src 'none'; "
            "object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'") % {"x": extra}


# Runs first in every game page: gives the sandboxed page working localStorage, sessionStorage and
# cookies (the browser blocks the real ones on an opaque origin), saves them to the viewer's account,
# and lets pages start Web Workers from their own files (an opaque origin may only use blob: workers).
STORAGE_SHIM = r"""<script>(function(){
var URL_=__URL__,INIT=__INIT__,lsData=INIT.ls||{},ckData=INIT.ck||{},timer=null;
function persist(){if(timer||!URL_)return;timer=setTimeout(function(){timer=null;try{fetch(URL_,{method:"POST",body:JSON.stringify({ls:lsData,ck:ckData}),keepalive:true,credentials:"omit"});}catch(e){}},700);}
function makeStore(data,onChange){
  var api={getItem:function(k){k=String(k);return Object.prototype.hasOwnProperty.call(data,k)?data[k]:null;},
    setItem:function(k,v){data[String(k)]=String(v);if(onChange)onChange();},
    removeItem:function(k){delete data[String(k)];if(onChange)onChange();},
    clear:function(){for(var k in data)delete data[k];if(onChange)onChange();},
    key:function(i){var ks=Object.keys(data);return i>=0&&i<ks.length?ks[i]:null;}};
  if(typeof Proxy==="undefined"){Object.defineProperty(api,"length",{get:function(){return Object.keys(data).length;}});return api;}
  return new Proxy(api,{
    get:function(t,p){if(p==="length")return Object.keys(data).length;if(typeof p==="string"&&Object.prototype.hasOwnProperty.call(data,p))return data[p];return t[p];},
    set:function(t,p,v){if(typeof p==="string"){data[p]=String(v);if(onChange)onChange();}return true;},
    deleteProperty:function(t,p){if(typeof p==="string"&&p in data){delete data[p];if(onChange)onChange();}return true;},
    has:function(t,p){return (typeof p==="string"&&p in data)||p in t;},
    ownKeys:function(){return Object.keys(data);},
    getOwnPropertyDescriptor:function(t,p){if(typeof p==="string"&&Object.prototype.hasOwnProperty.call(data,p))return{value:data[p],writable:true,enumerable:true,configurable:true};return undefined;}});
}
function blocked(name){try{void window[name];return false;}catch(e){return true;}}
try{
  if(blocked("localStorage"))Object.defineProperty(window,"localStorage",{configurable:true,value:makeStore(lsData,persist)});
  if(blocked("sessionStorage"))Object.defineProperty(window,"sessionStorage",{configurable:true,value:makeStore({},null)});
}catch(e){}
try{
  var cookieBlocked=false;try{void document.cookie;}catch(e){cookieBlocked=true;}
  if(cookieBlocked)Object.defineProperty(document,"cookie",{configurable:true,
    get:function(){return Object.keys(ckData).map(function(k){return k+"="+ckData[k];}).join("; ");},
    set:function(v){var parts=String(v).split(";"),kv=parts[0].split("="),k=kv.shift().trim(),val=kv.join("=");
      if(!k)return;var gone=/^\s*max-age\s*=\s*(0|-\d+)\s*$/i.test(parts.slice(1).join(";"))||/expires\s*=[^;]*19[0-9]{2}/i.test(parts.slice(1).join(";"));
      if(gone)delete ckData[k];else ckData[k]=val;persist();}});
}catch(e){}
try{
  var NativeWorker=window.Worker;
  if(NativeWorker)window.Worker=function(url,opts){
    try{return new NativeWorker(url,opts);}catch(e){
      var abs=new URL(String(url),location.href).href,x=new XMLHttpRequest();
      x.open("GET",abs,false);x.send();
      if(x.status<200||x.status>=300)throw e;
      return new NativeWorker(URL.createObjectURL(new Blob([x.responseText],{type:"application/javascript"})),opts);}
  };
}catch(e){}
})();</script>"""


# Added to games that report scores (game.json "score").  It watches the game with the expressions from game.json
# (or takes calls to window.FiledArcade.score(value, over, board)) and passes the numbers to the Filed page around the
# frame, which sends them to the server.  A "run" is one game from start to game over.
SCORE_SHIM = r"""<script>(function(){
var C=__CFG__,run=1,last=null,finished=false;
function compile(src){if(!src){return null;}try{return new Function("return ("+src+");");}catch(e){return null;}}
var fRead=compile(C.read),fOver=compile(C.over),fBoard=compile(C.board);
function call(f){if(!f){return undefined;}try{return f();}catch(e){return undefined;}}
function num(x){if(typeof x==="string"){x=parseFloat(x.replace(/[^0-9.\-]/g,""));}return(typeof x==="number"&&isFinite(x))?x:null;}
function post(v,over,board){try{window.parent.postMessage({filed:"arcade-score",v:v,over:!!over,run:run,board:board==null?"":String(board)},"*");}catch(e){}}
function tick(){
  var v=num(call(fRead));if(v===null){return;}
  var over=!!call(fOver),b=call(fBoard);
  if(finished){if(over){return;}finished=false;run++;last=null;}
  if(!over&&last!==null&&C.order!=="low"&&v<last){run++;}
  if(v!==last||over){if(v>0){post(v,over,b);}last=v;}
  if(over){finished=true;}
}
if(fRead){window.setInterval(tick,500);}
window.FiledArcade={score:function(v,over,board){
  v=num(v);if(v===null||v<=0){return;}
  if(!over&&last!==null&&C.order!=="low"&&v<last){run++;}
  if(over){post(v,true,board);run++;last=null;return;}
  if(v!==last){post(v,false,board);last=v;}
}};
})();</script>"""


class ArcadeManager:
    """``host`` supplies: root (Path), secret (bytes), session_for(handler), csrf(handler), db() context manager
    (SQLite with row_factory), top_bar(path_html) and handler.respond_page/send_bytes/redirect."""

    def __init__(self, host, bundled_dir=BUNDLED_DIR):
        self.host = host
        self.bundled_dir = Path(bundled_dir)
        self._schema_ready = False
        self.scores = ArcadeScores(self)
        self.chess = ChessMatches(self)
        self.draw = DrawRooms(self.chess.names)
        self.filedle = Filedle(self)

    # ---- folders and seeding ---------------------------------------------------------
    @property
    def directory(self):
        return Path(self.host.root) / ARCADE_REL

    def seed(self):
        """Copy the games shipped with Filed into the arcade folder, once each.  Never overwrites, and a game
        you delete stays deleted (its id is remembered in games/arcade/.seeded)."""
        target = self.directory
        target.mkdir(parents=True, exist_ok=True)
        # This real directory is the entry point in /games/arcade; the server renders it as
        # a first-class page instead of exposing implementation files in the file browser.
        (target / "scoreboard").mkdir(exist_ok=True)
        try:
            (target / "scoreboard" / ".filed-scoreboard").touch(exist_ok=True)
        except OSError:
            pass
        if not self.bundled_dir.is_dir():
            return 0
        marker = target / ".seeded"
        try:
            seeded = set(json.loads(marker.read_text("utf-8")))
        except (OSError, ValueError, TypeError):
            seeded = set()
        copied = 0
        for source in sorted(self.bundled_dir.iterdir()):
            if not (source.is_dir() and GAME_ID_RE.match(source.name) and (source / "game.json").is_file()):
                continue
            if source.name in seeded:
                self._refresh_game(source, target / source.name)
                self._add_score_support(source, target / source.name)
                continue
            destination = target / source.name
            if not destination.exists():
                shutil.copytree(source, destination, symlinks=False)
                copied += 1
            seeded.add(source.name)
        try:
            marker.write_text(json.dumps(sorted(seeded)), "utf-8")
        except OSError:
            pass
        return copied

    @staticmethod
    def _refresh_game(source, destination):
        """Overwrite an installed game once when the bundled copy has a higher "rev" and drop files the bundled
        copy no longer ships (replacing a game must leave no stale code or assets behind).  Deleted games stay deleted."""
        try:
            new = json.loads((source / "game.json").read_text("utf-8")).get("rev", 0)
            old = json.loads((destination / "game.json").read_text("utf-8")).get("rev", 0)
            if new > old:
                shutil.copytree(source, destination, dirs_exist_ok=True)
                for path in sorted(destination.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                    if (source / path.relative_to(destination)).exists():
                        continue
                    if path.is_dir() and not path.is_symlink():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    @staticmethod
    def _add_score_support(source, destination):
        """Games installed by an older Filed have no scoring.  Add the bundled game's "score" settings to their game.json (and
        the one-line score hook some games need) without touching anything else you changed."""
        try:
            bundled = json.loads((source / "game.json").read_text("utf-8"))
            if not isinstance(bundled.get("score"), dict) or not (destination / "game.json").is_file():
                return
            installed = json.loads((destination / "game.json").read_text("utf-8"))
            if not isinstance(installed, dict) or "score" in installed:
                return
            installed["score"] = bundled["score"]
            for note in bundled.get("patches", []):
                if "scoreboard" in note and note not in installed.get("patches", []):
                    installed.setdefault("patches", []).append(note)
            for relative, old, new in SCORE_HOOKS.get(source.name, ()):
                path = destination / relative
                if path.is_file():
                    text = path.read_text("utf-8")
                    if old in text and new not in text:
                        path.write_text(text.replace(old, new, 1), "utf-8")
            (destination / "game.json").write_text(json.dumps(installed, indent=2, ensure_ascii=False) + "\n", "utf-8")
        except (OSError, ValueError, TypeError):
            pass

    def games(self, include_disabled=False):
        """Every valid game, ordered.  Folders with a broken game.json are reported in ``errors()``."""
        result, _ = self._scan(include_disabled)
        return result

    def errors(self):
        return self._scan(True)[1]

    def _scan(self, include_disabled):
        games, errors = [], {}
        try:
            folders = sorted(p for p in self.directory.iterdir() if p.is_dir() and not p.is_symlink())
        except OSError:
            return games, errors
        for folder in folders:
            if not GAME_ID_RE.match(folder.name):
                continue
            if folder.name in RESERVED_IDS:
                if (folder / "game.json").exists():
                    errors[folder.name] = "this folder name is used by the arcade itself, rename it"
                continue
            try:
                config = read_game_config(folder)
            except (ValueError, OSError) as exc:
                if (folder / "game.json").exists():
                    errors[folder.name] = str(exc)
                continue
            if not config["enabled"] and not include_disabled:
                continue
            config["id"], config["dir"] = folder.name, folder
            games.append(config)
        games.sort(key=lambda g: (g["order"], g["title"].casefold(), g["id"]))
        return games, errors

    def game(self, game_id):
        if not GAME_ID_RE.match(str(game_id or "")):
            return None
        for item in self.games():
            if item["id"] == game_id:
                return item
        return None

    # ---- tokens ----------------------------------------------------------------------
    def make_token(self, uid, now=None):
        expires = int((time.time() if now is None else now)) + TOKEN_TTL
        body = "%d.%d" % (int(uid), expires)
        return body + "." + self._sign(body)

    def _sign(self, body):
        return hmac.new(self.host.secret, ("arcade:" + body).encode("ascii"), hashlib.sha256).hexdigest()[:32]

    def check_token(self, token, now=None):
        match = re.fullmatch(r"(\d{1,12})\.(\d{1,12})\.([0-9a-f]{32})", str(token or ""))
        if not match:
            return None
        body = "%s.%s" % (match.group(1), match.group(2))
        if not hmac.compare_digest(self._sign(body), match.group(3)):
            return None
        if int(match.group(2)) < (time.time() if now is None else now):
            return None
        return int(match.group(1))

    # ---- saved data ------------------------------------------------------------------
    def _ensure_schema(self, db):
        if not self._schema_ready:
            db.execute("CREATE TABLE IF NOT EXISTS arcade_saves (user_id INTEGER NOT NULL, game_id TEXT NOT NULL, "
                       "data TEXT NOT NULL, updated_at INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, game_id))")
            self._schema_ready = True

    def load_save(self, uid, game_id):
        try:
            with self.host.db() as db:
                self._ensure_schema(db)
                row = db.execute("SELECT data FROM arcade_saves WHERE user_id=? AND game_id=?", (uid, game_id)).fetchone()
            data = json.loads(row["data"]) if row else {}
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def store_save(self, uid, game_id, payload):
        if not isinstance(payload, dict):
            raise ValueError("Invalid save data")
        clean = {}
        for key in ("ls", "ck"):
            value = payload.get(key, {})
            if not isinstance(value, dict) or len(value) > MAX_SAVE_KEYS:
                raise ValueError("Invalid save data")
            clean[key] = {}
            for name, item in value.items():
                if not isinstance(name, str) or not isinstance(item, str) or len(name) > 200:
                    raise ValueError("Invalid save data")
                clean[key][name] = item
        text = json.dumps(clean, separators=(",", ":"))
        if len(text.encode("utf-8")) > MAX_SAVE_BYTES:
            raise ValueError("Saved data is too large")
        with self.host.db() as db:
            self._ensure_schema(db)
            if not clean["ls"] and not clean["ck"]:
                db.execute("DELETE FROM arcade_saves WHERE user_id=? AND game_id=?", (uid, game_id))
            else:
                db.execute("INSERT INTO arcade_saves(user_id,game_id,data,updated_at) VALUES(?,?,?,?) "
                           "ON CONFLICT(user_id,game_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                           (uid, game_id, text, int(time.time())))

    # ---- request routing -------------------------------------------------------------
    def handle(self, handler, parsed, method):
        """Return True when the request was answered here."""
        match = ARCADE_PATH_RE.match(parsed.path)
        if not match:
            return False
        sub = (match.group(1) or "").strip("/")
        try:
            if sub.startswith("play/"):
                return self._play(handler, sub[5:], method)
            session = self.host.session_for(handler)
            if not session:
                handler.redirect("/chat?" + urlencode({"next": handler.path}))
                return True
            return self._app(handler, sub, method, session)
        except Exception:
            traceback.print_exc()
            self._error(handler, "The arcade hit an error.", 500)
            return True

    def _error(self, handler, message, status=404):
        handler.respond_page("Arcade", self.host.top_bar('<a href="/">Files</a> / <a href="%s">Arcade</a>' % FOLDER_URL)
                             + '<p class="error">%s</p><p><a href="%s">Back to the arcade</a></p>'
                             % (html.escape(message), FOLDER_URL), status)

    def _app(self, handler, sub, method, session):
        uid = int(session["uid"])
        query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
        if method == "GET":
            if sub == "":
                handler.redirect(FOLDER_URL)  # the arcade is just the games/arcade folder
                return True
            if sub == "scoreboard":
                body = self.host.top_bar(self._crumb("Scoreboard")) + self.scores.scoreboard_page_html(uid, self.host.csrf(handler))
                handler.respond_page("Arcade scoreboard", body)
                return True
            if sub == "duels":
                body = self.host.top_bar(self._crumb("Duels")) + self.scores.duels_page_html(uid, self.host.csrf(handler))
                handler.respond_page("Arcade duels", body)
                return True
            if sub == "api":
                return self._api(handler)
            if sub == "api/notifications":
                try:
                    after = int(query.get("after", ["0"])[0] or 0)
                except ValueError:
                    after = 0
                bootstrap = query.get("bootstrap", ["0"])[0] == "1"
                return self._send_json(handler, self.scores.notifications(uid, after, bootstrap))
            if sub == "api/scoreboard":
                return self._send_json(handler, self.scores.scoreboard_json())
            if sub == "api/scores":
                item = self.game((query.get("game", [""])[0] or "").lower())
                if not item or not item.get("score"):
                    return self._send_json(handler, {"ok": False, "error": "That game has no scores."}, 404)
                return self._send_json(handler, self.scores.board_json(item, query.get("board", [""])[0]))
            if sub.startswith("thumb/"):
                return self._thumb(handler, sub[6:])
        parts = sub.split("/")
        if method == "POST" and parts == ["duels", "create"]:
            return self._duel_create(handler, uid)
        if method == "POST" and parts == ["records", "reset"]:
            return self._record_reset(handler, uid)
        if method == "POST" and len(parts) == 3 and parts[0] == "duels" and parts[1].isdigit():
            return self._duel_action(handler, uid, int(parts[1]), parts[2])
        if method == "GET" and len(parts) == 1:
            if not self.game(parts[0]):
                return self._game_page(handler, parts[0], uid)  # shows the not-found page
            handler.redirect(self.game_url(parts[0], query.get("board", [""])[0]))
            return True
        if method == "POST" and len(parts) == 2 and parts[1] == "reset":
            return self._reset(handler, parts[0], uid)
        if method == "POST" and len(parts) == 2 and parts[1] == "score":
            return self._score_post(handler, uid, parts[0])
        self._error(handler, "Not found")
        return True

    def _duel_create(self, handler, uid):
        try:
            fields = self._form(handler)
            game_id = fields.get("game", "")
            board = fields.get("board", "")
            if not game_id and fields.get("game_board"):
                parts = fields["game_board"].split("|", 1)
                if len(parts) == 2:
                    game_id, board = parts
            self.scores.create_duel(uid, int(fields.get("opponent", "0")), game_id, board)
        except (ValueError, TypeError) as exc:
            self._error(handler, str(exc), 400)
            return True
        handler.redirect("/arcade/duels")
        return True

    def _duel_action(self, handler, uid, duel_id, action):
        try:
            self._form(handler)
            self.scores.duel_action(duel_id, uid, action)
        except ValueError as exc:
            self._error(handler, str(exc), 400)
            return True
        handler.redirect("/arcade/duels")
        return True

    def _record_reset(self, handler, uid):
        """Remove one player's results from one game board; only configured root users may do so."""
        if not self.scores.can_manage_records(uid):
            self._error(handler, "Only root users can reset arcade records.", 403)
            return True
        try:
            fields = self._form(handler)
            game_id = str(fields.get("game", "") or "").strip().lower()
            item = self.game(game_id)
            if not item or not item.get("score"):
                raise ValueError("That scored game was not found.")
            board = self.scores.normalize_board(item, fields.get("board", ""))
            if not board:
                raise ValueError("Choose a valid board for that game.")
            try:
                target_uid = int(fields.get("user", "0"))
            except (TypeError, ValueError):
                target_uid = 0
            if target_uid <= 0:
                raise ValueError("Choose a valid player record.")
            removed = self.scores.remove_scores(game_id, target_uid, board)
            if not removed:
                raise ValueError("That player has no score on this board.")
            changed = getattr(self.host, "scores_changed", None)
            if callable(changed):
                changed()
            return_to = fields.get("return_to", "")
            allowed_return = {"/arcade/scoreboard", self.game_url(game_id, board)}
            handler.redirect(return_to if return_to in allowed_return else "/arcade/scoreboard")
        except (ValueError, TypeError) as exc:
            self._error(handler, str(exc), 400)
        return True

    @staticmethod
    def _send_json(handler, payload, status=200):
        handler.send_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8",
                           status=status, headers=[("Cache-Control", "no-store")])
        return True

    def _form(self, handler):
        """A urlencoded POST body as {name: first value}, after checking the csrf token."""
        fields = parse_qs(handler.read_body(8 * 1024).decode("utf-8", "replace"), keep_blank_values=True)
        if not hmac.compare_digest(fields.get("csrf", [""])[0], self.host.csrf(handler)):
            raise ValueError("Invalid request token")
        return {key: values[0] for key, values in fields.items() if values}

    # ---- pages -----------------------------------------------------------------------
    @staticmethod
    def game_url(game_id, board="", duel_id=None):
        """A game lives at its real folder path, so it is part of the normal file/folder system."""
        query = {"path": ARCADE_REL + "/" + game_id}
        if board:
            query["board"] = board
        if duel_id:
            query["duel"] = int(duel_id)
        return "/?" + urlencode(query)

    def _crumb(self, title=None):
        crumb = '<a href="/">Files</a> / <a href="/?path=games">games</a> / '
        if title:
            return crumb + '<a href="/?path=games%%2Farcade">arcade</a> / %s' % html.escape(title)
        return crumb + "arcade"

    def show_game(self, handler, game_id, query=None):
        """Render a game page for the file browser route (/?path=games/arcade/<id>)."""
        session = self.host.session_for(handler)
        if not session:
            handler.redirect("/chat?" + urlencode({"next": handler.path}))
            return True
        board = ((query or {}).get("board", [""]) or [""])[0]
        duel_id = ((query or {}).get("duel", [""]) or [""])[0]
        try:
            return self._game_page(handler, game_id, session["uid"], board=board, duel_id=duel_id)
        except Exception:
            traceback.print_exc()
            self._error(handler, "The arcade hit an error.", 500)
            return True

    def show_scoreboard(self, handler):
        """Render the virtual scoreboard directory from the normal file-browser path."""
        session = self.host.session_for(handler)
        if not session:
            handler.redirect("/chat?" + urlencode({"next": handler.path}))
            return True
        try:
            body = self.host.top_bar(self._crumb("Scoreboard")) + self.scores.scoreboard_page_html(
                int(session["uid"]), self.host.csrf(handler))
            handler.respond_page("Arcade scoreboard", body)
        except Exception:
            traceback.print_exc()
            self._error(handler, "The arcade scoreboard hit an error.", 500)
        return True

    def _api(self, handler):
        payload = {"ok": True, "games": [{
            "id": g["id"], "title": g["title"], "description": g["description"], "author": g["author"],
            "license": g["license"], "source": g["source"], "tags": g["tags"], "controls": g["controls"],
            "url": self.game_url(g["id"]), "thumbnail": ("/arcade/thumb/" + g["id"]) if g["thumbnail"] else "",
        } for g in self.games()]}
        handler.send_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8")
        return True

    def _thumb(self, handler, game_id):
        item = self.game(game_id)
        target = resolve_inside(item["dir"], item["thumbnail"]) if item and item["thumbnail"] else None
        if not target:
            self._error(handler, "Not found")
            return True
        handler.send_bytes(target.read_bytes(), IMAGE_TYPES[target.suffix.lower()],
                           headers=[("Cache-Control", "private, max-age=3600")])
        return True

    def _game_page(self, handler, game_id, uid, board="", duel_id=None):
        item = self.game(game_id)
        if not item:
            self._error(handler, "That game was not found.")
            return True
        scoring = bool(item.get("score"))
        duel = None
        if duel_id not in (None, "", 0, "0"):
            duel = self.scores.get_duel(duel_id)
            try:
                duel_uid = int(uid)
                requested_duel = int(duel_id)
            except (TypeError, ValueError):
                duel_uid, requested_duel = 0, 0
            if (not duel or duel["id"] != requested_duel or duel["status"] != "accepted"
                    or int(duel["expires_at"]) < int(time.time())
                    or duel_uid not in (int(duel["challenger_id"]), int(duel["opponent_id"]))
                    or duel["game_id"] != item["id"]):
                self._error(handler, "That duel is not available to this account.")
                return True
            board = duel["board"]
        board = self.scores.normalize_board(item, board) if scoring else ""
        if duel and board != duel["board"]:
            self._error(handler, "This game board does not match the duel.")
            return True
        token = self.make_token(uid)
        src = "/arcade/play/%s/%s/%s" % (token, item["id"], quote(item["entry"], safe="/"))
        if board:
            src += "?" + urlencode({"board": board})
        csrf = self.host.csrf(handler)
        facts = []
        if item["author"]:
            facts.append("<li><strong>By:</strong> %s</li>" % html.escape(item["author"]))
        if item["license"]:
            facts.append("<li><strong>License:</strong> %s</li>" % html.escape(item["license"]))
        if item["source"]:
            facts.append('<li><strong>Source:</strong> <a href="%s" target="_blank" rel="noopener noreferrer">%s</a></li>'
                         % (html.escape(item["source"], quote=True), html.escape(item["source"])))
        header = ""
        extras = ""
        relay = ""
        duel_submitted = False
        chess = bool(item.get("chess"))  # chess scores are recorded server-side when a match settles; the page never reports
        if scoring:
            extras = self.scores.game_board_html(item, uid, board, csrf)
            if duel:
                is_challenger = int(uid) == int(duel["challenger_id"])
                opponent_id = int(duel["opponent_id"] if is_challenger else duel["challenger_id"])
                opponent_name = self.scores.names([opponent_id]).get(opponent_id, "another player")
                your_score = duel["challenger_score"] if is_challenger else duel["opponent_score"]
                duel_submitted = bool(duel["challenger_final"] if is_challenger else duel["opponent_final"])
                detail = ("Result submitted" if duel_submitted else
                          "Best: %s" % html.escape(format_value(item, your_score)) if your_score is not None else "")
                header += ('<div class="arcade-duel-banner"><strong>Duel vs %s</strong>%s</div>' %
                           (html.escape(opponent_name), "<span>%s</span>" % detail if detail else ""))
            elif not chess:
                extras += ('<section class="arcade-section arcade-game-challenge"><h2>Challenge a player</h2>'
                           + self.scores.challenge_form_html(uid, csrf, item, board) + '</section>')
            if not duel_submitted and not chess:
                header += '<p id="arcade-score-status" class="arcade-status"></p>'
                relay = self.scores.relay_script(item, csrf, secrets.token_hex(8), board, duel["id"] if duel else None)
        stage = ('<div class="arcade-duel-waiting">Result submitted. Waiting for the other player.</div>'
                 if duel_submitted else
                 '<div class="arcade-stage"><iframe id="arcade-frame" title="%s" src="%s" '
                 'sandbox="allow-scripts allow-pointer-lock allow-modals" allow="autoplay; fullscreen; gamepad" '
                 'referrerpolicy="no-referrer" style="height:%dpx"></iframe></div>'
                 % (html.escape(item["title"], quote=True), html.escape(src, quote=True), item["height"]))
        fullscreen_link = "" if duel_submitted else '<a href="#" id="arcade-fullscreen">Fullscreen</a> &nbsp; '
        fullscreen_script = "" if duel_submitted else (
            '<script type="text/javascript">(function(){var f=document.getElementById("arcade-frame");'
            'function focusGame(){try{f.focus();}catch(e){}}f.addEventListener("load",focusGame);'
            'var b=document.getElementById("arcade-fullscreen");b.onclick=function(e){e.preventDefault();'
            'var r=f.requestFullscreen||f.webkitRequestFullscreen||f.mozRequestFullScreen;if(r){r.call(f);focusGame();}};'
            'f.parentNode.addEventListener("click",focusGame);})();</script>')
        body = (
            self.host.top_bar(self._crumb(item["title"]))
            + stage
            + header
            + '<div class="arcade-info"><ul>%s</ul><p>'
              '%s'
              '<form method="post" action="/arcade/%s/reset" class="arcade-reset" '
              'onsubmit="return confirm(\'Forget your saved scores and settings for this game?\');">'
              '<input type="hidden" name="csrf" value="%s"><button type="submit" class="link-button">Reset saved data</button>'
              '</form></p></div>' % ("".join(facts), fullscreen_link,
                                    item["id"], html.escape(csrf, quote=True))
            + extras
            + '<p class="arcade-nav"><a href="/arcade/scoreboard">Overall scoreboard</a> &nbsp; '
              '<a href="/arcade/duels">Your duels</a> &nbsp; <a href="%s">All arcade games</a></p>' % FOLDER_URL
            + fullscreen_script
            + relay
        )
        handler.respond_page(item["title"], body)
        return True

    # ---- scores ------------------------------------------------------------
    def _score_post(self, handler, uid, game_id):
        item = self.game(game_id)
        try:
            if not item:
                raise ValueError("That game was not found.")
            payload = json.loads(handler.read_body(4096).decode("utf-8"))
            if not isinstance(payload, dict) or not hmac.compare_digest(str(payload.get("csrf", "")), self.host.csrf(handler)):
                raise ValueError("Invalid request token")
            return self._send_json(handler, self.scores.submit(uid, item, payload))
        except (ValueError, UnicodeDecodeError) as exc:
            return self._send_json(handler, {"ok": False, "error": str(exc)}, 400)

    def _reset(self, handler, game_id, uid):
        try:
            fields = {}
            fields = parse_qs(handler.read_body(8 * 1024).decode("utf-8", "replace"), keep_blank_values=True)
            if not hmac.compare_digest(fields.get("csrf", [""])[0], self.host.csrf(handler)):
                raise ValueError("Invalid request token")
            if not self.game(game_id):
                raise ValueError("That game was not found.")
            with self.host.db() as db:
                self._ensure_schema(db)
                db.execute("DELETE FROM arcade_saves WHERE user_id=? AND game_id=?", (uid, game_id))
        except ValueError as exc:
            self._error(handler, str(exc), 400)
            return True
        handler.redirect(self.game_url(game_id))
        return True

    # ---- game files ------------------------------------------------------------------
    def _play(self, handler, rest, method):
        parts = rest.split("/", 2)
        if len(parts) < 3:
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        token, game_id, relative = parts[0], parts[1], unquote(parts[2])
        uid = self.check_token(token)
        item = self.game(game_id) if uid else None
        if not item:
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        if relative == "__save":
            return self._play_save(handler, uid, item, method)
        if relative == "__theme.css":
            return self._play_theme(handler, uid, method)
        if relative.startswith("__chess/"):
            return self._play_chess(handler, uid, item, relative[len("__chess/"):], method)
        if relative.startswith("__filedle/"):
            return self._play_filedle(handler, uid, item, relative[len("__filedle/"):], method)
        if relative.startswith("__draw/") and item.get("draw") and method == "POST":
            try:
                body = json.loads(handler.read_body(16384).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                body = {}
            status, payload = self.draw.api(uid, relative[len("__draw/"):], {}, body)
            handler.send_bytes(json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8",
                               status=status, headers=[("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")])
            return True
        if method not in ("GET", "HEAD"):
            handler.send_bytes(b"Method not allowed", "text/plain; charset=utf-8", status=405)
            return True
        target = resolve_inside(item["dir"], relative)
        if not target or target.name == "game.json" and "/" not in relative:
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        content_type = content_type_for(target)
        base_headers = [
            ("Content-Security-Policy", game_csp(item["allow_remote"])), ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "SAMEORIGIN"), ("Referrer-Policy", "no-referrer"),
            ("Access-Control-Allow-Origin", "*"), ("Cross-Origin-Resource-Policy", "cross-origin"),
        ]
        if content_type.startswith("text/html"):
            data = target.read_bytes()
            data = self._inject_shim(data, uid, item, token)
            self._send(handler, data, content_type, base_headers + [("Cache-Control", "no-store")])
        else:
            self._send_file(handler, target, content_type, base_headers + [("Cache-Control", "private, max-age=600")])
        return True

    def _inject_shim(self, data, uid, item, token):
        text = data.decode("utf-8", "replace")
        save_url = ("/arcade/play/%s/%s/__save" % (token, item["id"])) if item["save_data"] else None
        init = self.load_save(uid, item["id"]) if item["save_data"] else {}
        theme_href = "/arcade/play/%s/%s/__theme.css" % (quote(token, safe=""), quote(item["id"], safe=""))
        theme_link = '<link rel="stylesheet" type="text/css" href="%s">' % html.escape(theme_href, quote=True)
        shim = (theme_link + STORAGE_SHIM.replace("__URL__", json.dumps(save_url))
                .replace("__INIT__", json.dumps(init, separators=(",", ":")).replace("</", "<\\/")))
        controls_cfg = {"id": item["id"], "title": item["title"],
                        "binds": ARCADE_CONTROLS.get(item["id"], [])}
        if item["id"] == "chess":
            controls_cfg["pauseNote"] = "Online match clocks keep running while this local game view is paused."
        shim += PAUSE_SHIM.replace("__CFG__", json.dumps(controls_cfg, separators=(",", ":")).replace("</", "<\\/"))
        if item.get("score"):
            cfg = {key: item["score"][key] for key in ("read", "over", "board", "order")}
            shim += SCORE_SHIM.replace("__CFG__", json.dumps(cfg, separators=(",", ":")).replace("</", "<\\/"))
        head = re.search(r"<head[^>]*>", text, re.I)
        if head:
            text = text[:head.end()] + shim + text[head.end():]
        else:
            doctype = re.match(r"\s*<!doctype[^>]*>", text, re.I)
            at = doctype.end() if doctype else 0
            text = text[:at] + shim + text[at:]
        return text.encode("utf-8")

    def _play_save(self, handler, uid, item, method):
        if method != "POST" or not item["save_data"]:
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        try:
            payload = json.loads(handler.read_body(MAX_SAVE_BYTES + 1024).decode("utf-8"))
            self.store_save(uid, item["id"], payload)
            status, body = 200, b'{"ok":true}'
        except (ValueError, UnicodeDecodeError) as exc:
            status, body = 400, json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
        handler.send_bytes(body, "application/json; charset=utf-8", status=status,
                           headers=[("Access-Control-Allow-Origin", "*")])
        return True

    def _play_theme(self, handler, uid, method):
        """The viewer's account theme as a stylesheet (:root variables), so a sandboxed game can look like the rest of Filed."""
        if method not in ("GET", "HEAD"):
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        css = ""
        theme = getattr(self.host, "theme_css", None)
        if theme:
            try:
                css = str(theme(uid) or "")
            except Exception:
                css = ""
        handler.send_bytes(css.encode("utf-8"), "text/css; charset=utf-8",
                           headers=[("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")])
        return True

    def _play_chess(self, handler, uid, item, action, method):
        """Online chess for games that ask for it ("chess": true in game.json).  The signed play token names the account."""
        if not item.get("chess") or method not in ("GET", "POST") or not re.fullmatch(r"[a-z]{1,12}", action):
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        query = {key: values[0] for key, values in parse_qs(urlsplit(handler.path).query).items() if values}
        body = None
        if method == "POST":
            try:
                body = json.loads(handler.read_body(4096).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                body = {}
        status, payload = self.chess.api(uid, action, method, query, body)
        handler.send_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8",
                           status=status, headers=[("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")])
        return True

    def _play_filedle(self, handler, uid, item, action, method):
        """Filedle (the Filed wordle) for games that ask for it ("filedle": true in game.json).  The signed play token names the account."""
        if not item.get("filedle") or method not in ("GET", "POST") or not re.fullmatch(r"[a-z]{1,12}", action):
            handler.send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return True
        query = {key: values[0] for key, values in parse_qs(urlsplit(handler.path).query).items() if values}
        body = None
        if method == "POST":
            try:
                body = json.loads(handler.read_body(4096).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                body = {}
        status, payload = self.filedle.api(uid, action, method, query, body)
        handler.send_bytes(json.dumps(payload, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8",
                           status=status, headers=[("Cache-Control", "no-store"), ("Access-Control-Allow-Origin", "*")])
        return True

    def _send(self, handler, data, content_type, headers):
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(data)))
        for key, value in headers:
            handler.send_header(key, value)
        handler.end_headers()
        if handler.command != "HEAD":
            handler.wfile.write(data)

    def _send_file(self, handler, target, content_type, headers):
        size = target.stat().st_size
        start, end, status = 0, size - 1, 200
        range_header = handler.headers.get("Range", "")
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip()) if range_header else None
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
            else:
                start = max(0, size - int(match.group(2)))
            if start > end or start >= size:
                handler.send_response(416)
                handler.send_header("Content-Range", "bytes */%d" % size)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            status = 206
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Content-Length", str(end - start + 1 if size else 0))
        if status == 206:
            handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        for key, value in headers:
            handler.send_header(key, value)
        handler.end_headers()
        if handler.command == "HEAD" or not size:
            return
        with open(target, "rb") as stream:
            stream.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = stream.read(min(65536, remaining))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                remaining -= len(chunk)


def arcade_protected(relative_path):
    """True for paths inside games/arcade: only superusers and the admin tab may change those."""
    normalized = str(relative_path or "").replace("\\", "/").strip("/")
    return normalized == ARCADE_REL or normalized.startswith(ARCADE_REL + "/")
