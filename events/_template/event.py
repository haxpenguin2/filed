"""Copy this folder (rename it, e.g. events/my-event/) to make a new event.
Folders starting with "_" are ignored by Filed, so this template never loads.

Your event is served at /events/<folder-name>. Link to it from any text file or chat
message by typing the path:  /events/my-event
"""
from filed.events import Event, Policy, redirect_to


class MyEvent(Event):
    title = "My Event"
    description = "One line shown on /events."

    def setup(self, api):
        # api.db() gives you your own SQLite file; api.config is config.json; api.dir is this folder.
        with api.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS plays(user_id INTEGER, at REAL)")

    def home(self, req):                      # GET /events/my-event  -> return HTML, a dict (JSON) or a Response
        return "<h2>Hello %s</h2>" % req.user.name

    def handle(self, req):                    # every other path/method under /events/my-event/...
        if req.method == "POST" and req.sub == "go":
            req.check_csrf()
            # Lock the player into the file browser for 2 minutes:
            req.api.start_session(req.user, 120, {"score": 0})
            return redirect_to("/")
        return None                           # None = 404

    # ---- only used while a session is running ----
    def session_policy(self, session):
        return Policy(allow_chat=False, allow_writes=False)

    def on_file_open(self, api, session, relative_path, kind):
        session.data["score"] = session.data.get("score", 0) + 1
        session.save()

    def hud(self, api, session):              # HTML for the side panel (refreshed every 3 s)
        return "Score: %d" % session.data.get("score", 0)

    def on_session_end(self, api, session, reason):   # reason: expired | ended | admin
        api.log("user %s finished with %s" % (session.user_id, session.data.get("score")))
