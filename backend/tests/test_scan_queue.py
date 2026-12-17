"""The line for the GPU (`services/scan_queue.py`): one room is scanned at a time, in
the order the uploads came, and an upload can ask how many are before it."""
from __future__ import annotations

import threading
import time

import pytest


def _until(what, timeout: float = 5.0) -> None:
    """Wait for `what()` to be true (another thread gets there in its own time)."""
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.005)


class _Scan(threading.Thread):
    """An upload's scan: it takes its turn, then holds the GPU until it is let go."""

    def __init__(self, ticket: str, log: list[str]):
        super().__init__(daemon=True)
        self.ticket, self.log, self.go = ticket, log, threading.Event()

    def run(self) -> None:
        from app.services import scan_queue

        with scan_queue.turn(self.ticket):
            self.log.append(f"{self.ticket} starts")
            self.go.wait(5)
            self.log.append(f"{self.ticket} ends")


def _in_line(scan: _Scan) -> None:
    from app.services import scan_queue

    scan.start()
    _until(lambda: scan_queue.ahead(scan.ticket) is not None)


def test_one_scan_at_a_time_in_the_order_they_came():
    log: list[str] = []
    first, second, third = (_Scan(t, log) for t in ("first-00", "second-0", "third-00"))
    for scan in (first, second, third):
        _in_line(scan)
    for scan in (third, second, first):  # let go in the other order: the line decides, not the hurry
        scan.go.set()
    for scan in (first, second, third):
        scan.join(5)
    assert log == ["first-00 starts", "first-00 ends", "second-0 starts", "second-0 ends",
                   "third-00 starts", "third-00 ends"]


def test_an_upload_knows_how_many_are_before_it():
    from app.services import scan_queue

    log: list[str] = []
    first, second, third = (_Scan(t, log) for t in ("first-00", "second-0", "third-00"))
    for scan in (first, second, third):
        _in_line(scan)
    assert [scan_queue.ahead(s.ticket) for s in (first, second, third)] == [0, 1, 2]  # 0: being scanned

    first.go.set()
    first.join(5)
    _until(lambda: scan_queue.ahead("second-0") == 0)
    assert scan_queue.ahead("third-00") == 1
    assert scan_queue.ahead("first-00") is None  # done: not in the line
    assert scan_queue.ahead("never-came") is None
    for scan in (second, third):
        scan.go.set()
        scan.join(5)


def test_a_scan_that_fails_lets_the_next_one_in():
    from app.services import scan_queue

    log: list[str] = []
    waiting = _Scan("waiting-0", log)
    with pytest.raises(RuntimeError):
        with scan_queue.turn("failing-0"):
            _in_line(waiting)
            raise RuntimeError("the model fell over")
    waiting.go.set()
    waiting.join(5)
    assert log == ["waiting-0 starts", "waiting-0 ends"]
    assert scan_queue.ahead("failing-0") is None


def test_the_same_ticket_twice_is_still_two_turns():
    """A browser that sends its ticket again must not let two scans run at once."""
    log: list[str] = []
    one, two = _Scan("same-tick", log), _Scan("same-tick", log)
    _in_line(one)
    two.start()
    time.sleep(0.05)
    assert log == ["same-tick starts"]
    one.go.set()
    one.join(5)
    two.go.set()
    two.join(5)
    assert log == ["same-tick starts", "same-tick ends", "same-tick starts", "same-tick ends"]
