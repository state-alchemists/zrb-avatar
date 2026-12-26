"""zrb-avatar: a 3D character for zrb in a small, see-through, always-on-top window.

zrb loads this package by name -- `ZRB_INIT_MODULES=zrb_avatar` -- so the package is the
entry point and there is no separate init module. `zrb_side.py` holds what loading it
registers; it is imported only when zrb with its plugin facade is there, because the
server and the console command run on their own.
"""

try:
    import zrb.plugin  # noqa: F401
except ModuleNotFoundError as missing:
    # No zrb, or a zrb older than the facade: the face server still runs.
    # A failure inside zrb.plugin is not that case, and must not be swallowed.
    if missing.name not in ("zrb", "zrb.plugin"):
        raise
else:
    from zrb_avatar import zrb_side  # noqa: F401
