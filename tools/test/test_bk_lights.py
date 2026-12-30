"""Unit tests for bk_lights.py (#45) on the synthetic show of test_bk_viz.py's helpers."""

import json
import re
import socket
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import bk_lights as b
import bk_live
from test_bk_viz import RGBWAUV, artnet, ch, fixture, ftype

SAMPLES = HERE / "bk_lights_samples.json"
SPOT = [ch(1, "dimmer", "intensity"), ch(2, "dimmer", "strobe"), ch(3, "color", "cTC")]
PANEL = [ch(1, "dimmer", "intensity"), ch(2, "dimmer", "strobe")]
PAR = [ch(1, "dimmer", "intensity")] + [ch(2 + i, "color", c) for i, c in enumerate(RGBWAUV[:4])] \
    + [ch(6, "control", "strobe")]
BAR = [ch(1, "control", "masterDimmer"), ch(2, "control", "strobe")] \
    + [ch(3 + i, "color", c) for i, c in enumerate(RGBWAUV)] + [ch(9, "control", "autoMode")] \
    + [ch(10 + p * 6 + i, "color", c) for p in range(3) for i, c in enumerate(RGBWAUV)]
BEAM = [ch(1, "position", "pan"), ch(2, "position", "tilt"), ch(3, "dimmer", "strobe"), ch(4, "dimmer", "intensity")]
MAIN, BARS = "/hlavneSVETLA", "/ledBAR"


def group(number, name, first, last):
    return {"niceName": f"{number} - {name}", "containers": {"selections": {"items": [{"parameters": [
        {"value": first, "controlAddress": "/id"}, {"value": True, "controlAddress": "/thru"},
        {"value": last, "controlAddress": "/lastID"}]}]}}}


def show():
    return {
        "interfaces": {"items": [artnet("HLAVNE SVETLA"), artnet("LED BAR")]},
        "fixtureType": {"items": [ftype("Spot", SPOT), ftype("Panel", PANEL), ftype("Par", PAR), ftype("Bar", BAR),
                                  ftype("Beam", BEAM), ftype("Hazer", [ch(1, "dimmer", "haze")])]},
        "fixture": {"items": [
            *[fixture(i, f"Spot {i}", "/spot", MAIN, 10 * i) for i in (1, 2, 3, 4)],
            fixture(54, "PLL-panel 1", "/panel", MAIN, 50), fixture(55, "PLL-panel 2", "/panel", MAIN, 60),
            fixture(64, "PAR 5", "/par", MAIN, 100), fixture(66, "PAR 7", "/par", MAIN, 110),
            fixture(70, "PAR 11", "/par", MAIN, 120), fixture(80, "LED BAR 1", "/bar", BARS, 1),
            fixture(21, "Beam 1", "/beam", MAIN, 200), fixture(10, "HAZER", "/hazer", MAIN, 1)]},
        "group": {"items": [group(17, "PARKY hore", 64, 65), group(10, "PARKY hlinik", 66, 69),
                            group(18, "PARKY dole", 70, 71), group(13, "LED BAR", 80, 84),
                            group(6, "Beam SNV", 21, 24), group(4, "Hazer", 10, 10)]},
    }


def frame(**levels):
    data = bytearray(512)
    for address, v in levels.items():
        data[int(address[1:]) - 1] = v
    return bytes(data)


TOTALS = {f"a{3 + i}": 255 for i in range(6)}  # the bar's total dimmer of each colour, as every scene sets them


def lights(name="show.olga"):
    return b.Lights(b.load_zones(show()), name)


def play(state, start, seconds, main, bars=None, fps=40):
    """Frames as BK sends them; main and bars are frames or functions of the time since start."""
    for n in range(round(seconds * fps)):
        t = n / fps
        state.feed(start + t, 1, main(t) if callable(main) else main)
        state.feed(start + t, 2, (bars(t) if callable(bars) else bars) or frame())
    return start + (round(seconds * fps) - 1) / fps


def zone(state, now, key):
    return state.snapshot(now)["zones"][key]


PASTOR = {"a20": 255, "a22": 130, "a60": 255}


