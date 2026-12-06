"""Presence idle-time parser and `LastInput` caching/staleness tests."""

from __future__ import annotations

import asyncio
import base64

from zrb_avatar.idle import (
    LastInput,
    parse_ioreg,
    parse_windows,
    parse_xprintidle,
    powershell_command,
)


def test_platform_idle_parsers() -> None:
    assert parse_windows("24\n") == 24.0
    assert parse_windows("-1") is None
    assert parse_windows("Preparing modules for first use.") is None
    assert parse_xprintidle("1500\n") == 1.5
    assert parse_xprintidle("") is None
    idle_ns = parse_ioreg('    | |   "HIDIdleTime" = 2763347000\n')
    assert idle_ns is not None and abs(idle_ns - 2.763347) < 1e-9
    assert parse_ioreg("ioreg printed nothing useful") is None


def test_powershell_probe_is_base64_encoded() -> None:
    command = powershell_command(5)
    assert command[0] == "powershell.exe" and command[-2] == "-EncodedCommand"
    probe_script = base64.b64decode(command[-1]).decode("utf-16-le")
    assert "GetLastInputInfo" in probe_script
    assert "Start-Sleep -Milliseconds 5000" in probe_script
    assert "__INTERVAL__" not in probe_script


def test_last_input_caches_and_expires_stale_readings() -> None:
    async def run() -> None:
        asked: list[int] = []
        answers = [12.0, None, None, None]

        async def ask():
            asked.append(1)
            return answers[min(len(asked), len(answers)) - 1]

        reader = LastInput(poll_seconds=0.02, ask=ask)
        try:
            assert await reader.seconds() == 12.0
            assert await reader.seconds() == 12.0
            assert len(asked) == 1
            await asyncio.sleep(0.03)
            assert await reader.seconds() == 12.0
            assert len(asked) == 2
            await asyncio.sleep(0.07)
            assert await reader.seconds() is None
        finally:
            reader.close()

    asyncio.run(run())
