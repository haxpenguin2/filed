from filed.arcade_draw import DrawRooms


def test_turn_hides_word_and_scores_guess():
    rooms = DrawRooms(lambda ids: {i: "p%s" % i for i in ids})
    call = lambda uid, action, **data: rooms.api(uid, action, {}, data)[1]
    call(1, "state"), call(2, "state")
    word = call(1, "start")["word"]
    assert set(call(2, "state")["word"]) <= {"_", " "}
    done = call(2, "guess", text=word)
    assert done["word"] == word and {p[0]: p[1] for p in done["players"]}["p2"] > 0
    assert not call(1, "state")["active"]


def test_newer_rev_refreshes_installed_game(tmp_path):
    from filed.arcade import ArcadeManager
    for name, rev, body in (("new", 2, "new"), ("old", 1, "old")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "game.json").write_text('{"rev": %d}' % rev)
        (tmp_path / name / "index.html").write_text(body)
    ArcadeManager._refresh_game(tmp_path / "new", tmp_path / "old")
    assert (tmp_path / "old" / "index.html").read_text() == "new"


def test_rev_refresh_drops_files_the_bundle_no_longer_ships(tmp_path):
    from filed.arcade import ArcadeManager
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "game.json").write_text('{"rev": 2}')
    (tmp_path / "new" / "index.html").write_text("new")
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "game.json").write_text('{"rev": 1}')
    (tmp_path / "old" / "index.html").write_text("old")
    (tmp_path / "old" / "stale.txt").write_text("stale")
    (tmp_path / "old" / "demo").mkdir()
    (tmp_path / "old" / "demo" / "index.html").write_text("stale demo")
    ArcadeManager._refresh_game(tmp_path / "new", tmp_path / "old")
    assert (tmp_path / "old" / "index.html").read_text() == "new"
    assert not (tmp_path / "old" / "stale.txt").exists()
    assert not (tmp_path / "old" / "demo").exists()


def test_guess_autocorrect():
    from filed.arcade_draw import matches
    assert matches("IRS agent", "tax collector") and matches("an Elefant", "elephant") is False
    assert matches("elephnat", "elephant") and matches("the Rockets", "rocket") and matches("jelly fish", "jellyfish")
    assert not matches("mouse", "house") and not matches("plane", "planet")


def test_round_result_is_reported():
    rooms = DrawRooms(lambda ids: {i: "p%s" % i for i in ids})
    call = lambda uid, action, **data: rooms.api(uid, action, {}, data)[1]
    call(1, "state"), call(2, "state")
    word = call(1, "start")["word"]
    call(2, "guess", text=word)
    done = call(1, "state")
    assert done["round"] == 1 and done["last"] == {"word": word, "got": ["p2"]}


def test_prompts_do_not_repeat():
    used = set()
    picked = [DrawRooms.pick(used) for _ in range(200)]
    assert len(set(picked)) == 200
