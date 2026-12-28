#!/usr/bin/env python3
"""Fast live edits of the running BlinderKitten show over MCP (#26). Runs ON songs-snv, next to bk_mcp.py.

    bk_live.py find <text>                               every cuelist, cue, effect, stamp and button with it
    bk_live.py show <kind> <name>                        its parameters (kind: cuelist effect stamp button)
    bk_live.py show cue <cuelist> <cue>                  its commands with their selections and values
    bk_live.py set <kind> <name> <parameter> <value>     any parameter
    bk_live.py start|stop <effect|stamp> <name>
    bk_live.py go <cuelist> [<cue>]                      GO of the cuelist, or of that cue
    bk_live.py off <cuelist>
    bk_live.py size <effect|stamp> <name> <0..1>
    bk_live.py autostart <effect|stamp|cuelist> <name> on|off
    bk_live.py fade <effect|stamp> <name> <in s> <out s>
    bk_live.py fade cue <cuelist> <cue> <s>              HTP in, HTP out and LTP fade
    bk_live.py colour <cuelist> <cue> <command> <colour> [--to <colour>] [--go]
    bk_live.py rename <kind> <name> <new name>  |  rename cue <cuelist> <cue> <new name>
    bk_live.py reorder <cuelist> <cue> <new ID>          BK sorts cues by ID; buttons and mappings follow
    bk_live.py dmx <universe> <channels, e.g. 1 3 13-18> live values from the sACN viz copy
    bk_live.py save <what> [--show <file.olga>]          backup <show>.before-<what>.olga, then save

A name is the ID, the exact name, or a part of it that fits one object only (case and accents ignored).
A command is its number in the cue (1 = first) or a part of its name. A colour is #RRGGBB or up to six
numbers 0..1 "R,G,B,W,A,UV"; colours the command does not hold are an error, the others stay.
A cue edited while its cuelist runs keeps the old look until its GO: add --go.
Exit 1 and nothing more is changed after the first error.
"""
import argparse
import json
import os
import re
import shutil
import socket
import struct
import sys
import time
import unicodedata
import urllib.error
import urllib.request

import bk_mcp

# where a control can name a cue by its ID (buttons, fader buttons, actions of MIDI and OSC mappings,
# cue tasks, bundles) and the containers in there that cannot hold such a control
CUE_USERS = ("/virtualButton", "/virtualFaderCol", "/interfaces", "/cuelist", "/bundle")
NOT_CUE_USERS = {"Commands", "Timing", "Move in black", "Off curve", "Conductor infos", "Chaser options", "Timecode"}
MANAGERS = {"cuelist": "/cuelist", "effect": "/effect", "stamp": "/stamp", "button": "/virtualButton"}
COLOURS = ("red", "green", "blue", "white", "amber", "uv")
SHOW = r"C:\Users\newlevel\Documents\BlinderKitten\NewLevelChurch_claude_v5.olga"
BACKUPS = r"C:\Users\newlevel\claude_work"
SACN_ADDR = ("127.0.0.1", 5568)
LIGHTS_URL = "http://127.0.0.1:42010/api/dmx/{}"  # bk_lights.py; while it runs, only it gets the packets of SACN_ADDR


class LiveError(Exception):
    pass


# ---- pure parts

def fold(text):
    text = unicodedata.normalize("NFKD", str(text))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def split_name(name):
    """'11 - Farby' or '11 Farby' -> ('11', 'Farby'); no number -> (None, name)."""
    m = re.match(r"(\d+(?:\.\d+)?)(?:\s+-\s+|\s+)(.*)$", name)
    return (m[1], m[2]) if m else (None, name)


