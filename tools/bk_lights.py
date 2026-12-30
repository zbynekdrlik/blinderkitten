#!/usr/bin/env python3
"""Tells the network what the lights do, read only (#45). Runs ON songs-snv, beside BlinderKitten.

    bk_lights.py [--show <file.olga>] [--port 42010] [--log <file>]

    GET /api/lights          strength and colour of every zone
    GET /api/dmx/<universe>  the 512 levels of one universe (bk_live.py dmx uses it)
    GET /api/status          version, open show, age of the data

It listens to the copy of the DMX output that BK sends to this computer anyway (interfaces viz1..viz4,
sACN to 127.0.0.1:5568) and never sends anything to BK. The channels come from the show file.
Windows gives those packets only to the first program that listens on that address.
"""
import argparse
import collections
import datetime
import json
import logging
import logging.handlers
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bk_live
import bk_viz

VERSION = "1.2.0"
PORT = 42010
STALE_S = 2.0     # BK repeats every universe about 39 times a second, also when nothing moves
WINDOW_S = 2.0    # how far back "flashing" and "strength_avg" look
MOVED = 0.02      # a smaller change of strength or colour counts as standing still
SWING = 25        # DMX steps a channel has to turn round by to count as one turn
TURNS = 4         # turns within WINDOW_S that make a flashing light
DARK = 0.004      # below one DMX step

# zone -> lights by the owner's groups (a new patch follows by itself) or, without a group, by fixture ID
ZONES = {
    "pastor": {"label": "Pastor", "fixtures": (2, 55)},                 # as cuelist 2 Pastor
    "worship": {"label": "Chvaly", "fixtures": (1, 3, 4, 54)},          # as cuelist 1 Chvalici
    "backlight": {"label": "Zadne svetlo", "groups": ("PARKY hore",)},
    "background_bars": {"label": "LED bary", "groups": ("LED BAR",)},
    "background_pars": {"label": "Parky v pozadi", "groups": ("PARKY hlinik", "PARKY dole")},
    "beams": {"label": "Beamy", "groups": ("Beam SNV",)},
    "haze": {"label": "Dym", "groups": ("Hazer",)},
}
ZONES_POPRAD = {
    "pastor": {"label": "Pastor", "groups": ("Pastor",)},               # as cuelist 3 PASTOR
    "worship": {"label": "Kapela", "groups": ("Kapela",)},              # as cuelist 2 KAPELA
    "spots": {"label": "Spoty", "groups": ("Spot",)},                   # cuelist 11 SPOTY; the show does not say whom they light
    "background_bars": {"label": "LED bary", "groups": ("LED BAR",)},
    "background_pars": {"label": "Parky v pozadi", "groups": ("PAR SPOT A",)},
    "wash": {"label": "Wash", "groups": ("wash+flood",)},
    "beams": {"label": "Beamy", "groups": ("Beam SNV", "Inno Beam LED 14ch (ADJ)")},
    "haze": {"label": "Dym", "groups": ("Hazer",)},
}
# --venue: the zones of its show, and the show used until BlinderKitten has one open
VENUES = {"snv": (ZONES, bk_live.SHOW),
          "poprad": (ZONES_POPRAD, r"C:\Users\newlevel\Documents\BlinderKitten\Poprad.olga")}
# what the white, amber and UV LEDs add to red, green and blue (as unreal/viz_look.py)
RGB_OF = {"red": (1, 0, 0), "green": (0, 1, 0), "blue": (0, 0, 1),
          "white": (1, 1, 1), "amber": (1, 0.5, 0), "uv": (0.3, 0, 0.6)}
# Stairville RevueLED 120 COB True White, manual, 3-channel mode, channel 3: 6..255 = 2800..7800 K
CTC_KELVIN = (6, 2800, 255, 7800)

log = logging.getLogger("bk_lights")


# ---- the show file

class NoCopy(ValueError):
    """A light of a zone hangs on an output whose copy does not come here."""


