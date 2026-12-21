"""Tests for `zrb_avatar.client`: Mouth RMS windowing, captions, hooks, and env prefix."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
import importlib
import os

import pytest

zrb = pytest.importorskip("zrb")

from zrb_avatar import client as face_client  # noqa: E402
from zrb_avatar import config  # noqa: E402
from zrb_avatar.client import MOUTH_STEP, Mouth, loudness  # noqa: E402

try:
    from zrb.llm.capabilities.hook import HookEvent
except ImportError:
    from zrb.llm.hook import HookEvent


class _Streamed:
    sample_rate = 22050

    def __init__(self) -> None:
        self.chunks = [b"\xff\x7f" * 2048] * 10


class _Hooks:
    def __init__(self) -> None:
        self.registered = []

    def add_hook(self, hook, events) -> None:
        self.registered.append((hook, events))


class _Context:
    event = "not a session start"
    event_data = None


def _hook_for(hooks: _Hooks, name: str):
    for hook, events in hooks.registered:
        if any(getattr(event, "name", "") == name for event in events):
            return hook
    raise AssertionError(f"nothing registered for {name}")


def _every_paint(context, name: str, monkeypatch) -> list[dict]:
    paints: list[dict] = []
    registry = _Hooks()
    face_client.face_hooks(registry)
    monkeypatch.setattr(face_client, "send", paints.append)
    for hook, events in registry.registered:
        if any(getattr(event, "name", "") == name for event in events):
            asyncio.run(hook(context))
    return paints


def test_mouth_loudness_and_chunk_boundaries() -> None:
    assert loudness(bytes(3840), 24000) == [0.0, 0.0]
    assert loudness(b"\xff\x7f" * 960, 24000) == [1.0]

    half = Mouth(22050)
    assert half.feed(b"\xff\x7f" * 441) == []
    assert half.feed(b"\xff\x7f" * 441) == [1.0]
    assert half.flush() == []
    assert Mouth(22050).flush() == []

    mouth, chunks, rate = Mouth(22050), 586, 22050
    voiced = sum(len(mouth.feed(b"\xff\x7f" * 2048)) for _ in range(chunks)) + len(
        mouth.flush()
    )
    assert abs(voiced * MOUTH_STEP - chunks * 2048 / rate) <= MOUTH_STEP


def test_with_mouth_streams_values_and_subtitles(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(face_client, "send", sent.append)
    streamed = face_client.with_mouth(_Streamed())
    assert len(list(streamed.chunks)) == 10
    assert len(sent) == 11 and sent[-1]["type"] == "mouth"
    assert abs(sum(len(m["values"]) for m in sent) * MOUTH_STEP - 10 * 2048 / 22050) <= MOUTH_STEP

    spoken: list[dict] = []
    monkeypatch.setattr(face_client, "send", spoken.append)
    captioned = face_client.with_mouth(_Streamed(), "Good morning, Go.")
    assert len(list(captioned.chunks)) == 10
    assert spoken[0] == {"type": "subtitle", "text": "Good morning, Go."}
    assert spoken[-1] == {"type": "subtitle", "clear": True}
    assert sum(m["type"] == "mouth" for m in spoken) == 11

    quiet: list[dict] = []
    monkeypatch.setattr(face_client, "send", quiet.append)
    monkeypatch.setattr(face_client, "SUBTITLE", False)
    uncaptioned = face_client.with_mouth(_Streamed(), "not captioned")
    assert len(list(uncaptioned.chunks)) == 10
    assert not any(m["type"] == "subtitle" for m in quiet)


def test_face_hooks_states_captions_and_turns(monkeypatch) -> None:
    lines: list[dict] = []
    monkeypatch.setattr(face_client, "send", lines.append)
    registry = _Hooks()
    face_client.face_hooks(registry)
    for event in ("PRE_TOOL_USE", "PERMISSION_REQUEST", "STOP"):
        asyncio.run(_hook_for(registry, event)(_Context()))
    assert lines[:2] == [
        {"type": "state", "value": "tool"},
        {"type": "status", "text": "(working…)"},
    ]
    assert {"type": "status", "text": "(waiting for your answer…)"} in lines
    assert lines[-2:] == [
        {"type": "state", "value": "idle"},
        {"type": "status", "text": ""},
    ]

    muted: list[dict] = []
    monkeypatch.setattr(face_client, "send", muted.append)
    monkeypatch.setattr(face_client, "SUBTITLE", False)
    quiet_registry = _Hooks()
    face_client.face_hooks(quiet_registry)
    asyncio.run(_hook_for(quiet_registry, "PRE_TOOL_USE")(_Context()))
    assert muted == [{"type": "state", "value": "tool"}]


def test_face_hooks_conversation_turns_and_nested_isolation(monkeypatch) -> None:
    class _Spoken(_Context):
        prompt = "what is on the stove"
        last_assistant_message = "Rice, and nothing under it."

    class _NestedSpoken(_Spoken):
        event_data = {"nested_run": True}

    class _Silent(_Context):
        prompt = None
        last_assistant_message = "   "

    user_turns = [
        m for m in _every_paint(_Spoken(), "USER_PROMPT_SUBMIT", monkeypatch) if m["type"] == "message"
    ]
    assert user_turns == [{"type": "message", "role": "user", "text": "what is on the stove"}]
    reply_turns = [
        m for m in _every_paint(_Spoken(), "STOP", monkeypatch) if m["type"] == "message"
    ]
    assert reply_turns == [
        {"type": "message", "role": "assistant", "text": "Rice, and nothing under it."}
    ]
    assert [
        m for m in _every_paint(_NestedSpoken(), "STOP", monkeypatch) if m["type"] == "message"
    ] == []
    assert [
        m for m in _every_paint(_Silent(), "STOP", monkeypatch) if m["type"] == "message"
    ] == []

    class _Nested(_Context):
        event_data = {"nested_run": True}

    for nested_event in ("USER_PROMPT_SUBMIT", "PRE_TOOL_USE", "PERMISSION_REQUEST", "STOP"):
        assert _every_paint(_Nested(), nested_event, monkeypatch) == []

    if getattr(HookEvent, "PERMISSION_RESOLVED", None) is not None:
        class _Answered(_Context):
            event_data = {"approved": True}

        class _Denied(_Context):
            event_data = {"approved": False}

        class _NestedAnswered(_Context):
            event_data = {"approved": True, "nested_run": True}

        assert _every_paint(_NestedAnswered(), "PERMISSION_RESOLVED", monkeypatch) == []
        assert _every_paint(_Answered(), "PERMISSION_RESOLVED", monkeypatch) == [
            {"type": "state", "value": "tool"},
            {"type": "status", "text": "(working…)"},
        ]
        assert _every_paint(_Denied(), "PERMISSION_RESOLVED", monkeypatch) == [
            {"type": "state", "value": "thinking"},
            {"type": "status", "text": "(thinking…)"},
        ]

    if getattr(HookEvent, "EMOTION", None) is not None:
        class _Emotion(_Context):
            emotion = "happy"
            emotion_source = "prompt"

        class _NestedEmotion(_Emotion):
            event_data = {"nested_run": True}

        assert _every_paint(_NestedEmotion(), "EMOTION", monkeypatch) == []
        assert _every_paint(_Emotion(), "EMOTION", monkeypatch) == [
            {"type": "emotion", "value": "happy", "source": "prompt"}
        ]


def test_face_hooks_leave_a_tool_call_in_the_history(monkeypatch) -> None:
    class _Called(_Context):
        tool_name = "Bash"
        tool_input = {"command": "git status --short", "purpose": "  See what\nchanged  "}

    class _LongWinded(_Context):
        tool_name = "Read"
        tool_input = {"purpose": "zrb_avatar/client.py " * 10}

    class _Silent(_Context):
        tool_name = "Something"
        tool_input = {"unheard_of": "x"}

    class _Secret(_Context):
        tool_name = "Bash"
        tool_input = {
            "command": "curl -H 'Authorization: Bearer sk-live-123'",
            "purpose": "Check the API",
        }

    class _SecretWithoutPurpose(_Context):
        tool_name = "Bash"
        tool_input = {"command": "curl -H 'Authorization: Bearer sk-live-123'"}

    class _Nested(_Called):
        event_data = {"nested_run": True}

    def lines(context) -> list[dict]:
        return [
            m
            for m in _every_paint(context, "PRE_TOOL_USE", monkeypatch)
            if m["type"] == "message"
        ]

    # The tool's own words, on one line, with the whitespace a command carries collapsed.
    assert lines(_Called()) == [
        {"type": "message", "role": "tool", "text": "Bash · See what changed"}
    ]
    # One line, however long the tool was: a sheet entry is not a paragraph.
    long_winded = lines(_LongWinded())[0]["text"]
    assert long_winded.startswith("Read · zrb_avatar/client.py")
    assert len(long_winded) == len("Read · ") + face_client.TOOL_LINE
    assert long_winded.endswith("…")
    # The command itself never travels: this text is stored and replayed to every page,
    # and a command can carry a token. Only the words a tool wrote for a person to read do.
    assert lines(_Secret()) == [
        {"type": "message", "role": "tool", "text": "Bash · Check the API"}
    ]
    assert lines(_SecretWithoutPurpose()) == [
        {"type": "message", "role": "tool", "text": "Bash"}
    ]
    # A call that names nothing it is for is still worth a line: the name alone.
    assert lines(_Silent()) == [{"type": "message", "role": "tool", "text": "Something"}]
    # A sub-agent's calls are not the conversation's, the same as its state.
    assert lines(_Nested()) == []


def test_face_hooks_tell_the_page_when_a_new_session_starts(monkeypatch) -> None:
    class _Ran(_Context):
        def __init__(self, command) -> None:
            self.event_data = {"command": command, "args": "", "handled": True}

    def sessions(context) -> list[dict]:
        return [
            m
            for m in _every_paint(context, "POST_COMMAND", monkeypatch)
            if m["type"] == "session"
        ]

    # zrb's own names for it, however they were typed.
    assert sessions(_Ran("/clear")) == [{"type": "session", "reset": True}]
    assert sessions(_Ran(" /NEW ")) == [{"type": "session", "reset": True}]
    # Any other command leaves the sheet alone.
    assert sessions(_Ran("/plan")) == []
    assert sessions(_Ran("/load other")) == []
    # A payload that names no command says nothing.
    assert sessions(_Context()) == []
    # A run another run started is not the conversation.
    nested = _Ran("/clear")
    nested.event_data["nested_run"] = True
    assert sessions(nested) == []


def test_clear_follows_the_names_zrb_is_configured_with(monkeypatch) -> None:
    monkeypatch.setattr(face_client, "CFG", SimpleNamespace(LLM_UI_COMMAND_CLEAR=["/reset"]))
    assert face_client._is_clear("/reset")
    assert not face_client._is_clear("/clear")
    assert not face_client._is_clear(None)


def test_face_hooks_greeting_only_on_fresh_session(monkeypatch) -> None:
    class _Fresh(_Context):
        event = HookEvent.SESSION_START

    class _Resumed(_Fresh):
        event_data = {"history": ["an earlier turn"]}

    monkeypatch.setattr(face_client, "AVATAR_URL", "http://127.0.0.1:9/event")
    greeted = _every_paint(_Fresh(), "SESSION_START", monkeypatch)
    assert {"type": "action", "value": "greeting"} in greeted

    resumed = _every_paint(_Resumed(), "SESSION_START", monkeypatch)
    assert not any(message.get("type") == "action" for message in resumed)


def test_client_url_env_prefix_ignores_retired_face_url() -> None:
    saved_prefix = os.environ.pop(config.PREFIX_VAR, None)
    saved_env = {k: os.environ.get(k) for k in ("ZRB_AVATAR_URL", "ZRB_FACE_URL")}
    try:
        os.environ["ZRB_FACE_URL"] = "http://127.0.0.1:1/event"
        os.environ.pop("ZRB_AVATAR_URL", None)
        importlib.reload(face_client)
        assert face_client.AVATAR_URL == "http://127.0.0.1:7777/event"

        os.environ["ZRB_AVATAR_URL"] = "http://127.0.0.1:8899/event"
        importlib.reload(face_client)
        assert face_client.AVATAR_URL == "http://127.0.0.1:8899/event"
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if saved_prefix is not None:
            os.environ[config.PREFIX_VAR] = saved_prefix
        importlib.reload(face_client)
