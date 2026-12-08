"""Asset discovery, animation seeding/manifest, env prefix, and shipped VRMA integrity tests."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

from zrb_avatar import assets, config


def _make_glb(gltf: dict) -> bytes:
    """Build a minimal valid GLB carrying *gltf* JSON."""
    payload = json.dumps(gltf).encode("utf-8")
    pad = (-len(payload)) % 4
    payload += b" " * pad
    header = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(payload))
    chunk = struct.pack("<I4s", len(payload), b"JSON") + payload
    return header + chunk


def _validate_vrma(path: Path) -> dict:
    data = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data)
    assert magic == b"glTF" and version == 2 and length == len(data), path
    chunks: dict[bytes, bytes] = {}
    offset = 12
    while offset < len(data):
        size, kind = struct.unpack_from("<I4s", data, offset)
        chunks[kind] = data[offset + 8 : offset + 8 + size]
        offset += 8 + size
    gltf = json.loads(chunks[b"JSON"])
    binary = chunks[b"BIN\0"]
    assert "VRMC_vrm_animation" in gltf["extensionsUsed"], path
    humanoid = gltf["extensions"]["VRMC_vrm_animation"]["humanoid"]["humanBones"]
    assert "hips" in humanoid, path
    (animation,) = gltf["animations"]
    frames = None
    for channel in animation["channels"]:
        sampler = animation["samplers"][channel["sampler"]]
        times = gltf["accessors"][sampler["input"]]
        values = gltf["accessors"][sampler["output"]]
        assert times["count"] == values["count"] and values["componentType"] == 5126, path
        frames = frames or times["count"]
        assert times["count"] == frames, path
        view = gltf["bufferViews"][values["bufferView"]]
        start = view.get("byteOffset", 0) + values.get("byteOffset", 0)
        assert start + view["byteLength"] <= len(binary), path
    assert frames and frames > 1, path
    return gltf


def test_env_prefix_resolution(monkeypatch) -> None:
    monkeypatch.delenv(config.PREFIX_VAR, raising=False)
    assert config.env_name("PORT") == "ZRB_AVATAR_PORT"
    monkeypatch.setenv(config.PREFIX_VAR, "ACME")
    assert config.env_name("PORT") == "ACME_AVATAR_PORT"
    assert config.env_get("PORT", "7777") == "7777"
    monkeypatch.setenv("ACME_AVATAR_PORT", "8899")
    assert config.env_get("PORT") == "8899"
    assert config.env_get("PORT", "7777", env_prefix="OTHER") == "7777"


def test_search_paths_nested_pools_and_invalid_pool_rejection(tmp_path: Path) -> None:
    user_anim = tmp_path / "anim"
    (user_anim / "idle").mkdir(parents=True)
    (user_anim / "idle" / "rest.vrma").write_bytes(b"override")
    (user_anim / "actions" / "greetings").mkdir(parents=True)
    (user_anim / "actions" / "greetings" / "hi.vrma").write_bytes(b"hi")
    (user_anim / "bad pool").mkdir(parents=True)
    (user_anim / "bad pool" / "x.vrma").write_bytes(b"x")

    found = assets.list_anims(
        anim_dirs=[user_anim, config.SHIPPED_ANIMS],
        template_file=tmp_path / ".template.json",
    )
    assert found["idle"]["rest"].read_bytes() == b"override"
    assert "Idle" in found["idle"]
    assert found["actions/greetings"]["hi"].read_bytes() == b"hi"
    assert not any(" " in pool for pool in found)


def test_seed_anims_tracks_edits_updates_deletions_and_restore(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    (pkg / "idle").mkdir(parents=True)
    shipped = {"Idle": b"idle-v1", "Gone": b"gone-v1", "Stale": b"stale-v1", "Untouched": b"u-v1"}
    for name, body in shipped.items():
        (pkg / "idle" / f"{name}.vrma").write_bytes(body)

    anim_home = tmp_path / "home-anim"
    manifest = anim_home / ".template.json"

    notes = assets.seed_anims(source=pkg, anim_home=anim_home, template_file=manifest)
    assert notes == [f"copied idle/{name}.vrma" for name in sorted(shipped)]
    assert (anim_home / "idle" / "Idle.vrma").read_bytes() == b"idle-v1"
    for pool in assets.EVENT_POOLS:
        assert (anim_home / pool).is_dir()
    assert assets.seed_anims(source=pkg, anim_home=anim_home, template_file=manifest) == []

    # User edits one, package updates another.
    (anim_home / "idle" / "Gone.vrma").write_bytes(b"mine")
    (pkg / "idle" / "Idle.vrma").write_bytes(b"idle-v2")
    notes = assets.seed_anims(source=pkg, anim_home=anim_home, template_file=manifest)
    assert notes == ["kept idle/Gone.vrma (edited)", "updated idle/Idle.vrma"]
    assert (anim_home / "idle" / "Gone.vrma").read_bytes() == b"mine"
    assert (anim_home / "idle" / "Idle.vrma").read_bytes() == b"idle-v2"

    # Package retires clips.
    (anim_home / "idle" / "Stale.vrma").write_bytes(b"mine-too")
    for name in ("Gone", "Stale", "Untouched"):
        (pkg / "idle" / f"{name}.vrma").unlink()
    notes = assets.seed_anims(restore=True, source=pkg, anim_home=anim_home, template_file=manifest)
    assert notes == [
        "kept idle/Stale.vrma (edited, no longer shipped)",
        "removed idle/Untouched.vrma (no longer shipped)",
    ]
    assert not (anim_home / "idle" / "Untouched.vrma").exists()

    # Lost manifest never overwrites user edits.
    manifest.unlink()
    (pkg / "idle" / "Gone.vrma").write_bytes(b"gone-v2")
    assert assets.seed_anims(source=pkg, anim_home=anim_home, template_file=manifest) == [
        "kept idle/Gone.vrma (edited)"
    ]
    assert (anim_home / "idle" / "Gone.vrma").read_bytes() == b"mine"

    # Deleting a shipped clip records it as deleted and hides it from listing until reset.
    (anim_home / "idle" / "Idle.vrma").unlink()
    deleted_note = "kept idle/Idle.vrma deleted (bring it back with `zrb-avatar anim reset`)"
    assert assets.seed_anims(source=pkg, anim_home=anim_home, template_file=manifest) == [
        "kept idle/Gone.vrma (edited)",
        deleted_note,
    ]
    assert "Idle" not in assets.list_anims([pkg, anim_home], manifest)["idle"]

    assert assets.seed_anims(restore=True, source=pkg, anim_home=anim_home, template_file=manifest) == [
        "kept idle/Gone.vrma (edited)",
        "copied idle/Idle.vrma",
    ]
    assert (anim_home / "idle" / "Idle.vrma").read_bytes() == b"idle-v2"


def test_clip_info_and_playable_resolution(tmp_path: Path) -> None:
    anim_dir = tmp_path / "anim"
    (anim_dir / "actions").mkdir(parents=True)
    (anim_dir / "thinking").mkdir(parents=True)
    (anim_dir / "actions" / "Wave.vrma").write_bytes(
        _make_glb(
            {
                "animations": [
                    {"extras": {"description": "friendly wave"}, "samplers": [{"input": 0}]}
                ],
                "accessors": [{"max": [2.34]}],
            }
        )
    )
    (anim_dir / "actions" / "Broken.vrma").write_bytes(b"not a glb")
    (anim_dir / "thinking" / "Idea.vrma").write_bytes(b"not a glb")

    names = assets.playable_clips([anim_dir], tmp_path / ".template.json")
    assert names["Wave"]["description"] == "friendly wave"
    assert names["Wave"]["seconds"] == 2.3
    assert names["actions/Wave"] is names["Wave"]
    assert names["Broken"]["seconds"] is None
    assert "thinking/Idea" in names and "Idea" not in names
    assert assets.short_name(names["Wave"], names) == "Wave"
    assert assets.short_name(names["thinking/Idea"], names) == "thinking/Idea"


def test_all_shipped_vrma_clips_are_valid_gltf() -> None:
    anim_root = config.SHIPPED_ANIMS
    pools = sorted(p.name for p in anim_root.iterdir() if p.is_dir())
    assert pools == [
        "actions",
        "attention",
        "dance",
        "idle",
        "permission",
        "speaking",
        "thinking",
        "tool",
    ]
    for pool in pools:
        files = sorted((anim_root / pool).glob("*.vrma"))
        assert files, f"nothing to play in anim/{pool}"
        for file in files:
            _validate_vrma(file)
            assert os.path.getsize(file) > 0
