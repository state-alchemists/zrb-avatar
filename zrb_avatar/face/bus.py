"""Fan one SSE line out to every open page."""

from __future__ import annotations

from zrb_avatar.face import state


def send_all(message: str) -> None:
    """Put one line in every open page's queue. The caller holds `state.lock`."""
    for client in state.clients:
        client.put(message)


def broadcast(message: str) -> None:
    with state.lock:
        send_all(message)
