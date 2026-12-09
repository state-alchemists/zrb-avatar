"""zrb's questions, answered from the page: the `choice` panel as one more place to answer one.

`AskUserQuestion` asks whichever UI the run has, and zrb races the UIs it is given, taking the
first answer. This adds a UI whose only real part is its picker: it posts the question to the
face server, whose event makes every open page paint the panel, then reads back the label a
press posted. The terminal keeps its own dialog beside it -- a machine with no window open
answers exactly as it did before -- and whichever answer lands first ends the wait for both.

The answer comes back through the server rather than a socket of its own because that is the
direction the two ends already speak: the plugin posts, a page posts, and the asker reads the
result by the question's id. `/posed` is answered the same way.
"""

from __future__ import annotations

import asyncio
import secrets
import time

from zrb_avatar import client
from zrb_avatar.zrb_plugin.compat import AnyUIPicker, ChoiceSpec, StdUI, llm_chat

# How long the page is given. The same question is on the terminal, which can be answered while
# this waits, so the cap only bounds a page nobody is looking at -- and the panel comes down when
# the wait ends either way.
ANSWER_SECONDS = 600.0
# Between two reads of `/choice`: a press is a human's, so a tenth of a second is prompt enough,
# and one read per press is all the server is asked for.
POLL_SECONDS = 0.1


class PagePicker(AnyUIPicker):
    """The panel, as a picker: ask every open page, then read the label a press posted back."""

    async def ask_user_choice(
        self, spec: ChoiceSpec, agent_id: str | None = None
    ) -> str:
        """Ask the pages, and answer with the option somebody pressed."""
        options = spec.get("options") or []
        if not options:
            raise NotImplementedError("a question with no options has no button to press")
        if spec.get("multi_select"):
            # One press is one option, so several at once cannot be answered here. The
            # terminal's checkbox list can, and zrb drops this UI once it raises.
            raise NotImplementedError("the page answers one option per press, not several")
        key = secrets.token_hex(8)
        # Sent from here and not from a worker thread. A thread outlives the cancellation that
        # ends this wait, so a question still on its way would land *after* the close below and
        # put a panel up that nothing reads. `client.send` is one small POST with a 0.2 s
        # ceiling, and with no await inside it a cancellation cannot fall between the two.
        if not client.send(_question_event(spec, key, options)):
            # The face is not running, so no page can answer: stepping aside now leaves the
            # question to the terminal, instead of reading for a page that is not there.
            raise LookupError("the face is not running, so no page can answer")
        try:
            return await read_answer(key)
        except BaseException:
            # Nobody waits any more -- the terminal answered, or the turn was cancelled -- so
            # the panel comes down. A question nothing is waiting on answers into nothing.
            client.send({"type": "choice", "id": key, "closed": True})
            raise


class PageUI(StdUI):
    """The standard fallback UI with its writer and its prompt taken out, and its picker the page.

    zrb runs its own UI beside this one, so nothing here writes: the same conversation in two
    places is not a second surface, it is the words twice. `ask_user` raises rather than answers,
    which drops this UI from the race for a typed line instead of winning it with an empty one --
    the page's text box sends a turn of its own, not an answer to a prompt.
    """

    def __init__(self) -> None:
        super().__init__()
        self._page_picker = PagePicker()

    @property
    def picker(self) -> AnyUIPicker:
        """The panel: the one surface of this UI that is real."""
        return self._page_picker

    async def ask_user(
        self, prompt: str, output_to_parent: str = "", agent_id: str | None = None
    ) -> str:
        """Never answers: a typed line belongs to the terminal's prompt."""
        raise NotImplementedError("the page's text box sends a turn, not an answer")

    def append_to_output(
        self,
        *values: object,
        sep: str = " ",
        end: str = "\n",
        file=None,
        flush: bool = False,
        kind: str = "text",
    ) -> None:
        """Writes nothing: the UI zrb runs beside this one is where the words go."""

    async def run_async(self) -> object:
        """No loop of its own: the terminal's UI drives the turn."""
        return None


def _question_event(spec: ChoiceSpec, key: str, options: list) -> dict:
    """The event a page paints as the panel: what it shows, and the id a press answers with.

    Only the fields the panel has: `multi_select` is not one, since it never reaches the page
    (see `PagePicker.ask_user_choice`), and a field nothing reads is a promise nothing keeps.
    """
    return {
        "type": "choice",
        "id": key,
        "header": spec.get("header", ""),
        "context": spec.get("context", ""),
        "question": spec.get("question", ""),
        "options": options,
        "index": spec.get("index", 1),
        "total": spec.get("total", 1),
    }


async def read_answer(key: str) -> str:
    """The label question *key* was answered with, read for as long as it is worth waiting.

    Public because it is the second half of the panel rather than the picker's own business:
    the approval channel (`zrb_plugin/approval.py`) asks the same panel a different question
    and reads its press back the same way, and one read is what keeps the two waits one wait.
    """
    end = time.monotonic() + ANSWER_SECONDS
    while time.monotonic() < end:
        answer = await asyncio.to_thread(client.ask, f"choice?id={key}", 0.5)
        if isinstance(answer, dict) and isinstance(answer.get("answer"), str):
            return answer["answer"]
        await asyncio.sleep(POLL_SECONDS)
    raise TimeoutError(f"no page answered within {ANSWER_SECONDS:g} s")


def page_ui_factory(**_: object) -> PageUI:
    """The UI a session is given: zrb's factories call this with the run's own context.

    Nothing here is per-run -- the page is one window whatever the conversation is -- so the
    keywords are accepted and dropped rather than named for the sake of naming them.
    """
    return PageUI()


def enable_choice(chat=llm_chat) -> None:
    """Let the page answer zrb's questions: attach the UI whose picker is the panel."""
    chat.append_ui_factory(page_ui_factory)
