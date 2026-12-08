"""Tests for the page as a place to answer zrb's questions (`zrb_plugin/choice.py`)."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

pytest.importorskip("zrb")

from tests.conftest import next_event  # noqa: E402
from zrb_avatar import client  # noqa: E402
from zrb_avatar.zrb_plugin import choice  # noqa: E402

MERGE = {
    "question": "Which branch?",
    "header": "merge",
    "context": "the app runs release",
    "options": [{"label": "main"}, {"label": "release", "description": "the one the app runs"}],
    "index": 1,
    "total": 2,
}


def _posting(sent: list[dict]):
    """A stand-in for `client.send` that keeps what it was given and says it landed."""

    def take(message: dict) -> bool:
        sent.append(message)
        return True

    return take


def test_page_picker_asks_the_pages_and_returns_the_press(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    read: list[str] = []

    def answer(path: str, timeout: float = 2):
        read.append(path)
        return {"answer": "release"}

    monkeypatch.setattr(client, "ask", answer)

    assert asyncio.run(choice.PagePicker().ask_user_choice(dict(MERGE))) == "release"

    asked = sent[0]
    assert asked["type"] == "choice" and asked["id"]
    assert asked["header"] == "merge"
    assert asked["context"] == "the app runs release"
    assert [option["label"] for option in asked["options"]] == ["main", "release"]
    assert (asked["index"], asked["total"]) == (1, 2)
    assert read == [f"choice?id={asked['id']}"]
    # An answered question is already down: nothing closed it a second time.
    assert sent == [asked]


def test_page_picker_keeps_reading_until_a_press_arrives(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    answers = [None, None, {"id": "asked", "answer": "main"}]
    read: list[str] = []

    def not_yet(path: str, timeout: float = 2):
        read.append(path)
        return answers[len(read) - 1]

    monkeypatch.setattr(client, "ask", not_yet)
    monkeypatch.setattr(choice, "POLL_SECONDS", 0.0)

    picker = choice.PagePicker()
    assert asyncio.run(picker.ask_user_choice({"question": "Which?", "options": [{"label": "main"}]})) == "main"
    assert len(read) == 3
    assert sent == [sent[0]]


def test_page_picker_steps_aside_when_no_face_is_running(monkeypatch) -> None:
    sent: list[dict] = []
    read: list[str] = []

    def refused(message: dict) -> bool:
        sent.append(message)
        return False

    monkeypatch.setattr(client, "send", refused)
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: read.append(path))

    with pytest.raises(LookupError):
        asyncio.run(choice.PagePicker().ask_user_choice(dict(MERGE)))
    assert len(sent) == 1  # the question, and no close: no page ever had it
    assert read == []  # and nothing was read back


def test_page_picker_leaves_a_question_the_panel_cannot_ask_to_the_terminal(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    picker = choice.PagePicker()

    with pytest.raises(NotImplementedError):
        asyncio.run(picker.ask_user_choice({**MERGE, "multi_select": True}))
    with pytest.raises(NotImplementedError):
        asyncio.run(picker.ask_user_choice({**MERGE, "options": []}))
    assert sent == []  # a page nobody can answer on is a panel nobody needs


def test_page_picker_gives_up_and_takes_the_panel_down(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)
    monkeypatch.setattr(choice, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(choice, "ANSWER_SECONDS", 0.0)

    with pytest.raises(TimeoutError):
        asyncio.run(choice.PagePicker().ask_user_choice(dict(MERGE)))
    assert sent[1] == {"type": "choice", "id": sent[0]["id"], "closed": True}


def test_page_picker_takes_the_panel_down_when_the_terminal_answered(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)

    async def cancel_the_wait() -> None:
        task = asyncio.create_task(choice.PagePicker().ask_user_choice(dict(MERGE)))
        await asyncio.sleep(0.05)  # long enough for the question to be posted
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_the_wait())
    assert sent[1] == {"type": "choice", "id": sent[0]["id"], "closed": True}


def test_page_ui_writes_nothing_and_never_answers_a_prompt(capsys) -> None:
    ui = choice.PageUI()

    assert isinstance(ui.picker, choice.PagePicker)
    ui.append_to_output("the answer", kind="answer")
    assert capsys.readouterr().err == ""
    ui.append_answer("# the answer")
    assert capsys.readouterr().err == ""

    with pytest.raises(NotImplementedError):
        asyncio.run(ui.ask_user("your name?"))


def test_enable_choice_attaches_a_ui_factory_that_builds_the_page_ui() -> None:
    class _Chat:
        def __init__(self) -> None:
            self.factories: list = []

        def append_ui_factory(self, factory) -> None:
            self.factories.append(factory)

    chat = _Chat()
    choice.enable_choice(chat)

    assert len(chat.factories) == 1
    ui = chat.factories[0](ctx=None, llm_task=None)
    assert isinstance(ui, choice.PageUI)


def test_a_page_answer_comes_back_through_the_face_server(live_server, monkeypatch) -> None:
    """The whole loop: the picker asks, a page reads the question and presses, the asker hears it."""
    monkeypatch.setattr(client, "AVATAR_URL", f"http://127.0.0.1:{live_server.port}/event")
    pressed: list[dict] = []

    def press_while_it_waits() -> None:
        conn, stream = live_server.open_events()
        try:
            question = next_event(stream)
            pressed.append(question)
            live_server.post(
                "/event",
                json.dumps({"type": "answer", "id": question["id"], "choice": "release"}),
            )
        finally:
            conn.close()

    threading.Thread(target=press_while_it_waits, daemon=True).start()
    assert asyncio.run(choice.PagePicker().ask_user_choice(dict(MERGE))) == "release"
    assert pressed[0]["question"] == "Which branch?"
    assert pressed[0]["type"] == "choice"
