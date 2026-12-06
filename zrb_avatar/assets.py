"""Model and animation asset discovery, template seeding, and VRMA metadata parsing.

Pure filesystem/glTF helpers parameterized by directory paths so callers (the
server, CLI, zrb tools, and unit tests) never depend on hidden global state.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
from importlib import metadata
from pathlib import Path

from zrb_avatar import config

NAME = re.compile(r"[\w .()-]+")  # a file name without its extension; no slashes
POOL = re.compile(r"[\w-]+")

# Pools created empty in the home animation folder so users can drop their own clips in.
EVENT_POOLS = ("greeting", "cover/chest", "cover/bottom", "cover/all")


def list_models(model_dirs: list[Path] | None = None) -> dict[str, Path]:
    """Every <name>.vrm in *model_dirs*; an earlier folder wins."""
    dirs = config.MODEL_DIRS if model_dirs is None else model_dirs
    found: dict[str, Path] = {}
    for folder in reversed(dirs):
        found.update({f.stem: f for f in folder.glob("*.vrm") if NAME.fullmatch(f.stem)})
    return found


def load_model_notes(model_dirs: list[Path] | None = None) -> dict[str, Path]:
    """`<name>.json` for every model, looked for beside the `.vrm` that name resolves to."""
    beside = {name: vrm.with_suffix(".json") for name, vrm in list_models(model_dirs).items()}
    return {name: note for name, note in beside.items() if note.is_file()}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package_version(here: Path | None = None) -> str:
    """The version the copies came from, so `zrb-avatar anim` can say what it holds.

    Read from pyproject.toml when it sits beside the package: an editable install keeps the
    version it was installed at, so its metadata goes stale the moment the version is bumped.
    """
    base = config.HERE if here is None else here
    project = base.parent / "pyproject.toml"
    try:
        for line in project.read_text(encoding="utf-8").splitlines():
            if line.startswith("version = "):
                return line.split('"')[1]
    except (OSError, IndexError):
        pass
    try:
        return metadata.version("zrb-avatar")
    except metadata.PackageNotFoundError:
        return ""


def read_template(template_file: Path | None = None) -> dict:
    """What was copied into the home folder: {"version", "files": {path: sha}, "deleted": set}.

    A missing or unreadable manifest reads as empty, making every file in the folder look
    like the user's own so nothing is ever overwritten on the strength of an unreadable file.
    """
    path = config.TEMPLATE_FILE if template_file is None else template_file
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        files = saved["files"]
        deleted = saved.get("deleted") or []
        return {
            "version": str(saved.get("version", "")),
            "files": {str(k): str(v) for k, v in files.items()},
            "deleted": {str(rel) for rel in deleted},
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"version": "", "files": {}, "deleted": set()}


def write_template(
    files: dict[str, str],
    deleted: set[str],
    template_file: Path | None = None,
    here: Path | None = None,
) -> None:
    path = config.TEMPLATE_FILE if template_file is None else template_file
    path.parent.mkdir(parents=True, exist_ok=True)
    half = path.with_name(path.name + ".new")
    half.write_text(
        json.dumps(
            {
                "version": package_version(here),
                "files": files,
                "deleted": sorted(deleted),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    half.replace(path)


def _sync_one(
    rel: str,
    shipped: Path,
    known: dict[str, str],
    notes: list[str],
    anim_home: Path,
) -> str | None:
    """Bring one shipped clip into the home folder; returns the digest to record for it."""
    target = anim_home / rel
    want = _digest(shipped)
    copied = known.get(rel)
    have = _digest(target) if target.is_file() else None
    if have is None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(shipped, target)
        notes.append(f"copied {rel}")
        return want
    if copied == have:  # still byte for byte what was copied
        if have != want:
            shutil.copy2(shipped, target)
            notes.append(f"updated {rel}")
        return want
    if copied is None and have == want:  # identical to the package: nothing to keep apart
        return want
    notes.append(f"kept {rel} (edited)")
    return None


def _retire(
    shipped: dict[str, Path],
    known: dict[str, str],
    restore: bool,
    notes: list[str],
    anim_home: Path,
) -> dict[str, str]:
    """Clips the package no longer ships: gone when untouched and `restore`, else kept."""
    kept: dict[str, str] = {}
    for rel, copied in sorted(known.items()):
        if rel in shipped:
            continue
        target = anim_home / rel
        untouched = target.is_file() and _digest(target) == copied
        if untouched and restore:
            target.unlink()
            notes.append(f"removed {rel} (no longer shipped)")
        elif untouched:
            kept[rel] = copied
            notes.append(f"kept {rel} (no longer shipped; `zrb-avatar anim reset` removes it)")
        else:
            notes.append(f"kept {rel} (edited, no longer shipped)")
    return kept


def _skipped(
    rel: str,
    target: Path,
    known: dict[str, str],
    deleted: set[str],
    restore: bool,
    notes: list[str],
) -> bool:
    """True when a clip is left out of the copy pass, because the user deleted it."""
    if target.is_file():  # back by hand: no longer deleted
        deleted.discard(rel)
        return False
    if restore:
        deleted.discard(rel)
        return False
    if rel in deleted or known.get(rel) is not None:
        deleted.add(rel)
        notes.append(f"kept {rel} deleted (bring it back with `zrb-avatar anim reset`)")
        return True
    return False


def seed_anims(
    restore: bool = False,
    source: Path | None = None,
    *,
    anim_home: Path | None = None,
    template_file: Path | None = None,
    event_pools: tuple[str, ...] = EVENT_POOLS,
    here: Path | None = None,
) -> list[str]:
    """Copy the shipped clips into the home folder, and keep the copies level with the package."""
    src = config.SHIPPED_ANIMS if source is None else source
    home = config.ANIM_HOME if anim_home is None else anim_home
    manifest = config.TEMPLATE_FILE if template_file is None else template_file
    shipped = {p.relative_to(src).as_posix(): p for p in src.rglob("*.vrma")}
    for pool in event_pools:
        (home / pool).mkdir(parents=True, exist_ok=True)
    if not shipped:
        return []
    template = read_template(manifest)
    known, deleted = template["files"], set(template["deleted"])
    files: dict[str, str] = {}
    notes: list[str] = []
    for rel, path in sorted(shipped.items()):
        if _skipped(rel, home / rel, known, deleted, restore, notes):
            continue
        digest = _sync_one(rel, path, known, notes, home)
        if digest is not None:
            files[rel] = digest
    files.update(_retire(shipped, known, restore, notes, home))
    changed = (
        files != known
        or deleted != template["deleted"]
        or template["version"] != package_version(here)
    )
    if changed:
        write_template(files, deleted, manifest, here)
    return notes


def anim_report(
    *,
    anim_home: Path | None = None,
    template_file: Path | None = None,
    shipped_anims: Path | None = None,
) -> list[str]:
    """What the home folder holds and which clips are the user's own: `zrb-avatar anim`."""
    home = config.ANIM_HOME if anim_home is None else anim_home
    manifest = config.TEMPLATE_FILE if template_file is None else template_file
    shipped = config.SHIPPED_ANIMS if shipped_anims is None else shipped_anims
    if not home.is_dir():
        return [f"{home} does not exist yet; every clip is read from {shipped}"]
    known = read_template(manifest)
    mine, copied = [], []
    for path in sorted(home.rglob("*.vrma")):
        rel = path.relative_to(home).as_posix()
        (copied if known["files"].get(rel) == _digest(path) else mine).append(rel)
    lines = [
        f"{home} (copied from {known['version'] or 'an unknown version'})",
        f"  {len(copied)} as shipped, {len(mine)} your own, {len(known['deleted'])} deleted",
    ]
    return (
        lines
        + [f"  yours: {rel}" for rel in mine]
        + [f"  deleted: {rel}" for rel in sorted(known["deleted"])]
    )


