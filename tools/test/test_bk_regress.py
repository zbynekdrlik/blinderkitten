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


def test_arrived_late_is_one_move_only_a_flash_is_not():
    dark, half, lit = bytes(512), bytes([0, 100] + [0] * 510), bytes([0, 216] + [0] * 510)
    f = [(16455, 2, d) for d in (dark, dark, half, lit, lit)]
    assert r.arrived_late(f) is True
    assert r.arrived_late([(16455, 2, d) for d in (lit, dark, lit)]) is False  # a dark flash stays in the record
    assert r.arrived_late([(16455, 2, lit)] * 3) is False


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



def test_launch_gives_bk_the_default_error_mode_so_wer_keeps_a_crash_dump(monkeypatch):
    calls = []
    monkeypatch.setattr(r.os, "name", "nt")
    monkeypatch.setattr(r.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw)))
    r.launch("run/patched/BlinderKitten.exe", "run/show.olga")
    cmd, kw = calls[0]
    assert cmd == ["run/patched/BlinderKitten.exe", os.path.abspath("run/show.olga")]
    assert kw["creationflags"] & 0x04000000


def test_close_gently_asks_the_window_to_close_and_never_forces(monkeypatch):
    calls = []
    monkeypatch.setattr(r.os, "name", "nt")
    monkeypatch.setattr(r.subprocess, "run", lambda cmd, **kw: calls.append(cmd))

    class P:
        pid = 4242
    r.close_gently(P())
    assert calls == [["taskkill", "/PID", "4242"]]


def test_darker_finds_a_fade_up_and_a_blackout_but_not_the_same_look():
    look = {16454: bytes([255, 20, 0])}
    assert r.darker(look, [(16454, 0, bytes([255, 20, 0])), (16454, 0, bytes([250, 15, 90]))]) == {}
    assert r.darker(look, [(16454, 0, bytes([100, 20, 0])), (16454, 0, bytes([0, 0, 0]))]) == {
        (16454, 1): (255, 0), (16454, 2): (20, 0)}


def test_add_go_tasks_makes_the_first_cue_start_the_other_cuelists():
    cue = {"containers": {"tasks": {"items": [{"niceName": "Stop effect 1 thru 100"}]}}}
    show = {"cuelist": {"items": [{"niceName": "10 - DEFAULT", "containers": {"cues": {"items": [cue]}}}]}}
    r.add_go_tasks(show, 10, [(11, 11), (22, 24)])
    tasks = cue["containers"]["tasks"]["items"]
    assert [x["niceName"] for x in tasks] == ["Stop effect 1 thru 100", "Go cuelist 11 thru 11", "Go cuelist 22 thru 24"]
    assert [q["value"] for q in tasks[2]["parameters"]] == [22, True, 24]


def test_parse_sacn_reads_universe_cid_and_source_name():
    pkt = bytearray(638)
    pkt[4:16] = b"ASC-E1.17\x00\x00\x00"
    pkt[22:38] = bytes(range(16))
    pkt[44:57] = b"BlinderKitten"
    pkt[113:115] = b"\x00\x03"
    assert r.parse_sacn(bytes(pkt)) == (3, bytes(range(16)), "BlinderKitten")
    assert r.parse_sacn(b"Art-Net\x00" + bytes(530)) is None


def test_a_cuelist_that_never_stands_still_is_recorded_long():
    # cuelist 43 "paparazzi" lights one random beam at a time: in 1.5 s a beam was never picked
    # (runs 48571035502 and 48590314537, channel 351 max 0 vs 255)
    assert r.record_seconds(None, r.REC, r.STABLE_MAX + 0.1) == r.REC_MAX
    assert r.record_seconds(None, r.REC, 0.6) == r.REC
    assert r.record_seconds(1.3, 4.0, 1.3) == 4.0


def test_phase_diff_wraps_around_the_cycle():
    assert abs(r.phase_diff(0.95, 0.02) - 0.07) < 1e-9
    assert abs(r.phase_diff(0.2, 0.7) - 0.5) < 1e-9
    assert r.phase_diff(0.4, 0.4) == 0


def test_crash_files_are_only_the_new_ones(tmp_path):
    import os
    old, new, show = tmp_path / "crashlog.txt", tmp_path / "BlinderKitten.exe.1.dmp", tmp_path / "show.olga"
    for f in (old, new, show):
        f.write_text("x")
    os.utime(old, (1000, 1000))
    assert r.crash_files(2000, str(tmp_path), str(tmp_path / "missing")) == [str(new)]


def test_step_times_counts_only_moves_of_many_channels():
    left, right = bytes([30] * 50 + [0] * 462), bytes([0] * 50 + [30] * 462)
    noise = bytes([31] + [30] * 49 + [0] * 462)
    assert r.step_times([(0.0, left), (0.1, noise), (0.5, right), (0.6, right), (1.0, left)]) == [0.5, 1.0]


