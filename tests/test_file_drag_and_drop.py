import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


ROOT = Path(__file__).parents[1]
SERVER = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
CHAT = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
CSS = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")


class FileDragAndDropTests(unittest.TestCase):
    def test_browser_and_admin_tables_expose_upload_targets(self):
        self.assertIn('data-upload-form-id="filed-upload-file-form"', SERVER)
        self.assertIn('data-upload-form-id="admin-upload-file-form"', SERVER)
        self.assertIn('data-upload-path="%s"', SERVER)
        self.assertIn('data-upload-path=""', SERVER)
        self.assertIn("function setupExternalUploadDrop(table)", SERVER)
        self.assertIn("function uploadDroppedFiles(files, destinationPath, table)", SERVER)
        self.assertIn("startUpload(form, {preventDefault:", SERVER)

    def test_regular_browser_renders_owner_column_and_uploadable_folder_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "alice-folder"
            folder.mkdir()
            (root / "note.txt").write_text("hi", encoding="utf-8")
            handler = object.__new__(server.Handler)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice"}), \
                 mock.patch.object(server, "file_directory_writable", return_value=True), \
                 mock.patch.object(server, "csrf_for", return_value="csrf"), \
                 mock.patch.object(server, "chat_csrf", return_value="chat-csrf"), \
                 mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}), \
                 mock.patch.object(server, "file_browser_directory_snapshot", return_value={"items": {}, "owners": {"alice-folder": 1, "note.txt": 1}}), \
                 mock.patch.object(server, "file_owner_usernames", return_value={1: "alice"}), \
                 mock.patch.object(server, "file_browser_item_permissions", return_value={"alice-folder": {"editable": False}, "note.txt": {"editable": False}}), \
                 mock.patch.object(server, "file_sort_toolbar", return_value=""), \
                 mock.patch.object(server, "order_directory_entries", side_effect=lambda _directory, entries: entries), \
                 mock.patch.object(server, "file_item_editable", return_value=False), \
                 mock.patch.object(server, "file_tree_deletable_by", return_value=False):
                body = handler.browser_page(root, "token", "", sort_mode="modified")
        self.assertIn('<th class="file-owner-col">Owner</th>', body)
        self.assertIn('data-upload-path="alice-folder"', body)
        self.assertIn('data-drop-path="alice-folder"', body)
        self.assertIn('data-dnd-source="alice-folder"', body)
        self.assertIn('data-dnd-source="note.txt"', body)
        self.assertNotIn('data-dnd-order-target="alice-folder"', body)
        self.assertIn('<td class="file-owner-col">alice</td>', body)
        self.assertIn('data-upload-enabled="yes"', body)

    def test_file_name_links_do_not_override_row_move_drag(self):
        # A normal anchor is natively draggable and can replace the file row's
        # text/plain payload with its URL. Keep the link clickable, but let the
        # draggable row own the drag so the move handler receives the file path.
        self.assertIn("name_cell = '<a draggable=\"false\" href=\"%s\">%s</a>'", SERVER)
        self.assertIn("name_cell = '<a draggable=\"false\" href=\"%s\">%s</a>%s'", SERVER)
        self.assertIn('data-dnd-source="%s"', SERVER)
        self.assertIn('data-drop-path="%s"', SERVER)

    def test_folder_rows_are_full_surface_move_targets(self):
        # Folder rows always mean "move inside"; they must not fall through to
        # the before/after markers used for reordering files in Manual sort.
        self.assertIn('if (folder !== null && folder !== "") {', SERVER)
        self.assertIn('mode = "inside";', SERVER)
        self.assertIn('addClass(row, "folder-drop-target");', SERVER)
        self.assertIn('submitDroppedMove(dragged, folder, csrf, moveTarget);', SERVER)
        self.assertIn('removeClass(rows[i], "folder-drop-target");', SERVER)
        self.assertIn('.file-row.folder-drop-target td', CSS)

    def test_folder_rows_have_reorder_edges_so_all_folder_lists_can_be_sorted(self):
        self.assertIn("function sameParentPath(a, b)", SERVER)
        self.assertIn("var canOrder = target !== null && target !== \"\" && sameParentPath(dragged, target);", SERVER)
        self.assertIn("if (frect.height && fy < band) { mode = \"before\"; }", SERVER)
        self.assertIn("else if (frect.height && fy > frect.height - band) { mode = \"after\"; }", SERVER)

    def test_folders_can_be_reordered_among_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            for name in ("a", "b", "c", "d"):
                (root / name).mkdir()
            manifest = root / "manifest"
            manifest.mkdir()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ENTRY_ORDER_PATH", manifest / "entry-order.json"):
                self.assertTrue(server.reorder_directory_entry_position(root, "a", "c", "after"))
                names = [p.name for p in server.order_directory_entries(root, [p for p in root.iterdir() if p.name != "manifest"])]
                self.assertEqual(names, ["b", "c", "a", "d"])
                self.assertTrue(server.reorder_directory_entry_position(root, "d", "b", "before"))
                names = [p.name for p in server.order_directory_entries(root, [p for p in root.iterdir() if p.name != "manifest"])]
                self.assertEqual(names, ["d", "b", "c", "a"])

    def test_folder_move_drag_is_not_limited_to_manual_sort(self):
        self.assertIn('if ((targetPath !== null && targetPath !== "") ||', SERVER)
        self.assertIn('(folderPath !== null && folderPath !== "")) {', SERVER)
        self.assertIn('folder_is_writable = item_is_dir and file_directory_writable(item, owner_user_id)', SERVER)
        self.assertIn('if can_create_here and not is_own_voice_action:', SERVER)
        self.assertIn("row_attrs = 'class=\"file-row\" draggable=\"true\" data-dnd-source=", SERVER)

    def test_folder_drop_temporarily_enables_persistent_upload_then_restores_default(self):
        self.assertIn('originalPersistentUpload: form.getAttribute("data-persistent-upload") || "no"', SERVER)
        self.assertIn('form.setAttribute("data-persistent-upload", "yes");', SERVER)
        self.assertIn('form.setAttribute("data-persistent-upload", state.originalPersistentUpload);', SERVER)
        self.assertIn('data-persistent-upload="yes" method="post" action="/upload"', SERVER)
        self.assertIn('data-persistent-upload="no"', SERVER)
        self.assertIn('data-drop-upload-hidden="yes"', SERVER)
        self.assertIn('data-persistent-upload="yes" method="post" action="/admin/files/upload"', SERVER)

    def test_readonly_parent_keeps_drop_upload_form_for_writable_child_folders(self):
        self.assertIn('data-drop-upload-hidden="yes"', SERVER)
        self.assertIn('if not can_create_here:', SERVER)
        self.assertIn('form.setAttribute("data-persistent-upload", "no")', SERVER)
        self.assertIn('window.FiledUploads.enqueue(batch)', SERVER)
        self.assertIn('restoreDroppedUploadForm(form)', SERVER)

    def test_local_files_are_attached_to_chat_composer_and_not_double_uploaded(self):
        self.assertIn('function uploadChatFile(file)', CHAT)
        self.assertIn('function attachFiledPathToChat(path)', CHAT)
        self.assertIn('application/x-filed-path', CHAT)
        self.assertIn('composeDropZone.addEventListener("drop"', CHAT)
        self.assertIn('event.stopPropagation()', CHAT)
        self.assertIn('"/chat/attach-server-file"', CHAT)

    def test_chat_composer_is_excluded_from_folder_upload_drop_targets(self):
        self.assertIn('current.id === "chat-compose"', SERVER)
        self.assertIn('hasClass(current, "chat-document-panel")', SERVER)
        self.assertIn('hasClass(current, "chat-file-open-panel")', SERVER)

    def test_chat_drop_listener_covers_the_whole_composer_and_stops_folder_uploader(self):
        self.assertIn('var composeDropZone = composeDrop && composeDrop.parentNode;', CHAT)
        self.assertIn('composeDropZone.addEventListener("dragenter"', CHAT)
        self.assertIn('composeDropZone.addEventListener("dragover"', CHAT)
        self.assertIn('composeDropZone.addEventListener("drop"', CHAT)
        self.assertIn('event.stopPropagation()', CHAT)

    def test_chat_drop_supports_both_filelist_and_datatransfer_items(self):
        self.assertIn('function dataTransferHasType(transfer, wanted)', CHAT)
        self.assertIn('function chatDroppedFiles(transfer)', CHAT)
        self.assertIn('transfer.items[i]', CHAT)
        self.assertIn('item.getAsFile()', CHAT)
        self.assertIn('dataTransferHasType(transfer, "Files")', CHAT)

    def test_chat_drop_has_dragover_fallback_for_protected_filelist(self):
        self.assertIn('composeDropZone.addEventListener("dragenter"', CHAT)
        self.assertIn('composeDropZone.addEventListener("dragover"', CHAT)
        self.assertIn('item.kind || "").toLowerCase() === "file"', CHAT)

    def test_existing_filed_files_can_be_dragged_into_chat(self):
        self.assertIn('data-chat-drag-path="%s"', SERVER)
        self.assertIn('setData("application/x-filed-path", path)', SERVER)
        self.assertIn('attachFiledPathToChat(filedPath)', CHAT)

    def test_owner_is_a_real_file_table_column_not_a_name_badge(self):
        self.assertGreaterEqual(SERVER.count('<th class="file-owner-col">Owner</th>'), 2)
        self.assertIn('class="file-owner-col">%s</td>', SERVER)
        self.assertNotIn('folder-owner-label" title="Effective folder owner', SERVER)
        self.assertIn('.file-table th.file-owner-col', CSS)

    def test_chatfile_styles_are_scoped_to_its_separate_panel(self):
        self.assertIn('.chat-file-open-panel > .chat-document-panel', CSS)
        self.assertIn('.chat-file-open-panel .chat-transcript-wrap', CSS)
        self.assertNotIn('class="file-table chat-active-file-table"', SERVER)


if __name__ == "__main__":
    unittest.main()
