"""The HTTP routes: static assets, JSON state, SSE, media streams, and snapshot RPC."""

from __future__ import annotations

import base64
import json
import queue
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from zrb_avatar import audio, auth, http_utils, typed
from zrb_avatar.assets import NAME
from zrb_avatar.config import (
    DRAIN_TIMEOUT_SECONDS,
    FRAME_SECONDS,
    HERE,
    ICON_FILES,
    MANIFEST_FILE,
    MAX_EVENT_BYTES,
    MAX_FRAME_BYTES,
    MAX_SNAPSHOT_BYTES,
)
from zrb_avatar.face import bus, capture, catalog, events, settings, state, transcript
from zrb_avatar.http_utils import (
    asked_range,
)
from zrb_avatar.http_utils import (
    peer_closed as _peer_closed,
)
from zrb_avatar.http_utils import (
    status_reason as _status_reason,
)

RENDER_TAG = '<meta name="face-render" content="">'


def _face_page() -> bytes:
    """The page, with how to draw her written into it.

    A meta tag rather than a query parameter: the window's URL is built by the Electron app, so the
    server is the only one that can say this without the app having to know the setting exists. A
    page opened some other way keeps the renderer's own defaults.
    """
    html = (HERE / "face.html").read_text(encoding="utf-8")
    drawn = json.dumps(settings.render_state(), separators=(",", ":"))
    tag = f'<meta name="face-render" content=\'{drawn}\'>'
    return html.replace(RENDER_TAG, tag, 1).encode("utf-8")


def _resolve_static_file(path: str) -> tuple[Path | None, str]:
    """Resolve an allowed static route (JS, VRM, notes JSON, or VRMA) without path traversal."""
    parts = path[1:].split("/")
    if (
        len(parts) == 2
        and parts[0] == "js"
        and parts[1].endswith(".js")
        and NAME.fullmatch(parts[1][:-3])
    ):
        file = HERE / "js" / parts[1]
        return (file if file.is_file() else None), "text/javascript; charset=utf-8"
    if len(parts) == 1 and path.endswith(".vrm"):
        return catalog.models().get(parts[0][: -len(".vrm")]), "application/octet-stream"
    if len(parts) == 1 and path.endswith(".json"):
        return (
            catalog.model_notes().get(parts[0][: -len(".json")]),
            "application/octet-stream",
        )
    if len(parts) >= 3 and parts[0] == "anim" and path.endswith(".vrma"):
        return (
            catalog.anims()
            .get("/".join(parts[1:-1]), {})
            .get(parts[-1][: -len(".vrma")]),
            "application/octet-stream",
        )
    return None, "application/octet-stream"


