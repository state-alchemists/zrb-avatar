"""Audio between a page and whatever this machine runs: four routes, a reader for each direction.

Her voice goes to every page that has it open, and each page silences itself; the microphone is one
page's alone. So this module is the hand-over and nothing more. It knows sample rates, how much to
hold and that a slow reader loses the past rather than the present; it knows nothing about speech,
transcription or a model.

Two directions, named from the page's side, as the board's plan names them:

* **in** — `POST /audio` takes the page's microphone, `GET /audio/in` hands it to zrb's dictation.
  One format, 16 kHz mono 16-bit, because that is what speech-to-text wants and what the page can
  be asked to make. A request in any other format is refused rather than transcribed as noise.
* **out** — `POST /say` takes what zrb's speech player made, `GET /audio/out` hands it to a page.
  The rate is the backend's own, so it is declared with each sentence and read out of the stream's
  headers. A sentence at a rate the open streams are not at ends them all; the pages connect again
  and read the new rate. Raw PCM has nowhere to put a rate mid-stream, and pretending otherwise
  would play a sentence at the wrong pitch instead of one frame late.

The microphone has one reader, and a new one replaces the last (`start_reading`): two would halve
the audio between them and neither would transcribe a sentence. Her voice has one reader per open
page (`start_reading_outbound`), because two screens are normal now -- a laptop and a phone -- and a
sentence belongs on both of them at once; a page that wants none ends its own stream, and that is
what its own button turns off. Every queue here is bounded, and a full one drops its oldest block. A
page that stalls, or a zrb whose reader has gone, must not grow this process a second at a time; what
is lost is audio already too old to be spoken over.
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

# How many pages may read her voice at once. Two screens are normal -- a laptop and a phone -- and a
# room has a handful, so eight is past every honest page and still a bound: every registered page is
# a queue her speech is copied into, and the page id comes from whoever called. Without the number,
# `GET /audio/out?page=<anything>` repeated is a way to make this process grow one queue per request.
MAX_OUTBOUND_PAGES = 8


class TooManyPages(RuntimeError):
    """A page asked to hear her when every page that may already is."""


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


_channels_lock = threading.Lock()

# The page's microphone: one channel, one reader, and a new reader replaces the last. Dictation wants
# one stream, so this is the one direction that is not kept per page.
_inbound: "Channel" = _new_channel(INBOUND_RATE)
# Her voice: one channel per page that has it open, keyed by the id that page gave at
# /events?page=<id> -- the same id its camera report carries, because a page already has one name
# here and a second one would be a second thing to keep in step. Every block of speech is copied into
# every one of them, and each holds its own `KEEP_SECONDS`: a page that has stopped reading drops the
# past by itself and cannot make this process grow on behalf of the pages that are keeping up.
_outbound: dict[str, "Channel"] = {}
# What is said while no page is reading it. A stream that ended -- because the page asked again after
# its screen woke, or because a new rate ended every stream at once -- leaves a page a moment before
# it is reading again, and the speech made in that moment must not go with the reader that left. One
# channel, because it belongs to whoever asks next: a channel kept per page would be kept for a page
# that may never come back.
_waiting_outbound: "Channel" = _new_channel(DEFAULT_OUTBOUND_RATE)
# The rate the last sentence was made at, and the lock that makes reading and writing it one step.
# None until zrb's speech has said something on this run.
_outbound_format: dict[str, int | None] = {"rate": None}
# How many requests hold the microphone route, so a page can be told whether a press would be heard.
# Counted rather than kept as one flag because a replaced reader ends after the one that replaced it
# has already started, and its end must not say nobody is listening.
_microphone_readers = 0


def start_reading(direction: str) -> Channel:
    """Become the only reader of the page's microphone, replacing whoever was.

    One reader is the point: two would halve the audio between them and neither would transcribe a
    sentence, and a page that reloaded would otherwise leave a thread behind that takes the next
    block and writes it to a socket nobody is reading. The reader is handed a fresh channel, and
    writers always reach whichever channel is current, so a reader that was replaced has nothing
    left to take and ends on its own timeout. Her voice is not this way (`start_reading_outbound`):
    every open page reads it, and none of them takes it from the others.
    """
    global _microphone_readers
    with _channels_lock:
        if direction != "in":
            raise ValueError(f"only the microphone has one reader; got {direction!r}")
        _microphone_readers += 1
        return _swap_inbound()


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
    a session in hands-free holds the route open for as long as it is on, and zrb's own push-to-talk
    holds it between its two presses. Either way a page's words reach it.
    """
    with _channels_lock:
        return _microphone_readers > 0


def _swap_inbound() -> "Channel":
    """A fresh microphone channel in place of the one there; call with `_channels_lock` held.

    What was waiting is carried over rather than dropped: a page whose stream just ended re-asks at
    once, and the words already said into it must not go with the reader that left. It is one
    hand-over inside one lock, so nothing can be written into the channel being replaced between
    reading it and swapping it.
    """
    global _inbound
    previous = _inbound
    _inbound = _new_channel(INBOUND_RATE)
    for block in previous.drain():
        _inbound.put(block)
    previous.close()  # the reader it had is over: it is told, rather than left to time out
    return _inbound


