"""`zrb avatar ...`: the console commands as zrb tasks.

Each task calls the same function `zrb-avatar` calls and returns what that function
says, so zrb's runner prints it; a command that only acts returns None, and one that
cannot do what it was asked raises, which fails the run.

The work lives in `zrb_avatar/commands.py`, beside the console script that shares it:
`zrb_avatar/__main__.py` prints what these actions return, so the two surfaces cannot
drift apart. Loading this module goes through `zrb_avatar/zrb_side.py`, which has
already checked the plugin API, so the version check is not repeated here.
"""

from zrb import AnyContext, Group, StrInput, cli, make_task

from zrb_avatar import commands

avatar_group = cli.add_group(
    Group("avatar", description="The face window and the server behind it")
)


@make_task(
    name="start",
    description="Restart the server and open a window on it",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="model",
        description="The model to show; empty for the one she last showed",
        # The pair an empty default needs: `allow_empty` lets the empty value stand, and
        # `always_prompt` off keeps the CLI from asking for it. zrb's own optional inputs
        # set both.
        default="",
        allow_empty=True,
        always_prompt=False,
    ),
)
def avatar_start(ctx: AnyContext) -> str:
    return commands.start([ctx.input.model] if ctx.input.model else [])


@make_task(
    name="serve",
    description="Run the server in the foreground",
    group=avatar_group,
    retries=0,
)
def avatar_serve(_: AnyContext) -> None:
    commands.serve()


@make_task(
    name="stop",
    description="Stop the background server",
    group=avatar_group,
    retries=0,
)
def avatar_stop(_: AnyContext) -> str:
    return commands.stop()


@make_task(
    name="status",
    description="Whether the server is running, and whether it answers",
    group=avatar_group,
    retries=0,
)
def avatar_status(_: AnyContext) -> str:
    return commands.status()


@make_task(
    name="action",
    description="Play an animation once: a name in anim/actions/, or <pool>/<name> for any clip",
    group=avatar_group,
    retries=0,
    input=StrInput(name="name", description="The clip, as `zrb avatar actions` lists it"),
)
def avatar_action(ctx: AnyContext) -> None:
    commands.post({"type": "action", "value": ctx.input.name})


@make_task(
    name="music",
    description="Dance while idle, stay still, or follow what the system plays again",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="mode",
        description="on, off or auto",
        default="auto",
        always_prompt=False,
    ),
)
def avatar_music(ctx: AnyContext) -> None:
    commands.music(ctx.input.mode)


@make_task(
    name="models",
    description="List the models, marking the one showing with *",
    group=avatar_group,
    retries=0,
)
def avatar_models(_: AnyContext) -> str:
    return commands.models()


@make_task(
    name="model",
    description="Switch every open window to a model, and remember it for the next start",
    group=avatar_group,
    retries=0,
    input=StrInput(name="name", description="The model, as `zrb avatar models` lists it"),
)
def avatar_model(ctx: AnyContext) -> None:
    commands.model(ctx.input.name)


@make_task(
    name="actions",
    description="List the animations by pool, with how long each takes and what it looks like",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="pool",
        description="One pool, nested ones included",
        default="",
        allow_empty=True,
        always_prompt=False,
    ),
)
def avatar_actions(ctx: AnyContext) -> str | None:
    # A pool holding no clip says nothing, and zrb prints nothing at all for None.
    return commands.actions(ctx.input.pool) or None


@make_task(
    name="snapshot",
    description="Save the window as the user sees it",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="file",
        description="Where to write the picture",
        default="zrb-avatar-snapshot.png",
        always_prompt=False,
    ),
)
def avatar_snapshot(ctx: AnyContext) -> str:
    return commands.snapshot(ctx.input.file)


@make_task(
    name="dirs",
    description="Where models and animations are looked up, and what they hold",
    group=avatar_group,
    retries=0,
)
def avatar_dirs(_: AnyContext) -> str:
    return commands.dirs()


@make_task(
    name="render",
    description="How the page draws her: a reload, or `zrb avatar`, applies it",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="settings",
        description='Settings like "idle_fps=15 active_fps=30 sharpness=2"',
        default="",
        allow_empty=True,
        always_prompt=False,
    ),
)
def avatar_render(ctx: AnyContext) -> None:
    commands.render(ctx.input.settings.split())


@make_task(
    name="anim",
    description="What the animation folder holds, and which clips are your own",
    group=avatar_group,
    retries=0,
    input=StrInput(
        name="reset",
        description='Write "reset" to put the shipped clips back, keeping the ones you edited',
        default="",
        allow_empty=True,
        always_prompt=False,
    ),
)
def avatar_anim(ctx: AnyContext) -> str:
    return commands.anim(ctx.input.reset.strip().lower() == "reset")