class Handler(BaseHTTPRequestHandler):
    def _is_allowed(self) -> bool:
        return auth.presented(
            self.headers, urllib.parse.urlparse(self.path).query, state.TOKEN
        )

    def _hand_over_the_cookie(self) -> None:
        target = auth.url_without_token(self.path)
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Set-Cookie", auth.cookie_header(state.TOKEN))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_no_content(self) -> None:
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if not self._is_allowed():
            return self.send_error(401, "this server wants its token")
        if auth.wants_a_cookie(self.path, state.TOKEN):
            return self._hand_over_the_cookie()
        path = urllib.parse.unquote(self.path.split("?")[0])
        if path == "/events":
            return self._stream_events()
        if path == "/models":
            return self._send_json(sorted(catalog.models()))
        if path == "/model":
            return self._send_json(settings.showing())
        if path == "/anims":
            return self._send_json(
                {pool: sorted(names) for pool, names in catalog.anims().items()}
            )
        if path == "/actions":
            return self._send_json(catalog.clips())
        if path == "/view":
            return self._send_json(state.view)
        if path == "/posed":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            report = events.posed_report(query.get("nonce", [""])[0])
            if report is None:
                return self.send_error(404, "no page has answered that pose yet")
            return self._send_json(report)
        if path == "/choice":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            key = query.get("id", [""])[0]
            answer = events.choice_answer(key)
            if answer is None:
                return self.send_error(404, "that question has no answer yet")
            return self._send_json({"id": key, "answer": answer})
        if path == "/music":
            return self._send_json(settings.music_state())
        if path == "/autonomy":
            return self._send_json(settings.autonomy_state())
        if path == "/audio/in":
            return self._relay_audio_to_zrb()
        if path == "/audio/out":
            return self._relay_speech_to_page()
        if path == "/text/in":
            return self._relay_typed_to_zrb()
        if path == "/snapshot":
            return self._serve_snapshot()
        if path == "/frame":
            return self._request_page_frame()
        if path == "/frame/devices":
            return self._send_json({"devices": capture.page_cameras()})
        if path == "/":
            return self._send(_face_page(), "text/html; charset=utf-8")
        if path == "/render":
            return self._send_json(settings.render_state())
        if path == "/manifest.webmanifest":
            return self._send(MANIFEST_FILE.read_bytes(), "application/manifest+json")
        if path in ICON_FILES:
            return self._send(ICON_FILES[path].read_bytes(), "image/png")

        file, content_type = _resolve_static_file(path)
        if file is None:
            return self.send_error(404)
        fresh = http_utils.file_validators(file)
        if http_utils.is_still_fresh(self.headers, file, fresh["ETag"]):
            return self._send_not_modified(fresh)
        if path.endswith(".vrm"):
            return self._send_model(file.read_bytes(), fresh)
        self._send(file.read_bytes(), content_type, fresh)

    def _serve_snapshot(self) -> None:
        shot = capture.take_snapshot()
        if shot is None:
            return self.send_error(503, "no window open, or it did not answer")
        image, about = shot
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(image)))
        self.send_header("X-Face", json.dumps(about, ensure_ascii=True))
        self.end_headers()
        self.wfile.write(image)

    def _read_content_length(self, limit: int) -> int | None:
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size < 0:
            self.send_error(400, "bad Content-Length")
            return None
        if size > limit:
            self.send_error(413)
            return None
        return size

    def _drain_body(self, limit: int) -> None:
        saved = self.connection.gettimeout()
        self.connection.settimeout(DRAIN_TIMEOUT_SECONDS)
        try:
            if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
                http_utils.drain_chunks(self.rfile, limit)
                return
            http_utils.drain_measured(
                self.rfile, self.headers.get("Content-Length"), limit
            )
        except TimeoutError:
            self.close_connection = True
        finally:
            try:
                self.connection.settimeout(saved)
            except OSError:
                pass

    def _send_json(self, value) -> None:
        self._send(json.dumps(value).encode(), "application/json")

    def _send(
        self, body: bytes, content_type: str, extra: dict[str, str] | None = None
    ):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_not_modified(self, extra: dict[str, str]) -> None:
        self.send_response(304)
        for name, value in extra.items():
            self.send_header(name, value)
        self.end_headers()

    def _send_model(self, body: bytes, extra: dict[str, str] | None = None):
        asked = asked_range(self.headers.get("Range"), len(body))
        if asked is None:
            return self._send(
                body,
                "application/octet-stream",
                {"Accept-Ranges": "bytes", **(extra or {})},
            )
        start, end = asked
        part = body[start : end + 1]
        self.send_response(206)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(part)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(part)

    def _read_body(self):
        if (self.headers.get("Transfer-Encoding") or "").strip().lower() == "chunked":
            yield from http_utils.read_chunks(self.rfile)
            return
        size = self._read_content_length(audio.MAX_BODY_BYTES)
        if size is None:
            return
        while size > 0:
            block = self.rfile.read(min(size, 65536))
            if not block:
                return
            size -= len(block)
            yield block

    def _write_frames(self, channel, rate: int, follows_rate: bool = False):
        silence = audio.silence(rate)
        try:
            while not channel.ended:
                frame = channel.take(audio.PING_SECONDS)
                if frame is None:
                    if channel.ended or (
                        follows_rate and audio.outbound_rate() not in (None, rate)
                    ):
                        return
                    frame = silence
                self.wfile.write(frame)
                self.wfile.flush()
        except OSError:
            pass

    def do_POST(self):
        if not self._is_allowed():
            return self.send_error(401, "this server wants its token")
        if self.path == "/audio":
            return self._take_audio()
        if self.path == "/say":
            return self._take_speech()
        if self.path == "/voice":
            return self._claim_voice()
        if self.path == "/text":
            return self._take_text()
        if self.path.startswith("/snapshot?"):
            return self._take_snapshot()
        if self.path == "/frame/devices" or self.path.startswith("/frame/devices?"):
            return self._take_camera_names()
        if self.path.startswith("/frame?"):
            return self._take_frame()
        if self.path != "/event":
            return self.send_error(404)
        self._handle_event()

    def _handle_event(self):
        size = self._read_content_length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            event = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        if isinstance(event, dict):
            kind = event.get("type")
            if kind == "view":
                return self._handle_view_event(event)
            if kind == "music":
                return self._handle_checked_event(
                    settings.choose_music, event.get("value")
                )
            if kind == "autonomy":
                return self._handle_checked_event(
                    settings.choose_autonomy,
                    event.get("value"),
                    event.get("seconds"),
                )
            if kind == "model":
                return self._handle_checked_event(
                    settings.choose_model, event.get("value")
                )
            if kind == "render":
                return self._handle_checked_event(
                    settings.choose_render, event.get("value")
                )
            if kind == "voice":
                state.voice["remote"] = bool(event.get("remote"))
                name = event.get("name")
                state.voice["name"] = name.strip() if isinstance(name, str) else ""
                mode = event.get("mode")
                state.voice["mode"] = mode if mode in state.VOICE_MODES else ""
                talk = event.get("talk")
                state.voice["talk"] = talk.strip() if isinstance(talk, str) else ""
                events.tell_pages_voice()
                return self._send_no_content()
            if kind == "choice":
                if not isinstance(event.get("id"), str) or not event["id"]:
                    return self.send_error(400, "a question is answered by its id")
                if event.get("closed"):
                    events.withdraw_choice(event["id"])
                    return self._send_no_content()
                events.ask_choice(event)
                return self._send_no_content()
            if kind == "answer":
                events.answer_choice(event.get("id"), event.get("choice"))
                return self._send_no_content()
            if kind == "posed":
                if not events.remember_posed(event):
                    return self.send_error(400, "a posed report is found by its nonce")
                return self._send_no_content()
            if kind == "message":
                return self._handle_message_event(event)
            if kind == "session":
                return self._handle_session_event(event)
        message = json.dumps(event)
        with state.lock:
            if isinstance(event, dict) and event.get("type") == "pose":
                state.pose.clear()
                if event.get("hold") or event.get("seconds") == 0:
                    state.pose.update(event)
            bus.send_all(message)
        self._send_no_content()

    def _handle_view_event(self, event: dict):
        with state.view_lock:
            newer = events.is_view_newer(event)
            if newer:
                events.take_view(event)
        if newer and not event.get("replay"):
            events.answer_refused_look(bool(event.get("shy")))
        return self._send_no_content()

    def _handle_checked_event(self, fn, *args):
        try:
            fn(*args)
        except ValueError as e:
            return self.send_error(400, str(e))
        return self._send_no_content()

    def _handle_session_event(self, event: dict):
        """zrb started a new session: the sheet shows a conversation that is over, so it empties.

        The stored transcript goes with it, since a page that connects later is handed that list
        and would otherwise open on the old conversation. The pages that are open get the same
        `history` event a connecting page does, now empty, rather than an event of their own: what a
        page does with a whole list it already knows how to do.
        """
        if event.get("reset") is not True:
            return self.send_error(400, "a session event says what it did")
        with state.lock:
            state.transcript.clear()
            bus.send_all(json.dumps({"type": "history", "messages": []}))
        return self._send_no_content()

    def _handle_message_event(self, event: dict):
        role, text = event.get("role"), event.get("text")
        if role not in ("user", "assistant", "tool") or not isinstance(text, str):
            return self.send_error(400, "a message is a role and its text")
        if not text.strip():
            return self._send_no_content()
        turn = {"type": "message", "role": role, "text": text}
        with state.lock:
            revised = (
                role == "assistant"
                and bool(state.transcript)
                and state.transcript[-1]["role"] == "assistant"
            )
            if revised:
                state.transcript[-1] = turn
                told: dict = {"type": "history", "messages": list(state.transcript)}
            else:
                state.transcript.append(turn)
                told = (
                    {"type": "history", "messages": list(state.transcript)}
                    if transcript.trim(state.transcript)
                    else turn
                )
            bus.send_all(json.dumps(told))
        return self._send_no_content()

    def _take_snapshot(self):
        key = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "id", [""]
        )[0]
        waiting = state.snapshots.get(key)
        if waiting is None:
            return self.send_error(404)
        size = self._read_content_length(MAX_SNAPSHOT_BYTES)
        if size is None:
            return
        try:
            answer = json.loads(self.rfile.read(size))
            header, data = answer["image"].split(",", 1)
            if header != "data:image/png;base64":
                raise ValueError(header)
            image = base64.b64decode(data, validate=True)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send_error(400)
        if not waiting["done"].is_set():
            about = answer.get("about")
            waiting["image"], waiting["about"] = image, {
                **(about if isinstance(about, dict) else {}),
                "chosen": settings.chosen_model(),
            }
            waiting["done"].set()
        self._send_no_content()

    def _request_page_frame(self):
        device = (
            urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
                "device", [""]
            )[0]
            or ""
        ).strip()
        image, refusal = capture.take_frame(device or None, FRAME_SECONDS)
        if image:
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(image)))
            self.end_headers()
            self.wfile.write(image)
            return
        if refusal:
            return self.send_error(503, _status_reason(refusal))
        return self.send_error(
            504, _status_reason(f"no page took a photo from {device or 'its camera'}")
        )

    def _take_frame(self):
        key = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "id", [""]
        )[0]
        waiting = state.frames.get(key)
        if waiting is None:
            return self.send_error(404)
        size = self._read_content_length(MAX_FRAME_BYTES)
        if size is None:
            return
        try:
            answer = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        if not isinstance(answer, dict):
            return self.send_error(400)
        image = b""
        if "image" in answer:
            try:
                header, data = answer["image"].split(",", 1)
                if header != "data:image/jpeg;base64":
                    raise ValueError(header)
                image = base64.b64decode(data, validate=True)
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.send_error(400)
        refusal = "" if image else str(answer.get("refusal") or "").strip()
        if image:
            if not waiting["done"].is_set():
                waiting["image"] = image
                waiting["done"].set()
        else:
            waiting["refusals"].append(
                refusal or "the page sent no photo and no reason"
            )
        self._send_no_content()

    def _take_camera_names(self):
        size = self._read_content_length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            payload = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400)
        names = payload.get("devices") if isinstance(payload, dict) else None
        if not isinstance(names, list):
            return self.send_error(400, 'a camera report is {"devices": [name, ...]}')
        page = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get(
            "page", [""]
        )[0]
        capture.set_page_cameras(page, names)
        self._send_no_content()

    def _take_audio(self):
        rate = (self.headers.get("X-Sample-Rate") or "").strip()
        channels = (self.headers.get("X-Channels") or "").strip()
        wanted, mono = str(audio.INBOUND_RATE), str(audio.CHANNELS)
        if (rate or wanted) != wanted or (channels or mono) != mono:
            self._drain_body(audio.MAX_BODY_BYTES)
            return self.send_error(
                415,
                f"audio in is {wanted} Hz mono; got {rate or '?'} Hz, "
                f"{channels or '?'} channel(s)",
            )
        for block in self._read_body():
            audio.put_inbound(block)
        self._send_no_content()

    def _take_speech(self):
        try:
            rate = int((self.headers.get("X-Sample-Rate") or "").strip())
        except ValueError:
            rate = 0
        if not audio.is_supported_rate(rate):
            self._drain_body(audio.MAX_BODY_BYTES)
            return self.send_error(
                415, "X-Sample-Rate names no rate speech can have"
            )
        for block in self._read_body():
            audio.put_outbound(block, rate)
        self._send_no_content()

    def _take_text(self):
        size = self._read_content_length(typed.MAX_BODY_BYTES)
        if size is None:
            return
        body = http_utils.read_exactly(self.rfile, size)
        if body is None:
            return self.send_error(400, "the typed line stopped short")
        try:
            line = body.decode("utf-8")
        except UnicodeDecodeError:
            return self.send_error(400, "a typed line is UTF-8")
        if not typed.reader_attached():
            return self.send_error(503, "nothing is reading this page's text box")
        try:
            accepted = typed.put_line(line)
        except typed.ChannelFull:
            return self.send_error(503, "the chat is not taking typed lines")
        if not accepted:
            return self.send_error(400, "nothing was typed")
        self._send_no_content()

    def _relay_audio_to_zrb(self):
        channel = audio.start_reading("in")
        events.tell_pages_voice()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Sample-Rate", str(audio.INBOUND_RATE))
            self.send_header("X-Sample-Width", str(audio.SAMPLE_WIDTH))
            self.send_header("X-Channels", str(audio.CHANNELS))
            self.end_headers()
            self._write_frames(channel, audio.INBOUND_RATE)
        finally:
            audio.end_reading("in")
            events.tell_pages_voice()

    def _claim_voice(self):
        size = self._read_content_length(MAX_EVENT_BYTES)
        if size is None:
            return
        try:
            claim = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send_error(400, _status_reason("a claim is JSON"))
        page = claim.get("page") if isinstance(claim, dict) else None
        if not isinstance(page, str) or not page:
            return self.send_error(
                400, _status_reason("a claim names the page that pressed")
            )
        if claim.get("on", True) is not False:
            audio.claim_outbound(page)
        else:
            audio.release_outbound(page)
        events.tell_pages_speaker()
        self._send_no_content()

    def _relay_speech_to_page(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        page = query.get("page", [""])[0]
        stream = audio.start_reading_outbound(page)
        if stream is None:
            return self.send_error(409, _status_reason("voice elsewhere"))
        channel, rate = stream
        self.send_response(200)
        self.send_header("Content-Type", "audio/L16")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Sample-Rate", str(rate))
        self.send_header("X-Sample-Width", str(audio.SAMPLE_WIDTH))
        self.send_header("X-Channels", str(audio.CHANNELS))
        self.end_headers()
        self._write_frames(channel, rate, follows_rate=True)

    def _relay_typed_to_zrb(self):
        channel = typed.start_reading()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        line = ""
        try:
            while not channel.ended:
                line = channel.take(typed.KEEPALIVE_SECONDS)
                if channel.ended or _peer_closed(self.connection):
                    typed.unsend(line)
                    return
                self.wfile.write(line.encode() + b"\n")
                self.wfile.flush()
        except OSError:
            typed.unsend(line)
        finally:
            typed.stop_reading(channel)

    def _stream_events(self):
        client: queue.Queue = queue.Queue()
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        shows = query.get("model", [""])[0]
        page = query.get("page", [""])[0]
        chosen = None if shows else settings.chosen_model()
        with state.lock:
            state.clients.add(client)
            if page:
                state.page_ids[client] = page
            if shows:
                state.showing[client] = shows
            events.replay(client, chosen)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            while True:
                try:
                    line = f"data: {client.get(timeout=15)}\n\n"
                except queue.Empty:
                    line = ": ping\n\n"
                self.wfile.write(line.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with state.lock:
                state.clients.discard(client)
                state.showing.pop(client, None)
                page = state.page_ids.pop(client, None)
                gone = page is not None and page not in state.page_ids.values()
            if page is not None and gone:
                capture.forget_page_cameras(page)
                if audio.release_outbound(page):
                    events.tell_pages_speaker()

    def log_message(self, format, *args):
        pass
