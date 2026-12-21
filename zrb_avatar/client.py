"""Sending to the face: state and emotion from zrb's hooks (`face_hooks`), mouth
openness from the speech audio (`with_mouth`). zrb_init.py wires both into zrb.
"""

import asyncio
import json
import math
import os
import urllib.request
from array import array

from zrb.config.config import CFG

# zrb spells an avatar's settings <ENV_PREFIX>_AVATAR_* here, where CFG.ENV_PREFIX is
# authoritative: a white-labeled zrb sets its own prefix and the variables follow. The
# standalone server (server.py, which imports no zrb) reads the same prefix from the bare
# `_ZRB_ENV_PREFIX` -- zrb's bootstrap key -- so the two agree without sharing code.
AVATAR_URL = os.getenv(
    f"{CFG.ENV_PREFIX}_AVATAR_URL", "http://127.0.0.1:7777/event"
)
# The token the server asks for once something other than this machine can reach it: the same
# variable server.py reads, so one setting guards both ends. Empty (the default) sends nothing.
TOKEN = os.getenv(f"{CFG.ENV_PREFIX}_AVATAR_TOKEN", "")
MOUTH_STEP = 0.04  # seconds of audio per mouth value
# Calibration knob: raise it if the mouth barely opens, lower it if it never closes.
MOUTH_GAIN = float(os.getenv(f"{CFG.ENV_PREFIX}_AVATAR_MOUTH_GAIN", "4"))
# Captions under her: the sentence being spoken, in the window. Off for a machine on a shared
# desk, or for anyone who would rather read in zrb's own terminal.
SUBTITLE = os.getenv(f"{CFG.ENV_PREFIX}_AVATAR_SUBTITLE", "on").strip().lower() not in (
    "off",
    "0",
    "false",
    "no",
)
# The caption's other half: while she is not speaking, the line says what she is doing instead
# of going blank, which is what a long tool call would otherwise leave you looking at. A state
# missing from this table has nothing to say, and clears the line — idle among them.
STATUS = {
    "thinking": "(thinking…)",
    "tool": "(working…)",
    "attention": "(needs you…)",
    "permission": "(waiting for your answer…)",
}
# What a tool call leaves in the page's history: the tool's name and the words it gave for
# itself. Only the two fields a tool writes for a person to read -- zrb's `purpose`, which
# speech already says out loud, and another harness's `description` -- because this line is
# stored and replayed to every page that connects. A command or a path is not that: it can
# carry a token (`curl -H 'Authorization: Bearer ...'`), and a sheet is no place to keep one.
# A tool that said neither is its name and nothing else, which is honest and leaks nothing.
TOOL_SAYS = ("purpose", "description")
TOOL_LINE = 90  # characters of a tool's own words one sheet entry carries


def _headers(**extra: str) -> dict[str, str]:
    """What every request carries: the token when the server asks for one, plus *extra*.

    <PREFIX>_AVATAR_TOKEN is the same variable server.py reads, so one setting guards both ends.
    Empty -- the default -- sends nothing at all, which is what a server on 127.0.0.1 wants.
    """
    headers = dict(extra)
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    return headers


def send(message: dict) -> bool:
    """Post *message* to the face; False when it did not reach it.

    Most callers do not care: a state or a clip that nobody sees is the face app not running,
    which is a window that is not open rather than a fault. A caller that needs the server --
    the page's picker, which asks a question only a page can answer -- reads the answer to tell
    "no page has answered yet" from "there is no page".
    """
    request = urllib.request.Request(
        AVATAR_URL,
        json.dumps(message).encode(),
        _headers(**{"Content-Type": "application/json"}),
    )
    try:
        urllib.request.urlopen(request, timeout=0.2).close()
    except OSError:
        return False  # face app not running, or too slow to take it
    return True


def _open(url: str, timeout: float):
    """A GET to the server, carrying the token when it wants one."""
    return urllib.request.urlopen(
        urllib.request.Request(url, headers=_headers()), timeout=timeout
    )


