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


def effect_link(e):
    return [q for q in e["parameters"] if q.get("controlMode") == 2]


def test_led_effects_add_over_cue_colour(tmp_path):
    """Like the show's LED effects: intensity only, Relative, master on the effect size."""
    out = run(tmp_path, show(master=0.25))
    for fx_id in (202, 203, 204, 205, 206, 211):
        e = effect(out, fx_id)
        links = effect_link(e)
        assert len(links) == 1, fx_id
        assert links[0]["controlAddress"] == "/size"
        assert links[0]["reference"]["value"] == fx.LED_MASTER
        assert links[0]["value"] == 0.25
        assert [fx.val(prm, "/channelType") for prm in params(e)] == [fx.INT], fx_id
        assert fx.val(params(e)[0], "/effectMode") == "Relative"
        assert fx.val(params(e)[0], "/size") == 2.0


def test_duha_links_only_its_intensity(tmp_path):
    out = run(tmp_path, show(master=0.25))
    e = effect(out, 201)
    assert effect_link(e) == []
    links = linked(e)
    assert len(links) == 1 and links[0]["value"] == 0.25
    owner = next(prm for prm in params(e) if links[0] in prm["parameters"])
    assert fx.val(owner, "/channelType") == fx.INT
    assert fx.val(owner, "/effectMode") == "Relative"


def test_par_and_beam_effects_ignore_led_master(tmp_path):
    out = run(tmp_path, show())
    for fx_id in (207, 208, 209, 210):
        assert linked(effect(out, fx_id)) == [] and effect_link(effect(out, fx_id)) == [], fx_id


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


def vbutton(page, row, col, target_type=None, target=None):
    ps = [fx.p("/pageNumber", page), fx.p("/rowNumber", row), fx.p("/colNumber", col)]
    if target_type:
        ps += [fx.p("/targetType", target_type), fx.p("/targetID", target)]
    return {"parameters": ps, "type": "VirtualButton"}


def test_buttons_move_to_page1_layout(tmp_path):
    d = show()
    foreign = vbutton(1, 1, 1, "Effect", 2)
    d["virtualButton"]["items"] = [foreign, vbutton(3, 1, 1, "Effect", 201)]
    out = run(tmp_path, d)
    cells = {(fx.val(b, "/pageNumber"), fx.val(b, "/rowNumber"), fx.val(b, "/colNumber")): fx.val(b, "/targetID")
             for b in out["virtualButton"]["items"]}
    assert cells[(1, 1, 1)] == 2
    assert (3, 1, 1) not in cells
    for fx_id, (r, c) in fx.LAYOUT.items():
        assert cells[(1, r, c)] == fx_id
    assert len(cells) == len(fx.PACK) + 1


def test_occupied_cell_fails(tmp_path):
    d = show()
    r, c = fx.LAYOUT[201]
    d["virtualButton"]["items"] = [vbutton(1, r, c, None, 59)]
    with pytest.raises(SystemExit, match="foreign button"):
        run(tmp_path, d)


def test_led_master_fader_does_not_start_the_led_effects(tmp_path):
    # their /size follows the "Sila led" master: with BK's default Auto Start / Stop the fader
    # leaving 0 started all six at once (owner, songs-snv 2026-12-10)
    d = run(tmp_path, show())
    for fx_id in fx.LED_FX:
        assert fx.val(effect(d, fx_id), "/autoStart_Stop") is False
