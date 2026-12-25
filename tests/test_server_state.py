"""Server state, replay, music watcher, autonomy persistence, pose/view/reflex, transcript, and choice tests."""

from __future__ import annotations

import ast
import json
import queue
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from tests.conftest import next_event
from zrb_avatar import music, server
from zrb_avatar.config import CHOICE_ANSWERS_KEPT
from zrb_avatar.face import state, transcript


def test_music_state_manual_override_and_watchers(live_server) -> None:
    server.set_music(False)
    server.watch_music([sys.executable, "-c", "print('Playing')"])
    assert server.music_state() == {"playing": True, "choice": None}
    server.watch_music([sys.executable, "-c", "print('Paused')"])
    assert server.music_state() == {"playing": False, "choice": None}

    # Manual choice holds over system watcher until `auto`.
    assert live_server.post("/event", '{"type":"music","value":true}')[0] == 204
    assert server.music_state() == {"playing": True, "choice": True}
    server.set_music(False)
    assert server.music_state() == {"playing": True, "choice": True}
    assert live_server.post("/event", '{"type":"music","value":"auto"}')[0] == 204
    assert server.music_state() == {"playing": False, "choice": None}
    assert live_server.post("/event", '{"type":"music","value":"invalid"}')[0] == 400


def test_macos_media_watcher_media_control_and_applescript() -> None:
    no_mc = lambda _name: None  # noqa: E731
    assert music.macos_media(
        run=lambda *a, **k: SimpleNamespace(stdout=" Playing \n"), which=no_mc
    ) == "Playing"
    assert music.macos_media(
        run=lambda *a, **k: SimpleNamespace(stdout=""), which=no_mc
    ) is None

    def _hang(*a, **k):
        raise subprocess.TimeoutExpired("osascript", 1)

    assert music.macos_media(run=_hang, which=no_mc) is None

    has_mc = lambda name: "/usr/local/bin/media-control" if name == "media-control" else None  # noqa: E731

    def _media(media_out, media_code=0, script_out="Paused"):
        def run(command, **kwargs):
            if command[0].endswith("media-control"):
                return SimpleNamespace(stdout=media_out, returncode=media_code)
            return SimpleNamespace(stdout=script_out, returncode=0)

        return run

    tab = '{"title":"x","playing":%s,"playbackRate":%s}'
    assert music.macos_media(run=_media(tab % ("true", 1)), which=has_mc) == "Playing"
    assert music.macos_media(run=_media(tab % ("false", 0)), which=has_mc) == "Paused"
    assert music.macos_media(run=_media('{"is_playing": true}'), which=has_mc) == "Playing"
    assert music.macos_media(run=_media('{"playbackRate": 1}'), which=has_mc) == "Playing"
    assert music.macos_media(run=_media("null"), which=has_mc) == "Paused"
    for odd in ("", "not json", "[1, 2]", "3"):
        assert music.macos_media(run=_media(odd, script_out="Playing"), which=has_mc) == "Playing"
    assert (
        music.macos_media(run=_media('{"is_playing": true}', media_code=1, script_out="Paused"), which=has_mc)
        == "Paused"
    )
    assert "Spotify" in music.MACOS_MEDIA_SCRIPT and "Music" in music.MACOS_MEDIA_SCRIPT
    assert "is running" in music.MACOS_MEDIA_SCRIPT


def test_model_persistence_and_replay(live_server) -> None:
    (live_server.tmp_path / "models" / "other.vrm").write_bytes(b"other")
    assert live_server.post("/event", '{"type":"model","value":"other"}')[0] == 204
    assert live_server.post("/event", '{"type":"model","value":"missing"}')[0] == 400
    assert server.MODEL_FILE.read_text(encoding="utf-8") == "other"

    # A connecting page without ?model= receives the remembered model in replay.
    conn, stream = live_server.open_events()
    try:
        assert next_event(stream) == {"type": "model", "value": "other"}
    finally:
        conn.close()