def test_zones_follow_the_groups_and_leave_out_unpatched_lights():
    zones = b.load_zones(show())
    names = {k: [fx["name"] for fx in z["lights"]] for k, z in zones.items()}
    assert names["pastor"] == ["Spot 2", "PLL-panel 2"]
    assert names["worship"] == ["Spot 1", "Spot 3", "Spot 4", "PLL-panel 1"]
    assert names["background_pars"] == ["PAR 7", "PAR 11"]
    assert set(zones) == set(b.ZONES)


def poprad_show():
    d = show()
    d["group"]["items"] = [group(19, "Pastor", 54, 54), group(18, "Kapela", 55, 55), group(1, "Spot", 1, 9),
                           group(2, "LED BAR", 80, 86), group(3, "PAR SPOT A", 64, 66), group(5, "wash+flood", 70, 71),
                           group(6, "Beam SNV", 21, 24), group(7, "Inno Beam LED 14ch (ADJ)", 31, 34),
                           group(4, "Hazer", 10, 10)]
    return d


def test_poprad_has_its_own_zones(tmp_path):
    path = tmp_path / "Poprad.olga"
    path.write_text(json.dumps(poprad_show()), encoding="utf-8")
    zones, default = b.VENUES["poprad"]
    assert default.endswith("Poprad.olga")
    s = b.Lights(None, "x")
    b.ShowFile(str(path), titles=lambda: [], zones=zones).poll(s)
    now = play(s, 1000, 1, frame(a50=255, a10=128))
    got = s.snapshot(now)
    assert got["problem"] is None and set(got["zones"]) == set(b.ZONES_POPRAD)
    assert list(got["zones"]["pastor"]["lights"]) == ["PLL-panel 1"]
    assert (got["zones"]["pastor"]["strength"], got["zones"]["worship"]["strength"]) == (1.0, 0.0)
    assert got["zones"]["spots"]["strength"] == pytest.approx(0.125, abs=0.001)  # one of four at half


def wired(main, bars):
    """The show with its copies: main and bars name the interface each output is passed on to."""
    d = show()
    d["interfaces"]["items"] = [artnet("HLAVNE SVETLA", main), artnet("LED BAR", bars),
                                *[artnet(f"viz{u}") for u in (1, 2)]]
    for u in (1, 2):
        d["interfaces"]["items"][1 + u]["containers"]["sACN"] = {
            "parameters": [{"value": u, "controlAddress": "/universe"}]}
    return d


def test_an_output_is_read_where_the_show_sends_its_copy():
    """Poprad since 30.12.2026 (#59): the main output goes into the other one, and only that one has a copy."""
    zones = b.load_zones(wired("/interfaces/ledBAR", "/interfaces/viz2"))
    assert {fx["universe"] for z in zones.values() for fx in z["lights"]} == {2}
    zones = b.load_zones(wired("/interfaces/viz2", "/interfaces/viz1"))
    assert {fx["universe"] for fx in zones["pastor"]["lights"]} == {2}
    assert {fx["universe"] for fx in zones["background_bars"]["lights"]} == {1}


@pytest.mark.parametrize("main", [None, "/interfaces/hlavneSVETLA"])
def test_an_output_without_a_copy_is_a_problem_not_old_values(main):
    with pytest.raises(ValueError, match="zone pastor.*no copy"):
        b.load_zones(wired(main, "/interfaces/viz2"))


def test_a_copy_that_is_switched_off_counts_as_none():
    d = wired("/interfaces/viz1", "/interfaces/viz2")
    d["interfaces"]["items"][0]["containers"]["pass_through"]["parameters"][0]["enabled"] = False
    with pytest.raises(ValueError, match="no copy"):
        b.load_zones(d)


def switch_off(d, name):
    item = next(i for i in d["interfaces"]["items"] if i["niceName"] == name)
    item["parameters"].append({"value": False, "controlAddress": "/enabled"})
    return d


@pytest.mark.parametrize("off", ["HLAVNE SVETLA", "LED BAR", "viz2"])
def test_an_interface_that_is_switched_off_passes_nothing_on(off):
    with pytest.raises(ValueError, match="no copy"):
        b.load_zones(switch_off(wired("/interfaces/ledBAR", "/interfaces/viz2"), off))


def test_a_copy_to_a_switched_off_interface_leaves_the_other_one():
    d = switch_off(wired("/interfaces/viz1", "/interfaces/viz2"), "viz1")
    d["interfaces"]["items"][0]["containers"]["pass_through"]["parameters"].append(
        {"value": "/interfaces/viz2", "controlAddress": "/outputUniverse1", "enabled": True})
    assert {fx["universe"] for fx in b.load_zones(d)["pastor"]["lights"]} == {2}


