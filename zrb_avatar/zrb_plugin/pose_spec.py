"""Pose vocabulary contracts (mirroring `js/pose_vocab.js`) and page-receipt formatting."""

from __future__ import annotations

import time
import urllib.parse

from zrb_avatar import client

# What AvatarPose takes; the page (js/pose_vocab.js) knows the same names.
POSE_HANDS = (
    "chest",
    "belly",
    "hips",
    "chin",
    "cheek",
    "mouth",
    "head",
    "hip",
    "forward",
    "up",
    "wave",
    "wide",
    "temple",
    "forehead",
    "ear",
    "shoulder",
    "waist",
    "thigh",
    "back",
)
POSE_HEAD = ("down", "up", "left", "right", "tilt-left", "tilt-right", "away")
POSE_BODY = ("lean-forward", "lean-back", "stand-tall", "hunch")
POSE_FINGERS = ("open", "relaxed", "fist", "point", "peace", "thumbs-up", "ok")
POSE_PALMS = ("front", "back", "in", "out", "up", "down")
POSE_GESTURES = (
    "wave",
    "bow",
    "nod",
    "shake",
    "shrug",
    "explain",
    "think",
    "shy",
    "offer",
    "self",
    "peace",
    "thumbs-up",
    "cheer",
    "stretch",
    "clap",
    "point",
    "salute",
    "facepalm",
    "heart",
    "listen",
    "mouth-cover",
)
POSE_RANGES = (
    "wrist [bend, twist]: bend -70 (back) to 80 (toward the palm), twist -90 to 90",
    "elbow 0 (straight) to 150 (fully bent)",
    "arm [raise, forward]: raise 0 (hanging) to 90 (out to the side) to 180 (overhead), "
    "forward -60 (behind) to 120 (toward the front)",
    "shoulder shrug -15 (down) to 30 (up)",
    "spine [bend, turn, side]: bend -30 (back) to 60 (forward), turn -45 to 45, side -30 to 30",
    "neck [nod, turn, tilt]: nod -40 to 50, turn -70 to 70, tilt -40 to 40",
    "leg [forward, out]: forward -40 (behind) to 120 (thigh raised), out -20 to 80",
    "knee 0 (straight) to 150 (bent)",
    "ankle -40 (toes up) to 60 (toes pointed)",
    "toe 0 (flat) to 60 (curled)",
)
Angles = list[float] | None

POSE_AXES = {
    "leftArm": ("raise", "forward"),
    "rightArm": ("raise", "forward"),
    "leftWrist": ("bend", "twist"),
    "rightWrist": ("bend", "twist"),
    "spine": ("bend", "turn", "side"),
    "chest": ("bend", "turn", "side"),
    "neck": ("nod", "turn", "tilt"),
    "leftLeg": ("forward", "out"),
    "rightLeg": ("forward", "out"),
}


def _spaced(name: str) -> str:
    """`rightHand` as `right hand`: a field's name said as words."""
    return "".join(f" {c.lower()}" if c.isupper() else c for c in name)


def describe_took(took: dict) -> str:
    """A page's account of a pose, in the pose's own words."""
    parts = []
    gesture = took.get("gesture")
    if isinstance(gesture, str) and gesture:
        parts.append(f"gesture {gesture}")
    for name, value in took.items():
        if name in ("gesture", "seconds", "amount", "placed", "model"):
            continue
        label = _spaced(name)
        axes = POSE_AXES.get(name)
        if isinstance(value, (list, tuple)):
            numbers = [v for v in value if isinstance(v, (int, float))]
            if axes and len(numbers) == len(axes) == len(value):
                parts.append(
                    f"{label} " + ", ".join(f"{a} {n:g}" for a, n in zip(axes, numbers, strict=True))
                )
            else:
                parts.append(
                    f"{label} {[round(v, 2) if isinstance(v, (int, float)) else v for v in value]}"
                )
        else:
            parts.append(f"{label} {value}")
    placed = took.get("placed")
    if isinstance(placed, list) and placed:
        parts.append(
            ("hands" if len(placed) > 1 else "hand")
            + f" placed by IK on {', '.join(str(p) for p in placed)}"
        )
    seconds = took.get("seconds")
    if isinstance(seconds, (int, float)):
        parts.append(f"for {seconds:g} s" if seconds else "until AvatarRest")
    model = took.get("model")
    if isinstance(model, str) and model:
        parts.append(f"on {model}")
    return "; ".join(parts) or "the pose as given"


def what_the_page_took(nonce: str, timeout: float = 0.3, ask_fn=None) -> str:
    """Poll `/posed?nonce=...` briefly and format what the page actually applied."""
    query = client.ask if ask_fn is None else ask_fn
    end = time.monotonic() + timeout
    while True:
        took = query(f"posed?nonce={urllib.parse.quote(nonce)}", timeout=0.2)
        if isinstance(took, dict):
            return " The page took " + describe_took(took) + "."
        if time.monotonic() >= end:
            return f" No page answered within {timeout:g} s, so this may have reached nobody."
        time.sleep(0.02)