def test_render_settings_persist_and_refuse_what_cannot_be_drawn(live_server) -> None:
    assert server.render_state() == {"idle_fps": 30, "active_fps": 60, "sharpness": 2}
    assert live_server.post(
        "/event", '{"type":"render","value":{"idle_fps":15,"active_fps":30}}'
    )[0] == 204
    assert server.render_state()["idle_fps"] == 15
    assert json.loads(server.RENDER_FILE.read_text(encoding="utf-8")) == {
        "idle_fps": 15,
        "active_fps": 30,
    }

    # The page is served the rates it has to draw with, in the meta it reads on load.
    page = live_server.get("/")[1].decode("utf-8")
    assert '"idle_fps":15' in page and '"active_fps":30' in page

    # A value set back to its default leaves the file rather than joining it.
    assert live_server.post("/event", '{"type":"render","value":{"idle_fps":30}}')[0] == 204
    assert json.loads(server.RENDER_FILE.read_text(encoding="utf-8")) == {"active_fps": 30}

    for bad in (
        {"idle_fps": 0},
        {"active_fps": 500},
        {"sharpness": 9},
        {"sharpness": "sharp"},
        {"nope": 1},
        {},
    ):
        assert live_server.post(
            "/event", json.dumps({"type": "render", "value": bad})
        )[0] == 400


def test_autonomy_persistence_timed_override_and_reflex(live_server) -> None:
    assert server.autonomy_state() == server.AUTONOMY_DEFAULTS
    assert live_server.post("/event", '{"type":"autonomy","value":{"dance":true}}')[0] == 204
    assert server.agreed("dance") is True
    saved = json.loads(server.AUTONOMY_FILE.read_text(encoding="utf-8"))
    assert saved == {"dance": True}  # only non-defaults persisted

    # Temporary override does not touch disk and expires automatically.
    assert live_server.post(
        "/event", '{"type":"autonomy","value":{"cover":false},"seconds":0.1}'
    )[0] == 204
    assert server.agreed("cover") is False
    assert "cover" not in json.loads(server.AUTONOMY_FILE.read_text(encoding="utf-8"))
    time.sleep(0.15)
    assert server.agreed("cover") is True

    # Invalid switches/values rejected.
    assert live_server.post("/event", '{"type":"autonomy","value":{"nope":true}}')[0] == 400
    assert live_server.post("/event", '{"type":"autonomy","value":{"dance":"yes"}}')[0] == 400

    # Reflex covers on shy look, ignores replay views, and drops when cover consent withdrawn.
    server.REFLEX = True
    conn, stream = live_server.open_events()
    try:
        _ = next_event(stream)  # autonomy replay (dance=True)
        # Replay view updates _view without incrementing n or triggering reflex.
        assert live_server.post(
            "/event",
            '{"type":"view","part":"chest","side":"front","close":true,"shy":true,"replay":true,"run":"r1","seq":1}',
        )[0] == 204
        assert json.loads(live_server.get("/view")[1])["n"] == 0

        # Real shy look triggers cover/chest.
        assert live_server.post(
            "/event",
            '{"type":"view","part":"chest","side":"front","close":true,"shy":true,"run":"r1","seq":2}',
        )[0] == 204
        assert next_event(stream) == {"type": "cover", "pool": "cover/chest", "reflex": True}

        # Stale seq is dropped.
        assert live_server.post(
            "/event",
            '{"type":"view","part":"face","side":"front","close":false,"shy":false,"run":"r1","seq":1}',
        )[0] == 204
        assert json.loads(live_server.get("/view")[1])["part"] == "chest"

        # Withdrawing cover consent drops an active cover immediately.
        assert live_server.post("/event", '{"type":"autonomy","value":{"cover":false}}')[0] == 204
        assert next_event(stream) == {"type": "cover", "pool": None}
    finally:
        conn.close()


