"""Unit tests for bk_claude_fx.py on a minimal synthetic showfile."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bk_claude_fx as fx


def show(master=0.1, tempo=True):
    mappings = []
    if tempo:
        mappings.append({"niceName": "tempo", "type": "BaseItem", "containers": {"actions": {"items": [
            {"parameters": [fx.p("/firstID", 41), fx.p("/lastID", 60)], "niceName": "FX", "type": "FX"}]}}})
    return {
        "multiplicators": {"items": [{"parameters": [{"value": master, "controlAddress": "/multValue"}],
                                      "niceName": "led bary", "type": "Multiplicator"}]},
        "interfaces": {"items": [{"niceName": "APC mini", "containers": {"mappings": {"items": mappings}}}]},
        "group": {"items": []},
        "effect": {"items": []},
        "virtualButton": {"items": []},
    }


def run(tmp_path, d):
    src, dst = tmp_path / "in.olga", tmp_path / "out.olga"
    src.write_text(json.dumps(d), encoding="utf-8")
    fx.main(str(src), str(dst))
    return json.loads(dst.read_text(encoding="utf-8"))


def effect(d, fx_id):
    return next(e for e in d["effect"]["items"] if fx.val(e, "/id") == fx_id)


def params(e):
    return [prm for r in e["containers"]["curves"]["items"] for prm in r["containers"]["parameters"]["items"]]


def linked(e):
    return [q for prm in params(e) for q in prm["parameters"] if q.get("controlMode") == 2]


def test_led_intensity_follows_master(tmp_path):
    out = run(tmp_path, show(master=0.25))
    for fx_id in (201, 202, 203, 204, 205, 206, 211):
        links = linked(effect(out, fx_id))
        assert len(links) == 1, fx_id
        assert links[0]["reference"]["value"] == fx.LED_MASTER
        assert links[0]["value"] == 0.25
        owner = next(prm for prm in params(effect(out, fx_id)) if links[0] in prm["parameters"])
        assert fx.val(owner, "/channelType") == fx.INT
    for fx_id in (207, 208, 209, 210):
        assert linked(effect(out, fx_id)) == [], fx_id


def test_colour_curves_not_scaled(tmp_path):
    out = run(tmp_path, show())
    for prm in params(effect(out, 201)):
        if fx.val(prm, "/channelType") in (fx.R, fx.G, fx.B):
            assert fx.val(prm, "/size") == 1.0


def test_buttons_have_no_custom_colour(tmp_path):
    out = run(tmp_path, show())
    assert len(out["virtualButton"]["items"]) == len(fx.PACK)
    for b in out["virtualButton"]["items"]:
        assert fx.val(b, "/useCustomColor") is None
        assert fx.val(b, "/customColor") is None


def test_tempo_taps_pack_once(tmp_path):
    out = run(tmp_path, show())
    again = run(tmp_path, out)
    actions = again["interfaces"]["items"][0]["containers"]["mappings"]["items"][0]["containers"]["actions"]["items"]
    ranges = [(fx.val(a, "/firstID"), fx.val(a, "/lastID")) for a in actions]
    assert ranges == [(41, 60), (201, 211)]
    for fx_id in fx.FX_IDS:
        assert fx.val(effect(again, fx_id), "/beatByCycles") == float(fx.BEATS[fx_id])


def test_missing_master_fails(tmp_path):
    d = show()
    d["multiplicators"]["items"] = []
    with pytest.raises(SystemExit, match="led"):
        run(tmp_path, d)


def test_missing_tempo_mapping_fails(tmp_path):
    with pytest.raises(SystemExit, match="tempo"):
        run(tmp_path, show(tempo=False))
