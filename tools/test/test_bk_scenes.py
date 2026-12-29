"""Tests of bk_scenes.py (#49) over real HTTP; only BK itself is played by FakeBk (the real one: bk_regress.py live)."""
import json
import sys
import threading
import time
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
        self.up, self.session, self.sessions, self.run = True, 0, 0, 7
        self.slow = 0       # seconds a reading takes
        self.has_lock, self.lock_text = True, b.LOCK_TEXT
        self.key = 0
        self.bpm, self.changes, self.given, self.knows_tempo = None, 0, [], True
        self.tempo_breaks = False

    def tap(self, bpm):
        self.bpm, self.changes = bpm, self.changes + 1

    def connect(self):
        if not self.up:
            raise ConnectionRefusedError("refused")
        self.sessions += 1
        return Session(self, self.session, self.key)

    def reach(self):
        if not self.up:
            raise ConnectionRefusedError("refused")

    def restart(self):
        """a new process: old sessions, running cuelists and the lock are gone"""
        self.session, self.run, self.running, self.locked, self.up = self.session + 1, self.run + 1, 1.0, False, True
        self.bpm, self.changes = None, 0

    def go(self, number):
        self.running, self.go_at = number, self.go_at + 1


class Session:
    def __init__(self, bk, number, key):
        self.bk, self.number, self.key = bk, number, key

    def call(self, tool, a):
        if not self.bk.up:
            time.sleep(self.bk.slow)  # Windows is slow to refuse
            raise ConnectionRefusedError("refused")
        if self.key != self.bk.key or self.number != self.bk.session:
            error = bk_mcp.McpError("refused")
            error.status = 401 if self.key != self.bk.key else 404
            raise error
        time.sleep(self.bk.slow)
        if tool == "bk_tempo":
            if not self.bk.knows_tempo:
                raise bk_mcp.McpError("Unknown tool: bk_tempo")
            if self.bk.tempo_breaks:
                raise TimeoutError("timed out")
            if "bpm" in a:
                assert 0 < a["within"] <= b.START_WITHIN_S
                self.bk.tap(a["bpm"])
                self.bk.given.append(a)
            return {"bpm": self.bk.bpm, "changes": self.bk.changes, "run": self.bk.run}
        if a["cuelist"] == b.LOCK and not self.bk.has_lock:
            raise bk_mcp.McpError("bk_cues: No cuelist 13")
        if a["cuelist"] == b.LOCK:
            if tool == "bk_go_cue":
                assert a["cue"] == 1.0
                self.bk.locked = True
            return {"on": self.bk.locked, "cue": None, "goAt": 0, "goAgo": 0, "run": self.bk.run,
                    "cues": [{"id": 1.0, "name": "zamok", "text": self.bk.lock_text}]}
        if tool == "bk_go_cue":
            assert 0 < a["within"] <= b.START_WITHIN_S
            self.bk.go(a["cue"])
            self.bk.started.append((a["cue"], a["fade"]))
        cues = [{k: v for k, v in c.items() if k != "data" or a.get("content")} for c in self.bk.cues]
        return {"on": self.bk.running is not None, "cue": self.bk.running, "goAt": self.bk.go_at, "goAgo": 5.0,
                "run": self.bk.run, "cues": cues}


@pytest.fixture
def bk():
    return FakeBk()


@pytest.fixture
def serve(bk):
    servers = []

    def serve(memory=None):
        """the service as main() builds it -> ask(path, body, headers)"""
        server = b.Server(("127.0.0.1", 0), None)
        port = server.server_address[1]
        scenes = b.Scenes(b.Bk(bk.connect, bk.reach), memory, wall=lambda: 1_000_000.0)
        server.RequestHandlerClass = b.handler(scenes, port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)

        def ask(path, body=None, **headers):
            data = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, headers)
            try:
                with urllib.request.urlopen(request, timeout=5) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e)
        ask.scenes = scenes
        return ask
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def ask(serve):
    return serve()


ORDER = {"id": "scene-06", "fade_s": 1}
NOT_READY = {"taken": False, "reason": "blinderkitten not ready"}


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
            "enabled": True, "tempo": None}
    assert ask("/api/scene") == (200, want)
    bk.go(2.0)  # the operator presses the same scene
    assert ask("/api/scene")[1]["by"] == "hand"
    bk.go(4.0)
    assert ask("/api/scene")[1] == {**want, "id": None, "name": "nova", "by": "hand"}
    bk.running = None
    assert ask("/api/scene")[1] == {"id": None, "name": None, "by": None, "since": None, "enabled": True,
                                   "tempo": None}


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
    assert ask("/api/scene", ORDER) == (200, NOT_READY)
    assert ask("/api/scene") == (503, {"error": "blinderkitten not ready"})
    assert ask("/api/scenes")[0] == 503
    bk.restart()
    assert bk.started == []  # nothing is done later
    assert ask("/api/scene", ORDER)[1] == {"taken": True}


