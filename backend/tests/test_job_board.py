"""The jobs the GPU workers take (`services/job_board.py`) and how they travel
(`services/wire.py`)."""
from __future__ import annotations

import io
import threading
import zipfile

import numpy as np
import pytest

from app.services import job_board, wire
from app.services.job_board import Board, JobFailed, NoWorker, TookTooLong


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def board(clock):
    return Board(clock)


def _take(board, worker="pc1", lane="scan"):
    return board.take(lane, worker)


def test_two_workers_take_two_rooms_in_the_order_they_came(board):
    a, b, c = (board.submit("scan", {"n": n}, ticket=f"t{n}") for n in range(3))
    assert _take(board, "pc1") is a and _take(board, "pc2") is b
    assert [board.ahead(t) for t in ("t0", "t1", "t2", "never")] == [0, 0, 1, None]
    assert board.finish(a.id, {"ok": 1}, {"x": b"y"})
    assert board.wait(a, 1) == ({"ok": 1}, {"x": b"y"})
    assert board.ahead("t0") is None
    assert _take(board, "pc1") is c and board.ahead("t2") == 0
    assert _take(board, "pc2") is None


def test_a_click_does_not_wait_behind_a_scan(board):
    board.submit("scan", {})
    click = board.submit("clicks", {})
    assert board.take("clicks", "pc1") is click


def test_a_worker_that_vanished_gives_its_room_back_to_the_front(board, clock):
    first, second = board.submit("scan", {}), board.submit("scan", {})
    assert _take(board, "pc1") is first
    clock.now += job_board.LEASE_S - 1
    assert board.alive(first.id)  # still at it: the time starts again
    clock.now += job_board.LEASE_S - 1
    assert _take(board, "pc2") is second
    clock.now += 2
    third = board.submit("scan", {})
    assert _take(board, "pc2") is first
    # the first worker was only slow: whoever is done first is good, the other is told
    assert board.finish(first.id, {"by": "pc1"}, {})
    assert not board.finish(first.id, {"by": "pc2"}, {}) and not board.alive(first.id)
    assert board.wait(first, 1)[0] == {"by": "pc1"}
    assert _take(board, "pc3") is third


def test_a_room_that_brings_every_worker_down_is_given_up(board, clock):
    bad = board.submit("scan", {})
    for _ in range(job_board.ATTEMPTS):
        assert _take(board) is bad
        clock.now += job_board.LEASE_S + 1
    assert _take(board) is None
    with pytest.raises(JobFailed):
        board.wait(bad, 1)


def test_a_job_that_failed_says_why(board):
    job = board.submit("scan", {})
    _take(board)
    assert board.fail(job.id, "out of memory")
    with pytest.raises(JobFailed, match="out of memory"):
        board.wait(job, 1)


def test_nobody_waits_for_a_worker_that_is_not_there(board, clock):
    """A server that has just started gives the workers time to come back; after that
    an upload is told at once."""
    clock.now += job_board.ONLINE_S + 1
    job = board.submit("scan", {})
    with pytest.raises(NoWorker):
        board.wait(job, 60)
    assert _take(board) is None  # nobody waits for it any more: it is not scanned for nothing


def test_an_answer_that_takes_too_long_is_not_waited_for(board):
    _take(board)  # a worker is there
    job = board.submit("scan", {}, ticket="t")
    with pytest.raises(TookTooLong):
        board.wait(job, 0.05)
    assert board.ahead("t") is None and _take(board) is None


def test_the_one_who_waits_is_woken():
    board = Board()
    board.take("scan", "pc1")
    job = board.submit("scan", {})
    threading.Timer(0.05, lambda: (board.take("scan", "pc1"), board.finish(job.id, {"n": 1}, {}))).start()
    assert board.wait(job, 5) == ({"n": 1}, {})


# ------------------------------------------------------------------ who is there


@pytest.fixture()
def told(caplog):
    """What the board wrote since the last time it was asked."""
    caplog.set_level("INFO", logger="marble.workers")

    def lines():
        out = [r.getMessage() for r in caplog.records if r.name == "marble.workers"]
        caplog.clear()
        return out

    return lines


SCAN = {"do": "room", "room": "4f2a99", "steps": ["points", "scan", "light"]}


def test_a_worker_joins_once_and_says_goodbye(board, clock, told):
    for lane in ("scan", "clicks", "scan"):
        board.take(lane, "office-pc", "run1", "RTX 4060")
    board.take("scan", "office-pc", "run2", "RTX 3050")  # a second card in the same PC
    assert told() == ["+ office-pc (RTX 4060) joined (1 online)", "+ office-pc (RTX 3050) joined (2 online)"]
    clock.now += 7800
    board.take("scan", "office-pc", "run1", "RTX 4060")
    told()
    board.leave("run1")
    assert told() == ["- office-pc (RTX 4060) left after 2h 10m: no work (0 online: scans will be refused)"]
    # an ask it left open at the server does not bring it back
    assert board.take("scan", "office-pc", "run1") is None
    board.leave("run1")
    board.leave("never seen")
    assert told() == []


