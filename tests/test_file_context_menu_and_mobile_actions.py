import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class FileContextMenuAndMobileActionsTests(unittest.TestCase):
    def setUp(self):
        self.server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")

    def test_background_context_menu_exposes_clipboard_and_creation_actions(self):
        for action in ("paste", "new-folder", "new-vc", "new-text", "upload-file", "upload-folder"):
            with self.subTest(action=action):
                self.assertIn('data-file-context-action="%s"' % action, self.server)
        self.assertIn('file_background_context_menu_html(include_vc=True)', self.server)
        self.assertIn('file_background_context_menu_html(include_vc=False)', self.server)

    def test_background_menu_opens_anywhere_outside_the_file_listing(self):
        self.assertIn('targetIsFileListing(node)', self.server)
        self.assertIn('node.id === "file-list"', self.server)
        self.assertIn('targetIsInteractive(node)', self.server)
        self.assertIn('if (backgroundMenu && !targetIsFileListing(node) && !targetIsInteractive(node))', self.server)
        self.assertIn('openBackgroundMenu(event)', self.server)
        self.assertIn('ancestorWithClass(node, "file-background-context-menu")', self.server)
        self.assertIn('closeBackgroundMenu();', self.server)
        self.assertNotIn('backgroundMenu && shell && !targetIsInteractive(node, shell)', self.server)

    def test_background_menu_opens_on_right_click_not_left_click(self):
        self.assertIn('document.oncontextmenu = function (event)', self.server)
        onclick = self.server.split('document.onclick = function (event)', 1)[1].split('if (document.addEventListener && backgroundMenu)', 1)[0]
        self.assertNotIn('openBackgroundMenu', onclick)
        self.assertIn('"touchstart"', self.server)

    def test_file_listing_and_interactive_controls_keep_their_normal_click_behavior(self):
        self.assertIn('if (/^(A|BUTTON|INPUT|SELECT|TEXTAREA|FORM|LABEL|TR|TH|TD|OPTION)$/.test(tag)) { return true; }', self.server)
        self.assertIn('hasClass(node, "item-menu-wrap")', self.server)
        self.assertIn('hasClass(node, "file-pagination")', self.server)
        self.assertIn('node.id === "file-list" || hasClass(node, "file-row") || hasClass(node, "parent-row")', self.server)

    def test_paste_action_uses_existing_clipboard_form_and_is_disabled_without_copy(self):
        self.assertIn('contextPaste.disabled = true;', self.server)
        self.assertIn('contextPaste.disabled = false;', self.server)
        self.assertIn('if (pasteForm && pasteSource && pasteSource.value) { pasteForm.submit(); }', self.server)

    def test_copy_action_has_same_menu_item_reset_as_other_menu_buttons(self):
        self.assertIn('class="menu-action-button file-copy-action"', self.server)
        self.assertIn('html body #page .context-menu .menu-action-button {', self.css)
        self.assertIn('background: transparent !important;', self.css)
        self.assertIn('border: 0 !important;', self.css)


    def test_aero_context_menus_are_portaled_out_of_blurred_containers(self):
        self.assertIn('function shouldPortalAeroMenus()', self.server)
        self.assertIn('root.getAttribute("data-filed-theme") === "aero"', self.server)
        self.assertIn('function portalContextMenu(menu, wrap)', self.server)
        self.assertIn('page.appendChild(menu)', self.server)
        self.assertIn('menu._filedMenuWrap = wrap;', self.server)
        self.assertIn('wrap._filedContextMenu = menu;', self.server)
        self.assertIn('portalContextMenu(menu, wrap);', self.server)
        self.assertIn('portalContextMenu(backgroundMenu, null);', self.server)

    def test_portaled_context_menus_keep_their_original_trigger_and_resize_anchor(self):
        self.assertIn('wrap._filedContextMenu && hasClass(wrap._filedContextMenu, "context-menu")', self.server)
        self.assertIn('nodes[i]._filedMenuWrap || nodes[i].parentNode', self.server)
        self.assertIn('menus[k]._filedMenuWrap || menus[k].parentNode', self.server)
        self.assertIn('!ancestorWithClass(node, "context-menu")', self.server)
        self.assertIn('trigger.setAttribute("aria-expanded", "false")', self.server)

    def test_aero_context_menu_has_a_complete_glass_outline(self):
        aero = self.css.split('/* Aero context menus live on the page layer', 1)[1]
        self.assertIn('html[data-filed-theme="aero"] #page > .context-menu', aero)
        self.assertIn('border:1px solid rgba(196,234,255,.82) !important;', aero)
        self.assertIn('outline:1px solid rgba(225,245,255,.32) !important;', aero)
        self.assertIn('z-index:10050 !important;', aero)

    def test_mobile_chat_action_bars_scroll_horizontally_without_wrapping(self):
        mobile = self.css.split('/* On phones, keep chat actions in one sideways-scrollable strip', 1)[1]
        self.assertIn('flex-flow: row nowrap !important;', mobile)
        self.assertIn('overflow-x: auto !important;', mobile)
        self.assertIn('overflow-y: hidden !important;', mobile)
        self.assertIn('-webkit-overflow-scrolling: touch;', mobile)
        self.assertIn('flex: 0 0 auto !important;', mobile)


if __name__ == "__main__":
    unittest.main()