def test_a_restarted_bk_costs_no_order(ask, bk):
    ask("/api/scene")
    bk.restart()  # between two songs
    assert ask("/api/scene", ORDER)[1] == {"taken": True}
    assert bk.started == [(2.0, 1)]


def test_a_start_that_would_come_late_is_refused(ask, bk):
    bk.slow = b.START_WITHIN_S * 0.6  # two readings take longer than a start may wait
    assert ask("/api/scene", ORDER)[1] == NOT_READY
    assert bk.started == []


def test_a_start_does_not_queue_behind_readers(ask, bk):
    bk.slow = 1.0
    reader = threading.Thread(target=ask, args=("/api/scenes",))
    reader.start()
    time.sleep(0.2)
    begun = time.monotonic()
    assert ask("/api/scene", ORDER)[1] == NOT_READY
    assert time.monotonic() - begun < b.START_WITHIN_S + 0.3
    reader.join()
    assert bk.started == []


def test_another_show_does_not_use_up_the_sessions_of_bk(ask, bk):
    bk.has_lock = False
    for _ in range(5):
        assert ask("/api/scene", ORDER)[1] == NOT_READY
    assert (bk.sessions, bk.started) == (1, [])
    bk.has_lock = True
    assert ask("/api/scene", ORDER)[1] == {"taken": True}


def test_the_lock_holds_over_a_restart_of_bk_until_the_operators_release_it(ask, bk):
    bk.locked = True
    ask.scenes.watch()
    bk.restart()
    assert ask("/api/scene", ORDER)[1] == {"taken": False, "reason": "off"}
    assert bk.locked  # the button on the desk is lit again
    bk.locked = False
    assert ask("/api/scene", ORDER)[1] == {"taken": True}
    bk.restart()
    assert ask("/api/scene")[1]["enabled"] is True and not bk.locked


def test_a_restarted_service_remembers(serve, bk, tmp_path):
    path = str(tmp_path / "state.json")
    first = serve(b.Memory(path))
    first("/api/scene", ORDER)
    bk.locked = True
    first.scenes.watch()
    second = serve(b.Memory(path))
    assert second("/api/scene")[1]["by"] == "wall-songs"
    bk.restart()
    assert serve(b.Memory(path))("/api/scene")[1]["enabled"] is False


def test_a_replaced_key_is_read_again(ask, bk):
    ask("/api/scene")
    bk.key = 1
    assert ask("/api/scene", ORDER)[1] == {"taken": True}


def test_the_lock_of_another_show_is_never_started(ask, bk):
    bk.locked = True
    ask.scenes.watch()
    bk.restart()
    bk.lock_text = "Predohra"  # cuelist 13 of that show is something else
    assert ask("/api/scene", ORDER)[1] == NOT_READY
    assert not bk.locked and bk.started == []