def test_held_pose_and_posed_receipt_storage(live_server) -> None:
    page_queue: queue.Queue = queue.Queue()
    with state.lock:
        state.clients.add(page_queue)
    try:
        assert live_server.post(
            "/event",
            '{"type":"posed","nonce":"n-pose","model":"mine","took":{"gesture":"wave"}}',
        )[0] == 204
        assert page_queue.empty()
    finally:
        with state.lock:
            state.clients.discard(page_queue)

    status, body, _ = live_server.get("/posed?nonce=n-pose")
    assert status == 200 and json.loads(body) == {"gesture": "wave", "model": "mine"}

    # First page wins for a nonce.
    assert live_server.post(
        "/event", '{"type":"posed","nonce":"n-pose","took":{"gesture":"bow"}}'
    )[0] == 204
    assert json.loads(live_server.get("/posed?nonce=n-pose")[1]) == {
        "gesture": "wave",
        "model": "mine",
    }
    assert live_server.get("/posed?nonce=missing")[0] == 404
    assert live_server.post("/event", '{"type":"posed","took":{}}')[0] == 400

    # Bounded eviction.
    for i in range(server.POSED_KEPT + 2):
        assert live_server.post(
            "/event", json.dumps({"type": "posed", "nonce": f"n{i}", "took": {"seconds": i}})
        )[0] == 204
    assert live_server.get("/posed?nonce=n0")[0] == 404
    assert json.loads(live_server.get(f"/posed?nonce=n{server.POSED_KEPT + 1}")[1]) == {
        "seconds": server.POSED_KEPT + 1
    }


def test_a_new_session_empties_the_transcript_for_open_and_later_pages(live_server) -> None:
    conn, stream = live_server.open_events()
    try:
        assert live_server.post("/event", '{"type":"message","role":"user","text":"hello"}')[0] == 204
        assert next_event(stream)["type"] == "message"
        assert state.transcript

        assert live_server.post("/event", '{"type":"session","reset":true}')[0] == 204
        # An open page is told with the event a connecting page gets, now empty.
        assert next_event(stream) == {"type": "history", "messages": []}
        assert state.transcript == []
    finally:
        conn.close()

    # A page that connects afterwards is not handed the old conversation.
    assert live_server.post("/event", '{"type":"message","role":"user","text":"fresh"}')[0] == 204
    late_conn, late_stream = live_server.open_events()
    try:
        assert next_event(late_stream) == {
            "type": "history",
            "messages": [{"type": "message", "role": "user", "text": "fresh"}],
        }
    finally:
        late_conn.close()


@pytest.mark.parametrize("body", ['{"type":"session"}', '{"type":"session","reset":false}', '{"type":"session","reset":"yes"}'])
def test_a_session_event_must_say_it_reset(live_server, body) -> None:
    assert live_server.post("/event", '{"type":"message","role":"user","text":"keep"}')[0] == 204
    assert live_server.post("/event", body)[0] == 400
    assert [turn["text"] for turn in state.transcript] == ["keep"]


def test_transcript_draft_replacement_replay_and_cap(live_server) -> None:
    conn, stream = live_server.open_events()
    try:
        assert live_server.post("/event", '{"type":"message","role":"user","text":"hello"}')[0] == 204
        assert next_event(stream) == {"type": "message", "role": "user", "text": "hello"}
        assert live_server.post("/event", '{"type":"message","role":"assistant","text":"**draft**"}')[0] == 204
        assert next_event(stream) == {"type": "message", "role": "assistant", "text": "**draft**"}
        assert live_server.post("/event", '{"type":"message","role":"system","text":"nope"}')[0] == 400
        assert live_server.post("/event", '{"type":"message","role":"user","text":"   "}')[0] == 204

        # Second consecutive assistant message replaces the draft and broadcasts full history.
        assert live_server.post("/event", '{"type":"message","role":"assistant","text":"**hi**"}')[0] == 204
        assert next_event(stream) == {
            "type": "history",
            "messages": [
                {"type": "message", "role": "user", "text": "hello"},
                {"type": "message", "role": "assistant", "text": "**hi**"},
            ],
        }

        late_conn, late_stream = live_server.open_events()
        try:
            assert next_event(late_stream) == {
                "type": "history",
                "messages": list(state.transcript),
            }
        finally:
            late_conn.close()
    finally:
        conn.close()

    # A turn is the user's message and everything said after it. With room for one turn, the
    # whole of the first goes -- the draft and its replacement alike -- because a turn is not
    # an entry to be counted.
    saved_turns = server.TRANSCRIPT_TURNS
    server.TRANSCRIPT_TURNS = 1
    try:
        assert live_server.post("/event", '{"type":"message","role":"user","text":"third"}')[0] == 204
        assert [t["text"] for t in state.transcript] == ["third"]
        assert live_server.post("/event", '{"type":"message","role":"assistant","text":"again"}')[0] == 204
        assert [t["text"] for t in state.transcript] == ["third", "again"]
    finally:
        server.TRANSCRIPT_TURNS = saved_turns


