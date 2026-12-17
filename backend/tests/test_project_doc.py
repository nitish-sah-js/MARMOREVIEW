"""`docs/PROJECT.md` must tell the truth about where things are.

It is the one page a new person (or a new session) reads to find their way, so a
path in it that does not exist, a module it never names, or a helper it names that was
since renamed, sends them wrong. What a test cannot check is whether a sentence is
*right*: that is still read by a person.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "PROJECT.md"
APP = ROOT / "backend" / "app"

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


def _sections(text: str) -> dict[str, str]:
    """Each `## ` section's own text, by its heading."""
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _folder_map() -> list[str]:
    """The first token of every line of the fenced block of the `Folder map` section."""
    m = re.search(r"```\n((?:.*\n)*?)```", _sections(_doc())["Folder map"])
    assert m, "no fenced block in the section 'Folder map'"
    return [line.split()[0] for line in m.group(1).splitlines() if line.strip()]


def _exists_exactly(rel: str) -> bool:
    """Whether the path exists with this spelling (Windows would take `API/` for `api/`)."""
    here = ROOT
    for part in rel.strip("/").split("/"):
        if not here.is_dir() or part not in os.listdir(here):
            return False
        here = here / part
    return True


def _named_tests(text: str) -> set[str]:
    """Every test file the text names, wherever it stands (a table cell, a command)."""
    return set(re.findall(r"\btest_\w+\.py\b", text)) | set(re.findall(r"\b\w+\.test\.tsx?\b", text))


def _missing_symbols(text: str) -> list[str]:
    """The `module.name` references (in backticks) to a module of the backend that has
    no such name: a helper that was renamed must be renamed on the page."""
    modules = {p.stem: p for p in APP.rglob("*.py") if p.stem != "__init__"}
    missing = []
    for span in re.findall(r"`([^`\n]+)`", text):
        for mod, name in re.findall(r"(?<![\w/.])([a-z_]+)\.([A-Za-z_]\w*)", span):
            if mod not in modules or name in ("py", "json", "png", "npz", "md"):
                continue
            source = io.open(modules[mod], encoding="utf-8").read()
            if not re.search(rf"^(?:async def|def|class) {name}\b|^{name}\b[^\n]*=", source, re.M):
                missing.append(f"{mod}.{name}")
    return sorted(set(missing))


def test_every_path_in_the_folder_map_exists():
    paths = _folder_map()
    assert len(paths) >= 20, "the folder map is a map of the project, not a stub"
    missing = [p for p in paths if not _exists_exactly(p)]
    assert missing == [], f"paths the folder map names and the project does not have: {missing}"


def test_the_spelling_of_a_path_counts():
    assert _exists_exactly("backend/app/api/rooms.py")
    assert not _exists_exactly("backend/app/API/rooms.py")


def test_the_folder_map_names_nothing_git_ignores():
    """A path that exists only on a machine that has run the app (`backend/storage/`)
    would make this page's own test fail on a fresh clone."""
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    # Asked without the trailing slash: on a checkout with Windows line ends, the blank
    # line of `.gitignore` is an empty pattern, and it matches any path that ends in one
    # (so every folder git does not track yet, like one added a minute ago).
    paths = [p.rstrip("/") for p in _folder_map()]
    done = subprocess.run(["git", "check-ignore", *paths], cwd=ROOT, capture_output=True, text=True)
    assert done.stdout.split() == [], "the folder map names paths git ignores"


def test_the_folder_map_names_every_module_and_folder():
    """A module or a folder nobody wrote down is where the next person puts code wrong."""
    named = set(_folder_map())
    missing = []
    for layer in ("backend/app", "backend/app/api", "backend/app/services"):
        for path in sorted((ROOT / layer).glob("*.py")):
            if path.name != "__init__.py" and f"{layer}/{path.name}" not in named:
                missing.append(f"{layer}/{path.name}")
    for parent in ("backend/app", "frontend/src"):
        for path in sorted((ROOT / parent).iterdir()):
            if path.is_dir() and path.name != "__pycache__" and f"{parent}/{path.name}/" not in named:
                # a folder whose every module is listed (api/, services/) is named through them
                if not any(n.startswith(f"{parent}/{path.name}/") for n in named):
                    missing.append(f"{parent}/{path.name}/")
    assert missing == [], f"not in the folder map: {missing}"


def test_the_sections_are_the_ones_promised_in_order():
    sections = _sections(_doc())
    assert list(sections) == SECTIONS
    thin = [name for name, body in sections.items() if len([l for l in body.splitlines() if l.strip()]) < 3]
    assert thin == [], f"sections with nothing in them: {thin}"


def test_it_stays_one_page():
    assert len(_doc().splitlines()) < 250, "over 250 lines: move the detail to README.md or CLAUDE.md"


def test_a_test_is_found_wherever_it_is_named():
    text = "held by `test_layers.py`; run `cd backend && pytest -q tests/test_routes_fixture.py`; `layers.test.ts`"
    assert _named_tests(text) == {"test_layers.py", "test_routes_fixture.py", "layers.test.ts"}


def test_every_test_it_names_exists():
    """The document says which test holds each rule; a renamed test must be renamed here."""
    missing = []
    for name in sorted(_named_tests(_doc())):
        folder = ROOT / "backend" / "tests" if name.endswith(".py") else ROOT / "frontend" / "src" / "__tests__"
        if not (folder / name).exists():
            missing.append(name)
    assert missing == [], f"tests the document names and the project does not have: {missing}"


def test_a_helper_that_is_gone_is_found():
    assert _missing_symbols("`scanning.find_room` and `scanning.no_such_helper(...)`") == ["scanning.no_such_helper"]
    # a file's name is not a helper, and neither is a path
    assert _missing_symbols("`scan.json`, `storage.py`, `api/rooms.py`") == []


def test_every_backend_helper_it_names_exists():
    assert _missing_symbols(_doc()) == [], "the page names helpers the backend does not have"
