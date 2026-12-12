"""The local settings file (`.env.local`).

The app reads it when it starts, so a developer's own secrets do not have to be
typed into every shell. What the shell already says wins.
"""
from __future__ import annotations

import os

from app import ENV_FILE, load_env_file


def test_the_file_fills_in_what_the_shell_does_not_say(tmp_path, monkeypatch):
    path = tmp_path / ".env.local"
    path.write_text(
        "# a comment\n"
        "\n"
        "MARBLE_TEST_ONE=one\n"
        'MARBLE_TEST_TWO="two"\n'
        "MARBLE_TEST_THREE='three'\n"
        "not a setting\n",
        encoding="utf-8")
    monkeypatch.delenv("MARBLE_TEST_ONE", raising=False)
    monkeypatch.delenv("MARBLE_TEST_TWO", raising=False)
    monkeypatch.delenv("MARBLE_TEST_THREE", raising=False)

    assert load_env_file(path) == ["MARBLE_TEST_ONE", "MARBLE_TEST_TWO", "MARBLE_TEST_THREE"]
    assert os.environ["MARBLE_TEST_ONE"] == "one"
    assert os.environ["MARBLE_TEST_TWO"] == "two"
    assert os.environ["MARBLE_TEST_THREE"] == "three"
    for name in ("MARBLE_TEST_ONE", "MARBLE_TEST_TWO", "MARBLE_TEST_THREE"):
        monkeypatch.delenv(name, raising=False)


def test_the_shell_wins_over_the_file(tmp_path, monkeypatch):
    path = tmp_path / ".env.local"
    path.write_text("MARBLE_TEST_ONE=from the file\n", encoding="utf-8")
    monkeypatch.setenv("MARBLE_TEST_ONE", "from the shell")

    assert load_env_file(path) == []
    assert os.environ["MARBLE_TEST_ONE"] == "from the shell"


def test_a_missing_file_is_not_an_error(tmp_path):
    assert load_env_file(tmp_path / "nope.env") == []


def test_the_settings_file_is_where_the_app_looks():
    """It is the repository root's `.env.local`, and it is not committed."""
    assert ENV_FILE.name == ".env.local"
    assert ENV_FILE.parent.name not in ("app", "backend")  # the repository root


def test_the_settings_file_can_switch_the_lighting_model_off(tmp_path, monkeypatch):
    """The lighting model is on in the code; the settings file can turn it off."""
    from app.pipeline import intrinsic

    path = tmp_path / ".env.local"
    path.write_text("MARBLE_INTRINSIC=off\n", encoding="utf-8")
    monkeypatch.delenv("MARBLE_INTRINSIC", raising=False)

    assert intrinsic.enabled() is True, "the code's default must be on"
    load_env_file(path)
    try:
        assert intrinsic.enabled() is False
    finally:
        monkeypatch.delenv("MARBLE_INTRINSIC", raising=False)
