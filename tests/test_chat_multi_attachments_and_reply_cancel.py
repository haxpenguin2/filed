from pathlib import Path

ROOT = Path(__file__).parents[1]
CHAT = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
SERVER = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")


def test_chat_file_picker_accepts_multiple_files():
    assert 'id="chat-file-input" class="chat-file-input-hidden" multiple' in SERVER
    assert "function uploadChatFiles(files)" in CHAT


def test_chat_message_sends_all_queued_file_ids():
    assert 'file_ids: pendingFiles.map(function (file) { return file.id; }).join(",")' in CHAT
    assert "CREATE TABLE IF NOT EXISTS chat_message_attachments" in SERVER
    assert "INSERT INTO chat_message_attachments(message_id,file_id,position)" in SERVER
    assert '"files": attachments_by_message.get' in SERVER
    assert "for (var attachmentIndex = 0; attachmentIndex < messageFiles.length; attachmentIndex++)" in CHAT


def test_queued_files_can_be_removed_before_sending():
    assert 'class="chat-pending-file-remove"' in CHAT or 'elem("button", "chat-pending-file-remove", "×")' in CHAT
    assert "pendingFiles.splice(index, 1)" in CHAT


def test_reply_banner_has_dedicated_cancel_button_and_no_command_hint():
    assert 'elem("button", "chat-reply-cancel", "×")' in CHAT
    assert 'setAttribute("aria-label", "Cancel reply")' in CHAT
    assert "showReplyBanner(null)" in CHAT
    assert "use /clear to cancel" not in CHAT