def test_step_times_counts_a_step_split_over_two_frames_once():
    """Measured on songs-snv: 144 channels, 79 in one frame and the other 65 in the next (#36)."""
    a, b = bytes([0] * 40), bytes([90] * 40)
    split = bytes([90] * 22 + [0] * 18)
    assert r.step_times([(0.0, a), (0.5, split), (0.525, b), (1.0, a)]) == [0.5, 1.0]
    # two real steps in neighbouring frames move the same channels
    assert r.step_times([(0.0, a), (0.5, b), (0.525, a)]) == [0.5, 0.525]


def test_step_times_joins_a_half_that_comes_late_when_steps_are_long():
    a, b = bytes([0] * 40), bytes([90] * 40)
    split = bytes([90] * 22 + [0] * 18)
    held = [(0.0, a), (0.5, split), (0.55, split), (0.6, b), (1.0, a)]
    assert r.step_times(held, split=0.13) == [0.5, 1.0]
    assert r.step_times(held) == [0.5, 0.6, 1.0]
    assert r.step_times([(0.0, a), (0.5, b), (0.6, a)], split=0.13) == [0.5, 0.6]  # a rushed step moves the same ones


def test_step_times_keeps_steps_apart_that_share_no_channel():
    a, b, c = bytes([0] * 40), bytes([90] * 20 + [0] * 20), bytes([90] * 40)
    assert r.step_times([(0.0, a), (0.5, b), (1.0, c)]) == [0.5, 1.0]


def test_step_count_limits():
    assert r.step_count_ok(49, 50, True) and r.step_count_ok(51, 50, True)
    assert not r.step_count_ok(48, 50, True) and not r.step_count_ok(52, 50, True)
    assert r.step_count_ok(49, 50.02, True) and r.step_count_ok(51, 49.98, True)  # the tempo is not exactly 120
    assert not r.step_count_ok(48, 50.02, True) and not r.step_count_ok(52, 49.98, True)
    assert r.step_count_ok(560, 575, False) and r.step_count_ok(580, 575, False)
    assert not r.step_count_ok(550, 575, False) and not r.step_count_ok(585, 575, False)


def test_one_late_step_is_no_chaser_beside_the_beat():
    good = [0.03, 0.05, 0.02, 0.045, 0.055] * 10
    assert r.on_the_beat(good, 0.065)
    assert r.on_the_beat([*good[:-1], 0.075], 0.065)          # 52544828585, a chaser that did not change
    assert not r.on_the_beat([*good[:-1], 0.14], 0.065)       # more than a held back packet
    assert not r.on_the_beat([*good[:-3], 0.07, 0.07, 0.07], 0.065)
    assert not r.on_the_beat([0.075, *good[:18]], 0.065)      # too few steps to excuse one
    slides = [((i / 50 - 0.29 + 0.5) % 1.0 - 0.5) * 0.5 for i in range(50)]
    assert not r.on_the_beat(slides, 0.065)                   # 51083795034: the chaser before #36
    assert not r.on_the_beat([*good[:-1], -0.07], 0.065)      # too early: no packet does that
    assert not r.on_the_beat([0.08] * 50, 0.065)              # in time, but beside the beat


def test_crossfade_goes_straight_or_strays():
    a, b = {1: bytes([200, 0, 100])}, {1: bytes([0, 200, 100])}
    way = [(0.0, dict(a)), (0.1, {1: bytes([100, 100, 100])}), (0.2, {}), (0.3, dict(b)), (0.4, dict(b))]
    assert r.crossfade(a, way, b) == (0.1, 0.1, [])
    way[1] = (0.1, {1: bytes([100, 100, 40])})  # the third light dips although both scenes hold it
    assert r.crossfade(a, way, b) == (0.1, 0.1, [(1, 3)])
    assert r.crossfade(a, [(0.0, dict(a))], a) == (None, None, [])


def test_the_notes_in_midi_bytes():
    data = bytes([0x96, 56, 21, 0xB0, 48, 3, 0xF0, 1, 2, 0xF7, 0x86, 57, 64, 0xC0, 5, 0x90, 1, 0])
    assert r.notes_of(data) == [(7, 56, 21), (7, 57, 0), (1, 1, 0)]
    assert r.notes_of(bytes([0x90, 1])) == []


def test_a_light_must_come_at_once_and_again():
    want = {56: (7, 21), 57: (7, 23)}
    both = [(0.1, 7, 56, 21), (0.1, 7, 57, 23), (2.1, 7, 56, 21), (2.1, 7, 57, 23)]
    assert r.lights_wrong(want, both, {56}) == []
    assert len(r.lights_wrong(want, [], {56})) == 4
    assert len(r.lights_wrong(want, both[:2], {56})) == 2
    assert len(r.lights_wrong(want, [*both, (3.0, 7, 57, 21)], {56})) == 1
