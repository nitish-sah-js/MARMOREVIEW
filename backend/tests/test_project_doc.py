"""`docs/PROJECT.md` must tell the truth about where things are.

It is the one page a new person (or a new session) reads to find their way, so a
path in it that does not exist, or a layer's module it never names, sends them wrong.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "PROJECT.md"

SECTIONS = [
    "What it is",
    "Run it",
    "Folder map",
    "Where new code goes",
    "The layer rules and the tests that enforce them",
    "What happens on an upload, and on a compose",
    "The error contract",
    "The state rule",
    "The naming rule",
    "The gates before a commit",
    "Scaling limits",
    "Where the rest is written",
]


def _doc() -> str:
    return io.open(DOC, encoding="utf-8").read()


def _folder_map() -> list[str]:
    """The first token of every line of the fenced block under `## Folder map`."""
    m = re.search(r"^## Folder map\n(?:.*\n)*?```\n((?:.*\n)*?)```", _doc(), re.M)
    assert m, "no fenced block under '## Folder map'"
    return [line.split()[0] for line in m.group(1).splitlines() if line.strip()]


def test_every_path_in_the_folder_map_exists():
    paths = _folder_map()
    assert len(paths) >= 20, "the folder map is a map of the project, not a stub"
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert missing == [], f"paths the folder map names and the project does not have: {missing}"


def test_the_folder_map_names_every_module_of_the_layers():
    """A router or a service nobody wrote down is where the next person puts code wrong."""
    named = set(_folder_map())
    missing = []
    for layer in ("backend/app/api", "backend/app/services"):
        for path in sorted((ROOT / layer).glob("*.py")):
            if path.name != "__init__.py" and f"{layer}/{path.name}" not in named:
                missing.append(f"{layer}/{path.name}")
    for folder in ("api", "hooks", "lib", "components", "pages", "__tests__"):
        if f"frontend/src/{folder}/" not in named:
            missing.append(f"frontend/src/{folder}/")
    assert missing == [], f"not in the folder map: {missing}"


def test_the_sections_are_the_ones_promised_in_order():
    heads = re.findall(r"^## (.+)$", _doc(), re.M)
    assert heads == SECTIONS


def test_it_stays_one_page():
    assert len(_doc().splitlines()) < 250, "over 250 lines: move the detail to README.md or CLAUDE.md"


def test_every_test_it_names_exists():
    """The document says which test holds each rule; a renamed test must be renamed here."""
    text = _doc()
    missing = []
    for name in sorted(set(re.findall(r"`(?:tests/)?(test_\w+\.py)`", text))):
        if not (ROOT / "backend" / "tests" / name).exists():
            missing.append(name)
    for name in sorted(set(re.findall(r"`(\w+\.test\.tsx?)`", text))):
        if not (ROOT / "frontend" / "src" / "__tests__" / name).exists():
            missing.append(name)
    assert missing == [], f"tests the document names and the project does not have: {missing}"
