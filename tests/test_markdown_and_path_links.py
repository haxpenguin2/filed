import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class PathBreadcrumbTests(unittest.TestCase):
    def test_breadcrumb_links_every_folder_and_not_the_file(self):
        out = server.path_breadcrumb_html("docs/notes/readme.md")
        self.assertIn('href="/">/</a>', out)
        self.assertIn('href="/?path=docs">docs</a>', out)
        self.assertIn('href="/?path=docs%2Fnotes">notes</a>', out)
        self.assertIn('<span class="path-current">readme.md</span>', out)

    def test_admin_breadcrumb_uses_admin_listing(self):
        self.assertIn('href="/admin/files?path=a">a</a>', server.path_breadcrumb_html("a/b.txt", admin=True))

    def test_breadcrumb_escapes_names(self):
        self.assertNotIn("<img", server.path_breadcrumb_html('x/<img src=x>.txt'))

    def test_file_previews_are_not_markdown_rendered(self):
        cls = [c for c in vars(server).values() if isinstance(c, type) and hasattr(c, "preview_body")][0]
        handler = object.__new__(cls)
        body = handler.preview_body("a.md", "text/markdown", "/m", "/d", "/", text_content="# Hi", text_path="docs/a.md")
        self.assertIn('class="file-browser-top"', body)
        self.assertNotIn("<h1>", body)
        self.assertNotIn("markdown-body", body)


class ChatMarkdownSourceTests(unittest.TestCase):
    def test_chat_messages_use_markdown_renderer_without_italics(self):
        js = (Path(server.__file__).parent / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("renderMarkdownBody(bodyNode, message.body", js)
        self.assertNotIn("innerHTML = value", js.split("function renderMarkdownBody")[1].split("function showReplyBanner")[0])
        inline = js.split("function renderInlineMarkdown")[1].split("function renderMarkdownBody")[0]
        self.assertNotIn('document.createElement("em")', inline)
        self.assertNotIn('if (c === "_"', inline)
        self.assertNotIn('if (c === "*"', inline)


class HyperlinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = (base / "public").resolve()
        (self.root / "memes" / "sounds").mkdir(parents=True)
        (self.root / "notes.txt").write_text("hi", encoding="utf-8")
        self.db_path = base / "chat.sqlite3"
        sqlite3.connect(self.db_path).close()
        for name, value in (("ROOT", self.root), ("CHAT_DB_PATH", self.db_path)):
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add(self, uid, name, target):
        with server.chat_db() as db:
            server.ensure_user_hyperlinks_table(db)
            db.execute("INSERT INTO user_hyperlinks(user_id,name,target) VALUES(?,?,?)", (uid, name, target))

    def test_target_validation(self):
        self.assertEqual(server.clean_hyperlink_target("/memes/sounds/"), "memes/sounds")
        self.assertEqual(server.clean_hyperlink_target("notes.txt"), "notes.txt")
        self.assertEqual(server.clean_hyperlink_target("/"), "/")
        self.assertEqual(server.clean_hyperlink_target("https://example.com/x"), "https://example.com/x")
        for bad in ("", "../etc/passwd", "/missing", "javascript:alert(1)", "http://a b", "/memes/../../x"):
            with self.assertRaises(ValueError):
                server.clean_hyperlink_target(bad)

    def test_name_validation(self):
        self.assertEqual(server.clean_hyperlink_name("  My   memes "), "My memes")
        for bad in ("", "x" * 41, "bad\x00"):
            with self.assertRaises(ValueError):
                server.clean_hyperlink_name(bad)

    def test_href_for_folder_file_and_web(self):
        self.assertEqual(server.hyperlink_href("memes/sounds"), ("/?path=memes%2Fsounds", False))
        self.assertEqual(server.hyperlink_href("notes.txt"), ("/preview?path=notes.txt", False))
        self.assertEqual(server.hyperlink_href("https://e.com"), ("https://e.com", True))

    def test_injection_into_existing_nav_and_navless_bars(self):
        self.add(1, "Memes", "memes")
        self.add(2, "Other", "notes.txt")
        session = {"uid": 1}
        with_nav = '<div class="file-browser-top"><div class="path">x</div><div class="file-browser-nav"><a href="/account">Account</a></div></div>'
        out = server.inject_user_links(with_nav, session)
        self.assertIn('<div class="file-browser-nav"><a class="create-hyperlink" href="/hyperlinks">Create hyperlink</a>'
                      '<a class="custom-hyperlink" href="/?path=memes">Memes</a><a href="/account">Account</a>', out)
        self.assertNotIn("Other", out)
        navless = '<div class="file-browser-top"><div class="path">x</div></div>body'
        out2 = server.inject_user_links(navless, session)
        self.assertIn("Create hyperlink", out2)
        self.assertTrue(out2.endswith("</div></div>body"))
        self.assertEqual(server.inject_user_links("<p>no bar</p>", session), "<p>no bar</p>")
        self.assertEqual(server.inject_user_links(with_nav, None), with_nav)

    def test_link_names_are_escaped(self):
        self.add(1, "<b>x</b>", "memes")
        out = server.inject_user_links('<div class="file-browser-top"><div class="path">x</div></div>', {"uid": 1})
        self.assertNotIn("<b>x</b>", out)

    def test_split_link_preserves_the_current_page(self):
        body = '<div class="file-browser-top"><div class="path">folder</div><div class="file-browser-nav"><a href="/account">Account</a></div></div>'
        out = server.inject_user_links(body, {"uid": 1}, "/?path=memes%2Fsounds")
        self.assertIn('/split?left=%2F%3Fpath%3Dmemes%252Fsounds', out)
        self.assertIn('class="split-view-link"', out)

    def test_split_page_embeds_previous_location_and_fresh_homepage(self):
        handler = object.__new__(server.Handler)
        captured = {}
        handler.respond_page = lambda title, body: captured.update(title=title, body=body)
        handler.split_page({"left": ["/?path=memes%2Fsounds"]})
        self.assertEqual(captured["title"], "Split view")
        self.assertIn('src="/?path=memes%2Fsounds"', captured["body"])
        self.assertIn('title="Filed homepage" src="/"', captured["body"])
        handler.split_page({"left": ["https://example.com/"]})
        self.assertIn('src="/"', captured["body"])
        self.assertNotIn('src="https://example.com/"', captured["body"])

    def test_path_suggestions_follow_the_typed_parent_and_skip_hidden_items(self):
        (self.root / ".secret.txt").write_text("hidden", encoding="utf-8")
        suggestions = server.hyperlink_path_suggestions("memes/s", 1)
        self.assertEqual([item["value"] for item in suggestions], ["/memes/sounds/"])
        root_suggestions = server.hyperlink_path_suggestions("/", 1)
        self.assertNotIn("/.secret.txt", [item["value"] for item in root_suggestions])

    def test_routes_exist(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        for route in ('"/hyperlinks"', '"/hyperlinks/create"', '"/hyperlinks/delete"', '"/hyperlinks/suggest"', '"/split"'):
            self.assertIn(route, source)


if __name__ == "__main__":
    unittest.main()
