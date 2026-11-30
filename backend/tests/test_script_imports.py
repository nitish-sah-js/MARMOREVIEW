"""A script that imports a name the app no longer has must fail the suite.

The diagnostic scripts (`scripts/*.py`) reach into the app, some of them into the
private helpers of `app.main`. No test runs them (they need real rooms, a GPU or a
running server), so renaming or moving one of those names broke a script silently:
the next person to run it found out.

The scripts are read, not run: every name a script imports from `app`, and every
attribute it reads on an `app` module it imported, must exist.
"""
from __future__ import annotations

import ast
import importlib
import io
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _is_app(module: str | None) -> bool:
    return bool(module) and (module == "app" or module.startswith("app."))


def _has(module_name: str, name: str) -> bool:
    """Whether `name` can be had from the module: an attribute of it, or a submodule."""
    module = importlib.import_module(module_name)
    if hasattr(module, name):
        return True
    try:
        importlib.import_module(f"{module_name}.{name}")
        return True
    except ImportError:
        return False


def _uses(tree: ast.AST) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """What a script takes from the app: (module, name) pairs, and the local names
    that stand for an app module (`from app import main as app_main` -> app_main)."""
    wanted: list[tuple[str, str]] = []
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and _is_app(node.module):
            for a in node.names:
                wanted.append((node.module, a.name))
                # a submodule imported this way is a module the script reads attributes on
                try:
                    importlib.import_module(f"{node.module}.{a.name}")
                    aliases[a.asname or a.name] = f"{node.module}.{a.name}"
                except ImportError:
                    pass
        elif isinstance(node, ast.Import):
            for a in node.names:
                if _is_app(a.name) and a.asname:
                    aliases[a.asname] = a.name
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in aliases):
            wanted.append((aliases[node.value.id], node.attr))
    return wanted, aliases


def test_a_name_the_app_does_not_have_is_found():
    """The check itself: a missing name is reported, by import and through an alias."""
    source = ("from app.main import app, _no_such_helper\n"
              "from app import main as app_main\n"
              "import app.storage as files\n"
              "app_main.app\n"
              "app_main.no_such_endpoint\n"
              "files.no_such_function\n")
    wanted, aliases = _uses(ast.parse(source))
    assert aliases == {"app_main": "app.main", "files": "app.storage"}
    missing = sorted(f"{m}.{n}" for m, n in set(wanted) if not _has(m, n))
    assert missing == ["app.main._no_such_helper", "app.main.no_such_endpoint", "app.storage.no_such_function"]


def test_every_name_a_script_imports_from_app_exists():
    missing = []
    checked_scripts = 0
    for path in sorted(SCRIPTS.glob("*.py")):
        tree = ast.parse(io.open(path, encoding="utf-8").read(), filename=str(path))
        wanted, _ = _uses(tree)
        if wanted:
            checked_scripts += 1
        for module, name in sorted(set(wanted)):
            if not _has(module, name):
                missing.append(f"{path.name}: {module}.{name}")
    assert missing == [], "scripts use names the app does not have:\n  " + "\n  ".join(missing)
    # not an empty pass: the scripts that reach into the app were found
    assert checked_scripts >= 7, f"only {checked_scripts} scripts were found to use the app"
