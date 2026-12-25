"""The face server: serves face.html, models, and animations, and relays events over SSE.

Core protocol endpoints:
  POST /event         -> relay events (or update server-held state: music, autonomy, model, view, choice, ...)
  GET  /events        -> Server-Sent Events stream with state replay for newly connected pages
  GET  /models, /model, /anims, /actions, /view, /posed, /choice, /music, /autonomy
  GET/POST /snapshot, /frame, /frame/devices
  POST /audio, GET /audio/in, POST /say, GET /audio/out, POST /voice
  POST /text, GET /text/in
  GET  /, /manifest.webmanifest, /icon-<size>.png, /js/<name>.js, /<model>.vrm, /<model>.json, /anim/<pool>/<name>.vrma

Stdlib only; run with `python3 zrb_avatar/server.py` or `zrb-avatar serve`.
"""

from __future__ import annotations

import sys
import threading
import types
from http.server import ThreadingHTTPServer
from pathlib import Path

# Support running directly as a script (`python3 zrb_avatar/server.py`), which `zrb-avatar` uses.
if not __package__:
    _root = str(Path(__file__).resolve().parent.parent)
    if _root not in sys.path:
        sys.path.append(_root)

from zrb_avatar import audio, auth, typed
from zrb_avatar.assets import EVENT_POOLS, NAME, POOL, clip_info, short_name
from zrb_avatar.config import (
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
    POSED_KEPT,
    PREFIX_VAR,
    SHIPPED_ANIMS,
    SNAPSHOT_INSIST_SECONDS,
    SNAPSHOT_SECONDS,
    env_get,
    env_name,
)
from zrb_avatar.config import (
    env_flag as _on,
)
from zrb_avatar.face import bus, catalog, state
from zrb_avatar.face.capture import (
    camera_owner,
    forget_page_cameras,
    page_cameras,
    set_page_cameras,
    take_frame,
    take_snapshot,
)
from zrb_avatar.face.events import (
    answer_choice,
    ask_choice,
    choice_answer,
    close_choice,
    pending_choice,
    posed_report,
    remember_posed,
    voice_state,
    wait_for_answer,
    withdraw_choice,
)
from zrb_avatar.face.http import Handler
from zrb_avatar.face.policy import (
    AUTONOMY,
    AUTONOMY_DEFAULTS,
    COVER_ALL,
    COVER_POOLS,
    cover_for,
)
from zrb_avatar.face.settings import (
    agreed,
    autonomy_state,
    choose_autonomy,
    choose_model,
    choose_music,
    choose_render,
    chosen_model,
    load_autonomy,
    load_model,
    load_render,
    macos_media,
    music_state,
    render_state,
    set_music,
    showing,
    watch_macos_music,
    watch_music,
)
from zrb_avatar.http_utils import RANGE, asked_range
from zrb_avatar.music import (
    MACOS_MEDIA_SCRIPT as _MACOS_MEDIA,
)
from zrb_avatar.music import (
    WINDOWS_MEDIA_SCRIPT as _WINDOWS_MEDIA,
)
from zrb_avatar.music import (
    music_command,
)

broadcast = bus.broadcast
anim_report = catalog.anim_report
anims = catalog.anims
clips = catalog.clips
model_notes = catalog.model_notes
models = catalog.models
playable = catalog.playable
seed_anims = catalog.seed_anims

# Settings callers have always overridden through `server.<name>`. They live in
# `face.state` now, and `_ServerModule` below keeps both views one value.
_STATE_NAMES = (
    "ANIM_DIRS",
    "ANIM_HOME",
    "AUTONOMY_FILE",
    "MODEL_DIRS",
    "MODEL_FILE",
    "REFLEX",
    "RENDER_FILE",
    "TEMPLATE_FILE",
    "TOKEN",
    "TRANSCRIPT_CALLS_PER_TURN",
    "TRANSCRIPT_TURNS",
)
_STATE_SET = frozenset(_STATE_NAMES)

__all__ = [  # pyright: ignore[reportUnsupportedDunderAll]
    *_STATE_NAMES,
    "AUTONOMY",
    "AUTONOMY_DEFAULTS",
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
    "NAME",
    "POOL",
    "POSED_KEPT",
    "PREFIX_VAR",
    "RANGE",
    "SHIPPED_ANIMS",
    "SNAPSHOT_INSIST_SECONDS",
    "SNAPSHOT_SECONDS",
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
    "choose_render",
    "choice_answer",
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
    "load_render",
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
    "render_state",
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
    "withdraw_choice",
]


def serve(host: str, port: int) -> ThreadingHTTPServer:
    load_autonomy()
    load_model()
    load_render()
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
    auth.refuse_insecure_bind(host, state.TOKEN, env_name("TOKEN"))
    port = int(env_get("PORT", "7777"))
    print(f"face on http://localhost:{port}")
    if env_get("MUSIC", "auto") == "auto":
        if command := music_command():
            threading.Thread(target=watch_music, args=(command,), daemon=True).start()
        elif sys.platform == "darwin":
            threading.Thread(target=watch_macos_music, daemon=True).start()
    serve(host, port).serve_forever()


class _ServerModule(types.ModuleType):
    """Forward the overridable settings to `face.state`.

    Callers set `server.TOKEN`, `server.MODEL_DIRS`, and friends; the modules in
    `face/` read them from `state`. Forwarding both directions keeps one value.
    """

    def __getattr__(self, name: str):
        if name in _STATE_SET:
            return getattr(state, name)
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value) -> None:
        if name in _STATE_SET:
            setattr(state, name, value)
        else:
            super().__setattr__(name, value)

    def __dir__(self):
        return sorted(set(super().__dir__()) | _STATE_SET)


sys.modules[__name__].__class__ = _ServerModule


if __name__ == "__main__":
    main()
