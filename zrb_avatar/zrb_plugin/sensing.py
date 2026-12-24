"""Ambient sensing, presence probing, and proactive talk-first triggers for zrb."""

from __future__ import annotations

import asyncio
import datetime
import os
import time

from zrb_avatar import client
from zrb_avatar.idle import LastInput
from zrb_avatar.zrb_plugin.compat import (
    CFG,
    CameraConfig,
    HookContext,
    HookEvent,
    HookManager,
    HookResult,
    InputProvenance,
    TriggerInput,
    capture_photo,
    get_camera_backend,
    get_listen_mode,
    get_talk_command,
    is_speaking,
)
from zrb_avatar.zrb_plugin.speech import NOTHING_TO_SAY, voice_is_here


def _setting(name: str, default: str) -> str:
    return os.getenv(f"{CFG.ENV_PREFIX}_AVATAR_{name}", default)


def _hours(name: str, default: str) -> range:
    """Hours of the day, from a setting like "7-24": 24 is the end of the day."""
    first, _, last = _setting(name, default).partition("-")
    try:
        return range(int(first), int(last))
    except ValueError:
        print(f"{CFG.ENV_PREFIX}_AVATAR_{name} is not like {default}; using {default}")
        first, _, last = default.partition("-")
        return range(int(first), int(last))


TALK_FIRST = {s.strip() for s in _setting("TALK_FIRST", "").split(",") if s.strip()}
IDLE_MINUTES = float(_setting("IDLE_MINUTES", "45"))
COOLDOWN_SECONDS = float(_setting("COOLDOWN", "1200"))
PROACTIVE_PROMPT = _setting(
    "PROACTIVE_PROMPT",
    "Say something short and natural only if it is worth saying; "
    "otherwise reply exactly {nothing_to_say}",
)
CAMERA_INTERVAL_SECONDS = float(_setting("CAMERA_INTERVAL", "20"))
CAMERA_PRESENT_BYTES = int(_setting("CAMERA_PRESENT_BYTES", "25000"))
VIEW_COOLDOWN_SECONDS = float(_setting("VIEW_COOLDOWN", "30"))
PRESENCE = _setting("PRESENCE", "off").strip().lower()
PRESENCE_INTERVAL_SECONDS = float(_setting("PRESENCE_INTERVAL", "5"))
PRESENCE_SECONDS = float(_setting("PRESENCE_SECONDS", "300"))
BACK_SECONDS = 300
MODEL_SECONDS = float(_setting("MODEL_SECONDS", "5"))
SIDES = {
    "front": "the front",
    "behind": "behind",
    "side": "the side",
    "below": "below",
    "above": "above",
}
ALL_OF_HER = 1.0
AWAKE_HOURS = _hours("AWAKE_HOURS", "8-22")

PRESENCE_SOURCES = {"off": None, "size": "photo size", "idle": "input idle"}

_companion = {
    "busy": False,
    "last_user_turn": time.monotonic(),
    "last_proactive": 0.0,
    "last_view": 0.0,
}

_face: dict = {
    "present": None,
    "presence_from": "",
    "present_since": None,
    "away_since": None,
    "view": {},
    "view_at": None,
    "model": None,
    "music": False,
}

_turns: asyncio.Queue | None = None


def _track_busy(hooks: HookManager) -> None:
    async def on_start(_: HookContext) -> HookResult:
        _companion["busy"] = True
        _companion["last_user_turn"] = time.monotonic()
        return HookResult()

    async def on_stop(_: HookContext) -> HookResult:
        _companion["busy"] = False
        return HookResult()

    hooks.add_hook(on_start, events=[HookEvent.USER_PROMPT_SUBMIT])
    hooks.add_hook(on_stop, events=[HookEvent.STOP, HookEvent.STOP_FAILURE])


def _may_speak_first() -> bool:
    return (
        not _companion["busy"]
        and not is_speaking()
        and datetime.datetime.now().hour in AWAKE_HOURS
        and time.monotonic() - _companion["last_proactive"] > COOLDOWN_SECONDS
    )


def _proactive(text: str, channel: str, attachments: tuple = ()) -> TriggerInput:
    _companion["last_proactive"] = time.monotonic()
    instruction = PROACTIVE_PROMPT.replace("{nothing_to_say}", NOTHING_TO_SAY).strip()
    return TriggerInput(
        text=(
            f"[SYSTEM {channel.upper()}, not typed by the user] {text}"
            + (f" {instruction}" if instruction else "")
        ),
        attachments=attachments,
        source=InputProvenance(channel, modality="image" if attachments else "text"),
    )


