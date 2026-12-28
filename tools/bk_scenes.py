#!/usr/bin/env python3
"""Lets wall-songs start the colour scenes of BlinderKitten, and nothing else (#49). Runs ON songs-snv.

    bk_scenes.py [--port 42011] [--log <file>]

    GET  /api/scenes   the scenes of cuelist 11 Farby: id, name, base and effect colour
    GET  /api/scene    the running one: id, name, by (wall-songs | hand), since; enabled
    POST /api/scene    {"id": "scene-03", "fade_s": 2.5} -> {"taken": true} or {"taken": false, "reason": "..."}

It answers on this computer only (127.0.0.1) and holds the key to BK's MCP server, which opens the whole show.
The id of a scene stands in the field "Cue text" of its cue (scene-03), so renaming and sorting do not
change it. While cuelist 13 runs, the operators have locked wall-songs out (button "Farby iba rucne").
A start that is not taken is forgotten, never done later.
"""
import argparse
import datetime
import json
import logging
import logging.handlers
import math
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

import bk_mcp
from bk_lights import RGB_OF, Server

VERSION = "1.0.0"
PORT = 42011
SCENES = 11       # cuelist Farby
LOCK = 13         # cuelist "Farby iba rucne", no lights of its own
BASE, EFFECT = 21, 10   # groups ALL and PARKY hlinik (.claude/rules/bk-live-show.md, order of a scene)
MAX_FADE_S = 10.0
BK_TIMEOUT_S = 2.0
SCENE_ID = re.compile(r"scene-\d+")
MAX_BODY = 4096

log = logging.getLogger("bk_scenes")


class NotReady(Exception):
    """BK does not answer (it is closed, starts, or is an old version)"""


class BadRequest(Exception):
    pass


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


class Bk:
    """BK's MCP server. A new session after every failure, because a restarted BK does not know the old one."""

    def __init__(self, connect=None):
        self.connect = connect or self._connect
        self.client = None

    @staticmethod
    def _connect():
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            return bk_mcp.Client(f.read().strip(), timeout=BK_TIMEOUT_S).connect()

    def call(self, tool, again=True, **arguments):
        fresh = self.client is None
        try:
            if fresh:
                self.client = self.connect()
            return self.client.call(tool, arguments)
        except (bk_mcp.McpError, OSError, ValueError) as e:
            self.client = None
            # only a session BK no longer knows is worth a second try; a start that timed out may have worked
            if not fresh and again and isinstance(e, bk_mcp.McpError):
                return self.call(tool, again=False, **arguments)
            raise NotReady(str(e)) from e


class Scenes:
    def __init__(self, bk, wall=time.time):
        self.bk, self.wall = bk, wall
        self.lock = threading.Lock()   # one request at a time: BK's session and the memory below
        self.ours = None               # goAt of the last scene wall-songs started
        self.since = (None, None)      # (goAt, wall clock time) of the running scene

    def _enabled(self):
        return not self.bk.call("bk_cues", cuelist=LOCK)["on"]

    def list(self):
        with self.lock:
            cues = self.bk.call("bk_cues", cuelist=SCENES, content=True)["cues"]
        return {"scenes": [{"id": i, "name": c["name"], "base": colour(c["data"], BASE),
                            "effect": colour(c["data"], EFFECT)} for i, c in by_scene_id(cues).items()]}

    def state(self):
        with self.lock:
            enabled, now = self._enabled(), self.bk.call("bk_cues", cuelist=SCENES)
            body = {"id": None, "name": None, "by": None, "since": None, "enabled": enabled}
            running = next((c for c in now["cues"] if c["id"] == now["cue"]), None)
            if running is None:
                return body
            if self.since[0] != now["goAt"]:
                self.since = (now["goAt"], self.wall() - now["goAgo"])
            ids = [i for i, c in by_scene_id(now["cues"]).items() if c is running]
            body.update(id=ids[0] if ids else None, name=running["name"],
                        by="wall-songs" if self.ours == now["goAt"] else "hand",
                        since=datetime.datetime.fromtimestamp(self.since[1], datetime.timezone.utc)
                        .isoformat(timespec="milliseconds"))
            return body

    def start(self, order):
        if not isinstance(order, dict):
            raise BadRequest("send a JSON object")
        scene, fade = order.get("id"), order.get("fade_s")
        if not isinstance(scene, str):
            raise BadRequest("id must be a text like scene-03")
        if isinstance(fade, bool) or not isinstance(fade, (int, float)) or not math.isfinite(fade) \
                or not 0 <= fade <= MAX_FADE_S:
            raise BadRequest(f"fade_s must be a number from 0 to {MAX_FADE_S:g}")
        with self.lock:
            if not self._enabled():
                return self._refuse(scene, "off")
            cue = by_scene_id(self.bk.call("bk_cues", cuelist=SCENES)["cues"]).get(scene)
            if cue is None:
                return self._refuse(scene, "unknown scene")
            done = self.bk.call("bk_go_cue", cuelist=SCENES, cue=cue["id"], fade=fade)
            self.ours = done["goAt"]
        log.info("%s %s started, %g s", scene, cue["name"], fade)
        return {"taken": True}

    @staticmethod
    def _refuse(scene, reason):
        log.info("%s not taken: %s", scene, reason)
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
            except NotReady as e:
                log.warning("BK: %s", e)
                self._answer(503, {"error": "blinderkitten not ready"})

        def do_POST(self):
            if self._from_a_web_page():
                return self._answer(403, {"error": "not for web pages"})
            if self.path != "/api/scene":
                return self._answer(404, {"error": "nothing here"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= MAX_BODY:
                    raise BadRequest("send a short JSON object")
                self._answer(200, scenes.start(json.loads(self.rfile.read(length))))
            except (BadRequest, ValueError) as e:
                self._answer(400, {"error": str(e)})
            except NotReady as e:
                log.warning("BK: %s", e)
                self._answer(200, {"taken": False, "reason": "blinderkitten not ready"})

        def log_message(self, fmt, *args):
            pass

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--log", default=None)
    a = ap.parse_args(argv)
    out = logging.handlers.RotatingFileHandler(a.log, maxBytes=1_000_000, backupCount=3, encoding="utf-8") \
        if a.log else logging.StreamHandler()
    logging.basicConfig(level=logging.INFO, handlers=[out], format="%(asctime)s %(levelname)s %(message)s")
    try:
        server = Server(("127.0.0.1", a.port), handler(Scenes(Bk()), a.port))
        log.info("bk_scenes %s on port %d", VERSION, a.port)
        server.serve_forever()
    except Exception:
        log.exception("stopped")  # the scheduled task starts it again
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
