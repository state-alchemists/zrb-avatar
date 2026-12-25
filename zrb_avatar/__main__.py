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

Every command here is also a zrb task: `zrb avatar status` says what `zrb-avatar status` does.
"""

import sys

from zrb_avatar import commands, config

# What a command does lives in `zrb_avatar/commands.py`, and `zrb_avatar/tasks.py` calls the same
# functions for `zrb avatar`; this module only reads argv, prints what it is handed, and exits.


def main() -> None:
    """Run the console command: print what it says, and exit as it asks."""
    args = sys.argv[1:]
    command = args[0] if args else ""
    try:
        said = _run(command, args)
    except commands.CommandError as error:
        sys.exit(str(error))
    if said:
        print(said)


def _run(command: str, args: list[str]) -> str | None:
    """The string *command* says, or None when it only acts.

    A word this program has not got, or a command missing its argument, is refused
    here: falling through would hand it to `start`, which restarts the face.
    """
    if command in ("-h", "--help", "help"):
        return __doc__
    elif command in ("-V", "--version"):
        return commands.installed_version()
    elif command == "serve":
        commands.serve()
    elif command == "stop":
        return commands.stop()
    elif command == "status":
        return commands.status()
    elif command == "action" and len(args) == 2:
        commands.post({"type": "action", "value": args[1]})
    elif command == "music" and len(args) == 2 and args[1] in commands.MUSIC_MODES:
        commands.music(args[1])
    elif command == "models" and len(args) == 1:
        return commands.models()
    elif command == "model" and len(args) == 2:
        commands.model(args[1])
    elif command == "actions" and len(args) <= 2:
        return commands.actions(args[1] if len(args) == 2 else "")
    elif command == "snapshot" and len(args) <= 2:
        return commands.snapshot(
            args[1] if len(args) == 2 else "zrb-avatar-snapshot.png"
        )
    elif command == "dirs":
        return commands.dirs()
    elif command == "render" and len(args) > 1 and all("=" in one for one in args[1:]):
        commands.render(args[1:])
    elif command == "anim" and args[1:] in ([], ["reset"]):
        return commands.anim("reset" in args[1:])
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
        return commands.start(args)
    return None


if __name__ == "__main__":
    main()