def test_transcript_keeps_the_tail_of_a_turns_calls(live_server) -> None:
    conn, stream = live_server.open_events()
    try:
        assert live_server.post("/event", '{"type":"message","role":"user","text":"go"}')[0] == 204
        assert next_event(stream) == {"type": "message", "role": "user", "text": "go"}
        assert (
            live_server.post(
                "/event", '{"type":"message","role":"tool","text":"Bash · git status"}'
            )[0]
            == 204
        )
        assert next_event(stream) == {
            "type": "message",
            "role": "tool",
            "text": "Bash · git status",
        }
        # Still not a role of its own: a call is a line, not a message of the conversation.
        assert live_server.post("/event", '{"type":"message","role":"system","text":"no"}')[0] == 400

        saved_tail = server.TRANSCRIPT_CALLS_PER_TURN
        server.TRANSCRIPT_CALLS_PER_TURN = 1
        try:
            # One call to a turn, and the second one pushes the first out. The page already
            # open appended that call itself, so it is sent the history again rather than the
            # new turn alone -- otherwise it keeps an entry the server has dropped.
            assert (
                live_server.post(
                    "/event", '{"type":"message","role":"tool","text":"Read · a.py"}'
                )[0]
                == 204
            )
            assert next_event(stream) == {
                "type": "history",
                "messages": [
                    {"type": "message", "role": "user", "text": "go"},
                    {"type": "message", "role": "tool", "text": "Read · a.py"},
                ],
            }
            assert [t["text"] for t in state.transcript] == ["go", "Read · a.py"]
            assert live_server.post("/event", '{"type":"message","role":"assistant","text":"done"}')[0] == 204
            # The words join the turn without pushing anything out: the tail is a bound per
            # turn, not a budget the next entry can spend.
            assert next_event(stream) == {
                "type": "message",
                "role": "assistant",
                "text": "done",
            }
            assert [t["text"] for t in state.transcript] == ["go", "Read · a.py", "done"]
        finally:
            server.TRANSCRIPT_CALLS_PER_TURN = saved_tail
    finally:
        conn.close()


def test_transcript_trims_by_turn_and_never_drops_the_call_that_just_arrived() -> None:
    """The entry that pushes the sheet past a limit is the entry that stays."""
    saved_turns = server.TRANSCRIPT_TURNS
    saved_tail = server.TRANSCRIPT_CALLS_PER_TURN
    state.transcript.clear()
    state.transcript.extend(
        {"type": "message", "role": role, "text": text}
        for role, text in (
            ("user", "one"),
            ("assistant", "a"),
            ("user", "two"),
            ("tool", "Bash · 1"),
            ("tool", "Bash · 2"),
            ("tool", "Bash · 3"),
        )
    )
    server.TRANSCRIPT_TURNS, server.TRANSCRIPT_CALLS_PER_TURN = 2, 2
    try:
        assert transcript.trim(state.transcript) is True
        assert [t["text"] for t in state.transcript] == ["one", "a", "two", "Bash · 2", "Bash · 3"]

        # Two turns were allowed and three are not: the oldest turn goes whole.
        server.TRANSCRIPT_TURNS = 1
        assert transcript.trim(state.transcript) is True
        assert [t["text"] for t in state.transcript] == ["two", "Bash · 2", "Bash · 3"]

        # The call arriving now is the newest of the tail, so a full turn drops an older one
        # rather than itself -- which is what the entry cap got wrong.
        state.transcript.append({"type": "message", "role": "tool", "text": "Bash · 4"})
        assert transcript.trim(state.transcript) is True
        assert [t["text"] for t in state.transcript] == ["two", "Bash · 3", "Bash · 4"]

        # Nothing over either limit: nothing goes, and an open page can keep appending.
        assert transcript.trim(state.transcript) is False
    finally:
        server.TRANSCRIPT_TURNS, server.TRANSCRIPT_CALLS_PER_TURN = saved_turns, saved_tail
        state.transcript.clear()


