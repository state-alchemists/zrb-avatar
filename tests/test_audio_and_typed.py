"""Audio streaming, single-owner speaker claiming, and typed text-box transport tests."""

from __future__ import annotations

import json
import time

import pytest

from tests.conftest import next_event
from zrb_avatar import audio, typed

MIC = bytes(range(256)) * 8
SAID = b"\x01\x02" * 1200


def test_typed_unit_queue_and_unsend() -> None:
    ch = typed.start_reading()
    try:
        assert typed.reader_attached()
        assert typed.put_line("hello\nworld") is True
        assert typed.put_line("   \n  ") is False
        assert ch.take(0.5) == "hello world"

        # Replacement reader inherits queued lines and ends old channel.
        assert typed.put_line("queued") is True
        ch2 = typed.start_reading()
        assert ch.ended is True
        assert ch2.take(0.5) == "queued"

        typed.unsend("restored")
        assert ch2.take(0.5) == "restored"

        # Bounded queue raises ChannelFull when full.
        for i in range(typed.MAX_WAITING):
            typed.put_line(f"line-{i}")
        with pytest.raises(typed.ChannelFull):
            typed.put_line("overflow")
    finally:
        typed.stop_reading(typed._typed)
        assert not typed.reader_attached()


def test_typed_http_routes(live_server) -> None:
    # No reader attached -> 503.
    status, _, _ = live_server.post("/text", "hello")
    assert status == 503

    reader = live_server.connect()
    reader.request("GET", "/text/in")
    res = reader.getresponse()
    assert res.status == 200
    try:
        assert live_server.post("/text", "first\nline")[0] == 204
        assert res.readline().decode("utf-8") == "first line\n"
        assert live_server.post("/text", "   ")[0] == 400
    finally:
        reader.close()


def test_audio_inbound_stream_and_rate_rejection(live_server) -> None:
    # Unsupported sample rate refused with 415.
    status, _, _ = live_server.post(
        "/audio",
        MIC,
        headers={"X-Sample-Rate": "44100", "X-Channels": "1"},
    )
    assert status == 415

    # Open /audio/in reader, post PCM on /audio, verify bytes arrive and listening toggles.
    conn = live_server.connect()
    conn.request("GET", "/audio/in")
    res = conn.getresponse()
    assert res.status == 200
    assert res.getheader("X-Sample-Rate") == str(audio.INBOUND_RATE)
    assert audio.is_microphone_being_read()
    try:
        status, _, _ = live_server.post(
            "/audio",
            MIC,
            headers={"X-Sample-Rate": str(audio.INBOUND_RATE), "X-Channels": "1"},
        )
        assert status == 204
        received = res.read(len(MIC))
        assert received == MIC
    finally:
        conn.close()


def test_audio_outbound_single_owner_claim_and_handoff(live_server) -> None:
    # Unclaimed page asking for /audio/out gets 409.
    status, _, _ = live_server.get("/audio/out?page=p1")
    assert status == 409

    # Page p1 claims voice via POST /voice, receives /say PCM with declared sample rate.
    assert live_server.post("/voice", json.dumps({"page": "p1", "on": True}))[0] == 204
    assert audio.outbound_owner() == "p1"
    assert live_server.get("/audio/out?page=p2")[0] == 409

    stream_conn = live_server.connect()
    stream_conn.request("GET", "/audio/out?page=p1")
    stream_res = stream_conn.getresponse()
    assert stream_res.status == 200

    # Unsupported /say rate rejected with 415.
    assert live_server.post("/say", SAID, headers={"X-Sample-Rate": "50"})[0] == 415

    # Post speech at default 24000 Hz -> p1 reads it.
    assert live_server.post("/say", SAID, headers={"X-Sample-Rate": "24000"})[0] == 204
    assert stream_res.read(len(SAID)) == SAID

    # Page p2 presses voice -> claims ownership, notifies SSE rooms, closes p1's stream.
    sse_conn, sse_stream = live_server.open_events("?page=p1")
    try:
        assert next_event(sse_stream) == {"type": "speaker", "page": "p1"}
        assert live_server.post("/voice", json.dumps({"page": "p2", "on": True}))[0] == 204
        assert audio.outbound_owner() == "p2"
        assert next_event(sse_stream) == {"type": "speaker", "page": "p2"}
        assert live_server.get("/audio/out?page=p1")[0] == 409
    finally:
        sse_conn.close()
        stream_conn.close()

    # p2 releases voice -> owner becomes None.
    assert live_server.post("/voice", json.dumps({"page": "p2", "on": False}))[0] == 204
    assert audio.outbound_owner() is None


def test_closing_sse_tab_releases_outbound_voice(live_server) -> None:
    conn, stream = live_server.open_events("?page=closing-tab")
    assert live_server.post("/voice", json.dumps({"page": "closing-tab", "on": True}))[0] == 204
    assert audio.outbound_owner() == "closing-tab"

    # Closing the SSE tab triggers server cleanup and releases ownership.
    stream.close()
    conn.close()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and audio.outbound_owner() == "closing-tab":
        live_server.post("/event", '{"type":"ping"}')
        time.sleep(0.05)
    assert audio.outbound_owner() is None


def test_the_voice_event_carries_how_zrb_listens(live_server) -> None:
    from zrb_avatar.face import events

    report = {"type": "voice", "remote": True, "name": "Tara", "mode": "on_demand", "talk": "/voice"}
    assert live_server.post("/event", json.dumps(report))[0] == 204
    said = events.voice_state()
    assert (said["mode"], said["talk"]) == ("on_demand", "/voice")

    # A mode the page does not know is no mode: the button stays the plain switch.
    assert live_server.post("/event", json.dumps({**report, "mode": "sideways"}))[0] == 204
    assert events.voice_state()["mode"] == ""
