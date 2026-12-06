"""Snapshot and camera RPC coordination, backed by `cameras.py`."""

from __future__ import annotations

import queue

from zrb_avatar import cameras
from zrb_avatar.config import FRAME_SECONDS, SNAPSHOT_INSIST_SECONDS, SNAPSHOT_SECONDS
from zrb_avatar.face import settings, state


def _select_pages_for_frame(page: str) -> list[queue.Queue]:
    with state.lock:
        open_pages = list(state.clients)
        if not page:
            return open_pages
        holding = [
            client for client in open_pages if state.page_ids.get(client, "") == page
        ]
    return holding or open_pages


def take_snapshot(timeout: float = SNAPSHOT_SECONDS) -> tuple[bytes, dict] | None:
    return cameras.request_snapshot(
        state.snapshots,
        state.lock,
        state.clients,
        state.showing,
        settings.chosen_model,
        timeout=timeout,
        insist_seconds=SNAPSHOT_INSIST_SECONDS,
    )


def take_frame(device: str | None, timeout: float = FRAME_SECONDS) -> tuple[bytes, str]:
    return cameras.request_frame(
        state.frames,
        state.camera_registry,
        _select_pages_for_frame,
        device,
        timeout=timeout,
    )


def camera_owner(device: str) -> tuple[str, str] | str | None:
    return state.camera_registry.owner(device)


def page_cameras() -> list[str]:
    return state.camera_registry.list_devices()


def set_page_cameras(page: str, names: object) -> None:
    state.camera_registry.set_for_page(page, names)


def forget_page_cameras(page: str) -> None:
    state.camera_registry.forget_page(page)
