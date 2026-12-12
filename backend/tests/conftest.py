"""Shared test settings.

The tests hash a lot of passwords (every account is signed in and out), and
they share one client address, so the rate limits are lifted here: they are
tested on their own.
"""
import os

import pytest

# A TestClient used as a context manager runs the startup hooks: the tests never
# preload the GPU models.
os.environ["MARBLE_PRELOAD"] = "off"


@pytest.fixture(autouse=True)
def _fast_accounts(monkeypatch):
    monkeypatch.setenv("MARBLE_PBKDF2_ROUNDS", "10000")
    # The lighting model is on by default in the code (Marigold); a test never loads
    # it - the ones about it set MARBLE_INTRINSIC themselves and stub the model.
    monkeypatch.setenv("MARBLE_INTRINSIC", "off")
    # The band is off by default; a test must not read the developer's own setting of it.
    monkeypatch.delenv("MARBLE_BAND", raising=False)
    monkeypatch.setenv("MARBLE_PRELOAD", "off")
    monkeypatch.setenv("MARBLE_LOGIN_LIMIT", "10000")
    monkeypatch.setenv("MARBLE_LOGIN_ACCOUNT_LIMIT", "10000")
    monkeypatch.setenv("MARBLE_SIGNUP_LIMIT", "10000")
