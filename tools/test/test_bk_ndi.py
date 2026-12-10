import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bk_ndi


def show():
    btn = {"parameters": [{"value": 1, "controlAddress": "/pageNumber"}, {"value": 1, "controlAddress": "/colNumber"},
                          {"value": 1, "controlAddress": "/rowNumber"}], "type": "VirtualButton"}
    plan = {"parameters": [{"value": 1, "controlAddress": "/id"}], "type": "Layout"}
    return {"2dPlans": {"items": [plan]}, "stamp": {"viewOffset": [0, 0]}, "virtualButton": {"items": [btn]}}


def params(item):
    return {p["controlAddress"]: p["value"] for p in item["parameters"]}


def test_adds_layout_two_stamps_and_two_buttons_keeping_the_rest():
    before = show()
    d = bk_ndi.add_ndi(copy.deepcopy(before))
    assert d["2dPlans"]["items"][0] == before["2dPlans"]["items"][0]
    assert d["virtualButton"]["items"][0] == before["virtualButton"]["items"][0]
    lay = params(d["2dPlans"]["items"][1])
    assert lay["/id"] == 2
    stamps = [params(s) for s in d["stamp"]["items"]]
    assert [(s["/id"], s["/averageColour"], s["/soloPool"], s["/layoutID"]) for s in stamps] == \
        [(1, False, 1, 2), (2, True, 1, 2)]
    assert all(s["/ndiSource"] == "SONGS-SNV (Arena - BG)" for s in stamps)  # Resolume names NDI outputs "<HOST> (Arena - <screen>)"
    btns = [params(b) for b in d["virtualButton"]["items"][1:]]
    assert [(b["/pageNumber"], b["/colNumber"], b["/rowNumber"]) for b in btns] == [(1, 5, 1), (1, 5, 2)]
    acts = [b["containers"]["genericActions"]["items"][0] for b in d["virtualButton"]["items"][1:]]
    assert [(a["type"], params(a)["/stampID"]) for a in acts] == [("Stamp Toggle", 1), ("Stamp Toggle", 2)]


def test_bars_spread_their_pixels_pars_do_not():
    paths = bk_ndi.add_ndi(show())["2dPlans"]["items"][1]["containers"]["paths"]["items"]
    sel = {path["niceName"]: (params(path)["/spreadSubfixts"],
                              params(path["containers"]["selections"]["items"][0])["/id"],
                              params(path["containers"]["selections"]["items"][0])["/lastID"]) for path in paths}
    assert sel == {"LED bary": (True, 80, 84), "Parky": (False, 64, 71)}


def test_colour_follows_the_pixel_and_white_is_pulled_to_zero():
    st = bk_ndi.add_ndi(show())["stamp"]["items"][0]
    maps = {m["niceName"]: params(m) for m in st["containers"]["pixelMappings"]["items"]}
    assert maps["Red"]["/pixelValue"] == "Red" and maps["Red"]["/outputRange"] == [0.0, 1.0]
    assert "Intensity" not in maps  # owner 2026-12-10: NDI only colours, intensity stays on the faders
    assert maps["White"]["/baseValue"] == 0.0 and maps["White"]["/outputRange"] == [0.0, 0.0]
    assert all(m["/stampMode"] == "Attracted" for m in maps.values())


def test_refuses_to_overwrite():
    d = bk_ndi.add_ndi(show())
    with pytest.raises(SystemExit):
        bk_ndi.add_ndi(d)
    busy = show()
    busy["virtualButton"]["items"][0]["parameters"][1]["value"] = 5
    with pytest.raises(SystemExit):
        bk_ndi.add_ndi(busy)


def test_source_name_can_be_given():
    d = bk_ndi.add_ndi(show(), "OTHER (X)")
    assert params(d["stamp"]["items"][1])["/ndiSource"] == "OTHER (X)"


def test_buttons_show_the_stamp_name():
    # a Generic Actions button has no text of its own: on songs-snv both cells were blank (v5)
    btns = [params(b) for b in bk_ndi.add_ndi(show())["virtualButton"]["items"][1:]]
    assert [b["/customText"] for b in btns] == ["NDI pixel", "NDI priemer"]