def test_choice_rpc_replay_ordering_and_lock_invariants(live_server) -> None:
    question = {
        "type": "choice",
        "id": "ask-1",
        "question": "Which branch?",
        "header": "merge",
        "options": [
            {"label": "main", "description": ""},
            {"label": "release", "description": "the one the app runs"},
        ],
        "total": 2,
        "index": 1,
    }
    conn, stream = live_server.open_events()
    try:
        assert live_server.post("/event", json.dumps(question))[0] == 204
        assert server.pending_choice() == question
        assert next_event(stream) == question

        late_conn, late_stream = live_server.open_events()
        try:
            assert next_event(late_stream) == question
        finally:
            late_conn.close()

        assert live_server.post(
            "/event", json.dumps({"type": "answer", "id": "ask-1", "choice": "release"})
        )[0] == 204
        assert server.pending_choice() == {}
        assert live_server.post("/event", '{"type":"state","value":"idle"}')[0] == 204
        assert next_event(stream) == {"type": "choice", "id": "ask-1", "closed": True}
        assert next_event(stream) == {"type": "state", "value": "idle"}

        # Choice without id refused.
        assert live_server.post("/event", '{"type":"choice","question":"no id"}')[0] == 400

        # Direct unit semantics: replacement releases old waiter; stale answer ignored; close withdraws.
        first = server.ask_choice({"type": "choice", "id": "ask-2", "question": "one", "options": []})
        second = server.ask_choice({"type": "choice", "id": "ask-3", "question": "two", "options": []})
        assert first["done"].is_set() and first["answer"] is None
        assert not second["done"].is_set()
        assert live_server.post("/event", '{"type":"answer","id":"ask-3","choice":"yes"}')[0] == 204
        assert server.wait_for_answer(second, 1) == "yes"

        third = server.ask_choice({"type": "choice", "id": "ask-4", "question": "three", "options": []})
        assert live_server.post("/event", '{"type":"answer","id":"ask-3","choice":"yes"}')[0] == 204
        assert not third["done"].is_set()
        assert server.close_choice(third) and server.wait_for_answer(third, 0) is None
        assert not server.close_choice(third)
    finally:
        conn.close()

    # Lock-ordering AST guard: choice writes and SSE broadcasts share `state.lock`.
    tree = ast.parse((server.HERE / "face" / "events.py").read_text(encoding="utf-8"))

    def under_lock(fn_name: str) -> str:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == fn_name:
                for inner in ast.walk(node):
                    if (
                        isinstance(inner, ast.With)
                        and ast.unparse(inner.items[0].context_expr) == "state.lock"
                    ):
                        return ast.unparse(inner)
        return ""

    def function_source(fn_name: str) -> str:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == fn_name:
                return ast.unparse(node)
        return ""

    assert "state.choice = asked" in under_lock("ask_choice")
    assert "bus.send_all(json.dumps(asked" in under_lock("ask_choice")
    assert "state.choice = " in under_lock("answer_choice")
    assert "_remember_answer(key, chosen)" in under_lock("answer_choice")
    assert "_tell_pages_choice_over(key)" in under_lock("answer_choice")
    # Both ways of taking a question down go through the one that holds the lock: by record for
    # this process (`close_choice`), by id for the asker outside it (`withdraw_choice`).
    assert "state.choice = " in under_lock("_withdraw_choice")
    assert "_tell_pages_choice_over(ended" in under_lock("_withdraw_choice")
    for closing in ("close_choice", "withdraw_choice"):
        assert "return _withdraw_choice(" in function_source(closing)


