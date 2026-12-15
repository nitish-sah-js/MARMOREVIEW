"""The line for the GPU: one room is scanned at a time, in the order the uploads came.

The card works on one job at a time. Ten scans started together overflow its memory
and all of them crawl; one after another, each takes as long as it takes alone. An
upload waits its `turn`, and can be told how many are `ahead` of it.

The line is this process's own (a list under a lock): one server, one card. More
workers need a line they share.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

_changed = threading.Condition()
# Who is in the line, first come first: (the ticket the upload gave, its own mark).
# The mark tells two entries with one ticket apart.
_line: list[tuple[str, object]] = []


@contextmanager
def turn(ticket: str = ""):
    """Wait for the turn at the GPU, hold it for the block, and leave the line after it
    (also when the scan failed). `ticket` is what the upload can be asked about."""
    entry = (ticket, object())
    with _changed:
        _line.append(entry)
        while _line[0] is not entry:
            _changed.wait()
    try:
        yield
    finally:
        with _changed:
            _line.remove(entry)
            _changed.notify_all()


def ahead(ticket: str) -> int | None:
    """How many are in the line before this ticket (0: it is being scanned now); None:
    it is not in the line (it has not arrived, or it is done)."""
    with _changed:
        return next((i for i, (t, _) in enumerate(_line) if t == ticket), None)
