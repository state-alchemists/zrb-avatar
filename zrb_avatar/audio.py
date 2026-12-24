"""Audio between a page and whatever this machine runs: four routes, a reader for each direction.

Her voice is one page's at a time, and the page that presses its voice button has it
(`claim_outbound`). A page that asks for the stream is that page asking again -- after a reload, a
rate change, a screen waking -- so asking is not taking, and her voice moves only on a press. What
was made while the page that had her was between streams waits in the channel the next press hands
over. This module knows sample rates, how much to hold and that a slow reader loses the past rather
than the present; it knows nothing about speech, transcription or a model.

Two directions, named from the page's side, as the board's plan names them:

* **in** — `POST /audio` takes the page's microphone, `GET /audio/in` hands it to zrb's dictation.
  One format, 16 kHz mono 16-bit, because that is what speech-to-text wants and what the page can
  be asked to make. A request in any other format is refused rather than transcribed as noise.
* **out** — `POST /say` takes what zrb's speech player made, `GET /audio/out?page=<id>` hands it to
  the page that holds her voice. The rate is the backend's own, so it is declared with each sentence
  and read out of the stream's headers. A sentence at a rate the open stream is not at ends that
  stream; the page asks again and reads the new rate, and her voice is still its own, because a rate
  is not a hand. Raw PCM has nowhere to put a rate mid-stream, and pretending otherwise would play
  the sentence at the wrong pitch instead of one frame late.

Each direction has one reader. The microphone's is replaced by whoever asks for it (`start_reading`);
her voice's is only ever the page that holds her (`start_reading_outbound`). Both queues are
bounded, and a full one drops its oldest block. A page that stalls, or a zrb whose reader has gone,
must not grow this process a second at a time; what is lost is audio already too old to be spoken
over.
"""

import threading
import time
from collections import deque

# What dictation wants: 16-bit mono at 16 kHz is what every speech-to-text backend zrb reaches
# takes, and a page resampling to it is one line of AudioWorklet.
INBOUND_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1

# The rate a page assumes when nothing has been said yet on the machine it joined. Gemini renders
# at 24 kHz and most Pipecat services follow their voice; this is only the header a page reads
# before the first sentence, so it has to be a rate zrb might well use next.
DEFAULT_OUTBOUND_RATE = 24000

# Sample rates speech can have. Outside them is a broken or hostile header, and the page would be
# asked to configure an AudioContext that cannot exist (zrb holds its own to these bounds).
MIN_RATE = 1000
MAX_RATE = 384000

# How much audio a queue holds before it starts dropping, as a length of audio rather than a number
# of blocks: a block is whatever a writer handed over, and the page's microphone is a tenth of a
# second while one of her sentences can be most of one. Two seconds is past every reader's latency by
# an order of magnitude, so a full queue is a reader that has stopped.
KEEP_SECONDS = 2.0

# One frame, for the silence a quiet queue is answered with: 20 ms is what a page's ring buffer
# already works in, and silence is inaudible at any size.
FRAME_MILLISECONDS = 20

# How long a reader waits on its queue before writing that silence. It doubles as the notice that
# the far end has gone: raw PCM has no comment syntax, so nothing else can be sent to find out.
PING_SECONDS = 15.0

# The most one measured request body may be. A chunked body is a microphone and has no limit; a
# measured one is a fallback for a browser that will not stream, and 32 seconds of this format is
# already more than a fallback frame should be.
MAX_BODY_BYTES = 1_000_000


class Channel:
    """One direction of audio: blocks in, blocks out, and a cap that drops the oldest."""

    def __init__(
        self,
        keep_seconds: float = KEEP_SECONDS,
        bytes_per_second: int = INBOUND_RATE * SAMPLE_WIDTH * CHANNELS,
    ) -> None:
        # A cap in bytes, not in blocks: a block is whatever a writer handed over, so counting blocks
        # made `KEEP_SECONDS` mean a different length of audio per direction -- twenty of the page's
        # hundred-millisecond microphone blocks are two seconds, while two of them are a fifth of one.
        self._keep = max(1, int(keep_seconds * bytes_per_second))
        self._blocks: "deque[bytes]" = deque()
        self._held = 0  # bytes waiting, so the cap is measured rather than counted
        self._changed = threading.Condition()
        self._ended = threading.Event()

    def put(self, pcm: bytes) -> None:
        """Add *pcm*, dropping the oldest blocks to make room when full.

        Dropping is the point: a reader that cannot keep up must not be handed a backlog it will
        spend the next sentence working through. What goes is audio from before now. The block
        arriving is never dropped for being long, though -- a sentence handed over whole carries
        words, and losing its start loses them.
        """
        with self._changed:
            self._blocks.append(pcm)
            self._held += len(pcm)
            while self._held > self._keep and len(self._blocks) > 1:
                self._held -= len(self._blocks.popleft())
            self._changed.notify()

    def take(self, timeout: float) -> bytes | None:
        """The next block, waiting up to *timeout*; None when nothing came or this channel ended."""
        deadline = time.monotonic() + timeout
        with self._changed:
            while not self._blocks:
                if self._ended.is_set():
                    return None
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._changed.wait(left)
            pcm = self._blocks.popleft()
            self._held -= len(pcm)
            return pcm

    def close(self) -> None:
        """End this channel: a reader waiting in `take` wakes now, not at the end of its timeout.

        A reader that has been replaced has nothing more to write, and the page asks again as soon
        as its response ends -- so the end is the answer, and waiting out a fifteen-second read
        timeout is fifteen seconds of silence in the middle of a conversation.
        """
        with self._changed:
            self._ended.set()
            self._changed.notify_all()

    @property
    def ended(self) -> bool:
        """Whether `close` has ended this channel."""
        return self._ended.is_set()

    def clear(self) -> None:
        """Throw away what is waiting, so the next reader starts at now."""
        with self._changed:
            self._blocks.clear()
            self._held = 0

    def drain(self) -> list[bytes]:
        """Every block waiting, oldest first, leaving the channel empty."""
        with self._changed:
            blocks = list(self._blocks)
            self._blocks.clear()
            self._held = 0
            return blocks