def test_choice_answer_is_read_back_by_the_question_id(live_server) -> None:
    # The asker is another process: it posts the question, a page posts the answer, and the wait
    # is released here -- so the label has to be readable afterwards, by id, or it is lost.
    assert live_server.get("/choice?id=ask-1")[0] == 404
    assert live_server.get("/choice")[0] == 404
    question = {"type": "choice", "id": "ask-1", "question": "Which?", "options": []}
    assert live_server.post("/event", json.dumps(question))[0] == 204
    assert live_server.get("/choice?id=ask-1")[0] == 404  # asked, not answered
    assert live_server.post(
        "/event", json.dumps({"type": "answer", "id": "ask-1", "choice": "release"})
    )[0] == 204
    status, body, _ = live_server.get("/choice?id=ask-1")
    assert status == 200
    assert json.loads(body) == {"id": "ask-1", "answer": "release"}


def test_question_whose_asker_left_comes_down_and_answers_nothing(live_server) -> None:
    conn, stream = live_server.open_events()
    try:
        question = {"type": "choice", "id": "ask-9", "question": "one", "options": []}
        assert live_server.post("/event", json.dumps(question))[0] == 204
        assert next_event(stream) == question
        assert live_server.post(
            "/event", json.dumps({"type": "choice", "id": "ask-9", "closed": True})
        )[0] == 204
        assert next_event(stream) == {"type": "choice", "id": "ask-9", "closed": True}
        assert server.pending_choice() == {}
        assert live_server.get("/choice?id=ask-9")[0] == 404  # closed, never answered
        # A press on a panel already taken down answers nothing.
        assert live_server.post(
            "/event", json.dumps({"type": "answer", "id": "ask-9", "choice": "yes"})
        )[0] == 204
        assert server.choice_answer("ask-9") is None

        # Withdrawing is by id, so a close for another question leaves this one waiting.
        third = server.ask_choice(
            {"type": "choice", "id": "ask-10", "question": "three", "options": []}
        )
        assert not server.withdraw_choice("ask-9")
        assert not third["done"].is_set()
        assert server.withdraw_choice("ask-10")
        assert server.wait_for_answer(third, 0) is None
    finally:
        conn.close()


def test_answers_are_kept_by_id_and_the_oldest_is_forgotten(live_server) -> None:
    for n in range(CHOICE_ANSWERS_KEPT + 2):
        server.ask_choice({"type": "choice", "id": f"q{n}", "question": "x", "options": []})
        assert server.answer_choice(f"q{n}", f"a{n}")
    assert server.choice_answer("q0") is None
    kept = [n for n in range(CHOICE_ANSWERS_KEPT + 2) if server.choice_answer(f"q{n}")]
    assert len(kept) == CHOICE_ANSWERS_KEPT
    assert server.choice_answer(f"q{CHOICE_ANSWERS_KEPT + 1}") == f"a{CHOICE_ANSWERS_KEPT + 1}"


def test_server_main_starts_music_watcher(monkeypatch) -> None:
    started: list[tuple] = []

    class _FakeThread:
        def __init__(self, target, args=(), daemon=False) -> None:
            started.append((target, args, daemon))

        def start(self) -> None:
            pass

    class _FakeServer:
        def serve_forever(self) -> None:
            pass

    monkeypatch.setattr(server.threading, "Thread", _FakeThread)
    monkeypatch.setattr(server, "serve", lambda host, port: _FakeServer())
    monkeypatch.setattr(server, "music_command", lambda: ["fake-watcher"])
    monkeypatch.setattr(server, "env_get", lambda name, default="": "auto" if name == "MUSIC" else default)

    server.main()
    assert started == [(server.watch_music, (["fake-watcher"],), True)]

