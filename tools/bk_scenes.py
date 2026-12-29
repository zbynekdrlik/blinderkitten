#!/usr/bin/env python3
"""Lets wall-songs start the colour scenes of BlinderKitten (#49) and give it the tempo of the song (#56),
and nothing else. Runs ON songs-snv.

    bk_scenes.py [--port 42011] [--log <file>] [--state <file>]

    GET  /api/scenes   the scenes of cuelist 11 Farby: id, name, base and effect colour
    GET  /api/scene    the running one: id, name, by (wall-songs | hand), since; enabled;
                       tempo {bpm, by} or null
    POST /api/scene    {"id": "scene-03", "fade_s": 2.5} -> {"taken": true} or {"taken": false, "reason": "..."}
    POST /api/tempo    {"bpm": 128.0, "beat_in_s": 0.31} -> the same answers. beat_in_s = seconds from the call to a
                       beat, which becomes beat 1; without it the pace changes and the beat stays where it is

It answers on this computer only (127.0.0.1) and holds the key to BK's MCP server, which opens the whole show.
The id of a scene stands in the field "Cue text" of its cue (scene-03), so renaming and sorting do not
change it. While cuelist 13 runs, the operators have locked wall-songs out (button "Farby iba rucne"); the lock
holds over a restart of BK until they press the button again.
A start that is not taken is forgotten, never done later.
"""
import argparse
import contextlib
import datetime
import http.client
import json
import logging
import logging.handlers
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

import bk_mcp
from bk_lights import RGB_OF, Server

VERSION = "1.1.1"
PORT = 42011
BK_PORT = 42002   # BK's MCP server, the default of bk_mcp.Client
SCENES = 11       # cuelist Farby
LOCK = 13         # cuelist "Farby iba rucne", no lights of its own
LOCK_TEXT = "wall-songs-lock"  # "Cue text" of its cue; only that cue is ever started by us
BASE, EFFECT = 21, 10   # groups ALL and PARKY hlinik (.claude/rules/bk-live-show.md, order of a scene)
MAX_FADE_S = 10.0
# what the operators' tap button taps (mapping "tempo" of the APC, note 119); no movements (#34)
TAPPED_EFFECTS, TAPPED_CUELISTS = list(range(31, 67)), list(range(41, 81))
MIN_BPM, MAX_BPM, MAX_BEAT_IN_S = 30, 300, 10.0
START_WITHIN_S = 0.5   # a start that cannot begin by then is refused, by us or by BK itself
BK_TIMEOUT_S = 2.0
REACH_S = 0.3           # on this computer BK takes a connection at once; Windows needs 2 s to refuse one
WATCH_S = 2.0
SCENE_ID = re.compile(r"scene-\d+")
MAX_BODY = 4096

log = logging.getLogger("bk_scenes")


class NotReady(Exception):
    """BK does not answer (it is closed, starts, or is an old version)"""


class TooLate(NotReady):
    """BK answers, but this caller cannot be served in time"""


class UnknownTool(NotReady):
    """BK answers, but it is an older one without this tool"""


class BadRequest(Exception):
    pass


def number(order, name, least, most):
    value = order.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not least <= value <= most:
        raise BadRequest(f"{name} must be a number from {least:g} to {most:g}")
    return value


def params(item):
    return {p["controlAddress"]: p.get("value") for p in item.get("parameters", [])}


def items(item, container):
    return item.get("containers", {}).get(container, {}).get("items", [])


def colour(cue, group):
    """[r, g, b] a cue gives a group, the brightest is 1; None when it gives the group no colour"""
    for command in items(cue, "commands"):
        targets = [params(s) for s in items(command, "selections")]
        if not any(t.get("/targetType") == "Group" and t.get("/id") == group for t in targets):
            continue
        rgb = [0.0, 0.0, 0.0]
        for v in map(params, items(command, "values")):
            add = RGB_OF.get(str(v.get("/channelType", "")).rsplit("/", 1)[-1], (0, 0, 0))
            rgb = [have + (v.get("/value") or 0) * part for have, part in zip(rgb, add)]
        return [round(x / max(rgb), 3) for x in rgb] if max(rgb) > 0 else None
    return None


