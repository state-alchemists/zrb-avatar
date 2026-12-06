"""Low-level HTTP protocol utilities: byte ranges, cache validators, chunked I/O, and sockets."""

from __future__ import annotations

import re
import select
import socket
from collections.abc import Iterator
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

# The one byte range a page asks for: the rest of a file, from the byte it got to.
RANGE = re.compile(r"bytes=(\d+)-(\d*)")


def asked_range(header: str | None, size: int) -> tuple[int, int] | None:
    """The byte range a request asks for, as inclusive bounds, or None for the whole body.

    Only `bytes=N-` and `bytes=N-M` are read, which is what a page resuming a download sends.
    Malformed, suffix, or out-of-bounds ranges return None (serve full body).
    """
    match = RANGE.fullmatch((header or "").strip())
    if match is None:
        return None
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else size - 1
    if start >= size or end < start:
        return None
    return start, min(end, size - 1)


def status_reason(sentence: str) -> str:
    """*sentence* as a status line's reason: one line, ASCII, and short enough to be one."""
    line = " ".join(sentence.split()).encode("ascii", "replace").decode("ascii")[:200]
    return line or "the page could not take the photo"


def peer_closed(connection: socket.socket) -> bool:
    """Whether the far end has closed its side of *connection*."""
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and not connection.recv(1, socket.MSG_PEEK)
    except (OSError, ValueError):  # closed under us, or no longer a socket
        return True


def file_validators(file: Path) -> dict[str, str]:
    """ETag, Last-Modified, and Cache-Control headers for *file*."""
    stat = file.stat()
    return {
        "ETag": f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"',
        "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
        "Cache-Control": "no-cache",  # kept, but never used without revalidation
    }


def is_still_fresh(headers, file: Path, tag: str) -> bool:
    """Whether conditional GET headers indicate the caller already holds *file*."""
    asked = (headers.get("If-None-Match") or "").strip()
    if asked:
        if asked == "*":
            return True
        return tag in [value.strip() for value in asked.split(",")]
    since = (headers.get("If-Modified-Since") or "").strip()
    if not since:
        return False
    try:
        when = parsedate_to_datetime(since)
    except (TypeError, ValueError):
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(file.stat().st_mtime) < int(when.timestamp())


def read_exactly(rfile, size: int) -> bytes | None:
    """Read exactly *size* bytes from *rfile*, or None if EOF arrives early."""
    body = b""
    while len(body) < size:
        block = rfile.read(size - len(body))
        if not block:
            return None
        body += block
    return body


def read_chunks(rfile) -> Iterator[bytes]:
    """Yield decoded blocks from an HTTP/1.1 chunked request stream."""
    while True:
        line = rfile.readline(64)
        try:
            size = int(line.split(b";")[0].strip(), 16)
        except ValueError:
            return
        if size <= 0:
            return
        block = rfile.read(size)
        if len(block) < size:
            return
        rfile.read(2)  # trailing CRLF
        yield block


def drain_chunks(rfile, limit: int) -> None:
    """Discard a chunked body, reading at most *limit* bytes."""
    while limit > 0:
        line = rfile.readline(64)
        try:
            size = int(line.split(b";")[0].strip(), 16)
        except ValueError:
            return
        if size <= 0:
            return
        while size > 0 and limit > 0:
            block = rfile.read(min(size, 65536, limit))
            if not block:
                return
            size -= len(block)
            limit -= len(block)
        if size > 0:
            return
        rfile.read(2)  # trailing CRLF


def drain_measured(rfile, content_length: str | None, limit: int) -> None:
    """Discard a Content-Length body up to *limit* bytes."""
    try:
        size = int(content_length or 0)
    except ValueError:
        return
    if size <= 0 or size > limit:
        return
    while size > 0:
        block = rfile.read(min(size, 65536))
        if not block:
            return
        size -= len(block)