def _new_channel(rate: int) -> Channel:
    """A channel holding `KEEP_SECONDS` of audio at *rate*."""
    return Channel(bytes_per_second=rate * SAMPLE_WIDTH * CHANNELS)


_channels: dict[str, Channel] = {
    "in": _new_channel(INBOUND_RATE),
    "out": _new_channel(DEFAULT_OUTBOUND_RATE),
}
_channels_lock = threading.Lock()
# The rate the last sentence was made at, and the lock that makes reading and writing it one step.
# None until zrb's speech has said something on this run.
_outbound_format: dict[str, int | None] = {"rate": None}
# How many requests hold the microphone route, so a page can be told whether a press would be heard.
# Counted rather than kept as one flag because a replaced reader ends after the one that replaced it
# has already started, and its end must not say nobody is listening.
_microphone_readers = 0
# The page that holds her voice, by the id it mints for itself at load; None while no page does.
_outbound_owner: str | None = None


def start_reading(direction: str) -> Channel:
    """Become the only reader of the page's microphone (``"in"``), replacing whoever was.

    Two readers would halve the audio between them and neither would transcribe a sentence — and a
    page that reloaded would otherwise leave a thread behind that takes the next block and writes it
    to a socket nobody is reading. The reader is handed a fresh channel, and writers always reach
    whichever channel is current, so a reader that was replaced has nothing left to take and ends on
    its own timeout.

    Only the microphone: her voice is one page's by a press, and a reader that could take the
    channel without one would be a second way in behind the ownership (`start_reading_outbound`).
    """
    global _microphone_readers
    if direction != "in":
        raise ValueError(f"only the microphone has one reader; got {direction!r}")
    with _channels_lock:
        _microphone_readers += 1
        return _swap_channel(direction)


def end_reading(direction: str) -> None:
    """One request has stopped holding *direction*.

    Called however the request ended, so a route that failed says so as plainly as one that closed.
    """
    global _microphone_readers
    with _channels_lock:
        if direction == "in" and _microphone_readers > 0:
            _microphone_readers -= 1


def is_microphone_being_read() -> bool:
    """Whether anything is reading the page's microphone, so a press on it would be heard.

    This is the whole of "zrb is listening", and it says nothing about how zrb came to be listening:
    a session in hands-free holds the route open for as long as it is on, and zrb's own on-demand recording
    holds it between its two presses. Either way a page's words reach it.
    """
    with _channels_lock:
        return _microphone_readers > 0


def start_reading_outbound(page_id: str) -> tuple["Channel", int] | None:
    """Her voice's stream for *page_id*, or None when she is not this page's to read.

    A page opens this after pressing its voice button, and might be opening it again because a rate
    change ended the last one or a screen woke: either way it is the same page reading, not a page
    taking her. Who holds her voice is `claim_outbound`'s and `release_outbound`'s alone, and the
    stream is served to that page and to no other -- a stream that could take her would hand her
    straight back to the page whose voice a press had just taken away.

    The channel and the rate come out together because the page learns its rate from the response's
    headers, and a rate read apart from the channel it belongs to is a sentence played at the wrong
    pitch. One lock, so the pair always describes the same stream; a rotation after this returns
    ends this stream rather than changing its rate.

    What the last stream had not played carried over in `_swap_channel`: a page that asks again
    finishes the sentence it was hearing, and a page that took her voice mid-sentence hears the
    rest of it.
    """
    with _channels_lock:
        if _outbound_owner != page_id:
            return None
        channel = _swap_channel("out")
        return channel, _outbound_format["rate"] or DEFAULT_OUTBOUND_RATE


