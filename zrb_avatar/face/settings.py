"""Preferences she keeps between runs: music, autonomy switches, and the model."""

from __future__ import annotations

import json
import shutil
import subprocess
import time

from zrb_avatar import music
from zrb_avatar.face import bus, catalog, state
from zrb_avatar.face.policy import AUTONOMY, AUTONOMY_DEFAULTS


def set_music(playing: bool) -> None:
    """Remember the music state, and tell every open page if it changed."""
    with state.music_lock:
        state.system["playing"] = playing
        if state.music_choice is not None or playing == state.music["value"]:
            return
        state.music["value"] = playing
        bus.broadcast(json.dumps(state.music))


def choose_music(value) -> None:
    """Take `zrb-avatar music on|off|auto`, raising ValueError for anything else."""
    if value != "auto" and not isinstance(value, bool):
        raise ValueError('music value must be true, false or "auto"')
    with state.music_lock:
        state.music_choice = None if value == "auto" else value
        state.music["value"] = state.system["playing"] if value == "auto" else value
        bus.broadcast(json.dumps(state.music))


def music_state() -> dict:
    """What GET /music answers: whether she dances, and the choice holding that answer."""
    with state.music_lock:
        return {"playing": bool(state.music["value"]), "choice": state.music_choice}


def watch_music(command: list[str]) -> None:
    music.watch_music(command, set_music)


def macos_media(run=subprocess.run, timeout: float = 5) -> str | None:
    return music.macos_media(run=run, timeout=timeout, which=shutil.which)


def watch_macos_music() -> None:
    music.watch_macos_music(set_music, probe=macos_media)


def _is_agreed_now(what: str) -> bool:
    """Whether she is willing to do *what* at this moment. The caller holds `state.lock`."""
    held = state.autonomy_for.get(what)
    if held is not None:
        value, deadline = held
        if time.monotonic() < deadline:
            return value
        del state.autonomy_for[what]
    return state.autonomy.get(what, AUTONOMY_DEFAULTS.get(what, True))


def agreed(what: str) -> bool:
    """Whether she is willing to do `what` now: `dance`, `blush`, `emotion`, `greeting`, `cover`."""
    with state.lock:
        return _is_agreed_now(what)


def autonomy_state() -> dict:
    """What she agreed to do on her own, respecting active timed overrides."""
    with state.lock:
        return {name: _is_agreed_now(name) for name in AUTONOMY}


def choose_autonomy(value, seconds: float | None = None) -> None:
    """Update autonomy switches (persistently or for *seconds*) and notify open pages."""
    if not isinstance(value, dict):
        raise ValueError(
            f"autonomy takes an object of {' or '.join(AUTONOMY)}: true or false"
        )
    unknown = sorted(set(value) - set(AUTONOMY))
    if unknown:
        raise ValueError(f"no such switch: {', '.join(unknown)}")
    if not all(isinstance(one, bool) for one in value.values()):
        raise ValueError("each autonomy switch is true or false")
    if seconds is not None and (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or seconds <= 0
    ):
        raise ValueError("seconds is how long the switch holds: a number above zero")
    with state.autonomy_lock:
        with state.lock:
            before = dict(state.autonomy)
            before_for = dict(state.autonomy_for)
            if seconds is None:
                state.autonomy.update(value)
                for name in value:
                    state.autonomy_for.pop(name, None)
            else:
                deadline = time.monotonic() + seconds
                for name, one in value.items():
                    state.autonomy_for[name] = (one, deadline)
            whole = {name: _is_agreed_now(name) for name in AUTONOMY}
            saved = {
                name: one
                for name, one in state.autonomy.items()
                if one != AUTONOMY_DEFAULTS[name]
            }
            if not _is_agreed_now("cover") and state.pose.get("reflex"):
                state.pose.clear()
                bus.send_all(json.dumps({"type": "cover", "pool": None}))
        try:
            if seconds is None:
                state.AUTONOMY_FILE.parent.mkdir(parents=True, exist_ok=True)
                half = state.AUTONOMY_FILE.with_name(state.AUTONOMY_FILE.name + ".new")
                half.write_text(json.dumps(saved), encoding="utf-8")
                half.replace(state.AUTONOMY_FILE)
        except OSError as e:
            with state.lock:
                state.autonomy.clear()
                state.autonomy.update(before)
                state.autonomy_for.clear()
                state.autonomy_for.update(before_for)
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        bus.broadcast(json.dumps({"type": "autonomy", "value": whole}))


def load_autonomy() -> None:
    """Read her switches at start. Missing, unreadable, or invalid: keep defaults."""
    try:
        saved = json.loads(state.AUTONOMY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(saved, dict):
        return
    with state.lock:
        for name in AUTONOMY:
            if isinstance(saved.get(name), bool):
                state.autonomy[name] = saved[name]


def choose_model(value) -> None:
    """Take a model name she has, remember it on disk, and tell every open page."""
    if not isinstance(value, str) or value not in catalog.models():
        raise ValueError("no such model")
    with state.model_lock:
        with state.lock:
            before = state.model["value"]
            state.model["value"] = value
        try:
            state.MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
            half = state.MODEL_FILE.with_name(state.MODEL_FILE.name + ".new")
            half.write_text(value, encoding="utf-8")
            half.replace(state.MODEL_FILE)
        except OSError as e:
            with state.lock:
                state.model["value"] = before
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        bus.broadcast(json.dumps(state.model))


def load_model() -> None:
    """Read the model she last chose at start."""
    try:
        saved = state.MODEL_FILE.read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        return
    if saved in catalog.models():
        with state.lock:
            state.model["value"] = saved


def chosen_model() -> str | None:
    """The model a model event picked, while it is still in the folders."""
    return state.model["value"] if state.model["value"] in catalog.models() else None


def showing() -> dict:
    """What GET /model answers: the chosen model, and the models the open pages show."""
    with state.lock:
        shown = sorted(set(state.showing.values()))
    return {"chosen": chosen_model(), "showing": shown}
