import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class UnifiedFileToolbarTests(unittest.TestCase):
    def test_sort_controls_are_inline_operations_group(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('@@SORT@@', source)
        self.assertIn('body = body.replace("@@SORT@@", file_sort_toolbar(relative, sort_mode, admin=False))', source)
        self.assertIn('body = body.replace("@@SORT@@", file_sort_toolbar(current, sort_mode, admin=True))', source)
        self.assertNotIn('body += file_sort_toolbar(relative, sort_mode, admin=False)', source)
        self.assertNotIn('body += file_sort_toolbar(current, sort_mode, admin=True)', source)

    def test_toolbar_styles_compact_all_groups_together(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('1.2.120: unify file operations and sorting into one compact toolbar', css)
        self.assertIn('.file-toolbar .ops-sort', css)
        self.assertIn('.file-toolbar .ops-upload', css)
        self.assertNotIn('.file-toolbar.is-selecting', css)
        self.assertNotIn('position:sticky', css[css.find('.file-selection-count'):css.find('/* Playlist player */')])


if __name__ == "__main__":
    unittest.main()