def test_a_memory_that_cannot_be_written_costs_no_start_and_is_written_later(serve, bk, tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    ask = serve(b.Memory(str(path)))

    def held(*_):
        raise PermissionError("held by a virus scanner")
    with monkeypatch.context() as m:
        m.setattr(b.os, "replace", held)
        assert ask("/api/scene", ORDER)[1] == {"taken": True}
        assert ask("/api/scene")[1]["by"] == "wall-songs"
    assert not path.exists()
    ask.scenes.watch()
    assert json.loads(path.read_text())["ours"] == [bk.run, bk.go_at]


def test_a_broken_memory_does_not_stop_the_service(tmp_path):
    (tmp_path / "state.json").write_text("{")
    assert b.Memory(str(tmp_path / "state.json")).data["locked"] is False


def test_a_doubled_id_is_reported_once(ask, caplog):
    ask("/api/scenes")
    ask("/api/scene")
    assert [r.getMessage() for r in caplog.records].count(
        "scene-01 stands in more than one cue, the first one counts") == 1


def test_web_pages_are_refused(ask, bk):
    order = {"id": "scene-06", "fade_s": 1}
    assert ask("/api/scene", order, Origin="https://example.com")[0] == 403
    assert ask("/api/scene", order, Host="example.com")[0] == 403
    assert ask("/api/scenes", Host="example.com:42011")[0] == 403
    assert bk.started == []


def test_other_addresses(ask):
    assert ask("/api/lights")[0] == 404
    assert ask("/api/scenes", {"id": "scene-06", "fade_s": 1})[0] == 404


def test_a_closed_bk_is_known_at_once_and_logged_once(monkeypatch, tmp_path, caplog):
    """Windows takes 2 s to refuse a closed port; wall-songs had given up by then (trial of 28.12.2026)."""
    asked = []

    def slow(address, timeout=None, *_, **__):
        asked.append((address, timeout))
        raise TimeoutError("timed out")
    monkeypatch.setattr("socket.create_connection", slow)
    token = tmp_path / "claude.token"
    token.write_text("key")
    monkeypatch.setattr(b.bk_mcp, "default_token_file", lambda: str(token))
    caplog.set_level("INFO")
    scenes = b.Scenes(b.Bk())
    for _ in range(3):
        with pytest.raises(b.NotReady):
            scenes.start(ORDER)
    assert all(timeout <= 0.3 for _, timeout in asked)
    assert len([r for r in caplog.records if "is not ready" in r.getMessage()]) == 1


def test_another_reason_is_logged_too_and_the_same_one_once(ask, bk, caplog):
    bk.up = False
    ask("/api/scene")
    bk.has_lock = False
    bk.restart()  # opened with another show
    for _ in range(2):
        ask.scenes.failed = (0, ask.scenes.failed[1])  # a second later
        assert ask("/api/scenes")[0] == 503
        ask("/api/scene", ORDER)
    said = [r.getMessage() for r in caplog.records if "is not ready" in r.getMessage()]
    assert len(said) == 2 and "refused" in said[0] and "No cuelist 13" in said[1]


def test_a_bk_closed_under_an_open_session_is_not_asked(ask, bk):
    ask("/api/scene")
    bk.slow, bk.up = 2, False
    begun = time.monotonic()
    assert ask("/api/scene", ORDER)[1] == NOT_READY
    assert time.monotonic() - begun < 0.5


def test_bk_that_answers_again_is_logged(ask, bk, caplog):
    caplog.set_level("INFO")
    bk.up = False
    ask("/api/scene")
    bk.restart()
    ask("/api/scene", ORDER)
    assert "BK answers again" in caplog.text


TEMPO = {"bpm": 128.0, "beat_in_s": 0.31}


def test_a_tempo_goes_to_what_the_tap_button_taps(ask, bk):
    assert ask("/api/tempo", TEMPO) == (200, {"taken": True})
    given = bk.given[0]
    assert given["bpm"] == 128 and 0.2 < given["beatIn"] <= 0.31  # less by the time it took to get there
    assert (given["effects"][0], given["effects"][-1]) == (31, 66)
    assert (given["cuelists"][0], given["cuelists"][-1]) == (41, 80)
    assert bk.started == []


def test_a_tempo_without_the_beat(ask, bk):
    assert ask("/api/tempo", {"bpm": 90})[1] == {"taken": True}
    assert ask("/api/tempo", {"bpm": 90, "beat_in_s": None})[1] == {"taken": True}
    assert all("beatIn" not in g for g in bk.given)


def test_the_state_tells_whose_tempo_it_is(ask, bk):
    ask("/api/tempo", TEMPO)
    assert ask("/api/scene")[1]["tempo"] == {"bpm": 128, "by": "wall-songs"}
    bk.tap(126.4321)
    assert ask("/api/scene")[1]["tempo"] == {"bpm": 126.43, "by": "hand"}
    ask("/api/tempo", TEMPO)  # the next song
    assert ask("/api/scene")[1]["tempo"]["by"] == "wall-songs"
    bk.restart()
    assert ask("/api/scene")[1]["tempo"] is None


def test_the_lock_holds_for_the_tempo(ask, bk):
    bk.locked = True
    assert ask("/api/tempo", TEMPO)[1] == {"taken": False, "reason": "off"}
    assert bk.given == []


@pytest.mark.parametrize("body", [b"", [], {}, {"bpm": "128"}, {"bpm": True}, {"bpm": 29}, {"bpm": 301},
                                  b'{"bpm": NaN}', {"bpm": 128, "beat_in_s": -0.1}, {"bpm": 128, "beat_in_s": 11},
                                  {"bpm": 128, "beat_in_s": "0"}, {"bpm": 10 ** 400}])
def test_bad_tempos_change_nothing(ask, bk, body):
    assert ask("/api/tempo", body)[0] == 400
    assert bk.given == []


def test_a_tempo_for_a_closed_or_slow_bk_is_forgotten(ask, bk):
    bk.up = False
    assert ask("/api/tempo", TEMPO) == (200, NOT_READY)
    bk.restart()
    bk.slow = b.START_WITHIN_S * 1.1
    assert ask("/api/tempo", TEMPO)[1] == NOT_READY
    assert bk.given == []


def test_an_older_bk_keeps_its_scenes(ask, bk):
    bk.knows_tempo = False
    assert ask("/api/tempo", TEMPO)[1] == NOT_READY
    assert ask("/api/scenes")[0] == 200  # it answers, so nobody has to wait for it
    assert ask("/api/scene", ORDER)[1] == {"taken": True}
    assert ask("/api/scene")[1]["tempo"] is None and ask("/api/scene")[1]["id"] == "scene-06"


def test_a_tempo_that_cannot_be_read_is_not_told_as_none(ask, bk):
    assert ask("/api/tempo", TEMPO)[1] == {"taken": True}
    bk.tempo_breaks = True
    assert ask("/api/scene")[0] == 503
