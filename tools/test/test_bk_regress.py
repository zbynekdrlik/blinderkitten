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


def show(cuelists, effects, carousels=(), params=None):
    params = params or {}

    def items(ids):
        return {"items": [{"parameters": [{"controlAddress": "/id", "value": i}]
                           + [{"controlAddress": k, "value": v} for k, v in params.get(i, {}).items()]}
                          for i in ids] + [{"parameters": []}]}
    return {"cuelist": items(cuelists), "effect": items(effects), "carousel": items(carousels)}


def test_scenario_runs_effects_over_cuelist_10_kept_on():
    steps = r.scenario(show([10, 2], [5], [1]))
    names = [s[0] for s in steps]
    assert names == ["cuelist 2", "cuelist 10", "base cuelist 10", "effect 5", "carousel 1",
                     "grandmaster 0.5", "base off"]
    assert steps[2][1] == [("/cuelist/10/go",)]
    _, before, after, _, _ = steps[3]
    assert before == [("/effect/5/start",)] and after == [("/effect/5/stop",)]
    assert steps[-1][1] == [("/cuelist/10/off",)]


def test_scenario_without_cuelist_10_has_no_base():
    steps = r.scenario(show([2], [5]))
    assert [s[0] for s in steps] == ["cuelist 2", "effect 5", "grandmaster 0.5"]
    assert steps[1][1] == [("/effect/5/start",)]


def test_scenario_cuelists_wait_until_the_output_is_stable():
    name, _, _, settle, rec = r.scenario(show([2], []))[0]
    assert name == "cuelist 2" and settle is None and rec == r.REC


def test_scenario_effect_waits_its_fade_in_and_records_three_cycles():
    # 30 cycles/min = 2 s per cycle (the CL PAR chase that fooled a 1.5 s window), fade in 1 s
    eff = r.scenario(show([], [208, 201, 7, 43], params={208: {"/speed": 30.0, "/fadeIn": 1.0},
                                                         201: {"/speed": 1.0}, 43: {"/speed": 321.0}}))
    by = {s[0]: s for s in eff}
    assert by["effect 208"][3] == 1.0 + r.MARGIN
    assert by["effect 208"][4] == 3 * 2.0 + r.MARGIN
    assert by["effect 43"][4] == 3.0 + r.MARGIN  # 0.19 s cycle: at least 3 s
    assert by["effect 201"][4] == r.REC_MAX  # 60 s cycle is capped
    assert by["effect 7"][3] == r.MARGIN  # default fade in 0
    assert by["effect 7"][4] == r.REC_MAX  # BK default speed 5 = 12 s cycle


def test_unchanged_detects_a_change_per_universe():
    a = bytes([1] + [0] * 511)
    b = bytes([2] + [0] * 511)
    last = {}
    assert r.unchanged(last, [(16454, 0, a)]) is False  # first frame is news
    assert r.unchanged(last, [(16454, 0, a), (16455, 0, b)]) is False  # new universe
    assert r.unchanged(last, [(16454, 0, a)]) is True
    assert r.unchanged(last, []) is True
    assert r.unchanged(last, [(16454, 0, b)]) is False


def test_envelope_min_max():
    a = bytes([0, 100] + [0] * 510)
    b = bytes([50, 20] + [0] * 510)
    env = r.envelope([(16454, 0, a), (16454, 0, b), (16455, 1, b)])
    assert env["16454/0"][0][:2] == [0, 20] and env["16454/0"][1][:2] == [50, 100]
    assert set(env) == {"16454/0", "16455/1"}
    assert env["16454/0"][2][:2] == [50, 80] and env["16455/1"][2][:2] == [0, 0]


def test_compare_allows_one_frame_step_on_a_fast_channel():
    # effect 31: peak 250 in one build, 255 in the other, the channel moves 40 per frame
    base = {"e": {"16454/0": [[0] * 512, [250] + [0] * 511, [40] + [0] * 511]}}
    fast = {"e": {"16454/0": [[0] * 512, [255] + [0] * 511, [38] + [0] * 511]}}
    assert r.compare(base, fast) == []
    far = {"e": {"16454/0": [[0] * 512, [200] + [0] * 511, [38] + [0] * 511]}}
    assert len(r.compare(base, far)) == 1  # 50 is more than one frame step
    still = {"e": {"16454/0": [[0] * 512, [255] + [0] * 511, [0] * 512]}}
    slow = {"e": {"16454/0": [[0] * 512, [250] + [0] * 511, [0] * 512]}}
    assert len(r.compare(still, slow)) == 1  # a still channel keeps the plain tolerance
    chase = {"e": {"16454/0": [[0] * 512, [255] + [0] * 511, [255] + [0] * 511]}}
    dead = {"e": {"16454/0": [[0] * 512, [0] * 512, [0] * 512]}}
    assert len(r.compare(chase, dead)) == 1  # a chase that went dark in one build is caught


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


def test_launch_command_runs_bk_plainly_without_a_debugger(monkeypatch):
    monkeypatch.delenv("BK_CDB", raising=False)
    cmd = r.launch_command("run/patched/BlinderKitten.exe", "/abs/show.olga")
    assert cmd == ["run/patched/BlinderKitten.exe", "/abs/show.olga"]


def test_launch_command_under_cdb_dumps_and_prints_the_stack_on_a_crash(monkeypatch, tmp_path):
    monkeypatch.setenv("BK_CDB", "C:/cdb.exe")
    monkeypatch.setenv("BK_CDB_SYMBOLS", "C:/pdb")
    monkeypatch.setenv("BK_CDB_DUMPS", str(tmp_path))
    cmd = r.launch_command("BlinderKitten.exe", "/abs/show.olga")
    assert cmd[0] == "C:/cdb.exe" and cmd[-2:] == [os.path.abspath("BlinderKitten.exe"), "/abs/show.olga"]
    assert cmd[cmd.index("-y") + 1] == "C:/pdb"
    with open(cmd[cmd.index("-cf") + 1], encoding="ascii") as f:
        script = f.read()
    # the fail-fast code of the start crash, and a second-chance access violation
    assert "c0000409" in script and "av" in script
    assert "kb" in script and ".dump /ma" in script and str(tmp_path) in script
    # never stops at a prompt: the script ends by letting BK run
    assert script.rstrip().endswith("g")


def test_launch_command_gives_cdb_an_absolute_exe_path(monkeypatch, tmp_path):
    # cdb runs in BK's folder and resolved "run/baseline/BlinderKitten.exe" from there:
    # Win32 error 2 on every launch of run 48456143005
    monkeypatch.setenv("BK_CDB", "C:/cdb.exe")
    monkeypatch.setenv("BK_CDB_DUMPS", str(tmp_path))
    cmd = r.launch_command("run/baseline/BlinderKitten.exe", "/abs/show.olga")
    assert cmd[-2] == os.path.abspath("run/baseline/BlinderKitten.exe")
