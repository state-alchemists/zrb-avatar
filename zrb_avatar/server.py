"""The face server: serves face.html, the models and the animations, and relays events to it.

POST /event {"type": "state", "value": "thinking"} -> every open page.
GET /events is the Server-Sent Events stream the page listens to.
GET /manifest.webmanifest and the two /icon-<size>.png are what a phone installs the page from:
her name, its start URL, a standalone display, and the 192 and 512 icons Chrome asks for.
GET /actions lists every clip she can play, with its pool, what it looks like and how long it takes.
GET /model says which model (avatar) is showing: {"chosen": the one she last chose, remembered in
<home>/model so a restart does not put the folder's first name back, or null; "showing": the models
the open pages show}. A page loads the chosen one, and switches to it when the event arrives.
GET /<name>.json is that model's notes, if it has any: {"covers": ["chest", "hips", "thighs"]}
says what her outfit covers, so a close look there is not a shy one.
GET /snapshot is a PNG of the window as the user sees it now (an open page sends it back to
POST /snapshot?id=...); its X-Face header says what she is doing, as JSON.
GET /view is what the user last turned the camera to (a page's {"type": "view", "part": "chest",
"side": "front", "close": true, "shy": true, ...} event, kept, not relayed), with "n" counting them.
GET /music says whether she dances and whether a choice is holding that answer: {"playing": bool,
"choice": true, false or null}. A {"type": "music", "value": true|false} event is such a choice,
and "auto" hands the question back to what the system plays.
GET /autonomy is what she agreed to do on her own, one switch per thing she does without being
asked: {"dance": bool, "blush": bool, "emotion": bool, "greeting": bool}. A {"type": "autonomy",
"value": {"dance": false}} event sets any of them and is written to <home>/autonomy.json, so a
restart does not quietly undo it; a switch she has never touched sits at its default — `dance` off,
the rest on (see AUTONOMY_DEFAULTS).
A {"type": "blink", "eyes": "both"|"left"|"right", "seconds": 0.2} event is a blink she chose; it is
relayed like a pose and not remembered, because a blink that arrived while a page was reloading has
already happened.
Audio for the page that is the microphone, and for the one that is a speaker: POST /audio takes its
microphone (16 kHz mono 16-bit, measured or chunked), and GET /audio/in is that same audio handed
to zrb's dictation; POST /say takes what zrb's speech player made, and GET /audio/out?page=<id> hands
it to that page. Both GETs are one long response of raw frames, never JSON: the headers name the
format, and a sentence made at a new sample rate ends the out stream so the page connects again and
reads that rate rather than playing it at the wrong pitch. Her voice is one page's at a time: a page
that asks for it takes it from the page that had it, and a {"type": "speaker", "page": <id>} event
tells every page whose it is -- the one that lost it must be told, or it would ask again and take it
straight back. Nothing here knows what speech is; audio.py holds the queues and the caps on them.
Typed lines take the same shape without the format: POST /text takes one line from the page's text
box, and GET /text/in hands the lines to zrb in the order they were typed, newline-framed UTF-8 with
a blank line every fifteen seconds so a proxy does not end a quiet route. One line is one message,
and typed.py holds the queue and the caps on it.

Stdlib only; run with `python3 server.py` or `zrb-avatar serve`, then open http://localhost:7777.

With ZRB_AVATAR_TOKEN set, every request has to carry that token: `Authorization: Bearer <token>`,
the cookie a first visit with `?token=` sets, or `?token=` itself. Unset -- the default -- nothing
is asked for, because the server only answers this machine. A bind that is not loopback is refused
without a token; auth.py holds the policy and the reasoning behind it.

Models and animations are looked up in folders, the first match winning:
  models:      $<PREFIX>_AVATAR_MODELS..., <home>/models
  animations:  $<PREFIX>_AVATAR_ANIMS...,  <home>/anim, the ones shipped in this package
The shipped clips are copied into <home>/anim on the first run, with a manifest beside them
(.template.json) recording what was copied: so the folder that plays is the one you can edit.
A copy follows the package while it is untouched, an edit is kept, and a deletion is recorded
and honoured by the pool listing -- see seed_anims, and `zrb-avatar anim reset` to undo.
<home> is $<PREFIX>_AVATAR_HOME, ~/.zrb/avatar by default. <PREFIX> is ZRB unless zrb is
white-labeled: it is read from the bare `_ZRB_ENV_PREFIX`, the same variable zrb takes its
own settings prefix from, so a distribution running under another label needs no code change
here. The variables take os.pathsep-separated lists. An animation is <folder>/<pool>/<name>.vrma:
the pool (idle, thinking, dance, actions, ...)
says when it plays. Pools nest (actions/greetings/hi.vrma is in the pool actions/greetings), and a
nested pool's clips play with its top pool's.

With ZRB_AVATAR_MUSIC=auto (the default) the server watches the system's media player status
(Windows' media controls, also from WSL; playerctl on Linux; on macOS `media-control` if you
`brew install media-control`, else Spotify or Music by AppleScript, which asks for permission
to control them the first time) and sends {"type": "music"} when something starts or stops
playing, so she dances. `media-control` is the better one to install: it also sees a browser
tab playing YouTube, which AppleScript cannot.
"""

import base64
import hashlib
import json
import os
import platform
import queue
import re
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from pathlib import Path

try:  # imported as `zrb_avatar.server`, which is how the tests and every tool see her
    from zrb_avatar import audio, auth, typed
except ImportError:  # run as a script beside the package, which is how `zrb-avatar` starts her
    import audio, auth, typed

# zrb spells its own settings <ENV_PREFIX>_*, and reads that prefix from the bare
# `_ZRB_ENV_PREFIX` -- the bootstrap key in zrb's config, deliberately unprefixed so it
# cannot depend on itself. Reading the same variable is what lets a white-labeled zrb
# (one whose prefix is not ZRB) point this server at its own settings, and the server
# still never imports zrb.
PREFIX_VAR = "_ZRB_ENV_PREFIX"
DEFAULT_PREFIX = "ZRB"


def env_name(setting: str, prefix: str | None = None) -> str:
    """The variable that holds an avatar setting: `HOME` -> `ZRB_AVATAR_HOME`."""
    return f"{prefix or os.getenv(PREFIX_VAR) or DEFAULT_PREFIX}_AVATAR_{setting}"


def env_get(setting: str, default: str = "", prefix: str | None = None) -> str:
    """An avatar setting's value, spelled with the prefix zrb is running under."""
    return os.getenv(env_name(setting, prefix), default)


HERE = Path(__file__).parent
HOME = Path(os.path.expanduser(env_get("HOME", "~/.zrb/avatar")))


def _dirs(variable: str, sub: str, *bundled: Path) -> list[Path]:
    listed = [
        Path(os.path.expanduser(p))
        for p in os.getenv(variable, "").split(os.pathsep)
        if p
    ]
    return [*listed, HOME / sub, *bundled]


MODEL_DIRS = _dirs(env_name("MODELS"), "models")
ANIM_DIRS = _dirs(env_name("ANIMS"), "anim", HERE / "anim")
NAME = re.compile(r"[\w .()-]+")  # a file name without its extension; no slashes
POOL = re.compile(r"[\w-]+")
# The one byte range a page asks for: the rest of a file, from the byte it got to.
RANGE = re.compile(r"bytes=(\d+)-(\d*)")
# What a phone installs the page from: the manifest that names her, and the two icons it points at
# (Chrome asks for 192 and 512). Keyed by the route a page asks for them by, since they are files
# beside face.html rather than a folder of their own.
MANIFEST_FILE = HERE / "manifest.webmanifest"
ICON_FILES = {f"/icon-{size}.png": HERE / f"icon-{size}.png" for size in (192, 512)}


def asked_range(header: str | None, size: int) -> tuple[int, int] | None:
    """The byte range a request asks for, as inclusive bounds, or None for the whole body.

    Only `bytes=N-` and `bytes=N-M` are read, which is what a page resuming a download sends. A
    header that cannot be served — malformed, a suffix range, a start at or past the end — is
    answered with the whole body, which is always a correct answer to it.
    """
    match = RANGE.fullmatch((header or "").strip())
    if match is None:
        return None
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else size - 1
    if start >= size or end < start:
        return None
    return start, min(end, size - 1)
MAX_EVENT_BYTES = 65536
# How long a body that is being refused is worth reading before the refusal goes out anyway. A page
# that announced a body and then went quiet would otherwise hold the thread that is refusing it, and
# enough of those hold every thread the server has.
DRAIN_TIMEOUT_SECONDS = 2.0
# How many turns of the conversation the page can be shown. A session runs for hours, and a sheet that
# grows without end costs memory on the machine and a long first paint on the phone; the newest are the
# ones worth keeping, and an older one is still in zrb's own history.
TRANSCRIPT_MESSAGES = 200
MAX_SNAPSHOT_BYTES = 16_000_000  # a PNG as a data: URL, plus what she is doing
SNAPSHOT_SECONDS = 6.0  # how long GET /snapshot waits for a page to answer
# How long a snapshot keeps insisting on a page that shows the chosen model before it
# accepts one that does not. A reload drops the page for a second or two, and a model
# switch leaves the old model on screen until the new file has loaded: in both cases the
# window is there, and the picture that arrives is of the wrong thing.
SNAPSHOT_INSIST_SECONDS = 2.0
MAX_FRAME_BYTES = 24_000_000  # a phone's JPEG as a data: URL, which inflates it by a third
# How long GET /frame waits for a page to answer: longer than a snapshot, because a camera has to
# open before it can take anything, and a phone takes a moment to do that.
FRAME_SECONDS = 12.0
AUTONOMY = (
    "dance",
    "blush",
    "emotion",
    "greeting",
    "cover",
)  # what she may do without being asked
AUTONOMY_FILE = (
    HOME / "autonomy.json"
)  # where her answer lives, so a restart does not undo it
MODEL_FILE = (
    HOME / "model"
)  # the one she chose, so a restart does not put the first name back
# The shipped clips are copied here on the first run, so the folder you edit is the one that
# plays. The manifest beside them records what was copied and from which version, which is how
# a clip you have not touched can follow the package while one you edited stays yours.
ANIM_HOME = HOME / "anim"
TEMPLATE_FILE = ANIM_HOME / ".template.json"
SHIPPED_ANIMS = HERE / "anim"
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
# Who may reach her. Empty -- the default -- is a server only this machine talks to, which is what
# she is until someone puts a phone or a proxy in front of her. Set, it guards every request;
# auth.py holds the shapes it is accepted in, and why a bind that is not loopback is refused
# without one.
TOKEN = env_get("TOKEN")


def _on(variable: str) -> bool:
    """Whether an env var says yes. Unset, empty, or a word that means no all say no."""
    return os.getenv(variable, "").strip().lower() not in ("", "0", "off", "no", "false")


def _peer_closed(connection: socket.socket) -> bool:
    """Whether the far end has closed its side of *connection*.

    A closed socket reads as ready with nothing in it. Asking is what makes a reader that has gone
    count as gone at the next keepalive: waiting for a write to fail took two of them, and until then
    the page was told its lines were being read by nobody.
    """
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and not connection.recv(1, socket.MSG_PEEK)
    except (OSError, ValueError):  # closed under us, or no longer a socket
        return True


