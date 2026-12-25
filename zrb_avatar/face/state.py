"""Every value a page can change, and the lock that guards it.

Lock ordering (left is always taken before right):

    music_lock, autonomy_lock, model_lock, render_lock -> lock -> choice_lock

`view_lock` is independent and is released before it takes `lock`. The paths and
the token live here because tests and deployments override them at runtime.
"""

from __future__ import annotations

import queue
import threading

from zrb_avatar import cameras, config
from zrb_avatar.face.policy import AUTONOMY_DEFAULTS

# Overridable at runtime: tests point them into a temporary folder, and a
# deployment may change the token while the process runs.
MODEL_DIRS = config.MODEL_DIRS
MODEL_FILE = config.MODEL_FILE
ANIM_HOME = config.ANIM_HOME
ANIM_DIRS = config.ANIM_DIRS
TEMPLATE_FILE = config.TEMPLATE_FILE
AUTONOMY_FILE = config.AUTONOMY_FILE
RENDER_FILE = config.RENDER_FILE
TRANSCRIPT_TURNS = config.TRANSCRIPT_TURNS
TRANSCRIPT_CALLS_PER_TURN = config.TRANSCRIPT_CALLS_PER_TURN
TOKEN = config.TOKEN
REFLEX = config.REFLEX

clients: set[queue.Queue] = set()
lock = threading.Lock()
music_lock = threading.Lock()
autonomy_lock = threading.Lock()
model_lock = threading.Lock()
render_lock = threading.Lock()
view_lock = threading.Lock()
choice_lock = threading.Lock()

music: dict = {"type": "music", "value": False}
system: dict = {"playing": False}
music_choice: bool | None = None

model: dict = {"type": "model", "value": None}

# How often the page draws her: frames a second while she idles, while she speaks or acts, and the
# pixel-ratio cap she is drawn at. Empty means every value is its default, which is also what an
# untouched install holds.
render: dict = {"type": "render", "value": {}}
showing: dict[queue.Queue, str] = {}
page_ids: dict[queue.Queue, str] = {}

view: dict = {"n": 0}
pose: dict = {}
posed: dict[str, dict] = {}

autonomy: dict = dict(AUTONOMY_DEFAULTS)
autonomy_for: dict[str, tuple[bool, float]] = {}

snapshots: dict[str, dict] = {}
frames: dict[str, dict] = {}
camera_registry = cameras.CameraRegistry()

# How zrb listens, as its plugin says: `hands_free` (the page listens on its own), `on_demand`
# (a tap sends `talk`, the command that starts a recording) or `off`. Empty from a zrb too old to say, and
# then the page's button follows whether zrb is reading the microphone, as it always did.
# `ptt`, which only an unreleased zrb reported, is left out on purpose: that zrb's command only
# toggles, and a page sending it `start` and `stop` could start a recording with a late stop.
VOICE_MODES = ("hands_free", "on_demand", "off")
voice: dict = {"remote": False, "name": "", "mode": "", "talk": "", "said": None}
speaker: dict = {"said": None}
transcript: list[dict] = []
choice: dict | None = None
# What a page answered, by question id. The record above is the wait, and it is gone the
# moment the press releases it; the asker is another process that reads the answer back
# afterwards (`GET /choice?id=...`), so the label has to outlive the wait a little.
choice_answers: dict[str, str] = {}
