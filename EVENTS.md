# Filed events

An event is a folder in `events/` with an `event.py`. Filed never changes when you add one.
Folder names starting with `_` are ignored (`events/_template` is a starting point). Restart Filed after adding or editing an event's Python.

    events/my-event/
        event.py       your code (one Event subclass)
        config.json    optional settings, re-read live (api.config)
        static/        optional files, served at /events/my-event/assets/<file>

Link to an event from any text file or chat message by typing its path, e.g. `/events/file-hunt`.
`/events` lists everything installed. Settings: `FILED_EVENTS_DIR`, `FILED_EVENTS_DATA`, `FILED_EVENT_ADMINS` (comma-separated usernames).

## Event class (all optional)

| Method | When |
|---|---|
| `setup(api)` | once at startup (create tables) |
| `home(req)` | GET `/events/<slug>` |
| `handle(req)` | any other path or method under the slug; return `None` for 404 |
| `session_policy(session)` | return `Policy(allow_chat, allow_writes, allow_paths)` |
| `allow_request(api, session, method, path, query)` | full control of what a locked player may request (True/False/None) |
| `on_session_start / on_file_open / on_session_end` | session hooks (`kind` = preview or download; `reason` = expired, ended, admin) |
| `hud(api, session)` | HTML for the side panel, refreshed every 3 s |

Return an HTML string (wrapped in Filed's page and header), a dict/list (JSON), or `Response`, `html_response`, `json_response`, `redirect_to`.

## `req`
`method, sub, user (id, name, display_name), is_admin, session, csrf_field(), check_csrf(), get(name)` (query or form), `form, query, body, api`.
Always call `req.check_csrf()` on POST. Admins are usernames in `config.json` `"admins"` or `FILED_EVENT_ADMINS`.

## `api`
`db()` (your SQLite, use as a context manager), `config`, `dir`, `root`, `url(sub)`, `display_name(s)`, `log()`,
`state()` ("upcoming"/"open"/"closed"), `window()`, `set_window(opens, closes)`,
`start_session(user, seconds, data)`, `end_session(session, reason)`, `active_session(uid)`, `active_count()`.

## Event window
`config.json` may set `"opens_at"` / `"closes_at"` (ISO 8601, e.g. `"2026-12-25T18:00:00-07:00"`). An admin can override it live from the event page, no restart. After the end time nobody can start, and running sessions are cut off at that moment.

## Sessions
`start_session` locks that account into the policy for the given seconds (clamped to the event end time), shows the side panel, and survives restarts. One session per account at a time. The server enforces the time, and sessions are finalized even if the player closes the tab. Default policy: file browser and file viewers only; every write (POST) is blocked and chat files cannot be opened.

## File Hunt
`events/file-hunt/files.txt` is your list: `name.ext`, `folder/name.ext`, optional `| points`. Opening a file (preview or download) claims it. One attempt per account; ties go to the faster last find. Admins (usernames in `config.json`) get a window editor, a player Reset button, and a files.txt checker that flags names that don't exist.

## Deploying
1. First time only: push the 1.2.190 release as usual (`tools/filed-push.sh`, with the zip renamed `filed-1.2.190.zip`).
2. `tools/events-push.sh` copies `events/` to `~/.local/opt/events` on Main and restarts Filed. Use `--live` for `files.txt` / `config.json` edits (no restart needed).

## Where events live (1.2.190)

Events are folders in `events/` inside your files root (created automatically; `FILED_EVENTS_DIR` overrides it). The bundled events are copied in once, a deleted event stays deleted, and only superusers or the Admin tab can change that folder because it holds code. Event pages open at `/?path=events` and `/?path=events/<slug>`; `api.url()` returns that path, while sub-pages stay at `/events/<slug>/...`.