# Her body answers, on its own, a look that has become one she has said no to. It rides the round
# trip the view event is already making, because a reply takes seconds and a boundary cannot wait
# for one. Off unless asked for: an install should not start refusing looks before whoever runs it
# has decided that is what they want.
REFLEX = _on(env_name("REFLEX"))
# And this is what she does about it: a clip of her own, out of the folder made for what the look
# was at -- `cover/chest`, `cover/bottom`, or `cover/all` for a look from below, which sees both at
# once. Nothing ships in them, because no source here may be redistributed; a folder with nothing
# in it leaves her in the idle she was already in. The page plays one of its clips and holds its
# last frame until the look stops.
COVER_POOLS = {"chest": "cover/chest", "hips": "cover/bottom", "thighs": "cover/bottom"}
COVER_ALL = "cover/all"


def cover_for(view: dict) -> str:
    """Which cover folder answers this view: what it is on, or all of her when it is from below."""
    if view.get("side") == "below":
        return COVER_ALL
    return COVER_POOLS.get(view.get("part") or "", COVER_ALL)
# Pools that hold the clips for a moment rather than for a state: a greeting when a conversation
# starts, and whatever else a folder of yours is named later (a goodbye, thanks). Nothing plays in
# one of these by itself -- the moment asks for the pool by name, and the page plays one of its
# clips, chosen at random, so a folder of three greetings greets differently each time. The folder
# is created empty in the home animation folder, because a folder you cannot see is one you cannot
# put a clip in, and nothing here ships a greeting (see PROVENANCE: no source may be redistributed).
EVENT_POOLS = ("greeting", "cover/chest", "cover/bottom", "cover/all")

_clients: set[queue.Queue] = set()
_lock = threading.Lock()
# The media watcher runs in a thread of its own and `zrb-avatar music on|off|auto` arrives on a
# thread per request (the server is threaded), and both change the same two values below. So they
# change them under one lock — this one, then `_lock` for the broadcast, and never the other way
# round — because "the choice decides" is only true if no answer can land between the check and
# the write.
_music_lock = threading.Lock()
# One autonomy change at a time, across the state, the file and the rollback: two posts arriving
# together would otherwise share `autonomy.json.new`, and one would fail on the other's rename --
# reported as "could not remember that" for perfectly good input. Order: this one, then `_lock`.
_autonomy_lock = threading.Lock()
_music = {"type": "music", "value": False}  # the latest, for pages that connect later
_system = {
    "playing": False
}  # what the media watcher last saw, whatever a choice is doing
_music_choice: bool | None = None  # `zrb-avatar music on|off`: holds until `music auto`
# One model change at a time, across the state, the file and the rollback, for the reason the
# autonomy lock exists: two posts arriving together would otherwise share `model.new`. Order:
# this one, then `_lock`.
_model_lock = threading.Lock()
_model = {
    "type": "model",
    "value": None,
}  # the chosen one; load_model() fills it in from the last run
_showing: dict[queue.Queue, str] = (
    {}
)  # each open page's model, as it says when it connects
_view: dict = {"n": 0}  # the latest view event, for zrb to react to
# The page fires its view events without waiting for any of them, and this server answers each on
# its own thread, so two can be in flight and land in either order. The lock makes the comparison
# and the write one step, so "nothing older than what we have decides anything" is true rather
# than likely.
_view_lock = threading.Lock()
_pose: dict = (
    {}
)  # the pose she holds ({"hold": true, ...}), for pages that connect later
# What the page made of the pose it took, by the nonce the caller sent with it: the answer a tool
# waits for, so `AvatarPose` can say what moved rather than repeat what it asked for. Three are
# kept -- a caller polls for its own, and a page answering late must not push aside the one being
# read -- and the oldest goes when a fourth arrives.
_posed: dict[str, dict] = {}
POSED_KEPT = 3
_autonomy: dict = dict(AUTONOMY_DEFAULTS)  # what she agreed to; see load_autonomy()
_snapshots: dict[str, dict] = (
    {}
)  # id -> {"done": Event, "image": bytes, "about": dict}, while asked for
_frames: dict[str, dict] = (
    {}
)  # id -> {"done": Event, "image": bytes, "refusals": [str]}, while asked for
# The names each page gave its cameras (POST /frame/devices?page=<id>), by the id the page chose for
# itself. A page labels a camera only once it has been allowed one, so this is a report rather than a
# discovery, and each report replaces that page's last one. Kept per page because two pages are
# normal now -- a laptop and a phone -- and a name is only ever one page's: the page without the
# camera can only answer that it has none, and its refusal must not answer for everyone.
_cameras: dict[str, list[str]] = {}
_cameras_lock = threading.Lock()
# What zrb can do with the page it is looking at, as zrb says so itself. `remote` comes from
# zrb-avatar's zrb side ({"type": "voice", "remote": bool}): only zrb knows its own config, and `/set`
# can move its voice onto this server or off it while the chat runs. `listening` is this server's own
# knowledge -- a reader on the microphone route (`audio.is_microphone_being_read`) -- so it needs no
# word from zrb and cannot go stale. `said` is the last thing the pages were told, so each change
# reaches them once; the two values themselves are the answer a connecting page gets.
_voice: dict = {"remote": False, "name": "", "said": None}
# Whose her voice is, as the pages were last told (`audio.outbound_owner`): one page's, because one
# page plays her at a time, and None when it is nobody's. `said` keeps the last answer given, so a
# change reaches the pages once -- and `None` is a real answer here, since letting her voice go is a
# change like any other.
_speaker: dict = {"said": None}
# The conversation, as words: what the user sent and what she answered, in order, capped at
# `TRANSCRIPT_MESSAGES`. zrb's side sends each turn as `{"type": "message", "role": ..., "text": ...}`;
# nothing here reads zrb's session files, so this server keeps no knowledge of where zrb writes its
# history -- the one package without a dependency on the other stays that way. A page that connects
# late is handed this list once (`_replay`) and hears each new turn as it comes.
_transcript: list[dict] = []
# Which page each event stream is, by the id that page gave at /events?page=<id>. Held with the pages
# themselves, because it is discarded with them.
_page_ids: dict[queue.Queue, str] = {}
# The secret each page's stream was opened with, by that stream's own client. The id a page sends is a
# name it chose, so it cannot also be the proof that a request comes from that page: whoever learned an
# id could otherwise claim her voice for it, or listen through it (review of #53). The key is minted
# when the stream opens, given to that one client, and asked for again on /voice and /audio/out.
_page_keys: dict[queue.Queue, str] = {}
# The question a page is showing, and the answer it takes: one at a time, because zrb asks one at a
# time and a second question replaces the first. Kept here rather than in the pages because it is one
# question for the whole room -- a reload must come back to the panel that is up (`_replay`), and an
# answer is only an answer when it is this question's id (`answer_choice`).
_choice: dict | None = None  # {"id", "event", "answer", "done"}, while a question is pending
# One question at a time, across the record, the pages being told, and the pages being told it is over.
# Order: `_lock` then this one, because `_replay` reads the question with `_lock` held and every write
# here is followed by something sent under `_lock` -- so nothing taken here may take `_lock` again.
_choice_lock = threading.Lock()

# Prints "Playing" or "Paused" whenever any media session (a browser, Spotify, ...) changes.
_WINDOWS_MEDIA = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | select -First 1
$type = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$manager = $asTask.MakeGenericMethod($type).Invoke($null, @($type::RequestAsync())).Result
$last = ''
while ($true) {
  $now = if (@($manager.GetSessions() | ? { $_.GetPlaybackInfo().PlaybackStatus -eq 'Playing' }).Count) { 'Playing' } else { 'Paused' }
  if ($now -ne $last) { [Console]::Out.WriteLine($now); [Console]::Out.Flush(); $last = $now }
  Start-Sleep -Seconds 2
}
"""


_MACOS_MEDIA = """
set out to "Paused"
if application "Spotify" is running then
  try
    tell application "Spotify"
      if player state is playing then set out to "Playing"
    end tell
  end try
end if
if application "Music" is running then
  try
    tell application "Music"
      if player state is playing then set out to "Playing"
    end tell
  end try
