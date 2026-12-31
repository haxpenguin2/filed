import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server

ROOT = Path(server.__file__).parents[1]


class AccountThemeCustomizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice');
                CREATE TABLE chat_user_profiles(
                    user_id INTEGER PRIMARY KEY,
                    avatar_storage_name TEXT NOT NULL DEFAULT '',
                    avatar_mime TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_roles(
                    role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
                    self_assignable INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL);
                CREATE TABLE chat_user_preferences(user_id INTEGER PRIMARY KEY, sound_autoplay INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL DEFAULT 0);
            """)
        patcher = mock.patch.object(server, "CHAT_DB_PATH", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_profile_migration_adds_theme_json_without_replacing_avatar_metadata(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_user_profiles(user_id,avatar_storage_name,avatar_mime,updated_at) VALUES(1,'avatar.png','image/png',9)")
            server.ensure_chat_user_profile_columns(db)
            row = db.execute("SELECT avatar_storage_name,avatar_mime,theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["avatar_mime"], "image/png")
        self.assertEqual(row["theme_colors"], "")

    def test_default_theme_has_every_editable_color(self):
        values = server.account_theme_values("")
        self.assertEqual(set(values), set(server.THEME_COLOR_KEYS))
        self.assertGreaterEqual(len(values), 25)
        self.assertEqual(values["page_background"], "#111111")

    def test_creator_presets_define_complete_valid_palettes(self):
        self.assertEqual(set(server.CREATOR_THEME_PRESETS), {"filed", "win95", "light", "modern", "aero"})
        self.assertEqual(server.creator_theme_values("filed"), dict(server.THEME_COLOR_DEFAULTS))
        for preset_id in server.CREATOR_THEME_PRESETS:
            values = server.creator_theme_values(preset_id)
            self.assertEqual(set(values), set(server.THEME_COLOR_KEYS))
            for value in values.values():
                self.assertRegex(value, r"^#[0-9a-f]{6}$")
        self.assertEqual(server.creator_theme_values("not-a-theme"), None)

    def test_theme_preset_metadata_rejects_unknown_or_non_string_values(self):
        self.assertEqual(server.account_theme_preset_id('{"creator_theme":"filed"}'), "filed")
        self.assertEqual(server.account_theme_preset_id('{"creator_theme":"win95"}'), "win95")
        self.assertEqual(server.account_theme_preset_id('{"creator_theme":"unknown"}'), "")
        self.assertEqual(server.account_theme_preset_id('{"creator_theme":[]}'), "")

    def test_invalid_saved_theme_values_are_ignored_when_rendering(self):
        values = server.account_theme_values(json.dumps({
            "page_background": "red",
            "link": "#Ab12Ef",
            "unknown": "#123456",
        }))
        self.assertEqual(values["page_background"], "#111111")
        self.assertEqual(values["link"], "#ab12ef")
        self.assertNotIn("unknown", values)

    def test_theme_css_only_contains_validated_hex_colors_and_aliases(self):
        values = server.account_theme_values(json.dumps({"page_background": "#123456", "link": "#abcdef"}))
        css = server.account_theme_css(values)
        self.assertIn("--links-bg:#123456", css)
        self.assertIn("--filed-ui-bg:#123456", css)
        self.assertIn("--theme-link:#abcdef", css)
        self.assertNotIn("red", css)

    def test_account_page_contains_full_grouped_color_editor_and_live_preview(self):
        with mock.patch.object(server, "account_aboutme_candidates", return_value=[]), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"):
            class FakeHandler:
                def respond_page(self, title, body, status=200, headers=None):
                    self.title, self.body, self.status = title, body, status
                def redirect(self, location):
                    self.location = location
            handler = FakeHandler()
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn('id="account-theme-form"', handler.body)
        self.assertIn('action="/account/theme"', handler.body)
        self.assertIn('id="account-theme-preview"', handler.body)
        self.assertIn('name="creator_theme" value="filed"', handler.body)
        self.assertIn("Page and panels", handler.body)
        self.assertIn("Chat and status", handler.body)
        self.assertIn("Creator-made themes", handler.body)
        self.assertIn("Filed Default", handler.body)
        self.assertIn("Currently selected", handler.body)
        self.assertIn("Windows 95", handler.body)
        self.assertIn("Light Mode", handler.body)
        self.assertIn("Modern", handler.body)
        self.assertIn("Aero Glass", handler.body)
        for key in server.THEME_COLOR_KEYS:
            self.assertIn('name="%s"' % key, handler.body)
        self.assertIn("Save color scheme", handler.body)
        self.assertIn("Reset to Filed defaults", handler.body)

    def test_save_theme_persists_all_color_fields_to_current_account(self):
        values = dict(server.THEME_COLOR_DEFAULTS)
        values["page_background"] = "#123456"
        values["link"] = "#abcdef"
        from urllib.parse import urlencode
        body = urlencode({"csrf": "csrf", "theme_action": "save", **values}).encode()

        class FakeHandler:
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        self.assertEqual(handler.location, "/account?theme=saved#colors")
        with server.chat_db() as db:
            row = db.execute("SELECT theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        saved = json.loads(row["theme_colors"])
        self.assertEqual(saved["page_background"], "#123456")
        self.assertEqual(saved["link"], "#abcdef")
        self.assertEqual(set(saved), set(server.THEME_COLOR_KEYS))

    def test_creator_preset_action_saves_palette_and_preset_id_to_account(self):
        from urllib.parse import urlencode
        body = urlencode({"csrf": "csrf", "theme_action": "preset:win95"}).encode()

        class FakeHandler:
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        self.assertEqual(handler.location, "/account?theme=preset#colors")
        with server.chat_db() as db:
            row = db.execute("SELECT theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        saved = json.loads(row["theme_colors"])
        self.assertEqual(saved["creator_theme"], "win95")
        self.assertEqual(saved["page_background"], "#008080")
        self.assertEqual(saved["text"], "#000000")

    def test_creator_theme_style_marks_authenticated_document(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            values = server.creator_theme_values("modern")
            values["creator_theme"] = "modern"
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,?,1)",
                (json.dumps(values),),
            )
        style = server.account_theme_style_for_user(1)
        self.assertIn("--theme-page-bg:#101722", style)
        self.assertIn('setAttribute("data-filed-theme","modern")', style)

    def test_reset_restores_defaults_without_dropping_profile(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute("INSERT INTO chat_user_profiles(user_id,avatar_storage_name,theme_colors,updated_at) VALUES(1,'keep.png','{\"link\":\"#abcdef\"}',1)")

        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&theme_action=reset"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        self.assertEqual(handler.location, "/account?theme=reset#colors")
        with server.chat_db() as db:
            row = db.execute("SELECT avatar_storage_name,theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["avatar_storage_name"], "keep.png")
        self.assertEqual(row["theme_colors"], "")

    def test_bad_color_is_rejected_without_changing_saved_scheme(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute("INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,'{}',1)")
        from urllib.parse import urlencode
        values = dict(server.THEME_COLOR_DEFAULTS)
        values["link"] = "url(javascript:alert(1))"
        body = urlencode({"csrf": "csrf", "theme_action": "save", **values}).encode()

        class FakeHandler:
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        self.assertEqual(handler.status, 400)
        with server.chat_db() as db:
            row = db.execute("SELECT theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["theme_colors"], "{}")


    def test_aero_glass_uses_editable_palette_while_preserving_glass_surfaces(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        aero_palette_layer = css[css.rfind("Filed 1.2.168: Aero Glass keeps its translucent chrome"):]
        self.assertIn('html[data-filed-theme="aero"] body', aero_palette_layer)
        for variable in (
            "--theme-page-bg", "--theme-panel-bg", "--theme-raised-bg",
            "--theme-input-bg", "--theme-button-bg", "--theme-button-hover",
            "--theme-border", "--theme-text", "--theme-muted", "--theme-link",
            "--theme-link-hover", "--theme-accent", "--theme-row-hover",
            "--theme-mention-bg", "--theme-quote-accent", "--theme-visited",
            "--theme-drop-bg", "--theme-drop-border", "--theme-media-bg", "--theme-code-text",
        ):
            self.assertIn(variable, aero_palette_layer)
        self.assertIn("backdrop-filter:blur(14px)", aero_palette_layer)
        self.assertIn("color-mix(in srgb", aero_palette_layer)
        self.assertIn("#chat-meme-picker.chat-meme-fullscreen", aero_palette_layer)

    def test_user_theme_style_is_included_in_authenticated_page_head(self):
        class FakeHandler:
            def authenticated(self):
                return "token"
            def send_bytes(self, data, content_type="text/html; charset=utf-8", status=200, headers=None):
                self.data = data.decode("utf-8")
        handler = FakeHandler()
        with mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}), \
             mock.patch.object(server, "voice_panel_html", return_value=""), \
             mock.patch.object(server, "account_theme_style_for_user", return_value='<style id="filed-account-theme">:root{--theme-page-bg:#123456}</style>'):
            server.Handler.respond_page(handler, "Test", "<p>hello</p>")
        self.assertIn('<style id="filed-account-theme">:root{--theme-page-bg:#123456}</style></head>', handler.data)

    def test_stylesheet_uses_editable_palette_for_home_chat_controls_and_status(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn("body, #page { background-color:var(--theme-page-bg", css)
        self.assertIn(".chat-mention { color:var(--theme-mention-text", css)
        self.assertIn(".file-row.drop-target td, .path a.drop-target", css)
        self.assertIn(".chat-notification-panel", css)

    def test_theme_button_palette_does_not_override_chat_username_colors(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn("button:not(.chat-profile-name)", css)
        self.assertIn("button:not(.chat-profile-name):hover", css)
        self.assertIn("button:not(.chat-profile-name):focus-visible", css)
        self.assertNotIn("button, .button, input.button, .chat-toolbar button, .filed-video-button,\n.vc-toolbar button, .chat-tool-button {", css)

    def test_live_theme_preview_excludes_chat_profile_names_from_button_colors(self):
        source = (Path(server.__file__).parent / "server.py").read_text(encoding="utf-8")
        self.assertIn("button:not(.chat-profile-name),.button,input.button{background:var(--theme-button-bg)", source)
        self.assertIn("button:not(.chat-profile-name):hover,.button:hover,input.button:hover", source)

    def test_creator_themes_cover_sound_picker_rows_search_and_actions(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('html[data-filed-theme]:not([data-filed-theme="filed"]) body #page #chat-app .chat-sound-picker', css)
        self.assertIn('body #page #chat-app .chat-sound-result {', css)
        self.assertIn('body #page #chat-app #chat-sound-search {', css)
        self.assertIn('body #page #chat-app .chat-sound-result-actions button {', css)
        self.assertIn('var(--theme-raised-bg', css)
        self.assertIn('var(--theme-panel-bg', css)
        self.assertIn('var(--theme-button-bg', css)

    def test_all_secondary_ui_surfaces_follow_active_theme_but_file_default_is_excluded(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('html[data-filed-theme]:not([data-filed-theme="filed"]) body #page :is(', css)
        for selector in (
            '.context-menu', '.chat-profile-card', '.chat-tool-tray', '.chat-notification-panel',
            '.role-file-content', '.soundboard-item', '.book-reader-controls',
            '.text-editor-source-pane', '.diag-card', '.notification-sound-slot',
        ):
            self.assertIn(selector, css)
        self.assertIn('html[data-filed-theme="aero"]:not([data-filed-theme="filed"]) body #page #chat-app .chat-sound-result', css)
        self.assertIn('html[data-filed-theme="win95"] body #page .chat-sound-result', css)

    def test_aero_keeps_glass_on_newly_themed_controls_and_surfaces(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('html[data-filed-theme="aero"]:not([data-filed-theme="filed"]) body #page #chat-app .chat-sound-picker', css)
        self.assertIn('html[data-filed-theme="aero"]:not([data-filed-theme="filed"]) body #page button:not(.quiet-button)', css)
        self.assertIn('linear-gradient(145deg,rgba(184,226,255,.18)', css)
        self.assertIn('backdrop-filter:blur(14px) saturate(155%)', css)



    def test_custom_color_save_keeps_the_active_creator_theme_treatment(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            values = server.creator_theme_values("win95")
            values["creator_theme"] = "win95"
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,?,1)",
                (json.dumps(values),),
            )
        from urllib.parse import urlencode
        submitted = dict(server.THEME_COLOR_DEFAULTS)
        submitted["page_background"] = "#123456"
        body = urlencode({"csrf": "csrf", "theme_action": "save", "creator_theme": "win95", **submitted}).encode()

        class FakeHandler:
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        with server.chat_db() as db:
            row = db.execute("SELECT theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        saved = json.loads(row["theme_colors"])
        self.assertEqual(saved["creator_theme"], "win95")
        self.assertEqual(saved["page_background"], "#123456")

    def test_filed_default_preset_can_be_selected_and_is_saved_explicitly(self):
        from urllib.parse import urlencode
        body = urlencode({"csrf": "csrf", "theme_action": "preset:filed"}).encode()

        class FakeHandler:
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_theme(handler, "token")
        self.assertEqual(handler.location, "/account?theme=preset#colors")
        with server.chat_db() as db:
            row = db.execute("SELECT theme_colors FROM chat_user_profiles WHERE user_id=1").fetchone()
        saved = json.loads(row["theme_colors"])
        self.assertEqual(saved["creator_theme"], "filed")
        self.assertEqual(server.account_theme_values(row["theme_colors"]), dict(server.THEME_COLOR_DEFAULTS))


    def test_filed_default_can_be_chosen_after_another_creator_theme(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            values = server.creator_theme_values("modern")
            values["creator_theme"] = "modern"
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,?,1)",
                (json.dumps(values),),
            )
        with mock.patch.object(server, "account_aboutme_candidates", return_value=[]), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"):
            class FakeHandler:
                def respond_page(self, title, body, status=200, headers=None):
                    self.title, self.body, self.status = title, body, status
                def redirect(self, location):
                    self.location = location
            handler = FakeHandler()
            server.Handler.account_page(handler, {"uid": 1}, "token")
        default_card = handler.body.split('<strong>Filed Default</strong>', 1)[1].split('</article>', 1)[0]
        self.assertIn('value="preset:filed"', default_card)
        self.assertIn("Use theme", default_card)

    def test_opened_chatfile_and_editor_surfaces_use_account_theme_variables(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        for selector in (
            ".chat-file-open-panel > .chat-document-panel",
            ".chat-document-panel .chat-document-toolbar",
            ".chat-file-open-panel .chat-transcript-wrap",
            ".chat-file-open-panel #chat-messages.chat-transcript",
            ".chat-document-panel .chat-compose",
            ".chat-document-panel .chat-action-toolbar button",
            ".text-editor-source-pane",
            ".text-editor-preview-pane",
            ".book-reader-controls",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, css)
        self.assertIn("background-color:var(--theme-panel-bg", css)
        self.assertIn('html[data-filed-theme="win95"] .chat-file-open-panel > .chat-document-panel', css)
        self.assertIn('html[data-filed-theme="light"] .chat-file-open-panel > .chat-document-panel', css)
        self.assertIn('html[data-filed-theme="modern"] .chat-file-open-panel > .chat-document-panel', css)
        self.assertIn('html[data-filed-theme="aero"] .chat-file-open-panel', css)
        self.assertIn("backdrop-filter:blur(14px)", css)
        self.assertIn('html:not([data-filed-theme="filed"]) .chat-file-open-panel', css)

    def test_accounts_without_custom_colors_mark_filed_default_as_selected(self):
        with mock.patch.object(server, "account_aboutme_candidates", return_value=[]), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"):
            class FakeHandler:
                def respond_page(self, title, body, status=200, headers=None):
                    self.title, self.body, self.status = title, body, status
                def redirect(self, location):
                    self.location = location
            handler = FakeHandler()
            server.Handler.account_page(handler, {"uid": 1}, "token")
        default_card = handler.body.split('class="account-theme-preset is-selected"', 1)[1].split('</article>', 1)[0]
        self.assertIn("Filed Default", default_card)
        self.assertIn("Currently selected", default_card)



    def test_aero_preset_sets_glass_theme_marker(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            values = server.creator_theme_values("aero")
            values["creator_theme"] = "aero"
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,?,1)",
                (json.dumps(values),),
            )
        style = server.account_theme_style_for_user(1)
        self.assertIn('--theme-page-bg:#09233d', style)
        self.assertIn('setAttribute("data-filed-theme","aero")', style)

    def test_default_theme_marks_document_to_keep_legacy_chat_surfaces(self):
        style = server.account_theme_style_for_user(1)
        self.assertIn('setAttribute("data-filed-theme","filed")', style)

    def test_customized_filed_palette_does_not_claim_legacy_default_marker(self):
        values = dict(server.THEME_COLOR_DEFAULTS)
        values["panel_background"] = "#123456"
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,theme_colors,updated_at) VALUES(1,?,1)",
                (json.dumps({**values, "creator_theme": "filed"}),),
            )
        style = server.account_theme_style_for_user(1)
        self.assertIn('setAttribute("data-filed-theme","custom")', style)

    def test_inline_text_previews_follow_each_non_default_theme(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('html[data-filed-theme="custom"] .inline-text-preview', css)
        for preset in ("win95", "light", "modern", "aero"):
            with self.subTest(preset=preset):
                self.assertIn('html[data-filed-theme="%s"] .inline-text-preview' % preset, css)
        self.assertIn('.inline-text-preview .text-document-path-link', css)
        self.assertIn('background:var(--theme-raised-bg', css)
        self.assertIn('backdrop-filter:blur(12px) saturate(155%)', css)

    def test_filed_default_inline_text_preview_keeps_legacy_style(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('.inline-text-preview {\n    font-size: 14px !important;', css)
        self.assertIn('background: #303030 !important;', css)
        self.assertIn('border-left: 3px solid #b9a2d6 !important;', css)
        self.assertNotIn('html[data-filed-theme="filed"] .inline-text-preview {', css)

    def test_aero_topbar_is_clear_with_individually_sized_navigation_tabs(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('html[data-filed-theme="aero"] .file-browser-top {', css)
        self.assertIn('background:transparent !important;', css)
        self.assertIn('html[data-filed-theme="aero"] body #page .file-browser-top .file-browser-nav a', css)
        self.assertIn('min-height:28px !important;', css)
        self.assertIn('box-sizing:border-box !important;', css)
        self.assertIn('flex-wrap:wrap !important;', css)

    def _palette(self, preset_id, **custom):
        values = server.creator_theme_values(preset_id)
        values.update(custom)
        return values

    def test_untouched_palette_carries_nothing_over(self):
        for mode in server.THEME_CARRY_MODES:
            with self.subTest(mode=mode):
                result, carried = server.translate_account_theme(
                    server.creator_theme_values("filed"), server.creator_theme_values("filed"),
                    server.creator_theme_values("light"), mode)
                self.assertEqual(result, server.creator_theme_values("light"))
                self.assertEqual(carried, 0)

    def test_start_clean_discards_custom_colors(self):
        current = self._palette("filed", link="#ff8800")
        result, carried = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("light"), "none")
        self.assertEqual(result, server.creator_theme_values("light"))
        self.assertEqual(carried, 0)

    def test_exact_mode_keeps_picked_colors_and_takes_the_rest_from_the_new_theme(self):
        current = self._palette("filed", link="#ff8800")
        result, carried = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("light"), "exact")
        self.assertEqual(carried, 1)
        self.assertEqual(result["link"], "#ff8800")
        self.assertEqual(result["page_background"], server.creator_theme_values("light")["page_background"])

    def test_adapt_keeps_hue_but_fits_lightness_to_the_new_theme(self):
        current = self._palette("filed", link="#ff8800")
        result, carried = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("light"), "adapt")
        self.assertEqual(carried, 1)
        picked_h, _picked_l, _picked_s = server._theme_hex_to_hls("#ff8800")
        new_h, new_l, _new_s = server._theme_hex_to_hls(result["link"])
        self.assertAlmostEqual(new_h, picked_h, delta=0.02)
        # Lightness comes from Light Mode's own link slot, so it stays readable there.
        self.assertAlmostEqual(new_l, server._theme_hex_to_hls(server.creator_theme_values("light")["link"])[1], delta=0.02)
        self.assertNotEqual(result["link"], "#ff8800")
        # Colors the account never touched come straight from the new theme.
        self.assertEqual(result["text"], server.creator_theme_values("light")["text"])

    def test_adapt_mirrors_a_brightness_tweak_when_switching_dark_to_light(self):
        current = self._palette("filed", text="#ffffff")  # brighter than Filed's #dddddd
        result, carried = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("light"), "adapt")
        self.assertEqual(carried, 1)
        light_text_l = server._theme_hex_to_hls(server.creator_theme_values("light")["text"])[1]
        # "More contrast" on dark means darker text on the light theme.
        self.assertLess(server._theme_hex_to_hls(result["text"])[1], light_text_l)

    def test_adapted_results_are_always_valid_palettes(self):
        for old_id in server.CREATOR_THEME_PRESETS:
            for new_id in server.CREATOR_THEME_PRESETS:
                with self.subTest(old=old_id, new=new_id):
                    current = {key: "#336699" for key in server.THEME_COLOR_KEYS}
                    result, _carried = server.translate_account_theme(
                        current, server.creator_theme_values(old_id), server.creator_theme_values(new_id), "adapt")
                    self.assertEqual(set(result), set(server.THEME_COLOR_KEYS))
                    for value in result.values():
                        self.assertRegex(value, r"^#[0-9a-f]{6}$")

    def test_invalid_submitted_colors_are_ignored_when_carrying_over(self):
        current = {"link": "red", "text": "#12345", "accent": "#ff00ff"}
        result, carried = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("modern"), "exact")
        self.assertEqual(carried, 1)
        self.assertEqual(result["link"], server.creator_theme_values("modern")["link"])
        self.assertEqual(result["accent"], "#ff00ff")

    def test_round_trip_through_another_theme_restores_the_picked_hue(self):
        current = self._palette("filed", link="#ff8800", page_background="#1a0f2e")
        there, _ = server.translate_account_theme(
            current, server.creator_theme_values("filed"), server.creator_theme_values("light"), "adapt")
        back, _ = server.translate_account_theme(
            there, server.creator_theme_values("light"), server.creator_theme_values("filed"), "adapt")
        for key in ("link", "page_background"):
            with self.subTest(key=key):
                self.assertAlmostEqual(server._theme_hex_to_hls(back[key])[0], server._theme_hex_to_hls(current[key])[0], delta=0.03)

    def test_account_page_offers_the_carry_over_choice(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        for mode in server.THEME_CARRY_MODES:
            self.assertIn('name="theme_carry" value="%s"' % mode, source)
        self.assertIn("carried=%d", source)


if __name__ == "__main__":
    unittest.main()
