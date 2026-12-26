"""Tests for `zrb_avatar.zrb_side` and `zrb_avatar.zrb_plugin` (tools, sensing, compat)."""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("zrb")

import zrb_avatar.zrb_side as face_zrb  # noqa: E402
from zrb_avatar import client  # noqa: E402
from zrb_avatar.zrb_plugin import pose_spec, sensing, tools  # noqa: E402

TOOL_PROSE_BUDGET = 4_700
TOOL_PROSE_CAP = 1_400


def test_eleven_avatar_tools_registered_and_within_docstring_budget() -> None:
    assert len(tools.ALL_TOOLS) == 11
    prose = {fn.__name__: len(inspect.cleandoc(fn.__doc__ or "")) for fn in tools.ALL_TOOLS}
    over = {name: size for name, size in prose.items() if size > TOOL_PROSE_CAP}
    assert not over, f"tool description over {TOOL_PROSE_CAP} chars: {over}"
    assert sum(prose.values()) <= TOOL_PROSE_BUDGET
    assert not hasattr(face_zrb, "nudge_watch")


def test_avatar_blink_tool(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", sent.append)

    assert tools.AvatarBlink() == "Blinked for 0.2 s."
    assert sent[-1] == {"type": "blink", "eyes": "both", "seconds": 0.2}
    assert tools.AvatarBlink(eyes="right", seconds=0.5) == "Winked with the right eye (0.5 s)."
    assert sent[-1] == {"type": "blink", "eyes": "right", "seconds": 0.5}
    assert tools.AvatarBlink(eyes=" Right ") == "Winked with the right eye (0.2 s)."
    assert tools.AvatarBlink(seconds=60) == "Blinked for 2 s."
    assert sent[-1]["seconds"] == 2.0
    assert tools.AvatarBlink(seconds=0) == "Blinked for 0.08 s."

    sent.clear()
    assert tools.AvatarBlink(eyes="wink").startswith("eyes must be one of both, left, right")
    assert tools.AvatarBlink(seconds="slow").startswith("seconds must be a number")
    assert tools.AvatarBlink(seconds=True).startswith("seconds must be a number")
    assert sent == []


def test_avatar_face_tool(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", sent.append)

    assert tools.AvatarFace() == "pout, normal, fading after six seconds."
    assert sent[-1] == {"type": "emotion", "value": "pout", "strength": 1.0}
    assert tools.AvatarFace(" Angry ") == "angry, normal, fading after six seconds."
    assert tools.AvatarFace("smirk", "soft") == "smirk, soft, fading after six seconds."
    assert sent[-1]["strength"] == 0.5
    assert tools.AvatarFace("sleepy", "STRONG") == "sleepy, strong, fading after six seconds."
    assert sent[-1]["strength"] == 1.5
    assert tools.AvatarFace("smug").startswith("emotion must be one of happy")
    assert tools.AvatarFace("pout", "hard").startswith("strength must be one of soft")
    assert len(sent) == 4


def test_avatar_pose_table_and_receipt(monkeypatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(client, "send", sent.append)
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: None)

    table = tools.AvatarPose()
    assert table.startswith("Nothing to move.")
    for joint in ("wrist", "elbow", "arm", "shoulder", "spine", "neck", "leg", "knee", "ankle", "toe"):
        assert f"{joint} " in table
    assert sent == []

    held = tools.AvatarPose(left_hand="chest", seconds=0)
    assert held.startswith("Holding left_hand: chest until you let go (AvatarRest).")
    assert "No page answered within 0.3 s" in held
    assert sent[-1]["hold"] is True and sent[-1]["leftHand"] == "chest"
    assert len(sent[-1]["nonce"]) == 8

    assert tools.AvatarPose(amount="half").startswith("amount must be a number")
    assert tools.AvatarPose(chest=[1, 2]).startswith("chest must be")

    # With a page answering /posed?nonce=...
    asked: list[str] = []
    took = {
        "gesture": "wave",
        "rightHand": "wave",
        "head": "tilt-left",
        "spine": [0, 0, -3],
        "placed": ["left"],
        "seconds": 5,
    }
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: (asked.append(path), took)[1])
    said = tools.AvatarPose(gesture="wave", seconds=5)
    assert said == (
        "Holding gesture: wave for 5 s. The page took gesture wave; right hand wave; "
        "head tilt-left; spine bend 0, turn 0, side -3; hand placed by IK on left; for 5 s."
    )
    assert asked[-1] == f"posed?nonce={sent[-1]['nonce']}"
    took["model"] = "tara"
    assert pose_spec.describe_took(took).endswith("; on tara")
    assert pose_spec.describe_took({}) == "the pose as given"


def test_avatar_autonomy_and_status(monkeypatch) -> None:
    sent: list[dict] = []
    state = {"dance": False, "blush": True, "emotion": True, "greeting": True, "cover": True}

    def fake_send(msg: dict) -> None:
        sent.append(msg)
        if msg.get("type") == "autonomy":
            state.update(msg["value"])

    monkeypatch.setattr(client, "send", fake_send)
    monkeypatch.setattr(client, "ask", lambda path, timeout=2: dict(state) if path == "autonomy" else None)

    reply = tools.AvatarAutonomy(dance=True)
    assert "dance" in reply and "not" not in reply
    assert sent[-1] == {"type": "autonomy", "value": {"dance": True}}

    timed = tools.AvatarAutonomy(cover=False, seconds=60)
    assert "For the next 60 seconds." in timed
    assert sent[-1] == {"type": "autonomy", "value": {"cover": False}, "seconds": 60}

    assert tools.AvatarAutonomy(seconds=0).startswith("Seconds is how long")
    assert tools.AvatarStatus().startswith("face — ")


def test_sensing_presence_and_ambient_line(monkeypatch) -> None:
    saved_face = dict(sensing._face)
    try:
        assert sensing.presence_size(SimpleNamespace(data=b"x" * (sensing.CAMERA_PRESENT_BYTES + 1)))
        assert not sensing.presence_size(SimpleNamespace(data=b"x"))
        assert sensing.presence_idle(10.0)
        assert not sensing.presence_idle(sensing.PRESENCE_SECONDS + 1)

        changed, _ = sensing._set_presence(True, "input idle", 100.0)
        assert changed is True
        changed2, _ = sensing._set_presence(True, "input idle", 105.0)
        assert changed2 is False
        assert "someone at the desk by input idle" in sensing._ambient_line()

        assert sensing.view_turn({"part": "chest", "side": "front", "close": True, "shy": True})
        assert sensing.view_turn({"part": "face", "side": "front", "close": False, "shy": False}) is None
    finally:
        sensing._face.clear()
        sensing._face.update(saved_face)


def test_proactive_turn_opens_with_system_marker(monkeypatch) -> None:
    """A talk-first turn is not typed by the user; the `[SYSTEM ` opening says so to the agent."""
    saved = dict(sensing._companion)
    try:
        for channel in ("view", "camera", "idle-timer"):
            text = sensing._proactive("hello", channel).text
            assert text.startswith(f"[SYSTEM {channel.upper()}, not typed by the user] hello")
    finally:
        sensing._companion.clear()
        sensing._companion.update(saved)


def test_all_zrb_imports_in_plugin_resolve() -> None:
    """Every `from zrb... import ...` in zrb_side.py and zrb_plugin/ resolves (or has a working fallback)."""
    pkg_root = Path(__file__).resolve().parent.parent / "zrb_avatar"
    files = [pkg_root / "zrb_side.py", *sorted((pkg_root / "zrb_plugin").glob("*.py"))]

    def resolves(node: ast.ImportFrom) -> bool:
        try:
            imported = importlib.import_module(node.module or "")
        except ImportError:
            return False
        return all(hasattr(imported, alias.name) for alias in node.names)

    def rescues(
        node: ast.ImportFrom, parents: dict[int, ast.AST]
    ) -> list[ast.ImportFrom]:
        child: ast.AST = node
        while id(child) in parents:
            child = parents[id(child)]
            if isinstance(child, ast.Try):
                return [
                    other
                    for handler in child.handlers
                    for other in ast.walk(handler)
                    if isinstance(other, ast.ImportFrom)
                    and other.module
                    and sorted(a.name for a in other.names)
                    == sorted(a.name for a in node.names)
                    and resolves(other)
                ]
        return []

    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        fallbacks = {
            id(node)
            for handler in ast.walk(tree)
            if isinstance(handler, ast.ExceptHandler)
            for node in ast.walk(handler)
            if isinstance(node, ast.ImportFrom)
        }
        parents = {
            id(child): parent
            for parent in ast.walk(tree)
            for child in ast.iter_child_nodes(parent)
        }

        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            if node.module != "zrb" and not node.module.startswith("zrb."):
                continue
            if id(node) in fallbacks:
                continue
            assert resolves(node) or rescues(node, parents), (
                path.name,
                node.module,
                "no layout resolves",
            )


def test_voice_is_reported_on_change_and_repeated_only_after_a_while(monkeypatch) -> None:
    here = {"remote": False, "mode": "on_demand"}
    monkeypatch.setattr(sensing, "voice_is_here", lambda: here["remote"])
    monkeypatch.setattr(sensing, "get_listen_mode", lambda: here["mode"])
    monkeypatch.setattr(sensing, "get_talk_command", lambda: "/voice")
    monkeypatch.setattr(sensing, "CFG", SimpleNamespace(LLM_ASSISTANT_NAME="Zaruba"))

    first = sensing.voice_report(None, 0.0, 100.0)
    assert first == {
        "type": "voice",
        "remote": False,
        "name": "Zaruba",
        "mode": "on_demand",
        "talk": "/voice",
    }
    told = (first["remote"], first["name"], first["mode"], first["talk"])

    # Nothing changed: the server already has it.
    assert sensing.voice_report(told, 100.0, 101.0) is None
    assert sensing.voice_report(told, 100.0, 100.0 + sensing.VOICE_REPEAT_SECONDS - 0.1) is None
    # Told again once it has been a while, for a server that restarted and forgot.
    assert sensing.voice_report(told, 100.0, 100.0 + sensing.VOICE_REPEAT_SECONDS) == first
    # A change goes at once.
    here["remote"] = True
    assert sensing.voice_report(told, 100.0, 101.0) == {**first, "remote": True}


def test_switching_hands_free_on_is_reported_at_once(monkeypatch) -> None:
    """The page listens on its own within a second of `/handsfree`, not at the next repeat."""
    here = {"mode": "on_demand"}
    monkeypatch.setattr(sensing, "voice_is_here", lambda: True)
    monkeypatch.setattr(sensing, "get_listen_mode", lambda: here["mode"])
    monkeypatch.setattr(sensing, "get_talk_command", lambda: "/voice")
    monkeypatch.setattr(sensing, "CFG", SimpleNamespace(LLM_ASSISTANT_NAME="Zaruba"))
    first = sensing.voice_report(None, 0.0, 100.0)
    assert first is not None
    told = (first["remote"], first["name"], first["mode"], first["talk"])

    here["mode"] = "hands_free"
    report = sensing.voice_report(told, 100.0, 101.0)
    assert report is not None and report["mode"] == "hands_free"


FACADES = ("zrb.plugin", "zrb.plugin.media", "zrb.plugin.ui")
# `from zrb import cli` is the stable top level; `read_file` is a general utility zrb does
# not offer as part of the plugin API.
ZRB_ALLOWED = {"zrb", "zrb.util.file"}
AVATAR_COMMANDS = {
    "action",
    "actions",
    "anim",
    "dirs",
    "model",
    "models",
    "music",
    "render",
    "serve",
    "snapshot",
    "start",
    "status",
    "stop",
}


def _zrb_imports(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
    return [name for name in found if name == "zrb" or name.startswith("zrb.")]


def test_the_zrb_side_imports_only_the_plugin_api() -> None:
    """A deep `zrb.llm...` path is the compatibility ladder again: `zrb.plugin` is promised."""
    root = Path(__file__).resolve().parent.parent
    files = [*sorted((root / "zrb_avatar").rglob("*.py")), root / "zrb_init.py"]
    offenders = {}
    for path in files:
        deep = [
            name
            for name in _zrb_imports(path)
            if name not in ZRB_ALLOWED and not name.startswith("zrb.plugin")
        ]
        if deep:
            offenders[str(path.relative_to(root))] = deep
    assert not offenders, f"import from zrb.plugin instead: {offenders}"


def test_compat_re_exports_only_what_the_facades_promise() -> None:
    """Every name the package takes from zrb is a facade name, and the same object."""
    facades = [importlib.import_module(name) for name in FACADES]
    compat = importlib.import_module("zrb_avatar.zrb_plugin.compat")
    for name in compat.__all__:
        promised = [getattr(facade, name) for facade in facades if name in dir(facade)]
        assert promised, f"{name} is on no zrb.plugin facade"
        assert any(getattr(compat, name) is value for value in promised), name


def test_the_console_commands_are_tasks_under_the_avatar_group() -> None:
    tasks = importlib.import_module("zrb_avatar.tasks")
    assert tasks.avatar_group.name == "avatar"
    assert AVATAR_COMMANDS <= set(tasks.avatar_group.subtasks)


def test_a_task_returns_the_string_the_console_command_prints(monkeypatch) -> None:
    """zrb's runner prints a task's non-None result, so the action hands the text back."""
    tasks = importlib.import_module("zrb_avatar.tasks")
    said = "running as pid 4242, from /tmp/server.pid; answering on port 7777"
    monkeypatch.setattr(tasks.commands, "status", lambda: said)
    assert tasks.avatar_group.subtasks["status"].action(None) == said
