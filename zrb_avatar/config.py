"""Shared configuration, environment-variable helpers, and filesystem paths.

Zero runtime dependencies outside the Python standard library so both the
standalone server and the CLI can import this without pulling in HTTP handlers
or zrb.
"""

from __future__ import annotations

import os
from pathlib import Path

# zrb spells its own settings <ENV_PREFIX>_*, and reads that prefix from the bare
# `_ZRB_ENV_PREFIX` -- the bootstrap key in zrb's config, deliberately unprefixed so it
# cannot depend on itself. Reading the same variable is what lets a white-labeled zrb
# (one whose prefix is not ZRB) point this server at its own settings, and the server
# still never imports zrb.
PREFIX_VAR = "_ZRB_ENV_PREFIX"
DEFAULT_PREFIX = "ZRB"


def prefix() -> str:
    """The prefix zrb is running under: the bare `_ZRB_ENV_PREFIX`, else `ZRB`."""
    return os.getenv(PREFIX_VAR) or DEFAULT_PREFIX


def env_name(setting: str, env_prefix: str | None = None) -> str:
    """The variable that holds an avatar setting: `HOME` -> `ZRB_AVATAR_HOME`."""
    return f"{env_prefix or prefix()}_AVATAR_{setting}"


def env_get(setting: str, default: str = "", env_prefix: str | None = None) -> str:
    """An avatar setting's value, spelled with the prefix zrb is running under."""
    return os.getenv(env_name(setting, env_prefix), default)


def env_flag(variable: str) -> bool:
    """Whether an env var says yes. Unset, empty, or a word that means no all say no."""
    return os.getenv(variable, "").strip().lower() not in ("", "0", "off", "no", "false")


HERE = Path(__file__).parent
HOME = Path(os.path.expanduser(env_get("HOME", "~/.zrb/avatar")))


def search_dirs(variable: str, sub: str, *bundled: Path, home: Path = HOME) -> list[Path]:
    """Build search directory list: env overrides first, then home subfolder, then bundled."""
    listed = [
        Path(os.path.expanduser(p))
        for p in os.getenv(variable, "").split(os.pathsep)
        if p
    ]
    return [*listed, home / sub, *bundled]


MODEL_DIRS = search_dirs(env_name("MODELS"), "models")
ANIM_DIRS = search_dirs(env_name("ANIMS"), "anim", HERE / "anim")

MANIFEST_FILE = HERE / "manifest.webmanifest"
ICON_FILES = {f"/icon-{size}.png": HERE / f"icon-{size}.png" for size in (192, 512)}

AUTONOMY_FILE = HOME / "autonomy.json"
MODEL_FILE = HOME / "model"
RENDER_FILE = HOME / "render.json"
ANIM_HOME = HOME / "anim"
TEMPLATE_FILE = ANIM_HOME / ".template.json"
SHIPPED_ANIMS = HERE / "anim"

TOKEN = env_get("TOKEN")
REFLEX = env_flag(env_name("REFLEX"))

# Request & state limits.
MAX_EVENT_BYTES = 65536
DRAIN_TIMEOUT_SECONDS = 2.0
# The sheet keeps the last turns whole, and only the tail of each turn's calls: an entry cap
# gave the whole sheet to the turn that ran thirty tools, and the call that pushed it over
# the cap was the one it deleted first.
TRANSCRIPT_TURNS = 100
TRANSCRIPT_CALLS_PER_TURN = 5
MAX_SNAPSHOT_BYTES = 16_000_000
SNAPSHOT_SECONDS = 6.0
SNAPSHOT_INSIST_SECONDS = 2.0
MAX_FRAME_BYTES = 24_000_000
FRAME_SECONDS = 12.0
POSED_KEPT = 3
# Answers kept by question id: the asker reads one back after the press, and a question or two
# behind it may still be in flight. Small on purpose -- it is a mailbox, not a log.
CHOICE_ANSWERS_KEPT = 8