def _ago(when: float | None) -> str:
    """How long ago a monotonic stamp was, in words she can use; "" when there is no stamp."""
    if when is None:
        return ""
    minutes = int((time.monotonic() - when) // 60)
    return "just now" if minutes < 1 else f"{minutes} min ago"


def _frame_in_words(view: dict) -> str:
    """What the window holds and from where, said the way a person would say it."""
    part = view.get("part")
    side = SIDES.get(view.get("side") or "", "the front")
    if view.get("close"):
        return f"a close look at her {part} from {side}"
    shows = view.get("shows")
    if isinstance(shows, bool) or not isinstance(shows, (int, float)):
        return f"her {part} in the middle of the window, from {side}"
    if shows >= ALL_OF_HER:
        return f"all of her, head to heels, with air above and below, from {side}"
    return f"most of her, with her {part} in the middle, from {side}"


def _camera_line(view: dict, when: float | None) -> str:
    """The camera part of the ambient line."""
    if not view.get("part"):
        return "camera: nothing reported yet"
    said = [_frame_in_words(view)]
    if view.get("shy"):
        said.append("which she is shy about")
    ago = _ago(when)
    if ago:
        said.append(ago)
    return "camera: " + ", ".join(said)


def _ambient_line() -> str:
    """One line on what the face last reported, prepended to every turn."""
    present, source = _face["present"], _face["presence_from"]
    if present is None:
        who = (
            f"presence: not known yet ({source})"
            if source
            else "presence: not looked (no watch)"
        )
    else:
        since = _ago(_face["present_since"] if present else _face["away_since"])
        who = (
            f"presence: {'someone' if present else 'nobody'} at the desk by {source}"
            + (f", since {since}" if since else "")
        )
    view = _face["view"]
    seen = _camera_line(view, _face["view_at"])
    return (
        f"face — {who} · {seen} · avatar: {_face['model'] or 'unknown'} · "
        f"music: {'playing' if _face['music'] else 'off'}"
    )


def presence_size(photo) -> bool:
    """Whether the JPEG's byte size suggests somebody is at the desk."""
    return len(photo.data) > CAMERA_PRESENT_BYTES


def presence_idle(seconds: float) -> bool:
    """Whether input this recent means somebody is at the desk."""
    return seconds < PRESENCE_SECONDS


def _set_presence(present: bool, source: str, now: float) -> tuple[bool, float | None]:
    """Write down what a probe said; returns whether it changed, and when the user left."""
    was, away = _face["present"], _face["away_since"]
    if present == was:
        return False, away
    _face["present"], _face["present_since"] = present, now
    _face["presence_from"] = source
    if not present:
        _face["away_since"] = now
    return True, away


def _worth_saying_back(
    present: bool, changed: bool, away: float | None, now: float
) -> bool:
    """Whether somebody returning to the desk is worth a proactive turn."""
    return (
        present
        and changed
        and "camera" in TALK_FIRST
        and away is not None
        and now - away > BACK_SECONDS
        and _may_speak_first()
    )


def _framing(view: dict | None) -> tuple:
    """What a view says the window holds, without its counters."""
    if not isinstance(view, dict) or not view.get("part"):
        return ()
    return tuple(view.get(name) for name in ("part", "side", "close", "shy", "shows"))


def view_turn(view: dict) -> str | None:
    """What to tell her about a view the page reported, or None when it is nothing to react to."""
    if not view.get("shy"):
        return None
    how = "a close-up of" if view.get("close") else "look at"
    side = SIDES.get(view.get("side") or "", "the front")
    return f"The user turned your window's camera to {how} your {view.get('part')}, seen from {side}."


async def sense_watch():
    """Yield proactive turns discovered by `sense_poll`, newest first."""
    global _turns
    _turns = asyncio.Queue()
    polling = asyncio.create_task(sense_poll(_turns))
    try:
        while True:
            turn = await _turns.get()
            while not _turns.empty():
                turn = _turns.get_nowait()
            yield turn
    finally:
        polling.cancel()


# How long a voice report that has not changed is still repeated. Every report is the same few
# fields, so saying them once a second asked the server for nothing: it keeps what it was told.
# The repeat is for the server that restarted and forgot, which learns it again within this.
VOICE_REPEAT_SECONDS = 15.0


def voice_report(told: tuple | None, told_at: float, now: float) -> dict | None:
    """The voice event to send now, or None when the server already has it.

    *told* is the `(remote, name, mode, talk)` last sent and *told_at* when. A change goes at once;
    an unchanged report waits `VOICE_REPEAT_SECONDS` before it is sent again. `mode` is how zrb
    listens (`get_listen_mode`), so switching hands-free on moves the page's button within a second,
    and `talk` is the command a tap sends to start a push-to-talk recording.
    """
    current = (
        voice_is_here(),
        str(CFG.LLM_ASSISTANT_NAME or ""),
        get_listen_mode(),
        get_talk_command(),
    )
    if told == current and now - told_at < VOICE_REPEAT_SECONDS:
        return None
    return {
        "type": "voice",
        "remote": current[0],
        "name": current[1],
        "mode": current[2],
        "talk": current[3],
    }


async def sense_poll(turns: asyncio.Queue) -> None:
    """Poll view, model, music, remote-voice state, and optional presence into `_face`."""
    watcher = LastInput(PRESENCE_INTERVAL_SECONDS) if PRESENCE == "idle" else None
    try:
        await _sense_loop(turns, watcher)
    finally:
        if watcher is not None:
            watcher.close()


async def _sense_loop(turns: asyncio.Queue, watcher: LastInput | None) -> None:
    held = await asyncio.to_thread(client.ask, "view") or {}
    seen = held.get("n")
    if _framing(held):
        _face["view"] = dict(held)
    source = PRESENCE_SOURCES.get(PRESENCE) or ""
    backend = (
        get_camera_backend("auto", CameraConfig().resolve())
        if PRESENCE == "size"
        else None
    )
    next_model = next_presence = time.monotonic()
    told_voice: tuple | None = None
    told_voice_at = 0.0
    while True:
        await asyncio.sleep(1)
        now = time.monotonic()
        report = voice_report(told_voice, told_voice_at, now)
        if report is not None:
            await asyncio.to_thread(client.send, report)
            told_voice = (report["remote"], report["name"], report["mode"], report["talk"])
            told_voice_at = now
        view = await asyncio.to_thread(client.ask, "view")
        framing = _framing(view)
        if isinstance(view, dict) and framing and framing != _framing(_face["view"]):
            looked = isinstance(seen, int) and view.get("n") != seen
            seen = view.get("n")
            _face["view"] = dict(view)
            if looked:
                _face["view_at"] = now
            text = view_turn(view) if looked else None
            if (
                text
                and "view" in TALK_FIRST
                and not _companion["busy"]
                and not is_speaking()
                and now - _companion["last_view"] > VIEW_COOLDOWN_SECONDS
            ):
                _companion["last_view"] = now
                turns.put_nowait(_proactive(text, "view"))
        if now >= next_model:
            next_model = now + MODEL_SECONDS
            showing = await asyncio.to_thread(client.ask, "model")
            if isinstance(showing, dict):
                shown = showing.get("showing") or (
                    [showing["chosen"]] if showing.get("chosen") else []
                )
                _face["model"] = shown[0] if shown else None
            playing = await asyncio.to_thread(client.ask, "music")
            if isinstance(playing, dict) and "playing" in playing:
                _face["music"] = bool(playing["playing"])
        if backend is not None and now >= next_presence:
            next_presence = now + CAMERA_INTERVAL_SECONDS
            if not (_companion["busy"] or is_speaking()):
                photo = await capture_photo(backend, None)
                if photo is not None:
                    present = presence_size(photo)
                    changed, away = _set_presence(present, source, now)
                    if _worth_saying_back(present, changed, away, now):
                        turns.put_nowait(
                            _proactive(
                                "The camera shows the user is back at the desk.",
                                "camera",
                                (photo,),
                            )
                        )
        if watcher is not None and now >= next_presence:
            next_presence = now + PRESENCE_INTERVAL_SECONDS
            idle_seconds = await watcher.seconds()
            if idle_seconds is not None:
                present = presence_idle(idle_seconds)
                changed, away = _set_presence(present, source, now)
                if _worth_saying_back(present, changed, away, now):
                    turns.put_nowait(
                        _proactive("The user is back at the desk.", "camera")
                    )
        idle = now - _companion["last_user_turn"]
        if "idle" in TALK_FIRST and idle > IDLE_MINUTES * 60 and _may_speak_first():
            turns.put_nowait(
                _proactive(
                    f"The user has been quiet for {int(idle // 60)} minutes.",
                    "idle-timer",
                )
            )
