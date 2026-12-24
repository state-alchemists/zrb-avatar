"""Live state for open pages: pose receipts, voice, view/reflex, choices, and replay."""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable

from zrb_avatar import audio
from zrb_avatar.config import CHOICE_ANSWERS_KEPT, POSED_KEPT
from zrb_avatar.face import bus, policy, settings, state


def voice_state() -> dict:
    """What zrb can do with a page: speak through it, hear it, and what to call itself."""
    return {
        "type": "voice",
        "remote": bool(state.voice["remote"]),
        "listening": audio.is_microphone_being_read(),
        "name": str(state.voice["name"]),
        "mode": str(state.voice["mode"]),
        "talk": str(state.voice["talk"]),
    }


def tell_pages_voice() -> None:
    """Tell every page what zrb can do with it, when that has changed."""
    with state.lock:
        said = voice_state()
        if said == state.voice["said"]:
            return
        state.voice["said"] = said
        bus.send_all(json.dumps(said))


def tell_pages_speaker() -> None:
    """Tell every page whose her voice is, when that has changed."""
    with state.lock:
        owner = audio.outbound_owner()
        if owner == state.speaker["said"]:
            return
        state.speaker["said"] = owner
        bus.send_all(json.dumps({"type": "speaker", "page": owner or ""}))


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
    with state.lock:
        if nonce in state.posed:
            return True
        state.posed[nonce] = report
        while len(state.posed) > POSED_KEPT:
            state.posed.pop(next(iter(state.posed)), None)
    return True


def posed_report(nonce: str) -> dict | None:
    """What a page made of the pose sent with *nonce*; None while no page has answered it."""
    if not nonce:
        return None
    with state.lock:
        return state.posed.get(nonce)


def pending_choice() -> dict:
    """The question a page is showing, as the event it paints; {} when nothing is being asked."""
    with state.choice_lock:
        return dict(state.choice["event"]) if state.choice else {}


def ask_choice(event: dict) -> dict:
    """Show *event* on the open pages as the question they answer, and return the wait record.

    Two askers use this: the `AskUserQuestion` picker and the approval channel, which asks the
    same panel "may I run this?" with the call's arguments as the facts above it. One record,
    one answer, one id -- a page answers a question and an approval with the same press.
    """
    asked = {
        "id": event.get("id"),
        "event": dict(event),
        "answer": None,
        "done": threading.Event(),
    }
    with state.lock:
        with state.choice_lock:
            if state.choice:
                state.choice["done"].set()
            state.choice = asked
        bus.send_all(json.dumps(asked["event"]))
    return asked


def wait_for_answer(asked: dict, timeout: float | None = None) -> str | None:
    """The label a page chose for *asked*, or None when the question ended without an answer."""
    return asked["answer"] if asked["done"].wait(timeout) else None


def answer_choice(key, chosen) -> bool:
    """Take a page's answer when *key* is the pending question; False for any other."""
    if not isinstance(chosen, str) or not chosen.strip():
        return False
    with state.lock:
        with state.choice_lock:
            if not state.choice or state.choice["event"].get("id") != key:
                return False
            asked, state.choice = state.choice, None
            _remember_answer(key, chosen)
        asked["answer"] = chosen
        asked["done"].set()
        _tell_pages_choice_over(key)
    return True


def choice_answer(key) -> str | None:
    """The label a page chose for question *key*; None while nobody has answered it."""
    if not isinstance(key, str) or not key:
        return None
    with state.choice_lock:
        return state.choice_answers.get(key)


def close_choice(asked: dict | None = None) -> bool:
    """Withdraw a pending question and release its waiter."""
    return _withdraw_choice(lambda pending: asked is None or pending is asked)


def withdraw_choice(key) -> bool:
    """Take down question *key* when whoever asked it has stopped waiting.

    By id rather than by record: the asker is another process, so the wait this one holds is
    not something it can name. A question a page already answered is not pending, and this
    answers False for it.
    """
    return _withdraw_choice(lambda pending: pending["event"].get("id") == key)


def _withdraw_choice(matches: Callable[[dict], bool]) -> bool:
    """Withdraw the pending question *matches* accepts, and tell the pages it is over."""
    with state.lock:
        with state.choice_lock:
            if state.choice is None or not matches(state.choice):
                return False
            ended, state.choice = state.choice, None
        ended["done"].set()
        _tell_pages_choice_over(ended["id"])
    return True


def _remember_answer(key: str, chosen: str) -> None:
    """Keep the label *key* was answered with, forgetting the oldest once too many.

    Caller holds `choice_lock`. The press releases the wait, so the label has to stay readable
    afterwards: the asker reads it back from outside this process, which is why it cannot live
    only on the wait record.
    """
    state.choice_answers[key] = chosen
    while len(state.choice_answers) > CHOICE_ANSWERS_KEPT:
        del state.choice_answers[next(iter(state.choice_answers))]


def is_view_newer(event: dict) -> bool:
    """Whether this view is newer than the one applied last. Caller holds `state.view_lock`."""
    run, seq = event.get("run"), event.get("seq")
    if not isinstance(run, str) or not isinstance(seq, int):
        return True
    seen_run, seen_seq = state.view.get("run"), state.view.get("seq")
    if run != seen_run or not isinstance(seen_seq, int):
        return True
    return seq > seen_seq


def take_view(event: dict) -> None:
    """Write a view down as what the window holds, counting it unless it is a replay."""
    if event.get("replay"):
        state.view.update(
            {name: value for name, value in event.items() if name != "replay"},
            n=state.view["n"],
        )
    else:
        state.view.update(event, n=state.view["n"] + 1)


def answer_refused_look(shy: bool) -> None:
    """Cover her, or let her go, as the look on her turns into one she has said no to."""
    if not state.REFLEX or not settings.agreed("cover"):
        with state.lock:
            if state.pose.get("reflex"):
                state.pose.clear()
                bus.send_all(json.dumps({"type": "cover", "pool": None}))
        return
    pool = policy.cover_for(state.view)
    with state.lock:
        held = state.pose.get("pool") if state.pose.get("reflex") else None
        if (pool if shy else None) == held:
            return
        state.pose.clear()
        if shy:
            state.pose.update({"type": "cover", "pool": pool, "reflex": True})
            bus.send_all(json.dumps(state.pose))
        else:
            bus.send_all(json.dumps({"type": "cover", "pool": None}))


def _tell_pages_choice_over(key) -> None:
    """Tell every page the question *key* is over. Caller holds `state.lock`."""
    bus.send_all(json.dumps({"type": "choice", "id": key, "closed": True}))


def replay(client: queue.Queue, chosen: str | None) -> None:
    """Enqueue missed state for a newly connected SSE client. Caller holds `state.lock`."""
    if state.transcript:
        client.put(json.dumps({"type": "history", "messages": list(state.transcript)}))
    choice = pending_choice()
    if choice:
        client.put(json.dumps(choice))
    for message in (
        state.music if state.music["value"] else None,
        state.model if chosen else None,
        state.pose or None,
    ):
        if message:
            client.put(json.dumps(message))
    voice = voice_state()
    if voice["remote"] or voice["listening"] or voice["name"] or voice["mode"]:
        client.put(json.dumps(voice))
    if state.autonomy != policy.AUTONOMY_DEFAULTS:
        client.put(json.dumps({"type": "autonomy", "value": dict(state.autonomy)}))
    speaker = audio.outbound_owner()
    if speaker:
        client.put(json.dumps({"type": "speaker", "page": speaker}))
