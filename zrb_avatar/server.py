"""The face server: serves face.html, models, and animations, and relays events over SSE.

Core protocol endpoints:
  POST /event         -> relay events (or update server-held state: music, autonomy, model, view, choice, ...)
  GET  /events        -> Server-Sent Events stream with state replay for newly connected pages
  GET  /models, /model, /anims, /actions, /view, /posed, /music, /autonomy
  GET/POST /snapshot, /frame, /frame/devices
  POST /audio, GET /audio/in, POST /say, GET /audio/out, POST /voice
  POST /text, GET /text/in
  GET  /, /manifest.webmanifest, /icon-<size>.png, /js/<name>.js, /<model>.vrm, /<model>.json, /anim/<pool>/<name>.vrma

Stdlib only; run with `python3 zrb_avatar/server.py` or `zrb-avatar serve`.
"""

from __future__ import annotations

import base64
import json
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Support running directly as a script (`python3 zrb_avatar/server.py`), which `zrb-avatar` uses.
if not __package__:
    _root = str(Path(__file__).resolve().parent.parent)
    if _root not in sys.path:
        sys.path.append(_root)

from zrb_avatar import assets, audio, auth, cameras, http_utils, music, typed
from zrb_avatar.assets import EVENT_POOLS, NAME, POOL, clip_info, short_name
from zrb_avatar.config import (
    ANIM_DIRS,
    ANIM_HOME,
    AUTONOMY_FILE,
    DEFAULT_PREFIX,
    DRAIN_TIMEOUT_SECONDS,
    FRAME_SECONDS,
    HERE,
    HOME,
    ICON_FILES,
    MANIFEST_FILE,
    MAX_EVENT_BYTES,
    MAX_FRAME_BYTES,
    MAX_SNAPSHOT_BYTES,
    MODEL_DIRS,
    MODEL_FILE,
    POSED_KEPT,
    PREFIX_VAR,
    REFLEX,
    SHIPPED_ANIMS,
    SNAPSHOT_INSIST_SECONDS,
    SNAPSHOT_SECONDS,
    TEMPLATE_FILE,
    TOKEN,
    TRANSCRIPT_MESSAGES,
    env_get,
    env_name,
)
from zrb_avatar.config import (
    env_flag as _on,
)
from zrb_avatar.http_utils import (
    RANGE,
    asked_range,
)
from zrb_avatar.http_utils import (
    peer_closed as _peer_closed,
)
from zrb_avatar.http_utils import (
    status_reason as _status_reason,
)
from zrb_avatar.music import (
    MACOS_MEDIA_SCRIPT as _MACOS_MEDIA,
)
from zrb_avatar.music import (
    WINDOWS_MEDIA_SCRIPT as _WINDOWS_MEDIA,
)
from zrb_avatar.music import (
    music_command,
)

__all__ = [
    "ANIM_DIRS",
    "ANIM_HOME",
    "AUTONOMY",
    "AUTONOMY_DEFAULTS",
    "AUTONOMY_FILE",
    "COVER_ALL",
    "COVER_POOLS",
    "DEFAULT_PREFIX",
    "DRAIN_TIMEOUT_SECONDS",
    "EVENT_POOLS",
    "FRAME_SECONDS",
    "HERE",
    "HOME",
    "ICON_FILES",
    "MANIFEST_FILE",
    "MAX_EVENT_BYTES",
    "MAX_FRAME_BYTES",
    "MAX_SNAPSHOT_BYTES",
    "MODEL_DIRS",
    "MODEL_FILE",
    "NAME",
    "POOL",
    "POSED_KEPT",
    "PREFIX_VAR",
    "RANGE",
    "REFLEX",
    "SHIPPED_ANIMS",
    "SNAPSHOT_INSIST_SECONDS",
    "SNAPSHOT_SECONDS",
    "TEMPLATE_FILE",
    "TOKEN",
    "TRANSCRIPT_MESSAGES",
    "Handler",
    "_MACOS_MEDIA",
    "_WINDOWS_MEDIA",
    "_on",
    "agreed",
    "anim_report",
    "anims",
    "answer_choice",
    "ask_choice",
    "asked_range",
    "audio",
    "auth",
    "autonomy_state",
    "broadcast",
    "camera_owner",
    "choose_autonomy",
    "choose_model",
    "choose_music",
    "chosen_model",
    "clip_info",
    "clips",
    "close_choice",
    "cover_for",
    "env_get",
    "env_name",
    "forget_page_cameras",
    "load_autonomy",
    "load_model",
    "macos_media",
    "main",
    "model_notes",
    "models",
    "music_command",
    "music_state",
    "page_cameras",
    "pending_choice",
    "playable",
    "posed_report",
    "remember_posed",
    "seed_anims",
    "serve",
    "set_music",
    "set_page_cameras",
    "short_name",
    "showing",
    "take_frame",
    "take_snapshot",
    "typed",
    "voice_state",
    "wait_for_answer",
    "watch_macos_music",
    "watch_music",
]

