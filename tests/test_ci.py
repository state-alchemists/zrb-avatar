"""CI security and hygiene guards for `.github/workflows/*.yml`.

Five rules enforced on every workflow file:
  1. A workflow referencing `secrets.*` must never trigger on `pull_request:`.
  2. No workflow checks out a pull request's head ref/sha.
  3. Every external `uses:` action is pinned to a 40-char commit SHA.
  4. Every runner names an explicit OS image, never `-latest`.
  5. Every workflow declares explicit `permissions:`.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"

_PULL_REQUEST = re.compile(r"^ {2}pull_request:\s*$", re.MULTILINE)
_SECRET = re.compile(r"\bsecrets\.[A-Za-z_]")
_HEAD = re.compile(
    r"github\.event\.pull_request\.(?:head\.(?:sha|ref)|merge_commit_sha)"
    r"|github\.head_ref"
)
_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)", re.MULTILINE)
_COMMIT = re.compile(r"[0-9a-f]{40}")
_LABEL_SITE = re.compile(r"^\s*(?:-\s+)?(?:runs-on|os):\s*(.+)$", re.MULTILINE)
_WORD = re.compile(r"[\w.\-]+")
_PERMISSIONS = re.compile(r"^ {0,4}permissions:", re.MULTILINE)


def moving_label(text: str) -> str | None:
    """Return the first `-latest` runner label in *text*, if any."""
    for site in _LABEL_SITE.finditer(text):
        for word in _WORD.findall(site.group(1)):
            if word.endswith("-latest"):
                return word
    return None


def _workflow_texts() -> dict[str, str]:
    texts = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(WORKFLOWS.glob("*.yml"))
    }
    assert texts, "no workflow found under .github/workflows"
    return texts


def test_workflows_satisfy_security_rules() -> None:
    for name, text in _workflow_texts().items():
        assert not (_SECRET.search(text) and _PULL_REQUEST.search(text)), (
            f"{name} names a secret and is triggered by pull_request; use pull_request_target."
        )

        head = _HEAD.search(text)
        assert not head, f"{name} names the pull request's head: {head.group(0)}."

        for uses in _USES.findall(text):
            if uses.startswith("./") or uses.startswith("docker://"):
                continue
            assert _COMMIT.fullmatch(uses.rpartition("@")[2]), (
                f"{name} uses an unpinned action: {uses}."
            )

        label = moving_label(text)
        assert not label, f"{name} runs on a moving label: {label}."

        assert _PERMISSIONS.search(text), f"{name} declares no permissions."


def test_ci_guard_regexes_match_expected_cases() -> None:
    pr_with_secret = (
        "on:\n  pull_request:\n    branches:\n      - main\n"
        "    env:\n      KEY: ${{ secrets.OPENAI_API_KEY }}\n"
    )
    assert _SECRET.search(pr_with_secret) and _PULL_REQUEST.search(pr_with_secret)
    assert not _PULL_REQUEST.search(
        "on:\n  pull_request_target:\n    branches:\n      - main\n"
    )
    assert not _HEAD.search(
        "if: github.event.pull_request.head.repo.full_name == github.repository"
    )
    assert _HEAD.search("ref: ${{ github.event.pull_request.head.sha }}")
    assert _HEAD.search("ref: ${{ github.head_ref }}")

    assert _COMMIT.fullmatch("11d5960a326750d5838078e36cf38b85af677262")
    assert not _COMMIT.fullmatch("v4")

    assert moving_label("    runs-on: ubuntu-latest") == "ubuntu-latest"
    assert (
        moving_label("        os: [ubuntu-26.04]\n          - os: macos-latest")
        == "macos-latest"
    )
    assert moving_label("    runs-on: ${{ matrix.os }}") is None
    assert moving_label("  # a -latest label is a moving pointer") is None

    assert _PERMISSIONS.search("jobs:\n  test:\n    permissions:\n      contents: read\n")
    assert _PERMISSIONS.search("permissions:\n  contents: read\n")
    assert not _PERMISSIONS.search("jobs:\n  test:\n    runs-on: ubuntu-26.04\n")
