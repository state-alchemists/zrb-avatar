"""What she may do unasked, and which cover answers a look."""

from __future__ import annotations

AUTONOMY = ("dance", "blush", "emotion", "greeting", "cover")

# Only `dance` starts off: the others trigger on something the user did, while
# `dance` follows the media watcher, which cannot tell a song from a talk.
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
