"""Tests for the page as a place to approve a tool call (`zrb_plugin/approval.py`)."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

pytest.importorskip("zrb")

from tests.conftest import next_event  # noqa: E402
from zrb_avatar import client  # noqa: E402
from zrb_avatar.zrb_plugin import approval, choice  # noqa: E402
from zrb_avatar.zrb_plugin.compat import ApprovalContext  # noqa: E402

CALL = ApprovalContext(
    tool_name="execute_shell_command",
    tool_args={"command": "rm -rf build", "cwd": "/Users/go/zrb"},
    tool_call_id="call-1",
)


def _posting(sent: list[dict]):
    """A stand-in for `client.send` that keeps what it was given and says it landed."""

    def take(message: dict) -> bool:
        sent.append(message)
        return True

    return take


def test_the_page_is_asked_with_the_tool_and_its_arguments(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: {"answer": "Approve"})

    result = asyncio.run(approval.PageApprovalChannel().request_approval(CALL))

    assert result.approved is True and result.override_args is None
    asked = sent[0]
    assert asked["type"] == "choice" and asked["id"]
    assert asked["header"] == approval.APPROVAL_HEADER
    assert asked["question"] == "Allow execute_shell_command to run?"
    assert asked["context"] == "command: rm -rf build\ncwd: /Users/go/zrb"
    assert [option["label"] for option in asked["options"]] == [
        approval.APPROVE_LABEL,
        approval.DENY_LABEL,
    ]
    # An answered question is already down: nothing closed it a second time.
    assert sent == [asked]


def test_a_denial_says_it_came_from_the_page(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))

    monkeypatch.setattr(client, "ask", lambda path, timeout=2: {"answer": "Deny"})
    denied = asyncio.run(approval.PageApprovalChannel().request_approval(CALL))
    assert denied.approved is False
    assert denied.message == approval.DENIAL

    # A page cannot approve a call by posting something that is not the approval word.
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: {"answer": "sure, go"})
    other = asyncio.run(approval.PageApprovalChannel().request_approval(CALL))
    assert other.approved is False
    assert other.message == f"{approval.DENIAL}: sure, go"


def test_the_channel_steps_aside_when_no_face_is_running(monkeypatch) -> None:
    sent: list[dict] = []
    read: list[str] = []

    def refused(message: dict) -> bool:
        sent.append(message)
        return False

    monkeypatch.setattr(client, "send", refused)
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: read.append(path))

    # Raising is how a channel leaves the race: zrb's multiplex waits on the terminal instead.
    with pytest.raises(LookupError):
        asyncio.run(approval.PageApprovalChannel().request_approval(CALL))
    assert len(sent) == 1  # the question, and no close: no page ever had it
    assert read == []


def test_a_wait_nobody_answers_gives_up_and_takes_the_panel_down(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)
    monkeypatch.setattr(choice, "POLL_SECONDS", 0.0)
    monkeypatch.setattr(choice, "ANSWER_SECONDS", 0.0)

    with pytest.raises(TimeoutError):
        asyncio.run(approval.PageApprovalChannel().request_approval(CALL))
    assert sent[1] == {"type": "choice", "id": sent[0]["id"], "closed": True}


def test_the_panel_comes_down_when_the_terminal_answered(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)

    async def cancel_the_wait() -> None:
        task = asyncio.create_task(
            approval.PageApprovalChannel().request_approval(CALL)
        )
        await asyncio.sleep(0.05)  # long enough for the question to be posted
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_the_wait())
    assert sent[1] == {"type": "choice", "id": sent[0]["id"], "closed": True}


def test_long_arguments_are_cut_to_what_a_panel_can_show(monkeypatch) -> None:
    monkeypatch.setattr(approval, "CONTEXT_CHARS", 20)
    line = approval._arguments_line({"command": "x" * 100, "cwd": "/tmp"})
    # The cut plus the mark that says it was cut, and nothing more than that.
    assert len(line) <= approval.CONTEXT_CHARS + len(" …")
    assert line.startswith("command: xxx") and line.endswith(" …")

    # A value that is not a string is shown as JSON, and an absent one is left out rather
    # than painted as the word `None`.
    assert approval._arguments_line({"a": 1, "b": None, "c": ["x"]}) == 'a: 1\nc: ["x"]'
    assert approval._arguments_line(None) == ""


def test_a_close_never_overtakes_the_question_it_closes(monkeypatch) -> None:
    """The close lands after the question it closes, never before.

    A question still on its way when the wait ends would otherwise arrive after its own close:
    the server takes the close for an id it has never seen, then opens the panel on every page,
    and the arguments of a call already decided stay up while the window is open. The question
    is therefore sent as this coroutine's own work, with no await between it and the close.
    """
    sent: list[dict] = []
    in_flight = threading.Event()

    def slow(message: dict) -> bool:
        if message.get("closed"):
            sent.append(message)
            return True
        in_flight.set()
        time.sleep(0.1)  # the POST is still on its way when the wait is cancelled
        sent.append(message)
        return True

    monkeypatch.setattr(client, "send", slow)
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)

    async def cancel_while_in_flight() -> None:
        task = asyncio.create_task(
            approval.PageApprovalChannel().request_approval(CALL)
        )
        assert await asyncio.to_thread(in_flight.wait, 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_while_in_flight())
    assert [bool(message.get("closed")) for message in sent] == [False, True]


def test_notifying_a_page_says_nothing(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", _posting(sent))
    asyncio.run(approval.PageApprovalChannel().notify("a call started", CALL))
    assert sent == []


def test_enable_approval_adds_the_channel_beside_the_terminal() -> None:
    class _Chat:
        def __init__(self) -> None:
            self.channels: list = []

        def append_approval_channel(self, channel) -> None:
            self.channels.append(channel)

    chat = _Chat()
    approval.enable_approval(chat)

    assert len(chat.channels) == 1
    assert isinstance(chat.channels[0], approval.PageApprovalChannel)


def test_a_page_approves_a_call_through_the_face_server(live_server, monkeypatch) -> None:
    """The whole loop: the channel asks, a page reads the question and presses, zrb hears it."""
    monkeypatch.setattr(client, "AVATAR_URL", f"http://127.0.0.1:{live_server.port}/event")
    pressed: list[dict] = []

    def press_while_it_waits() -> None:
        conn, stream = live_server.open_events()
        try:
            question = next_event(stream)
            pressed.append(question)
            live_server.post(
                "/event",
                json.dumps(
                    {"type": "answer", "id": question["id"], "choice": "Approve"}
                ),
            )
        finally:
            conn.close()

    threading.Thread(target=press_while_it_waits, daemon=True).start()
    result = asyncio.run(approval.PageApprovalChannel().request_approval(CALL))

    assert result.approved is True
    assert pressed[0]["header"] == "approval"
    assert pressed[0]["question"] == "Allow execute_shell_command to run?"
    assert pressed[0]["context"].startswith("command: rm -rf build")
