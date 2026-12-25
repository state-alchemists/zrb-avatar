"""zrb-avatar: start the face, or tell it what to do.

zrb-avatar [model] [url]     (re)start the server and open a window showing <model>
zrb-avatar serve             run the server in the foreground
zrb-avatar --version         the version this install reports
zrb-avatar stop              stop the background server (the pid it wrote, or the port)
zrb-avatar status            whether the server is running, and whether it answers
zrb-avatar action <name>     play anim/actions/<name> once; <pool>/<name> plays any clip once
zrb-avatar actions [pool]    list the animations by pool (or one pool), with what each looks like
zrb-avatar snapshot [file]   save the window as the user sees it (zrb-avatar-snapshot.png)
zrb-avatar music on|off|auto dance (anim/dance) while idle, or follow the system again
zrb-avatar render idle_fps=15 [active_fps=30]  how the page draws her: reload (or `zrb-avatar`)
                                        applies it; idle_fps is while she is still, active_fps
                                        while she speaks or acts, sharpness 1..3 the pixel-ratio cap
zrb-avatar models            list the models (avatars), marking the one showing (*)
zrb-avatar model <name>      switch every open window to <name>.vrm, and remember it for the next start
zrb-avatar dirs              where models and animations are looked up
zrb-avatar anim [reset]      what ~/.zrb/avatar/anim holds, and which clips are your own;
                             `anim reset` puts the shipped ones back, keeping your edits
"""

import getpass
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import webbrowser
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path

from zrb_avatar import assets, config, daemon

PORT = int(config.env_get("PORT", "7777"))
# The token server.py asks for once it is put where something other than this machine can reach
# it. The same <PREFIX>_AVATAR_TOKEN zrb's client reads, so one setting guards every caller.
TOKEN = config.env_get("TOKEN")
LOG = Path(tempfile.gettempdir()) / "zrb-avatar.log"
# How `stop` and `status` find it again: the log is in the temp folder, the pid beside the
# models, so it survives a reboot that clears the temp folder.
PID = config.HOME / "server.pid"


def headers(**extra: str) -> dict[str, str]:
    """What this program's requests carry: the token when the server asks for one, plus *extra*."""
    return {**extra, **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})}


def installed_version() -> str:
    """The version in the metadata, which is the one running, so `--version` cannot drift.

    An editable checkout keeps the version it was installed as, and one that was never
    installed has none -- the face still works, so it says 0.0.0 rather than refusing.
    """
    try:
        return package_version("zrb-avatar")
    except PackageNotFoundError:
        return "0.0.0"


def post(message: dict) -> None:
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/event",
        json.dumps(message).encode(),
        headers(**{"Content-Type": "application/json"}),
    )
    try:
        urllib.request.urlopen(request, timeout=2).close()
    except OSError as e:
        sys.exit(
            f"the face server isn't running on port {PORT} ({e}); start it with: zrb-avatar"
        )


def window() -> list[str] | None:
    """The window program: ZRB_AVATAR_APP, the Windows build from WSL, the macOS app, or
    Electron from a source checkout. None: open a browser instead."""
    if app := config.env_get("APP"):
        return [app]
    if "microsoft" in platform.uname().release.lower():
        exe = Path(
            f"/mnt/c/Users/{getpass.getuser()}/AppData/Local/zrb-avatar/zrb-avatar.exe"
        )
        return [str(exe)] if exe.exists() else None
    if sys.platform == "darwin":
        installed = any(
            Path(d, "zrb-avatar.app").exists()
            for d in ("/Applications", Path.home() / "Applications")
        )
        return ["open", "-n", "-a", "zrb-avatar", "--args"] if installed else None
    source = config.HERE.parent / "app"
    electron = source / "node_modules" / ".bin" / "electron"
    return [str(electron), str(source)] if electron.exists() else None


