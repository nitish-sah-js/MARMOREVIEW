"""Partitions of a surface (pipeline/partition.py)."""
import numpy as np

from app.pipeline import partition

H, W = 200, 300


def _wall():
    a = np.zeros((H, W), np.float32)
    a[20:180, 30:270] = 1.0
    return a


def test_no_lines_is_the_whole_surface():
    a = _wall()
    parts = partition.part_alphas(a, [])
    assert list(parts) == [""] and parts[""] is a


def test_vertical_line_splits_left_and_right():
    a = _wall()
    parts = partition.part_alphas(a, [(150.3, 0, 150.3, 10)])  # a short line still cuts all the way
    assert sorted(parts) == ["+", "-"]
    total = parts["+"] + parts["-"]
    assert np.allclose(total, a, atol=1e-6)  # no seam, no overlap
    left, right = partition.key_at([(150.3, 0, 150.3, 10)], 100, 100), partition.key_at([(150.3, 0, 150.3, 10)], 200, 100)
    assert left != right
    assert parts[left][100, 100] == 1.0 and parts[left][100, 200] == 0.0
    assert parts[right][100, 200] == 1.0 and parts[right][20, 30] == 0.0
    edge = parts[left][100, 148:153]
    assert ((edge > 0) & (edge < 1)).any()  # anti-aliased along the line


def test_two_crossing_lines_make_four_parts_and_cover_the_surface():
    a = _wall()
    lines = [(150, 0, 150, 200), (0, 100, 300, 120)]
    parts = partition.part_alphas(a, lines)
    assert len(parts) == 4
    assert np.allclose(sum(parts.values()), a, atol=1e-5)
    for x, y in ((60, 40), (240, 40), (60, 170), (240, 170)):
        k = partition.key_at(lines, x, y)
        assert parts[k][y, x] == 1.0


def test_parts_the_surface_does_not_reach_are_left_out():
    a = _wall()
    lines = [(150, 0, 150, 200), (0, 195, 300, 195)]  # the second line misses the wall
    parts = partition.part_alphas(a, lines)
    assert len(parts) == 2


def test_soft_alpha_is_kept():
    a = _wall() * 0.6
    parts = partition.part_alphas(a, [(150, 0, 150, 200)])
    assert np.isclose(sum(p[100, 60] for p in parts.values()), 0.6)


def test_valid_key():
    assert partition.valid_key("+-+", 3)
    assert not partition.valid_key("+-", 3)
    assert not partition.valid_key("+x+", 3)
