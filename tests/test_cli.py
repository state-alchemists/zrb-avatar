"""CLI argument handling tests (`zrb-avatar`)."""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
import sys
from unittest import mock

from zrb_avatar import __main__ as cli


def run_cli(argv: list[str], start=cli.start) -> tuple[str, str, int]:
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(cli, "start", start):
        with mock.patch.object(sys, "argv", ["zrb-avatar", *argv]):
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    cli.main()
            except SystemExit as leaving:
                code = leaving.code if isinstance(leaving.code, int) else 1
    return out.getvalue(), err.getvalue(), code


def test_version_prints_metadata_version_and_starts_nothing() -> None:
    started: list[list[str]] = []
    said, _, code = run_cli(["--version"], lambda args: started.append(args))
    assert started == []
    assert code == 0
    assert said.strip() and said.strip()[0].isdigit()
    try:
        installed = importlib.metadata.version("zrb-avatar")
    except importlib.metadata.PackageNotFoundError:
        installed = "0.0.0"
    assert said.strip() == installed


def test_unknown_option_is_refused_and_starts_nothing() -> None:
    started: list[list[str]] = []
    _, refused, code = run_cli(["--nonsense"], lambda args: started.append(args))
    assert code == 2
    assert started == []
    assert "unknown option '--nonsense'" in refused


def test_init_path_is_gone_and_says_what_to_write_instead() -> None:
    started: list[list[str]] = []
    said, refused, code = run_cli(["init-path"], lambda args: started.append(args))
    assert code == 2
    assert started == []
    assert said == ""
    assert "zrb-avatar: `init-path` is gone." in refused
    assert (
        'export ZRB_INIT_MODULES="${ZRB_INIT_MODULES:+$ZRB_INIT_MODULES,}zrb_avatar.zrb_init"'
        in refused
    )


def test_init_path_names_the_variable_zrb_reads_under_its_own_prefix(monkeypatch) -> None:
    """A white-labeled zrb reads `<its prefix>_INIT_MODULES`; the default name would be ignored."""
    monkeypatch.setenv("_ZRB_ENV_PREFIX", "ACME")
    started: list[list[str]] = []
    said, refused, code = run_cli(["init-path"], lambda args: started.append(args))
    assert code == 2
    assert started == []
    assert said == ""
    assert (
        'export ACME_INIT_MODULES="${ACME_INIT_MODULES:+$ACME_INIT_MODULES,}zrb_avatar.zrb_init"'
        in refused
    )
    assert "ZRB_INIT_MODULES" not in refused


def test_model_name_reaches_start() -> None:
    started: list[list[str]] = []
    run_cli(["tara-navy-dress"], lambda args: started.append(args))
    assert started == [["tara-navy-dress"]]


def test_help_prints_usage_and_starts_nothing() -> None:
    started: list[list[str]] = []
    said, _, code = run_cli(["--help"], lambda args: started.append(args))
    assert code == 0
    assert started == []
    assert "zrb-avatar status" in said
    assert "--version" in said


def test_window_honours_custom_env_prefix(monkeypatch) -> None:
    monkeypatch.setenv("_ZRB_ENV_PREFIX", "ACME")
    monkeypatch.delenv("ZRB_AVATAR_APP", raising=False)
    monkeypatch.setenv("ACME_AVATAR_APP", "/opt/acme-avatar")
    assert cli.window() == ["/opt/acme-avatar"]