end if
return out
"""  # `is running` never starts the app; `playing` needs the tell block to be in scope


def music_command() -> list[str] | None:
    """A command printing a line with "Playing" whenever media starts, and another line when it stops."""
    if sys.platform == "win32" or "microsoft" in platform.uname().release.lower():
        return ["powershell.exe", "-NoProfile", "-Command", _WINDOWS_MEDIA]
    if sys.platform.startswith("linux"):
        return ["playerctl", "--follow", "status"]
    return None  # macOS: watch_macos_music() asks osascript instead


def set_music(playing: bool) -> None:
    """Remember the music state, and tell every open page if it changed.

    A `zrb-avatar music on|off` holds that answer: the watcher keeps reporting what the
    system plays, and only `zrb-avatar music auto` lets it be believed again.
    """
    with _music_lock:
        _system["playing"] = playing
        if _music_choice is not None or playing == _music["value"]:
            return
        _music["value"] = playing
        broadcast(json.dumps(_music))


def choose_music(value) -> None:
    """Take `zrb-avatar music on|off|auto`, raising ValueError for anything else.

    `on` and `off` are choices, so they hold; `auto` clears the choice and answers
    with what the system last said, without waiting for the next poll.
    """
    global _music_choice
    if value != "auto" and not isinstance(value, bool):
        raise ValueError('music value must be true, false or "auto"')
    with _music_lock:  # with the watcher's, so neither can undo the other
        _music_choice = None if value == "auto" else value
        _music["value"] = _system["playing"] if value == "auto" else value
        # Never the event itself: "auto" is the CLI's word, and the page knows only true and false.
        broadcast(json.dumps(_music))


def music_state() -> dict:
    """What GET /music answers: whether she dances, and the choice holding that answer."""
    with (
        _music_lock
    ):  # both or neither: a reader never sees a choice beside the answer it overrides
        return {"playing": bool(_music["value"]), "choice": _music_choice}


# A switch she set with a lifetime: name -> (value, deadline on the monotonic clock). Kept here
# and not in the file, because an answer that ends by itself is not one a restart should inherit —
# the file is what a restart believes.
_autonomy_for: dict[str, tuple[bool, float]] = {}


def _agreed_now(what: str) -> bool:
    """Whether she is willing to do *what* at this moment. The caller holds `_lock`.

    A switch with a lifetime wins until it runs out; after that the file's answer is hers again,
    which is why the deadline is read here rather than expired by a timer: nothing has to be
    running for a temporary no to end.
    """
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
    """What she agreed to do on her own. A switch she has not touched is still its default; see
    AUTONOMY_DEFAULTS for why `dance` is the one that starts off. A switch set with a lifetime
    reads as what it is right now, so a page that connects mid-way is told the truth."""
    with _lock:
        return {name: _agreed_now(name) for name in AUTONOMY}


def choose_autonomy(value, seconds: float | None = None) -> None:
    """Take {"dance": false, ...} -- any of AUTONOMY, each true or false -- and remember it.

    A switch is hers to set, and only the switches that are not at their default are written to
    AUTONOMY_FILE. A file holding a snapshot of every switch would record a default as if it were a
    decision, and would make every later default change miss the switches a user never touched. A
    name that is not one of hers is refused rather than ignored: a typo that silently does nothing is
    worse than an error.

    And so is a switch that could not be written down: `ValueError` says why and nothing changes,
    because a state the file disagrees with is worse than no change at all -- the file is what a
    restart will believe. The home folder is made if it is not there yet, which is the usual case
    for a `ZRB_AVATAR_HOME` that only ever held models somewhere else.

    *seconds* makes it temporary: the switch holds for that long and then goes back to what the file
    says, and nothing is written down, so a restart mid-way comes back to her own answer rather than
    to a decision she made for a while.
    """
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
    with (
        _autonomy_lock
    ):  # the state, the file and the rollback are one change, not three
        with _lock:
            before = dict(_autonomy)
            before_for = dict(_autonomy_for)
            if seconds is None:
                _autonomy.update(value)
                for name in value:
                    _autonomy_for.pop(name, None)  # a decision replaces a timeout, and vice versa
            else:
                deadline = time.monotonic() + seconds
                for name, one in value.items():
                    _autonomy_for[name] = (one, deadline)
            # Every switch goes to the pages, because they merge what they are told: a switch that
            # moved back to its default has to be named. The file gets only what she moved.
            whole = {name: _agreed_now(name) for name in AUTONOMY}
            saved = {
                name: one
                for name, one in _autonomy.items()
                if one != AUTONOMY_DEFAULTS[name]
            }
            # A no to covering while she is covering is worth acting on at once, not at the next
            # look: the pose is hers, so taking it back must not wait for the camera to move.
            if not _agreed_now("cover") and _pose.get("reflex"):
                _pose.clear()
                _send_all(json.dumps({"type": "cover", "pool": None}))
        try:
            if seconds is None:
                AUTONOMY_FILE.parent.mkdir(parents=True, exist_ok=True)
                # Written beside it and moved into place, so a reader never sees half a file: the
                # server is threaded, and a crash mid-write would leave one for the next start.
                half = AUTONOMY_FILE.with_name(AUTONOMY_FILE.name + ".new")
                half.write_text(json.dumps(saved), encoding="utf-8")
                half.replace(AUTONOMY_FILE)
        except OSError as e:
            with (
                _lock
            ):  # not remembered is not taken: the answer stays what the file says
                _autonomy.clear()
                _autonomy.update(before)
                _autonomy_for.clear()
                _autonomy_for.update(before_for)
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        broadcast(json.dumps({"type": "autonomy", "value": whole}))


def load_autonomy() -> None:
    """Read her switches at start. Missing, unreadable, or not what we wrote: the defaults."""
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


def choose_model(value) -> None:
    """Take a model name she has, remember it, and tell every open page.

    The choice is written to MODEL_FILE for the reason the autonomy switches are: without it, a
    restart puts back the first name in the folder — alphabetical order, not anybody's decision.
    A name that is not in the folders is refused rather than ignored, and so is one that could not
    be written down: the file is what a restart will believe, so a state it disagrees with is worse
    than no change at all.
    """
    if not isinstance(value, str) or value not in models():
        raise ValueError("no such model")
    with _model_lock:  # the state, the file and the rollback are one change, not three
        with _lock:
            before = _model["value"]
            _model["value"] = value
        try:
            MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
            # Written beside it and moved into place, so a reader never sees half a name.
            half = MODEL_FILE.with_name(MODEL_FILE.name + ".new")
            half.write_text(value, encoding="utf-8")
            half.replace(MODEL_FILE)
        except OSError as e:
            with (
                _lock
            ):  # not remembered is not taken: the answer stays what the file says
                _model["value"] = before
            raise ValueError(f"could not remember that ({e}): nothing changed") from e
        broadcast(json.dumps(_model))


def load_model() -> None:
    """Read the model she last chose at start.

    Missing, unreadable, or a name whose `.vrm` is gone: none, and a page falls back to the folder's
    first model exactly as it did before this existed. A file is a memory, not an instruction — a
    name she no longer has is not worth an error at startup.

    Only the line ending is trimmed. A model file may carry spaces around its name (`NAME` allows
    them), and stripping those would read back a name that no longer resolves.
    """
    try:
        saved = MODEL_FILE.read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeError):
        # UnicodeError too: bytes that are not UTF-8 -- a half-written or synced-over file -- are
        # "unreadable" as much as a missing one, and must not stop the server from starting.
        return
    if saved in models():
        with _lock:
            _model["value"] = saved


def watch_music(command: list[str]) -> None:
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True
        )
    except OSError as e:
        print(f"not watching music: {e}")
        return
    for line in process.stdout:
        set_music("Playing" in line)


def _media_control_state(run, timeout: float) -> str | None:
    """Ask `media-control get --no-artwork` what macOS is playing: "Playing", "Paused", or None
    when it is not installed, exits badly, or answers something we can't read (so we fall back
    to AppleScript). A literal `null` is not a failure — it is the app saying nothing is playing.
    """
    path = shutil.which("media-control")
    if path is None:
        return None
    try:
        done = run(
            [path, "get", "--no-artwork"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    out = done.stdout.strip()
    if not out:
        return None
    try:
        payload = json.loads(out)
    except ValueError:
        return None
    if payload is None:
        return "Paused"
    if not isinstance(
        payload, dict
    ):  # valid JSON but not the object we know: fall back
        return None
    playing = payload.get(
        "playing"
    )  # what media-control prints: {"playing": true, "title": ...}
    if playing is None:
        playing = payload.get("is_playing")
    if playing is None:  # no flag at all: going by the rate, which is 0 while paused
        rate = payload.get("playbackRate")
        if not isinstance(rate, (int, float)):
            return None
        playing = rate > 0
    return "Playing" if playing else "Paused"


def macos_media(run=subprocess.run, timeout: float = 5) -> str | None:
    """What the Mac is playing, "Playing" or "Paused"; None while we can't tell (so the watcher
    says nothing this try). We prefer `media-control` (brew install media-control), which reads
    every player — Spotify, Music, and a browser tab — through one API; when it is missing or
    unhappy we fall back to AppleScript on Spotify/Music, which macOS asks permission to control
    the first time, so a slow answer must not hang us."""
    state = _media_control_state(run, timeout)
    if state is not None:
        return state
    try:
        done = run(
            ["osascript", "-e", _MACOS_MEDIA],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def watch_macos_music() -> None:
    """Ask osascript every couple of seconds; while it can't tell us, say nothing. The first
    look waits longer, for the permission macOS asks for the first time."""
    first = True
    while True:
        state = macos_media(timeout=60 if first else 5)
        if state is None and first:
            print(
                "not watching music: allow this app to control Spotify or Music "
                "(System Settings > Privacy & Security > Automation)"
            )
        first = False
        if state is not None:
            set_music(state == "Playing")
        time.sleep(2)


def models() -> dict[str, Path]:
    """Every <name>.vrm in MODEL_DIRS; an earlier folder wins."""
    found = {}
    for folder in reversed(MODEL_DIRS):
        found.update(
            {f.stem: f for f in folder.glob("*.vrm") if NAME.fullmatch(f.stem)}
        )
    return found


def model_notes() -> dict[str, Path]:
    """`<name>.json` for every model, looked for beside the `.vrm` that name resolves to.

    Beside *that* one, not beside any model of the same name: with two folders, the earlier `.vrm`
    wins and a `.json` in the later folder belongs to a model nobody is showing — a hoodie's
    `covers` would then hide a bikini's chest, or the reverse.
    """
    beside = {name: vrm.with_suffix(".json") for name, vrm in models().items()}
    return {name: note for name, note in beside.items() if note.is_file()}


def chosen_model() -> str | None:
    """The model a model event picked, while it is still in the folders."""
    return _model["value"] if _model["value"] in models() else None


def showing() -> dict:
    """What GET /model answers: the chosen model, and the models the open pages show."""
    with _lock:
        shown = sorted(set(_showing.values()))
    return {"chosen": chosen_model(), "showing": shown}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _package_version() -> str:
    """The version the copies came from, so `zrb-avatar anim` can say what it holds.

    Read from pyproject.toml when it sits beside the package: an editable install keeps the
    version it was installed at, so its metadata goes stale the moment the version is bumped
    (and a checkout is exactly where this runs while the package is being worked on).
    """
    project = HERE.parent / "pyproject.toml"
    try:
        for line in project.read_text(encoding="utf-8").splitlines():
            if line.startswith("version = "):
                return line.split('"')[1]
    except (OSError, IndexError):
        pass
    try:
        return metadata.version("zrb-avatar")
    except metadata.PackageNotFoundError:
        return ""


def _template() -> dict:
    """What was copied into the home folder: {"version", "files": {path: sha}, "deleted": [...]}.

    A manifest that is missing or unreadable reads as empty, which makes every file in the
    folder look like the user's own -- the one failure that keeps a clip instead of replacing
    it, so nothing is ever overwritten on the strength of a file we could not read.
    """
    try:
        saved = json.loads(TEMPLATE_FILE.read_text(encoding="utf-8"))
        files = saved["files"]
        deleted = saved.get("deleted") or []
        return {
            "version": str(saved.get("version", "")),
            "files": {str(k): str(v) for k, v in files.items()},
            "deleted": {str(rel) for rel in deleted},
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"version": "", "files": {}, "deleted": set()}


def _write_template(files: dict[str, str], deleted: set[str]) -> None:
    TEMPLATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    half = TEMPLATE_FILE.with_name(TEMPLATE_FILE.name + ".new")
    half.write_text(
        json.dumps(
            {
                "version": _package_version(),
                "files": files,
                "deleted": sorted(deleted),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    half.replace(TEMPLATE_FILE)


def _sync_one(rel: str, shipped: Path, known: dict[str, str], notes: list[str]) -> str | None:
    """Bring one shipped clip into the home folder; returns the digest to record for it.

    None means "record nothing", and that is how an edited clip is remembered: with no digest
    on file, no later run can mistake it for untouched and overwrite it.
    """
    target = ANIM_HOME / rel
    want = _digest(shipped)
    copied = known.get(rel)
    have = _digest(target) if target.is_file() else None
    if have is None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(shipped, target)
        notes.append(f"copied {rel}")
        return want
    if copied == have:  # still byte for byte what was copied
        if have != want:
            shutil.copy2(shipped, target)
            notes.append(f"updated {rel}")
        return want
    if copied is None and have == want:  # identical to the package: nothing to keep apart
        return want
    notes.append(f"kept {rel} (edited)")
    return None


def _retire(shipped: dict[str, Path], known: dict[str, str], restore: bool, notes: list[str]):
    """Clips the package no longer ships: gone when untouched and `restore`, else kept."""
    kept: dict[str, str] = {}
    for rel, copied in sorted(known.items()):
        if rel in shipped:
            continue
        target = ANIM_HOME / rel
        untouched = target.is_file() and _digest(target) == copied
        if untouched and restore:
            target.unlink()
            notes.append(f"removed {rel} (no longer shipped)")
        elif untouched:
            kept[rel] = copied
            notes.append(f"kept {rel} (no longer shipped; `zrb-avatar anim reset` removes it)")
        else:
            notes.append(f"kept {rel} (edited, no longer shipped)")
    return kept


def _skipped(
    rel: str, target: Path, known: dict, deleted: set[str], restore: bool, notes: list[str]
) -> bool:
    """True when a clip is left out of the copy pass, because the user deleted it.

    A clip we copied once and that is now gone was deleted on purpose, so it is recorded as
    deleted instead of being brought back; a clip the manifest has never seen is copied, which
    is how a release that adds an animation still delivers it. `restore` is the way back.
    """
    if target.is_file():  # back by hand: no longer deleted
        deleted.discard(rel)
        return False
    if restore:
        deleted.discard(rel)
        return False
    if rel in deleted or known.get(rel) is not None:
        deleted.add(rel)
        notes.append(f"kept {rel} deleted (bring it back with `zrb-avatar anim reset`)")
        return True
    return False


def seed_anims(restore: bool = False, source: Path | None = None) -> list[str]:
    """Copy the shipped clips into the home folder, and keep the copies level with the package.

    The folder is yours: delete a clip, or replace one with an animation of your own. So a copy
    is replaced only while it is still what was copied, one the manifest does not know is never
    touched -- a file that predates the manifest may be work of yours -- and one you delete
    stays deleted.

    `restore` -- `zrb-avatar anim reset` -- puts back the clips you deleted and removes ones
    that no longer ship, and still keeps every edit. Starting the server only adds and updates.
    Returns one line per change, for the caller to print.
    """
    source = source or SHIPPED_ANIMS
    # as_posix(): the manifest is keyed by "<pool>/<name>.vrma" on every platform, so a home
    # folder keeps working when it is looked at from another one (and Windows, which would
    # otherwise key it with backslashes).
    shipped = {p.relative_to(source).as_posix(): p for p in source.rglob("*.vrma")}
    # An event pool is created even though the package ships nothing in it: the folder is where a
    # greeting of your own goes, and a folder that does not exist is not somewhere to put one.
    for pool in EVENT_POOLS:
        (ANIM_HOME / pool).mkdir(parents=True, exist_ok=True)
    if not shipped:
        return []
    template = _template()
    known, deleted = template["files"], set(template["deleted"])
    files: dict[str, str] = {}
    notes: list[str] = []
    for rel, path in sorted(shipped.items()):
        if _skipped(rel, ANIM_HOME / rel, known, deleted, restore, notes):
            continue
        digest = _sync_one(rel, path, known, notes)
        if digest is not None:
            files[rel] = digest
    files.update(_retire(shipped, known, restore, notes))
    changed = (
        files != known
        or deleted != template["deleted"]
        or template["version"] != _package_version()
    )
    if changed:
        _write_template(files, deleted)
    return notes


def anim_report() -> list[str]:
    """What the home folder holds and which clips are the user's own: `zrb-avatar anim`."""
    if not ANIM_HOME.is_dir():
        return [f"{ANIM_HOME} does not exist yet; every clip is read from {SHIPPED_ANIMS}"]
    known = _template()
    mine, copied = [], []
    for path in sorted(ANIM_HOME.rglob("*.vrma")):
        rel = path.relative_to(ANIM_HOME).as_posix()
        (copied if known["files"].get(rel) == _digest(path) else mine).append(rel)
    lines = [
        f"{ANIM_HOME} (copied from {known['version'] or 'an unknown version'})",
        f"  {len(copied)} as shipped, {len(mine)} your own, {len(known['deleted'])} deleted",
    ]
    return (
        lines
        + [f"  yours: {rel}" for rel in mine]
        + [f"  deleted: {rel}" for rel in sorted(known["deleted"])]
    )