def seen_on(show, patch):
    """BK interface address -> the sACN universe that carries its copy, along the show's own pass-throughs
    (an interface may go into another one that has the copy, as in Poprad); None: no copy comes here."""
    unis = bk_viz.universes(show, patch)
    items = {"/" + bk_viz.short_name(i["niceName"]): i for i in show["interfaces"]["items"]}
    copies = {}
    for name, i in items.items():
        if bk_viz.is_viz(i["niceName"]):
            number = bk_viz.val(i.get("containers", {}).get("sACN", {}), "/universe")
            copies[name] = 1 if number is None else number  # BK does not save a value left at its default
    if not copies:  # a show without copies: BK's order, as bk_viz would number them
        return unis

    def follow(name):
        way, done = [name], set()
        while way:
            name = way.pop(0)
            if name in done or name not in items or bk_viz.val(items[name], "/enabled") is False:
                continue  # an interface that is switched off passes nothing on
            if name in copies:
                return copies[name]
            done.add(name)
            ps = items[name].get("containers", {}).get("pass_through", {}).get("parameters", [])
            way += [str(p.get("value", "")).removeprefix("/interfaces") for p in ps if p.get("enabled", True)]
        return None

    return {name: follow(name) for name in unis}


def load_zones(show, zones=None):
    """zone -> its lights with their DMX channels, from a parsed show file."""
    patch = bk_viz.bk_patch(show)
    lights = {f["id"]: f for f in bk_viz.viewer_patch(patch, bk_viz.bk_types(show), seen_on(show, patch))}
    groups = bk_viz.bk_groups(show)
    out = {}
    for key, z in (zones or ZONES).items():
        ids = set(z.get("fixtures", ()))
        for g in z.get("groups", ()):
            if g not in groups:
                raise ValueError(f"zone {key}: no group {g!r} in the show")
            ids |= groups[g]
        found = [lights[i] for i in sorted(ids) if i in lights]
        if not found or not set(z.get("fixtures", ())) <= set(lights):
            raise ValueError(f"zone {key}: lights {sorted(ids)} are not all patched")
        for fx in found:
            if fx["universe"] is None:
                raise NoCopy(f"zone {key}: no copy of the output of {fx['name']} comes to a viz interface")
            last = fx["address"] + max(off for block in (fx["channels"], *fx["pixels"]) for off in block.values())
            if last > 512:
                raise ValueError(f"zone {key}: {fx['name']} reaches channel {last}, past the end of its universe")
        out[key] = {"label": z["label"], "lights": found}
    return out


# ---- one moment of the DMX

def light_value(fx, dmx):
    """(strength 0..1, {colour: 0..1}, kelvin or None, uses its own strobe) of one light."""
    data, base, ch = dmx[fx["universe"]], fx["address"] - 1, fx["channels"]

    def level(off):
        return data[base + off] / 255.0

    if "haze" in ch:
        return level(ch["haze"]), {}, None, False
    dim = level(ch["dimmer"]) if "dimmer" in ch else 1.0
    colours = [c for c in RGB_OF if c in ch or any(c in p for p in fx["pixels"])]
    if colours:
        # the colour channels before the pixels of a bar are the total dimmer of each colour
        total = {c: level(ch[c]) if c in ch else 1.0 for c in colours}
        heads = [{c: total[c] * level(h[c]) if c in h else 0.0 for c in colours}
                 for h in fx["pixels"]] or [total]
        strength = dim * sum(max(h.values()) for h in heads) / len(heads)
        mix = {c: dim * sum(h[c] for h in heads) / len(heads) for c in colours}
    else:
        strength, mix = dim, {}
    kelvin = None
    if "ctc" in ch:
        lo, k_lo, hi, k_hi = CTC_KELVIN
        v = data[base + ch["ctc"]]
        if v >= lo:  # below it the lamp picks the colour by its brightness
            kelvin = k_lo + (v - lo) * (k_hi - k_lo) / (hi - lo)
    strobe = False
    if "strobe" in ch:
        v = data[base + ch["strobe"]]
        strobe = v > 10 and not (fx["kind"] == "head" and v >= 250)  # 255 on the beams = open shutter
    return strength, mix, kelvin, strobe