def old_pids() -> list[int]:
    """The server that is already listening: the one we wrote down, or lsof's answer.

    The pid file is what makes this work on Windows, where there is no lsof to ask; lsof
    stays for a server started by something that did not write one.
    """
    pid = daemon.read_pid(PID)
    if pid is not None and daemon.running(pid):
        return [pid]
    try:
        listed = subprocess.run(
            ["lsof", "-ti", f"tcp:{PORT}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
        ).stdout
    except FileNotFoundError:
        return []  # ponytail: without lsof only the pid file knows; a stale server keeps the port
    return [int(entry) for entry in listed.split() if entry.isdigit()]


def start(args: list[str]) -> None:
    # Restart the server, so it runs the current code with the current settings.
    # Open windows reconnect and reload by themselves.
    old = old_pids()
    for pid in old:
        os.kill(pid, signal.SIGTERM)
    if old:
        time.sleep(0.5)
    PID.unlink(missing_ok=True)
    pid = daemon.detach([sys.executable, str(config.HERE / "server.py")], LOG, mode="w")
    daemon.write_pid(PID, pid)
    program = window()
    # A guarded server refuses the window like anyone else, so the token goes with it — through the
    # environment rather than the command line, which `ps` would show to every process on the host.
    guarded = {**os.environ, "ZRB_FACE_TOKEN": TOKEN} if TOKEN else None
    if (
        program
    ):  # detached, or zsh/bash stop it for reading the terminal ("suspended (tty input)")
        subprocess.Popen(
            [*program, *args],
            env=guarded,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        model = next((a for a in args if not a.startswith("http")), "")
        query = (
            f"?model={urllib.parse.quote(model.removesuffix('.vrm'))}" if model else ""
        )
        print(
            "no desktop app found; opening a browser (see the README to install the app)"
        )
        time.sleep(0.5)  # let the server bind
        # The token in the address is what a browser cannot get any other way; the server trades it
        # for a cookie and redirects, so only this first visit carries it.
        token = f"{'&' if query else '?'}token={urllib.parse.quote(TOKEN)}" if TOKEN else ""
        webbrowser.open(f"http://localhost:{PORT}/{query}{token}")
    print(f"server log: {LOG}")


def stop() -> None:
    """Stop the server: by the pid it wrote, or by whoever holds the port.

    The pid file records when its process began, and that is checked before anything is
    signalled: a file left behind by a crash can name a process that has nothing to do with
    the face by the time this runs.
    """
    pid = daemon.read_pid(PID)
    expected = daemon.read_identity(PID)
    if pid is not None and daemon.running(pid):
        current = daemon.started_at(pid)
        if expected and current and expected != current:
            PID.unlink(missing_ok=True)
            print(
                f"refused: pid {pid} is not the server that wrote {PID} -- the pid was "
                "reused, so nothing was signalled"
            )
            return
        os.kill(pid, signal.SIGTERM)
        PID.unlink(missing_ok=True)
        print(f"stopped pid {pid}")
        return
    others = [one for one in old_pids() if one != pid]
    if not others:
        PID.unlink(missing_ok=True)
        print(f"nothing to stop: no server holds port {PORT}")
        return
    for one in others:
        os.kill(one, signal.SIGTERM)
    print("stopped " + ", ".join(f"pid {one}" for one in others))


def status() -> None:
    pid = daemon.read_pid(PID)
    if pid is not None and daemon.running(pid):
        said = f"running as pid {pid}, from {PID}"
    elif pid is not None:
        said = f"not running: pid {pid} in {PID} is gone"
    else:
        said = f"not running: no pid file ({PID}), so it was started before this file existed"
    reachable = daemon.answering(f"http://127.0.0.1:{PORT}/model", headers=headers())
    print(f"{said}; {'answering' if reachable else 'not answering'} on port {PORT}")


def actions(pool: str = "") -> None:
    for clip in assets.list_clips():
        if not pool or clip["pool"] == pool or clip["pool"].startswith(f"{pool}/"):
            name = f"{clip['pool']}/{clip['name']}"
            print(
                f"{name:26} {clip['seconds'] if clip['seconds'] is not None else '?':>5} s  {clip['description']}"
            )


def ask(path: str):
    """The running server's JSON answer to GET <path>."""
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", headers=headers()),
            timeout=2,
        ) as response:
            return json.loads(response.read())
    except OSError as e:
        sys.exit(
            f"the face server isn't running on port {PORT} ({e}); start it with: zrb-avatar"
        )


def models() -> None:
    names, now = ask("models"), ask("model")
    shown = now["showing"] or [
        now["chosen"] or (names or [""])[0]
    ]  # no window open: what the next one shows
    for name in names:
        print(f"{'*' if name in shown else ' '} {name}")
    if not names:
        print("no models; see: zrb-avatar dirs")


def model(name: str) -> None:
    name = name.removesuffix(".vrm")
    names = ask("models")
    if name not in names:
        sys.exit(f"no model {name!r}; models: {', '.join(names) or 'none'}")
    post({"type": "model", "value": name})


def snapshot(file: str) -> None:
    try:
        with urllib.request.urlopen(
            urllib.request.Request(
                f"http://127.0.0.1:{PORT}/snapshot", headers=headers()
            ),
            timeout=10,
        ) as response:
            image, about = response.read(), response.headers.get("X-Face", "")
    except OSError as e:
        sys.exit(f"no snapshot: is the server running and a window open? ({e})")
    Path(file).write_bytes(image)
    print(f"saved {file}  {about}")


def dirs() -> None:
    for title, folders in (
        ("models", config.MODEL_DIRS),
        ("animations", config.ANIM_DIRS),
    ):
        print(f"{title} (first match wins):")
        for folder in folders:
            print(f"  {folder}{'' if folder.is_dir() else '  (missing)'}")
    print("found models:", ", ".join(sorted(assets.list_models())) or "none")
    for pool, names in sorted(assets.list_anims().items()):
        print(f"found {pool}:", ", ".join(sorted(names)))


def anim(restore: bool) -> None:
    """What the animation folder holds, or put the shipped clips back into it."""
    if restore:
        for note in assets.seed_anims(restore=True):
            print(note)
    for line in assets.anim_report():
        print(line)


def render(pairs: list[str]) -> None:
    """`zrb-avatar render idle_fps=15 active_fps=30`: how the page draws her.

    The server remembers it in `render.json` and writes it into the page it serves, so a reload —
    or the restart `zrb-avatar` does on its own — is what applies it.
    """
    value = {}
    for pair in pairs:
        name, _, raw = pair.partition("=")
        try:
            value[name] = float(raw)
        except ValueError:
            sys.exit(f"zrb-avatar: {pair} is a setting and a number, like sharpness=1")
    post({"type": "render", "value": value})


def main() -> None:
    args = sys.argv[1:]
    command = args[0] if args else ""
    if command in ("-h", "--help", "help"):
        print(__doc__)
    elif command in ("-V", "--version"):
        print(installed_version())
    elif command == "serve":
        from zrb_avatar import server

        server.main()
    elif command == "stop":
        stop()
    elif command == "status":
        status()
    elif command == "action" and len(args) == 2:
        post({"type": "action", "value": args[1]})
    elif command == "music" and args[1:] in (["on"], ["off"], ["auto"]):
        post(
            {"type": "music", "value": "auto" if args[1] == "auto" else args[1] == "on"}
        )
    elif command == "models" and len(args) == 1:
        models()
    elif command == "model" and len(args) == 2:
        model(args[1])
    elif command == "actions" and len(args) <= 2:
        actions(args[1] if len(args) == 2 else "")
    elif command == "snapshot" and len(args) <= 2:
        snapshot(args[1] if len(args) == 2 else "zrb-avatar-snapshot.png")
    elif command == "dirs":
        dirs()
    elif command == "render" and len(args) > 1 and all("=" in one for one in args[1:]):
        render(args[1:])
    elif command == "anim" and args[1:] in ([], ["reset"]):
        anim("reset" in args[1:])
    elif command == "init-path":
        # The path is gone as a loading mechanism: zrb imports an init module now, and an
        # `export X="...:$(zrb-avatar init-path)"` must capture nothing while the terminal
        # says what to write instead. The variable carries the prefix zrb runs under, so a
        # white-labeled zrb gets its own name rather than the default one.
        variable = f"{config.prefix()}_INIT_MODULES"
        sys.stderr.write(
            "zrb-avatar: `init-path` is gone. Load this package as an init module instead:\n"
            f'  export {variable}="${{{variable}:+${variable},}}zrb_avatar.zrb_init"\n'
        )
        sys.exit(2)
    elif command in ("action", "music", "model", "models", "anim", "render"):
        sys.exit(__doc__)
    elif command.startswith("-"):
        # An option this program has not got. Falling through would hand it to `start` as
        # though it were a model name, and `start` restarts the face -- which is how
        # `zrb-avatar --version` came back with a server and no version at all.
        sys.stderr.write(f"zrb-avatar: unknown option {command!r}\n\n")
        sys.stderr.write(__doc__ or "")
        sys.exit(2)
    else:
        start(args)


if __name__ == "__main__":
    main()
