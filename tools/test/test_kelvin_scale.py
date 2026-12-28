"""KelvinScale.h of bk-patch 0008 (#46), compiled out of the patch: what a value 0..1 is in kelvin and back."""
import os
import subprocess

import pytest

PATCH = os.path.join(os.path.dirname(__file__), "..", "..", "bk-patch", "0008-kelvin-display.patch")
HEADER = "+++ b/Source/Definitions/ChannelFamily/ChannelType/KelvinScale.h\n"
DRIVER = """
#include "KelvinScale.h"
#include <cstdio>
#include <cstdlib>
int main() { KelvinScale s; double max; char text[99]; std::scanf("%lf %lf", &s.from, &s.to); std::printf("%d\\n", s.isValid());
  while (std::scanf("%lf;%98[^;];", &max, text) == 2) {
    double v = -1; s.typed(text, max, v); std::printf("%d %.6f\\n", s.kelvin(std::atof(text)), v); } }
"""
SPOT = (2680, 7800)  # RevueLED 120 COB True White: DMX 6..255 = 2800..7800 K


@pytest.fixture(scope="module")
def scale(tmp_path_factory):
    d = tmp_path_factory.mktemp("kelvin")
    with open(PATCH, encoding="utf-8", newline="") as f:
        part = f.read().split(HEADER, 1)[1].split("\ndiff --git")[0]
    (d / "KelvinScale.h").write_text("".join(line[1:] + "\n" for line in part.split("\n") if line.startswith("+")))
    (d / "main.cpp").write_text(DRIVER)
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-o", d / "kelvin", d / "main.cpp"], check=True)

    def run(ends, *rows):
        text = f"{ends[0]} {ends[1]} " + "".join(f"{limit};{typed};" for typed, limit in rows)
        lines = subprocess.run([d / "kelvin"], input=text, capture_output=True, text=True, check=True).stdout.splitlines()
        return lines[0] == "1", [(int(k), float(v)) for k, v in map(str.split, lines[1:])]
    return run


def test_the_spots_match_their_manual(scale):
    valid, rows = scale(SPOT, (6 / 255, 1), (130 / 255, 1), (1, 1))
    assert valid
    assert [k for k, _ in rows] == [2800, 5290, 7800]


def test_kelvin_can_be_typed_in_every_unit_of_the_encoder(scale):
    _, rows = scale(SPOT, (5290, 1), (5290, 100), (5290, 255), (9000, 1), (1000, 1))
    assert [v for _, v in rows] == pytest.approx([0.509766, 50.9766, 129.990, 1, 0], abs=1e-3)


def test_a_small_number_is_the_plain_value(scale):
    _, rows = scale(SPOT, (0.5, 1), (50, 100), (255, 255))
    assert [v for _, v in rows] == [0.5, 50, 255]


def test_the_ways_to_write_a_number(scale):
    _, rows = scale(SPOT, ("5 290 K", 1), ("5290k", 100), ("5\u00a0290", 1), ("0,5", 1), ("50 %", 100))
    assert [v for _, v in rows] == pytest.approx([0.509766, 50.9766, 0.509766, 0.5, 50], abs=1e-3)


@pytest.mark.parametrize("slip", ["5.290", "5,290", "500", "1/2", "-1", "K", "abc", "5290 K 1", "1.2.3"])
def test_a_slip_changes_nothing(scale, slip):
    assert scale(SPOT, (slip, 1))[1][0][1] == -1


@pytest.mark.parametrize("limit", [1, 100, 255])
def test_a_dot_for_the_thousands_changes_nothing_in_any_unit(scale, limit):
    assert [v for _, v in scale(SPOT, ("5.290", limit), ("5,290", limit))[1]] == [-1, -1]


@pytest.mark.parametrize("ends", [(0, 0), (0, 1), (-270, 270), (5000, 5000), (0, 7800)])
def test_other_ranges_are_no_kelvin(scale, ends):
    assert scale(ends)[0] is False


def test_a_lamp_that_runs_from_cold_to_warm(scale):
    valid, rows = scale((6500, 2700), (0, 1), (1, 1), (2700, 1))
    assert valid and [k for k, _ in rows][:2] == [6500, 2700] and rows[2][1] == 1