def zone_value(lights, dmx):
    parts = [(fx["name"], *light_value(fx, dmx)) for fx in lights]
    n = len(parts)
    strength = sum(p[1] for p in parts) / n
    mix = {c: sum(p[2].get(c, 0.0) for p in parts) / n for c in RGB_OF if any(c in p[2] for p in parts)}
    rgb = [sum(v * RGB_OF[c][i] for c, v in mix.items()) for i in range(3)]
    colour = [v / max(rgb) for v in rgb] if strength >= DARK and max(rgb) > 0 else None
    warm = [(p[1], p[3]) for p in parts if p[3] is not None and p[1] >= DARK]
    kelvin = sum(s * k for s, k in warm) / sum(s for s, _ in warm) if warm else None
    return {"strength": strength, "colour": colour, "mix": mix, "kelvin": kelvin,
            "strobe": any(p[4] and p[1] >= DARK for p in parts), "lights": {p[0]: p[1] for p in parts}}


# ---- the zones over time

class Zone:
    def __init__(self, label, lights):
        self.label, self.lights = label, lights
        self.universes = {fx["universe"] for fx in lights}
        found = [(fx["universe"], fx["address"] - 1 + off, role) for fx in lights
                 for block in (fx["channels"], *fx["pixels"]) for role, off in block.items()]
        self.watched = [(u, i) for u, i, role in found if role in RGB_OF or role in ("dimmer", "haze")]
        self.others = [(u, i) for u, i, role in found if role in ("strobe", "ctc")]
        self.reset()

    def reset(self):
        self.read = self.levels = self.value = self.anchor = self.since = None
        self.extremes, self.up = [], []
        self.turns = {}                       # channel -> times it turned round
        self.history = collections.deque()    # (time, strength) of every change

    def feed(self, now, dmx):
        levels = [dmx[u][i] for u, i in self.watched]
        read = levels + [dmx[u][i] for u, i in self.others]
        value = self.value if read == self.read else zone_value(self.lights, dmx)
        if self.levels is None:
            self.extremes, self.up = list(levels), [None] * len(levels)
        else:
            self._count_turns(now, levels)
        if self.anchor is None or self._moved(value):
            self.anchor, self.since = value, now
        if not self.history or self.history[-1][1] != value["strength"]:
            self.history.append((now, value["strength"]))
        while len(self.history) > 1 and self.history[1][0] <= now - WINDOW_S:
            self.history.popleft()
        self.read, self.levels, self.value = read, levels, value

    def _count_turns(self, now, levels):
        for i, v in enumerate(levels):
            d = v - self.extremes[i]
            if d == 0:
                continue
            up = self.up[i]
            if up is not None and (d > 0) == up:
                self.extremes[i] = v
            elif abs(d) >= SWING:
                if up is not None:
                    self.turns.setdefault(i, collections.deque(maxlen=TURNS)).append(now)
                self.up[i], self.extremes[i] = d > 0, v

    def _moved(self, value):
        a = self.anchor
        if abs(a["strength"] - value["strength"]) > MOVED:
            return True
        if (a["colour"] is None) != (value["colour"] is None):
            return True
        if a["colour"] and max(abs(x - y) for x, y in zip(a["colour"], value["colour"])) > MOVED:
            return True
        return abs((a["kelvin"] or 0) - (value["kelvin"] or 0)) > 100

    def flashing(self, now):
        if max(s for _, s in self.history) < DARK:
            return False
        return self.value["strobe"] or any(len(t) == TURNS and t[0] >= now - WINDOW_S for t in self.turns.values())

    def average(self, now):
        start, total = max(now - WINDOW_S, self.history[0][0]), 0.0
        if now <= start:
            return self.value["strength"]
        ends = [t for t, _ in self.history][1:] + [now]
        for (t, s), end in zip(self.history, ends):
            total += s * max(0.0, end - max(t, start))
        return total / (now - start)


