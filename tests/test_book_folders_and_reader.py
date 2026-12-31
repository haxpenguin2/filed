import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, pairs=()):
        self.body = urlencode(pairs)
        self.sent = None
        self.redirected_to = None
        self.page = None

    def read_body(self, limit=64 * 1024):
        return self.body.encode("utf-8")

    def send_bytes(self, data, content_type, status=200, headers=None):
        self.sent = (data, content_type, status, headers)

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.page = (title, body, status)


class BookFolderTests(unittest.TestCase):
    def make_epub(self, path, include_nav=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", "application/epub+zip")
            archive.writestr("META-INF/container.xml", '''<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
 <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>''')
            package = '''<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
 <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Example Book</dc:title><dc:creator>Book Author</dc:creator></metadata>
 <manifest>
  <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
  <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
  {nav_item}
  <item id="css" href="styles/book.css" media-type="text/css"/>
  <item id="cover" href="images/cover.png" media-type="image/png"/>
 </manifest>
 <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>'''
            if include_nav:
                package = package.replace("{nav_item}", '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
            else:
                package = package.replace("  {nav_item}\n", "")
            archive.writestr("OEBPS/content.opf", package)
            if include_nav:
                archive.writestr("OEBPS/nav.xhtml", '''<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
 <body>
  <nav epub:type="toc"><h1>Contents</h1><ol>
   <li><a href="chapter1.xhtml">A Better Opening</a></li>
   <li><a href="chapter2.xhtml">The Final Chapter</a></li>
  </ol></nav>
  <nav epub:type="landmarks"><ol><li><a href="chapter1.xhtml">Cover</a></li></ol></nav>
 </body>
</html>''')
            archive.writestr("OEBPS/chapter1.xhtml", '''<html><head><link rel="stylesheet" href="styles/book.css"/><script>alert(1)</script></head>
<body><h1>Chapter One</h1><p onclick="bad()">Safe text <strong>bold</strong></p>
<img src="images/cover.png" alt="Cover"/><a href="chapter2.xhtml#start">Next</a></body></html>''')
            archive.writestr("OEBPS/chapter2.xhtml", '<html><body><h1 id="start">Chapter Two</h1><p>End.</p></body></html>')
            archive.writestr("OEBPS/styles/book.css", "body { font-size: 18px; } p { color: #ddd; }")
            archive.writestr("OEBPS/images/cover.png", b"PNGDATA")

    def test_mark_and_unmark_book_folder_uses_owned_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "assign_tree_owner") as assign_owner, \
                 mock.patch.object(server, "remove_file_owner_prefix") as remove_owner:
                self.assertTrue(server.set_book_folder(folder, True, 42))
                marker = folder / server.BOOK_FOLDER_MARKER_NAME
                self.assertTrue(marker.is_file())
                self.assertTrue(server.is_book_folder(folder))
                assign_owner.assert_called_once_with(marker, 42)
                self.assertTrue(server.set_book_folder(folder, False, 42))
                self.assertFalse(server.is_book_folder(folder))
                remove_owner.assert_called_once_with(marker)

    def test_book_folder_type_conflicts_and_nested_book_roots_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            music = root / "Music"
            books = root / "Books"
            nested = books / "Nested"
            music.mkdir()
            nested.mkdir(parents=True)
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "assign_tree_owner"):
                server.set_playlist_folder(music, True)
                with self.assertRaisesRegex(ValueError, "one media type"):
                    server.set_book_folder(music, True)
                server.set_book_folder(books, True)
                with self.assertRaisesRegex(ValueError, "nested inside"):
                    server.set_book_folder(nested, True)

    def test_mark_as_menu_hides_all_types_until_mark_as_is_opened(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            with mock.patch.object(server, "ROOT", root):
                menu = server.folder_mark_menu_html(folder, "Books", "csrf")
            self.assertIn('aria-expanded="false">Mark as</button>', menu)
            self.assertIn('class="menu-mark-options" hidden', menu)
            self.assertIn("Mark as book folder", menu)
            self.assertIn("playlist-setting", menu)
            self.assertIn("video-media-setting", menu)

    def test_epub_package_spine_is_parsed_and_chapter_html_is_sanitized(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            epub = folder / "example.epub"
            self.make_epub(epub)
            with mock.patch.object(server, "ROOT", root):
                server.set_book_folder(folder, True)
                metadata = server.parse_epub_book(epub)
                rendered = server.epub_chapter_document(epub, "Books/example.epub", 0)
            self.assertEqual(metadata["title"], "Example Book")
            self.assertEqual(metadata["author"], "Book Author")
            self.assertEqual(len(metadata["chapters"]), 2)
            self.assertIn("Chapter One", rendered)
            self.assertIn("/book/resource?", rendered)
            self.assertIn("/book/chapter?", rendered)
            self.assertNotIn("<script", rendered.lower())
            self.assertNotIn("onclick", rendered.lower())

    def test_epub3_toc_uses_contents_nav_not_landmarks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            epub = folder / "with-toc.epub"
            self.make_epub(epub, include_nav=True)
            metadata = server.parse_epub_book(epub)
            self.assertEqual([chapter["title"] for chapter in metadata["chapters"]], [
                "A Better Opening", "The Final Chapter"
            ])

    def test_epub_reader_includes_chapter_navigation_and_saved_position(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            epub = folder / "example.epub"
            self.make_epub(epub)
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "book_progress_for_user", return_value={
                "Books/example.epub": {"position": 1, "offset": 0.25}
            }):
                body = server.book_reader_body(epub, "Books/example.epub", "/", "/media?path=x", "/download?path=x", 42, "csrf")
            self.assertIn('data-format="epub"', body)
            self.assertIn('data-position="1"', body)
            self.assertIn('data-offset="0.25000"', body)
            self.assertIn('id="filed-book-chapter"', body)
            self.assertIn("Previous", body)
            self.assertIn("Next", body)
            self.assertIn("allow-same-origin", body)

    def test_pdf_reader_uses_native_browser_viewer_and_page_position(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            pdf = folder / "example.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "book_progress_for_user", return_value={
                "Books/example.pdf": {"position": 8, "offset": 0}
            }):
                body = server.book_reader_body(pdf, "Books/example.pdf", "/", "/media?path=x", "/download?path=x", 42, "csrf")
            self.assertIn('data-format="pdf"', body)
            self.assertIn('value="8"', body)
            self.assertIn("#page=8", body)
            self.assertIn('title="PDF reader"', body)

    def test_book_folder_dashboard_lists_pdf_and_epub_with_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Library"
            folder.mkdir()
            (folder / "A.pdf").write_bytes(b"pdf")
            (folder / "B.epub").write_bytes(b"epub")
            db_path = root / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("""CREATE TABLE book_reading_progress (
                    user_id INTEGER, file_path TEXT, position INTEGER, offset REAL, updated_at INTEGER,
                    PRIMARY KEY(user_id,file_path))""")
                db.execute("INSERT INTO book_reading_progress VALUES(42,'Library/A.pdf',12,0,100)")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "require_chat_file_access"):
                server.set_book_folder(folder, True)
                dashboard = server.book_folder_dashboard_html(folder, 42)
            self.assertIn("2 books", dashboard)
            self.assertIn("A", dashboard)
            self.assertIn("B", dashboard)
            self.assertIn("Page 12", dashboard)
            self.assertIn("EPUB", dashboard)

    def test_progress_is_account_scoped_and_remapped_on_move(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Books"
            folder.mkdir()
            db_path = root / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("""CREATE TABLE book_reading_progress (
                    user_id INTEGER, file_path TEXT, position INTEGER, offset REAL, updated_at INTEGER,
                    PRIMARY KEY(user_id,file_path))""")
                db.executemany("INSERT INTO book_reading_progress VALUES(?,?,?,?,?)", [
                    (42, "Books/one.epub", 3, 0.5, 100), (43, "Books/one.epub", 1, 0.1, 90)
                ])
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.remap_book_reading_progress("Books", "Library")
                progress = server.book_progress_for_user(42, ["Library/one.epub"])
                server.delete_book_reading_progress("Library")
                self.assertEqual(server.book_progress_for_user(42, ["Library/one.epub"]), {})
            self.assertEqual(progress["Library/one.epub"]["position"], 3)
            self.assertAlmostEqual(progress["Library/one.epub"]["offset"], 0.5)

    def test_navigation_indicator_uses_fixed_link_blue(self):
        css = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn("#filed-navigation-loader.is-loading", css)
        self.assertIn("background: #9bbcff !important;", css)
        self.assertNotIn("--theme-link", css.split("#filed-navigation-loader span {", 1)[1].split("}", 1)[0])
        self.assertIn('id="filed-navigation-loader"', source)
        self.assertIn('window.addEventListener("beforeunload", startLoading', source)


if __name__ == "__main__":
    unittest.main()
