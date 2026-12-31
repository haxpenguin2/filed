from pathlib import Path

ROOT = Path(__file__).parents[1]
CHAT = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
CSS = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")


def test_role_badges_share_a_single_non_wrapping_list():
    assert 'function renderRoleList(roles, small)' in CHAT
    assert 'head.appendChild(renderRoleList(roles, false))' in CHAT
    assert 'row.appendChild(renderRoleList(onlineRoles, true))' in CHAT
    assert 'rolesNode.appendChild(renderRoleList(roles, false))' in CHAT


def test_only_message_and_online_role_lists_truncate():
    assert 'html body #page .chat-message-head > .chat-role-list,' in CSS
    assert 'html body #page .chat-online-user > .chat-role-list {' in CSS
    assert 'text-overflow:ellipsis !important;' in CSS
    assert 'overflow:hidden !important;' in CSS


def test_usernames_are_never_ellipsis_truncated():
    assert 'html body #page .chat-message-head > .chat-profile-name,' in CSS
    assert 'html body #page .chat-online-user > .chat-online-name {' in CSS
    assert 'flex:0 0 auto !important;' in CSS
    assert 'text-overflow:clip !important;' in CSS
    assert 'max-width:none !important;' in CSS


def test_profile_role_tags_wrap_fully_instead_of_truncating():
    assert 'html body #page .chat-profile-card .chat-profile-roles {' in CSS
    assert 'flex-wrap:wrap !important;' in CSS
    assert 'overflow:visible !important;' in CSS
    assert 'html body #page .chat-profile-card .chat-profile-roles > .chat-role-list {' in CSS
