"""Unit tests for bk_viz.py and the viewer's DMX mapping (viz_look.py) on a synthetic showfile."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "unreal"))
import bk_viz as v
import viz_look


def ch(n, family, ctype, res=None):
    ps = [{"value": f"/{family}/channelTypes/{ctype}", "controlAddress": "/channelType"},
          {"value": n, "controlAddress": "/dmxChannel"}]
    if res:
        ps.append({"value": res, "controlAddress": "/resolution"})
    return {"parameters": ps, "niceName": f"Channel {n}"}


def ftype(name, chans):
    return {"niceName": name, "containers": {"channels": {"items": chans}}}


RGBWAUV = ["red", "green", "blue", "white", "amber", "uv"]
BAR = [ch(1, "control", "masterDimmer"), ch(2, "control", "strobe")] \
    + [ch(3 + i, "color", c) for i, c in enumerate(RGBWAUV)] + [ch(9, "control", "autoMode")] \
    + [ch(10 + p * 6 + i, "color", c) for p in range(3) for i, c in enumerate(RGBWAUV)]
PAR = [ch(1, "dimmer", "intensity")] + [ch(2 + i, "color", c) for i, c in enumerate(["red", "green", "blue"])] \
    + [ch(5, "dimmer", "strobe")]
HEAD = [ch(1, "position", "pan", "16bits"), ch(3, "position", "tilt"), ch(4, "dimmer", "intensity")]
# Beam 230 in NewLevelChurch: fine bytes are their own channel types
BEAM = [ch(1, "position", "pan"), ch(2, "position", "tilt"), ch(3, "position", "panFine"),
        ch(4, "position", "tiltFine"), ch(5, "dimmer", "intensity")]


def fixture(fid, name, tkey, itf, addr):
    return {"parameters": [{"value": fid, "controlAddress": "/id"}, {"value": name, "controlAddress": "/name"},
                           {"value": tkey, "controlAddress": "/fixtureType"}],
            "containers": {"patch": {"items": [{"parameters": [
                {"value": True, "controlAddress": "/enabled"}, {"value": itf, "controlAddress": "/interface"},
                {"value": addr, "controlAddress": "/address"}]}]}}}


def artnet(name, thru=None):
    item = {"parameters": [{"value": "Art-Net", "controlAddress": "/dmxType"}], "niceName": name, "type": "DMX",
            "containers": {"pass_through": {}, "artNet": {}}}
    if thru:
        item["containers"]["pass_through"]["parameters"] = [v.target(0, thru)]
    return item


def show():
    return {
        "interfaces": {"items": [artnet("HLAVNE SVETLA", thru="/interfaces/artnet221Uni0"),
                                 {"niceName": "APC mini", "type": "MIDI", "containers": {}},
                                 artnet("LED BAR 1-4"), artnet("artnet 221 uni 0")]},
        "fixtureType": {"items": [ftype("LED Wall 3px", BAR), ftype("PAR (Generic)", PAR),
                                  ftype("Beam 230", HEAD), ftype("Beam SNV", BEAM)]},
        "fixture": {"items": [fixture(60, "PAR 1", "/par_Generic_", "/hlavneSVETLA", 408),
                              fixture(21, "Beam 1", "/beam230", "/hlavneSVETLA", 344),
                              fixture(80, "LED BAR 1", "/ledWall3px", "/ledBAR1_4", 121),
                              fixture(22, "Beam 2", "/beamSNV", "/hlavneSVETLA", 360)]},
    }


def run(tmp_path, d):
    src, olga, proj = tmp_path / "in.olga", tmp_path / "out.olga", tmp_path / "proj"
    src.write_text(json.dumps(d), encoding="utf-8")
    v.main(str(src), str(olga), str(proj))
    fixtures = json.loads((proj / "Content" / "Python" / "fixtures.json").read_text(encoding="utf-8"))
    return json.loads(olga.read_text(encoding="utf-8")), {f["id"]: f for f in fixtures}, proj


def iface(d, name):
    return next(i for i in d["interfaces"]["items"] if i["niceName"] == name)


def test_short_name_matches_bk_addresses():
    assert v.short_name("HLAVNE SVETLA") == "hlavneSVETLA"
    assert v.short_name("LED BAR 1-4") == "ledBAR1_4"
    assert v.short_name("PLL-panel") == "pLL_panel"
    assert v.short_name("LED Flat Par 18x12W RGBW - 8ch A MODE") == "ledFlatPar18x12WRGBW_8chAMODE"


def test_viewer_patch_channels_and_pixels(tmp_path):
    _, fx, _ = run(tmp_path, show())
    assert {i: (f["kind"], f["universe"], f["address"]) for i, f in fx.items()} == \
        {60: ("wash", 1, 408), 21: ("head", 1, 344), 80: ("bar", 2, 121), 22: ("head", 1, 360)}
    assert fx[60]["channels"] == {"dimmer": 0, "red": 1, "green": 2, "blue": 3, "strobe": 4}
    assert fx[21]["channels"] == {"pan": 0, "panFine": 1, "tilt": 2, "dimmer": 3}
    bar = fx[80]
    assert bar["channels"]["dimmer"] == 0 and bar["channels"]["red"] == 2
    assert [p["red"] for p in bar["pixels"]] == [9, 15, 21]
    assert bar["pixels"][2]["uv"] == 26


def test_project_files(tmp_path):
    _, _, proj = run(tmp_path, show())
    up = json.loads((proj / "NewLevelChurchViz.uproject").read_text(encoding="utf-8"))
    assert {p["Name"] for p in up["Plugins"]} >= {"DMXEngine", "DMXProtocol", "PythonScriptPlugin"}
    ini = (proj / "Config" / "DefaultEngine.ini").read_text(encoding="utf-8")
    assert 'ProtocolName="sACN"' in ini and "CommunicationType=Unicast" in ini and "NumUniverses=2" in ini
    assert v.PORT_GUID in ini
    for name in ("init_unreal.py", "viz_scene.py", "viz_look.py"):
        assert (proj / "Content" / "Python" / name).is_file()
    assert v.PORT_GUID in (proj / "Content" / "Python" / "viz_scene.py").read_text(encoding="utf-8")


def test_bk_copy_passes_each_universe_to_its_sacn_interface(tmp_path):
    d, _, _ = run(tmp_path, show())
    main = iface(d, "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"]
    assert [(t["controlAddress"], t["value"]) for t in main] == \
        [("/outputUniverse", "/interfaces/artnet221Uni0"), ("/outputUniverse1", "/interfaces/viz1")]
    assert iface(d, "LED BAR 1-4")["containers"]["pass_through"]["parameters"][0]["value"] == "/interfaces/viz2"
    assert "parameters" not in iface(d, "artnet 221 uni 0")["containers"]["pass_through"]
    sacn = {p["controlAddress"]: p["value"] for p in iface(d, "viz2")["containers"]["sACN"]["parameters"]}
    assert sacn == {"/universe": 2, "/multicast": False, "/remoteHost": "127.0.0.1", "/remotePort": 5568}


def reload(d):
    """BlinderKitten's save and load: the address comes from the nice name, of two equal ones the last stays."""
    for i in d["interfaces"]["items"]:
        ps = i.get("containers", {}).get("pass_through", {}).get("parameters", [])
        by_name = {p["niceName"]: p for p in ps}
        if ps:
            i["containers"]["pass_through"]["parameters"] = list(by_name.values())
    return d