def test_the_log_says_which_card_did_what(board, clock, told):
    job = board.submit("scan", SCAN)
    clock.now += 0.3
    board.take("scan", "office-pc", "run1", "RTX 4060")
    clock.now += 18.1
    board.finish(job.id, {}, {}, "run1")
    assert told()[1:] == ["scan 4f2a: office-pc (RTX 4060) took it, waited 0.3s",
                          "scan 4f2a: done by office-pc (RTX 4060) in 18.1s"]
    click = board.submit("clicks", {"do": "segment", "key": "4f2a99"})
    board.take("clicks", "office-pc", "run1", "RTX 4060")
    board.finish(click.id, {}, {}, "run1")
    light = board.submit("scan", {**SCAN, "steps": ["points", "light"]})
    board.take("scan", "office-pc", "run1", "RTX 4060")
    board.fail(light.id, "out of\nmemory", "run1")
    assert told() == ["click 4f2a: done by office-pc (RTX 4060) in 0.0s",
                      "lighting 4f2a: office-pc (RTX 4060) took it, waited 0.0s",
                      "lighting 4f2a: failed on office-pc (RTX 4060) after 0.0s: out of?memory"]
    board.leave("run1")
    assert "1 scan, 1 click, 1 failed" in told()[0]


def test_a_silent_worker_is_noticed_when_nobody_asks_for_anything(board, clock, told):
    board.take("scan", "office-pc", "run1", "RTX 4060")
    clock.now += job_board.ONLINE_S - 1
    board.check()
    assert len(told()) == 1
    clock.now += 2
    board.check()
    board.check()
    assert told() == ["- office-pc (RTX 4060) went silent 21s ago, after 21s: no work (0 online: scans will be refused)"]
    board.take("scan", "office-pc", "run1", "RTX 4060")  # only its internet was away
    assert told() == ["+ office-pc (RTX 4060) joined (1 online)"]


def test_a_worker_at_a_long_job_is_not_silent(board, clock, told):
    job = board.submit("scan", SCAN)
    board.take("scan", "office-pc", "run1", "RTX 4060")
    told()
    for _ in range(10):
        clock.now += 5
        board.alive(job.id, "run1")
        board.check()
    assert told() == []


def test_a_worker_that_leaves_gives_its_room_back_at_once(board, told):
    job = board.submit("scan", SCAN)
    for n in range(job_board.ATTEMPTS + 1):  # leaving is not the photo's fault, however often
        assert board.take("scan", "pc", f"run{n}") is job
        board.leave(f"run{n}")
    assert "scan 4f2a: back in the line, pc (unknown GPU) left it" in told()
    assert board.take("scan", "pc2", "x") is job


def test_a_room_given_back_or_given_up_is_told(board, clock, told):
    board.submit("scan", SCAN)
    for _ in range(job_board.ATTEMPTS):
        board.take("scan", "pc", "run")
        clock.now += job_board.LEASE_S + 1
        board.check()
    lines = [line for line in told() if "line, " in line or "given up" in line]
    assert lines == ["scan 4f2a: back in the line, pc (unknown GPU) went silent on it (try 1 of 3)",
                     "scan 4f2a: back in the line, pc (unknown GPU) went silent on it (try 2 of 3)",
                     "scan 4f2a: given up, 3 workers went silent on it, the last was pc"]


# ------------------------------------------------------------------ the wire


def test_what_is_packed_comes_out_the_same():
    meta, files = wire.unpack(wire.pack({"a": [1, 2.5, None]}, {"scan/x.png": b"\x00\xff", "e": b""}))
    assert meta == {"a": [1, 2.5, None]} and files == {"scan/x.png": b"\x00\xff", "e": b""}


@pytest.mark.parametrize("shape", [(3, 5), (2, 3, 7, 11)])
def test_masks_travel_whole(shape):
    mask = np.random.default_rng(1).random(shape) > 0.5
    out = wire.unpack_bits(wire.pack_bits(mask), list(shape))
    assert out.dtype == bool and (out == mask).all()


def test_what_is_no_package_is_refused(monkeypatch):
    for data in (b"", b"not a zip"):
        with pytest.raises(ValueError):
            wire.unpack(data)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("no-meta", b"x")
    with pytest.raises(ValueError):
        wire.unpack(buf.getvalue())
    monkeypatch.setattr(wire, "MAX_BYTES", 1000)
    with pytest.raises(ValueError):  # small on the way, huge when opened
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("meta.json", "{}")
            z.writestr("bomb", b"\0" * 100_000)
        wire.unpack(buf.getvalue())
    with pytest.raises(ValueError):
        wire.unpack_bits(b"\0", [100, 100])