def test_an_output_of_no_zone_needs_no_copy():
    d = wired("/interfaces/viz1", "/interfaces/viz2")
    d["interfaces"]["items"].append(artnet("GOVEE"))
    d["fixture"]["items"].append(fixture(201, "Lamp", "/par", "/govee", 1))
    assert set(b.load_zones(d)) == set(b.ZONES)


def test_a_saved_show_that_lost_its_copy_has_no_values(tmp_path):
    """Not the old ones as live: that is what the grader in Poprad read on 30.12.2026."""
    import os
    path = tmp_path / "a.olga"
    path.write_text(json.dumps(wired("/interfaces/viz1", "/interfaces/viz2")), encoding="utf-8")
    s, f = b.Lights(None, "x"), b.ShowFile(str(path), titles=lambda: [])
    f.poll(s)
    assert s.problem is None and s.zones
    path.write_text(json.dumps(wired(None, "/interfaces/viz2")), encoding="utf-8")
    os.utime(path, (5, 5))
    f.poll(s)
    f.poll(s)
    assert "no copy" in s.problem and not s.zones


def test_a_show_of_the_other_city_is_a_problem_not_a_wrong_zone():
    with pytest.raises(ValueError):
        b.load_zones(poprad_show())
    with pytest.raises(ValueError):
        b.load_zones(show(), b.ZONES_POPRAD)


@pytest.mark.parametrize("change", [lambda d: d["group"]["items"].pop(0), lambda d: d["fixture"]["items"].pop(1)])
def test_a_show_without_a_group_or_a_light_is_refused(change):
    d = show()
    change(d)
    with pytest.raises(ValueError):
        b.load_zones(d)


def test_the_pastor_light_has_its_strength_and_kelvin():
    s = lights()
    now = play(s, 1000, 1, frame(**PASTOR))
    z = zone(s, now, "pastor")
    assert (z["live"], z["strength"], z["colour"], z["flashing"]) == (True, 1.0, None, False)
    assert z["kelvin"] == 5290
    assert zone(s, now, "worship")["strength"] == 0 and zone(s, now, "worship")["kelvin"] is None


def test_a_fader_at_ten_percent_says_a_tenth():
    s = lights()
    now = play(s, 1000, 1, frame(a20=26, a60=26))
    assert zone(s, now, "pastor")["strength"] == pytest.approx(0.1, abs=0.003)


def test_below_six_the_spot_picks_its_own_colour():
    s = lights()
    assert zone(s, play(s, 0, 1, frame(a20=255, a22=5)), "pastor")["kelvin"] is None


def test_a_warm_mix_with_the_white_led_stays_warm():
    s = lights()
    z = zone(s, play(s, 0, 1, frame(a100=255, a101=179, a102=112, a104=255)), "backlight")
    assert z["colour"][0] == 1.0 and z["colour"][1] == pytest.approx(0.85, abs=0.01)
    assert z["colour"][2] == pytest.approx(0.59, abs=0.01)
    assert z["mix"] == {"red": 0.702, "green": 0.439, "blue": 0, "white": 1.0}


def test_the_bars_mean_their_pixels_through_the_master():
    s = lights()
    # the first of three pixels blue, master at half
    z = zone(s, play(s, 0, 1, frame(), frame(a1=128, **TOTALS, a12=255)), "background_bars")
    assert z["strength"] == pytest.approx(0.167, abs=0.002) and z["colour"] == [0, 0, 1]


def test_the_totals_of_a_bar_dim_its_pixels_and_are_no_light_themselves():
    s = lights()
    now = play(s, 0, 1, frame(), frame(a1=255, **TOTALS))
    z = zone(s, now, "background_bars")
    assert z["strength"] == 0 and z["colour"] is None
    pixels = {f"a{10 + 6 * p + i}": 255 for p in range(3) for i in (0, 1)}  # red and green
    z = zone(s, play(s, now, 1, frame(), frame(a1=255, a3=128, **pixels)), "background_bars")
    assert z["strength"] == pytest.approx(0.502, abs=0.001) and z["colour"] == [1, 0, 0]


