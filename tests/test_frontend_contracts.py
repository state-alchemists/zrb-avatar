"""Cross-language frontend/backend contracts, HTML DOM anchors, and Node syntax/unit checks."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = ROOT / "zrb_avatar" / "js"
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
FACE_HTML = ROOT / "zrb_avatar" / "face.html"


def _offered_tuple(source_path: Path, name: str) -> list[str]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            assert isinstance(node.value, ast.Tuple)
            return [elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)]
    raise AssertionError(f"{name} not found in {source_path}")


def test_pose_vocabulary_matches_between_python_and_js() -> None:
    pose_spec_py = ROOT / "zrb_avatar" / "zrb_plugin" / "pose_spec.py"
    vocab_js = (JS_DIR / "pose_vocab.js").read_text(encoding="utf-8")

    for js_name, py_name in (
        ("HANDS", "POSE_HANDS"),
        ("HEAD", "POSE_HEAD"),
        ("BODY", "POSE_BODY"),
        ("FINGERS", "POSE_FINGERS"),
        ("PALMS", "POSE_PALMS"),
        ("GESTURES", "POSE_GESTURES"),
    ):
        match = re.search(rf"^export const {js_name} = \{{(.*?)^\}};", vocab_js, re.S | re.M)
        assert match, f"{js_name} not found in pose_vocab.js"
        block = match.group(1)
        for offered in _offered_tuple(pose_spec_py, py_name):
            assert re.search(rf"(^|[{{,\s])'?{re.escape(offered)}'?: [\[{{]", block, re.M), (
                js_name,
                offered,
            )


def test_face_emotions_and_strengths_match_between_python_and_js() -> None:
    tools_py = ROOT / "zrb_avatar" / "zrb_plugin" / "tools.py"
    expr_js = (JS_DIR / "expression.js").read_text(encoding="utf-8")

    presets_js = re.findall(
        r"'(\w+)'", re.search(r"const EMOTIONS = \[(.*?)\]", expr_js).group(1)
    )
    blends_js = re.findall(
        r"(\w+): \{", re.search(r"const BLENDS = \{(.*?)\n\};", expr_js, re.S).group(1)
    )
    strengths_js = re.findall(
        r"(\w+): [\d.]+", re.search(r"const STRENGTHS = \{(.*?)\};", expr_js).group(1)
    )

    assert _offered_tuple(tools_py, "FACES") == [*presets_js, *blends_js]
    # Check FACE_STRENGTHS keys via AST dict keys.
    tree = ast.parse(tools_py.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "FACE_STRENGTHS" for t in node.targets
        ):
            assert isinstance(node.value, ast.Dict)
            py_strengths = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
            assert py_strengths == strengths_js
            return
    raise AssertionError("FACE_STRENGTHS not found")


def test_face_html_dom_contract() -> None:
    html = FACE_HTML.read_text(encoding="utf-8")
    for required_id in (
        "subtitle",
        "bottom",
        "status",
        "history",
        "history-handle",
        "history-log",
        "history-new",
        "choice",
        "choice-header",
        "choice-context",
        "choice-question",
        "choice-options",
        "choice-count",
        "say",
        "typed",
        "controls",
        "state",
        "talk",
        "voice",
        "lens",
        "lit",
    ):
        assert f'id="{required_id}"' in html, required_id
    assert re.search(r'<section id="choice"[^>]*\bhidden\b', html)
    assert re.search(r"#choice\[hidden\]\s*\{\s*display:\s*none", html)
    assert re.search(r'<div id="choice-context"[^>]*class="[^"]*\bmarkdown\b', html)
    assert re.search(r'<div id="choice-question"[^>]*class="[^"]*\bmarkdown\b', html)
    main_js = (JS_DIR / "main.js").read_text(encoding="utf-8")
    assert re.search(r"desktop\.watch\([^)]*#choice\b", main_js)


def test_the_page_reads_every_render_setting_the_server_writes() -> None:
    main_js = (JS_DIR / "main.js").read_text(encoding="utf-8")
    for name in ("idle_fps", "active_fps", "sharpness"):
        assert f"setting('{name}'" in main_js, name


def test_tools_cli_help_and_all_js_syntax_with_node() -> None:
    help_run = subprocess.run(
        [sys.executable, str(TOOLS_DIR / "gltf2vrma.py"), "--help"],
        capture_output=True,
        text=True,
    )
    assert help_run.returncode == 0 and "OUT_DIR" in help_run.stdout

    if not shutil.which("node"):
        return

    js_files = [
        *sorted(JS_DIR.glob("*.js")),
        *sorted(APP_DIR.glob("*.js")),
        *sorted(TOOLS_DIR.glob("*.mjs")),
    ]
    for path in js_files:
        checked = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        assert checked.returncode == 0, (path.name, checked.stderr)

    # Execute Node's built-in unit tests for pure JS modules.
    js_test = ROOT / "tests" / "js" / "test_frontend.mjs"
    ran = subprocess.run(["node", "--test", str(js_test)], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout + ran.stderr
