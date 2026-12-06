"""System media-playback watchers across Windows/WSL, Linux, and macOS.

Reports whether music/media is currently playing through a callback rather than
mutating server globals directly, keeping OS process probes decoupled from HTTP
and SSE state.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import time
from collections.abc import Callable

# Prints "Playing" or "Paused" whenever any media session (a browser, Spotify, ...) changes.
WINDOWS_MEDIA_SCRIPT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | select -First 1
$type = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$manager = $asTask.MakeGenericMethod($type).Invoke($null, @($type::RequestAsync())).Result
$last = ''
while ($true) {
  $now = if (@($manager.GetSessions() | ? { $_.GetPlaybackInfo().PlaybackStatus -eq 'Playing' }).Count) { 'Playing' } else { 'Paused' }
  if ($now -ne $last) { [Console]::Out.WriteLine($now); [Console]::Out.Flush(); $last = $now }
  Start-Sleep -Seconds 2
}
"""

# `is running` never starts the app; `playing` needs the tell block to be in scope.
MACOS_MEDIA_SCRIPT = """
set out to "Paused"
if application "Spotify" is running then
  try
    tell application "Spotify"
      if player state is playing then set out to "Playing"
    end tell
  end try
end if
if application "Music" is running then
  try
    tell application "Music"
      if player state is playing then set out to "Playing"
    end tell
  end try
end if
return out
"""


def music_command() -> list[str] | None:
    """A command printing a line with "Playing" whenever media starts, and another when it stops."""
    if sys.platform == "win32" or "microsoft" in platform.uname().release.lower():
        return ["powershell.exe", "-NoProfile", "-Command", WINDOWS_MEDIA_SCRIPT]
    if sys.platform.startswith("linux"):
        return ["playerctl", "--follow", "status"]
    return None  # macOS: watch_macos_music() polls media-control / osascript instead


def media_control_state(
    run=subprocess.run,
    timeout: float = 5,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """Ask `media-control get --no-artwork` what macOS is playing: "Playing", "Paused", or None."""
    path = which("media-control")
    if path is None:
        return None
    try:
        done = run(
            [path, "get", "--no-artwork"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    out = done.stdout.strip()
    if not out:
        return None
    try:
        payload = json.loads(out)
    except ValueError:
        return None
    if payload is None:
        return "Paused"
    if not isinstance(payload, dict):
        return None
    playing = payload.get("playing")
    if playing is None:
        playing = payload.get("is_playing")
    if playing is None:
        rate = payload.get("playbackRate")
        if not isinstance(rate, (int, float)):
            return None
        playing = rate > 0
    return "Playing" if playing else "Paused"


def macos_media(
    run=subprocess.run,
    timeout: float = 5,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """What the Mac is playing ("Playing" or "Paused"), or None while we can't tell."""
    state = media_control_state(run, timeout, which=which)
    if state is not None:
        return state
    try:
        done = run(
            ["osascript", "-e", MACOS_MEDIA_SCRIPT],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def watch_music(command: list[str], on_change: Callable[[bool], None]) -> None:
    """Run *command* and invoke *on_change* whenever a status line arrives."""
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True
        )
    except OSError as e:
        print(f"not watching music: {e}")
        return
    assert process.stdout is not None
    for line in process.stdout:
        on_change("Playing" in line)


def watch_macos_music(
    on_change: Callable[[bool], None],
    probe: Callable[..., str | None] = macos_media,
) -> None:
    """Poll macOS media playback every 2 seconds, waiting longer on the first permission prompt."""
    first = True
    while True:
        state = probe(timeout=60 if first else 5)
        if state is None and first:
            print(
                "not watching music: allow this app to control Spotify or Music "
                "(System Settings > Privacy & Security > Automation)"
            )
        first = False
        if state is not None:
            on_change(state == "Playing")
        time.sleep(2)