def anims() -> dict[str, dict[str, Path]]:
    """pool -> name -> file, for every <pool>/<name>.vrma in ANIM_DIRS, the pool being the folders
    on the way ("idle", "actions/greetings"); an earlier folder wins, file by file.

    A clip the manifest records as deleted is left out wherever it is found: the package still
    ships the copy you deleted, and quietly serving that one would make deleting a clip from
    the home folder mean nothing."""
    deleted = _template()["deleted"]
    found: dict[str, dict[str, Path]] = {}
    for folder in reversed(ANIM_DIRS):
        for f in folder.rglob("*.vrma"):
            pool = f.parent.relative_to(folder).parts
            if (
                pool
                and all(POOL.fullmatch(part) for part in pool)
                and NAME.fullmatch(f.stem)
                and "/".join((*pool, f.name)) not in deleted
            ):
                found.setdefault("/".join(pool), {})[f.stem] = f
    return found


def clip_info(file: Path) -> dict:
    """What a .vrma says about itself: its description (the generators write one into the
    animation's glTF extras; a file of your own may have none) and its length in seconds. Each
    is "" or None when the file doesn't say, or says something of the wrong shape: a file of
    your own must not break the listing of the rest."""
    info = {"description": "", "seconds": None}
    try:
        with open(file, "rb") as f:
            head = f.read(20)
            size = struct.unpack_from("<I", head, 12)[0]
            gltf = json.loads(f.read(size))
        animation = gltf["animations"][0]
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error):
        return info
    if not isinstance(animation, dict):
        return info
    extras = animation.get("extras")
    if isinstance(extras, dict) and isinstance(extras.get("description"), str):
        info["description"] = extras["description"]
    try:
        seconds = gltf["accessors"][animation["samplers"][0]["input"]]["max"][0]
    except (KeyError, IndexError, TypeError):
        return info
    if (
        isinstance(seconds, (int, float))
        and not isinstance(seconds, bool)
        and 0 <= seconds < float("inf")
    ):
        info["seconds"] = round(float(seconds), 1)
    return info


def clips() -> list[dict]:
    """Every clip, as {"pool", "name", "description", "seconds"}, read from the folders now:
    the actions first (what an agent plays most), then the other pools."""
    return [
        {"pool": pool, "name": name, **clip_info(file)}
        for pool, names in sorted(
            anims().items(),
            key=lambda item: (item[0].split("/")[0] != "actions", item[0]),
        )
        for name, file in sorted(names.items())
    ]


def playable() -> dict[str, dict]:
    """Every name a clip can be asked for by (`zrb-avatar action`, zrb's AvatarAction) -> the clip:
    its full "pool/name", and for an action (pool actions, or nested under it) also the name
    without "actions/" ("wave", "greetings/hi") -- but only where no full name is the same, so
    actions/thinking/idea is "actions/thinking/idea", never the loop clip "thinking/idea".
    """
    found = clips()
    names = {f"{clip['pool']}/{clip['name']}": clip for clip in found}
    for clip in found:
        if clip["pool"] == "actions" or clip["pool"].startswith("actions/"):
            names.setdefault(
                f"{clip['pool']}/{clip['name']}".removeprefix("actions/"), clip
            )
    return names


def short_name(clip: dict, names: dict[str, dict]) -> str:
    """The name to show for *clip*: an action's short name where it means this clip, else the
    full pool/name."""
    full = f"{clip['pool']}/{clip['name']}"
    short = full.removeprefix("actions/")
    return short if short != full and names.get(short) is clip else full


def take_snapshot(timeout: float = SNAPSHOT_SECONDS) -> tuple[bytes, dict] | None:
    """Ask the open pages for a picture of the window; the first to answer wins.

    A page is not the same as the window being there. A reload drops the page for a
    second or two, and a model switch leaves the old model on screen until the new one
    has loaded, so the pages are asked again for as long as the timeout lasts -- one
    that connects late still answers -- and while any page shows the chosen model only
    those are asked, so a window still changing clothes cannot answer for the one
    already dressed. None only when no page answers in time.
    """
    key = secrets.token_hex(8)
    waiting = _snapshots[key] = {"done": threading.Event(), "image": b"", "about": {}}
    message = json.dumps({"type": "snapshot", "id": key})
    chosen = chosen_model()
    now = time.monotonic()
    deadline = now + timeout
    insist = now + min(SNAPSHOT_INSIST_SECONDS, timeout)
    asked: set[queue.Queue] = set()  # each page is asked once: one answer ends this
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                return None
            with _lock:
                open_pages = list(_clients)
                dressed = [
                    page for page in open_pages if chosen and _showing.get(page) == chosen
                ]
                # Nobody dressed yet and time to spare: wait for the page that is
                # finishing its swap rather than take the old clothes for the answer.
                if not dressed and chosen and now < insist:
                    targets = []
                else:
                    targets = dressed or open_pages
                for page in targets:
                    if page not in asked:
                        asked.add(page)
                        page.put(message)
            if waiting["done"].wait(min(0.5, deadline - now)):
                return waiting["image"], waiting["about"]
    finally:
        _snapshots.pop(key, None)


def take_frame(
    device: str | None, timeout: float = FRAME_SECONDS
) -> tuple[bytes, str]:
    """Ask the pages for a photo from *device*; the first photo wins, and only a photo.

    Which page it is has to be settled before anything is asked, so that is first: `camera_owner`
    resolves the name to one page, or gives back the sentence saying why the name is nobody's -- a
    label two pages report, which asked for bare could only be a photo from whichever machine
    answered first. In that case the sentence is the whole answer and no page hears of it.

    Otherwise whom to ask is known: each page reports its own camera names, so the page that
    reported the name is the page that can take it, and the others are not asked at all. Asking
    everyone at once is how a refusal came to be the answer -- the laptop without the phone's back
    camera says so first, and the photo arriving a moment later is too late. A name no page has
    reported is asked of every page, since a page reports only after it has been allowed a camera
    and the report can be a moment behind.

    A refusal does not end this while a page that was asked has yet to answer: it is one page
    saying it could not, and the page holding the camera may still be taking the photo. When every
    page asked has answered and none of them had a photo, nobody is left to wait for.

    The ask is repeated for as long as the timeout lasts, so a page that connects late still
    answers. The second value is the last sentence a page gave, which is the sentence the user
    needs rather than a failure with no reason; an empty image means no photo at all.
    """
    owner = camera_owner(device or "")
    if isinstance(owner, str):
        return b"", owner  # two pages' camera: the ask never leaves, and the sentence says why
    page, label = owner if owner else ("", device or "")
    key = secrets.token_hex(8)
    waiting = _frames[key] = {
        "done": threading.Event(),
        "image": b"",
        "refusals": [],
    }
    message = json.dumps({"type": "frame", "id": key, "device": label})
    deadline = time.monotonic() + timeout
    asked: set[queue.Queue] = set()  # each page once: a second ask is a second photo
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                return b"", _last_refusal(waiting)
            for asking in _pages_for_frame(page):
                if asking not in asked:
                    asked.add(asking)
                    asking.put(message)
            if waiting["done"].wait(min(0.5, deadline - now)):
                return waiting["image"], ""
            if asked and len(waiting["refusals"]) >= len(asked):
                return b"", _last_refusal(waiting)  # every page asked said it could not
    finally:
        _frames.pop(key, None)


def _pages_for_frame(page: str) -> list[queue.Queue]:
    """The open pages a photo should be asked of.

    The page the name resolved to, and every page when no page reported the name at all -- or when
    the page that did has gone, since a page that connects late carries its own report with it.
    """
    with _lock:
        open_pages = list(_clients)
        if not page:
            return open_pages
        holding = [client for client in open_pages if _page_ids.get(client, "") == page]
    return holding or open_pages


def _is_page_here(page: str) -> bool:
    """Whether *page* is a page that is here: one holding an `/events?page=<id>` stream right now.

    The out stream is a queue per page and the id in its query comes from whoever asked, so an event
    stream is what makes an id a page rather than a name a caller invented. A page that reloads asks
    for both in one breath, the event stream first, and its audio pump asks again a second later --
    so a request that arrives before its own event stream is refused and retried rather than left
    playing from a channel registered under a name nothing behind it owns.
    """
    if not page:
        return False
    with _lock:
        return page in _page_ids.values()


def _key_matches(page: str, key: str) -> bool:
    """Whether *key* is the secret the stream that named *page* was opened with.

    Being here is not the same as being *that* page: an id is a name a page chose, and a name can be
    repeated by anybody who learns it. The key is minted when the stream opens and sent only to that
    one client, so a caller who knows an id still cannot press for her voice through it or listen to
    what it is played (review of #53).
    """
    if not page or not key:
        return False
    with _lock:
        return any(
            _page_keys.get(client) == key
            for client, named in _page_ids.items()
            if named == page
        )


def _join_page(page: str, key: str) -> str | None:
    """The key *page*'s stream may use, or None when that name is already somebody else's.

    An id is a name, and a name can be repeated by anybody who learns it -- which is what
    would make the key mean nothing: a caller could register a second stream under the
    same id and be handed a key of its own that `_key_matches` would then accept (review
    of #53). The first stream to take an id mints its key; a second may join only by
    presenting that key, which is what a page reconnecting after a network's moment
    does, and what a caller who merely knows the name cannot.

    Called with `_lock` held.
    """
    held = {
        _page_keys.get(client, "") for client, named in _page_ids.items() if named == page
    }
    held.discard("")
    if not held:
        return secrets.token_urlsafe(18)
    return key if key in held else None