def by_scene_id(cues):
    """{scene id: cue}; a copied cue still carries the id of the first one, which keeps it"""
    found = {}
    for cue in cues:
        text = (cue.get("text") or "").strip()
        if SCENE_ID.fullmatch(text):
            found.setdefault(text, cue)
    return found


def doubled_ids(cues):
    texts = [(c.get("text") or "").strip() for c in cues]
    return {t for t in texts if SCENE_ID.fullmatch(t) and texts.count(t) > 1}


class Bk:
    """BK's MCP server. It allows 128 sessions and keeps them for an hour, so a new one is opened only when
    BK does not know ours (it was restarted) or does not answer, not after every refused call."""

    def __init__(self, connect=None, reach=None):
        self.connect, self.reach = connect or self._connect, reach or self._reach
        self.client = None

    @staticmethod
    def _connect():
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            return bk_mcp.Client(f.read().strip(), timeout=BK_TIMEOUT_S).connect()

    @staticmethod
    def _reach():
        socket.create_connection(("127.0.0.1", BK_PORT), REACH_S).close()

    def call(self, tool, **arguments):
        try:
            self.reach()
            if self.client is not None:
                try:
                    return self.client.call(tool, arguments)
                except bk_mcp.McpError as e:
                    if e.status not in (401, 404):  # 401: the key was replaced, read it again
                        raise
                    self.client = None
            self.client = self.connect()
            return self.client.call(tool, arguments)
        except bk_mcp.McpError as e:
            raise (UnknownTool if "Unknown tool" in str(e) else NotReady)(str(e)) from e
        except (OSError, ValueError, http.client.HTTPException) as e:
            self.client = None
            raise NotReady(str(e) or type(e).__name__) from e


