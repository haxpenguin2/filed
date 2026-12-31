from pathlib import Path

ROOT = Path(__file__).parents[1]
CHAT = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
SERVER = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")


def test_pending_attachment_preview_is_cleared_when_queue_becomes_empty():
    assert 'var box = byId("chat-pending-file");' in CHAT
    assert 'box.innerHTML = "";' in CHAT
    assert 'if (!pendingFiles.length) { box.style.display = "none"; return; }' in CHAT
    assert 'pendingFiles = []; renderPendingFiles();' in CHAT


def test_chat_attachment_filename_link_downloads_instead_of_opening_a_new_tab():
    assert '"download=1"' in CHAT
    assert 'link.setAttribute("download", file.name || "download");' in CHAT
    assert 'link.target = "_blank"' not in CHAT
    assert 'force_download = query.get("download", [""])[0] == "1"' in SERVER


def test_chat_attachment_download_uses_original_filename_and_mime_type():
    assert 'download_name=row["original_name"]' in SERVER
    assert 'mime_type=mime' in SERVER
    assert 'mime_type = mime_type or media_mime_type(target.name)' in SERVER
