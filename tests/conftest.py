"""Shared pytest fixtures and HTTP/SSE test helpers for zrb-avatar."""

from __future__ import annotations

import http.client
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from zrb_avatar import audio, server, typed
from zrb_avatar.face import state


def next_event(stream) -> dict:
    """Read the next SSE `data: ...` JSON payload from an open `/events` response."""
    while True:
        line = stream.readline().decode("utf-8")
        if not line:
            raise EOFError("SSE stream closed before an event arrived")
        if line.startswith("data: "):
            return json.loads(line[6:])


def reset_server_state(tmp_path: Path) -> None:
    """Reset server mutable globals and point filesystem paths into *tmp_path*."""
    models_dir = tmp_path / "models"
    models_dir.mkdir(exist_ok=True)
    (models_dir / "mine.vrm").write_bytes(b"mine")

    user_anim = tmp_path / "anim"
    (user_anim / "idle").mkdir(parents=True, exist_ok=True)
    (user_anim / "idle" / "rest.vrma").write_bytes(b"override")
    (user_anim / "actions").mkdir(exist_ok=True)
    (user_anim / "actions" / "wave.vrma").write_bytes(b"wave")

    server.MODEL_DIRS = [models_dir]
    server.ANIM_HOME = tmp_path / "anim-home"
    server.TEMPLATE_FILE = server.ANIM_HOME / ".template.json"
    server.ANIM_DIRS = [user_anim, server.HERE / "anim"]
    server.AUTONOMY_FILE = tmp_path / "autonomy.json"
    server.RENDER_FILE = tmp_path / "render.json"
    server.MODEL_FILE = tmp_path / "model"
    server.TOKEN = ""
    server.REFLEX = False

    with state.lock:
        state.clients.clear()
        state.showing.clear()
        state.page_ids.clear()
        state.pose.clear()
        state.posed.clear()
        state.transcript.clear()
        state.autonomy.clear()
        state.autonomy.update(server.AUTONOMY_DEFAULTS)
        state.autonomy_for.clear()
        state.model["value"] = None
        state.render["value"].clear()
        state.voice.update({"remote": False, "name": "", "mode": "", "talk": "", "said": None})
        state.speaker["said"] = None
    with state.music_lock:
        state.music["value"] = False
        state.system["playing"] = False
        state.music_choice = None
    with state.view_lock:
        state.view.clear()
        state.view["n"] = 0
    with state.choice_lock:
        if state.choice:
            state.choice["done"].set()
        state.choice = None
        state.choice_answers.clear()
    state.camera_registry.clear()
    state.snapshots.clear()
    state.frames.clear()

    # Reset audio/typed ownership so tests cannot leak readers across runs.
    owner = audio.outbound_owner()
    if owner:
        audio.release_outbound(owner)
    with audio._channels_lock:
        audio._outbound_format["rate"] = None
        audio._microphone_readers = 0
        audio._channels["in"] = audio._new_channel(audio.INBOUND_RATE)
        audio._channels["out"] = audio._new_channel(audio.DEFAULT_OUTBOUND_RATE)
    with typed._lock:
        typed._typed.end()
        typed._typed = typed.Typed()
        typed._reader = False


@dataclass
class LiveServer:
    port: int
    tmp_path: Path
    httpd: object

    def connect(self, timeout: float = 5.0) -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)

    def get(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, bytes, dict]:
        conn = self.connect()
        try:
            conn.request("GET", path, headers=headers or {})
            res = conn.getresponse()
            body = res.read()
            return res.status, body, dict(res.getheaders())
        finally:
            conn.close()

    def post(
        self,
        path: str,
        body: bytes | str,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, bytes, str]:
        data = body.encode("utf-8") if isinstance(body, str) else body
        conn = self.connect()
        try:
            conn.request("POST", path, data, headers=headers or {})
            res = conn.getresponse()
            return res.status, res.read(), res.reason
        finally:
            conn.close()

    def open_events(self, query: str = "") -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        conn = self.connect()
        conn.request("GET", f"/events{query}")
        res = conn.getresponse()
        time.sleep(0.05)
        return conn, res


@pytest.fixture
def live_server(tmp_path: Path):
    """Start an isolated ephemeral server on 127.0.0.1:0 and shut it down cleanly afterwards."""
    reset_server_state(tmp_path)
    httpd = server.serve("127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield LiveServer(port=port, tmp_path=tmp_path, httpd=httpd)
    finally:
        httpd.shutdown()
        httpd.server_close()
        reset_server_state(tmp_path)
