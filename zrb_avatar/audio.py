"""Audio between a page and whatever this machine runs: four routes, a reader for each direction.

One page holds her voice at a time, and the microphone is one page's alone. So this module is the
hand-over and nothing more: who is reading, and what is carried to whoever reads next. It knows
sample rates, how much to hold and that a slow reader loses the past rather than the present; it
knows nothing about speech, transcription or a model.

Two directions, named from the page's side, as the board's plan names them:

* **in** — `POST /audio` takes the page's microphone, `GET /audio/in` hands it to zrb's dictation.
  One format, 16 kHz mono 16-bit, because that is what speech-to-text wants and what the page can
  be asked to make. A request in any other format is refused rather than transcribed as noise.
* **out** — `POST /say` takes what zrb's speech player made, `GET /audio/out` hands it to a page.
  The rate is the backend's own, so it is declared with each sentence and read out of the stream's
  headers. A sentence at a rate the open stream is not at ends it; the page connects again and
  reads the new rate. Raw PCM has nowhere to put a rate mid-stream, and pretending otherwise would
  play a sentence at the wrong pitch instead of one frame late.

The microphone has one reader, and a new one replaces the last (`start_reading`). Her voice has one
reader too, and which page it is changes only when a page asks for it
(`start_reading_outbound`): a page that presses its voice button takes her voice from the page that
had it, and the page that lost it is told. Every queue here is bounded, and a full one drops its
oldest block. A page that stalls, or a zrb whose reader has gone, must not grow this process a
second at a time; what is lost is audio already too old to be spoken over.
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


_channels_lock = threading.Lock()

# The page's microphone: one channel, one reader, and a new reader replaces the last. Dictation wants
# one stream, so this is the one direction that is not kept per page.
_inbound: "Channel" = _new_channel(INBOUND_RATE)
# Her voice: one channel, and the page that holds it. Which page that is changes only when a page
# asks for it (`start_reading_outbound`), by the id it gave at /events?page=<id> -- the same id its
# camera report carries, because a page already has one name here and a second one would be a second
# thing to keep in step. A rate change does not move it: the channel is ended and the one page that
# had it is served again, at the new rate. `None` when no page holds her voice.
_outbound: "Channel | None" = None
_outbound_owner: str | None = None
# What is said while no page is reading it. A stream that ended -- because the page asked again after
# its screen woke, or because a new rate ended it -- leaves the page a moment before it is reading
# again, and the speech made in that moment must not go with the reader that left.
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
    left to take and ends on its own timeout. Her voice is read the same way -- one reader, and a
    new one replaces the last -- but which page holds it is remembered, because the page that lost
    it must be told rather than left to find out and ask again (`start_reading_outbound`).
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


def claim_outbound(page_id: str) -> None:
    """*page_id* has pressed its voice button: her voice is this page's from now on.

    Ownership moves here and nowhere else. A stream asking for her voice is served only the page
    that already holds it (`start_reading_outbound`), because the page that has just lost her asks
    again the moment its response ends -- that is the one thing its pump otherwise does -- so a
    stream that could take her would hand her straight back to the page a hand just displaced. The
    press is the claim; a reload is not one, and neither is the re-ask a rate change or a woken
    screen brings (Go, 2026-12-06: her voice comes back by pressing its button, not by loading a
    page).

    The channel the displaced page was reading is closed rather than left to its read timeout, and
    what it had not played comes over to the page taking it: the rest of a sentence is hers to
    finish, wherever it is being heard from.
    """
    global _outbound, _outbound_owner
    with _channels_lock:
        if _outbound_owner == page_id:
            return  # already this page's: a second press changes nothing about the stream it reads
        if _outbound is not None:
            for block in _outbound.drain():
                _waiting_outbound.put(block)
            _outbound.close()  # whoever had it is over: told now, not at a read timeout
            _outbound = None
        _outbound_owner = page_id


def start_reading_outbound(page_id: str) -> tuple["Channel", int] | None:
    """Her voice's stream for *page_id*, or None when she is not that page's to read.

    A page opens this stream with every one of its asks -- its press, its re-ask after a rate
    change, its re-ask after a screen woke -- and only the page that holds her voice is served.
    The claim is `claim_outbound`, and it is a press: a stream that could take her would give her
    back to whichever page asked next, which is exactly the page that has just lost her.

    A rate change does not move her voice either: `put_outbound` ends the channel and empties it,
    the page that holds her voice asks again for the rate this sentence is made at, and is served
    it -- still the one whose voice it is.

    The two come out together because the page learns its rate from the response's headers, and a
    rate read apart from the channel it belongs to is a sentence played at the wrong pitch. One lock,
    so the pair always describes the same stream.

    What the reader before had not played is carried over, which is the hand-over this module has
    always done: a page whose stream ended asks again at once and hears the sentence from where it
    stopped, and a page that takes her voice mid-sentence hears the rest of it. A stream that ended
    left its own leftover in `_waiting_outbound`, and that comes over first, since it is older.
    """
    global _outbound, _waiting_outbound
    with _channels_lock:
        if _outbound_owner != page_id:
            return None  # asking is not taking: whoever holds her keeps her until a hand presses
        rate = _outbound_format["rate"] or DEFAULT_OUTBOUND_RATE
        channel = _new_channel(rate)
        for block in _waiting_outbound.drain():
            channel.put(block)
        _waiting_outbound = _new_channel(rate)  # drained: the next page to wait gets its own
        if _outbound is not None:
            for block in _outbound.drain():
                channel.put(block)
            _outbound.close()  # whoever had it is over: told now, not at the end of a read timeout
        _outbound = channel
        return channel, rate


def end_reading_outbound(page_id: str, channel: "Channel") -> None:
    """The out stream of *page_id* has ended, however it ended.

    Called from the route's `finally`, so a stream that failed to write carries back what it had not
    played as surely as one that was closed. The channel is the one this stream was handed, because a
    page that asked again -- or one that took her voice from this page -- has a newer channel by
    then, and the end of an older one is not the end of hers: only a channel that is still the one
    serving her has anything to hand over.

    Her voice does not end with the stream. A response ends for reasons that are not a decision -- a
    screen locking, a network's moment, the rate a new sentence is made at -- and each of those is
    followed by the same page asking again a moment later, so the page keeps her until a hand presses
    (`release_outbound`) or the page itself goes (the server lets her go when a page's event stream
    ends). That is the other half of Go's rule of 2026-12-06: a reload claims nothing, and a stream
    that merely ended took nothing away.

    What it had not played goes back to `_waiting_outbound`, for the page that asks again: a screen
    waking is the usual case, and it asks within milliseconds. A rate change does not come here with
    anything to return -- `put_outbound` has already closed and emptied the channel, because a block
    of the old rate plays wrong.
    """
    global _outbound
    with _channels_lock:
        if _outbound is not channel:
            return
        _outbound = None
        for block in channel.drain():
            _waiting_outbound.put(block)


def release_outbound(page_id: str) -> bool:
    """*page_id* has let her voice go: its button was pressed off, or the page itself is gone.

    False when her voice was not this page's to let go -- a displaced page's stream ends too, and
    says nothing about whose she is.

    What the page had not played is dropped rather than handed over: nobody asked for the rest of
    that sentence next, and a page that presses for her voice should hear what is said from then on,
    not the fragment a page that closed its tab was in the middle of.
    """
    global _outbound, _outbound_owner
    with _channels_lock:
        if _outbound_owner != page_id:
            return False
        if _outbound is not None:
            _outbound.close()  # the stream is told now, rather than at the end of a read timeout
            _outbound = None
        # And what a stream that ended had handed back: those frames are the end of this page's
        # sentence, and the page that presses next was not there for it. Left in place, they would be
        # drained into the next page's stream as hers (review of #53).
        _waiting_outbound.drain()
        _outbound_owner = None
        return True


def outbound_owner() -> str | None:
    """The page that holds her voice right now, or None when no page does."""
    with _channels_lock:
        return _outbound_owner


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
    """One block of what zrb made, and the rate it was made at, for the page that has her voice.

    A new rate ends that page's stream. The page learns its rate from the response's headers, so a
    sentence at another rate cannot go into the stream already open: the stream ends, the page asks
    again, and reads the rate with it. Ending it here rather than as the stream writes is what keeps
    the first block of the new sentence -- a writer that noticed the change on its way out would have
    to throw that block away, or play it at the old rate's pitch. The voice stays that page's: this
    ends a channel, not an ownership, and the page that asks again is the same page it was.
    """
    global _outbound, _waiting_outbound
    with _channels_lock:  # held across the put, as `put_inbound`'s is
        if _outbound_format["rate"] not in (None, rate):
            # The old backlog goes with the old rate: those blocks would play at this sentence's
            # pitch. The stream is ended so its page asks again now -- for the rate this sentence is
            # being made at -- rather than after a read timeout with silence in between.
            if _outbound is not None:
                _outbound.close()
                _outbound.clear()
                _outbound = None
            _waiting_outbound = _new_channel(rate)
        _outbound_format["rate"] = rate
        if not pcm:
            return
        if _outbound is not None:
            _outbound.put(pcm)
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
