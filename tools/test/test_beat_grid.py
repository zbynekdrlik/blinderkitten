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


CHASER = """
#include "BeatGrid.h"
#include <cstdio>
#include <cstdlib>
// a chaser served by a brain loop of 20 to 25 ms: argv = ms per beat, steps per tap, longest loop
int main(int, char** v) { BeatGrid g; double beat = std::atof(v[1]), per = std::atof(v[2]), slow = std::atof(v[3]);
  for (int i = 0; i < 9; i++) g.tap(1000 + i * beat, 8);
  double first = 1000 + 8 * beat, t = first + 7, aimed = 0, end = 0, worst = 0; long steps = 0; std::srand(1);
  while (t < first + 600000) {
    if (t >= end) { if (steps > 2 && t - end > worst) worst = t - end;
      end = g.stepEnd(t, beat / per, 1 / per, aimed); if (end < 0) return 1; steps++; }
    t += 20 + (slow - 20) * std::rand() / RAND_MAX; }
  std::printf("%.4f %.1f\\n", steps * beat / per / 600000, worst); }
"""


@pytest.mark.parametrize("bpm", [60, 120, 140, 180])
@pytest.mark.parametrize("per_tap", [1, 2, 6, 6.7, 8, 11.2, 11.5])
def test_a_chaser_keeps_the_tapped_rate(tmp_path, bpm, per_tap):
    """Every setting of the church show: no step is lost, none comes later than two brain loops."""
    with open(PATCH, encoding="utf-8", newline="") as f:
        part = f.read().split("+++ b/Source/Definitions/Effect/BeatGrid.h\n", 1)[1].split("\ndiff --git")[0]
    (tmp_path / "BeatGrid.h").write_text("".join(x[1:] + "\n" for x in part.split("\n") if x.startswith("+")))
    (tmp_path / "main.cpp").write_text(CHASER)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-o", tmp_path / "c", tmp_path / "main.cpp"], check=True)
    out = subprocess.run([tmp_path / "c", str(60000 / bpm), str(per_tap), "25"], capture_output=True, text=True, check=True)
    rate, late = map(float, out.stdout.split())
    assert rate == pytest.approx(1, abs=0.002) and late <= 50


RESTART = """
#include "BeatGrid.h"
#include <cstdio>
#include <cstdlib>
// argv = ms per beat, how long after the line of its last run the chaser starts again (steps)
int main(int, char** v) { BeatGrid g; double beat = std::atof(v[1]), pause = std::atof(v[2]);
  for (int i = 0; i < 9; i++) g.tap(1000 + i * beat, 8);
  double aimed = 0; double line = g.stepEnd(1000 + 8 * beat + 7, beat, 1, aimed), t = line + pause * beat;
  for (int i = 0; i < 5; i++) { double end = g.stepEnd(t, beat, 1, aimed); if (end < t) end = t;
    std::printf("%.1f ", end - t); t = end + 21; } }
"""


@pytest.mark.parametrize("beat", [333, 500, 1000])
@pytest.mark.parametrize("pause", [0.3, 0.9, 1.5, 2.5, 3.1])
def test_a_chaser_started_again_does_not_rush(tmp_path, beat, pause):
    """Stopped and started again within three steps it made one step per brain loop to catch up."""
    with open(PATCH, encoding="utf-8", newline="") as f:
        part = f.read().split("+++ b/Source/Definitions/Effect/BeatGrid.h\n", 1)[1].split("\ndiff --git")[0]
    (tmp_path / "BeatGrid.h").write_text("".join(x[1:] + "\n" for x in part.split("\n") if x.startswith("+")))
    (tmp_path / "main.cpp").write_text(RESTART)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-o", tmp_path / "c", tmp_path / "main.cpp"], check=True)
    out = subprocess.run([tmp_path / "c", str(beat), str(pause)], capture_output=True, text=True, check=True)
    steps = list(map(float, out.stdout.split()))
    assert min(steps) >= min(0.45 * beat, 440) and max(steps) <= 1.5 * beat