def test_the_open_shutter_of_a_beam_is_no_strobe_and_a_strobe_is():
    s = lights()
    now = play(s, 0, 1, frame(a202=255, a203=255))
    assert zone(s, now, "beams")["flashing"] is False
    now = play(s, now, 1, frame(a202=120, a203=255))
    assert zone(s, now, "beams")["flashing"] is True


def test_a_software_strobe_is_seen_and_forgotten():
    s = lights()
    now = play(s, 0, 3, lambda t: frame(a110=255 if t % 0.2 < 0.08 else 0, a111=255))
    z = zone(s, now, "background_pars")
    assert z["flashing"] is True and z["strength_avg"] == pytest.approx(0.2, abs=0.03)
    now = play(s, now, 3, frame(a110=255, a111=255))
    assert zone(s, now, "background_pars")["flashing"] is False


def test_a_chase_over_the_pixels_flashes_though_the_sum_stands():
    s = lights()
    now = play(s, 0, 3, frame(), lambda t: frame(a1=255, **TOTALS, **{f"a{10 + 6 * (int(t * 6) % 3)}": 255}))
    z = zone(s, now, "background_bars")
    assert z["strength"] == pytest.approx(1 / 3, abs=0.001) and z["flashing"] is True


def test_a_slow_fade_is_no_flash_and_since_waits_for_its_end():
    s = lights()
    now = play(s, 0, 5, lambda t: frame(a20=min(255, round(t / 3 * 255)), a60=min(255, round(t / 3 * 255))))
    z = zone(s, now, "pastor")
    assert z["flashing"] is False and z["strength"] == 1.0
    assert z["steady_s"] == pytest.approx(2.0, abs=0.15)
    assert z["since"].startswith("1970-01-01T00:00:0") and z["since"].endswith("+00:00")


def test_no_frames_mean_no_values_and_a_gap_starts_the_time_again():
    s = lights()
    assert s.snapshot(0)["live"] is False and s.snapshot(0)["zones"]["pastor"]["strength"] is None
    now = play(s, 100, 5, frame(**PASTOR))
    assert s.snapshot(now + 1)["live"] is True
    late = s.snapshot(now + 3)
    assert late["live"] is False and late["problem"] == "no DMX from BlinderKitten"
    assert late["zones"]["pastor"] == {"name": "Pastor", "live": False, **b.NO_NUMBERS}
    now = play(s, 200, 1, frame(**PASTOR))
    assert zone(s, now, "pastor")["steady_s"] < 1.1


def titles(name):
    return lambda: {f"BlinderKitten 1.0.1b99 - {name}"}


def test_the_show_that_bk_has_open_decides(tmp_path):
    (tmp_path / "a.olga").write_text(json.dumps(show()), encoding="utf-8")
    moved = show()
    next(f for f in moved["fixture"]["items"] if f["parameters"][0]["value"] == 2)["containers"]["patch"]["items"][0][
        "parameters"][2]["value"] = 300
    (tmp_path / "b.olga").write_text(json.dumps(moved), encoding="utf-8")
    s, f = lights(), b.ShowFile(str(tmp_path / "a.olga"), titles=set)
    f.poll(s)
    assert s.show_name == "a.olga"
    f.titles = titles("b.olga *")
    f.poll(s)
    assert s.show_name == "b.olga"
    assert zone(s, play(s, 0, 1, frame(a300=255, a60=255)), "pastor")["strength"] == 1.0
    f.titles = titles("gone.olga")
    f.poll(s)
    assert s.snapshot(1)["live"] is False and "gone.olga" in s.snapshot(1)["problem"]


def test_a_half_written_show_is_read_again(tmp_path):
    path = tmp_path / "a.olga"
    path.write_text("{", encoding="utf-8")
    s, f = lights(), b.ShowFile(str(path), titles=set)
    f.poll(s)
    assert "a.olga" in s.problem
    whole = json.dumps(show())
    stat = path.stat()
    path.write_text(whole, encoding="utf-8")
    import os
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    f.poll(s)
    assert s.problem is None