def ask(path: str, timeout: float = 2):
    """The server's JSON answer to GET <path> ("models", "model"); None while it is not running."""
    url = AVATAR_URL.rsplit("/", 1)[0] + "/" + path
    try:
        with _open(url, timeout) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def consents(what: str) -> bool:
    """Whether she agreed to do `what` on her own (`dance`, `blush`, `emotion`, `greeting`).

    No answer -- no server, or one too old to have the switches -- means yes, which is what every
    one of these did before she could say otherwise.
    """
    agreed = ask("autonomy", timeout=0.5)
    return True if not isinstance(agreed, dict) else agreed.get(what, True) is not False


def snapshot(timeout: float = 10) -> tuple[bytes, dict] | None:
    """A PNG of her window as the user sees it, and what she is doing (state, the clip playing,
    music, emotion); None while the server or the window is not there."""
    url = AVATAR_URL.rsplit("/", 1)[0] + "/snapshot"
    try:
        with _open(url, timeout) as response:
            about = json.loads(response.headers.get("X-Face") or "{}")
            return response.read(), about if isinstance(about, dict) else {}
    except (OSError, ValueError):
        return None


def _openness(window) -> float:
    """How far the mouth opens (0..1) over one window of 16-bit samples."""
    return round(
        min(
            1.0,
            MOUTH_GAIN * math.sqrt(sum(s * s for s in window) / len(window)) / 32768,
        ),
        2,
    )