# ---------------------------------------------------------------------------
# Autonomy & cover-reflex configuration
# ---------------------------------------------------------------------------

AUTONOMY = (
    "dance",
    "blush",
    "emotion",
    "greeting",
    "cover",
)  # what she may do without being asked

# Each switch's starting value, and what a page assumes before the server says anything. Only
# `dance` starts off: the other four trigger on something the user did, while `dance` triggers on
# the media watcher, which cannot tell a song from a talk.
AUTONOMY_DEFAULTS = {
    "dance": False,
    "blush": True,
    "emotion": True,
    "greeting": True,
    "cover": True,
}

COVER_POOLS = {"chest": "cover/chest", "hips": "cover/bottom", "thighs": "cover/bottom"}
COVER_ALL = "cover/all"


def cover_for(view: dict) -> str:
    """Which cover folder answers this view: what it is on, or all of her when it is from below."""
    if view.get("side") == "below":
        return COVER_ALL
    return COVER_POOLS.get(view.get("part") or "", COVER_ALL)


# ---------------------------------------------------------------------------
# Shared server state & lock hierarchy
#
# Lock ordering invariants:
#   - _music_lock    -> _lock
#   - _autonomy_lock -> _lock
#   - _model_lock    -> _lock
#   - _lock          -> _choice_lock
#   - _view_lock     (independent; released before _answer_a_refused_look takes _lock)
# ---------------------------------------------------------------------------

_clients: set[queue.Queue] = set()
_lock = threading.Lock()
_music_lock = threading.Lock()
_autonomy_lock = threading.Lock()
_model_lock = threading.Lock()
_view_lock = threading.Lock()
_choice_lock = threading.Lock()

_music: dict = {"type": "music", "value": False}
_system: dict = {"playing": False}
_music_choice: bool | None = None

_model: dict = {"type": "model", "value": None}
_showing: dict[queue.Queue, str] = {}
_page_ids: dict[queue.Queue, str] = {}

_view: dict = {"n": 0}
_pose: dict = {}
_posed: dict[str, dict] = {}

_autonomy: dict = dict(AUTONOMY_DEFAULTS)
_autonomy_for: dict[str, tuple[bool, float]] = {}

_snapshots: dict[str, dict] = {}
_frames: dict[str, dict] = {}
_camera_registry = cameras.CameraRegistry()
_cameras = _camera_registry._cameras
_cameras_lock = _camera_registry._lock

_voice: dict = {"remote": False, "name": "", "said": None}
_speaker: dict = {"said": None}
_transcript: list[dict] = []
_choice: dict | None = None


# ---------------------------------------------------------------------------
# Asset facades (pass module-level paths so overrides/monkeypatches work)
# ---------------------------------------------------------------------------


def models() -> dict[str, Path]:
    """Every <name>.vrm in MODEL_DIRS; an earlier folder wins."""
    return assets.list_models(MODEL_DIRS)


def model_notes() -> dict[str, Path]:
    """`<name>.json` for every model, looked for beside the `.vrm` that name resolves to."""
    return assets.load_model_notes(MODEL_DIRS)


def seed_anims(restore: bool = False, source: Path | None = None) -> list[str]:
    """Copy the shipped clips into the home folder, and keep the copies level with the package."""
    return assets.seed_anims(
        restore=restore,
        source=source or SHIPPED_ANIMS,
        anim_home=ANIM_HOME,
        template_file=TEMPLATE_FILE,
        event_pools=EVENT_POOLS,
        here=HERE,
    )


def anim_report() -> list[str]:
    """What the home folder holds and which clips are the user's own: `zrb-avatar anim`."""
    return assets.anim_report(
        anim_home=ANIM_HOME,
        template_file=TEMPLATE_FILE,
        shipped_anims=SHIPPED_ANIMS,
    )


def anims() -> dict[str, dict[str, Path]]:
    """pool -> name -> file, for every <pool>/<name>.vrma in ANIM_DIRS."""
    return assets.list_anims(ANIM_DIRS, TEMPLATE_FILE)


def clips() -> list[dict]:
    """Every clip, as {"pool", "name", "description", "seconds"}, actions first."""
    return assets.list_clips(ANIM_DIRS, TEMPLATE_FILE)


def playable() -> dict[str, dict]:
    """Every name a clip can be asked for by -> the clip."""
    return assets.playable_clips(ANIM_DIRS, TEMPLATE_FILE)


# ---------------------------------------------------------------------------
# Music state & platform watcher facades
# ---------------------------------------------------------------------------


def set_music(playing: bool) -> None:
    """Remember the music state, and tell every open page if it changed."""
    with _music_lock:
        _system["playing"] = playing
        if _music_choice is not None or playing == _music["value"]:
            return
        _music["value"] = playing
        broadcast(json.dumps(_music))