def list_anims(
    anim_dirs: list[Path] | None = None,
    template_file: Path | None = None,
) -> dict[str, dict[str, Path]]:
    """pool -> name -> file, for every <pool>/<name>.vrma in *anim_dirs*."""
    dirs = config.ANIM_DIRS if anim_dirs is None else anim_dirs
    deleted = read_template(template_file)["deleted"]
    found: dict[str, dict[str, Path]] = {}
    for folder in reversed(dirs):
        for f in folder.rglob("*.vrma"):
            pool = f.parent.relative_to(folder).parts
            if (
                pool
                and all(POOL.fullmatch(part) for part in pool)
                and NAME.fullmatch(f.stem)
                and "/".join((*pool, f.name)) not in deleted
            ):
                found.setdefault("/".join(pool), {})[f.stem] = f
    return found


def clip_info(file: Path) -> dict:
    """What a .vrma says about itself: its description and length in seconds."""
    info: dict = {"description": "", "seconds": None}
    try:
        with open(file, "rb") as f:
            head = f.read(20)
            size = struct.unpack_from("<I", head, 12)[0]
            gltf = json.loads(f.read(size))
        animation = gltf["animations"][0]
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error):
        return info
    if not isinstance(animation, dict):
        return info
    extras = animation.get("extras")
    if isinstance(extras, dict) and isinstance(extras.get("description"), str):
        info["description"] = extras["description"]
    try:
        seconds = gltf["accessors"][animation["samplers"][0]["input"]]["max"][0]
    except (KeyError, IndexError, TypeError):
        return info
    if (
        isinstance(seconds, (int, float))
        and not isinstance(seconds, bool)
        and 0 <= seconds < float("inf")
    ):
        info["seconds"] = round(float(seconds), 1)
    return info


def list_clips(
    anim_dirs: list[Path] | None = None,
    template_file: Path | None = None,
) -> list[dict]:
    """Every clip, as {"pool", "name", "description", "seconds"}, actions first."""
    return [
        {"pool": pool, "name": name, **clip_info(file)}
        for pool, names in sorted(
            list_anims(anim_dirs, template_file).items(),
            key=lambda item: (item[0].split("/")[0] != "actions", item[0]),
        )
        for name, file in sorted(names.items())
    ]


def playable_clips(
    anim_dirs: list[Path] | None = None,
    template_file: Path | None = None,
) -> dict[str, dict]:
    """Every name a clip can be asked for by -> the clip."""
    found = list_clips(anim_dirs, template_file)
    names = {f"{clip['pool']}/{clip['name']}": clip for clip in found}
    for clip in found:
        if clip["pool"] == "actions" or clip["pool"].startswith("actions/"):
            names.setdefault(
                f"{clip['pool']}/{clip['name']}".removeprefix("actions/"), clip
            )
    return names


def short_name(clip: dict, names: dict[str, dict]) -> str:
    """The name to show for *clip*: an action's short name where it means this clip, else full."""
    full = f"{clip['pool']}/{clip['name']}"
    short = full.removeprefix("actions/")
    return short if short != full and names.get(short) is clip else full