class Lights:
    """The state between the receiver and the readers. All times are of one clock that never jumps."""

    wall = staticmethod(lambda t: t)  # such a time -> seconds since 1970, for the answers

    def __init__(self, zones, show_name):
        self.lock = threading.Lock()
        self.dmx, self.seen = {}, {}
        self.set_show(zones, show_name)

    def set_show(self, zones, show_name, problem=None):
        """zones None: the open show cannot be resolved, so no zone has a value. The same lights go on undisturbed."""
        with self.lock:
            if zones is None or zones != getattr(self, "loaded", None):
                self.zones = {k: Zone(z["label"], z["lights"]) for k, z in (zones or {}).items()}
            self.loaded, self.show_name, self.problem = zones, show_name, problem

    def set_problem(self, problem):
        """The zones stay as they were read last."""
        with self.lock:
            self.problem = problem

    def feed(self, now, universe, levels):
        with self.lock:
            if now - self.seen.get(universe, now) > STALE_S:  # after a gap nobody knows what stood
                for z in self.zones.values():
                    if universe in z.universes:
                        z.reset()
            self.dmx[universe], self.seen[universe] = levels, now
            for z in self.zones.values():
                if universe in z.universes and z.universes <= set(self.dmx):
                    z.feed(now, self.dmx)

    def snapshot(self, now):
        with self.lock:
            zones, live = {}, bool(self.zones)
            for key, z in self.zones.items():
                fresh = z.value is not None and all(now - self.seen.get(u, 0) <= STALE_S for u in z.universes)
                live = live and fresh
                zones[key] = {"name": z.label, "live": fresh, **(self._numbers(z, now) if fresh else NO_NUMBERS)}
            return {"version": VERSION, "now": iso(self.wall(now)), "live": live, "show": self.show_name,
                    "problem": self.problem or (None if live else "no DMX from BlinderKitten"), "zones": zones}

    def _numbers(self, z, now):
        v = z.value
        return {"strength": round(v["strength"], 3), "strength_avg": round(z.average(now), 3),
                "colour": v["colour"] and [round(c, 3) for c in v["colour"]],
                "kelvin": v["kelvin"] and int(round(v["kelvin"], -1)),
                "mix": {c: round(x, 3) for c, x in v["mix"].items()}, "flashing": z.flashing(now),
                "since": iso(self.wall(z.since)), "steady_s": round(max(0.0, now - z.since), 1),
                "lights": {n: round(s, 3) for n, s in v["lights"].items()}}

    def status(self, now):
        with self.lock:
            return {"version": VERSION, "show": self.show_name, "problem": self.problem,
                    "universes": {u: {"age_s": round(now - t, 2)} for u, t in sorted(self.seen.items())}}

    def universe(self, now, number):
        with self.lock:
            if number not in self.dmx or now - self.seen[number] > STALE_S:
                return None
            return {"universe": number, "levels": list(self.dmx[number])}


NO_NUMBERS = {"strength": None, "strength_avg": None, "colour": None, "kelvin": None, "mix": None,
              "flashing": None, "since": None, "steady_s": None, "lights": None}


def wall_clock(clock=time.monotonic, wall=time.time):
    """Turns a time of `clock` into seconds since 1970, always the same for one moment unless the clock is set."""
    offset = wall() - clock()

    def convert(t):
        nonlocal offset
        now = wall() - clock()
        if abs(now - offset) > 0.5:
            offset = now
        return t + offset
    return convert


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat(timespec="milliseconds")


# ---- the network

def handler(lights, clock=time.monotonic):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5  # a reader that hangs loses its connection

        def do_GET(self):
            path, now = self.path.split("?")[0].rstrip("/"), clock()
            dmx = re.fullmatch(r"/api/dmx/(\d{1,5})", path)
            if path == "/api/lights":
                body = lights.snapshot(now)
            elif path == "/api/status":
                body = lights.status(now)
            elif dmx:
                body = lights.universe(now, int(dmx[1]))
            else:
                body = None
            data = json.dumps(body if body is not None else {"error": "nothing here"}).encode()
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            pass  # one reader asks every second

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows it would let a second copy take the same port

    def handle_error(self, request, client_address):
        log.info("reader %s went away: %s", client_address[0], sys.exc_info()[1])