def _last_refusal(waiting: dict) -> str:
    """The most recent sentence a page gave for having no photo.

    The last rather than the first: the pages that said so earliest are the ones least likely to
    have had the camera, so a camera in use is a more useful sentence than a name nobody has.
    """
    refusals = waiting["refusals"]
    return refusals[-1] if refusals else ""


def _qualified(label: str, page: str) -> str:
    """*label* as that one page's camera: the name a label two pages report is offered under."""
    return f"{label} ({page})"


def _claimed_cameras() -> dict[str, list[str]]:
    """Every camera label the pages reported, and the ids of the pages that reported it.

    Built from the reports rather than kept beside them: the order is the order they were reported
    in, and a label two pages answer to is the one case a name alone cannot settle.
    """
    claimed: dict[str, list[str]] = {}
    with _cameras_lock:
        for page, names in _cameras.items():
            for name in names:
                pages = claimed.setdefault(name, [])
                if page not in pages:
                    pages.append(page)
    return claimed


def _ambiguous(label: str, pages: list[str]) -> str:
    """The refusal for a label more than one page reports: which pages, and what to ask instead."""
    return (
        f"{label} is claimed by pages {', '.join(pages)}; "
        f"ask for {' or '.join(_qualified(label, page) for page in pages)}"
    )


def camera_owner(device: str) -> tuple[str, str] | str | None:
    """Which page *device* is, and the label to ask that page for; or why it is nobody's alone.

    A name resolves three ways. One page reporting it makes it that page's camera, by its own
    label, which is how every name resolved before two pages were normal. Two pages reporting it
    makes it neither's: asking both would take whichever answered first, and a photo from the
    other machine is the wrong photo rather than a slow one -- so such a label is offered
    qualified, `back camera (<page>)`, and asked for bare it is refused with a string, the
    sentence for the 503, saying which pages claim it and which names do one page. An empty answer
    is a name no page has reported yet, which is asked of every page: a page reports only once it
    has been allowed a camera, and that report can be a moment behind.

    `page_cameras` offers exactly the names this resolves to one page, so a name in zrb's camera
    list is a name `/photo` can take a photo with.
    """
    wanted = device.strip()
    if not wanted:
        return None
    claimed = _claimed_cameras()
    if wanted in claimed:  # a page's own label, asked for as it was reported
        pages = claimed[wanted]
        if len(pages) == 1:
            return pages[0], wanted
        return _ambiguous(wanted, pages)  # nobody's alone, so nothing is asked
    for label, pages in claimed.items():  # a label qualified by the page that has it
        if len(pages) < 2:
            continue  # a name only one page reports is offered, and answered, bare
        for page in pages:
            if wanted == _qualified(label, page):
                return page, label
    return None


def page_cameras() -> list[str]:
    """The camera names the pages reported, which are labels rather than ids.

    Every page's, in the order they were reported and once each: zrb offers them beside this
    machine's own cameras, and what it asks for afterwards is a name rather than a page. A browser
    hides a camera's label until that page has been allowed one, so this is empty until the first
    grant, and filling in is the report that it happened.

    A label only one page reports is offered as it is, because a name in a completion is one
    somebody has already learned and typed. One that two pages report is offered once per page,
    qualified with the page, since a bare name for it is a name that cannot pick a camera.
    """
    names: list[str] = []
    for label, pages in _claimed_cameras().items():
        if len(pages) == 1:
            names.append(label)
        else:
            names.extend(_qualified(label, page) for page in pages)
    return names


def set_page_cameras(page: str, names: object) -> None:
    """Replace what *page* reported; a page reports what it can see now, not an addition."""
    cleaned = [
        name.strip() for name in names if isinstance(name, str) and name.strip()
    ] if isinstance(names, list) else []
    with _cameras_lock:
        if cleaned:
            _cameras[page] = cleaned
        else:
            _cameras.pop(page, None)  # a page allowed nothing knows nothing


def forget_page_cameras(page: str) -> None:
    """Drop what *page* reported: its cameras went with the page that named them."""
    with _cameras_lock:
        _cameras.pop(page, None)


def _status_reason(sentence: str) -> str:
    """*sentence* as a status line's reason: one line, ASCII, and short enough to be one.

    `send_error` puts it in the reason phrase, which is the one place a page's own words reach
    zrb — the client repeats that instead of guessing — so it leaves here as a phrase a header
    can carry rather than as text that would end the line early.
    """
    line = " ".join(sentence.split()).encode("ascii", "replace").decode("ascii")[:200]
    return line or "the page could not take the photo"


def _send_all(message: str) -> None:
    """Put one line in every open page's queue. The caller holds `_lock`."""
    for client in _clients:
        client.put(message)


def broadcast(message: str) -> None:
    with _lock:
        _send_all(message)


def remember_posed(event: dict) -> bool:
    """Keep a page's account of the pose it took, under the nonce the caller sent with it.

    False when the event names no nonce: there would be nothing to look it up by, and a report
    nobody can find is not a report. The caller is not told either way -- it polls
    `posed_report` -- so this is the page's half only.

    The first answer for a nonce stands. A pose goes to every open page, so two windows -- of
    different models, on rigs of different sizes -- report the same nonce with different numbers;
    the caller asked for one account of it, and the earliest is as good as the last and cannot be
    overwritten by a page that answered a moment later. A repeated nonce from the same page is
    ignored for the same reason.
    """
    nonce = event.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        return False
    took = event.get("took")
    model = event.get("model")
    report = dict(took) if isinstance(took, dict) else {}
    # The model is the page's, not the pose's, but it belongs in the account: two windows can be
    # open, and the caller asked one of them whose body the numbers are.
    if isinstance(model, str) and model:
        report["model"] = model
    with _lock:
        if nonce in _posed:
            return True  # answered already: the first account is the account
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
    """What zrb can do with a page: speak through it, and hear it -- and what to call itself.

    `remote` is read without a lock because it is a bool and `_replay` is called with `_lock` held:
    a page that connects while zrb's voice is elsewhere should say so in the same breath as its
    model, not a second later.

    `name` is zrb's own word for her, carried here because the page writes it in the row the
    switches live in ("Tara can't hear you"), and a page has no way to know it otherwise. Empty
    until zrb has said something, which a page reads as the old, unnamed word.
    """
    return {
        "type": "voice",
        "remote": bool(_voice["remote"]),
        "listening": audio.is_microphone_being_read(),
        "name": str(_voice["name"]),
    }


def _tell_pages_voice() -> None:
    """Tell every page what zrb can do with it, when that has changed.

    Called on both moments it can change: zrb saying its voice moved onto this server or off it, and
    zrb's reader arriving on the microphone route or leaving it again. A page that is told twice the
    same thing would be a page that redraws its buttons for nothing, so only a change is sent.

    The state is read inside the lock the send is made under, so a reader ending and its replacement
    starting cannot publish in the wrong order: whichever call gets the lock last reads the count as
    it is then, and the page is left holding the newer answer rather than the older one.
    """
    with _lock:
        said = voice_state()
        if said == _voice["said"]:
            return
        _voice["said"] = said
        _send_all(json.dumps(said))


def _tell_pages_speaker() -> None:
    """Tell every page whose her voice is, when that has changed.

    One page plays her at a time (`audio.claim_outbound` takes the voice from whoever had it), and
    the page that lost it has to be told rather than left to find out: what a page does when its own
    response ends is ask again, and asking is served only to the page that holds her -- so a page
    with her voice taken still ends its ask at once. Sent when it changes and when it is let go
    (`page` empty); the page that is named does nothing, because it is already the one hearing her.
    """
    with _lock:
        owner = audio.outbound_owner()
        if owner == _speaker["said"]:
            return
        _speaker["said"] = owner
        _send_all(json.dumps({"type": "speaker", "page": owner or ""}))


def _accepts_view(event: dict) -> bool:
    """Whether this view is newer than the one applied last, so a late older one decides nothing.

    The page sends each settled view without awaiting the last, and this server answers every
    request on a thread of its own: a refused close-up followed quickly by an ordinary view can
    arrive the other way round, and the older event would then be the one that decides her body —
    covered in front of a view she never refused. `run` is made once when the page loads and `seq`
    counts within it, so a reloaded page outranks anything the previous one said, and a page that
    says neither (an older page, a reload still in flight) is taken as it comes, which is what
    every page did before this. The caller holds `_view_lock`.
    """
    run, seq = event.get("run"), event.get("seq")
    if not isinstance(run, str) or not isinstance(seq, int):
        return True
    seen_run, seen_seq = _view.get("run"), _view.get("seq")
    if run != seen_run or not isinstance(seen_seq, int):
        return True
    return seq > seen_seq


def _take_view(event: dict) -> None:
    """Write a view down as what the window holds, counting it as a look unless it says it is a replay.

    A page that loads says the framing it came back to — the camera's angle is remembered (`view` in
    js/framing.js), so what the window shows needs no gesture to be true — and it says it as a
    `replay`, because this server lost the last one with the page it belonged to and a zrb that is
    starting has never been told. That is what the window holds rather than a look somebody just
    took, so it keeps `n` where it is: a new `n` is what makes a view a turn (zrb_init's
    `view_turn`) and what her cover answers instead of a reply (`_answer_a_refused_look`, which the
    caller keeps a replay away from). The flag itself is not kept — what is kept is a view. The
    caller holds `_view_lock` and has already found the event newer than what it has.
    """
    if event.get("replay"):
        _view.update(
            {name: value for name, value in event.items() if name != "replay"},
            n=_view["n"],
        )
    else:
        _view.update(event, n=_view["n"] + 1)


def _answer_a_refused_look(shy: bool) -> None:
    """Cover her, or let her go, as the look on her turns into one she has said no to.

    The page has already sent the view, so the answer rides that same round trip. The point of a
    reflex is that it holds when no reply can — zrb busy, out of tokens, or not running at all.

    What she covers with is a folder named for what the look is at, so a clip of her own answers
    the look it was made for; which clip in it, and when to let go, is the page's. It is a refusal,
    not a lock: the user can zoom straight back in, and she covers again. What it costs: a reflex
    wins over whatever her body was doing, and that is not put back afterwards, which is what
    being quicker than a thought means.
    """
    if not REFLEX or not agreed("cover"):
        # Not the machine's setting but her own: `cover` is a switch like the others, so a no to
        # covering holds until she says otherwise (or until the lifetime she gave it runs out), and
        # a cover already up comes down rather than staying up on a consent she has withdrawn.
        with _lock:
            if _pose.get("reflex"):
                _pose.clear()
                _send_all(json.dumps({"type": "cover", "pool": None}))
        return
    pool = cover_for(_view)
    with _lock:
        held = _pose.get("pool") if _pose.get("reflex") else None
        if (pool if shy else None) == held:  # the same answer as last time: one cover per look
            return
        _pose.clear()
        if shy:
            _pose.update({"type": "cover", "pool": pool, "reflex": True})
            _send_all(json.dumps(_pose))
        else:
            _send_all(json.dumps({"type": "cover", "pool": None}))


def pending_choice() -> dict:
    """The question a page is showing, as the event it paints; {} when nothing is being asked.

    `_replay` calls this while it holds `_lock`, so `_choice_lock` is the inner of the two, and
    nothing taken here may take `_lock` again.
    """
    with _choice_lock:
        return dict(_choice["event"]) if _choice else {}