class Mouth:
    """Mouth openness 0..1 for each MOUTH_STEP of the audio, carrying the
    samples that do not fill a step over to the next chunk.

    A value must be worth exactly one step: the page plays one per step. A
    chunk rarely ends on a step, and counting its short last window as a whole
    one (piper streams 4096 bytes = 2048 samples, 2.32 steps at 22 kHz, so 3
    values, 120 ms, for 93 ms of audio) ran the mouth 1.29x longer than the
    voice: a 10 s reply left her mouth moving for 2.9 s after it stopped.
    """

    def __init__(self, sample_rate: int) -> None:
        self._step = max(1, int(sample_rate * MOUTH_STEP))
        self._pending = array("h")  # ponytail: assumes little-endian host

    def feed(self, pcm: bytes) -> list[float]:
        """The values for the steps this chunk completes."""
        self._pending.extend(array("h", pcm[: len(pcm) // 2 * 2]))
        values = []
        while len(self._pending) >= self._step:
            values.append(_openness(self._pending[: self._step]))
            del self._pending[: self._step]
        return values

    def flush(self) -> list[float]:
        """The last, short window: the audio ends between two steps."""
        if not self._pending:
            return []
        value = _openness(self._pending)
        self._pending = array("h")
        return [value]


def loudness(pcm: bytes, sample_rate: int) -> list[float]:
    """Mouth openness 0..1 for each MOUTH_STEP of a whole 16-bit mono PCM buffer."""
    mouth = Mouth(sample_rate)
    return [*mouth.feed(pcm), *mouth.flush()]


def with_mouth(audio, text: str = ""):
    """*audio* (a SpeechAudio or None) whose chunks also move the mouth and caption the line.

    Every value is one step of the audio, so the page, playing one value per
    step, ends the mouth with the voice.

    *text* is the sentence being spoken: it goes to the window as a subtitle when
    the player pulls the first chunk, and is cleared when the last one has been
    read. The clear therefore arrives a little before the ear reaches the end
    (chunks are read ahead of playback, as below), which is why the page holds a
    line for a minimum time rather than clearing it the instant the event lands.

    ponytail: chunks are read ahead of playback, so the mouth starts a little
    early; the page plays values at real speed, so it doesn't drift. Exact fix
    is a frame observer in zrb's PcmUtterance._fill.
    """
    if audio is None:
        return None
    chunks, mouth = audio.chunks, Mouth(audio.sample_rate)
    said = text.strip() if SUBTITLE else ""

    def moving():
        if said:
            send({"type": "subtitle", "text": said})
        for chunk in chunks:
            send({"type": "mouth", "values": mouth.feed(chunk), "step": MOUTH_STEP})
            yield chunk
        if tail := mouth.flush():
            send({"type": "mouth", "values": tail, "step": MOUTH_STEP})
        if said:
            send({"type": "subtitle", "clear": True})

    audio.chunks = moving()
    return audio


def _resumes_conversation(context) -> bool:
    """Whether this run carries earlier turns, so the face must not greet again.

    SessionStart fires on every run (each user turn, and each nested one), not once
    per conversation; the run passes its own "startup"/"resume" source, but the hook
    manager drops it, so the history in the event data is what tells them apart.
    """
    data = getattr(context, "event_data", None)
    return bool(isinstance(data, dict) and data.get("history"))


# What `/clear` is called when zrb's own setting cannot be read: its defaults.
DEFAULT_CLEAR_COMMANDS = ("/clear", "/new")


def _is_clear(command) -> bool:
    """Whether *command*, as the user typed it, is one of zrb's names for starting a new session."""
    if not isinstance(command, str):
        return False
    configured = getattr(CFG, "LLM_UI_COMMAND_CLEAR", None)
    names = configured if isinstance(configured, (list, tuple)) and configured else DEFAULT_CLEAR_COMMANDS
    return command.strip().lower() in {str(name).strip().lower() for name in names}


def _digest(tool_input) -> str:
    """What a tool call was for, or what it was aimed at, on one line; "" when it said neither."""
    if not isinstance(tool_input, dict):
        return ""
    for key in TOOL_SAYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            said = " ".join(value.split())  # a command on three lines is one line here
            return said if len(said) <= TOOL_LINE else said[: TOOL_LINE - 1] + "…"
    return ""


def face_hooks(hooks) -> None:
    """Register hooks that send idle/thinking/tool/attention/permission, and zrb's emotions, to the face."""
    try:  # zrb 4.0 keeps the hook unit under capabilities/
        from zrb.llm.capabilities.hook import HookEvent, HookResult
    except ImportError:
        from zrb.llm.hook import HookEvent, HookResult

    def unless_nested(hook):
        """*hook*, skipped for a run that another run started.

        zrb marks those with `nested_run` on every hook payload. A run a hook starts — the
        memory reviewer, a sub-agent, a skill — is not the conversation: painting its state
        leaves the window saying the user's turn is still running, because nothing tells it
        idle when that run ends, and it says so until the user speaks again. Emotion is the
        same kind of thing, so it is wrapped the same way. An older zrb marks nothing here,
        and then nothing is skipped.
        """

        async def hook_unless_nested(context):
            data = getattr(context, "event_data", None)
            if isinstance(data, dict) and data.get("nested_run"):
                return HookResult()
            return await hook(context)

        return hook_unless_nested

    async def paint(state: str) -> None:
        """Put *state* on the page, and the caption it says while she is not speaking."""
        await asyncio.to_thread(send, {"type": "state", "value": state})
        if SUBTITLE:
            # The state is also the caption: the page puts it up once the sentence on screen
            # has gone, so the long silences of a tool call still say what is happening.
            await asyncio.to_thread(
                send, {"type": "status", "text": STATUS.get(state, "")}
            )

    def to(state: str):
        async def hook(context):
            await paint(state)
            if (
                context.event == HookEvent.SESSION_START
                and not _resumes_conversation(context)
                and await asyncio.to_thread(consents, "greeting")
            ):
                # The pool, not a file name: `greeting/` is a folder of your own clips, and the page
                # plays one of them at random. `actions/Greeting.vrma` still works, as the fallback
                # the README used to ask for.
                await asyncio.to_thread(send, {"type": "action", "value": "greeting"})
            return HookResult()

        return hook

    for state, events in {
        "thinking": [
            HookEvent.USER_PROMPT_SUBMIT,
            HookEvent.POST_TOOL_USE,
            HookEvent.POST_TOOL_USE_FAILURE,
        ],
        "tool": [HookEvent.PRE_TOOL_USE],
        "attention": [HookEvent.NOTIFICATION],
        "permission": [HookEvent.PERMISSION_REQUEST],
        "idle": [HookEvent.STOP, HookEvent.STOP_FAILURE, HookEvent.SESSION_START],
    }.items():
        hooks.add_hook(unless_nested(to(state)), events=events)

    # The approval wait has its own end. Without this, the "permission" state that
    # PermissionRequest sets stays until the tool finishes — PostToolUse fires at execution, not
    # approval — so she holds the asking-for-permission posture for the whole call. The caption
    # has to move with it: the page keeps the last status line up until another one arrives, so a
    # bare state left "(waiting for your answer…)" over a tool that had been running a minute.
    # Older zrb has no such event, and then nothing here changes.
    resolved = getattr(HookEvent, "PERMISSION_RESOLVED", None)
    if resolved is not None:

        async def answered(context):
            data = getattr(context, "event_data", None)
            approved = data.get("approved") if isinstance(data, dict) else None
            if approved is None:  # nobody answered: whatever happens next sets the state
                return HookResult()
            await paint("tool" if approved else "thinking")
            return HookResult()

        hooks.add_hook(unless_nested(answered), events=[resolved])

    # zrb's Emotion hook (ZRB_LLM_EMOTION_ENABLED): a VRM preset name, from the user's
    # prompt or zrb's reply. Older zrb has no such event.
    emotion = getattr(HookEvent, "EMOTION", None)
    if emotion is not None:

        async def feel(context):
            message = {
                "type": "emotion",
                "value": context.emotion,
                "source": context.emotion_source,
            }
            await asyncio.to_thread(send, message)
            return HookResult()

        hooks.add_hook(unless_nested(feel), events=[emotion])

    # The page's history: the words the user sent and the reply she gave. A page showed only what she was
    # doing -- a state and a caption -- so a phone that was not at the keyboard during a turn had no way to
    # read it afterwards. `last_assistant_message` is what zrb's own speech reads when a turn ends, so the
    # page shows the words the voice said rather than a second rendering of them. A page that connects
    # later reads the list back off the server (`_replay`), so nothing here reads zrb's history files.
    async def add_turn(role: str, text: "str | None") -> HookResult:
        if text and text.strip():  # a turn with no words says nothing to a page
            await asyncio.to_thread(send, {"type": "message", "role": role, "text": text})
        return HookResult()

    async def user_turn(context):
        return await add_turn("user", context.prompt)

    async def reply_turn(context):
        return await add_turn("assistant", context.last_assistant_message)

    hooks.add_hook(unless_nested(user_turn), events=[HookEvent.USER_PROMPT_SUBMIT])
    hooks.add_hook(unless_nested(reply_turn), events=[HookEvent.STOP])

    # A tool call in the same sheet. The page carried the words of a turn and nothing of the
    # work between them, so a turn of thirty calls and one closing sentence read like a turn
    # that did nothing -- worst on a phone, which is where the sheet is read. One entry per
    # call: the tool, then the words it gave for itself. None of the result, on purpose: the
    # reply says what came of it, and a log of output would bury the conversation under it.
    async def tool_call(context):
        name = (getattr(context, "tool_name", "") or "").strip()
        if not name:  # a zrb too old to name the tool: the caption is all there is to say
            return HookResult()
        said = _digest(getattr(context, "tool_input", None))
        return await add_turn("tool", f"{name} · {said}" if said else name)

    hooks.add_hook(unless_nested(tool_call), events=[HookEvent.PRE_TOOL_USE])

    # `/clear` starts a new zrb session, and the sheet is the old one's conversation: left alone it
    # reads as if the new session had begun mid-thought, and a phone that typed the command would
    # see nothing happen. zrb fires PostCommand for a command it ran, from the keyboard or from the
    # page's own text box; the page empties when that command was a clear.
    async def session_command(context):
        data = getattr(context, "event_data", None)
        if isinstance(data, dict) and _is_clear(data.get("command")):
            await asyncio.to_thread(send, {"type": "session", "reset": True})
        return HookResult()

    post_command = getattr(HookEvent, "POST_COMMAND", None)
    if post_command is not None:  # a zrb without command hooks has no `/clear` either
        hooks.add_hook(unless_nested(session_command), events=[post_command])
