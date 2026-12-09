"""zrb's approvals, answered from the page: the panel the picker asks, asked by a channel.

A tool call that needs permission is put to the person twice over -- zrb's terminal prompt and
this channel -- and the first answer wins, because `MultiplexApprovalChannel` runs every channel
and takes whoever answers first (`zrb.llm.engine.agent.run.setup` wraps this channel with the
terminal's own). So nothing here decides anything: the page is one more place the question is
asked, and a machine with no window open answers exactly as it did before.

The panel is the same one `zrb_plugin/choice.py` fills for `AskUserQuestion`: a `choice` event
with a header, a question, the facts above it and one button per option, and a press that posts
the label back under the question's own id. An approval is a question with two answers -- "may I
run this?" -- so it is asked with the same shape rather than a second panel that would have to
be pressed differently for no one's benefit.
"""

from __future__ import annotations

import json
import secrets

from zrb_avatar import client
from zrb_avatar.zrb_plugin.choice import read_answer
from zrb_avatar.zrb_plugin.compat import (
    AnyApprovalChannel,
    ApprovalContext,
    ApprovalResult,
    llm_chat,
)

# What the panel says above the question, and the two words it offers. The labels are what the
# page posts back, so they are compared here rather than trusted to be spelled right.
APPROVAL_HEADER = "approval"
APPROVE_LABEL = "Approve"
DENY_LABEL = "Deny"

# The arguments are shown because an approval nobody can read is a press nobody can make. They
# are shown and not stored: the panel event lives in the server's memory for as long as the
# question is open, and the transcript never sees it -- a token in a command line must not be
# written down to be approved.
#
# Longer than this and the panel is a wall of text on a phone, so the whole of it is cut with a
# mark that says it was cut. The terminal prompt still prints the arguments in full.
CONTEXT_CHARS = 1200

# What is said back to the model when the page denied the call: the same sentence the terminal's
# deny leaves behind, plus where it came from, so a turn can tell the two apart in its history.
DENIAL = "Denied from the page"


class PageApprovalChannel(AnyApprovalChannel):
    """The page, as one more approval channel: ask it, then read the button somebody pressed."""

    async def request_approval(self, context: ApprovalContext) -> ApprovalResult:
        """Ask the pages about *context* and return the verdict some press posted."""
        key = secrets.token_hex(8)
        # Sent from here and not from a worker thread: a thread outlives the cancellation that
        # ends this wait, so the close below could land before the question it closes and leave
        # a panel showing the arguments of a call already decided.
        if not client.send(_approval_event(context, key)):
            # The face is not running, so no page can answer. Raising drops this channel from
            # the race -- `MultiplexApprovalChannel` skips a channel that fails and waits on the
            # rest -- which leaves the terminal's prompt to answer alone.
            raise LookupError("the face is not running, so no page can answer")
        try:
            pressed = await read_answer(key)
        except BaseException:
            # The terminal answered first, or the turn was cancelled: nobody is waiting on this
            # question any more, so the panel comes down. An approval nothing waits for would
            # sit there inviting a press that resolves a call already decided.
            client.send({"type": "choice", "id": key, "closed": True})
            raise
        return _verdict(pressed)

    async def notify(
        self, message: str, context: ApprovalContext | None = None
    ) -> None:
        """Nothing: what the page says about a call is its state, which `client` already sends.

        This channel owns one question and no narration. Painting a second line for every
        notification would put the same event twice on a page that is already told when a tool
        starts and when it ends.
        """


def _approval_event(context: ApprovalContext, key: str) -> dict:
    """The question a page paints for *context*, in the shape the panel already reads."""
    tool = context.tool_name or "this tool"
    return {
        "type": "choice",
        "id": key,
        "header": APPROVAL_HEADER,
        "question": f"Allow {tool} to run?",
        "context": _arguments_line(context.tool_args),
        "options": [{"label": APPROVE_LABEL}, {"label": DENY_LABEL}],
        "index": 1,
        "total": 1,
    }


def _arguments_line(arguments: object) -> str:
    """The call's arguments as the lines under the question, cut to what a panel can show."""
    if not isinstance(arguments, dict):
        return ""
    lines = [
        f"{name}: {_shown(value)}" for name, value in arguments.items() if value is not None
    ]
    whole = "\n".join(lines)
    if len(whole) <= CONTEXT_CHARS:
        return whole
    return whole[:CONTEXT_CHARS].rstrip() + " …"


def _shown(value: object) -> str:
    """One argument's value as a person reads it: a string as itself, anything else as JSON."""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return str(value)


def _verdict(pressed: str) -> ApprovalResult:
    """What a press means: `Approve` approves, and every other answer denies and says why.

    The terminal channel reads its prompt the same way -- a line that is not an approval is a
    denial carrying what was typed -- so a page that somehow posts something else cannot approve
    a call by accident.
    """
    answer = (pressed or "").strip()
    if answer.lower() == APPROVE_LABEL.lower():
        return ApprovalResult(approved=True)
    if answer.lower() == DENY_LABEL.lower() or not answer:
        return ApprovalResult(approved=False, message=DENIAL)
    return ApprovalResult(approved=False, message=f"{DENIAL}: {answer}")


def enable_approval(chat=llm_chat) -> None:
    """Let the page approve a tool call: add this channel beside zrb's terminal prompt."""
    chat.append_approval_channel(PageApprovalChannel())