def _tell_pages_choice_over(key) -> None:
    """Tell every page the question *key* is over, so a panel left up on another screen comes down.

    Two pages are normal here -- a laptop and a phone -- and only one of them is pressed: without
    this the other keeps offering a question that has already been answered or withdrawn, and a press
    on it is an answer to nothing. Keyed by the question's id, so a page showing a newer question
    ignores it. The caller holds `_lock`, which is how the end and the next question cannot cross.
    """
    _send_all(json.dumps({"type": "choice", "id": key, "closed": True}))


def ask_choice(event: dict) -> dict:
    """Show *event* on the open pages as the question they answer, and give back the wait for it.

    What comes back is the record `wait_for_answer` and `close_choice` take -- `{"id", "event",
    "answer", "done"}` -- so a caller holds the question it asked rather than looking one up by id.
    `done` is set by the answer, by the next question replacing this one, and by `close_choice`: a
    waiter is released rather than left asleep on a panel no page is showing, and a question that was
    replaced is never answered by the one that replaced it.
    """
    global _choice
    asked = {
        "id": event.get("id"),
        "event": dict(event),
        "answer": None,
        "done": threading.Event(),
    }
    # Written and told in one step, under `_lock`: two questions arriving together on their own threads
    # would otherwise be recorded in one order and reach the pages in the other, and a page would be
    # left showing the question nobody is waiting for any more.
    with _lock:
        with _choice_lock:
            if _choice:
                _choice["done"].set()  # the question this one replaces: over, with no answer
            _choice = asked
        _send_all(json.dumps(asked["event"]))
    return asked


def wait_for_answer(asked: dict, timeout: float | None = None) -> str | None:
    """The label a page chose for *asked*, or None when the question ended without an answer.

    A timeout is the caller stopping, not the question ending: `close_choice` is what withdraws one,
    so a wait that is cancelled does not leave a panel up for a press that would go nowhere.
    """
    return asked["answer"] if asked["done"].wait(timeout) else None


def answer_choice(key, chosen) -> bool:
    """Take a page's answer when *key* is the question it is showing; False for any other.

    A question is answered once, and only while it is the pending one: an answer to a replaced or
    already-answered question is a page a moment behind, and must not decide what is being asked now
    -- the same rule a stale view follows (`_accepts_view`). False is the whole answer either way: a
    page is told its request was received, not what the server made of it.

    The other pages are told the question is over, by its id, and not what was answered: which option
    a hand chose is between that page and zrb, and the panel on the other screen only needs to go.
    """
    global _choice
    if not isinstance(chosen, str) or not chosen.strip():
        return False  # an answer is a label: a page that sends a blank or something else has not answered
    with _lock:
        with _choice_lock:
            if not _choice or _choice["event"].get("id") != key:
                return False
            asked, _choice = _choice, None  # answered, so no longer pending: a second answer is stale
        asked["answer"] = chosen
        asked["done"].set()
        _tell_pages_choice_over(key)
    return True


def close_choice(asked: dict | None = None) -> bool:
    """Withdraw a question -- *asked*, or whichever one is pending -- and release its waiter.

    A wait that is cancelled is a question nobody will read the answer to, and a panel left up for it
    is a press that goes nowhere; False when it was already over, answered or replaced. The pages are
    told the question is over, so a panel nobody is waiting on comes down as surely as an answered one.
    """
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
    """What a page that just connected has missed: the music, the model, a pose she is holding.

    The caller holds `_lock`, together with adding `client` to the pages that hear what comes
    next, because a pose (or a release) arriving between those two would be in neither — the page
    would come up free while she holds, or holding what she has already let go of.
    """
    # The words come first: a page gets the conversation it was not there for before it is told what she
    # is doing now, so the sheet opens complete rather than filling in behind a state that has moved on.
    if _transcript:
        client.put(json.dumps({"type": "history", "messages": list(_transcript)}))
    # And the question, while one is waiting for an answer: zrb is holding a turn open for that answer,
    # and a page that reloads mid-question has to paint the panel again rather than come back to a
    # question it never saw. Before the music and the model, because the question is what the page is
    # for at that moment. `pending_choice` takes `_choice_lock` under this one, which is the order every
    # writer keeps.
    choice = pending_choice()
    if choice:
        client.put(json.dumps(choice))
    # Whose her voice is, so a page that opens while another one has her does not read "voice off"
    # as though nobody did (review of #53): what it missed is that the voice is somewhere else, and
    # the row it paints says where. Read once, since the lock is taken for it.
    speaker = audio.outbound_owner()
    for message in (
        _music if _music["value"] else None,
        _model if chosen else None,
        _pose or None,
        {"type": "speaker", "page": speaker} if speaker else None,
    ):
        if message:
            client.put(json.dumps(message))
    # Only when there is something to reach, or something to be called: a page assumes nothing can
    # reach it, so with zrb's voice elsewhere and no name there is nothing to say -- the same rule
    # as the switches above. A page that connects after it moved here is told, so its first frame is
    # not three buttons that do nothing; one that connects after zrb named itself is told too, since
    # the row it writes the name in is on screen whatever the switches say.
    voice = voice_state()
    if voice["remote"] or voice["listening"] or voice["name"]:
        client.put(json.dumps(voice))
    # Only when she has moved a switch away from its default: a page assumes the defaults, so when
    # that is the truth there is nothing to tell it. The caller holds the lock, so this is the
    # dict, not a fresh read.
    if _autonomy != AUTONOMY_DEFAULTS:
        client.put(json.dumps({"type": "autonomy", "value": dict(_autonomy)}))