def pick(names, wanted, what):
    """Index of the one name that fits: by ID, then exact, then as a part; else LiveError."""
    want = fold(wanted)
    if not want:
        raise LiveError(f"empty {what} name")
    if re.fullmatch(r"\d+(\.\d+)?", want):
        tests = [lambda i, n: i is not None and float(i) == float(want)]
    else:
        tests = [lambda i, n: want in (fold(n), fold(f"{i} {n}"), fold(f"{i} - {n}")),
                 lambda i, n: want in fold(n)]
    for test in tests:
        hits = [k for k, (i, n) in enumerate(names) if test(i, n)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise LiveError(f"{what} {wanted!r} is not unique: " + ", ".join(f"{names[k][0]} {names[k][1]}" for k in hits))
    raise LiveError(f"no {what} {wanted!r}; there are: " + ", ".join(f"{i} {n}" for i, n in names))


def parse_colour(text):
    """'#RRGGBB' or 'r,g,b[,w[,a[,uv]]]' in 0..1 -> {'red': .., ...}"""
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", text)
    if m:
        numbers = [round(int(m[1][i:i + 2], 16) / 255, 4) for i in (0, 2, 4)]
    else:
        try:
            numbers = [float(x) for x in text.split(",")]
        except ValueError:
            raise LiveError(f"colour {text!r} is neither #RRGGBB nor numbers") from None
        if not 3 <= len(numbers) <= len(COLOURS) or not all(0 <= x <= 1 for x in numbers):
            raise LiveError(f"colour {text!r}: 3 to 6 numbers from 0 to 1 (R,G,B,W,A,UV)")
    return dict(zip(COLOURS, numbers))


def parse_value(text):
    """A command line value -> bool, number or text."""
    if text.lower() in ("true", "on"):
        return True
    if text.lower() in ("false", "off"):
        return False
    try:
        return int(text) if re.fullmatch(r"-?\d+", text) else float(text)
    except ValueError:
        return text


def parse_channels(words):
    out = []
    for w in words:
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", w)
        first, last = (int(m[1]), int(m[2] or m[1])) if m else (0, 0)
        if not 1 <= first <= last <= 512:
            raise LiveError(f"channel {w!r}: a number 1..512 or a range such as 13-18")
        out += range(first, last + 1)
    return out


def parse_sacn(pkt):
    """-> (universe, 512 levels) of an E1.31 data packet, else None."""
    if len(pkt) < 126 or pkt[4:16] != b"ASC-E1.17\x00\x00\x00" or pkt[125] != 0:
        return None
    return struct.unpack(">H", pkt[113:115])[0], bytes(pkt[126:638]).ljust(512, b"\x00")


def loaded_file(titles):
    """File name of the show in the title of BK's main window, 'BlinderKitten 1.0.1b99 - show.olga *'."""
    names = {m[1] for t in titles if (m := re.fullmatch(r"BlinderKitten \S+ - (.+?\.olga)(?: \*)?", t))}
    if len(names) != 1:
        raise LiveError(f"cannot tell which show BK has open, windows: {sorted(titles)}")
    return names.pop()


def window_titles():
    """Titles of the visible windows of this desktop (Windows only)."""
    import ctypes
    from ctypes import wintypes
    user32, titles = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def add(window, _):
        text = ctypes.create_unicode_buffer(512)
        if user32.IsWindowVisible(window) and user32.GetWindowTextW(window, text, 512):
            titles.append(text.value)
        return True
    user32.EnumWindows(add, 0)
    return [t for t in titles if t.startswith("BlinderKitten")]


# ---- the running show

class Show:
    def __init__(self, client):
        self.client = client

    def items(self, handle=None, query=None):
        args, out = {"limit": 200}, []
        if handle:
            args["scope"] = handle
        if query:
            args["query"] = query
        while True:
            page = self.client.call("organic_browse", args)
            out += page["items"]
            if not page.get("nextOffset"):
                return out
            args["offset"] = page["nextOffset"]

    def child(self, handle, name):
        for i in self.items(handle):
            if i["name"] == name:
                return i
        raise LiveError(f"no {name!r}; there are: " + ", ".join(i["name"] for i in self.items(handle)))

    def values(self, handle):
        return {i["name"]: i.get("value") for i in self.items(handle) if i["kind"] == "parameter"}

    def containers(self, handle):
        return [i for i in self.items(handle) if i["kind"] == "container"]

    def set(self, handle, name, value):
        p = self.child(handle, name)
        r = self.client.call("organic_set_value",
                             {"handle": p["handle"], "revision": p["revision"], "value": value})
        print(f"  {name}: {p.get('value')} -> {r.get('value')}")

    def trigger(self, handle, name):
        self.client.call("organic_trigger", {"handle": self.child(handle, name)["handle"]})
        print(f"  {name}")

    def manager(self, address):
        for i in self.items():
            if i.get("address") == address:
                return i["handle"]
        raise LiveError(f"BK has no {address}")

    def all(self, kind):
        return self.containers(self.manager(MANAGERS[kind]))

    def get(self, kind, name):
        items = self.all(kind)
        return items[pick([split_name(i["name"]) for i in items], name, kind)]

    def cues(self, cuelist):
        """[(ID, item)] of a cuelist item, in its order"""
        return [(self.values(c["handle"])["ID"], c)
                for c in self.containers(self.child(cuelist["handle"], "Cues")["handle"])]

    def cue(self, cuelist_name, cue_name):
        cuelist = self.get("cuelist", cuelist_name)
        cues = self.cues(cuelist)
        cue = cues[pick([(f"{i:g}", c["name"]) for i, c in cues], cue_name, "cue")][1]
        print(f"{cuelist['name']} / {cue['name']}")
        return cuelist, cue

    def commands(self, cue):
        return self.containers(self.child(cue["handle"], "Commands")["handle"])

    def cue_users(self, cuelist_id, cue_id):
        """[(handle, address)] of every control that names this cue"""
        found, todo = [], [self.manager(a) for a in CUE_USERS]
        while todo:
            handle = todo.pop()
            items = self.items(handle)
            values = {i["name"]: i for i in items if i["kind"] == "parameter"}
            if "Cue ID" in values and values["Cue ID"].get("value") == cue_id:
                if "Cuelist ID" in values:
                    hit = values["Cuelist ID"].get("value") == cuelist_id
                else:
                    hit = (values.get("Target ID", {}).get("value") == cuelist_id
                           and str(values.get("Target type", {}).get("value")).casefold() == "cuelist")
                if hit:
                    found.append((handle, values["Cue ID"]["address"].rsplit("/", 1)[0]))
            todo += [i["handle"] for i in items if i["kind"] == "container" and i["name"] not in NOT_CUE_USERS]
        return found

    def command_values(self, command):
        """[(channel type, item, values)] of a command"""
        out = []
        for v in self.containers(self.child(command["handle"], "Values")["handle"]):
            values = self.values(v["handle"])
            out.append((str(values.get("Channel type", "")).rsplit("/", 1)[-1], v, values))
        return out


# ---- commands

def find(show, a):
    want, hits = fold(a.text), 0
    for kind in MANAGERS:
        for i in show.all(kind):
            if want in fold(i["name"]):
                print(f"{kind}: {i['name']}")
                hits += 1
            if kind == "cuelist":
                for cue_id, cue in show.cues(i):
                    if want in fold(cue["name"]):
                        print(f"cue: {i['name']} / {cue_id:g} {cue['name']}")
                        hits += 1
    if not hits:
        raise LiveError(f"nothing has {a.text!r} in its name")


def show_object(show, a):
    if a.kind != "cue":
        item = show.get(a.kind, a.names[0])
        print(item["name"])
        for name, value in show.values(item["handle"]).items():
            print(f"  {name} = {value}")
        return
    _, cue = show.cue(*a.names)
    for n, command in enumerate(show.commands(cue), 1):
        print(f"  {n}. {command['name']}")
        for s in show.containers(show.child(command["handle"], "Selections")["handle"]):
            v = show.values(s["handle"])
            print(f"     {v.get('Target type')} {v.get('ID')}" + (f" thru {v.get('Last ID')}" if v.get("Thru") else ""))
        for channel, _, v in show.command_values(command):
            print(f"     {channel} = {v.get('Value')}" + (f" thru {v.get('Value To')}" if v.get("Thru") else ""))


def set_parameter(show, a):
    item = show.get(a.kind, a.name)
    print(item["name"])
    show.set(item["handle"], a.parameter, parse_value(a.value))


def start_stop(show, a):
    item = show.get(a.kind, a.name)
    print(item["name"])
    show.trigger(item["handle"], "Start" if a.command == "start" else "Stop")
    want = a.command == "start"
    end = time.time() + 1 + (0 if want else show.values(item["handle"])["Fade out"])  # on until faded out
    while (on := show.values(item["handle"])["is ON"]) != want and time.time() < end:
        time.sleep(0.1)
    print(f"  is ON: {on}")
    if on != want:
        raise LiveError(f"{item['name']} did not {a.command}")


def go(show, a):
    if a.cue is None and a.fade is not None:
        raise LiveError("--fade needs a cue")
    if a.cue is None:
        cuelist = show.get("cuelist", a.cuelist)
        print(cuelist["name"])
        show.trigger(cuelist["handle"], "GO")
    else:
        cuelist, cue = show.cue(a.cuelist, a.cue)
        if a.fade is None:
            show.trigger(show.child(cue["handle"], "Actions")["handle"], "GO")
        else:
            show.client.call("bk_go_cue", {"cuelist": show.values(cuelist["handle"])["ID"],
                                           "cue": show.values(cue["handle"])["ID"], "fade": a.fade})
            print(f"  GO in {a.fade:g} s")
    time.sleep(0.3)
    print(f"  is On: {show.values(cuelist['handle'])['is On']}")


def off(show, a):
    cuelist = show.get("cuelist", a.cuelist)
    print(cuelist["name"])
    show.trigger(cuelist["handle"], "OFF")


def size(show, a):
    item = show.get(a.kind, a.name)
    print(item["name"])
    show.set(item["handle"], "Size", a.size)


def autostart(show, a):
    item = show.get(a.kind, a.name)
    print(item["name"])
    for name in ("Auto start", "Auto stop") if a.kind == "cuelist" else ("Auto Start / Stop",):
        show.set(item["handle"], name, a.state == "on")


def fade(show, a):
    if a.kind == "cue":
        if len(a.args) != 3:
            raise LiveError("fade cue <cuelist> <cue> <s>")
        seconds = seconds_of(a.args[2])
        _, cue = show.cue(*a.args[:2])
        timing = show.child(cue["handle"], "Timing")["handle"]
        for name in ("HTP in fade", "HTP out fade", "LTP fade"):
            show.set(timing, name, seconds)
        return
    if len(a.args) != 3:
        raise LiveError(f"fade {a.kind} <name> <in s> <out s>")
    fade_in, fade_out = seconds_of(a.args[1]), seconds_of(a.args[2])
    item = show.get(a.kind, a.args[0])
    print(item["name"])
    show.set(item["handle"], "Fade in", fade_in)
    show.set(item["handle"], "Fade out", fade_out)


def seconds_of(text):
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0 <= value <= 3600:
        raise LiveError(f"fade {text!r}: seconds, 0 or more")
    return value


def colour(show, a):
    start, end = parse_colour(a.colour), parse_colour(a.to) if a.to else None
    if end is not None and set(end) != set(start):
        raise LiveError("the two colours of a gradient need the same number of values")
    _, cue = show.cue(a.cuelist, a.cue)
    commands = show.commands(cue)
    command = commands[pick([(str(n), c["name"]) for n, c in enumerate(commands, 1)], a.cmd, "command")]
    print(f" {command['name']}")
    held = {channel: (item, values) for channel, item, values in show.command_values(command)}
    missing = [c for c in start if c not in held]
    if missing:
        raise LiveError(f"the command does not hold {', '.join(missing)}; it holds {', '.join(held)}")
    for c in start:  # everything is checked before the first change
        if end is None and held[c][1].get("Thru"):
            raise LiveError(f"{c} is a gradient (Thru): give its end with --to")
    for c, value in start.items():
        item = held[c][0]
        print(f"  {c}")
        show.set(item["handle"], "Value", value)
        if end is not None:
            show.set(item["handle"], "Thru", True)
            show.set(item["handle"], "Value To", end[c])
    if a.go:
        show.trigger(show.child(cue["handle"], "Actions")["handle"], "GO")


def rename(show, a):
    if a.kind == "cue":
        if len(a.args) != 3:
            raise LiveError("rename cue <cuelist> <cue> <new name>")
        cue = show.cue(*a.args[:2])[1]
        r = show.client.call("organic_rename",
                             {"handle": cue["handle"], "revision": cue["revision"], "name": a.args[2]})
        print(f"  -> {r.get('name')}")
        return
    if len(a.args) != 2:
        raise LiveError(f"rename {a.kind} <name> <new name>")
    item = show.get(a.kind, a.args[0])
    print(item["name"])
    show.set(item["handle"], "Custom Text" if a.kind == "button" else "Name", a.args[1])


def reorder(show, a):
    cuelist = show.get("cuelist", a.cuelist)
    cues = show.cues(cuelist)
    old, cue = cues[pick([(f"{i:g}", c["name"]) for i, c in cues], a.cue, "cue")]
    if any(i == a.id for i, _ in cues):
        raise LiveError(f"cue ID {a.id:g} is taken: use one between two cues, e.g. {a.id + 0.5:g}")
    cuelist_id = show.values(cuelist["handle"])["ID"]
    users = show.cue_users(cuelist_id, old)
    print(f"{cuelist['name']} / {cue['name']}")
    show.set(cue["handle"], "ID", a.id)
    for handle, address in users:
        print(f" {address}")
        show.set(handle, "Cue ID", a.id)
    time.sleep(0.5)  # BK sorts the cues in its message loop
    print("  order: " + ", ".join(f"{i:g} {c['name']}" for i, c in show.cues(cuelist)))


def dmx(show, a):
    channels = parse_channels(a.channels)
    try:
        with urllib.request.urlopen(LIGHTS_URL.format(a.universe), timeout=3) as reply:
            levels = json.load(reply)["levels"]
        print({c: levels[c - 1] for c in channels})
        return
    except urllib.error.HTTPError as e:
        raise LiveError(f"bk_lights gets no data of universe {a.universe} from BK") from e
    except urllib.error.URLError as e:  # bk_lights does not run: listen here
        print(f"  bk_lights does not answer ({e.reason}), listening on {SACN_ADDR[0]}:{SACN_ADDR[1]}", file=sys.stderr)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(SACN_ADDR)
        s.settimeout(1.0)
        end = time.time() + 5
        while time.time() < end:
            try:
                got = parse_sacn(s.recv(1024))
            except TimeoutError:
                continue
            if got and got[0] == a.universe:
                print({c: got[1][c - 1] for c in channels})
                return
    raise LiveError(f"no sACN data of universe {a.universe} on {SACN_ADDR[0]}:{SACN_ADDR[1]} within 5 s")


def save(show, a):
    if not re.fullmatch(r"[\w-]+", a.what):
        raise LiveError("<what> is one word for the backup name, e.g. pastor-off")
    # a loopback copy or an old backup has the same cuelists: only the open file tells them apart
    loaded = loaded_file(window_titles())
    if loaded.casefold() != os.path.basename(a.show).casefold():
        raise LiveError(f"BK has {loaded} open, not {a.show}: not saved")
    stem = os.path.splitext(os.path.basename(a.show))[0]
    backup = os.path.join(a.backups, f"{stem}.before-{a.what}.olga")
    if os.path.exists(backup):
        raise LiveError(f"{backup} exists already: choose another word")
    shutil.copy2(a.show, backup)
    print(f"backup {backup}")
    print(f"saved {show.client.call('bk_save', {'path': os.path.abspath(a.show)})['path']}")


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=42002)
    ap.add_argument("--token-file", default=None)
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, run, *args):
        p = sub.add_parser(name)
        p.set_defaults(run=run)
        for arg, options in args:
            p.add_argument(arg, **options)
        return p

    kinds, movers = {"choices": list(MANAGERS)}, {"choices": ["effect", "stamp"]}
    add("find", find, ("text", {}))
    add("show", show_object, ("kind", {"choices": [*MANAGERS, "cue"]}), ("names", {"nargs": "+"}))
    add("set", set_parameter, ("kind", kinds), ("name", {}), ("parameter", {}), ("value", {}))
    add("start", start_stop, ("kind", movers), ("name", {}))
    add("stop", start_stop, ("kind", movers), ("name", {}))
    add("go", go, ("cuelist", {}), ("cue", {"nargs": "?"}),
        ("--fade", {"type": float, "help": "seconds instead of the fade of the cue"}))
    add("off", off, ("cuelist", {}))
    add("size", size, ("kind", movers), ("name", {}), ("size", {"type": float}))
    add("autostart", autostart, ("kind", {"choices": ["effect", "stamp", "cuelist"]}), ("name", {}),
        ("state", {"choices": ["on", "off"]}))
    add("fade", fade, ("kind", {"choices": ["effect", "stamp", "cue"]}), ("args", {"nargs": "+"}))
    add("colour", colour, ("cuelist", {}), ("cue", {}), ("cmd", {}), ("colour", {}),
        ("--to", {}), ("--go", {"action": "store_true"}))
    add("rename", rename, ("kind", {"choices": [*MANAGERS, "cue"]}), ("args", {"nargs": "+"}))
    add("reorder", reorder, ("cuelist", {}), ("cue", {}), ("id", {"type": float}))
    add("dmx", dmx, ("universe", {"type": int}), ("channels", {"nargs": "+"}))
    add("save", save, ("what", {}), ("--show", {"default": SHOW}), ("--backups", {"default": BACKUPS}))
    return ap


def main(argv=None):
    ap = parser()
    a = ap.parse_args(argv)
    if a.command == "show" and len(a.names) != (2 if a.kind == "cue" else 1):
        ap.error("show cue <cuelist> <cue>, or show <kind> <name>")
    try:
        show = None
        if a.command != "dmx":
            with open(a.token_file or bk_mcp.default_token_file(), encoding="utf-8") as f:
                show = Show(bk_mcp.Client(f.read().strip(), a.port).connect())
        a.run(show, a)
    except (LiveError, bk_mcp.McpError, OSError, ValueError) as e:
        print(f"bk_live: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