def test_the_operators_own_copy_survives_a_restart_of_bk(tmp_path):
    """Poprad, 30.12.2026 (#59): our second pass-through had the same name and took the place of the first."""
    d, _, _ = run(tmp_path, show())
    main = iface(reload(d), "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"]
    assert [(t["niceName"], t["value"]) for t in main] == \
        [("Output Universe", "/interfaces/artnet221Uni0"), ("Output Universe 1", "/interfaces/viz1")]


def test_two_copies_that_have_one_name_already_get_two(tmp_path):
    d = show()
    old = [v.target(0, "/interfaces/artnet221Uni0"), v.target(0, "/interfaces/snv02")]
    iface(d, "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"] = old
    d, _, _ = run(tmp_path, d)
    main = iface(reload(d), "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"]
    assert [t["value"] for t in main] == ["/interfaces/artnet221Uni0", "/interfaces/snv02", "/interfaces/viz1"]


@pytest.mark.parametrize("name, address", [("LED BAR 1-4", "ledBAR1_4"), ("Art-Net SNV", "art_NetSNV"), ("a.b", "ab"),
                                           ("PAR #2", "par#2"), ("PAR 1/2", "par1_2"), ("2 x", "2X"), ("PP PORT 4", "ppPORT4")])
def test_the_address_of_a_name_is_the_one_bk_makes(name, address):
    """StringUtil::toShortName of OrganicUI."""
    assert v.short_name(name) == address


def test_rerun_replaces_old_qlc_and_viz_interfaces(tmp_path):
    d, _, _ = run(tmp_path, show())
    d["interfaces"]["items"].append({"niceName": "qlc1", "type": "DMX", "containers": {}})
    iface(d, "LED BAR 1-4")["containers"]["pass_through"]["parameters"].append(
        v.target(1, "/interfaces/qlc2"))
    d2, _, _ = run(tmp_path, d)
    names = [i["niceName"] for i in d2["interfaces"]["items"]]
    assert names == ["HLAVNE SVETLA", "APC mini", "LED BAR 1-4", "artnet 221 uni 0", "viz1", "viz2"]
    assert [t["value"] for t in iface(d2, "LED BAR 1-4")["containers"]["pass_through"]["parameters"]] == \
        ["/interfaces/viz2"]


def test_unknown_interface_fails(tmp_path):
    d = show()
    d["fixture"]["items"].append(fixture(5, "X", "/par_Generic_", "/nowhere", 1))
    with pytest.raises(SystemExit, match="unknown DMX interfaces"):
        run(tmp_path, d)