def read_show(path):
    """The bytes of the show, read in one go and without keeping BK from replacing the file meanwhile."""
    if os.name != "nt":
        with open(path, "rb") as f:
            return f.read()
    import _winapi
    import msvcrt
    share_all, open_existing = 7, 3  # read, write and delete by others stay allowed; open() refuses the delete
    handle = _winapi.CreateFile(path, _winapi.GENERIC_READ, share_all, 0, open_existing, 0, 0)
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as f:
        return f.read()


class ShowFile:
    """Follows the show BK has open: another file or a new save changes the patch."""

    def __init__(self, default, titles=bk_live.window_titles, zones=None):
        self.default, self.titles, self.zones = default, titles, zones
        self.loaded = self.changed = self.failed = None

    def path(self):
        try:
            name = bk_live.loaded_file(self.titles())
        except bk_live.LiveError:  # BK is not running or still opens
            return self.loaded[0] if self.loaded else self.default
        return os.path.join(os.path.dirname(self.default), name)

    def poll(self, lights):
        path = self.path()
        try:
            key = (path, os.stat(path).st_mtime_ns)
        except OSError:
            key = (path, None)
        if key == self.loaded:
            lights.set_problem(None)  # a save that could not be read is gone again
            return
        same_file = self.loaded is not None and self.loaded[0] == path
        if same_file and key != self.changed:  # just saved: let BK finish, read it next time
            self.changed = key
            return
        name = os.path.basename(path)
        try:
            zones = load_zones(json.loads(read_show(path)), self.zones)
        except (Exception, SystemExit) as e:  # any show may be opened; SystemExit: bk_viz on an unknown interface
            problem = f"cannot read the lights of {name}: {type(e).__name__} {e}"
            if (key, problem) != self.failed:
                log.error("show %s: %s", path, problem)
                self.failed = key, problem
            if same_file and not isinstance(e, NoCopy):  # without its copy the old values would stay for ever
                lights.set_problem(problem)
            else:
                lights.set_show(None, name, problem)
                self.loaded = None
            return  # and try again next time
        log.info("show %s: %s", path, {k: [fx["name"] for fx in z["lights"]] for k, z in zones.items()})
        lights.set_show(zones, name)
        self.loaded, self.failed = key, None


def receive(lights, sock, show_file, stop=lambda: False):
    next_poll, was_live = 0.0, None
    while not stop():
        now = time.monotonic()
        if now >= next_poll:
            show_file.poll(lights)
            live = bool(lights.seen) and now - max(lights.seen.values()) <= STALE_S
            if live != was_live:
                log.info("DMX from BlinderKitten: %s", "yes" if live else "no")
                was_live = live
            next_poll = now + 5
        try:
            got = bk_live.parse_sacn(sock.recv(65536))
        except TimeoutError:
            continue
        except OSError as e:
            log.error("receiving: %s", e)
            time.sleep(1)
            continue
        if got:
            try:
                lights.feed(time.monotonic(), *got)
            except Exception as e:
                log.exception("universe %d", got[0])
                lights.set_show(None, lights.show_name, f"cannot follow the lights: {type(e).__name__} {e}")
                show_file.loaded = None  # start again from the file


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--venue", choices=VENUES, default="snv", help="whose zones (default snv)")
    ap.add_argument("--show", default=None, help="used until BK has a show open (default: the show of the venue)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--log", default=None)
    a = ap.parse_args(argv)
    zones, default_show = VENUES[a.venue]
    a.show = a.show or default_show
    out = logging.handlers.RotatingFileHandler(a.log, maxBytes=1_000_000, backupCount=3, encoding="utf-8") \
        if a.log else logging.StreamHandler()
    logging.basicConfig(level=logging.INFO, handlers=[out], format="%(asctime)s %(levelname)s %(message)s")
    try:
        lights = Lights(None, os.path.basename(a.show))
        lights.wall = wall_clock()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(bk_live.SACN_ADDR)
            sock.settimeout(1.0)
            server = Server(("0.0.0.0", a.port), handler(lights))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            log.info("bk_lights %s (%s) on port %d", VERSION, a.venue, a.port)
            receive(lights, sock, ShowFile(a.show, zones=zones))
    except Exception:
        log.exception("stopped")  # the scheduled task starts it again
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
