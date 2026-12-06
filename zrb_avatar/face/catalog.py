"""Read-only views of the models and animation clips on disk."""

from __future__ import annotations

from pathlib import Path

from zrb_avatar import assets
from zrb_avatar.assets import EVENT_POOLS
from zrb_avatar.config import HERE, SHIPPED_ANIMS
from zrb_avatar.face import state


def models() -> dict[str, Path]:
    """Every <name>.vrm in `state.MODEL_DIRS`; an earlier folder wins."""
    return assets.list_models(state.MODEL_DIRS)


def model_notes() -> dict[str, Path]:
    """`<name>.json` for every model, looked for beside the `.vrm` that name resolves to."""
    return assets.load_model_notes(state.MODEL_DIRS)


def seed_anims(restore: bool = False, source: Path | None = None) -> list[str]:
    """Copy the shipped clips into the home folder, and keep the copies level with the package."""
    return assets.seed_anims(
        restore=restore,
        source=source or SHIPPED_ANIMS,
        anim_home=state.ANIM_HOME,
        template_file=state.TEMPLATE_FILE,
        event_pools=EVENT_POOLS,
        here=HERE,
    )


def anim_report() -> list[str]:
    """What the home folder holds and which clips are the user's own: `zrb-avatar anim`."""
    return assets.anim_report(
        anim_home=state.ANIM_HOME,
        template_file=state.TEMPLATE_FILE,
        shipped_anims=SHIPPED_ANIMS,
    )


def anims() -> dict[str, dict[str, Path]]:
    """pool -> name -> file, for every <pool>/<name>.vrma in `state.ANIM_DIRS`."""
    return assets.list_anims(state.ANIM_DIRS, state.TEMPLATE_FILE)


def clips() -> list[dict]:
    """Every clip, as {"pool", "name", "description", "seconds"}, actions first."""
    return assets.list_clips(state.ANIM_DIRS, state.TEMPLATE_FILE)


def playable() -> dict[str, dict]:
    """Every name a clip can be asked for -> the clip."""
    return assets.playable_clips(state.ANIM_DIRS, state.TEMPLATE_FILE)