def write(path, data):
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_a_save_leaves_the_lights_undisturbed_and_a_broken_one_keeps_the_last(tmp_path):
    import os
    path = tmp_path / "a.olga"
    write(path, show())
    s, f = lights(), b.ShowFile(str(path), titles=set)
    f.poll(s)
    now = play(s, 0, 5, frame(**PASTOR))
    for n, data in enumerate((show(), "{", show()), 1):
        write(path, data)
        os.utime(path, (n, n))
        f.poll(s)
        assert f.loaded[1] != n * 10**9  # not read while BK may still be writing it
        f.poll(s)
        assert (s.problem is None) == (data != "{")
        assert zone(s, now, "pastor")["steady_s"] > 4.9
    assert f.loaded[1] == 3 * 10**9


def test_back_from_a_show_that_cannot_be_read(tmp_path):
    write(tmp_path / "good.olga", show())
    write(tmp_path / "old.olga", {**show(), "group": {"items": []}})
    s, f = lights(), b.ShowFile(str(tmp_path / "good.olga"), titles=set)
    for name in ("good.olga", "old.olga", "good.olga"):
        f.titles = titles(name)
        f.poll(s)
        assert s.show_name == name and bool(s.zones) == (s.problem is None) == (name == "good.olga")


def test_a_broken_save_that_is_put_back_is_no_problem_any_more(tmp_path):
    import os
    path = tmp_path / "a.olga"
    s, f = lights(), b.ShowFile(str(path), titles=set)
    for stamp, data, bad in ((1, show(), False), (2, "{", True), (1, show(), False)):
        write(path, data)
        os.utime(path, (stamp, stamp))
        f.poll(s)
        f.poll(s)
        assert bool(s.problem) == bad and s.zones


def test_since_stays_the_same_text_until_the_clock_is_set():
    wall = iter((1000.0, 1000.004, 1000.003, 1060.0))
    convert = b.wall_clock(clock=lambda: 0.0, wall=lambda: next(wall))
    assert [convert(5) for _ in range(3)] == [1005.0, 1005.0, 1065.0]


def test_a_show_that_could_not_be_opened_is_tried_again(tmp_path, monkeypatch):
    path = tmp_path / "a.olga"
    write(path, show())
    s, f, read = lights(), b.ShowFile(str(path), titles=set), b.read_show
    monkeypatch.setattr(b, "read_show", lambda p: (_ for _ in ()).throw(PermissionError("busy")))
    f.poll(s)
    assert "busy" in s.problem
    monkeypatch.setattr(b, "read_show", read)
    f.poll(s)
    assert s.problem is None and s.zones


@pytest.mark.parametrize("break_it", [
    lambda d: d["fixtureType"]["items"][0].update(niceName=""),
    lambda d: next(f for f in d["fixture"]["items"] if f["parameters"][0]["value"] == 2)["containers"]["patch"][
        "items"][0]["parameters"][2].update(value=512),
    lambda d: d.update(fixture=[])])
def test_a_strange_show_is_a_problem_and_no_end(tmp_path, break_it):
    odd = show()
    break_it(odd)
    write(tmp_path / "a.olga", odd)
    s, f = lights(), b.ShowFile(str(tmp_path / "a.olga"), titles=set)
    f.poll(s)
    assert "a.olga" in s.problem and s.snapshot(0)["live"] is False


def test_the_receiver_survives_what_the_socket_and_a_zone_throw(monkeypatch):
    from sacn_send import packet
    good = packet(b"0" * 16, 1, frame(**PASTOR), 0)
    answers = [OSError("message too long"), b"rubbish", good, good]

    class Sock:
        def recv(self, size):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
    s = lights()
    monkeypatch.setattr(b.time, "sleep", lambda t: None)
    monkeypatch.setattr(s.zones["pastor"], "feed", lambda *a: 1 / 0)
    f = b.ShowFile("gone.olga", titles=set)
    f.poll = lambda lights: None
    f.loaded = ("gone.olga", 1)
    b.receive(s, Sock(), f, stop=lambda: not answers)
    assert 1 in s.dmx and s.problem and f.loaded is None


def test_the_answers_carry_the_wall_clock():
    s = lights()
    s.wall = lambda t: t + 1000
    now = play(s, 0, 1, frame(**PASTOR))
    assert s.snapshot(now)["now"].startswith("1970-01-01T00:16:40.9")
    assert zone(s, now, "pastor")["since"].startswith("1970-01-01T00:16:40.0")


@pytest.fixture
def served():
    s = lights()
    server = b.Server(("127.0.0.1", 0), b.handler(s, clock=lambda: 1000.5))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield s, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)


