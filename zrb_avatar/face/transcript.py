"""The conversation the sheet keeps: whole turns, and the tail of each turn's calls."""

from __future__ import annotations

from zrb_avatar.face import state


def trim(transcript: list[dict]) -> bool:
    """Enforce the sheet's two limits on *transcript*, in place, and say whether anything went.

    A turn is the user's message and everything said after it. Counting entries handed the
    whole sheet to whichever turn ran thirty tools, and it left the newest call to be deleted
    as it arrived, because that call was the only one the trimmer could find. Counting turns
    keeps the conversation, and a fixed tail of calls per turn bounds one turn's log without
    touching an older turn's.

    Both limits keep the newest entry, so the call that just arrived always survives. A page
    that is already open appended the turn itself, and a drop has to be answered with the
    whole history rather than the new turn: otherwise it keeps an entry the server forgot.
    """
    dropped = _keep_call_tails(transcript)
    if _keep_recent_turns(transcript):
        dropped = True
    return dropped


def _keep_call_tails(transcript: list[dict]) -> bool:
    """Leave only the last `TRANSCRIPT_CALLS_PER_TURN` calls of every turn, in place."""
    tail = max(state.TRANSCRIPT_CALLS_PER_TURN, 1)  # the call being made is never dropped
    kept: list[dict] = []
    calls = 0
    dropped = False
    for entry in reversed(transcript):
        role = entry.get("role")
        if role == "tool":
            if calls >= tail:
                dropped = True
                continue
            calls += 1
        kept.append(entry)
        if role == "user":
            calls = 0  # everything further back belongs to an earlier turn
    if dropped:
        transcript[:] = reversed(kept)
    return dropped


def _keep_recent_turns(transcript: list[dict]) -> bool:
    """Drop whole turns from the front until `TRANSCRIPT_TURNS` are left, in place."""
    starts = [index for index, entry in enumerate(transcript) if entry.get("role") == "user"]
    excess = len(starts) - max(state.TRANSCRIPT_TURNS, 1)  # the turn being had stays
    if excess <= 0:
        return False
    del transcript[: starts[excess]]
    return True
