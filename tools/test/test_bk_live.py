"""The pure parts of bk_live.py. The commands themselves run against a real BK in CI
(bk_regress.py live)."""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bk_live

NAMES = [bk_live.split_name(n) for n in ("1 - Chvalici", "11 - Farby", "110 Farby male", "24 LED BAR", "42 LED BAR strobe")]


def test_split_name():
    assert bk_live.split_name("11 - Farby") == ("11", "Farby")
    assert bk_live.split_name("2.5 modrá") == ("2.5", "modrá")
    assert bk_live.split_name("VirtualButton p1") == (None, "VirtualButton p1")


@pytest.mark.parametrize("wanted, index", [
    ("11", 1), ("1", 0), ("farby", 1), ("FARBY MALE", 2), ("led bar", 3), ("strobe", 4), ("Chvalící", 0)])
def test_pick(wanted, index):
    assert bk_live.pick(NAMES, wanted, "cuelist") == index


@pytest.mark.parametrize("wanted, message", [("led", "not unique"), ("7", "no cuelist"), ("x", "no cuelist"), (" ", "empty")])
def test_pick_refuses(wanted, message):
    with pytest.raises(bk_live.LiveError, match=message):
        bk_live.pick(NAMES, wanted, "cuelist")


def test_parse_colour():
    assert bk_live.parse_colour("#ff0080") == {"red": 1.0, "green": 0.0, "blue": 0.502}
    assert bk_live.parse_colour("0.7,0.44,0,1") == {"red": 0.7, "green": 0.44, "blue": 0.0, "white": 1.0}


@pytest.mark.parametrize("text", ["modra", "1,0", "1,0,2", "0,0,0,0,0,0,0", "nan,0,0"])
def test_parse_colour_refuses(text):
    with pytest.raises(bk_live.LiveError):
        bk_live.parse_colour(text)


@pytest.mark.parametrize("text, value", [("on", True), ("False", False), ("3", 3), ("-0.5", -0.5), ("Toggle", "Toggle")])
def test_parse_value(text, value):
    got = bk_live.parse_value(text)
    assert got == value and type(got) is type(value)


def test_parse_channels():
    assert bk_live.parse_channels(["1", "13-15"]) == [1, 13, 14, 15]
    for bad in ("0", "513", "9-3", "x"):
        with pytest.raises(bk_live.LiveError):
            bk_live.parse_channels([bad])


def packet(universe, levels, start_code=0):
    head = bytearray(126)
    head[4:16] = b"ASC-E1.17\x00\x00\x00"
    head[113:115] = struct.pack(">H", universe)
    head[125] = start_code
    return bytes(head) + bytes(levels)


def test_parse_sacn():
    universe, levels = bk_live.parse_sacn(packet(3, [10, 20, 30]))
    assert (universe, len(levels), list(levels[:4])) == (3, 512, [10, 20, 30, 0])
    assert bk_live.parse_sacn(b"short") is None
    assert bk_live.parse_sacn(packet(3, [1], start_code=0xDD)) is None


def test_loaded_file():
    assert bk_live.loaded_file(["BlinderKitten 1.0.1b99 - loop.olga *", "BlinderKitten"]) == "loop.olga"
    assert bk_live.loaded_file(["BlinderKitten 1.0.1b99 - Vianocny - PP.olga"]) == "Vianocny - PP.olga"
    for bad in ([], ["BlinderKitten 1.0.1b99 - New unsaved session *"],
                ["BlinderKitten 1.0.1b99 - a.olga", "BlinderKitten 1.0.1b99 - b.olga"]):
        with pytest.raises(bk_live.LiveError):
            bk_live.loaded_file(bad)


def test_save_refuses_a_copy_of_the_show(monkeypatch, tmp_path):
    """A loopback copy has the same cuelists; saving it over the show would leave the room dark."""
    show = tmp_path / "show.olga"
    show.write_text("{}")
    monkeypatch.setattr(bk_live, "window_titles", lambda: ["BlinderKitten 1.0.1b99 - loop.olga *"])
    a = bk_live.parser().parse_args(["save", "x", "--show", str(show), "--backups", str(tmp_path)])
    with pytest.raises(bk_live.LiveError, match=r"loop\.olga open"):
        a.run(None, a)
    assert [f.name for f in tmp_path.iterdir()] == ["show.olga"]


def test_a_wrong_name_changes_nothing(monkeypatch):
    calls = []

    class Client:
        def call(self, tool, args):
            calls.append(tool)
            items = [{"address": "/effect", "handle": "m", "name": "Effects", "kind": "container"}]
            return {"items": items if "scope" not in args else []}
    a = bk_live.parser().parse_args(["size", "effect", "nothing", "0.5"])
    with pytest.raises(bk_live.LiveError):
        a.run(bk_live.Show(Client()), a)
    assert set(calls) == {"organic_browse"}


def test_go_with_a_fade_needs_a_cue():
    a = bk_live.parser().parse_args(["go", "farby", "--fade", "2"])
    with pytest.raises(bk_live.LiveError):
        a.run(bk_live.Show(None), a)
