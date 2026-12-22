"""BeatGrid.h of bk-patch 0005 (#36), compiled out of the patch: what the operator's taps do to the tempo."""
import os
import subprocess

import pytest

PATCH = os.path.join(os.path.dirname(__file__), "..", "..", "bk-patch", "0005-effect-beat-phase.patch")
DRIVER = """
#include "BeatGrid.h"
#include <cstdio>
int main() { BeatGrid g; double t; while (std::scanf("%lf", &t) == 1) {
  bool ok = g.tap(t, 8); std::printf("%d %.6f %.6f\\n", ok, g.length(), g.position(t, 4)); } }
"""


@pytest.fixture(scope="module")
def grid(tmp_path_factory):
    d = tmp_path_factory.mktemp("grid")
    with open(PATCH, encoding="utf-8", newline="") as f:
        part = f.read().split("+++ b/Source/Definitions/Effect/BeatGrid.h\n", 1)[1].split("\ndiff --git")[0]
    (d / "BeatGrid.h").write_text("".join(line[1:] + "\n" for line in part.split("\n") if line.startswith("+")))
    (d / "main.cpp").write_text(DRIVER)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-o", d / "grid", d / "main.cpp"], check=True)

    def run(taps):
        out = subprocess.run([d / "grid"], input=" ".join(map(str, taps)), capture_output=True, text=True, check=True)
        return [(ok == "1", float(ms), float(pos) * 4) for ok, ms, pos in map(str.split, out.stdout.splitlines())]
    return run


def beat_off(position, beat):
    return abs((position - beat + 2) % 4 - 2)


def test_steady_taps(grid):
    r = grid([1000 + 500 * i for i in range(9)])
    assert [ok for ok, _, _ in r] == [False] + [True] * 8
    assert r[-1][1] == pytest.approx(500)
    assert all(beat_off(pos, i) < 0.01 for i, (ok, _, pos) in enumerate(r) if ok)


def test_an_uneven_hand_is_averaged(grid):
    r = grid([1000 + 500 * i + (20 if i % 2 else -20) for i in range(9)])
    assert r[-1][1] == pytest.approx(500, abs=5)


def test_one_press_taps_many_effects(grid):
    r = grid([t + d for t in (1000, 1500, 2000) for d in (0, 3, 9)])
    assert [ok for ok, _, _ in r] == [False] * 3 + [True] * 6
    assert r[-1][1] == pytest.approx(500)


def test_a_missed_tap_keeps_tempo_and_beat(grid):
    beats = [0, 1, 2, 3, 5, 6]
    r = grid([1000 + 500 * b for b in beats])
    for b, (ok, ms, pos) in list(zip(beats, r))[1:]:
        assert ok and ms == pytest.approx(500) and beat_off(pos, b) < 0.01


def test_a_double_hit_is_ignored(grid):
    r = grid([1000, 1500, 2000, 2150, 2500, 3000])
    assert all(ms == pytest.approx(500) for _, ms, _ in r[1:])
    assert beat_off(r[-1][2], 4) < 0.01


@pytest.mark.parametrize("new", [250, 350, 750, 1000])
def test_a_new_tempo_needs_two_intervals(grid, new):
    old = [1000 + 500 * i for i in range(5)]
    r = grid(old + [old[-1] + new * i for i in (1, 2, 3)])
    assert r[5][1] == pytest.approx(500)
    assert r[6][1] == pytest.approx(new) and r[7][1] == pytest.approx(new)
    assert beat_off(r[7][2], 4 + 3) < 0.01


def test_a_pause_starts_at_beat_one(grid):
    r = grid([1000, 1500, 2000, 6000, 6400, 6800])
    assert [ok for ok, _, _ in r] == [False, True, True, False, True, True]
    assert r[-1][1] == pytest.approx(400) and beat_off(r[-1][2], 2) < 0.01
