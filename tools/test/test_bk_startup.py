import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import bk_startup
import startup_frames


def show():
    cl = [{"niceName": "10 - DEFAULT", "parameters": [{"value": 10, "controlAddress": "/id"}]}]
    return {"projectSettings": {"containers": {"genericProjectSettings": {
        "parameters": [{"value": 2, "controlAddress": "/multiThread", "enabled": False}]}}},
        "cuelist": {"items": cl}}


def gen(d):
    return d["projectSettings"]["containers"]["genericProjectSettings"]["parameters"]


def test_sets_the_startup_cuelist_and_keeps_other_settings():
    d = bk_startup.set_startup(show(), 10)
    assert {"value": 10, "hexMode": False, "controlAddress": "/startupCuelistID"} in gen(d)
    assert any(p["controlAddress"] == "/multiThread" for p in gen(d))


def test_setting_twice_keeps_one_entry_and_zero_removes_it():
    d = bk_startup.set_startup(bk_startup.set_startup(show(), 10), 10)
    assert [p["controlAddress"] for p in gen(d)].count("/startupCuelistID") == 1
    d = bk_startup.set_startup(d, 0)
    assert all(p["controlAddress"] != "/startupCuelistID" for p in gen(d))


def test_unknown_cuelist_is_refused():
    with pytest.raises(SystemExit):
        bk_startup.set_startup(show(), 99)


def test_show_without_project_settings(tmp_path):
    d = show()
    del d["projectSettings"]
    src, dst = tmp_path / "a.olga", tmp_path / "b.olga"
    src.write_text(json.dumps(d), encoding="utf-8")
    subprocess.run([sys.executable, os.path.join(HERE, "..", "bk_startup.py"), str(src), str(dst), "10"],
                   check=True)
    assert {"value": 10, "hexMode": False, "controlAddress": "/startupCuelistID"} in \
        gen(json.loads(dst.read_text(encoding="utf-8")))


def test_frames_summary_flags_a_black_blink():
    lit, zero = bytes([255] + [0] * 511), bytes(512)
    assert startup_frames.summary([zero, zero, lit])["blink"] is True
    assert startup_frames.summary([lit, lit])["blink"] is False
    assert startup_frames.summary([zero])["blink"] is True
    assert startup_frames.summary([])["blink"] is True
    assert startup_frames.summary([lit, zero])["zero_before_lit"] == 0