class Handler(BaseHTTPRequestHandler):
    def _allowed(self) -> bool:
        """Whether this request carries the token, when the server asks for one."""
        return auth.presented(
            self.headers, urllib.parse.urlparse(self.path).query, TOKEN
        )

    def _hand_over_the_cookie(self):
        """Trade a `?token=` for the cookie, and go where the link meant to go.

        The one thing a phone needs to do by hand: the address is typed once, with the token in
        it, and every request after that carries the cookie by itself -- the page fetches and its
        EventSource included, without a line of JavaScript asking.
        """
        target = auth.url_without_token(self.path)
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Set-Cookie", auth.cookie_header(TOKEN))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._allowed():
            return self.send_error(401, "this server wants its token")
        if auth.wants_a_cookie(self.path, TOKEN):
            return self._hand_over_the_cookie()
        path = urllib.parse.unquote(self.path.split("?")[0])
        if path == "/events":
            return self._stream()
        if path == "/models":  # the model names, for the page's default
            return self._json(sorted(models()))
        if path == "/model":
            return self._json(showing())
        if path == "/anims":
            return self._json({pool: sorted(names) for pool, names in anims().items()})
        if path == "/actions":
            return self._json(clips())
        if path == "/view":
            return self._json(_view)
        if path == "/posed":  # what the page made of a pose, for the tool that sent it
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            report = posed_report(query.get("nonce", [""])[0])
            if report is None:
                return self.send_error(404, "no page has answered that pose yet")
            return self._json(report)
        if path == "/music":
            return self._json(music_state())
        if path == "/autonomy":
            return self._json(autonomy_state())
        if path == "/audio/in":  # the page's microphone, on its way to zrb's dictation
            return self._relay_audio_to_zrb()
        if path == "/audio/out":  # what zrb said, on its way to that page
            return self._relay_speech_to_page()
        if path == "/text/in":  # what was typed on the page, on its way to zrb
            return self._relay_typed_to_zrb()
        if path == "/snapshot":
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
            return
        if path == "/frame":  # a camera this machine does not have: the page's own
            return self._page_frame()
        if path == "/frame/devices":  # the names the page last gave its cameras
            return self._json({"devices": page_cameras()})
        if path == "/":
            return self._send(
                (HERE / "face.html").read_bytes(), "text/html; charset=utf-8"
            )
        # What makes the page installable, and it is the page's own two files: the manifest names
        # her, and the icons are the pair it points at. A phone fetches the manifest with the cookie
        # the page was given (`crossorigin="use-credentials"` on the link), so a server with a token
        # still answers it -- a manifest behind a 401 is an icon nobody gets.
        if path == "/manifest.webmanifest":
            return self._send(MANIFEST_FILE.read_bytes(), "application/manifest+json")
        if path in ICON_FILES:
            return self._send(ICON_FILES[path].read_bytes(), "image/png")
        # Files are only ever looked up by name in the listings above, never joined from the URL.
        parts = path[1:].split("/")
        content_type = "application/octet-stream"
        if (
            len(parts) == 2
            and parts[0] == "js"
            and parts[1].endswith(".js")
            and NAME.fullmatch(parts[1][:-3])
        ):
            file = HERE / "js" / parts[1]  # the page's modules
            content_type = "text/javascript; charset=utf-8"
            if not file.is_file():
                file = None
        elif len(parts) == 1 and path.endswith(".vrm"):
            file = models().get(parts[0][: -len(".vrm")])
        elif len(parts) == 1 and path.endswith(".json"):
            file = model_notes().get(parts[0][: -len(".json")])
        elif len(parts) >= 3 and parts[0] == "anim" and path.endswith(".vrma"):
            file = (
                anims().get("/".join(parts[1:-1]), {}).get(parts[-1][: -len(".vrma")])
            )
        else:
            file = None
        if file is None:
            return self.send_error(404)
        # Her model is eighteen megabytes and her animations seven more, and without a validator a
        # browser has nothing to keep them by: every visit downloaded all of it again (Go, 2026-11-29).
        # Now the file is kept and asked about instead -- `no-cache` forbids using the copy without
        # the question, and the tag below is the answer, 304 with no body when nothing was written.
        fresh = self._validators(file)
        if self._still_fresh(file, fresh["ETag"]):
            return self._not_modified(fresh)
        if path.endswith(".vrm"):  # the one file big enough that a resume is worth asking for
            return self._send_model(file.read_bytes(), fresh)
        self._send(file.read_bytes(), content_type, fresh)

    def _length(self, limit: int) -> int | None:
        """The request body's length, or None after answering 400 (not a number, negative) or
        413 (over *limit*): never read(-1), which would wait for the client to hang up.
        """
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
        """Read and throw away a body that is being refused, so that the refusal arrives.

        A request closed with its body still in the socket's receive buffer is reset rather than
        ended, and Windows resets it under the response -- the page then sees a dead server instead
        of the 415 telling it to fix its rate (Windows CI, 2026-11-28). Bounded by *limit*, because
        a page that is being refused may be sending more than is worth reading to refuse it; a body
        past that budget is left unread, and its refusal may be reset rather than delivered, which
        is the price of not reading it.

        And under a timeout, because a page that announced a body and then went quiet must not hold
        the thread that is refusing it: a refused request is answered, not waited on (review of #37,
        2026-11-28).
        """
        saved = self.connection.gettimeout()
        self.connection.settimeout(DRAIN_TIMEOUT_SECONDS)
        try:
            if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
                self._drain_chunks(limit)
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return
            if size <= 0 or size > limit:
                return
            while size > 0:
                block = self.rfile.read(min(size, 65536))
                if not block:
                    return
                size -= len(block)
        except TimeoutError:
            # Half a request cannot be trusted to carry on, and the refusal is already owed.
            self.close_connection = True
        finally:
            try:
                self.connection.settimeout(saved)
            except OSError:  # the socket is gone; there is nothing left to put back
                pass

    def _drain_chunks(self, limit: int) -> None:
        """A chunked body thrown away, never reading more than *limit* in one piece.

        A chunk's size is the client's to declare, and `_chunks` reads a declared chunk whole: a
        refused page that declares four gigabytes would have the server hold four gigabytes to
        refuse it. So a chunk is discarded in pieces, and the budget ends the drain wherever it
        lands, leaving the rest unread (review of #37, 2026-11-28).
        """
        while limit > 0:
            line = self.rfile.readline(64)
            try:
                size = int(line.split(b";")[0].strip(), 16)
            except ValueError:
                return
            if size <= 0:
                return  # the last chunk, or a page that stopped saying anything at all
            while size > 0 and limit > 0:
                block = self.rfile.read(min(size, 65536, limit))
                if not block:
                    return
                size -= len(block)
                limit -= len(block)
            if size > 0:
                return  # the budget ran out mid-chunk, and what is left is not read
            self.rfile.read(2)  # the CRLF a chunk ends with, which is not audio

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

    def _validators(self, file: Path) -> dict[str, str]:
        """What a browser keeps a file by, and the rule that it must ask before using it.

        The tag is the file's size and the moment it was written: both change when a model or an
        animation is exported again, and neither changes when a page is merely reloaded -- which is
        the whole difference between a two-hundred-byte question and twenty-five megabytes of answer.
        """
        stat = file.stat()
        return {
            "ETag": f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"',
            "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
            "Cache-Control": "no-cache",  # kept, but never used without the question
        }

    def _still_fresh(self, file: Path, tag: str) -> bool:
        """Whether the one asking already holds this file.

        `If-None-Match` is what every browser that saw an `ETag` sends; the date is the fallback for
        one that only saw `Last-Modified`. A date carries no fractions, so it cannot tell a file
        written inside the second being asked about from one written before it -- and rather than
        call that second unchanged, the file is sent, which is only what it costs when the tag is
        missing (review of #41, 2026-11-29).
        """
        asked = (self.headers.get("If-None-Match") or "").strip()
        if asked:
            if asked == "*":
                return True
            return tag in [value.strip() for value in asked.split(",")]
        since = (self.headers.get("If-Modified-Since") or "").strip()
        if not since:
            return False
        try:
            when = parsedate_to_datetime(since)
        except (TypeError, ValueError):
            return False
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return int(file.stat().st_mtime) < int(when.timestamp())

    def _not_modified(self, extra: dict[str, str]) -> None:
        """The answer to a file that has not changed: no body, and the same tag to keep."""
        self.send_response(304)
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()

    def _send_model(self, body: bytes, extra: dict[str, str] | None = None):
        """Her model, or the rest of it when the page asks for a byte range.

        A phone whose screen went off drops the connection at whatever it had got — six of eighteen
        megabytes, measured 2026-11-21 — and the page comes back asking for the bytes after those
        rather than for the whole file again. The range is answered `206` with the size it belongs
        to, and the full answer says `Accept-Ranges` so a page knows the question can be asked.

        The tag and the rule to revalidate go on the whole answer only: a part is a page stitching a
        download back together, not something to put in a cache under the name of the whole file.
        """
        asked = asked_range(self.headers.get("Range"), len(body))
        if asked is None:
            return self._send(
                body, "application/octet-stream", {"Accept-Ranges": "bytes", **(extra or {})}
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
        """The request body as it arrives, however the caller measured it.

        A page streaming its microphone sends a chunked body and never says how long it is; a
        fallback that posts a frame at a time measures each one. Both arrive here, and neither is
        read with `read(-1)`, which would wait for the client to hang up before the first byte
        reached a reader.
        """
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
            yield from self._chunks()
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

    def _chunks(self):
        """The blocks of a chunked body, up to the one that ends it.

        `fetch(url, {body, duplex: "half"})` is what sends this: the page has no length to give
        while the microphone is open, and no way to end the request except by ending the body. A
        body that stops in the middle of a chunk is a page that went away, and ends the same way an
        ending does -- what arrived is kept, and nothing is waited for.
        """
        while True:
            line = self.rfile.readline(64)
            try:
                size = int(line.split(b";")[0].strip(), 16)
            except ValueError:
                return
            if size <= 0:
                return  # the last chunk, or a page that stopped saying anything at all
            block = self.rfile.read(size)
            if len(block) < size:
                return
            self.rfile.read(2)  # the CRLF a chunk ends with, which is not audio
            yield block

    def _write_frames(self, channel, rate: int, follows_rate: bool = False):
        """Write frames as they arrive, and a frame of silence when none does.

        Raw PCM has no comment syntax, so the answer to a quiet queue is silence rather than
        nothing: one frame of it, inaudible, which is also the only write that notices a page whose
        tab has gone. *follows_rate* ends the response when a sentence is made at a rate this
        stream is not at, because the headers are the only place a rate can say what it is -- and a
        channel that has been replaced ends it at once, since the page asks again as soon as this
        response ends, and waiting for that is waiting for the next sentence.
        """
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
        except OSError:  # the far end closed: nothing left to say, and nobody to say it to
            pass

    def do_POST(self):
        if not self._allowed():
            return self.send_error(401, "this server wants its token")
        if self.path == "/audio":  # the page's microphone, until it stops talking
            return self._take_audio()
        if self.path == "/say":  # what zrb's speech player made
            return self._take_speech()
        if self.path == "/voice":  # the page pressed its voice button
            return self._claim_voice()
        if self.path == "/text":  # one line typed on the page
            return self._take_text()
        if self.path.startswith("/snapshot?"):
            return self._snapshot()
        # The page's cameras, as the page names them: the page itself travels in the query.
        if self.path == "/frame/devices" or self.path.startswith("/frame/devices?"):
            return self._take_camera_names()
        if self.path.startswith("/frame?"):
            return self._frame()
        if self.path != "/event":
            return self.send_error(404)
        size = self._length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            event = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        if (
            isinstance(event, dict) and event.get("type") == "view"
        ):  # for zrb, not the other pages
            with _view_lock:
                newer = _accepts_view(event)
                if newer:
                    _take_view(event)
            if newer and not event.get("replay"):
                # A view that arrives after a newer one was seen says nothing at all, and a replay
                # is what the window holds rather than a look: neither has an answer to give.
                _answer_a_refused_look(bool(event.get("shy")))
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "music"
        ):  # `zrb-avatar music on|off|auto`
            try:
                choose_music(
                    event.get("value")
                )  # tells the pages itself, under the lock
            except ValueError as e:
                return self.send_error(400, str(e))
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "autonomy"
        ):  # hers: what she agrees to
            try:
                choose_autonomy(
                    event.get("value"), event.get("seconds")
                )  # tells the pages itself, and writes the file
            except ValueError as e:
                return self.send_error(400, str(e))
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "model"
        ):  # remembered; only a model we have
            try:
                choose_model(
                    event.get("value")
                )  # tells the pages itself, and writes the file
            except ValueError as e:
                return self.send_error(400, str(e))
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "voice"
        ):  # zrb: whether its voice is this server's, and what it calls itself
            _voice["remote"] = bool(event.get("remote"))
            name = event.get("name")
            _voice["name"] = name.strip() if isinstance(name, str) else ""
            _tell_pages_voice()
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "choice"
        ):  # zrb: the question to put on the pages, and the wait for its answer
            if not isinstance(event.get("id"), str) or not event["id"]:
                # An answer is matched by this id and nothing else, so a question without one could
                # never be taken: refused here rather than left on a page to answer into nothing.
                return self.send_error(400, "a question is answered by its id")
            ask_choice(event)
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "answer"
        ):  # a page: the option it chose, for the question it is showing
            answer_choice(event.get("id"), event.get("choice"))
            # Answered whether it was taken or not, and never relayed: a page a moment behind is not a
            # fault to report, and another page has nothing to do with an answer that was not its own.
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "posed"
        ):  # a page: the pose it took, for the caller that is waiting on it
            if not remember_posed(event):
                return self.send_error(400, "a posed report is found by its nonce")
            # Not relayed: this answers one caller, and another page has nothing to do with it.
            self.send_response(204)
            self.end_headers()
            return
        if (
            isinstance(event, dict) and event.get("type") == "message"
        ):  # zrb: one turn of the conversation, for the page's history
            role, text = event.get("role"), event.get("text")
            if role not in ("user", "assistant") or not isinstance(text, str):
                return self.send_error(400, "a message is a role and its text")
            if not text.strip():  # a turn with no words says nothing to a page
                self.send_response(204)
                self.end_headers()
                return
            turn = {"type": "message", "role": role, "text": text}
            with _lock:
                # A turn that ends twice is one answer: a blocking Stop hook re-runs the agent, so the first
                # words are a draft and the later ones replace them. Two assistant turns with no prompt
                # between them can only be that, and the pages are handed the whole list rather than a line
                # to insert -- a page that missed the first answer would otherwise end up holding both.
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
            self.send_response(204)
            self.end_headers()
            return
        message = json.dumps(
            event
        )  # re-dumped so it is one line, as an SSE data field must be
        with _lock:
            if (
                isinstance(event, dict) and event.get("type") == "pose"
            ):  # a held pose outlives a reload
                _pose.clear()  # a timed pose, like a release, replaces whatever was being held
                if event.get("hold") or event.get("seconds") == 0:
                    _pose.update(event)
            _send_all(message)
        self.send_response(204)
        self.end_headers()

    def _snapshot(self):
        """A page's answer to a snapshot request: {"image": "data:image/png;base64,...",
        "about": {...}}. Only for an id that is being waited for."""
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
                # Which avatar is *meant* to be showing, so zrb can tell a picture of the
                # one that is still loading from the one it asked for.
                "chosen": chosen_model(),
            }
            waiting["done"].set()
        self.send_response(204)
        self.end_headers()

    def _page_frame(self):
        """One photo from the page's camera, as the page itself sees it.

        A refusal is a status rather than an empty body: the page said a sentence -- it was not
        allowed the camera, the camera is held by another app -- and the reason phrase is where
        that sentence reaches zrb, which repeats it. An empty photo with no sentence would be a
        failure the user cannot act on.
        """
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
        """A page's answer to a frame request: {"image": "data:image/jpeg;base64,..."} or
        {"refusal": "the browser would not give me the camera"}. Only for an id asked for."""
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
        else:  # one sentence per page: a refusal is that page's answer, not the conversation's
            waiting["refusals"].append(
                refusal or "the page sent no photo and no reason"
            )
        self.send_response(204)
        self.end_headers()

    def _take_camera_names(self):
        """The names a page gives its cameras: labels, by the id the page goes by.

        A page labels a camera only once it has been allowed one, so this is a report and not a
        discovery, and the last report from that page is the whole truth about it: a page allowed
        nothing knows nothing. Kept per page because a name belongs to the page that gave it --
        `take_frame` asks that page, and only that page, when zrb names one.
        """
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
        self.send_response(204)
        self.end_headers()

    def _take_audio(self):
        """The page's microphone: one long request, its blocks handed to zrb as they arrive.

        The format is refused rather than accepted and mistranscribed: audio at another rate is
        noise to every speech-to-text backend, and a request that says so is a page to fix, not a
        transcript to read.
        """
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
        self.send_response(204)
        self.end_headers()

    def _take_speech(self):
        """What zrb's speech player made, with the rate it was made at in the header."""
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
        self.send_response(204)
        self.end_headers()

    def _read_exactly(self, size: int) -> bytes | None:
        """Exactly *size* bytes, or None when the body stopped short of what it declared.

        A request that says one length and sends less is a page that went away in the middle of a
        line. Half a message is not a message: putting the part that arrived to zrb would hand the
        chat a truncated sentence as though it had been typed whole.
        """
        body = b""
        while len(body) < size:
            block = self.rfile.read(size - len(body))
            if not block:
                return None
            body += block
        return body

    def _take_text(self):
        """One line typed on the page, for zrb's next turn.

        A typed line is measured, not streamed: the page knows what it sent, and a body that says
        otherwise is refused rather than read until the client hangs up. UTF-8 only — a line that is
        not is a page to fix, not a message to guess at.

        Refused with a 503 when nobody holds ``/text/in``: a page told its line arrived is worse off
        than one that keeps it, because the words are still in the box to send again.
        """
        size = self._length(typed.MAX_BODY_BYTES)
        if size is None:
            return
        body = self._read_exactly(size)
        if body is None:
            return self.send_error(400, "the typed line stopped short")
        try:
            line = body.decode("utf-8")
        except UnicodeDecodeError:
            return self.send_error(400, "a typed line is UTF-8")
        if not typed.reader_attached():
            # Nobody holds /text/in: zrb without the reader in it, or a chat that is not running. Said
            # rather than queued, because a page told its line arrived is worse off than one that keeps
            # it -- the box puts the words back and Enter sends them again once something is reading.
            return self.send_error(503, "nothing is reading this page's text box")
        try:
            accepted = typed.put_line(line)
        except typed.ChannelFull:
            return self.send_error(503, "the chat is not taking typed lines")
        if not accepted:
            return self.send_error(400, "nothing was typed")
        self.send_response(204)
        self.end_headers()

    def _relay_audio_to_zrb(self):
        """The page's microphone, as one long response of raw frames.

        One reader at a time is the point: two would halve the audio between them and neither
        would transcribe a sentence. Taking the channel first is what makes this reader the one —
        a reader that has gone is replaced here rather than left holding the next block.

        Arriving and leaving are also what tells the pages whether a press on their microphone would
        be heard: this is the moment zrb starts reading, and the end of the route is the moment it
        stops. A page offers the button on that, and no word from zrb has to say it.
        """
        channel = audio.start_reading("in")
        _tell_pages_voice()  # zrb is reading: a page's microphone now has somewhere to go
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
            _tell_pages_voice()  # whatever ended the route, nothing is reading now

    def _claim_voice(self):
        """The page pressed its voice button: her voice is this page's, or not any more.

        A request of its own rather than the stream, because the stream is asked for again whenever
        it ends -- a rate change, a woken screen, a page that was displaced -- and asking must not
        take her back from the hand that just pressed (review of #53). So a press claims, a press off
        lets go, and a page that merely reloads does neither: it hears her when somebody presses, not
        when it loads (Go, 2026-12-06).

        Only a page that is here can claim. The id decides whose stream is served and whose is
        ended, and an id with nothing behind it would be a name held for a caller that invented it.
        """
        asked = self._claim_request()
        if asked is None:
            return
        page, on = asked
        if not _is_page_here(page):
            return self.send_error(
                503,
                _status_reason("a page holds an event stream before it can press for her voice"),
            )
        if not _key_matches(page, self.headers.get("X-Page-Key", "")):
            # An id is a name the page chose; the key is the proof that this is the page holding it.
            return self.send_error(
                403,
                _status_reason("a claim carries the key its page's own stream was opened with"),
            )
        if on:
            audio.claim_outbound(page)
        else:
            audio.release_outbound(page)  # False when it was not this page's: nothing to tell
        _tell_pages_speaker()  # the page that lost her -- or every page, if she was let go
        self.send_response(204)
        self.end_headers()

    def _claim_request(self) -> tuple[str, bool] | None:
        """The page and direction a claim asked for, or None when the request said nothing usable."""
        size = self._length(MAX_EVENT_BYTES)
        if size is None:
            return None
        try:
            claim = json.loads(self.rfile.read(size))
        except ValueError:
            self.send_error(400, _status_reason("a claim is JSON"))
            return None
        page = claim.get("page") if isinstance(claim, dict) else None
        if not isinstance(page, str) or not page:
            self.send_error(400, _status_reason("a claim names the page that pressed"))
            return None
        return page, claim.get("on", True) is not False

    def _relay_speech_to_page(self):
        """What zrb said, as one long response of raw frames, at the rate the headers name.

        Only the page that holds her voice is served: one page plays her at a time
        (`audio.claim_outbound`), and the claim is a press of that page's voice button rather than
        the opening of this stream. A page whose stream ends asks again at once -- that is the one
        thing its pump otherwise does -- so a stream that could take her would hand her straight
        back to the page whose voice a hand had just taken away. The page that lost her is told
        instead (`_tell_pages_speaker`), and its row says where her voice went.

        The channel and the rate are taken in one step, because the page configures itself from that
        header: a sentence made at another rate ends the stream, and a rate read separately from the
        channel it belongs to is a sentence played wrong. The rate change does not move her voice --
        the page that had it asks again and is served -- so `_tell_pages_speaker` finds nothing to
        say about it.

        A request from a page that holds no event stream is refused rather than served: an id nothing
        behind it owns would be a queue held for a name a caller invented, and disowning is only safe
        when the id names somebody. A page that is refused asks again a second later, which is also
        how a reload races its own event stream.
        """
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        page = query.get("page", [""])[0]  # the name this page gave at /events?page=<id>
        if not _is_page_here(page):
            # The id comes from the caller and decides where her voice goes: only a page that is here
            # -- one holding an event stream -- can be given it, or taken from it (review of #52).
            return self.send_error(
                503,
                _status_reason("a page holds an event stream before it can hear her voice"),
            )
        if not _key_matches(page, self.headers.get("X-Page-Key", "")):
            # And only the page that opened that stream may be served through it (review of #53).
            return self.send_error(
                403,
                _status_reason("a stream carries the key its page's own event stream was opened with"),
            )
        stream = audio.start_reading_outbound(page)
        if stream is None:
            # Asking is not taking (review of #53): a page that is here but does not hold her voice
            # is answered rather than served, and the `speaker` event names the page that does.
            return self.send_error(409, _status_reason("voice elsewhere"))
        channel, rate = stream
        _tell_pages_speaker()  # whoever had her a moment ago is told, and stops asking
        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/L16")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Sample-Rate", str(rate))
            self.send_header("X-Sample-Width", str(audio.SAMPLE_WIDTH))
            self.send_header("X-Channels", str(audio.CHANNELS))
            self.end_headers()
            self._write_frames(channel, rate, follows_rate=True)
        finally:
            audio.end_reading_outbound(page, channel)
            _tell_pages_speaker()  # let go when this stream was the one holding it, else unchanged

    def _relay_typed_to_zrb(self):
        """What was typed on the page, as one long response of newline-framed UTF-8 lines.

        One reader at a time, as the microphone has one: two readers would take different lines of
        one message and neither would read it whole. A quiet route writes a blank line rather than
        nothing, which is the write that notices a reader that has gone, and a blank line is not a
        line: the reader on the other side skips it.
        """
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
                    # A newer reader has it, or this one has gone. Either way a line already taken
                    # goes back rather than out with the response: a reconnect is not a reason to
                    # lose what was said into it.
                    typed.unsend(line)
                    return
                self.wfile.write(line.encode() + b"\n")
                self.wfile.flush()
        except OSError:  # the far end closed: nothing left to say, and nobody to say it to
            typed.unsend(line)  # the write that failed carried a line with it
        finally:
            typed.stop_reading(channel)  # zrb has stopped listening, and the box is told so

    def _stream(self):
        client: queue.Queue = queue.Queue()
        # The page says which model it shows (/events?model=<name>), for GET /model. A page that
        # named one asked for it -- `zrb-avatar <model>` opens the window with it -- so the remembered
        # model is replayed only to a page that did not ask. Otherwise the page loads what it was
        # told and is switched a moment later to what was remembered, and the argument is lost.
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        shows = query.get("model", [""])[0]
        # And which page it is (/events?page=<id>, the same id its camera report carries), so a photo
        # can be asked of the page that named the camera rather than of every page in the room.
        page = query.get("page", [""])[0]
        chosen = None if shows else chosen_model()
        # The key a reconnecting page sends back: a page that lost its stream rejoins the id it
        # already has, and presenting its key is what says the name is still its own.
        asked = query.get("key", [""])[0]
        key = ""  # this stream's secret, and what a page that rejoins its own id keeps using
        # What it missed, and joining the pages that hear what comes next, are one step: a held pose
        # (or a release) arriving between them would be in neither, and a reload would stand her up
        # in the middle of a thought — or bring back a posture she had already let go of.
        with _lock:
            if page:
                key = _join_page(page, asked)
        if page and key is None:
            # Somebody else already holds that name (review of #53).
            return self.send_error(
                403,
                _status_reason(
                    "that page id is held by a live stream, and rejoining it needs that stream's key"
                ),
            )
        with _lock:
            _clients.add(client)
            if page:
                _page_ids[client] = page
                # Before the replay, because the page has to hold this key before it can press for
                # her voice, and the replay is the first thing it reads.
                _page_keys[client] = key
                client.put(json.dumps({"type": "page-key", "key": key}))
            if shows:
                _showing[client] = shows
            _replay(client, chosen)
        try:
            # The stream is opened after the page joins, not before. Headers are the moment a page
            # believes it can be told, so a turn posted in the gap between opening the stream and
            # joining the pages went to the listeners that were already there, and this one missed
            # the words said while it connected. A slow machine widens that gap — macOS CI found it.
            #
            # Inside this `try`, because the page is a page from the line above: one that reloads in
            # the middle of these writes has to leave the registries as surely as one that goes away
            # later, or its queue is fed forever and its cameras are never forgotten (review of #37).
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            if key:
                # The same secret the first event carries, for a client that can read a header. A page
                # cannot: an `EventSource` exposes no response headers, which is why it also arrives as
                # an event. Either way it is handed to this one stream's reader and to nobody else.
                self.send_header("X-Page-Key", key)
            self.end_headers()
            while True:
                try:
                    line = f"data: {client.get(timeout=15)}\n\n"
                except queue.Empty:
                    line = ": ping\n\n"  # notices a closed page
                self.wfile.write(line.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            let_go = False
            with _lock:
                _clients.discard(client)
                _showing.pop(client, None)
                page = _page_ids.pop(client, None)
                _page_keys.pop(client, None)
                # A stream that reconnects carries the same id, so a page is only gone when no
                # stream of its own is still open.
                gone = page is not None and page not in _page_ids.values()
            if page is not None and gone:
                forget_page_cameras(page)  # its cameras went with it
                # And her voice, if this page was the one holding it: a tab that closed is not a
                # page that pressed off, but neither is it a page anybody can hear her through.
                let_go = audio.release_outbound(page)
            if let_go:
                _tell_pages_speaker()  # nobody has her voice now, said outside `_lock`

    def log_message(self, format, *args):
        pass


def serve(host: str, port: int) -> ThreadingHTTPServer:
    load_autonomy()  # what she agreed to, from the last run
    load_model()  # the model she chose last, from the same run
    try:
        notes = seed_anims()  # the shipped clips, into the folder you edit
    except OSError as e:  # a home that cannot be written must not stop her from starting
        print(f"animations: left where they were ({e})")
    else:
        for note in notes:
            print(f"animations: {note}")
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    host = env_get("HOST", "127.0.0.1")
    # Before anything is served: a bind the tailnet can reach is refused unless a token guards
    # it. There is no flag that talks this out of it -- see auth.refuse_insecure_bind.
    auth.refuse_insecure_bind(host, TOKEN, env_name("TOKEN"))
    # Quad digits, easy to say and to type; nothing is registered to it. It only has to
    # stay clear of zrb's web port (21213) and the board's 8765 -- and it is a default,
    # not a decision: ZRB_AVATAR_PORT moves it, with ZRB_AVATAR_URL to match.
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
