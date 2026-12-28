"""Tests of bk_scenes.py (#49) over real HTTP; only BK itself is played by FakeBk (the real one: bk_regress.py live)."""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bk_mcp
import bk_scenes as b


def command(group, **values):
    return {"containers": {
        "selections": {"items": [{"parameters": [{"controlAddress": "/targetType", "value": "Group"},
                                                 {"controlAddress": "/id", "value": group}]}]},
        "values": {"items": [{"parameters": [{"controlAddress": "/channelType", "value": f"/color/channelTypes/{c}"},
                                             {"controlAddress": "/value", "value": v}]} for c, v in values.items()]}}}


def cue(number, name, text, *commands):
    return {"id": float(number), "name": name, "text": text,
            "data": {"containers": {"commands": {"items": list(commands)}}}}


class FakeBk:
    def __init__(self):
        self.cues = [cue(1, "modra", "scene-01", command(21, blue=1), command(10, green=0.5, blue=0.5)),
                     cue(2, "jantarova", "scene-06", command(21, red=1, amber=1), command(10, uv=1)),
                     cue(3, "kopia", "scene-01"), cue(4, "nova", "")]
        self.running, self.go_at, self.locked, self.started = 1.0, 100.0, False, []
        self.up, self.session, self.sessions = True, 0, 0

    def connect(self):
        if not self.up:
            raise ConnectionRefusedError("refused")
        self.sessions += 1
        return Session(self, self.session)

    def go(self, number):
        self.running, self.go_at = number, self.go_at + 1


class Session:
    def __init__(self, bk, number):
        self.bk, self.number = bk, number

    def call(self, tool, a):
        if not self.bk.up:
            raise ConnectionRefusedError("refused")
        if self.number != self.bk.session:
            raise bk_mcp.McpError("HTTP 404: unknown session")
        if tool == "bk_go_cue":
            assert a["cuelist"] == b.SCENES
            self.bk.go(a["cue"])
            self.bk.started.append((a["cue"], a["fade"]))
        elif a["cuelist"] == b.LOCK:
            return {"on": self.bk.locked, "cue": None, "goAt": 0, "goAgo": 0, "cues": []}
        cues = [{k: v for k, v in c.items() if k != "data" or a.get("content")} for c in self.bk.cues]
        return {"on": self.bk.running is not None, "cue": self.bk.running, "goAt": self.bk.go_at, "goAgo": 5.0,
                "cues": cues}


@pytest.fixture
def bk():
    return FakeBk()


@pytest.fixture
def ask(bk):
    server = b.Server(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = b.handler(b.Scenes(b.Bk(bk.connect), wall=lambda: 1_000_000.0), port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(path, body=None, **headers):
        data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield ask
    server.shutdown()
    server.server_close()


def test_list_has_the_marked_scenes_with_their_colours(ask):
    status, body = ask("/api/scenes")
    assert status == 200
    assert body["scenes"] == [
        {"id": "scene-01", "name": "modra", "base": [0, 0, 1], "effect": [0, 1, 1]},
        {"id": "scene-06", "name": "jantarova", "base": [1, 0.25, 0], "effect": [0.5, 0, 1]}]


def test_start_goes_by_the_id_with_the_given_fade(ask, bk):
    assert ask("/api/scene", {"id": "scene-06", "fade_s": 2.5}) == (200, {"taken": True})
    assert bk.started == [(2.0, 2.5)]


def test_the_id_follows_a_scene_that_was_sorted_and_renamed(ask, bk):
    bk.cues[1].update(id=7.5, name="ina")
    ask("/api/scene", {"id": "scene-06", "fade_s": 0})
    assert bk.started == [(7.5, 0)]


def test_state_tells_wall_songs_from_a_hand(ask, bk):
    ask("/api/scene", {"id": "scene-06", "fade_s": 1})
    want = {"id": "scene-06", "name": "jantarova", "by": "wall-songs", "since": "1970-01-12T13:46:35.000+00:00",
            "enabled": True}
    assert ask("/api/scene") == (200, want)
    bk.go(2.0)  # the operator presses the same scene
    assert ask("/api/scene")[1]["by"] == "hand"
    bk.go(4.0)
    assert ask("/api/scene")[1] == {**want, "id": None, "name": "nova", "by": "hand"}
    bk.running = None
    assert ask("/api/scene")[1] == {"id": None, "name": None, "by": None, "since": None, "enabled": True}


def test_locked_by_the_operators(ask, bk):
    bk.locked = True
    assert ask("/api/scene", {"id": "scene-06", "fade_s": 1})[1] == {"taken": False, "reason": "off"}
    assert ask("/api/scene")[1]["enabled"] is False
    assert bk.started == []


def test_unknown_scene(ask, bk):
    assert ask("/api/scene", {"id": "scene-99", "fade_s": 1})[1] == {"taken": False, "reason": "unknown scene"}
    assert bk.started == []


@pytest.mark.parametrize("body", [b"", b"{", [], {}, {"id": "scene-06"}, {"id": 6, "fade_s": 1},
                                  {"id": "scene-06", "fade_s": True}, {"id": "scene-06", "fade_s": "2"},
                                  {"id": "scene-06", "fade_s": -1}, {"id": "scene-06", "fade_s": 10.1},
                                  b'{"id": "scene-06", "fade_s": NaN}', b"x" * 5000])
def test_bad_orders_start_nothing(ask, bk, body):
    assert ask("/api/scene", body)[0] == 400
    assert bk.started == []


def test_bk_closed_and_started_again(ask, bk):
    ask("/api/scene")
    bk.up = False
    order = {"id": "scene-06", "fade_s": 1}
    assert ask("/api/scene", order) == (200, {"taken": False, "reason": "blinderkitten not ready"})
    assert ask("/api/scene") == (503, {"error": "blinderkitten not ready"})
    assert ask("/api/scenes")[0] == 503
    bk.up, bk.session = True, 1
    assert bk.started == []  # nothing is done later
    assert ask("/api/scene", order)[1] == {"taken": True}


def test_a_restarted_bk_costs_no_order(ask, bk):
    ask("/api/scene")
    bk.session = 1  # BK was restarted between two songs and does not know the session
    assert ask("/api/scene", {"id": "scene-06", "fade_s": 1})[1] == {"taken": True}
    assert bk.started == [(2.0, 1)]


def test_web_pages_are_refused(ask, bk):
    order = {"id": "scene-06", "fade_s": 1}
    assert ask("/api/scene", order, Origin="https://example.com")[0] == 403
    assert ask("/api/scene", order, Host="example.com")[0] == 403
    assert ask("/api/scenes", Host="example.com:42011")[0] == 403
    assert bk.started == []


def test_other_addresses(ask):
    assert ask("/api/lights")[0] == 404
    assert ask("/api/scenes", {"id": "scene-06", "fade_s": 1})[0] == 404
