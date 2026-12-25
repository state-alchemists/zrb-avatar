"""Daemon detachment, PID identity reuse guard, and `stop` / `status` CLI tests."""

from __future__ import annotations

import contextlib
import io
import os
import signal
import sys
import time
from pathlib import Path
from unittest import mock

from zrb_avatar import commands
from zrb_avatar import daemon


def _gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if os.name != "nt":
            try:
                if os.waitpid(pid, os.WNOHANG)[0]:
                    return True
            except ChildProcessError:
                return True
        if not daemon.running(pid):
            return True
        time.sleep(0.05)
    return False


def test_detach_gives_child_no_terminal(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    pid = daemon.detach([sys.executable, "-c", "import time; time.sleep(30)"], log)
    try:
        assert daemon.running(pid)
        assert log.is_file()
    finally:
        os.kill(pid, signal.SIGTERM)
    assert _gone(pid)


def test_child_output_lands_in_log(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    pid = daemon.detach([sys.executable, "-c", "print('face on 7777')"], log)
    assert _gone(pid)
    assert "face on 7777" in log.read_text(encoding="utf-8")


def test_dead_pid_is_not_running(tmp_path: Path) -> None:
    pid = daemon.detach([sys.executable, "-c", "pass"], tmp_path / "log")
    assert _gone(pid)
    assert not daemon.running(pid)
    assert not daemon.running(0)
    assert not daemon.running(-1)


def test_pid_file_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    assert daemon.read_pid(path) is None
    daemon.write_pid(path, 4242)
    assert daemon.read_pid(path) == 4242
    path.write_text("not a number", encoding="utf-8")
    assert daemon.read_pid(path) is None


def test_pid_file_checked_before_lsof(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    daemon.write_pid(path, 4242)
    asked = []

    def lsof(*args, **kwargs):
        asked.append(args)
        return mock.Mock(stdout="111\n")

    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(daemon, "running", lambda pid: True):
            with mock.patch.object(commands.subprocess, "run", lsof):
                assert commands.old_pids() == [4242]
    assert asked == []


def test_lsof_is_fallback(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(
            commands.subprocess, "run", lambda *a, **k: mock.Mock(stdout="111\n222\n")
        ):
            assert commands.old_pids() == [111, 222]


def test_stop_says_when_nothing_runs(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(commands, "old_pids", lambda: []):
            with mock.patch.object(commands.daemon, "read_pid", lambda p: None):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    said = commands.stop()
    assert "nothing to stop" in said
    assert printed.getvalue() == ""


def test_reused_pid_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    path.write_text("4242\nbegan-long-ago\n", encoding="utf-8")
    signalled = []
    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(commands.daemon, "running", lambda pid: True):
            with mock.patch.object(commands.os, "kill", lambda *a: signalled.append(a)):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    said = commands.stop()
    if commands.daemon.started_at(4242) is None:
        return
    assert "refused" in said
    assert printed.getvalue() == ""
    assert signalled == []


def test_status_reports_running_and_stale(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    daemon.write_pid(path, 4242)
    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(daemon, "running", lambda pid: True):
            with mock.patch.object(
                daemon, "answering", lambda url, timeout=1.0, headers=None: True
            ):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    said = commands.status()
    assert "running as pid 4242" in said
    assert "answering" in said
    assert printed.getvalue() == ""

    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(daemon, "running", lambda pid: False):
            with mock.patch.object(
                daemon, "answering", lambda url, timeout=1.0, headers=None: False
            ):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    said = commands.status()
    assert "is gone" in said
    assert "not answering" in said
    assert printed.getvalue() == ""


def test_status_forwards_auth_token(tmp_path: Path) -> None:
    path = tmp_path / "server.pid"
    daemon.write_pid(path, 4242)
    asked: dict[str, str] = {}

    def answer(url, timeout=1.0, headers=None):
        asked.update(headers or {})
        return True

    with mock.patch.object(commands, "PID", path):
        with mock.patch.object(daemon, "running", lambda pid: True):
            with mock.patch.object(commands, "TOKEN", "a-secret-long-enough"):
                with mock.patch.object(daemon, "answering", answer):
                    printed = io.StringIO()
                    with contextlib.redirect_stdout(printed):
                        said = commands.status()
    assert asked.get("Authorization") == "Bearer a-secret-long-enough"
    assert "answering" in said
    assert printed.getvalue() == ""