def choose_music(value) -> None:
    """Take `zrb-avatar music on|off|auto`, raising ValueError for anything else."""
    global _music_choice
    if value != "auto" and not isinstance(value, bool):
        raise ValueError('music value must be true, false or "auto"')
    with _music_lock:
        _music_choice = None if value == "auto" else value
        _music["value"] = _system["playing"] if value == "auto" else value
        broadcast(json.dumps(_music))


def music_state() -> dict:
    """What GET /music answers: whether she dances, and the choice holding that answer."""
    with _music_lock:
        return {"playing": bool(_music["value"]), "choice": _music_choice}


def watch_music(command: list[str]) -> None:
    music.watch_music(command, set_music)


def macos_media(run=subprocess.run, timeout: float = 5) -> str | None:
    return music.macos_media(run=run, timeout=timeout, which=shutil.which)


def watch_macos_music() -> None:
    music.watch_macos_music(set_music, probe=macos_media)


# ---------------------------------------------------------------------------
# Autonomy persistence & timed overrides
# ---------------------------------------------------------------------------


def _agreed_now(what: str) -> bool:
    """Whether she is willing to do *what* at this moment. The caller holds `_lock`."""
    held = _autonomy_for.get(what)
    if held is not None:
        value, deadline = held
        if time.monotonic() < deadline:
            return value
        del _autonomy_for[what]
    return _autonomy.get(what, AUTONOMY_DEFAULTS.get(what, True))


def agreed(what: str) -> bool:
    """Whether she is willing to do `what` now: `dance`, `blush`, `emotion`, `greeting`, `cover`."""
    with _lock:
        return _agreed_now(what)


def autonomy_state() -> dict:
    """What she agreed to do on her own, respecting active timed overrides."""
    with _lock:
        return {name: _agreed_now(name) for name in AUTONOMY}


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
    with _autonomy_lock:
        with _lock:
            before = dict(_autonomy)
            before_for = dict(_autonomy_for)
            if seconds is None:
                _autonomy.update(value)
                for name in value:
                    _autonomy_for.pop(name, None)
            else:
                deadline = time.monotonic() + seconds
                for name, one in value.items():
                    _autonomy_for[name] = (one, deadline)
            whole = {name: _agreed_now(name) for name in AUTONOMY}
            saved = {
                name: one
                for name, one in _autonomy.items()
                if one != AUTONOMY_DEFAULTS[name]
            }
            if not _agreed_now("cover") and _pose.get("reflex"):
                _pose.clear()
                _send_all(json.dumps({"type": "cover", "pool": None}))
        try:
            if seconds is None:
                AUTONOMY_FILE.parent.mkdir(parents=True, exist_ok=True)
                half = AUTONOMY_FILE.with_name(AUTONOMY_FILE.name + ".new")
                half.write_text(json.dumps(saved), encoding="utf-8")
                half.replace(AUTONOMY_FILE)
        except OSError as e:
            with _lock:
                _autonomy.clear()
                _autonomy.update(before)
                _autonomy_for.clear()
                _autonomy_for.update(before_for)
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        broadcast(json.dumps({"type": "autonomy", "value": whole}))