class Memory:
    """What has to outlive BK and this service: the operators' lock and which start was ours."""

    def __init__(self, path=None):
        self.path, self.unsaved = path, False
        self.data = {"run": None, "locked": False, "ours": None, "tempo": None}
        try:
            if path:
                with open(path, encoding="utf-8") as f:
                    self.data.update(json.load(f))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            log.warning("%s cannot be read, starting without it: %s", path, e)

    def set(self, **changes):
        if changes.items() <= self.data.items() and not self.unsaved:
            return
        self.data.update(changes)
        if not self.path:
            return
        try:
            with open(self.path + ".new", "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(self.path + ".new", self.path)
            self.unsaved = False
        except OSError as e:  # a virus scanner holds the file, a full disk; the next call writes it again
            if not self.unsaved:
                log.warning("%s not written, trying again: %s", self.path, e)
            self.unsaved = True


class Scenes:
    def __init__(self, bk, memory=None, wall=time.time, clock=time.monotonic):
        self.bk, self.wall, self.clock = bk, wall, clock
        self.memory = memory or Memory()
        self.lock = threading.Lock()   # one request at a time: BK's session and the memory
        self.since = (None, None)      # (start, wall clock time) of the running scene
        self.failed = None             # (when, why) BK did not answer last
        self.doubled = set()

    @contextlib.contextmanager
    def _bk(self, arrived, reading):
        """Our turn with BK. Nobody queues: with BK closed the callers would pile up behind each other."""
        failed = self.failed
        if reading and failed and arrived - failed[0] < 1.0:
            raise NotReady(failed[1])
        if not self.lock.acquire(timeout=START_WITHIN_S):
            raise TooLate("busy")
        try:
            yield
            if self.failed:
                log.info("BK answers again")
            self.failed = None
        except (TooLate, UnknownTool):
            raise
        except NotReady as e:
            if not self.failed or self.failed[1] != str(e):
                log.warning("BK is not ready: %s", e)
            self.failed = self.clock(), str(e)
            raise
        finally:
            self.lock.release()

    def _locked(self):
        """Do the operators keep wall-songs out? BK forgets that when it restarts or loads a show; we put it back."""
        now = self.bk.call("bk_cues", cuelist=LOCK)
        locked, again = now["on"], now["run"] != self.memory.data["run"]
        if again and self.memory.data["locked"] and not locked:
            cue = next((c for c in now["cues"] if (c.get("text") or "").strip() == LOCK_TEXT), None)
            if cue is None:
                raise NotReady(f"cuelist {LOCK} of this show is not the lock")
            self.bk.call("bk_go_cue", cuelist=LOCK, cue=cue["id"], fade=0)
            locked = True
            log.info("BK started again, the operators' lock is back on")
        if locked != self.memory.data["locked"]:
            log.info("the operators %s", "locked wall-songs out" if locked else "let wall-songs in")
        self.memory.set(run=now["run"], locked=locked)
        return locked

    def _by_id(self, cues):
        for twice in doubled_ids(cues) - self.doubled:
            log.warning("%s stands in more than one cue, the first one counts", twice)
            self.doubled.add(twice)
        return by_scene_id(cues)

    def watch(self):
        """Seen regularly, so that the lock is known when BK goes down."""
        with self._bk(self.clock(), reading=True):
            self._locked()

    def list(self):
        with self._bk(self.clock(), reading=True):
            self._locked()  # refuses a show that is not ours
            cues = self.bk.call("bk_cues", cuelist=SCENES, content=True)["cues"]
            return {"scenes": [{"id": i, "name": c["name"], "base": colour(c["data"], BASE),
                                "effect": colour(c["data"], EFFECT)} for i, c in self._by_id(cues).items()]}

    def state(self):
        with self._bk(self.clock(), reading=True):
            locked, now = self._locked(), self.bk.call("bk_cues", cuelist=SCENES)
            body = {"id": None, "name": None, "by": None, "since": None, "enabled": not locked}
            body["tempo"] = self._tempo()
            running = next((c for c in now["cues"] if c["id"] == now["cue"]), None)
            if running is None:
                return body
            start = [now["run"], now["goAt"]]
            if self.since[0] != start:
                self.since = (start, self.wall() - now["goAgo"])
            ids = [i for i, c in self._by_id(now["cues"]).items() if c is running]
            body.update(id=ids[0] if ids else None, name=running["name"],
                        by="wall-songs" if self.memory.data["ours"] == start else "hand",
                        since=datetime.datetime.fromtimestamp(self.since[1], datetime.timezone.utc)
                        .isoformat(timespec="milliseconds"))
            return body

    def _tempo(self):
        """The tempo of the lights; None = not given or tapped yet, or a BK before 0010, whose scenes still work."""
        try:
            now = self.bk.call("bk_tempo")
        except UnknownTool:
            return None
        if now["bpm"] is None:
            return None
        ours = self.memory.data["tempo"] == [now["run"], now["changes"]]
        return {"bpm": round(now["bpm"], 2), "by": "wall-songs" if ours else "hand"}

    def tempo(self, order):
        arrived = self.clock()
        if not isinstance(order, dict):
            raise BadRequest("send a JSON object")
        bpm, beat = number(order, "bpm", MIN_BPM, MAX_BPM), None
        if order.get("beat_in_s") is not None:
            beat = number(order, "beat_in_s", 0, MAX_BEAT_IN_S)
        with self._bk(arrived, reading=False):
            if self._locked():
                return self._refuse(f"tempo {bpm:g}", "off")
            passed = self.clock() - arrived
            if passed >= START_WITHIN_S:
                raise TooLate("too late for this tempo")
            place = {} if beat is None else {"beatIn": beat - passed}
            done = self.bk.call("bk_tempo", bpm=bpm, effects=TAPPED_EFFECTS, cuelists=TAPPED_CUELISTS,
                                within=START_WITHIN_S - passed, **place)
            self.memory.set(tempo=[done["run"], done["changes"]])
        log.info("tempo %g, %s", bpm, "the beat stays" if beat is None else f"beat 1 in {beat:g} s")
        return {"taken": True}

    def start(self, order):
        arrived = self.clock()
        if not isinstance(order, dict):
            raise BadRequest("send a JSON object")
        scene = order.get("id")
        if not isinstance(scene, str):
            raise BadRequest("id must be a text like scene-03")
        fade = number(order, "fade_s", 0, MAX_FADE_S)
        with self._bk(arrived, reading=False):
            if self._locked():
                return self._refuse(scene, "off")
            cue = self._by_id(self.bk.call("bk_cues", cuelist=SCENES)["cues"]).get(scene)
            if cue is None:
                return self._refuse(scene, "unknown scene")
            left = START_WITHIN_S - (self.clock() - arrived)
            if left <= 0:
                raise TooLate("too late for this start")
            done = self.bk.call("bk_go_cue", cuelist=SCENES, cue=cue["id"], fade=fade, within=left)
            self.memory.set(ours=[done["run"], done["goAt"]])
        log.info("%s %s started, %g s", scene, cue["name"], fade)
        return {"taken": True}

    @staticmethod
    def _refuse(what, reason):
        log.info("%s not taken: %s", what, reason)
        return {"taken": False, "reason": reason}


def handler(scenes, port):
    here = {f"{host}:{port}" for host in ("127.0.0.1", "localhost")}

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def _answer(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _from_a_web_page(self):
            """A page open in a browser on this computer reaches 127.0.0.1 too; it must not switch the lights."""
            return self.headers.get("Host") not in here or self.headers.get("Origin") is not None

        def do_GET(self):
            what = {"/api/scenes": scenes.list, "/api/scene": scenes.state}.get(self.path.split("?")[0].rstrip("/"))
            if self._from_a_web_page():
                return self._answer(403, {"error": "not for web pages"})
            if what is None:
                return self._answer(404, {"error": "nothing here"})
            try:
                self._answer(200, what())
            except NotReady:
                self._answer(503, {"error": "blinderkitten not ready"})

        def do_POST(self):
            # read before any refusal: Windows resets a connection that is closed with unread data
            length = self.headers.get("Content-Length", "")
            length = int(length) if length.isdecimal() else 0
            body = self.rfile.read(min(length, 16 * MAX_BODY))
            if self._from_a_web_page():
                return self._answer(403, {"error": "not for web pages"})
            what = {"/api/scene": scenes.start, "/api/tempo": scenes.tempo}.get(self.path)
            if what is None:
                return self._answer(404, {"error": "nothing here"})
            try:
                if not 0 < length <= MAX_BODY:
                    raise BadRequest("send a short JSON object")
                self._answer(200, what(json.loads(body)))
            except (BadRequest, ValueError) as e:
                self._answer(400, {"error": str(e)})
            except NotReady as e:
                log.info("%s was not taken: %s", self.path, e)
                self._answer(200, {"taken": False, "reason": "blinderkitten not ready"})

        def log_message(self, fmt, *args):
            pass

    return Handler


def watch(scenes):
    while True:
        try:
            scenes.watch()
        except NotReady:
            pass  # closed, or another show is open; a request says so
        except Exception:
            log.exception("watching")
        time.sleep(WATCH_S)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--log", default=None)
    ap.add_argument("--state", default=None, help="file that keeps the operators' lock over a restart")
    a = ap.parse_args(argv)
    out = logging.handlers.RotatingFileHandler(a.log, maxBytes=1_000_000, backupCount=3, encoding="utf-8") \
        if a.log else logging.StreamHandler()
    logging.basicConfig(level=logging.INFO, handlers=[out], format="%(asctime)s %(levelname)s %(message)s")
    try:
        scenes = Scenes(Bk(), Memory(a.state))
        server = Server(("127.0.0.1", a.port), handler(scenes, a.port))
        threading.Thread(target=watch, args=(scenes,), daemon=True).start()
        log.info("bk_scenes %s on port %d", VERSION, a.port)
        server.serve_forever()
    except Exception:
        log.exception("stopped")  # the scheduled task starts it again
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
