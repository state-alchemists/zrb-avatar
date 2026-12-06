"""Live HTTP protocol tests: SSE relay, Range 206, ETag/304 caching, static files, and limits."""

from __future__ import annotations

import json
import socket

from tests.conftest import next_event
from zrb_avatar import server


def test_sse_event_relay(live_server) -> None:
    conn, stream = live_server.open_events()
    try:
        status, _, _ = live_server.post("/event", '{"type":"state","value":"thinking"}')
        assert status == 204
        assert next_event(stream) == {"type": "state", "value": "thinking"}
    finally:
        conn.close()


def test_static_assets_and_path_traversal_rejection(live_server) -> None:
    status, body, headers = live_server.get("/")
    assert status == 200 and b"js/main.js" in body

    status, body, _ = live_server.get("/manifest.webmanifest")
    assert status == 200 and b"zrb" in body.lower()

    for icon in ("/icon-192.png", "/icon-512.png"):
        status, body, _ = live_server.get(icon)
        assert status == 200 and body.startswith(b"\x89PNG")

    for js_file in ("/js/main.js", "/js/pose_vocab.js", "/js/hud.js", "/js/history.js", "/js/marked.js", "/js/purify.js"):
        status, body, _ = live_server.get(js_file)
        assert status == 200 and len(body) > 0

    for bad in ("/../pyproject.toml", "/js/../server.py", "/js/nope.js", "/models/../../etc/passwd"):
        status, _, _ = live_server.get(bad)
        assert status == 404


def test_model_range_requests_and_etag_caching(live_server) -> None:
    model_path = live_server.tmp_path / "models" / "mine.vrm"
    model_path.write_bytes(b"0123456789abcdef")

    status, body, headers = live_server.get("/mine.vrm")
    assert status == 200
    assert body == b"0123456789abcdef"
    assert headers.get("Accept-Ranges") == "bytes"
    etag = headers["ETag"]
    assert headers.get("Cache-Control") == "no-cache"

    # Revalidation with matching ETag returns 304 Not Modified.
    status, body, _ = live_server.get("/mine.vrm", headers={"If-None-Match": etag})
    assert status == 304 and body == b""

    # Byte-range resume returns 206 Partial Content.
    status, body, headers = live_server.get("/mine.vrm", headers={"Range": "bytes=4-9"})
    assert status == 206
    assert body == b"456789"
    assert headers.get("Content-Range") == "bytes 4-9/16"

    status, body, headers = live_server.get("/mine.vrm", headers={"Range": "bytes=10-"})
    assert status == 206
    assert body == b"abcdef"
    assert headers.get("Content-Range") == "bytes 10-15/16"

    # Out-of-bounds or malformed Range falls back to full 200.
    status, body, _ = live_server.get("/mine.vrm", headers={"Range": "bytes=999-"})
    assert status == 200 and body == b"0123456789abcdef"


def test_model_outfit_notes_json(live_server) -> None:
    (live_server.tmp_path / "models" / "mine.json").write_text(
        json.dumps({"covers": ["chest", "hips"]}), encoding="utf-8"
    )
    status, body, _ = live_server.get("/mine.json")
    assert status == 200
    assert json.loads(body) == {"covers": ["chest", "hips"]}
    status, _, _ = live_server.get("/missing.json")
    assert status == 404


def test_content_length_validation_and_limits(live_server) -> None:
    status, _, _ = live_server.post("/event", "not json")
    assert status == 400

    # Oversized event body rejected with 413.
    sock = socket.create_connection(("127.0.0.1", live_server.port), timeout=5)
    try:
        sock.sendall(
            f"POST /event HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            f"Content-Length: {server.MAX_EVENT_BYTES + 1}\r\n\r\n".encode()
        )
        reply = sock.recv(4096)
        assert b"413" in reply
    finally:
        sock.close()

    # Negative Content-Length rejected with 400.
    sock = socket.create_connection(("127.0.0.1", live_server.port), timeout=5)
    try:
        sock.sendall(
            b"POST /event HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\n\r\n"
        )
        reply = sock.recv(4096)
        assert b"400" in reply
    finally:
        sock.close()
