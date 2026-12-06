"""Snapshot RPC and multi-page camera registry/frame routing tests."""

from __future__ import annotations

import base64
import json
import threading
import time

from tests.conftest import next_event
from zrb_avatar import server


def test_snapshot_round_trip(live_server) -> None:
    png = b"\x89PNG\r\n\x1a\nfakepng"
    conn, stream = live_server.open_events("?model=mine&page=win1")
    try:
        def answer_snapshot() -> None:
            event = next_event(stream)
            assert event["type"] == "snapshot"
            payload = {
                "image": "data:image/png;base64," + base64.b64encode(png).decode(),
                "about": {"model": "mine", "state": "idle"},
            }
            status, _, _ = live_server.post(
                f"/snapshot?id={event['id']}", json.dumps(payload)
            )
            assert status == 204

        worker = threading.Thread(target=answer_snapshot, daemon=True)
        worker.start()
        status, body, headers = live_server.get("/snapshot")
        worker.join(timeout=5)
        assert status == 200
        assert body == png
        assert json.loads(headers["X-Face"])["model"] == "mine"
    finally:
        conn.close()


def test_camera_disambiguation_routing_and_disconnect_cleanup(live_server) -> None:
    p1, s1 = live_server.open_events("?page=phone")
    p2, s2 = live_server.open_events("?page=laptop")
    try:
        assert live_server.post(
            "/frame/devices?page=phone", json.dumps({"devices": ["back camera", "front"]})
        )[0] == 204
        assert live_server.post(
            "/frame/devices?page=laptop", json.dumps({"devices": ["back camera", "webcam"]})
        )[0] == 204

        status, body, _ = live_server.get("/frame/devices")
        assert status == 200
        devices = json.loads(body)["devices"]
        assert "front" in devices
        assert "webcam" in devices
        assert "back camera (phone)" in devices
        assert "back camera (laptop)" in devices
        assert "back camera" not in devices

        # Asking bare ambiguous name refuses with 503 naming both pages.
        status, _, _ = live_server.get("/frame?device=back%20camera")
        assert status == 503

        # Asking qualified name routes ONLY to phone and returns JPEG.
        jpeg = b"\xff\xd8\xff\xe0fakejpeg"

        def answer_phone() -> None:
            event = next_event(s1)
            assert event["type"] == "frame" and event["device"] == "back camera"
            payload = {"image": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}
            assert live_server.post(f"/frame?id={event['id']}", json.dumps(payload))[0] == 204

        worker = threading.Thread(target=answer_phone, daemon=True)
        worker.start()
        status, body, _ = live_server.get("/frame?device=back%20camera%20(phone)")
        worker.join(timeout=5)
        assert status == 200 and body == jpeg
    finally:
        s1.close()
        s2.close()
        p1.close()
        p2.close()

    # Wait briefly for SSE disconnect cleanup to drop phone/laptop cameras.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and server.page_cameras():
        live_server.post("/event", '{"type":"ping"}')
        time.sleep(0.05)
    assert server.page_cameras() == []
