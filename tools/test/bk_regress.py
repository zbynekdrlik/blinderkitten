"""DMX regression test: does our patched BK output exactly what the original BK outputs? (#21)

Runs ONE BlinderKitten exe with a mk_loopback.py copy of the show, drives a fixed scenario over
OSC (UDP 42000) and records the Art-Net it sends on 127.0.0.1:16454-16465. Run it once with the
unpatched build and once with ours, then compare the two recordings.

    bk_regress.py settings <out BlinderKitten.settings> [--mcp]
    bk_regress.py record <BlinderKitten.exe> <show.olga> <out.json>
    bk_regress.py compare <baseline.json> <patched.json> [--tol N]
    bk_regress.py startup <BlinderKitten.exe> <show.olga> <seconds>
    bk_regress.py mcp <BlinderKitten.exe> <show.olga>

Scenario (from the show itself): DEFAULT-style warmup, then every cuelist: go, record, off;
then with cuelist 10 on, every effect and carousel: start, record, stop; then grandmaster 50 %.
A step's record is, per universe and channel, the min and max value over the record window.

compare fails (exit 1) when any channel's min or max differs by more than --tol (default 4),
when a step exists in one recording only, or when the baseline never lit anything (a run in
which BK did not really play the show must never pass).

startup records what BK sends while it opens the show and exits 1 on a blink to black before
the first lit frame (the #19 check; see startup_frames.py).

mcp starts the patched BK with MCP enabled and, through tools/bk_mcp.py, lists the tools, finds
the effect manager, creates an effect, checks it is there, removes it again. Exit 1 on any failure.
"""
import json
import os
import select
import socket
import struct
import subprocess
import sys
import time

OSC_ADDR = ("127.0.0.1", 42000)
PORTS = range(16454, 16466)
SETTLE, REC, AFTER = 1.0, 1.5, 0.7


# ---------- pure parts (unit-tested) ----------

def osc_message(addr, *floats):
    def pad(b):
        return b + b"\x00" * (4 - len(b) % 4)
    tags = "," + "f" * len(floats)
    return pad(addr.encode()) + pad(tags.encode()) + b"".join(struct.pack(">f", f) for f in floats)


def parse_artnet(pkt):
    """(universe, 512-byte dmx) for an ArtDmx packet, else None."""
    if not pkt.startswith(b"Art-Net\0") or pkt[8:10] != b"\x00\x50":
        return None
    universe = pkt[14] | (pkt[15] << 8)
    length = (pkt[16] << 8) | pkt[17]
    dmx = pkt[18:18 + length]
    return universe, dmx + b"\x00" * (512 - len(dmx))


def item_ids(show, key):
    ids = []
    for it in show.get(key, {}).get("items", []):
        p = {x.get("controlAddress"): x.get("value") for x in it.get("parameters", [])}
        if isinstance(p.get("/id"), int):
            ids.append(p["/id"])
    return sorted(set(ids))


def scenario(show):
    """List of steps: (name, [osc commands before record], [osc commands after record])."""
    steps = []
    cuelists = item_ids(show, "cuelist")
    for c in cuelists:
        steps.append((f"cuelist {c}", [(f"/cuelist/{c}/go",)], [(f"/cuelist/{c}/off",)]))
    base = [("/cuelist/10/go",)] if 10 in cuelists else []
    base_off = [("/cuelist/10/off",)] if 10 in cuelists else []
    for e in item_ids(show, "effect"):
        steps.append((f"effect {e}", base + [(f"/effect/{e}/start",)], [(f"/effect/{e}/stop",)] + base_off))
    for k in item_ids(show, "carousel"):
        steps.append((f"carousel {k}", base + [(f"/carousel/{k}/start",)], [(f"/carousel/{k}/stop",)] + base_off))
    steps.append(("grandmaster 0.5", base + [("/grandmaster", 0.5)], [("/grandmaster", 1.0)] + base_off))
    return steps