def claim_outbound(page_id: str) -> None:
    """*page_id* has pressed its voice button: her voice is this page's from now on.

    Ownership moves here and nowhere else. A reload is not a press (Go, 2026-12-06), and neither is
    the ask a rate change or a woken screen makes, so a page comes back to her voice by pressing its
    button and not by loading itself.

    The stream the page that had her was reading ends now rather than at its next read timeout, and
    what it had not played stays in the channel: a sentence begun on the laptop is finished on the
    phone. When no page held her, nothing was being heard, so the press starts at now.
    """
    global _outbound_owner
    with _channels_lock:
        if _outbound_owner == page_id:
            return  # already this page's: a second press changes nothing about the stream it reads
        if _outbound_owner is None:
            _channels["out"].clear()  # nobody was hearing her: this press starts at now
        _outbound_owner = page_id
        _channels["out"].close()  # the page that had her is told, not left to time out


def release_outbound(page_id: str) -> bool:
    """*page_id* has let her voice go: its button was pressed off, or the page itself is gone.

    False when her voice was not this page's to let go. What was waiting -- the last of a sentence,
    or words made while nobody was reading -- is dropped: a page that pressed off does not come back
    to the middle of a sentence somebody else was hearing.
    """
    global _outbound_owner
    with _channels_lock:
        if _outbound_owner != page_id:
            return False
        _outbound_owner = None
        _channels["out"].clear()
        _channels["out"].close()  # a reader still on it ends now rather than at its read timeout
        return True


def outbound_owner() -> str | None:
    """The page that holds her voice right now, or None when no page does."""
    with _channels_lock:
        return _outbound_owner


def _swap_channel(direction: str) -> "Channel":
    """A fresh channel in place of the one there; call with `_channels_lock` held.

    What was waiting is carried over rather than dropped: a page whose stream just ended re-asks at
    once, and the sentence already made for it must not go with the reader that left. It is one
    hand-over inside one lock, so nothing can be written into the channel being replaced between
    reading it and swapping it.
    """
    previous = _channels[direction]
    rate = (
        INBOUND_RATE
        if direction == "in"
        else _outbound_format["rate"] or DEFAULT_OUTBOUND_RATE
    )
    channel = _new_channel(rate)
    for block in previous.drain():
        channel.put(block)
    _channels[direction] = channel
    previous.close()  # the reader it had is over: it is told, rather than left to time out
    return channel


def put_inbound(pcm: bytes) -> None:
    """One block of the page's microphone, for zrb's dictation to read."""
    if not pcm:
        return
    with _channels_lock:  # held across the put: a hand-over must not lose this block
        _channels["in"].put(pcm)


def take_inbound(timeout: float) -> bytes | None:
    """The next block of the page's microphone, or None when nothing came in *timeout*."""
    return _current_channel("in").take(timeout)


def put_outbound(pcm: bytes, rate: int) -> None:
    """One block of what zrb made, and the rate it was made at, for the page to play.

    A new rate opens a new stream. The page learns its rate from the response's headers, so a
    sentence at another rate cannot go into the stream already open: that stream ends, the page asks
    again, and reads the rate with it. Rotating here rather than as the stream writes is what keeps
    the first block of the new sentence — a writer that noticed the change on its way out would have
    to throw that block away, or play it at the old rate's pitch. Her voice stays the page's it was:
    this ends a stream, not an ownership.
    """
    with _channels_lock:  # held across the put, as `put_inbound`'s is
        if _outbound_format["rate"] not in (None, rate):
            # A new stream, and the old backlog goes with the old rate: those blocks would play at
            # this sentence's pitch if they were carried over. The reader still on it is told its
            # stream is over, so it ends now and the page asks again -- for the rate this sentence
            # is being made at -- rather than after a read timeout with silence in between.
            previous = _channels["out"]
            _channels["out"] = _new_channel(rate)
            previous.close()
        _outbound_format["rate"] = rate
        if pcm:
            _channels["out"].put(pcm)


def outbound_rate() -> int | None:
    """The rate the last sentence was made at, or None if nothing has been said yet."""
    with _channels_lock:
        return _outbound_format["rate"]


def _current_channel(direction: str) -> Channel:
    with _channels_lock:
        return _channels[direction]


def silence(rate: int) -> bytes:
    """One frame of silence at *rate*, as 16-bit mono samples.

    The ping a quiet queue is answered with: nothing is heard, and a page that has closed its tab
    is found by the write failing rather than never being looked for.
    """
    return b"\x00" * (rate * SAMPLE_WIDTH * CHANNELS * FRAME_MILLISECONDS // 1000)


def is_supported_rate(rate: int) -> bool:
    """Whether *rate* is a sample rate audio can be at."""
    return MIN_RATE <= rate <= MAX_RATE