def frame(values):
    data = bytearray(512)
    for addr, value in values.items():
        data[addr - 1] = value
    return bytes(data)


def test_look_wash_colour_and_dimmer(tmp_path):
    _, fx, _ = run(tmp_path, show())
    lk = viz_look.look(fx[60], {1: frame({408: 128, 411: 255})})
    assert lk["intensity"] == pytest.approx(128 / 255)
    assert lk["colour"] == (0.0, 0.0, 1.0)


def test_look_head_pan_tilt_16bit(tmp_path):
    _, fx, _ = run(tmp_path, show())
    lk = viz_look.look(fx[21], {1: frame({344: 255, 345: 255, 346: 0, 347: 255})})
    assert lk["pan"] == pytest.approx(270.0)
    assert lk["tilt"] == pytest.approx(-135.0)
    assert lk["intensity"] == 1.0


def test_look_bar_pixels_follow_master(tmp_path):
    _, fx, _ = run(tmp_path, show())
    lk = viz_look.look(fx[80], {2: frame({121: 255, 121 + 9: 255, 121 + 16: 255})})
    assert lk["pixels"] == [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)]
    dark = viz_look.look(fx[80], {2: frame({121 + 9: 255})})
    assert dark["pixels"][0] == (0.0, 0.0, 0.0)


def test_look_missing_universe_is_dark(tmp_path):
    _, fx, _ = run(tmp_path, show())
    lk = viz_look.look(fx[60], {})
    assert lk["intensity"] == 0.0


def test_look_head_with_separate_fine_channels(tmp_path):
    _, fx, _ = run(tmp_path, show())
    assert fx[22]["channels"] == {"pan": 0, "tilt": 1, "panFine": 2, "tiltFine": 3, "dimmer": 4}
    lk = viz_look.look(fx[22], {1: frame({360: 128, 362: 0, 361: 255, 363: 255})})
    assert lk["pan"] == pytest.approx((128 * 256) / 65535 * 540 - 270)
    assert lk["tilt"] == pytest.approx(135.0)


def group(gid, name, first, last):
    sel = {"parameters": [{"value": first, "controlAddress": "/id"}, {"value": True, "controlAddress": "/thru"},
                          {"value": last, "controlAddress": "/lastID"}], "niceName": "Selection"}
    return {"parameters": [{"value": gid, "controlAddress": "/id"}], "niceName": f"{gid} - {name}",
            "containers": {"selections": {"items": [sel]}}}


def rigged_show():
    d = show()
    d["fixture"]["items"] += [fixture(61, "PAR 2", "/par_Generic_", "/hlavneSVETLA", 416),
                              fixture(64, "PAR 5", "/par_Generic_", "/hlavneSVETLA", 440),
                              fixture(65, "PAR 6", "/par_Generic_", "/hlavneSVETLA", 448)]
    d["group"] = {"items": [group(7, "PARKY vzadu", 64, 64), group(17, "PARKY hore", 65, 65), group(21, "ALL", 1, 1000)]}
    return d


def test_group_members_follow_thru_ranges():
    g = v.bk_groups(rigged_show())
    assert g["PARKY vzadu"] == {64} and g["PARKY hore"] == {65}
    assert {60, 61, 64, 65, 21, 22, 80} <= g["ALL"]


def test_mounted_group_hangs_on_the_gate_and_hides_the_rest_of_its_type(tmp_path):
    _, fx, proj = run(tmp_path, rigged_show())
    # PAR 1 and PAR 2 share the type of the mounted PARs but are not on the gate: not shown
    assert 60 not in fx and 61 not in fx
    assert {21, 22, 80, 64, 65} <= set(fx)
    gate = json.loads((proj / "Content" / "Python" / "structures.json").read_text(encoding="utf-8"))
    assert gate == [{"name": "branka hlinik", "kind": "gate", "width": 6.5, "height": 2.0, "y": v.GATE_Y}]
    xs = sorted(fx[i]["pos"][0] for i in (64, 65))
    assert xs[0] < 0 < xs[1] and -3.25 < xs[0] and xs[1] < 3.25  # spread inside the uprights
    assert all(fx[i]["pos"][1] == v.GATE_Y and fx[i]["pos"][2] == 2.0 for i in (64, 65))


def test_gate_stands_behind_the_stage_and_its_pars_aim_forward(tmp_path):
    _, fx, _ = run(tmp_path, rigged_show())
    assert v.GATE_Y < 0  # behind the stage line, towards the back wall
    assert all(fx[i]["aim"] == 0 and fx[i]["yaw"] == 0 for i in (64, 65))  # straight at the viewer


def test_only_pars_bars_beams_and_haze_are_shown(tmp_path):
    d = rigged_show()
    d["fixtureType"]["items"].append(ftype("Spot", [ch(1, "dimmer", "intensity")]))
    d["fixture"]["items"].append(fixture(1, "Spot 1", "/spot", "/hlavneSVETLA", 142))
    _, fx, _ = run(tmp_path, d)
    assert 1 not in fx
    assert {21, 22, 80, 64, 65} <= set(fx)
