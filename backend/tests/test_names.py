"""Every name the app's code uses must exist, and the new modules import only what they use.

No linter is configured, and Python only finds a missing name when the line runs: a
helper moved to another module leaves `NameError` on the paths no test walks. This
reads every module under `app/` with `symtable` (the compiler's own view of which
name is local, global or imported) and fails on a global name that no module-level
statement binds.

For the modules the restructure made (`app/api`, `app/services`, `app/errors.py`,
`app/products.py`) it also fails on an import nothing uses: they were filled by
moving code, and what a move leaves behind is exactly that.
"""
from __future__ import annotations

import ast
import builtins
import io
import symtable
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"
MODULES = sorted(p for p in APP.rglob("*.py"))
# The modules that must not import what they do not use.
TIDY = [p for p in MODULES
        if p.parent.name in ("api", "services") or p.name in ("errors.py", "products.py")]
MODULE_NAMES = {"__name__", "__file__", "__doc__", "__package__", "__spec__", "__path__", "__builtins__"}


def _scopes(table: symtable.SymbolTable):
    yield table
    for child in table.get_children():
        yield from _scopes(child)


def _bound_at_module_level(table: symtable.SymbolTable) -> set[str]:
    return {s.get_name() for s in table.get_symbols()
            if s.is_assigned() or s.is_imported() or s.is_namespace()}


def _declared_global(tree: ast.AST) -> set[str]:
    """Names a function assigns through `global x`: bound at module level when it runs."""
    return {name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names}


def undefined_names(path: Path) -> list[str]:
    source = io.open(path, encoding="utf-8").read()
    table = symtable.symtable(source, str(path), "exec")
    known = _bound_at_module_level(table) | set(dir(builtins)) | MODULE_NAMES | _declared_global(ast.parse(source))
    missing = set()
    for scope in _scopes(table):
        for s in scope.get_symbols():
            if not s.is_referenced() or s.get_name() in known:
                continue
            # at module level: used and never bound; below it: a global nobody binds
            if scope is table or s.is_global():
                missing.add(s.get_name())
    return sorted(missing)


def unused_imports(path: Path) -> list[str]:
    source = io.open(path, encoding="utf-8").read()
    table = symtable.symtable(source, str(path), "exec")
    imported = {s.get_name() for s in table.get_symbols() if s.is_imported()}
    used = set()
    for scope in _scopes(table):
        for s in scope.get_symbols():
            if s.is_referenced() and (scope is table or s.is_global() or s.is_free()):
                used.add(s.get_name())
    for node in ast.walk(ast.parse(source)):
        # a name used only in an annotation is not in the symbol table (annotations are
        # not evaluated), but it is used. Only annotations: counting every name in the
        # file took a local that hides an import (`faces = [...]`) for a use of it.
        notes = [getattr(node, "annotation", None), getattr(node, "returns", None)]
        for note in notes:
            if isinstance(note, ast.AST):
                used |= {n.id for n in ast.walk(note) if isinstance(n, ast.Name)}
        # a name listed in __all__ is imported to be passed on
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            used |= {e.value for e in getattr(node.value, "elts", []) if isinstance(e, ast.Constant)}
    return sorted(imported - used - {"annotations"})


def test_the_check_finds_a_missing_name(tmp_path):
    """The check itself: a name used and never bound is reported, in a function too."""
    p = tmp_path / "m.py"
    p.write_text("import os\nimport json\n\n\ndef f(a):\n    b = a + 1\n    return helper(b) + os.sep + gone\n",
                 encoding="utf-8")
    assert undefined_names(p) == ["gone", "helper"]
    assert unused_imports(p) == ["json"]


def test_an_import_hidden_by_a_local_name_is_unused(tmp_path):
    """An import a function shadows with a local of the same name is not used by it; a
    name used only in an annotation is."""
    p = tmp_path / "m.py"
    p.write_text("from __future__ import annotations\n\nimport os\nimport shutil\nimport sys\n\n\n"
                 "def f(a: os.PathLike) -> sys.int_info:\n    shutil = [a]\n    return shutil\n",
                 encoding="utf-8")
    assert unused_imports(p) == ["shutil"]


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(APP)).replace("\\", "/"))
def test_every_name_is_bound(path):
    missing = undefined_names(path)
    assert not missing, f"names nothing binds: {missing}"


@pytest.mark.parametrize("path", TIDY, ids=lambda p: str(p.relative_to(APP)).replace("\\", "/"))
def test_the_new_modules_import_only_what_they_use(path):
    unused = unused_imports(path)
    assert not unused, f"unused imports: {unused}"


def test_the_modules_were_found():
    assert len(MODULES) >= 30
