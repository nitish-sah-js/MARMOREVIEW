"""The application package.

Importing it loads the local settings file (`.env.local` in the repository
root), so a developer's own secrets - the admin password, a different storage
folder - do not have to be typed into every shell. The file is read **before**
any module is imported, because some settings (`MARBLE_STORAGE`) are captured
at import.

The file holds `KEY=VALUE` lines, one per line, `#` for a comment:

    MARBLE_ADMIN_EMAIL=admin@example.com
    MARBLE_ADMIN_PASSWORD=...

What the shell already says wins: the file only fills in what is missing.

`MARBLE_ENV_FILE` points at another settings file (a deployment keeps its own
outside the repository; a test points at an empty one).
"""
import os
from pathlib import Path

ENV_FILE = Path(os.environ.get("MARBLE_ENV_FILE",
                               Path(__file__).resolve().parents[2] / ".env.local"))


def load_env_file(path: Path = ENV_FILE) -> list[str]:
    """Read `KEY=VALUE` lines into the environment; returns the keys it set."""
    if not path.is_file():
        return []
    set_keys = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if not key:
                continue
            if key in os.environ:
                continue  # the shell wins
            os.environ[key] = value
            set_keys.append(key)
    except OSError:
        pass
    return set_keys


load_env_file()
