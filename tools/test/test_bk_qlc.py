"""Unit tests for bk_qlc.py on a minimal synthetic showfile."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bk_qlc as q

NS = {"f": "http://www.qlcplus.org/FixtureDefinition", "w": "http://www.qlcplus.org/Workspace"}


def ch(n, family, ctype, res=None):
    ps = [{"value": f"/{family}/channelTypes/{ctype}", "controlAddress": "/channelType"},
          {"value": n, "controlAddress": "/dmxChannel"}]
    if res:
        ps.append({"value": res, "controlAddress": "/resolution"})
    return {"parameters": ps, "niceName": f"Channel {n}"}


def ftype(name, chans):
    return {"niceName": name, "containers": {"channels": {"items": chans}}}


BAR = [ch(1, "control", "masterDimmer"), ch(2, "control", "strobe")] \
    + [ch(3 + i, "color", c) for i, c in enumerate(["red", "green", "blue", "white", "amber", "uv"])] \
    + [ch(9, "control", "autoMode")] \
    + [ch(10 + p * 6 + i, "color", c) for p in range(3)
       for i, c in enumerate(["red", "green", "blue", "white", "amber", "uv"])]
PAR = [ch(1, "dimmer", "intensity")] + [ch(2 + i, "color", c) for i, c in enumerate(["red", "green", "blue"])] \
    + [ch(5, "dimmer", "strobe")]
HEAD = [ch(1, "position", "pan", "16bits"), ch(3, "position", "tilt"), ch(4, "dimmer", "intensity")]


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
        item["containers"]["pass_through"]["parameters"] = [q.target("/outputUniverse", thru)]
    return item


def show():
    return {
        "interfaces": {"items": [artnet("HLAVNE SVETLA", thru="/interfaces/artnet221Uni0"),
                                 {"niceName": "APC mini", "type": "MIDI", "containers": {}},
                                 artnet("LED BAR 1-4"), artnet("artnet 221 uni 0")]},
        "fixtureType": {"items": [ftype("LED Wall 3px", BAR), ftype("PAR (Generic)", PAR),
                                  ftype("Beam 230", HEAD)]},
        "fixture": {"items": [fixture(60, "PAR 1", "/par_Generic_", "/hlavneSVETLA", 408),
                              fixture(21, "Beam 1", "/beam230", "/hlavneSVETLA", 344),
                              fixture(80, "LED BAR 1", "/ledWall3px", "/ledBAR1_4", 121)]},
    }


def run(tmp_path, d):
    src, olga, qxw, fx = (tmp_path / n for n in ("in.olga", "out.olga", "out.qxw", "fixtures"))
    src.write_text(json.dumps(d), encoding="utf-8")
    q.main(str(src), str(olga), str(qxw), str(fx))
    defs = {p.name: ET.parse(p).getroot() for p in fx.iterdir()}
    return json.loads(olga.read_text(encoding="utf-8")), ET.parse(qxw).getroot(), defs


def iface(d, name):
    return next(i for i in d["interfaces"]["items"] if i["niceName"] == name)


def test_short_name_matches_bk_addresses():
    assert q.short_name("HLAVNE SVETLA") == "hlavneSVETLA"
    assert q.short_name("LED BAR 1-4") == "ledBAR1_4"
    assert q.short_name("PLL-panel") == "pLL_panel"
    assert q.short_name("RevueLED 120 True White 3ch (Stairville)") == "revueLED120TrueWhite3ch_Stairville_"
    assert q.short_name("LED Flat Par 18x12W RGBW - 8ch A MODE") == "ledFlatPar18x12WRGBW_8chAMODE"


def test_pixel_bar_heads_skip_the_total_colour_block(tmp_path):
    _, _, defs = run(tmp_path, show())
    bar = defs["BlinderKitten-LED-Wall-3px.qxf"]
    assert bar.find("f:Type", NS).text == "LED Bar (Beams)"
    heads = [[int(c.text) for c in h] for h in bar.findall("f:Mode/f:Head", NS)]
    assert heads == [list(range(9, 15)), list(range(15, 21)), list(range(21, 27))]
    assert bar.find("f:Physical/f:Layout", NS).get("Width") == "3"


def test_channels_keep_bk_order_and_presets(tmp_path):
    _, _, defs = run(tmp_path, show())
    par = defs["BlinderKitten-PAR-Generic.qxf"]
    presets = [c.get("Preset") for c in par.findall("f:Channel", NS)]
    assert presets == ["IntensityMasterDimmer", "IntensityRed", "IntensityGreen", "IntensityBlue", None]
    strobe = par.findall("f:Channel", NS)[4]
    assert strobe.find("f:Capability", NS).get("Preset") == "ShutterOpen"
    assert par.find("f:Type", NS).text == "Color Changer"


def test_16bit_channel_takes_two_dmx_channels(tmp_path):
    _, _, defs = run(tmp_path, show())
    head = defs["BlinderKitten-Beam-230.qxf"]
    assert [c.get("Preset") for c in head.findall("f:Channel", NS)][:3] == \
        ["PositionPan", "PositionPanFine", "PositionTilt"]
    assert len(head.findall("f:Mode/f:Channel", NS)) == 4
    assert head.find("f:Type", NS).text == "Moving Head"


def test_workspace_patch_matches_bk(tmp_path):
    _, ws, _ = run(tmp_path, show())
    fx = {int(f.find("w:ID", NS).text): (int(f.find("w:Universe", NS).text), int(f.find("w:Address", NS).text),
                                         int(f.find("w:Channels", NS).text))
          for f in ws.findall("w:Engine/w:Fixture", NS)}
    assert fx == {60: (0, 407, 5), 21: (0, 343, 4), 80: (1, 120, 27)}
    unis = ws.findall("w:Engine/w:InputOutputMap/w:Universe", NS)
    assert [(u.get("Name"), u.get("Passthrough")) for u in unis] == [("HLAVNE SVETLA", "True"), ("LED BAR 1-4", "True")]
    params = [u.find("w:Input/w:PluginParameters", NS).attrib for u in unis]
    assert [p["universe"] for p in params] == ["1", "2"] and all(p["multicast"] == "0" for p in params)
    assert {i.get("ID") for i in ws.findall("w:Engine/w:Monitor/w:FxItem", NS)} == {"60", "21", "80"}


def test_bk_copy_passes_each_universe_to_its_sacn_interface(tmp_path):
    d, _, _ = run(tmp_path, show())
    main = iface(d, "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"]
    assert [(t["controlAddress"], t["value"]) for t in main] == \
        [("/outputUniverse", "/interfaces/artnet221Uni0"), ("/outputUniverse1", "/interfaces/qlc1")]
    assert iface(d, "LED BAR 1-4")["containers"]["pass_through"]["parameters"][0]["value"] == "/interfaces/qlc2"
    assert "parameters" not in iface(d, "artnet 221 uni 0")["containers"]["pass_through"]
    sacn = {p["controlAddress"]: p["value"] for p in iface(d, "qlc2")["containers"]["sACN"]["parameters"]}
    assert sacn == {"/universe": 2, "/multicast": False, "/remoteHost": "127.0.0.1", "/remotePort": 5568}
    assert iface(d, "qlc1")["parameters"][1]["value"] == "sACN"


def test_a_second_copy_has_its_own_name(tmp_path):
    """BlinderKitten keeps only the last of two pass-throughs with the same nice name (#59)."""
    d, _, _ = run(tmp_path, show())
    main = iface(d, "HLAVNE SVETLA")["containers"]["pass_through"]["parameters"]
    assert [t["niceName"] for t in main] == ["Output Universe", "Output Universe 1"]


def test_rerun_does_not_duplicate(tmp_path):
    d, _, _ = run(tmp_path, show())
    d2, _, _ = run(tmp_path, d)
    assert [i["niceName"] for i in d2["interfaces"]["items"]] == [i["niceName"] for i in d["interfaces"]["items"]]
    assert iface(d2, "HLAVNE SVETLA")["containers"]["pass_through"] == iface(d, "HLAVNE SVETLA")["containers"]["pass_through"]


def test_unknown_interface_fails(tmp_path):
    d = show()
    d["fixture"]["items"].append(fixture(5, "X", "/par_Generic_", "/nowhere", 1))
    with pytest.raises(SystemExit, match="unknown DMX interfaces"):
        run(tmp_path, d)


def group(gid, name, first, last):
    sel = {"parameters": [{"value": first, "controlAddress": "/id"}, {"value": True, "controlAddress": "/thru"},
                          {"value": last, "controlAddress": "/lastID"}]}
    return {"niceName": f"{gid} - {name}", "containers": {"selections": {"items": [sel]}}}


def rigged_show():
    d = show()
    d["fixture"]["items"].append(fixture(61, "PAR 2", "/par_Generic_", "/hlavneSVETLA", 416))
    d["group"] = {"items": [group(7, "PARKY vzadu", 60, 60), group(13, "LED BAR", 80, 80),
                            group(6, "Beam SNV", 21, 21), group(21, "ALL", 1, 1000)]}
    return d


def test_only_the_owners_lights_are_shown(tmp_path):
    _, ws, _ = run(tmp_path, rigged_show())
    ids = {int(f.find("w:ID", NS).text) for f in ws.findall("w:Engine/w:Fixture", NS)}
    assert ids == {60, 21, 80}  # PAR 2 is in no shown group
    assert {i.get("ID") for i in ws.findall("w:Engine/w:Monitor/w:FxItem", NS)} == {"60", "21", "80"}


def test_fixtures_have_the_shehds_size(tmp_path):
    _, _, defs = run(tmp_path, show())

    def dims(name):
        d = defs[name].find("f:Physical/f:Dimensions", NS)
        return int(d.get("Width")), int(d.get("Height")), int(d.get("Depth"))

    assert dims("BlinderKitten-LED-Wall-3px.qxf") == (980, 82, 88)  # 1 m LED bar
    assert dims("BlinderKitten-PAR-Generic.qxf") == (200, 265, 115)  # flat PAR
    assert dims("BlinderKitten-Beam-230.qxf") == (343, 537, 239)  # 230 W beam head
