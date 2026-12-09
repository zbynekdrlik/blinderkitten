import json
import os
import struct
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(__file__))
import bk_regress as r


def artdmx(universe, values):
    data = bytes(values)
    return (b"Art-Net\0" + b"\x00\x50" + b"\x00\x0e" + b"\x00\x00"
            + bytes([universe & 0xFF, universe >> 8]) + bytes([len(data) >> 8, len(data) & 0xFF]) + data)


def test_parse_artnet_pads_and_rejects_other_packets():
    uni, dmx = r.parse_artnet(artdmx(3, [10, 20]))
    assert uni == 3 and len(dmx) == 512 and dmx[:3] == bytes([10, 20, 0])
    assert r.parse_artnet(b"Art-Net\0\x00\x20" + b"\x00" * 10) is None
    assert r.parse_artnet(b"\x00\x10sACN") is None


def test_osc_message_float_argument():
    m = r.osc_message("/grandmaster", 0.5)
    assert m.startswith(b"/grandmaster\x00\x00\x00\x00,f\x00\x00")
    assert m[-4:] == struct.pack(">f", 0.5)
    assert len(r.osc_message("/cuelist/10/go")) % 4 == 0


def show(cuelists, effects, carousels=()):
    def items(ids):
        return {"items": [{"parameters": [{"controlAddress": "/id", "value": i}]} for i in ids]
                + [{"parameters": []}]}
    return {"cuelist": items(cuelists), "effect": items(effects), "carousel": items(carousels)}


def test_scenario_runs_effects_over_cuelist_10():
    steps = r.scenario(show([10, 2], [5], [1]))
    names = [s[0] for s in steps]
    assert names == ["cuelist 2", "cuelist 10", "effect 5", "carousel 1", "grandmaster 0.5"]
    _, before, after = steps[2]
    assert before == [("/cuelist/10/go",), ("/effect/5/start",)]
    assert after == [("/effect/5/stop",), ("/cuelist/10/off",)]


def test_scenario_without_cuelist_10_has_no_base():
    steps = r.scenario(show([2], [5]))
    assert steps[1][1] == [("/effect/5/start",)]


def test_envelope_min_max():
    a = bytes([0, 100] + [0] * 510)
    b = bytes([50, 20] + [0] * 510)
    env = r.envelope([(16454, 0, a), (16454, 0, b), (16455, 1, b)])
    assert env["16454/0"][0][:2] == [0, 20] and env["16454/0"][1][:2] == [50, 100]
    assert set(env) == {"16454/0", "16455/1"}


def step(lo, hi):
    return {"16454/0": [lo + [0] * (512 - len(lo)), hi + [0] * (512 - len(hi))]}


def test_compare_equal_within_tolerance():
    base = {"cuelist 2": step([0, 0], [255, 10])}
    assert r.compare(base, {"cuelist 2": step([0, 0], [252, 12])}, tol=4) == []


def test_compare_reports_channel_difference():
    base = {"cuelist 2": step([0, 0], [255, 10])}
    diffs = r.compare(base, {"cuelist 2": step([0, 0], [255, 60])}, tol=4)
    assert len(diffs) == 1 and "max: 1 channels differ" in diffs[0] and "(2, 10, 60)" in diffs[0]


def test_compare_missing_step_and_dark_baseline():
    dark = {"cuelist 2": step([0], [0])}
    diffs = r.compare(dark, {"cuelist 2": step([0], [0]), "cuelist 3": step([0], [0])})
    assert any("never lit" in d for d in diffs)
    assert any("cuelist 3: only in patched" in d for d in diffs)


def test_compare_extra_lit_universe_is_a_difference():
    base = {"s": step([0], [9])}
    patched = {"s": dict(step([0], [9]), **{"16455/1": [[0] * 512, [7] + [0] * 511]})}
    assert any("one build only" in d for d in r.compare(base, patched))


def test_settings_xml_round_trips_global_settings():
    root = ET.fromstring(r.settings_xml(mcp=True))
    gs = json.loads(next(v.get("val") for v in root if v.get("name") == "globalSettings"))
    c = gs["containers"]
    assert c["oscRemoteControl"]["parameters"][0] == {"value": True, "controlAddress": "/enabled"}
    assert c["mcp"]["parameters"][0]["value"] is True
    assert {"value": False, "controlAddress": "/askToRestoreOnStartup"} in c["saveAndLoad"]["parameters"]
    assert "mcp" not in json.loads(next(v.get("val") for v in ET.fromstring(r.settings_xml()) if v.get("name") == "globalSettings"))["containers"]
