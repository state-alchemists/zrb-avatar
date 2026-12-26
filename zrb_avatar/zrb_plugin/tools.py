"""The eleven auto-approved `Avatar*` LLM tools exposed to zrb."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Annotated

from pydantic import Field

from zrb_avatar import assets, client
from zrb_avatar.zrb_plugin.compat import BinaryContent, create_image_tool_return
from zrb_avatar.zrb_plugin.pose_spec import (
    POSE_BODY,
    POSE_FINGERS,
    POSE_GESTURES,
    POSE_HANDS,
    POSE_HEAD,
    POSE_PALMS,
    POSE_RANGES,
    Angles,
    what_the_page_took,
)
from zrb_avatar.zrb_plugin.sensing import _ambient_line

# What AvatarBlink takes; the page (js/expression.js) knows the same names.
BLINK_EYES = ("both", "left", "right")
BLINK_SECONDS = (0.08, 2.0)

# What AvatarFace takes; the page (js/expression.js) knows the same names and the same strengths.
FACES = (
    "happy",
    "sad",
    "angry",
    "surprised",
    "relaxed",
    "pout",
    "smirk",
    "worried",
    "delighted",
    "sleepy",
)
FACE_STRENGTHS = {"soft": 0.5, "normal": 1.0, "strong": 1.5}

MODEL_WAIT_SECONDS = 5.0  # how long AvatarModel waits for the windows to catch up


def AvatarStatus() -> str:
    """What the face reports now: who is at the desk and how that was decided, where the window's
    camera was last turned, which avatar is showing, whether music plays. The same line opens every
    turn; this is for asking again mid-turn."""
    return _ambient_line()


def AvatarListActions() -> str:
    """List the body animations you can play on your avatar with AvatarAction, by pool: each one's
    name, what it looks like and when it fits, and how long it takes. The list is read now, so it
    includes animations the user added since this chat started."""
    found = assets.list_clips()
    if not found:
        return "No animations are installed."
    lines = [
        "Pass AvatarAction the name as listed: an action by its name (wave, greetings/hi), any other clip "
        "by pool/name (thinking/idea). The non-action pools also play by themselves: idle when nothing "
        "happens, thinking/tool/attention/speaking in those states, dance while music plays."
    ]
    pool, names = None, assets.playable_clips()
    for clip in found:
        if clip["pool"] != pool:
            pool = clip["pool"]
            lines.append(f"\n{pool}:")
        lines.append(
            f"- {assets.short_name(clip, names)} ({clip['seconds']} s): {clip['description'] or 'no description'}"
        )
    return "\n".join(lines)


def AvatarAction(
    name: Annotated[
        str,
        Field(
            description="Animation to play once, by a name AvatarListActions lists: an action by its short name (wave, greetings/hi), any other clip by pool/name (thinking/idea)."
        ),
    ],
) -> str:
    """Play a body animation once, as a gesture alongside your words (a wave, a nod, a thumbs-up, a
    laugh), then you go back to what you were doing. Sparingly, when it fits the moment;
    AvatarListActions has them all, with what each looks like.
    """
    found = assets.playable_clips()
    if name not in found:
        actions = [
            n for n, c in found.items() if c["pool"] == "actions" and "/" not in n
        ]
        return f"No such animation. Actions: {', '.join(actions) or 'none'}. AvatarListActions lists them all, by pool."
    clip = found[name]
    client.send({"type": "action", "value": f"{clip['pool']}/{clip['name']}"})
    return f"Playing {name} ({clip['seconds']} s)."


def _to_camel(name: str) -> str:
    parts = name.split("_")
    return parts[0] + "".join(part.title() for part in parts[1:])


def AvatarPose(
    gesture: Annotated[
        str,
        Field(
            description="Gesture preset: wave, bow, nod, shake, shrug, explain, think, shy, offer, self, peace, thumbs-up, cheer, stretch, clap, point, salute, facepalm, heart, listen, mouth-cover; empty for no gesture, and any field you name overrides that part of it."
        ),
    ] = "",
    left_hand: Annotated[
        str,
        Field(
            description="Left hand target: chest, belly, hips, chin, cheek, mouth, head, hip, forward, up, wave, wide, temple, forehead, ear, shoulder, waist, thigh, back; a hand aimed at her head stops at its surface; empty leaves it to the animation."
        ),
    ] = "",
    right_hand: Annotated[
        str,
        Field(
            description="Right hand target: chest, belly, hips, chin, cheek, mouth, head, hip, forward, up, wave, wide, temple, forehead, ear, shoulder, waist, thigh, back; a hand aimed at her head stops at its surface; empty leaves it to the animation."
        ),
    ] = "",
    head: Annotated[
        str | list[float],
        Field(
            description="Head pose: down, up, left, right, tilt-left, tilt-right, away; or [nod, turn, tilt] in degrees (nod -40 to 50, turn -70 to 70, tilt -40 to 40); empty leaves it to the animation."
        ),
    ] = "",
    body: Annotated[
        str,
        Field(
            description="Body lean: lean-forward, lean-back, stand-tall, hunch; empty leaves it to the animation."
        ),
    ] = "",
    left_fingers: Annotated[
        str | list[float],
        Field(
            description="Left-hand fingers: open, relaxed, fist, point, peace, thumbs-up, ok; or five curls 0 (straight) to 1 (curled), thumb to little finger; empty keeps the hand target's own curl, or the animation's."
        ),
    ] = "",
    right_fingers: Annotated[
        str | list[float],
        Field(
            description="Right-hand fingers: open, relaxed, fist, point, peace, thumbs-up, ok; or five curls 0 (straight) to 1 (curled), thumb to little finger; empty keeps the hand target's own curl, or the animation's."
        ),
    ] = "",
    left_palm: Annotated[
        str,
        Field(
            description="Which way her left palm faces: front, back, in, out, up, down; empty keeps the palm the hand target comes with, or the animation's."
        ),
    ] = "",
    right_palm: Annotated[
        str,
        Field(
            description="Which way her right palm faces: front, back, in, out, up, down; empty keeps the palm the hand target comes with, or the animation's."
        ),
    ] = "",
    left_wrist: Annotated[
        Angles,
        Field(
            description="Left wrist [bend, twist] in degrees: bend -70 (back) to 80 (toward the palm), twist -90 to 90; empty leaves it to the animation."
        ),
    ] = None,
    right_wrist: Annotated[
        Angles,
        Field(
            description="Right wrist [bend, twist] in degrees: bend -70 (back) to 80 (toward the palm), twist -90 to 90; empty leaves it to the animation."
        ),
    ] = None,
    left_elbow: Annotated[
        float | None,
        Field(
            description="Left elbow in degrees: 0 (straight) to 150 (fully bent); empty leaves it to the animation."
        ),
    ] = None,
    right_elbow: Annotated[
        float | None,
        Field(
            description="Right elbow in degrees: 0 (straight) to 150 (fully bent); empty leaves it to the animation."
        ),
    ] = None,
    left_arm: Annotated[
        Angles,
        Field(
            description="Left upper arm [raise, forward] in degrees: raise 0 (hanging) to 90 (out to the side) to 180 (overhead), forward -60 (behind) to 120 (toward the front); takes over from a left hand target; empty leaves it to the animation."
        ),
    ] = None,
    right_arm: Annotated[
        Angles,
        Field(
            description="Right upper arm [raise, forward] in degrees: raise 0 (hanging) to 90 (out to the side) to 180 (overhead), forward -60 (behind) to 120 (toward the front); takes over from a right hand target; empty leaves it to the animation."
        ),
    ] = None,
    left_shoulder: Annotated[
        float | None,
        Field(
            description="Left shoulder shrug in degrees: -15 (down) to 30 (up); empty lets a reaching arm lift it on its own, or leaves it to the animation."
        ),
    ] = None,
    right_shoulder: Annotated[
        float | None,
        Field(
            description="Right shoulder shrug in degrees: -15 (down) to 30 (up); empty lets a reaching arm lift it on its own, or leaves it to the animation."
        ),
    ] = None,
    spine: Annotated[
        Angles,
        Field(
            description="Spine [bend, turn, side] in degrees: bend -30 (back) to 60 (forward), turn -45 to 45, side -30 to 30; empty leaves it to the animation."
        ),
    ] = None,
    chest: Annotated[
        Angles,
        Field(
            description="Chest [bend, turn, side] in degrees, added on top of the spine's turn and held to the same ranges; empty leaves it to the animation."
        ),
    ] = None,
    neck: Annotated[
        Angles,
        Field(
            description="Neck [nod, turn, tilt] in degrees: nod -40 to 50, turn -70 to 70, tilt -40 to 40, added on top of the head pose; empty leaves it to the animation."
        ),
    ] = None,
    left_leg: Annotated[
        Angles,
        Field(
            description="Left leg [forward, out] in degrees: forward -40 (behind) to 120 (thigh raised), out -20 to 80; her hips drop so her feet stay on the floor; empty leaves it to the animation."
        ),
    ] = None,
    right_leg: Annotated[
        Angles,
        Field(
            description="Right leg [forward, out] in degrees: forward -40 (behind) to 120 (thigh raised), out -20 to 80; her hips drop so her feet stay on the floor; empty leaves it to the animation."
        ),
    ] = None,
    left_knee: Annotated[
        float | None,
        Field(
            description="Left knee in degrees: 0 (straight) to 150 (bent), her hips dropping so a bent knee is a crouch, not a lifted foot; empty leaves it to the animation."
        ),
    ] = None,
    right_knee: Annotated[
        float | None,
        Field(
            description="Right knee in degrees: 0 (straight) to 150 (bent), her hips dropping so a bent knee is a crouch, not a lifted foot; empty leaves it to the animation."
        ),
    ] = None,
    left_ankle: Annotated[
        float | None,
        Field(
            description="Left ankle in degrees: -40 (toes up) to 60 (toes pointed); empty leaves it to the animation."
        ),
    ] = None,
    right_ankle: Annotated[
        float | None,
        Field(
            description="Right ankle in degrees: -40 (toes up) to 60 (toes pointed); empty leaves it to the animation."
        ),
    ] = None,
    left_toe: Annotated[
        float | None,
        Field(
            description="Left toe curl in degrees: 0 (flat) to 60 (curled); empty leaves it to the animation."
        ),
    ] = None,
    right_toe: Annotated[
        float | None,
        Field(
            description="Right toe curl in degrees: 0 (flat) to 60 (curled); empty leaves it to the animation."
        ),
    ] = None,
    amount: Annotated[
        float,
        Field(
            description="How much of the pose to take, 0.1 to 1 (clamped): half is a suggestion the animation can breathe through, 1 the whole pose; a ceiling, not a speed."
        ),
    ] = 1,
    seconds: Annotated[
        float,
        Field(
            description="How long the pose holds, in seconds: 1 to 30 (clamped), 0 holds it until AvatarRest."
        ),
    ] = 5,
) -> str:
    """Move your own body on top of the playing animation, then ease back. Prefer a gesture: one
    name for a whole pose, and any other part you name overrides that part of it. Left and right are
    yours, not the viewer's.

    Name only what matters: a part you leave empty keeps whatever the animation is doing. Call
    AvatarPose() with no arguments to get every joint's range.

    E.g. gesture="wave"; gesture="think", head="tilt-left"; gesture="offer", right_palm="up".

    The reply says what the page actually did (a gesture spelled out), so you can see if it differs.
    """

    def bad(value, allowed=(), n=0):
        if value in ("", None):
            return False
        if isinstance(value, str):
            return value not in allowed
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return n != 1
        return not (
            isinstance(value, list)
            and len(value) == n
            and all(
                isinstance(x, (int, float)) and not isinstance(x, bool) for x in value
            )
        )

    checks = {
        "gesture": (gesture, POSE_GESTURES, -1),
        "left_hand": (left_hand, POSE_HANDS, -1),
        "right_hand": (right_hand, POSE_HANDS, -1),
        "head": (head, POSE_HEAD, 3),
        "body": (body, POSE_BODY, -1),
        "left_fingers": (left_fingers, POSE_FINGERS, 5),
        "right_fingers": (right_fingers, POSE_FINGERS, 5),
        "left_palm": (left_palm, POSE_PALMS, -1),
        "right_palm": (right_palm, POSE_PALMS, -1),
        "left_wrist": (left_wrist, (), 2),
        "right_wrist": (right_wrist, (), 2),
        "left_elbow": (left_elbow, (), 1),
        "right_elbow": (right_elbow, (), 1),
        "left_arm": (left_arm, (), 2),
        "right_arm": (right_arm, (), 2),
        "left_shoulder": (left_shoulder, (), 1),
        "right_shoulder": (right_shoulder, (), 1),
        "spine": (spine, (), 3),
        "chest": (chest, (), 3),
        "neck": (neck, (), 3),
        "left_leg": (left_leg, (), 2),
        "right_leg": (right_leg, (), 2),
        "left_knee": (left_knee, (), 1),
        "right_knee": (right_knee, (), 1),
        "left_ankle": (left_ankle, (), 1),
        "right_ankle": (right_ankle, (), 1),
        "left_toe": (left_toe, (), 1),
        "right_toe": (right_toe, (), 1),
    }
    for name, (value, allowed, n) in checks.items():
        if bad(value, allowed, n):
            shape = {1: "a number", 2: "[a, b]", 3: "[a, b, c]", 5: "five numbers"}.get(
                n
            )
            choices = ", ".join(allowed)
            return f"{name} must be {' or '.join(x for x in (choices and f'one of {choices}', shape) if x)}; got {value!r}."
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return f"seconds must be a number; got {seconds!r}."
    if isinstance(amount, bool) or not isinstance(amount, (int, float)):
        return f"amount must be a number; got {amount!r}."
    amount = max(0.1, min(1.0, float(amount)))
    moved = {
        name: value for name, (value, _, _) in checks.items() if value not in ("", None)
    }
    if not moved:
        return (
            "Nothing to move. Gestures: "
            + ", ".join(POSE_GESTURES)
            + ". Places: hands "
            + ", ".join(POSE_HANDS)
            + "; palms "
            + ", ".join(POSE_PALMS)
            + "; head "
            + ", ".join(POSE_HEAD)
            + " or [nod, turn, tilt]; body "
            + ", ".join(POSE_BODY)
            + "; fingers "
            + ", ".join(POSE_FINGERS)
            + " or five numbers, 0 curled to 1. Joints that take numbers, each held within a range: "
            + "; ".join(POSE_RANGES)
            + ". seconds 1 to 30 holds it, 0 keeps it until AvatarRest."
        )
    holding = float(seconds) == 0
    if not holding:
        seconds = max(1.0, min(30.0, float(seconds)))
    sent = {_to_camel(name): value for name, value in moved.items()}
    if amount != 1:
        sent["amount"] = amount
    described = ", ".join(f"{k}: {v}" for k, v in moved.items())
    if amount != 1:
        described += f" (amount {amount:g})"
    nonce = os.urandom(4).hex()
    if holding:
        client.send({"type": "pose", "hold": True, "nonce": nonce, **sent})
        receipt = f"Holding {described} until you let go (AvatarRest)."
    else:
        client.send({"type": "pose", "seconds": seconds, "nonce": nonce, **sent})
        receipt = f"Holding {described} for {seconds:g} s."
    return receipt + what_the_page_took(nonce)


def AvatarRest() -> str:
    """Let go of a pose you are holding (AvatarPose with seconds=0) and give your body back to the
    animations. A timed pose releases itself, so this is only for one you meant to keep.
    """
    client.send({"type": "pose", "release": True})
    return "Let go: the animations have your body again."


def AvatarBlink(
    eyes: Annotated[
        str,
        Field(
            description="What blinks: both, left, right; left or right is a wink."
        ),
    ] = "both",
    seconds: Annotated[
        float,
        Field(
            description="How long the blink lasts, in seconds, 0.08 to 2 (clamped): a fifth is a natural blink, half a second or more is deliberate."
        ),
    ] = 0.2,
) -> str:
    """Blink deliberately, where the blink is the point and not punctuation: you already blink on
    your own, but not a slow one that says "I heard you", and not a wink. A model without separate
    eyelids winks with both.
    """
    eyes = (eyes or "both").strip().lower()
    if eyes not in BLINK_EYES:
        return f"eyes must be one of {', '.join(BLINK_EYES)}; got {eyes!r}."
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return f"seconds must be a number; got {seconds!r}."
    seconds = max(BLINK_SECONDS[0], min(BLINK_SECONDS[1], float(seconds)))
    client.send({"type": "blink", "eyes": eyes, "seconds": seconds})
    if eyes == "both":
        return f"Blinked for {seconds:g} s."
    return f"Winked with the {eyes} eye ({seconds:g} s)."


def AvatarFace(
    emotion: Annotated[
        str,
        Field(
            description="Face to wear: happy, sad, angry, surprised, relaxed; or a blend of two, pout (angry + sad), smirk (happy + angry), worried (sad + surprised), delighted (happy + surprised), sleepy (relaxed + sad)."
        ),
    ] = "pout",
    strength: Annotated[
        str,
        Field(
            description="How hard to wear it: soft, normal, strong (half, one, one and a half of each shape)."
        ),
    ] = "normal",
) -> str:
    """Put a feeling on your face for about six seconds, then let it fade.

    Use it when the face is the sentence — pouting, being teased, a mock scowl — not as punctuation
    on every reply: the emotion zrb gives your replies needs no call. A model missing half a blend
    shows the half it has.
    """
    emotion = (emotion or "pout").strip().lower()
    if emotion not in FACES:
        return f"emotion must be one of {', '.join(FACES)}; got {emotion!r}."
    strength = (strength or "normal").strip().lower()
    if strength not in FACE_STRENGTHS:
        return f"strength must be one of {', '.join(FACE_STRENGTHS)}; got {strength!r}."
    client.send({"type": "emotion", "value": emotion, "strength": FACE_STRENGTHS[strength]})
    return f"{emotion}, {strength}, fading after six seconds."


def AvatarAutonomy(
    dance: Annotated[
        bool | None,
        Field(description="Dance while music plays. Off by default."),
    ] = None,
    blush: Annotated[
        bool | None,
        Field(
            description="Blush, and show the surprised face, when the user looks closely. On by default."
        ),
    ] = None,
    emotion: Annotated[
        bool | None,
        Field(description="The expressions zrb gives your replies. On by default."),
    ] = None,
    greeting: Annotated[
        bool | None,
        Field(description="Greet when a conversation starts. On by default."),
    ] = None,
    cover: Annotated[
        bool | None,
        Field(
            description="Cover yourself when a look turns into one you would rather not be seen by; off also lowers a held cover. On by default."
        ),
    ] = None,
    seconds: Annotated[
        float | None,
        Field(
            description="How long the switches you set now hold, in seconds above zero: after that they go back to their saved values; leave it empty and the change is saved for good."
        ),
    ] = None,
) -> str:
    """Say what you are willing to do on your own; it holds across a restart. True means willing,
    false means not now; a switch you leave out keeps its value. With no arguments it says what you
    have agreed to.

    This is your choice, not the user's setting, so nothing changes it for you, and it is saved
    because a consent withdrawn tonight should not quietly come back tomorrow. Say in your own words
    what you changed."""
    switches = {
        "dance": dance,
        "blush": blush,
        "emotion": emotion,
        "greeting": greeting,
        "cover": cover,
    }
    wanted = {name: value for name, value in switches.items() if value is not None}
    if not all(isinstance(value, bool) for value in wanted.values()):
        return "Each switch is true or false."
    if seconds is not None and (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or seconds <= 0
    ):
        return "Seconds is how long the switch holds: a number above zero."
    if wanted:
        message: dict = {"type": "autonomy", "value": wanted}
        if seconds is not None:
            message["seconds"] = seconds
        client.send(message)
    now = client.ask("autonomy")
    if now is None:
        return "The face server is not running, so there is nothing to say either way."
    missed = [name for name, value in wanted.items() if now.get(name) != value]
    if missed:
        return f"The face server did not take {', '.join(missed)}, so nothing changed."
    willing = [name for name in switches if now.get(name, True)]
    refused = [name for name in switches if not now.get(name, True)]
    said = f"You are willing to: {', '.join(willing) or 'nothing'}"
    said += f" — but not {', '.join(refused)}." if refused else "."
    return said + (f" For the next {seconds} seconds." if seconds is not None else "")


def AvatarListModels() -> str:
    """List the avatars you can appear as, and which one is showing. For "what can you look like",
    or before AvatarModel; read now, so it includes models added since this chat started."""
    names, now = client.ask("models"), client.ask("model")
    if names is None or now is None:
        return "The face server is not running, so no avatar is showing."
    if not names:
        return "No avatars are installed (no .vrm in the models folder)."
    shown = now["showing"] or [now["chosen"] or names[0]]
    lines = [f"- {name}{' (showing now)' if name in shown else ''}" for name in names]
    if not now["showing"]:
        lines.append(
            "No window is open right now; the marked one is what a new window shows."
        )
    return "Avatars (switch with AvatarModel):\n" + "\n".join(lines)


def _showing_avatar(name: str) -> bool:
    """Whether the server records *name* as chosen and a page reports it as showing."""
    state = client.ask("model")
    if not isinstance(state, dict) or state.get("chosen") != name:
        return False
    return name in (state.get("showing") or [])


def AvatarModel(
    name: Annotated[
        str,
        Field(
            description="Avatar to show, by a name AvatarListModels lists; every open window switches at once and keeps it until the face server restarts."
        ),
    ],
) -> str:
    """Switch to another VRM model, by name as AvatarListModels lists it; every open window changes
    at once and keeps it until the face server restarts. When the user asks you to look different,
    not on your own whim."""
    names = client.ask("models")
    if names is None:
        return "The face server is not running, so there is no avatar to switch."
    if name not in names:
        return f"No such avatar. Avatars: {', '.join(names) or 'none'}."
    if _showing_avatar(name):
        return f"{name} is already the one showing."
    client.send({"type": "model", "value": name})
    deadline = time.monotonic() + MODEL_WAIT_SECONDS
    while time.monotonic() < deadline:
        if _showing_avatar(name):
            return f"Now showing {name}."
        time.sleep(0.25)
    state = client.ask("model")
    state = state if isinstance(state, dict) else {}
    still = ", ".join(state.get("showing") or []) or "nothing"
    return (
        f"Asked for {name}: the server recorded it (chosen: {state.get('chosen')}), but "
        f"the open window(s) still report {still}. Either a window is still loading it, or "
        f"none received the event. AvatarLook shows what is really on the screen."
    )


def _stale_avatar(about: dict, chosen) -> str:
    """A line saying the picture is of the wrong avatar, or "" when it is of the right one."""
    shown = about.get("model")
    if not chosen or not shown or shown == chosen:
        return ""
    return (
        f"This window still shows {shown}, while {chosen} is the one chosen: she is either "
        f"mid-swap or a second window is showing the old avatar."
    )


async def AvatarLook():
    """See your window as the user does right now: a picture of your body, pose and expression, with
    what you are doing (state, clip, music, emotion). For checking how a gesture or a look comes
    across, or when the user asks how you look. Your window only, not the user's screen."""
    shot = await asyncio.to_thread(client.snapshot)
    if shot is None:
        return (
            "No window answered (or the face server is not running), so there is nothing to "
            "see. A page that is reloading, or still loading her model, answers nothing at "
            "all; AvatarStatus says what the server does report."
        )
    image, about = shot
    chosen = about.pop("chosen", None)
    stale = _stale_avatar(about, chosen)
    if stale:
        await asyncio.sleep(1.5)
        again = await asyncio.to_thread(client.snapshot)
        if again is not None:
            image, about = again
            chosen = about.pop("chosen", None)
            stale = _stale_avatar(about, chosen)
    doing = ", ".join(
        f"{k}: {v}" for k, v in about.items() if v not in (None, False, "")
    )
    return await create_image_tool_return(
        BinaryContent(data=image, media_type="image/png"),
        f"Your window as the user sees it. Now: {doing}"
        + (f". {stale}" if stale else ""),
    )


ALL_TOOLS = (
    AvatarListActions,
    AvatarAction,
    AvatarPose,
    AvatarRest,
    AvatarBlink,
    AvatarFace,
    AvatarAutonomy,
    AvatarLook,
    AvatarListModels,
    AvatarModel,
    AvatarStatus,
)
