"""Page camera registry, multi-page disambiguation, and snapshot/frame RPC coordination.

Keeps per-page camera labels and resolves which open page(s) should answer a
`/snapshot` or `/frame` request without entangling camera routing with the HTTP
request handler.
"""

from __future__ import annotations

import json
import queue
import secrets
import threading
import time
from collections.abc import Callable


class CameraRegistry:
    """Thread-safe registry of camera labels reported by each open page."""

    def __init__(self) -> None:
        self._cameras: dict[str, list[str]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def qualified(label: str, page: str) -> str:
        """*label* as that one page's camera: the name a label two pages report is offered under."""
        return f"{label} ({page})"

    def _claimed(self) -> dict[str, list[str]]:
        claimed: dict[str, list[str]] = {}
        with self._lock:
            for page, names in self._cameras.items():
                for name in names:
                    pages = claimed.setdefault(name, [])
                    if page not in pages:
                        pages.append(page)
        return claimed

    @classmethod
    def _ambiguous(cls, label: str, pages: list[str]) -> str:
        return (
            f"{label} is claimed by pages {', '.join(pages)}; "
            f"ask for {' or '.join(cls.qualified(label, page) for page in pages)}"
        )

    def owner(self, device: str) -> tuple[str, str] | str | None:
        """Which page *device* belongs to and its label; str reason if ambiguous; None if unknown."""
        wanted = device.strip()
        if not wanted:
            return None
        claimed = self._claimed()
        if wanted in claimed:
            pages = claimed[wanted]
            if len(pages) == 1:
                return pages[0], wanted
            return self._ambiguous(wanted, pages)
        for label, pages in claimed.items():
            if len(pages) < 2:
                continue
            for page in pages:
                if wanted == self.qualified(label, page):
                    return page, label
        return None

    def list_devices(self) -> list[str]:
        """All reported camera names, qualifying duplicates with their page id."""
        names: list[str] = []
        for label, pages in self._claimed().items():
            if len(pages) == 1:
                names.append(label)
            else:
                names.extend(self.qualified(label, page) for page in pages)
        return names

    def set_for_page(self, page: str, names: object) -> None:
        """Replace what *page* reported."""
        cleaned = (
            [name.strip() for name in names if isinstance(name, str) and name.strip()]
            if isinstance(names, list)
            else []
        )
        with self._lock:
            if cleaned:
                self._cameras[page] = cleaned
            else:
                self._cameras.pop(page, None)

    def forget_page(self, page: str) -> None:
        """Drop what *page* reported when that page disconnects."""
        with self._lock:
            self._cameras.pop(page, None)

    def clear(self) -> None:
        """Forget every page's cameras."""
        with self._lock:
            self._cameras.clear()


def last_refusal(waiting: dict) -> str:
    """The most recent refusal sentence reported by a page for a frame request."""
    refusals = waiting["refusals"]
    return refusals[-1] if refusals else ""


def request_snapshot(
    snapshots: dict[str, dict],
    lock: threading.Lock,
    clients: set[queue.Queue],
    showing: dict[queue.Queue, str],
    chosen_model_fn: Callable[[], str | None],
    *,
    timeout: float,
    insist_seconds: float,
) -> tuple[bytes, dict] | None:
    """Ask open pages for a PNG snapshot of the window; first to answer wins."""
    key = secrets.token_hex(8)
    waiting = snapshots[key] = {"done": threading.Event(), "image": b"", "about": {}}
    message = json.dumps({"type": "snapshot", "id": key})
    chosen = chosen_model_fn()
    now = time.monotonic()
    deadline = now + timeout
    insist = now + min(insist_seconds, timeout)
    asked: set[queue.Queue] = set()
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                return None
            with lock:
                open_pages = list(clients)
                dressed = [
                    page for page in open_pages if chosen and showing.get(page) == chosen
                ]
                if not dressed and chosen and now < insist:
                    targets: list[queue.Queue] = []
                else:
                    targets = dressed or open_pages
                for page in targets:
                    if page not in asked:
                        asked.add(page)
                        page.put(message)
            if waiting["done"].wait(min(0.5, deadline - now)):
                return waiting["image"], waiting["about"]
    finally:
        snapshots.pop(key, None)


def request_frame(
    frames: dict[str, dict],
    registry: CameraRegistry,
    pages_for_frame: Callable[[str], list[queue.Queue]],
    device: str | None,
    *,
    timeout: float,
) -> tuple[bytes, str]:
    """Ask the owning page (or all pages if unknown) for a JPEG photo from *device*."""
    owner = registry.owner(device or "")
    if isinstance(owner, str):
        return b"", owner
    page, label = owner if owner else ("", device or "")
    key = secrets.token_hex(8)
    waiting = frames[key] = {
        "done": threading.Event(),
        "image": b"",
        "refusals": [],
    }
    message = json.dumps({"type": "frame", "id": key, "device": label})
    deadline = time.monotonic() + timeout
    asked: set[queue.Queue] = set()
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                return b"", last_refusal(waiting)
            for asking in pages_for_frame(page):
                if asking not in asked:
                    asked.add(asking)
                    asking.put(message)
            if waiting["done"].wait(min(0.5, deadline - now)):
                return waiting["image"], ""
            if asked and len(waiting["refusals"]) >= len(asked):
                return b"", last_refusal(waiting)
    finally:
        frames.pop(key, None)