def load_autonomy() -> None:
    """Read her switches at start. Missing, unreadable, or invalid: keep defaults."""
    try:
        saved = json.loads(AUTONOMY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(saved, dict):
        return
    with _lock:
        for name in AUTONOMY:
            if isinstance(saved.get(name), bool):
                _autonomy[name] = saved[name]


# ---------------------------------------------------------------------------
# Model choice persistence
# ---------------------------------------------------------------------------


def choose_model(value) -> None:
    """Take a model name she has, remember it on disk, and tell every open page."""
    if not isinstance(value, str) or value not in models():
        raise ValueError("no such model")
    with _model_lock:
        with _lock:
            before = _model["value"]
            _model["value"] = value
        try:
            MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
            half = MODEL_FILE.with_name(MODEL_FILE.name + ".new")
            half.write_text(value, encoding="utf-8")
            half.replace(MODEL_FILE)
        except OSError as e:
            with _lock:
                _model["value"] = before
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        broadcast(json.dumps(_model))


def load_model() -> None:
    """Read the model she last chose at start."""
    try:
        saved = MODEL_FILE.read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        return
    if saved in models():
        with _lock:
            _model["value"] = saved


def chosen_model() -> str | None:
    """The model a model event picked, while it is still in the folders."""
    return _model["value"] if _model["value"] in models() else None


def showing() -> dict:
    """What GET /model answers: the chosen model, and the models the open pages show."""
    with _lock:
        shown = sorted(set(_showing.values()))
    return {"chosen": chosen_model(), "showing": shown}


# ---------------------------------------------------------------------------
# Snapshots, page cameras & remote frames (delegated to cameras.py)
# ---------------------------------------------------------------------------


def _pages_for_frame(page: str) -> list[queue.Queue]:
    with _lock:
        open_pages = list(_clients)
        if not page:
            return open_pages
        holding = [client for client in open_pages if _page_ids.get(client, "") == page]
    return holding or open_pages


def take_snapshot(timeout: float = SNAPSHOT_SECONDS) -> tuple[bytes, dict] | None:
    return cameras.request_snapshot(
        _snapshots,
        _lock,
        _clients,
        _showing,
        chosen_model,
        timeout=timeout,
        insist_seconds=SNAPSHOT_INSIST_SECONDS,
    )


def take_frame(
    device: str | None, timeout: float = FRAME_SECONDS
) -> tuple[bytes, str]:
    return cameras.request_frame(
        _frames,
        _camera_registry,
        _pages_for_frame,
        device,
        timeout=timeout,
    )


def camera_owner(device: str) -> tuple[str, str] | str | None:
    return _camera_registry.owner(device)


def page_cameras() -> list[str]:
    return _camera_registry.list_devices()


def set_page_cameras(page: str, names: object) -> None:
    _camera_registry.set_for_page(page, names)


def forget_page_cameras(page: str) -> None:
    _camera_registry.forget_page(page)


# ---------------------------------------------------------------------------
# SSE broadcast, pose receipts, voice/speaker notices, view/reflex, choices
# ---------------------------------------------------------------------------


def _send_all(message: str) -> None:
    """Put one line in every open page's queue. The caller holds `_lock`."""
    for client in _clients:
        client.put(message)


def broadcast(message: str) -> None:
    with _lock:
        _send_all(message)


def remember_posed(event: dict) -> bool:
    """Keep a page's account of the pose it took, under the nonce the caller sent with it."""
    nonce = event.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        return False
    took = event.get("took")
    model = event.get("model")
    report = dict(took) if isinstance(took, dict) else {}
    if isinstance(model, str) and model:
        report["model"] = model
    with _lock:
        if nonce in _posed:
            return True
        _posed[nonce] = report
        while len(_posed) > POSED_KEPT:
            _posed.pop(next(iter(_posed)), None)
    return True


def posed_report(nonce: str) -> dict | None:
    """What a page made of the pose sent with *nonce*; None while no page has answered it."""
    if not nonce:
        return None
    with _lock:
        return _posed.get(nonce)


def voice_state() -> dict:
    """What zrb can do with a page: speak through it, hear it, and what to call itself."""
    return {
        "type": "voice",
        "remote": bool(_voice["remote"]),
        "listening": audio.is_microphone_being_read(),
        "name": str(_voice["name"]),
    }


def _tell_pages_voice() -> None:
    """Tell every page what zrb can do with it, when that has changed."""
    with _lock:
        said = voice_state()
        if said == _voice["said"]:
            return
        _voice["said"] = said
        _send_all(json.dumps(said))


def _tell_pages_speaker() -> None:
    """Tell every page whose her voice is, when that has changed."""
    with _lock:
        owner = audio.outbound_owner()
        if owner == _speaker["said"]:
            return
        _speaker["said"] = owner
        _send_all(json.dumps({"type": "speaker", "page": owner or ""}))


def _accepts_view(event: dict) -> bool:
    """Whether this view is newer than the one applied last. Caller holds `_view_lock`."""
    run, seq = event.get("run"), event.get("seq")
    if not isinstance(run, str) or not isinstance(seq, int):
        return True
    seen_run, seen_seq = _view.get("run"), _view.get("seq")
    if run != seen_run or not isinstance(seen_seq, int):
        return True
    return seq > seen_seq


def _take_view(event: dict) -> None:
    """Write a view down as what the window holds, counting it unless it is a replay."""
    if event.get("replay"):
        _view.update(
            {name: value for name, value in event.items() if name != "replay"},
            n=_view["n"],
        )
    else:
        _view.update(event, n=_view["n"] + 1)


def _answer_a_refused_look(shy: bool) -> None:
    """Cover her, or let her go, as the look on her turns into one she has said no to."""
    if not REFLEX or not agreed("cover"):
        with _lock:
            if _pose.get("reflex"):
                _pose.clear()
                _send_all(json.dumps({"type": "cover", "pool": None}))
        return
    pool = cover_for(_view)
    with _lock:
        held = _pose.get("pool") if _pose.get("reflex") else None
        if (pool if shy else None) == held:
            return
        _pose.clear()
        if shy:
            _pose.update({"type": "cover", "pool": pool, "reflex": True})
            _send_all(json.dumps(_pose))
        else:
            _send_all(json.dumps({"type": "cover", "pool": None}))


def pending_choice() -> dict:
    """The question a page is showing, as the event it paints; {} when nothing is being asked."""
    with _choice_lock:
        return dict(_choice["event"]) if _choice else {}


def _tell_pages_choice_over(key) -> None:
    """Tell every page the question *key* is over. Caller holds `_lock`."""
    _send_all(json.dumps({"type": "choice", "id": key, "closed": True}))


def ask_choice(event: dict) -> dict:
    """Show *event* on the open pages as the question they answer, and return the wait record."""
    global _choice
    asked = {
        "id": event.get("id"),
        "event": dict(event),
        "answer": None,
        "done": threading.Event(),
    }
    with _lock:
        with _choice_lock:
            if _choice:
                _choice["done"].set()
            _choice = asked
        _send_all(json.dumps(asked["event"]))
    return asked


def wait_for_answer(asked: dict, timeout: float | None = None) -> str | None:
    """The label a page chose for *asked*, or None when the question ended without an answer."""
    return asked["answer"] if asked["done"].wait(timeout) else None


def answer_choice(key, chosen) -> bool:
    """Take a page's answer when *key* is the pending question; False for any other."""
    global _choice
    if not isinstance(chosen, str) or not chosen.strip():
        return False
    with _lock:
        with _choice_lock:
            if not _choice or _choice["event"].get("id") != key:
                return False
            asked, _choice = _choice, None
        asked["answer"] = chosen
        asked["done"].set()
        _tell_pages_choice_over(key)
    return True


def close_choice(asked: dict | None = None) -> bool:
    """Withdraw a pending question and release its waiter."""
    global _choice
    with _lock:
        with _choice_lock:
            if _choice is None or (asked is not None and _choice is not asked):
                return False
            ended, _choice = _choice, None
        ended["done"].set()
        _tell_pages_choice_over(ended["id"])
    return True


def _replay(client: queue.Queue, chosen: str | None) -> None:
    """Enqueue missed state for a newly connected SSE client. Caller holds `_lock`."""
    if _transcript:
        client.put(json.dumps({"type": "history", "messages": list(_transcript)}))
    choice = pending_choice()
    if choice:
        client.put(json.dumps(choice))
    for message in (
        _music if _music["value"] else None,
        _model if chosen else None,
        _pose or None,
    ):
        if message:
            client.put(json.dumps(message))
    voice = voice_state()
    if voice["remote"] or voice["listening"] or voice["name"]:
        client.put(json.dumps(voice))
    if _autonomy != AUTONOMY_DEFAULTS:
        client.put(json.dumps({"type": "autonomy", "value": dict(_autonomy)}))
    speaker = audio.outbound_owner()
    if speaker:
        client.put(json.dumps({"type": "speaker", "page": speaker}))


# ---------------------------------------------------------------------------
# HTTP request handler
# ---------------------------------------------------------------------------


def _resolve_static_file(path: str) -> tuple[Path | None, str]:
    """Resolve an allowed static route (JS, VRM, notes JSON, or VRMA) without path traversal."""
    parts = path[1:].split("/")
    if (
        len(parts) == 2
        and parts[0] == "js"
        and parts[1].endswith(".js")
        and NAME.fullmatch(parts[1][:-3])
    ):
        file = HERE / "js" / parts[1]
        return (file if file.is_file() else None), "text/javascript; charset=utf-8"
    if len(parts) == 1 and path.endswith(".vrm"):
        return models().get(parts[0][: -len(".vrm")]), "application/octet-stream"
    if len(parts) == 1 and path.endswith(".json"):
        return model_notes().get(parts[0][: -len(".json")]), "application/octet-stream"
    if len(parts) >= 3 and parts[0] == "anim" and path.endswith(".vrma"):
        return (
            anims().get("/".join(parts[1:-1]), {}).get(parts[-1][: -len(".vrma")]),
            "application/octet-stream",
        )
    return None, "application/octet-stream"


class Handler(BaseHTTPRequestHandler):
    def _allowed(self) -> bool:
        return auth.presented(
            self.headers, urllib.parse.urlparse(self.path).query, TOKEN
        )

    def _hand_over_the_cookie(self) -> None:
        target = auth.url_without_token(self.path)
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Set-Cookie", auth.cookie_header(TOKEN))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _no_content(self) -> None:
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if not self._allowed():
            return self.send_error(401, "this server wants its token")
        if auth.wants_a_cookie(self.path, TOKEN):
            return self._hand_over_the_cookie()
        path = urllib.parse.unquote(self.path.split("?")[0])
        if path == "/events":
            return self._stream()
        if path == "/models":
            return self._json(sorted(models()))
        if path == "/model":
            return self._json(showing())
        if path == "/anims":
            return self._json({pool: sorted(names) for pool, names in anims().items()})
        if path == "/actions":
            return self._json(clips())
        if path == "/view":
            return self._json(_view)
        if path == "/posed":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            report = posed_report(query.get("nonce", [""])[0])
            if report is None:
                return self.send_error(404, "no page has answered that pose yet")
            return self._json(report)
        if path == "/music":
            return self._json(music_state())
        if path == "/autonomy":
            return self._json(autonomy_state())
        if path == "/audio/in":
            return self._relay_audio_to_zrb()
        if path == "/audio/out":
            return self._relay_speech_to_page()
        if path == "/text/in":
            return self._relay_typed_to_zrb()
        if path == "/snapshot":
            return self._serve_snapshot()
        if path == "/frame":
            return self._page_frame()
        if path == "/frame/devices":
            return self._json({"devices": page_cameras()})
        if path == "/":
            return self._send(
                (HERE / "face.html").read_bytes(), "text/html; charset=utf-8"
            )
        if path == "/manifest.webmanifest":
            return self._send(MANIFEST_FILE.read_bytes(), "application/manifest+json")
        if path in ICON_FILES:
            return self._send(ICON_FILES[path].read_bytes(), "image/png")

        file, content_type = _resolve_static_file(path)
        if file is None:
            return self.send_error(404)
        fresh = http_utils.file_validators(file)
        if http_utils.is_still_fresh(self.headers, file, fresh["ETag"]):
            return self._not_modified(fresh)
        if path.endswith(".vrm"):
            return self._send_model(file.read_bytes(), fresh)
        self._send(file.read_bytes(), content_type, fresh)

    def _serve_snapshot(self) -> None:
        shot = take_snapshot()
        if shot is None:
            return self.send_error(503, "no window open, or it did not answer")
        image, about = shot
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(image)))
        self.send_header("X-Face", json.dumps(about, ensure_ascii=True))
        self.end_headers()
        self.wfile.write(image)

    def _length(self, limit: int) -> int | None:
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size < 0:
            self.send_error(400, "bad Content-Length")
            return None
        if size > limit:
            self.send_error(413)
            return None
        return size

    def _drain_body(self, limit: int) -> None:
        saved = self.connection.gettimeout()
        self.connection.settimeout(DRAIN_TIMEOUT_SECONDS)
        try:
            if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
                http_utils.drain_chunks(self.rfile, limit)
                return
            http_utils.drain_measured(
                self.rfile, self.headers.get("Content-Length"), limit
            )
        except TimeoutError:
            self.close_connection = True
        finally:
            try:
                self.connection.settimeout(saved)
            except OSError:
                pass

    def _json(self, value) -> None:
        self._send(json.dumps(value).encode(), "application/json")

    def _send(self, body: bytes, content_type: str, extra: dict[str, str] | None = None):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _not_modified(self, extra: dict[str, str]) -> None:
        self.send_response(304)
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()

    def _send_model(self, body: bytes, extra: dict[str, str] | None = None):
        asked = asked_range(self.headers.get("Range"), len(body))
        if asked is None:
            return self._send(
                body,
                "application/octet-stream",
                {"Accept-Ranges": "bytes", **(extra or {})},
            )
        start, end = asked
        part = body[start : end + 1]
        self.send_response(206)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(part)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(part)

    def _body(self):
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
            yield from http_utils.read_chunks(self.rfile)
            return
        size = self._length(audio.MAX_BODY_BYTES)
        if size is None:
            return
        while size > 0:
            block = self.rfile.read(min(size, 65536))
            if not block:
                return
            size -= len(block)
            yield block

    def _write_frames(self, channel, rate: int, follows_rate: bool = False):
        silence = audio.silence(rate)
        try:
            while not channel.ended:
                frame = channel.take(audio.PING_SECONDS)
                if frame is None:
                    if channel.ended or (
                        follows_rate and audio.outbound_rate() not in (None, rate)
                    ):
                        return
                    frame = silence
                self.wfile.write(frame)
                self.wfile.flush()
        except OSError:
            pass

    def do_POST(self):
        if not self._allowed():
            return self.send_error(401, "this server wants its token")
        if self.path == "/audio":
            return self._take_audio()
        if self.path == "/say":
            return self._take_speech()
        if self.path == "/voice":
            return self._claim_voice()
        if self.path == "/text":
            return self._take_text()
        if self.path.startswith("/snapshot?"):
            return self._snapshot()
        if self.path == "/frame/devices" or self.path.startswith("/frame/devices?"):
            return self._take_camera_names()
        if self.path.startswith("/frame?"):
            return self._frame()
        if self.path != "/event":
            return self.send_error(404)
        self._handle_event()

    def _handle_event(self):
        size = self._length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            event = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        if isinstance(event, dict):
            kind = event.get("type")
            if kind == "view":
                return self._handle_view_event(event)
            if kind == "music":
                return self._handle_checked_event(choose_music, event.get("value"))
            if kind == "autonomy":
                return self._handle_checked_event(
                    choose_autonomy, event.get("value"), event.get("seconds")
                )
            if kind == "model":
                return self._handle_checked_event(choose_model, event.get("value"))
            if kind == "voice":
                _voice["remote"] = bool(event.get("remote"))
                name = event.get("name")
                _voice["name"] = name.strip() if isinstance(name, str) else ""
                _tell_pages_voice()
                return self._no_content()
            if kind == "choice":
                if not isinstance(event.get("id"), str) or not event["id"]:
                    return self.send_error(400, "a question is answered by its id")
                ask_choice(event)
                return self._no_content()
            if kind == "answer":
                answer_choice(event.get("id"), event.get("choice"))
                return self._no_content()
            if kind == "posed":
                if not remember_posed(event):
                    return self.send_error(400, "a posed report is found by its nonce")
                return self._no_content()
            if kind == "message":
                return self._handle_message_event(event)
        message = json.dumps(event)
        with _lock:
            if isinstance(event, dict) and event.get("type") == "pose":
                _pose.clear()
                if event.get("hold") or event.get("seconds") == 0:
                    _pose.update(event)
            _send_all(message)
        self._no_content()

    def _handle_view_event(self, event: dict):
        with _view_lock:
            newer = _accepts_view(event)
            if newer:
                _take_view(event)
        if newer and not event.get("replay"):
            _answer_a_refused_look(bool(event.get("shy")))
        return self._no_content()

    def _handle_checked_event(self, fn, *args):
        try:
            fn(*args)
        except ValueError as e:
            return self.send_error(400, str(e))
        return self._no_content()

    def _handle_message_event(self, event: dict):
        role, text = event.get("role"), event.get("text")
        if role not in ("user", "assistant") or not isinstance(text, str):
            return self.send_error(400, "a message is a role and its text")
        if not text.strip():
            return self._no_content()
        turn = {"type": "message", "role": role, "text": text}
        with _lock:
            revised = (
                role == "assistant"
                and bool(_transcript)
                and _transcript[-1]["role"] == "assistant"
            )
            if revised:
                _transcript[-1] = turn
                told: dict = {"type": "history", "messages": list(_transcript)}
            else:
                _transcript.append(turn)
                del _transcript[:-TRANSCRIPT_MESSAGES]
                told = turn
            _send_all(json.dumps(told))
        return self._no_content()

    def _snapshot(self):
        key = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "id", [""]
        )[0]
        waiting = _snapshots.get(key)
        if waiting is None:
            return self.send_error(404)
        size = self._length(MAX_SNAPSHOT_BYTES)
        if size is None:
            return
        try:
            answer = json.loads(self.rfile.read(size))
            header, data = answer["image"].split(",", 1)
            if header != "data:image/png;base64":
                raise ValueError(header)
            image = base64.b64decode(data, validate=True)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send_error(400)
        if not waiting["done"].is_set():
            about = answer.get("about")
            waiting["image"], waiting["about"] = image, {
                **(about if isinstance(about, dict) else {}),
                "chosen": chosen_model(),
            }
            waiting["done"].set()
        self._no_content()

    def _page_frame(self):
        device = (
            urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
                "device", [""]
            )[0]
            or ""
        ).strip()
        image, refusal = take_frame(device or None, FRAME_SECONDS)
        if image:
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(image)))
            self.end_headers()
            self.wfile.write(image)
            return
        if refusal:
            return self.send_error(503, _status_reason(refusal))
        return self.send_error(
            504, _status_reason(f"no page took a photo from {device or 'its camera'}")
        )

    def _frame(self):
        key = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "id", [""]
        )[0]
        waiting = _frames.get(key)
        if waiting is None:
            return self.send_error(404)
        size = self._length(MAX_FRAME_BYTES)
        if size is None:
            return
        try:
            answer = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        if not isinstance(answer, dict):
            return self.send_error(400)
        image = b""
        if "image" in answer:
            try:
                header, data = answer["image"].split(",", 1)
                if header != "data:image/jpeg;base64":
                    raise ValueError(header)
                image = base64.b64decode(data, validate=True)
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.send_error(400)
        refusal = "" if image else str(answer.get("refusal") or "").strip()
        if image:
            if not waiting["done"].is_set():
                waiting["image"] = image
                waiting["done"].set()
        else:
            waiting["refusals"].append(
                refusal or "the page sent no photo and no reason"
            )
        self._no_content()

    def _take_camera_names(self):
        size = self._length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            payload = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        names = payload.get("devices") if isinstance(payload, dict) else None
        if not isinstance(names, list):
            return self.send_error(400, 'a camera report is {"devices": [name, ...]}')
        page = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "page", [""]
        )[0]
        set_page_cameras(page, names)
        self._no_content()

    def _take_audio(self):
        rate = (self.headers.get("X-Sample-Rate") or "").strip()
        channels = (self.headers.get("X-Channels") or "").strip()
        wanted, mono = str(audio.INBOUND_RATE), str(audio.CHANNELS)
        if (rate or wanted) != wanted or (channels or mono) != mono:
            self._drain_body(audio.MAX_BODY_BYTES)
            return self.send_error(
                415,
                f"audio in is {wanted} Hz mono; got {rate or '?'} Hz, "
                f"{channels or '?'} channel(s)",
            )
        for block in self._body():
            audio.put_inbound(block)
        self._no_content()

    def _take_speech(self):
        try:
            rate = int((self.headers.get("X-Sample-Rate") or "").strip())
        except ValueError:
            rate = 0
        if not audio.is_supported_rate(rate):
            self._drain_body(audio.MAX_BODY_BYTES)
            return self.send_error(
                415, "X-Sample-Rate names no rate speech can have"
            )
        for block in self._body():
            audio.put_outbound(block, rate)
        self._no_content()

    def _take_text(self):
        size = self._length(typed.MAX_BODY_BYTES)
        if size is None:
            return
        body = http_utils.read_exactly(self.rfile, size)
        if body is None:
            return self.send_error(400, "the typed line stopped short")
        try:
            line = body.decode("utf-8")
        except UnicodeDecodeError:
            return self.send_error(400, "a typed line is UTF-8")
        if not typed.reader_attached():
            return self.send_error(503, "nothing is reading this page's text box")
        try:
            accepted = typed.put_line(line)
        except typed.ChannelFull:
            return self.send_error(503, "the chat is not taking typed lines")
        if not accepted:
            return self.send_error(400, "nothing was typed")
        self._no_content()

    def _relay_audio_to_zrb(self):
        channel = audio.start_reading("in")
        _tell_pages_voice()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Sample-Rate", str(audio.INBOUND_RATE))
            self.send_header("X-Sample-Width", str(audio.SAMPLE_WIDTH))
            self.send_header("X-Channels", str(audio.CHANNELS))
            self.end_headers()
            self._write_frames(channel, audio.INBOUND_RATE)
        finally:
            audio.end_reading("in")
            _tell_pages_voice()

    def _claim_voice(self):
        size = self._length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            claim = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400, _status_reason("a claim is JSON"))
        page = claim.get("page") if isinstance(claim, dict) else None
        if not isinstance(page, str) or not page:
            return self.send_error(400, _status_reason("a claim names the page that pressed"))
        if claim.get("on", True) is not False:
            audio.claim_outbound(page)
        else:
            audio.release_outbound(page)
        _tell_pages_speaker()
        self._no_content()

    def _relay_speech_to_page(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        page = query.get("page", [""])[0]
        stream = audio.start_reading_outbound(page)
        if stream is None:
            return self.send_error(409, _status_reason("voice elsewhere"))
        channel, rate = stream
        self.send_response(200)
        self.send_header("Content-Type", "audio/L16")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Sample-Rate", str(rate))
        self.send_header("X-Sample-Width", str(audio.SAMPLE_WIDTH))
        self.send_header("X-Channels", str(audio.CHANNELS))
        self.end_headers()
        self._write_frames(channel, rate, follows_rate=True)

    def _relay_typed_to_zrb(self):
        channel = typed.start_reading()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        line = ""
        try:
            while not channel.ended:
                line = channel.take(typed.KEEPALIVE_SECONDS)
                if channel.ended or _peer_closed(self.connection):
                    typed.unsend(line)
                    return
                self.wfile.write(line.encode() + b"\n")
                self.wfile.flush()
        except OSError:
            typed.unsend(line)
        finally:
            typed.stop_reading(channel)

    def _stream(self):
        client: queue.Queue = queue.Queue()
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        shows = query.get("model", [""])[0]
        page = query.get("page", [""])[0]
        chosen = None if shows else chosen_model()
        with _lock:
            _clients.add(client)
            if page:
                _page_ids[client] = page
            if shows:
                _showing[client] = shows
            _replay(client, chosen)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            while True:
                try:
                    line = f"data: {client.get(timeout=15)}\n\n"
                except queue.Empty:
                    line = ": ping\n\n"
                self.wfile.write(line.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with _lock:
                _clients.discard(client)
                _showing.pop(client, None)
                page = _page_ids.pop(client, None)
                gone = page is not None and page not in _page_ids.values()
            if page is not None and gone:
                forget_page_cameras(page)
                if audio.release_outbound(page):
                    _tell_pages_speaker()

    def log_message(self, format, *args):
        pass


def serve(host: str, port: int) -> ThreadingHTTPServer:
    load_autonomy()
    load_model()
    try:
        notes = seed_anims()
    except OSError as e:
        print(f"animations: left where they were ({e})")
    else:
        for note in notes:
            print(f"animations: {note}")
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    host = env_get("HOST", "127.0.0.1")
    auth.refuse_insecure_bind(host, TOKEN, env_name("TOKEN"))
    port = int(env_get("PORT", "7777"))
    print(f"face on http://localhost:{port}")
    if env_get("MUSIC", "auto") == "auto":
        if command := music_command():
            threading.Thread(target=watch_music, args=(command,), daemon=True).start()
        elif sys.platform == "darwin":
            threading.Thread(target=watch_macos_music, daemon=True).start()
    serve(host, port).serve_forever()


if __name__ == "__main__":
    main()
