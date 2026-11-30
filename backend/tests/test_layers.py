"""The layers of the backend, held by a test.

    app/api/        the endpoints: read the request, check the owner, answer
    app/services/   the room's logic the endpoints share
    app/pipeline/   the vision and the render: arrays in, arrays out

A layer may use the ones below it, never the ones above: a service that imports an
endpoint, or a pipeline step that knows about a request, is how `main.py` grew to
1,700 lines that nothing could be moved out of. The modules are read, not imported.
"""
from __future__ import annotations

import ast
import io
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def _imports(path: Path) -> set[str]:
    """The modules a file imports, as absolute names (`app.services.drawing`, `fastapi`)."""
    package = ["app", *path.relative_to(APP).parent.parts]
    out = set()
    for node in ast.walk(ast.parse(io.open(path, encoding="utf-8").read())):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                module = ".".join(base + ([node.module] if node.module else []))
                # `from . import x` names the submodule x
                out |= {module} | {f"{module}.{a.name}" for a in node.names}
            elif node.module:
                out.add(node.module)
    return out


def _breaks(folder: str, forbidden: tuple[str, ...]) -> list[str]:
    found = []
    for path in sorted((APP / folder).rglob("*.py")):
        for module in sorted(_imports(path)):
            if any(module == f or module.startswith(f + ".") for f in forbidden):
                found.append(f"{path.relative_to(APP).as_posix()} imports {module}")
    return found


def test_the_check_reads_relative_imports(tmp_path, monkeypatch):
    """The check itself: `from .. import main` in a service is seen as app.main."""
    global APP
    real = APP
    root = tmp_path / "app"
    (root / "services").mkdir(parents=True)
    (root / "services" / "x.py").write_text(
        "from .. import main\nfrom ..api import rooms\nfrom . import y\nfrom ..pipeline.scan import load_scan\n",
        encoding="utf-8")
    APP = root
    try:
        assert _imports(root / "services" / "x.py") >= {
            "app.main", "app.api", "app.api.rooms", "app.services.y", "app.pipeline.scan"}
        assert _breaks("services", ("app.api", "app.main")) == [
            "services/x.py imports app.api", "services/x.py imports app.api.rooms",
            "services/x.py imports app.main"]
    finally:
        APP = real


def test_the_services_do_not_use_the_endpoints():
    assert _breaks("services", ("app.api", "app.main")) == []


def test_the_pipeline_knows_nothing_of_requests():
    assert _breaks("pipeline", ("app.api", "app.main", "app.services", "fastapi", "starlette")) == []


def test_the_endpoints_do_not_reach_back_into_the_app_module():
    """An endpoint module that imports `app.main` would be imported by it in turn."""
    assert _breaks("api", ("app.main",)) == []