def envelope(frames):
    """frames: list of (port, universe, dmx). -> {"port/universe": [mins, maxs]}."""
    env = {}
    for port, uni, dmx in frames:
        key = f"{port}/{uni}"
        if key not in env:
            env[key] = [list(dmx), list(dmx)]
        else:
            lo, hi = env[key]
            for i, v in enumerate(dmx):
                lo[i] = min(lo[i], v)
                hi[i] = max(hi[i], v)
    return env


def compare(base, patched, tol=4):
    """-> list of difference strings (empty = same output)."""
    diffs = []
    if not any(any(hi) for step in base.values() for _, hi in step.values()):
        diffs.append("baseline never lit any channel: BK did not play the show")
    for name in sorted(set(base) | set(patched)):
        if name not in base or name not in patched:
            diffs.append(f"{name}: only in {'patched' if name not in base else 'baseline'}")
            continue
        a, b = base[name], patched[name]
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                if any(any(x) for x in (a.get(key) or b.get(key))):
                    diffs.append(f"{name} {key}: universe sent by one build only")
                continue
            for which, (la, lb) in (("min", (a[key][0], b[key][0])), ("max", (a[key][1], b[key][1]))):
                bad = [(i + 1, x, y) for i, (x, y) in enumerate(zip(la, lb)) if abs(x - y) > tol]
                if bad:
                    diffs.append(f"{name} {key} {which}: {len(bad)} channels differ, first {bad[:5]}")
    return diffs


def settings_xml(mcp=False):
    """A BlinderKitten.settings for a test PC: no update check, no autosave prompt, software
    renderer, OSC remote control on (and MCP on for the patched build)."""
    containers = {
        "startupAndUpdate": {"parameters": [
            {"value": False, "controlAddress": "/checkUpdatesOnStartup"},
            {"value": False, "controlAddress": "/updateHelpOnStartup"}]},
        "interface": {"parameters": [{"value": False, "controlAddress": "/useOpenGLRenderer"}]},
        "saveAndLoad": {"parameters": [
            {"value": False, "controlAddress": "/enableAuto_save"},
            {"value": False, "controlAddress": "/askToRestoreOnStartup"}]},
        "oscRemoteControl": {"parameters": [{"value": True, "controlAddress": "/enabled"}]},
    }
    if mcp:
        containers["mcp"] = {"parameters": [{"value": True, "controlAddress": "/enabled"}]}
    gs = json.dumps({"containers": containers})
    esc = gs.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n\n<PROPERTIES>\n'
            '  <VALUE name="lastVersion" val="1.0.1b99"/>\n'
            f'  <VALUE name="globalSettings" val="{esc}"/>\n</PROPERTIES>\n')


# ---------- running BK ----------

def open_sockets():
    socks = []
    for p in PORTS:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", p))
        s.setblocking(False)
        socks.append((p, s))
    return socks


def collect(socks, seconds):
    frames, end = [], time.time() + seconds
    while (left := end - time.time()) > 0:
        ready, _, _ = select.select([s for _, s in socks], [], [], min(left, 0.2))
        for p, s in socks:
            if s in ready:
                while True:
                    try:
                        pkt = s.recv(1024)
                    except BlockingIOError:
                        break
                    r = parse_artnet(pkt)
                    if r:
                        frames.append((p, r[0], r[1]))
    return frames


def launch(exe, show):
    print(f"launch {exe} {show}", flush=True)
    return subprocess.Popen([exe, os.path.abspath(show)], cwd=os.path.dirname(os.path.abspath(exe)))


