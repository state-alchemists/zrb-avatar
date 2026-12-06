"""Speech wrapper (`QuietSpeech`) and remote-voice URL matching."""

from __future__ import annotations

import urllib.parse

from zrb_avatar import client
from zrb_avatar.zrb_plugin.compat import (
    CFG,
    AnySpeechBackend,
    SpeechAudio,
    SpeechConfig,
    get_remote_voice_url,
    get_speech_backend,
)

# The names of one machine, as far as two URLs can be compared.
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"}
NOTHING_TO_SAY = "…"


def _where(url: str) -> tuple[str, int]:
    """The machine *url* names, as a host and a port."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").strip("[]").lower()
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return ("loopback" if host in LOOPBACK_HOSTS else host, port)


def voice_is_here(avatar_url: str | None = None) -> bool:
    """Whether zrb's voice is this page's: `LLM_VOICE_REMOTE_URL` set and naming this server."""
    remote = get_remote_voice_url()
    target = client.AVATAR_URL if avatar_url is None else avatar_url
    return bool(remote) and _where(remote) == _where(target)


class QuietSpeech(AnySpeechBackend):
    """The configured speech backend, moving the face's mouth, and silent for 'nothing to say'."""

    def __init__(self) -> None:
        self._inner: AnySpeechBackend | None = None

    @property
    def inner(self) -> AnySpeechBackend:
        if self._inner is None:
            self._inner = get_speech_backend(
                CFG.LLM_SPEECH_BACKEND, SpeechConfig().resolve()
            )
        assert self._inner is not None
        return self._inner

    @property
    def name(self) -> str:
        return self.inner.name

    def create_utterance(self, text: str):
        return self.inner.create_utterance(text)

    def create_audio(self, text: str):
        if text.strip() in (NOTHING_TO_SAY, ".", "..."):
            return SpeechAudio(16000, [])
        return client.with_mouth(self.inner.create_audio(text), text)

    @property
    def needs_zrb_playback(self) -> bool:
        return self.inner.needs_zrb_playback

    @property
    def is_local(self) -> bool:
        return getattr(self.inner, "is_local", False)

    def close(self) -> None:
        if self._inner is not None:
            self._inner.close()