def test_the_answers_over_http(served):
    s, url = served
    play(s, 1000, 0.5, frame(**PASTOR))
    assert get(url + "/api/lights")["zones"]["pastor"]["strength"] == 1.0
    assert get(url + "/api/status")["universes"]["1"]["age_s"] < 0.1
    assert get(url + "/api/dmx/1")["levels"][19] == 255
    for path, code in (("/", 404), ("/api/dmx/9", 404)):
        with pytest.raises(urllib.error.HTTPError) as e:
            get(url + path)
        assert e.value.code == code


def test_nothing_can_be_sent_to_it(served):
    for method in ("POST", "PUT", "DELETE"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(served[1] + "/api/lights", method=method, data=b"{}"), timeout=5)
        assert e.value.code == 501


def test_a_reader_that_hangs_holds_nobody_up(served):
    s, url = served
    port = int(url.rsplit(":", 1)[1])
    hanging = [socket.create_connection(("127.0.0.1", port)) for _ in range(20)]
    try:
        play(s, 1000, 0.5, frame(**PASTOR))
        assert get(url + "/api/lights")["live"] is True
    finally:
        for h in hanging:
            h.close()


def test_bk_live_dmx_asks_the_service(served, monkeypatch, capsys):
    s, url = served
    play(s, 1000, 0.5, frame(**PASTOR))
    monkeypatch.setattr(bk_live, "LIGHTS_URL", url + "/api/dmx/{}")
    assert bk_live.main(["dmx", "1", "20", "21"]) == 0
    assert capsys.readouterr().out.strip() == "{20: 255, 21: 0}"
    assert bk_live.main(["dmx", "7", "1"]) == 1


def test_bk_live_dmx_listens_itself_without_the_service(monkeypatch, capsys):
    from sacn_send import packet
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        address = free.getsockname()
    monkeypatch.setattr(bk_live, "LIGHTS_URL", "http://127.0.0.1:9/{}")
    monkeypatch.setattr(bk_live, "SACN_ADDR", address)
    done = threading.Event()

    def send():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
            while not done.wait(0.02):
                tx.sendto(packet(b"0" * 16, 1, frame(a20=7), 0), address)
    t = threading.Thread(target=send)
    t.start()
    try:
        assert bk_live.main(["dmx", "1", "20"]) == 0
    finally:
        done.set()
        t.join()
    assert "{20: 7}" in capsys.readouterr().out


def samples():
    """What a reader gets in typical moments of a service."""
    background = frame(a1=255, **TOTALS, **{f"a{10 + 6 * p + i}": v for p in range(3) for i, v in enumerate((0, 40, 255))})
    pars = {"a100": 224, "a101": 179, "a102": 112, "a104": 255, "a110": 224, "a113": 255, "a120": 224, "a123": 255}
    worship = {"a10": 178, "a12": 130, "a30": 178, "a32": 130, "a40": 178, "a42": 130, "a50": 178}
    scenes = {
        "sermon": lambda t: frame(**PASTOR, **pars),
        "sermon_pastor_light_fades_out": lambda t: frame(
            a20=max(0, round(255 - t * 50)), a22=130, a60=max(0, round(255 - t * 50)), **pars),
        "worship": lambda t: frame(**worship, a110=224, a111=255, a113=90, a120=224, a121=255, a123=90,
                                   a203=200, a202=255, a1=60),
        "worship_strobe": lambda t: frame(**worship, a110=224 if t % 0.2 < 0.08 else 0, a111=255),
        "all_off": lambda t: frame(),
    }
    out, start = {}, 1798390800  # 27.12.2026 17:00 UTC
    for name, main in scenes.items():
        s = lights("NewLevelChurch_claude_v5.olga")
        out[name] = s.snapshot(play(s, start, 4, main, frame() if name == "all_off" else background))
    out["blinderkitten_closed"] = lights("NewLevelChurch_claude_v5.olga").snapshot(start)
    return out


def test_the_sample_file_for_the_readers_is_what_the_program_says():
    assert json.loads(SAMPLES.read_text(encoding="utf-8")) == samples(), \
        "python tools/test/test_bk_lights.py writes the file again"


if __name__ == "__main__":
    SAMPLES.write_text(json.dumps(samples(), indent=1) + "\n", encoding="utf-8")