def wait_for_output(socks, proc, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise SystemExit(f"BK exited with code {proc.returncode} before sending DMX")
        if collect(socks, 1.0):
            return
    raise SystemExit(f"BK sent no Art-Net within {timeout} s")


def record(exe, show, out):
    with open(show, encoding="utf-8") as f:
        steps = scenario(json.load(f))
    socks = open_sockets()
    osc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)  # let the show finish loading
        result = {}
        for name, before, after in steps:
            for cmd in before:
                osc.sendto(osc_message(*cmd), OSC_ADDR)
            collect(socks, SETTLE)
            env = envelope(collect(socks, REC))
            for cmd in after:
                osc.sendto(osc_message(*cmd), OSC_ADDR)
            collect(socks, AFTER)
            lit = sum(1 for _, hi in env.values() for v in hi if v)
            print(f"{name}: {len(env)} universes, {lit} channels lit", flush=True)
            if proc.poll() is not None:
                raise SystemExit(f"BK exited with code {proc.returncode} during '{name}'")
            result[name] = env
    finally:
        proc.kill()
        proc.wait()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f)
    print(f"recorded {len(result)} steps to {out}")


def startup(exe, show, seconds):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from startup_frames import summary
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        frames = collect(socks, seconds)
    finally:
        proc.kill()
        proc.wait()
    main_uni = [dmx for p, _, dmx in frames if p == PORTS[0]]
    r = summary(main_uni)
    print(r)
    return 1 if r["blink"] else 0


def find(client, query, scope=None, address=None):
    args = {"query": query, "limit": 200}
    if scope:
        args["scope"] = scope
    items = client.call("organic_browse", args)["items"]
    for it in items:
        if address is None or it.get("address") == address:
            return it
    raise SystemExit(f"organic_browse found no {query!r} ({address}) in {[i.get('address') for i in items]}")


def mcp_check(exe, show):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        token_file = bk_mcp.default_token_file()
        end = time.time() + 30
        while not os.path.exists(token_file) and time.time() < end:
            time.sleep(0.5)
        with open(token_file, encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        tools = client.tools()
        print(f"{len(tools)} tools: {', '.join(tools)}")
        missing = {"organic_browse", "organic_create", "organic_remove", "organic_set_value", "bk_configure", "bk_save"} - set(tools)
        if missing:
            raise SystemExit(f"missing tools: {sorted(missing)}")
        manager = find(client, "Effect", address="/effect")
        types = client.call("organic_types", {"handle": manager["handle"]})
        print("effect types:", json.dumps(types)[:300])
        type_name = (types.get("types") or [{}])[0].get("type", "Effect")
        manager = client.call("organic_inspect", {"handle": manager["handle"]})
        created = client.call("organic_create", {"handle": manager["handle"], "revision": manager["revision"],
                                                 "type": type_name, "name": "MCP regress"})
        print("created", created.get("address"), created.get("name"))
        found = find(client, "MCP regress", scope=manager["handle"])
        if found["handle"] != created["handle"]:
            raise SystemExit("created effect not found under the effect manager")
        client.call("organic_remove", {"handle": found["handle"], "revision": found["revision"]})
        try:
            find(client, "MCP regress", scope=manager["handle"])
        except SystemExit:
            print("removed again: OK")
            return 0
        raise SystemExit("effect still there after organic_remove")
    finally:
        proc.kill()
        proc.wait()


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "settings":
        with open(argv[1], "w", encoding="utf-8") as f:
            f.write(settings_xml("--mcp" in argv))
        return 0
    if cmd == "record":
        record(argv[1], argv[2], argv[3])
        return 0
    if cmd == "compare":
        tol = int(argv[argv.index("--tol") + 1]) if "--tol" in argv else 4
        with open(argv[1], encoding="utf-8") as f:
            base = json.load(f)
        with open(argv[2], encoding="utf-8") as f:
            patched = json.load(f)
        diffs = compare(base, patched, tol)
        for d in diffs:
            print("DIFF", d)
        print(f"{len(base)} steps compared, {len(diffs)} differences")
        return 1 if diffs else 0
    if cmd == "startup":
        return startup(argv[1], argv[2], float(argv[3]))
    if cmd == "mcp":
        return mcp_check(argv[1], argv[2])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