def start_reading_outbound(page_id: str) -> tuple["Channel", int]:
    """Register *page_id* as a reader of her speech: its channel, and the rate it is made at.

    One channel per open page is why two pages no longer take her voice from each other: every block
    is copied into all of them (`put_outbound`), so a sentence plays on every screen at once, and a
    page that wants quiet ends its own stream rather than silencing the room.

    The two come out together because the page learns its rate from the response's headers. A
    sentence at another rate ends every page's stream under `put_outbound`, so a reader that read the
    rate and took the channel in two steps could name one rate over the blocks of the other -- and
    the page would play the sentence at the wrong pitch. One lock, so the pair always describes the
    same stream; a rotation after this returns ends this stream rather than changing its rate.

    A page that is here again after its stream ended -- the usual case, since its own response
    ending is what makes it ask -- is handed what was said in between. That is the hand-over this
    module has always done for a page that reloads mid-sentence: with nothing reading, the speech was
    kept (`_waiting_outbound`) for whoever asked next, and a stream that ended left what it had not
    played there too. A page registering for the first time, or one that registers while another page
    is reading, starts at the next block instead: what is already gone was read by somebody else, and
    a sentence spliced onto the front of a channel that never heard its start is a word with its
    first syllable missing.

    The registry is bounded by `MAX_OUTBOUND_PAGES` and raises `TooManyPages` rather than growing:
    every page in it is a queue her words are copied into, and the id comes from whoever called, so
    the pages past the cap are told no instead of being handed a queue nothing will ever close.
    """
    global _waiting_outbound
    with _channels_lock:
        if page_id not in _outbound and len(_outbound) >= MAX_OUTBOUND_PAGES:
            raise TooManyPages(
                f"{len(_outbound)} pages are already reading her voice, which is as many as this "
                "server gives"
            )
        rate = _outbound_format["rate"] or DEFAULT_OUTBOUND_RATE
        channel = _new_channel(rate)
        for block in _waiting_outbound.drain():
            channel.put(block)
        _waiting_outbound = _new_channel(rate)  # drained: the next page to wait gets its own
        previous = _outbound.get(page_id)
        if previous is not None:
            # The same page asking twice: its older stream is over, and what that stream had not read
            # yet is this page's, not another page's.
            for block in previous.drain():
                channel.put(block)
            previous.close()
        _outbound[page_id] = channel
        return channel, rate


def end_reading_outbound(page_id: str, channel: "Channel") -> None:
    """The out stream of *page_id* has ended, however it ended.

    Called from the route's `finally`, so a stream that failed to write unregisters as surely as one
    that was closed, and the registry holds only the pages that are reading now: no channel outlives
    the page that asked for it. The channel is the one this stream was handed, because a page that
    asks again after the rate changed -- or opens a second stream while the first is still closing --
    has a newer channel under the same id by then, and the end of the older one is not the end of it.

    What it had not played yet goes back to `_waiting_outbound` when no other page is reading, so the
    page that asks again -- a screen waking is the usual case, and it asks within milliseconds --
    hears the sentence from where it stopped, which is the hand-over a page that reloads mid-sentence
    has always had. When another page is still reading, the leftover is dropped instead: that page is
    playing this sentence, and this one comes back at the next block rather than at a fragment of a
    word that would be its alone. A rate change does not come here with anything to return: every
    channel has already been closed and emptied, because a block of the old rate plays wrong.
    """
    with _channels_lock:
        if _outbound.get(page_id) is not channel:
            return
        del _outbound[page_id]
        if _outbound:
            return
        for block in channel.drain():
            _waiting_outbound.put(block)


def put_inbound(pcm: bytes) -> None:
    """One block of the page's microphone, for zrb's dictation to read."""
    if not pcm:
        return
    with _channels_lock:  # held across the put: a hand-over must not lose this block
        _inbound.put(pcm)


def take_inbound(timeout: float) -> bytes | None:
    """The next block of the page's microphone, or None when nothing came in *timeout*."""
    with _channels_lock:  # the channel, not the lock: a reader waits outside it
        channel = _inbound
    return channel.take(timeout)


def put_outbound(pcm: bytes, rate: int) -> None:
    """One block of what zrb made, and the rate it was made at, copied to every page to play.

    A new rate ends every page's stream at once. The pages learn their rate from the response's
    headers, so a sentence at another rate cannot go into a stream already open: each stream ends,
    each page asks again, and reads the rate with it. Ending them here rather than as each stream
    writes is what keeps the first block of the new sentence -- a writer that noticed the change on
    its way out would have to throw that block away, or play it at the old rate's pitch.

    Copied, not handed round: a channel per page is what makes a page that has stalled lose its own
    past instead of everybody's, and a block is bytes rather than a queue slot, so the copy costs the
    length of the sentence and nothing else.
    """
    global _waiting_outbound
    with _channels_lock:  # held across the put, as `put_inbound`'s is
        if _outbound_format["rate"] not in (None, rate):
            # The old backlog goes with the old rate: those blocks would play at this sentence's
            # pitch. Every stream is ended so every page asks again now -- for the rate this sentence
            # is being made at -- rather than after a read timeout with silence in between, and the
            # registry is emptied because each page's channel is now one nobody reads: the page that
            # asks again registers a fresh one.
            for channel in _outbound.values():
                channel.close()
            _outbound.clear()
            _waiting_outbound = _new_channel(rate)
        _outbound_format["rate"] = rate
        if not pcm:
            return
        if _outbound:
            for channel in _outbound.values():
                channel.put(pcm)
        else:  # nobody is reading: kept for the page whose stream is about to be asked for again
            _waiting_outbound.put(pcm)


def outbound_rate() -> int | None:
    """The rate the last sentence was made at, or None if nothing has been said yet."""
    with _channels_lock:
        return _outbound_format["rate"]


def silence(rate: int) -> bytes:
    """One frame of silence at *rate*, as 16-bit mono samples.

    The ping a quiet queue is answered with: nothing is heard, and a page that has closed its tab
    is found by the write failing rather than never being looked for.
    """
    return b"\x00" * (rate * SAMPLE_WIDTH * CHANNELS * FRAME_MILLISECONDS // 1000)


def is_supported_rate(rate: int) -> bool:
    """Whether *rate* is a sample rate audio can be at."""
    return MIN_RATE <= rate <= MAX_RATE
