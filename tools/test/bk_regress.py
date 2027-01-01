"""DMX regression test: does our patched BK output exactly what the original BK outputs? (#21)

Runs ONE BlinderKitten exe with a mk_loopback.py copy of the show, drives a fixed scenario over
OSC (UDP 42000) and records the Art-Net it sends on 127.0.0.1:16454-16465. Run it once with the
unpatched build and once with ours, then compare the two recordings.

    bk_regress.py settings <out BlinderKitten.settings> [--mcp]
    bk_regress.py record <BlinderKitten.exe> <show.olga> <out.json>
    bk_regress.py compare <baseline.json> <patched.json> [--tol N]
    bk_regress.py startup <BlinderKitten.exe> <show.olga> <seconds> [screenshot label]
    bk_regress.py mcp <BlinderKitten.exe> <show.olga>
    bk_regress.py mcp-starts <BlinderKitten.exe> <show.olga> <times>
    bk_regress.py quit <BlinderKitten.exe> <show.olga> [screenshot label]
    bk_regress.py go-tasks <in.olga> <out.olga> <cuelist> <first-last> [<first-last> ...]
    bk_regress.py restart <BlinderKitten.exe> <show.olga>
    bk_regress.py reload <BlinderKitten.exe> <show.olga>
    bk_regress.py phase <BlinderKitten.exe> <show.olga>
    bk_regress.py glide <BlinderKitten.exe> <show.olga>
    bk_regress.py midi-quit <BlinderKitten.exe> <show.olga>
    bk_regress.py midi-replug <BlinderKitten.exe> <show.olga>
    bk_regress.py priority <BlinderKitten.exe> <show.olga>
    bk_regress.py live <BlinderKitten.exe> <show.olga>
    bk_regress.py features <BlinderKitten.exe> <show.olga>
    bk_regress.py thru <BlinderKitten.exe> <show.olga> <out.olga>

Scenario (from the show itself): every cuelist: go, wait until the fade has ended (no DMX
change for 0.5 s), record 1.5 s, off; then cuelist 10 on for the rest: every effect and carousel
started, its fade in waited out, 3 cycles recorded (from its speed, 3 s to 15 s), stopped;
then grandmaster 50 %. After every step the output must stand still again before the next one.
A fixed window cut fades and effect cycles at random points (run 48394394208: cuelist 2 has a
2 s fade, effect 208 a 2 s cycle), so the two builds differed only by when sampling started.
A step's record is, per universe and channel, the min and max value over the record window.

compare fails (exit 1) when any channel's min or max differs by more than --tol (default 4),
when a step exists in one recording only, or when the baseline never lit anything (a run in
which BK did not really play the show must never pass).

startup records what BK sends while it opens the show and exits 1 on a blink to black before
the first lit frame (the #19 check; see startup_frames.py).

mcp starts the patched BK with MCP enabled and, through tools/bk_mcp.py, lists the tools, finds
the effect manager, creates an effect, checks it is there, removes it again. Exit 1 on any failure.

quit opens the show, closes BK like its window close button and exits 1 unless BK ends with
exit code 0 within 60 s (File > Quit crashed 0xc0000005 on songs-snv).

restart is the owner's rule "a BK restart must not show any blackout" (#19): the Art-Net node holds
the last frame BK sent, so (start) the very first frame BK sends must already be the settled look
and (quit) no frame sent after the close request may be darker than the look before it. go-tasks
makes the show for it: the first cue of <cuelist> also starts other cuelists, like the live show,
where the colour cuelist faded up from black after the start.

reload opens the show again over the running one (a second BlinderKitten.exe hands its file to the
running BK), also while the output is still held: no frame may be darker and the output must come
back. Then it opens a damaged show and adds an output: BK must send again, not stay held.

phase checks that effects follow the tap-tempo beat (#31): two effects are tapped together, started
0.37 s apart, and must stand at the same point of their cycle ("Current Position").

glide taps the tempo while two effects of 4 beats per cycle run: neither may jump or restart, and
one cycle later both must stand on the tapped beat, the first tap being beat 1 (#36). Then the same for
a tempo given as a number over bk-patch/0010 (#56). chase ... given does that for a chaser.

live runs every editing command of tools/bk_live.py on the running BK and reads the saved show back (#26),
and starts cues with a given fade over bk-patch/0009, watching the DMX on the way (#49), and gives a tempo
through tools/bk_scenes.py (#56).

midi-quit closes BK while pads of a virtual MIDI controller are pressed; BK must exit with code 0
(#30: the MIDI thread used panels that the close had already deleted).

midi-replug takes a virtual MIDI controller away and gives it back while BK runs: every button light
must come back, also one that changed meanwhile, and once more after 2 s for a controller that was
still starting (#61). A pad works again too, and a show saved while the controller is away keeps it.
All of it once more with a second controller that stays: Windows then keeps its old list for BK.

priority sets the class RealTime on the running BK from outside, as Windows' MIDI driver wdmaud2.drv does
from inside when BK opens a controller: BK must stay at AboveNormal, below Arena (#65).

features checks bk-patch/0004 over MCP: a virtual button with the target type Stamp switches a stamp
on and off (#20), and two sACN outputs to a host name arrive as two different E1.31 sources (#27).

thru adds three pass-through outputs to the main interface over MCP, each must send exactly the main
universe, also after the show is saved and BK is started again with it (#27).
"""
import contextlib
import itertools
import json
import os
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request

OSC_ADDR = ("127.0.0.1", 42000)
PORTS = range(16454, 16466)
THRU_PORTS = range(16470, 16473)
SACN_PORT = 15568  # a free port for the sACN check, not the real 5568
REC = 1.5  # record window of a step whose output stands still (a cuelist)
MARGIN = 0.3  # added to every fade in and effect cycle
REC_MAX = 15.0  # longest record window, for very slow effects
CYCLES, REC_RUN_MIN = 3, 3.0  # an effect records 3 cycles and at least 3 s: frames land on other
                              # phases each cycle, so the max finds the real peak (effect 31, run
                              # 48407381304: 1 cycle of 1.4 s caught its peak as 242 or 250)
QUIET, STABLE_MAX = 0.5, 10.0  # "stable" = no DMX change for QUIET s; give up after STABLE_MAX s
BK_DEFAULT_SPEED = 5.0  # Effect/Carousel "Speed" default, cycles per minute (not saved when left)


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


def items_by_id(show, key):
    """{id: {controlAddress: value}} of a show's cuelists, effects or carousels."""
    out = {}
    for it in show.get(key, {}).get("items", []):
        p = {x.get("controlAddress"): x.get("value") for x in it.get("parameters", [])}
        if isinstance(p.get("/id"), int):
            out[p["/id"]] = p
    return out


def item_ids(show, key):
    return sorted(items_by_id(show, key))


def running_step(kind, item_id, params):
    """An effect or carousel step: wait out its fade in, then record one full cycle."""
    settle = float(params.get("/fadeIn", 0)) + MARGIN
    speed = float(params.get("/speed", BK_DEFAULT_SPEED))
    rec = min(max(CYCLES * 60.0 / speed, REC_RUN_MIN) + MARGIN, REC_MAX) if speed > 0 else REC_MAX
    return (f"{kind} {item_id}", [(f"/{kind}/{item_id}/start",)], [(f"/{kind}/{item_id}/stop",)], settle, rec)


def scenario(show):
    """Steps: (name, [osc before], [osc after], settle, rec). settle None = wait until the DMX
    output stands still (a cue fade has ended); a number = wait that long (an effect never stands
    still, so it waits its fade in). After every step the recorder waits for the output to stand
    still again, so each step starts from the same state."""
    steps = []
    cuelists = item_ids(show, "cuelist")
    for c in cuelists:
        steps.append((f"cuelist {c}", [(f"/cuelist/{c}/go",)], [(f"/cuelist/{c}/off",)], None, REC))
    base = 10 in cuelists
    if base:
        steps.append(("base cuelist 10", [("/cuelist/10/go",)], [], None, REC))
    for kind in ("effect", "carousel"):
        for i, params in sorted(items_by_id(show, kind).items()):
            steps.append(running_step(kind, i, params))
    steps.append(("grandmaster 0.5", [("/grandmaster", 0.5)], [("/grandmaster", 1.0)], None, REC))
    if base:
        steps.append(("base off", [("/cuelist/10/off",)], [], None, REC))
    return steps


def record_seconds(settle, rec, waited):
    """A cuelist that never stood still (settle None, waited STABLE_MAX) runs on its own: cuelist 43
    lights one random beam at a time and 1.5 s can miss a beam, so it gets the longest window."""
    return REC_MAX if settle is None and waited >= STABLE_MAX else rec


def phase_diff(a, b):
    """Distance of two cycle positions (0..1) on the circle: 0.95 and 0.02 are 0.07 apart."""
    d = abs(a - b) % 1.0
    return min(d, 1.0 - d)


def unchanged(last, frames):
    """Update last ({"port/uni": dmx}) with frames; True when no universe changed or appeared."""
    same = True
    for port, uni, dmx in frames:
        key = f"{port}/{uni}"
        if last.get(key) != dmx:
            last[key] = dmx
            same = False
    return same


def envelope(frames):
    """frames: list of (port, universe, dmx). -> {"port/universe": [mins, maxs, steps]}, where
    steps is the largest change between two frames in a row: how far apart two samplings of the
    same signal can land."""
    env, last = {}, {}
    for port, uni, dmx in frames:
        key = f"{port}/{uni}"
        if key not in env:
            env[key] = [list(dmx), list(dmx), [0] * len(dmx)]
        else:
            lo, hi, st = env[key]
            prev = last[key]
            for i, v in enumerate(dmx):
                lo[i] = min(lo[i], v)
                hi[i] = max(hi[i], v)
                st[i] = max(st[i], abs(v - prev[i]))
        last[key] = dmx
    return env


def arrived_late(frames):
    """True when the frames show one move to a new look and nothing else: every changing channel only
    rises or only falls. The Go of that step was served after the wait for a still output ended (run
    51051169777, cuelist 76: 0 for a moment, then 216). A dark flash goes away and comes back: False."""
    last, way = {}, {}
    for port, uni, dmx in frames:
        prev = last.get((port, uni))
        if prev is not None and prev != dmx:
            for i, (x, y) in enumerate(zip(prev, dmx)):
                if x != y and way.setdefault((port, uni, i), y > x) != (y > x):
                    return False
        last[(port, uni)] = dmx
    return bool(way)


def compare(base, patched, tol=4):
    """-> list of difference strings (empty = same output). A channel may differ by tol, or by
    the largest frame-to-frame step BOTH builds recorded on it (the smaller one, so a channel
    that is dead or still in one build keeps the plain tolerance): a fast effect peak sampled at
    another moment (effect 31, run 48420898795: max 250 vs 255 with steps of 40)."""
    diffs = []
    if not any(any(env[1]) for step in base.values() for env in step.values()):
        diffs.append("baseline never lit any channel: BK did not play the show")
    for name in sorted(set(base) | set(patched)):
        if name not in base or name not in patched:
            diffs.append(f"{name}: only in {'patched' if name not in base else 'baseline'}")
            continue
        a, b = base[name], patched[name]
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                if any(any(x) for x in (a.get(key) or b.get(key))[:2]):
                    diffs.append(f"{name} {key}: universe sent by one build only")
                continue
            sa = a[key][2] if len(a[key]) > 2 else [0] * len(a[key][0])
            sb = b[key][2] if len(b[key]) > 2 else [0] * len(b[key][0])
            for which, (la, lb) in (("min", (a[key][0], b[key][0])), ("max", (a[key][1], b[key][1]))):
                bad = [(i + 1, x, y) for i, (x, y) in enumerate(zip(la, lb))
                       if abs(x - y) > max(tol, min(sa[i], sb[i]))]
                if bad:
                    diffs.append(f"{name} {key} {which}: {len(bad)} channels differ, first {bad[:5]}")
    return diffs


def parse_sacn(pkt):
    """-> (universe, cid, source name) of an E1.31 data packet, else None."""
    if len(pkt) < 126 or pkt[4:16] != b"ASC-E1.17\x00\x00\x00":
        return None
    return (struct.unpack(">H", pkt[113:115])[0], bytes(pkt[22:38]),
            pkt[44:108].split(b"\x00")[0].decode("utf-8"))


def darker(reference, frames, tol=10):
    """Channels that a later frame shows darker than the reference look.
    reference: {port: dmx}, frames: [(port, universe, dmx)]; -> {(port, channel): (reference, lowest)}"""
    out = {}
    for port, _, dmx in frames:
        for i, (ref, v) in enumerate(zip(reference.get(port, b""), dmx)):
            if ref - v > tol:
                key = (port, i + 1)
                out[key] = (ref, min(v, out.get(key, (ref, 255))[1]))
    return out


def crossfade(before, frames, after):
    """How DMX went from one standing state to another. frames = [(time, {universe: levels})] ->
    (time of the first change, time of the last one, channels that left the way between the two)"""
    first = last = None
    astray = set()
    for t, state in frames:
        for u, levels in state.items():
            a, b = before.get(u), after.get(u)
            if a is None or b is None:
                continue
            if levels != a and first is None:
                first = t
            if levels != b:
                last = t
            astray |= {(u, i + 1) for i, (x, y, z) in enumerate(zip(a, levels, b))
                       if not min(x, z) - 1 <= y <= max(x, z) + 1}
    return first, last, sorted(astray)


def add_go_tasks(show, cuelist_id, ranges):
    """The first cue of the cuelist also goes the cuelists first..last of every range."""
    cl = next(c for c in show["cuelist"]["items"] if c["niceName"].split(" - ")[0] == str(cuelist_id))
    tasks = cl["containers"]["cues"]["items"][0]["containers"].setdefault("tasks", {}).setdefault("items", [])
    for first, last in ranges:
        tasks.append({"parameters": [{"value": first, "hexMode": False, "controlAddress": "/targetID"},
                                     {"value": True, "controlAddress": "/targetThru"},
                                     {"value": last, "hexMode": False, "controlAddress": "/targetIDTo"}],
                      "niceName": f"Go cuelist {first} thru {last}", "type": "Task"})
    return show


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


# BK must not inherit the runner's error mode: with SEM_NOGPFAULTERRORBOX inherited, the start
# crash 0xC0000409 left no WER dump and no WER event (runs 48444836149, 48452996108). Under cdb
# BK stalled instead (run 48457232868), so the crash is caught by WER LocalDumps, not a debugger.
CREATE_DEFAULT_ERROR_MODE = 0x04000000


def launch(exe, show):
    print(f"launch {exe} {show}", flush=True)
    flags = CREATE_DEFAULT_ERROR_MODE if os.name == "nt" else 0
    return subprocess.Popen([exe, os.path.abspath(show)], cwd=os.path.dirname(os.path.abspath(exe)),
                            stdin=subprocess.DEVNULL, creationflags=flags)


def wait_for_output(socks, proc, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            raise SystemExit(f"BK exited with code {proc.returncode:#x} before sending DMX")
        if collect(socks, 1.0):
            return
    raise SystemExit(f"BK sent no Art-Net within {timeout} s")


def wait_stable(socks):
    """Wait until no universe changes for QUIET s (at most STABLE_MAX s); -> seconds waited.
    A step that never stands still (a chaser cuelist) just waits STABLE_MAX."""
    start = time.time()
    last, quiet_since = {}, time.time()
    while time.time() - start < STABLE_MAX:
        if not unchanged(last, collect(socks, 0.1)):
            quiet_since = time.time()
        elif time.time() - quiet_since >= QUIET:
            break
    return time.time() - start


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
        wait_stable(socks)
        for name, before, after, settle, rec in steps:
            for attempt in (1, 2):
                for cmd in before:
                    osc.sendto(osc_message(*cmd), OSC_ADDR)
                if settle is None:
                    waited = wait_stable(socks)
                else:
                    collect(socks, settle)
                    waited = settle
                rec_s = record_seconds(settle, rec, waited)
                frames = collect(socks, rec_s)
                # a build that is late every time is late in the second try too, and that one counts
                if attempt == 2 or settle is not None or waited >= STABLE_MAX or not arrived_late(frames):
                    break
                print(f"{name}: the look arrived only while recording, the step runs again", flush=True)
                for cmd in after:
                    osc.sendto(osc_message(*cmd), OSC_ADDR)
                wait_stable(socks)
            env = envelope(frames)
            for cmd in after:
                osc.sendto(osc_message(*cmd), OSC_ADDR)
            wait_stable(socks)
            lit = sum(1 for e in env.values() for v in e[1] if v)
            print(f"{name}: settled {waited:.1f} s, recorded {rec_s:.1f} s, {len(env)} universes, "
                  f"{lit} channels lit", flush=True)
            if proc.poll() is not None:
                raise SystemExit(f"BK exited with code {proc.returncode:#x} during '{name}'")
            result[name] = env
    finally:
        proc.kill()
        proc.wait()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f)
    print(f"recorded {len(result)} steps to {out}")


def bk_state(proc, label):
    """Print whether BK still runs and its window titles (a dialog shows up as a title), and save
    a screenshot to run/<label>.png, for the CI log and artifact."""
    print(f"BK {'running' if proc.poll() is None else f'exited with code {proc.returncode:#x}'}", flush=True)
    if os.name != "nt":
        return
    ps = ("Get-Process BlinderKitten -ErrorAction SilentlyContinue | Format-Table Id,Responding,MainWindowTitle -AutoSize; "
          "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
          "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
          "[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
          f"$bmp.Save('run/{label}.png')")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def startup(exe, show, seconds, label):
    """0 = no blink, 1 = blink to black before the first lit frame, 2 = BK sent no Art-Net at all
    (no proof either way)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from startup_frames import summary
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        frames = collect(socks, seconds)
        bk_state(proc, label)
    finally:
        proc.kill()
        proc.wait()
    main_uni = [dmx for p, _, dmx in frames if p == PORTS[0]]
    r = summary(main_uni)
    print(r)
    if not main_uni:
        print(f"BK sent no Art-Net on {PORTS[0]} in {seconds} s")
        return 2
    return 1 if r["blink"] else 0


def close_gently(proc):
    """Ask BK to close like its window close button: WM_CLOSE (taskkill without /F) on Windows."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid)], check=True)
    else:
        proc.terminate()


def quit_check(exe, show, label, timeout=60):
    """Open the show, close BK the normal way; 0 = BK exited with code 0 within timeout s.
    The operator's File > Quit crashed 0xc0000005 in both the official and the patched build."""
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)  # let the show finish loading
        close_gently(proc)
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            bk_state(proc, label)
            print(f"BK still running {timeout} s after the close request")
            return 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    print(f"BK exited with code {proc.returncode:#x} after the close request", flush=True)
    return 0 if proc.returncode == 0 else 1


def notes_of(data):
    """The note messages (channel 1-16, note, velocity) in MIDI bytes; note off = velocity 0."""
    out, i = [], 0
    while i < len(data):
        kind = data[i] & 0xF0
        if kind in (0x80, 0x90) and i + 2 < len(data):
            out.append(((data[i] & 0x0F) + 1, data[i + 1], data[i + 2] if kind == 0x90 else 0))
        i += 1 if data[i] < 0x80 or kind == 0xF0 else 2 if kind in (0xC0, 0xD0) else 3
    return out


def lights_wrong(want, heard, changed):
    """What is wrong with the lights of a controller that was plugged in again; want = {note: (channel,
    velocity)}, heard = (seconds since the return, channel, note, velocity)."""
    first, last = {}, {}
    for t, ch, note, vel in heard:
        (first if t < 1.5 else last)[note] = (ch, vel)
    return [f"{when}: note {n} is {got.get(n, 'dark')}, should be {v}"
            for when, got in (("at once", first), ("after its start", last))
            for n, v in sorted(want.items()) if got.get(n) != v] + (
        ["the light that changed while unplugged is not among them"] if not changed <= set(want) else [])


class VirtualMidi:
    """A virtual MIDI controller for BK, from the teVirtualMIDI driver that loopMIDI installs."""

    def __init__(self, name, lights=False):
        """lights = also be an output of BK: self.heard gets (time, channel, note, velocity)."""
        import ctypes
        self.ct = ctypes
        self.dll = ctypes.WinDLL("teVirtualMIDI64.dll", use_last_error=True)
        self.dll.virtualMIDICreatePortEx2.restype = ctypes.c_void_p
        self.dll.virtualMIDICreatePortEx2.argtypes = [
            ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
        self.dll.virtualMIDISendData.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        self.dll.virtualMIDIGetProcesses.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(ctypes.c_uint32)]
        self.dll.virtualMIDIClosePort.argtypes = [ctypes.c_void_p]
        self.port = self.dll.virtualMIDICreatePortEx2(name, None, None, 65535, 1)
        if not self.port:
            raise SystemExit(f"no virtual MIDI port: error {ctypes.get_last_error()}")
        end = time.time() + 20  # the port is a new device: Windows needs a moment to list it
        while not (found := self.interface_id(name)) or lights and not self.interface_id(name, out=True):
            if time.time() > end:
                raise SystemExit(f"Windows does not list the MIDI device {name!r}, only {self.listed}")
            time.sleep(0.5)
        self.id = found
        print(f"virtual MIDI input {self.id}", flush=True)
        self.heard = []
        if lights:
            self.out_id = self.interface_id(name, out=True)
            print(f"virtual MIDI output {self.out_id}", flush=True)
            self.dll.virtualMIDIGetData.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32)]
            threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:  # ends with the process (midi_port)
            data, size = self.ct.create_string_buffer(65535), self.ct.c_uint32(65535)
            if not self.dll.virtualMIDIGetData(self.port, data, self.ct.byref(size)):
                return
            self.heard += [(time.time(), *n) for n in notes_of(data.raw[:size.value])]

    def interface_id(self, name, out=False):
        """The device id BK (JUCE) stores in a show: the device interface path, else the name;
        None = not listed."""
        ct, mm = self.ct, self.ct.WinDLL("winmm")

        class Caps(ct.Structure):
            _fields_ = [  # noqa: RUF012
                        ("mid", ct.c_uint16), ("pid", ct.c_uint16), ("version", ct.c_uint32),
                        ("name", ct.c_wchar * 32), ("support", ct.c_uint32), ("more", ct.c_uint32 * 2)]
        if out:
            count, get_caps, message = mm.midiOutGetNumDevs, mm.midiOutGetDevCapsW, mm.midiOutMessage
        else:
            count, get_caps, message = mm.midiInGetNumDevs, mm.midiInGetDevCapsW, mm.midiInMessage
        message.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_void_p, ct.c_void_p]
        self.listed = []
        for i in range(count()):
            caps = Caps()
            error = get_caps(i, ct.byref(caps), ct.sizeof(caps) if out else ct.sizeof(caps) - 8)
            self.listed.append(caps.name or f"error {error}")
            if error or caps.name != name[:31]:
                continue
            path = ct.create_unicode_buffer(512)
            if message(i, 0x080C, ct.addressof(path), ct.sizeof(path)) == 0 and path.value:
                return path.value
            return name
        return None

    def used_by(self, pid):
        return pid in self.users()

    def users(self):
        ids, size = (self.ct.c_uint64 * 32)(), self.ct.c_uint32(256)
        if not self.dll.virtualMIDIGetProcesses(self.port, ids, self.ct.byref(size)):
            raise SystemExit(f"virtualMIDIGetProcesses: error {self.ct.get_last_error()}")
        return ids[:size.value // 8]

    def note(self, pitch, velocity):
        if not self.dll.virtualMIDISendData(self.port, bytes([0x90, pitch, velocity]), 3):
            raise SystemExit(f"virtualMIDISendData: error {self.ct.get_last_error()}")

    def close(self):
        if self.port:
            self.dll.virtualMIDIClosePort(self.port)
        self.port = None


def midi_quit_check(exe, show, delays=(0.1, 0.2, 0.4, 0.8), timeout=60):
    """0 = BK exits with code 0 although pads of the MIDI controller are pressed while it closes (#30)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    midi = VirtualMidi("BK CI pads")
    try:
        with open(show, encoding="utf-8") as f:
            doc = json.load(f)
        pads = [i for i in doc["interfaces"]["items"] if i.get("niceName") == "APC mini mkII SNV"]
        if len(pads) != 1:
            raise SystemExit("the APC mini interface is not in the show")
        params = [p for p in pads[0]["parameters"] if p["controlAddress"] not in ("/enabled", "/device")]
        pads[0]["parameters"] = params + [{"value": [midi.id, ""], "controlAddress": "/device"}]
        midi_show = os.path.join(os.path.dirname(os.path.abspath(show)), "show_midi.olga")
        with open(midi_show, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        failed = []
        for delay in delays:
            socks = open_sockets()
            proc = launch(exe, midi_show)
            try:
                wait_for_output(socks, proc)
                collect(socks, 5.0)
                if not midi.used_by(proc.pid):
                    raise SystemExit("BK did not open the virtual MIDI input: the check proves nothing")
                with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
                    client = bk_mcp.Client(f.read().strip()).connect()
                client.call("bk_save", {"path": os.path.abspath(midi_show)})  # no "Save?" question
                close_gently(proc)
                time.sleep(delay)  # past the "changed since the last save" check of the close
                sent, end = 0, time.time() + timeout
                while proc.poll() is None and time.time() < end:
                    for pitch in range(64):
                        midi.note(pitch, 127)
                        midi.note(pitch, 0)
                        sent += 2
                    time.sleep(0.001)
                if proc.poll() is None:
                    bk_state(proc, "midi-quit")
                    failed.append(f"still running {timeout} s after the close (pads from {delay} s)")
                else:
                    print(f"MIDI QUIT: pads from {delay} s after the close, {sent} notes, "
                          f"exit code {proc.returncode:#x}", flush=True)
                    if proc.returncode:
                        failed.append(f"exit code {proc.returncode:#x} (pads from {delay} s)")
                    if not sent and delay == min(delays):
                        failed.append("BK closed before the first pad: the check proves nothing")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                for _, s in socks:
                    s.close()
        if failed:
            raise SystemExit("BK does not close cleanly while pads are pressed: " + "; ".join(failed))
        return 0
    finally:
        midi.close()


def listed_midi():
    """The MIDI outputs a new process sees: one that runs on may keep an old list."""
    code = ("import ctypes as c; m = c.WinDLL('winmm'); b = c.create_string_buffer(84); "
            "print([m.midiOutGetDevCapsW(i, b, 84) or b.raw[8:72].decode('utf-16-le').split(chr(0))[0] "
            "for i in range(m.midiOutGetNumDevs())])")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()


def midi_port(name):
    """The process behind Controller: tells on stdout, a JSON list a line, the device ids, the processes
    that use the port and every note it hears; presses the pad of every number it reads on stdin."""
    midi, users, told = VirtualMidi(name, lights=True), None, 0

    def press():
        for line in sys.stdin:
            midi.note(int(line), 127)
            midi.note(int(line), 0)
    threading.Thread(target=press, daemon=True).start()
    print(json.dumps(["ids", midi.id, midi.out_id]), flush=True)
    while True:
        while told < len(midi.heard):
            print(json.dumps(["note", *midi.heard[told]]), flush=True)
            told += 1
        if (now := midi.users()) != users:
            users = now
            print(json.dumps(["users", users]), flush=True)
        time.sleep(0.02)


class Controller:
    """A virtual MIDI controller in a process of its own. close() ends the process, which is what pulling
    the cable is for Windows: a port closed by the process that made it stays listed (run 52976700547)."""

    def __init__(self, name):
        self.heard, self.pids, self.id, self.out_id = [], [], None, None
        self.proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), "midi-port", name],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        end = time.time() + 30
        while self.out_id is None:
            if self.proc.poll() is not None or time.time() > end:
                raise SystemExit("the virtual controller did not start")
            time.sleep(0.05)

    def read(self):
        for line in self.proc.stdout:
            if not line.startswith("["):
                print(line, end="", flush=True)
                continue
            kind, *rest = json.loads(line)
            if kind == "ids":
                self.id, self.out_id = rest
            elif kind == "users":
                self.pids = rest[0]
            else:
                self.heard.append(tuple(rest))

    def used_by(self, pid):
        return pid in self.pids

    def press(self, pad):
        self.proc.stdin.write(f"{pad}\n")
        self.proc.stdin.flush()

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.reader.join(10)


def priority_check(exe, show):
    """0 = BK runs at AboveNormal and stays there when something sets RealTime (#65)."""
    import ctypes
    from ctypes import wintypes
    above_normal, realtime = 0x8000, 0x100
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    socks, proc = open_sockets(), None
    try:
        proc = launch(exe, show)
        wait_for_output(socks, proc)
        handle = int(proc._handle)
        started = k32.GetPriorityClass(handle)
        accepted = k32.SetPriorityClass(handle, realtime)
        collect(socks, 1.0)
        after = k32.GetPriorityClass(handle)
        print(f"PRIORITY: 0x{started:x} after the start, 0x{after:x} after RealTime was set "
              f"(the call returned {accepted}); wanted 0x{above_normal:x}", flush=True)
        return 0 if started == after == above_normal else 1
    finally:
        if proc:
            proc.kill()
            proc.wait()
        for _, s in socks:
            s.close()


def midi_replug_check(exe, show):
    """0 = a controller that was unplugged and plugged in again works and gets all its button lights (#61)."""
    return replug_round(exe, show, second=False) or replug_round(exe, show, second=True)


def replug_round(exe, show, second):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    name = "BK CI lights"
    midi, other = Controller(name), Controller("BK CI other") if second else None
    print(f"REPLUG: {'with a second controller that stays' if second else 'the only controller'}", flush=True)
    socks, proc = open_sockets(), None
    try:
        with open(show, encoding="utf-8") as f:
            doc = json.load(f)
        pads = next(i for i in doc["interfaces"]["items"] if i.get("niceName") == "APC mini mkII SNV")
        pads["parameters"] = [p for p in pads["parameters"] if p["controlAddress"] not in ("/enabled", "/device")]
        ids = [midi.id, midi.out_id]
        pads["parameters"].append({"value": ids, "controlAddress": "/device"})
        if other:
            doc["interfaces"]["items"].append({"type": pads["type"], "niceName": "CI other", "parameters": [
                {"value": [other.id, other.out_id], "controlAddress": "/device"}]})
        midi_show = os.path.join(os.path.dirname(os.path.abspath(show)), "show_replug.olga")
        with open(midi_show, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        effects = []  # those with a button on page 1
        for b in doc["virtualButton"]["items"]:
            p = {x["controlAddress"]: x["value"] for x in b.get("parameters", [])}
            if p.get("/targetType") == "Effect" and p.get("/pageNumber", 1) == 1 and p.get("/colNumber", 1):
                effects.append(p.get("/targetID"))
        proc = launch(exe, midi_show)
        wait_for_output(socks, proc)
        collect(socks, 8.0)
        if other and not other.used_by(proc.pid):
            raise SystemExit("BK does not use the second controller: the check proves nothing")

        def lights():
            return {note: (ch, vel) for _, ch, note, vel in midi.heard}
        before = lights()
        print(f"REPLUG: {len(before)} lights after the start, {len(midi.heard)} messages", flush=True)
        if len(before) < 40:
            raise SystemExit("BK sent too few lights to the virtual controller: the check proves nothing")
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        manager = find(client, "Effect", address="/effect")["handle"]
        fx = next(i for i in client.call("organic_browse", {"scope": manager, "limit": 200})["items"]
                  if i["name"].split(" ")[0] in [str(e) for e in effects])
        trig = children(client, fx["handle"])
        changed = {}
        for button in ("Start", "Stop"):
            client.call("organic_trigger", {"handle": trig[button]["handle"]})
            collect(socks, 2.0)
            if button == "Start":
                changed = {n: v for n, v in lights().items() if before.get(n) != v}
        print(f"REPLUG: effect {fx['name']} lights {changed}", flush=True)
        if not changed or lights() != before:
            raise SystemExit("the button of the effect does not follow it: the check proves nothing")

        pad = next(iter(changed))

        def pad_works():
            """The pad of the effect switches it, seen on its light; pressed twice, so all is as before."""
            seen = [lights()[pad]]
            for _ in range(2):
                midi.press(pad)
                collect(socks, 1.5)
                seen.append(lights()[pad])
            print(f"REPLUG: pad {pad} pressed twice, its light: {seen}", flush=True)
            return seen[0] == seen[2] != seen[1]
        if not pad_works():
            raise SystemExit("the pad does not switch the effect: the check proves nothing")

        interfaces = find(client, "Interfaces", address="/interfaces")["handle"]
        desk = children(client, interfaces)["APC mini mkII SNV"]["handle"]

        def held():
            """The devices (in, out) BK uses, "" = none."""
            return list(children(client, desk)["Device"]["value"])

        for turn in (1, 2):  # the second time is the operator's second loose contact
            midi.close()
            end = time.time() + 20
            while held() != ["", ""]:
                if time.time() > end:
                    raise SystemExit(f"BK still holds {held()} 20 s after the controller was unplugged, "
                                     f"Windows lists {listed_midi()}")
                collect(socks, 0.2)
            client.call("organic_trigger", {"handle": trig["Start" if turn == 1 else "Stop"]["handle"]})
            client.call("bk_save", {"path": os.path.abspath(midi_show)})
            with open(midi_show, encoding="utf-8") as f:
                saved = next(i for i in json.load(f)["interfaces"]["items"] if i.get("niceName") == "APC mini mkII SNV")
            kept = next((p.get("value") for p in saved["parameters"] if p["controlAddress"] == "/device"), None)
            if kept != ids:
                raise SystemExit(f"the show saved while the controller is unplugged has {kept} in place of it")
            collect(socks, 1.0)
            midi = Controller(name)
            if [midi.id, midi.out_id] != ids:
                raise SystemExit("the virtual controller came back as another device: the check proves nothing")
            back = time.time()
            end = back + 10
            while not midi.used_by(proc.pid) and time.time() < end:
                collect(socks, 0.02)
            if not midi.used_by(proc.pid):
                raise SystemExit(f"BK does not open the controller that came back, it holds {held()}")
            back = time.time()
            collect(socks, 5.0)
            if proc.poll() is not None:
                raise SystemExit(f"BK exited with code {proc.returncode:#x} while the controller was unplugged")
            heard = [(t - back, *n) for t, *n in midi.heard]
            wrong = lights_wrong({**before, **changed} if turn == 1 else before, heard, set(changed))
            print(f"REPLUG {turn}: {len(heard)} messages after the return, {len(wrong)} lights wrong", flush=True)
            if wrong:
                raise SystemExit("the buttons do not light up again: " + "; ".join(wrong[:6]))
            if not pad_works():
                raise SystemExit("the pads are dead after the return")
        return 0
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        for _, s in socks:
            s.close()
        midi.close()
        if other:
            other.close()


def restart_check(exe, show, settle=12.0):
    """0 = the lights show no blackout over a BK start and a BK close, 1 = they do."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_started = time.time()
        first = {}
        while time.time() - wait_started < 180 and not first:
            if proc.poll() is not None:
                raise SystemExit(f"BK exited with code {proc.returncode:#x} before sending DMX")
            frames = collect(socks, 0.2)
            for f in frames:
                first.setdefault(f[0], f)
        starting = frames + collect(socks, settle)
        look = {p: dmx for p, _, dmx in starting}  # the last frame of every port
        lit = sum(1 for dmx in look.values() for v in dmx if v)
        if not lit:
            raise SystemExit("the settled look is all dark: nothing to check")
        up = darker(look, starting)
        # started cuelists make the show "changed": without a save the close only opens "Save?"
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        client.call("bk_save", {"path": os.path.abspath(show)})
        close_gently(proc)
        closing, end = [], time.time() + 60
        while proc.poll() is None and time.time() < end:
            closing += collect(socks, 0.1)
        if proc.poll() is None:
            bk_state(proc, "restart")
            raise SystemExit("BK did not close within 60 s: the close is not checked")
        closing += collect(socks, 1.0)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    down = darker(look, closing)
    print(f"look: {lit} channels lit on {len(look)} ports, {len(starting)} frames while starting, "
          f"{len(closing)} frames after the close request, exit code {proc.returncode:#x}")
    for name, bad in (("START: darker than the settled look", up), ("CLOSE: darker than before", down)):
        print(f"{name}: {len(bad)} channels {dict(list(bad.items())[:8])}", flush=True)
    return 1 if up or down or proc.returncode else 0


def print_stacks(pid):
    """Stacks of all threads and the held locks of a hung BK (cdb of the Windows SDK, symbols in run/pdb)."""
    cdb = os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Windows Kits", "10", "Debuggers", "x64", "cdb.exe")
    if not os.path.exists(cdb):
        print(f"no cdb at {cdb}: no stacks", flush=True)
        return
    subprocess.run([cdb, "-pv", "-p", str(pid), "-y", os.path.abspath("run/pdb"), "-c", "~*kn 40; !locks; qd"],
                   stdin=subprocess.DEVNULL, timeout=300, check=False)


def busy(seconds=3600):
    end = time.time() + seconds
    while time.time() < end:
        pass


RELOAD_GAPS = (0.5, 1.0, 2.0, 4.0, 0.0)  # s between two opens: into the load, the fades and the held output


def crash_files(since, *folders):
    """Files BK's crash handler or Windows wrote in the folders after the time since. BK stays alive after a
    crash (its crash window runs a message loop) and may even go on sending."""
    found = []
    for folder in folders:
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            path = os.path.join(folder, name)
            if (name.startswith("crashlog") or name.endswith(".dmp")) and os.path.getmtime(path) >= since:
                found.append(path)
    return sorted(found)


def reload_stress(exe, show, ports, rounds, loaded):
    """0 = after every one of the rounds of opening the show over itself several times in a row, with so
    many processes keeping the CPU busy, BK sends again on every port and has not crashed."""
    import multiprocessing
    socks = open_sockets()
    folders = (os.path.dirname(os.path.abspath(show)), os.path.abspath("run/dumps"),
               os.path.join(os.path.expanduser("~"), "Documents"))
    since = time.time() - 1
    proc = launch(exe, show)
    copies = []
    load = [multiprocessing.Process(target=busy, daemon=True) for _ in range(loaded)]

    def failed(n, why):
        for p in load:
            if p.is_alive():
                p.kill()
        print(f"RELOAD ROUND {n}: {why}", flush=True)
        bk_state(proc, "reload-stress")
        if proc.poll() is None:
            print_stacks(proc.pid)
        return SystemExit(f"round {n}: {why}")

    try:
        wait_for_output(socks, proc)
        look = {p: dmx for p, _, dmx in collect(socks, 12.0)}
        if not any(v for dmx in look.values() for v in dmx):
            raise SystemExit("the settled look is all dark: nothing to check")
        if len(look) != ports:
            raise SystemExit(f"BK sends on {sorted(look)}, expected {ports} ports")
        for p in load:
            p.start()
        for n in range(1, rounds + 1):
            for gap in RELOAD_GAPS:
                copies.append(launch(exe, show))
                try:
                    copies[-1].wait(120)  # exits by itself: the running BK opens the file
                except subprocess.TimeoutExpired:
                    raise failed(n, "the running BK does not take the show, the second copy stays open") from None
                collect(socks, gap + n % 5 * 0.2)  # other moments of the load in every round
            opened, back = time.time(), set()
            collect(socks, 0.2)  # frames sent before the new show was opened
            held = not collect(socks, 0.5)  # the output stands still only while a show opens
            while back != set(look) and time.time() - opened < 90:
                back |= {p for p, _, _ in collect(socks, 0.5)}
            print(f"RELOAD ROUND {n}: {len(back)} of {len(look)} ports sending "
                  f"{time.time() - opened:.1f} s after the open", flush=True)
            crashed = crash_files(since, *folders)
            if crashed or proc.poll() is not None:
                raise failed(n, f"BK crashed: {crashed}")
            if back != set(look):
                raise failed(n, "the output stays held")
            if not held:
                raise failed(n, "the output never stood still: the show was not opened, the round checks nothing")
        return 0
    finally:
        for p in load + [proc] + copies:
            if (p.poll() is None) if isinstance(p, subprocess.Popen) else p.is_alive():
                p.kill()
        proc.wait()


def reload_check(exe, show, settle=12.0):
    """0 = opening a show over a running one shows no blackout and never leaves the output held."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp

    def connect():
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            return bk_mcp.Client(f.read().strip()).connect()

    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        look = {p: dmx for p, _, dmx in collect(socks, settle)}
        if not any(v for dmx in look.values() for v in dmx):
            raise SystemExit("the settled look is all dark: nothing to check")
        connect().call("bk_save", {"path": os.path.abspath(show)})
        frames = []
        for gap in RELOAD_GAPS:
            launch(exe, show).wait(60)  # exits by itself: the running BK opens the file
            frames += collect(socks, gap)
        # BK keeps the last look until the show is loaded and stands still, at most 8 s; the load
        # itself takes as long as the machine needs. A release that never comes fails here.
        opened, back = time.time(), set()
        while back != set(look) and time.time() - opened < 45:
            new = collect(socks, 0.5)
            frames += new
            back |= {p for p, _, _ in new}
        waited = time.time() - opened
        frames += collect(socks, settle)
        back = {p for p, _, _ in collect(socks, 2.0)}  # still sending now, not only frames from before
        bad = darker(look, frames)
        print(f"RELOAD: {len(frames)} frames, darker than before: {len(bad)} channels "
              f"{dict(list(bad.items())[:8])}, ports sending again {len(back)} of {len(look)} "
              f"{waited:.1f} s after the last open", flush=True)
        problems = []
        if bad or back != set(look):
            problems.append("opening a show over the running one must keep the look and send again")

        damaged = os.path.abspath(show) + ".damaged.olga"
        with open(damaged, "w", encoding="utf-8") as f:
            json.dump({"metaData": None}, f)
        launch(exe, damaged).wait(60)
        collect(socks, 5.0)
        client = connect()
        interfaces = find(client, "Interfaces", address="/interfaces")["handle"]
        left = list(children(client, interfaces))
        if "HLAVNE SVETLA" in left:
            raise SystemExit(f"the damaged show was not opened, still there: {left}")
        itf = create(client, interfaces, "DMX", "CI after a damaged show")
        set_param(client, itf, "DMX Type", "Art-Net")
        time.sleep(0.5)
        output = children(client, children(client, itf)["ArtNet"]["handle"])["Output"]["handle"]
        set_param(client, output, "Remote Port", PORTS[0])
        collect(socks, 1.0)
        sent = len(collect(socks, 3.0))
        print(f"DAMAGED SHOW: {sent} frames in 3 s from an output added after it", flush=True)
        if not sent:
            problems.append("the DMX output stays held after a show that could not be loaded")
        if problems:
            raise SystemExit("; ".join(problems))
        return 0
    except BaseException:
        bk_state(proc, "reload")
        raise
    finally:
        proc.kill()
        proc.wait()


def phase_check(exe, show, ids=(202, 205), gap=0.37, tol=0.06):
    """0 = two tapped effects started gap s apart run in phase (#31)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        manager = find(client, "Effect", address="/effect")["handle"]
        fx = {}
        for it in client.call("organic_browse", {"scope": manager, "limit": 200})["items"]:
            head = it["name"].split(" ")[0]
            if head.isdigit() and int(head) in ids:
                fx[int(head)] = it["handle"]
        if sorted(fx) != sorted(ids):
            raise SystemExit(f"effects {ids} not in the show: {sorted(fx)}")
        for h in fx.values():
            set_param(client, h, "Beat by cycles", 1.0)
        trig = {i: children(client, h) for i, h in fx.items()}
        for _ in range(4):  # 120 BPM
            for i in ids:
                client.call("organic_trigger", {"handle": trig[i]["Tap tempo"]["handle"]})
            time.sleep(0.5)
        client.call("organic_trigger", {"handle": trig[ids[0]]["Start"]["handle"]})
        time.sleep(gap)
        client.call("organic_trigger", {"handle": trig[ids[1]]["Start"]["handle"]})
        time.sleep(0.3)
        pos = [children(client, fx[i])["Current Position"]["value"] for i in ids]
        speeds = [children(client, fx[i])["Speed"]["value"] for i in ids]
        d = phase_diff(*pos)
        print(f"PHASE: speeds {speeds}, positions {pos}, apart {d:.3f} (limit {tol})", flush=True)
        if d > tol:
            raise SystemExit("effects tapped together but started apart are out of phase")
        return 0
    except BaseException:
        bk_state(proc, "phase")
        raise
    finally:
        proc.kill()
        proc.wait()


def glide_check(exe, show, ids=(202, 205), beats=4.0, beat=0.5, taps=9, tol=0.06):
    """0 = tapping while two effects run lets them glide onto the shared beat, no jump (#36)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        manager = find(client, "Effect", address="/effect")["handle"]
        fx = {}
        for it in client.call("organic_browse", {"scope": manager, "limit": 200})["items"]:
            head = it["name"].split(" ")[0]
            if head.isdigit() and int(head) in ids:
                fx[int(head)] = it["handle"]
        if sorted(fx) != sorted(ids):
            raise SystemExit(f"effects {ids} not in the show: {sorted(fx)}")
        for h in fx.values():
            set_param(client, h, "Beat by cycles", beats)
            set_param(client, h, "Speed", 60.0 / beat / beats)
        trig = {i: children(client, h) for i, h in fx.items()}

        def position(i):
            return time.perf_counter(), children(client, fx[i])["Current Position"]["value"]

        for i in ids:  # running, out of phase with each other and with the taps
            client.call("organic_trigger", {"handle": trig[i]["Start"]["handle"]})
            time.sleep(0.8)
        cycle = beat * beats
        first = time.perf_counter()
        samples = {i: [position(i)] for i in ids}
        for n in range(taps):
            while time.perf_counter() < first + n * beat:
                time.sleep(0.002)
            for i in ids:
                client.call("organic_trigger", {"handle": trig[i]["Tap tempo"]["handle"]})
            while time.perf_counter() < first + (n + 0.75) * beat:
                for i in ids:
                    samples[i].append(position(i))
        problems = []
        for i in ids:
            moved, worst = 0.0, 0.0
            for (t0, p0), (t1, p1) in zip(samples[i], samples[i][1:]):
                step = (p1 - p0) % 1.0
                moved += step
                worst = max(worst, step - 1.5 * (t1 - t0) / cycle)
            expected = (samples[i][-1][0] - samples[i][0][0]) / cycle
            print(f"GLIDE: effect {i} moved {moved:.2f} cycles while tapping, tempo gives {expected:.2f}, "
                  f"largest step over 1.5x speed {worst:.3f}, {len(samples[i])} samples", flush=True)
            if worst > tol:
                problems.append(f"effect {i} jumps while the tempo is tapped")
            if abs(moved - expected) > 0.6:
                problems.append(f"effect {i} does not run on while the tempo is tapped")
        time.sleep(cycle)
        for i in ids:
            t, p = position(i)
            d = phase_diff(p, (t - first) / cycle % 1.0)
            print(f"GLIDE: effect {i} is {d:.3f} of a cycle off the tapped beat (limit {tol})", flush=True)
            if d > tol:
                problems.append(f"effect {i} is not on the tapped beat")

        def tap(gaps):
            for gap in gaps:
                time.sleep(gap)
                for i in ids:
                    client.call("organic_trigger", {"handle": trig[i]["Tap tempo"]["handle"]})
            return children(client, fx[ids[0]])["Speed"]["value"] * beats

        time.sleep(3.5)  # a pause: the next tap is beat 1
        for name, gaps, want in (("steady", (0, 0.5, 0.5, 0.5), 120), ("a missed tap", (1.0,), 120),
                                 ("a double hit", (0.5, 0.15, 0.35), 120), ("a new tempo", (0.35, 0.35, 0.35), 171.4)):
            bpm = tap(gaps)
            print(f"GLIDE: {name}: {bpm:.1f} beats per minute, tapped {want}", flush=True)
            if abs(bpm / want - 1) > 0.08:
                problems.append(f"{name} gives {bpm:.0f} beats per minute instead of {want}")

        # a tempo as a number (#56): from the 171 of the taps to exactly 100, beat 1 comes in 0.31 s
        cycle, sent = beats * 0.6, time.perf_counter()
        told = client.call("bk_tempo", {"bpm": 100, "beatIn": 0.31, "effects": [*ids, 9999], "within": 1})
        if abs(told["bpm"] - 100) > 0.001:
            problems.append(f"bk_tempo tells {told}")
        given = {i: [position(i)] for i in ids}
        while time.perf_counter() < sent + 2 * cycle:
            for i in ids:
                given[i].append(position(i))
        for i in ids:
            worst = max((p1 - p0) % 1.0 - 1.5 * (t1 - t0) / cycle for (t0, p0), (t1, p1) in itertools.pairwise(given[i]))
            t, p = given[i][-1]
            d = phase_diff(p, (t - sent - 0.31) / cycle % 1.0)
            pace = children(client, fx[i])["Speed"]["value"] * beats
            print(f"GLIDE: given 100: effect {i} at {pace:.2f}, {d:.3f} of a cycle off the beat, largest step over "
                  f"1.5x speed {worst:.3f}", flush=True)
            if d > tol or worst > tol or abs(pace - 100) > 0.1:
                problems.append(f"effect {i} does not glide onto a given tempo")
        if problems:
            raise SystemExit("; ".join(problems))
        return 0
    except BaseException:
        bk_state(proc, "glide")
        raise
    finally:
        proc.kill()
        proc.wait()


def step_times(frames, channels=10, jump=5, split=0.04):
    """Times of the steps of a chaser. frames: [(time, dmx)] of one universe; a step changes many
    channels by more than jump at once. BK sends while it still computes, so a step can spread over two
    frames: a change within split seconds of another one that moves none of the same channels is the rest of it."""
    out, before = [], set()
    for (_, a), (t, b) in itertools.pairwise(frames):
        moved = {i for i, (x, y) in enumerate(zip(a, b)) if abs(x - y) > jump}
        if len(moved) < channels:
            continue
        if out and t - out[-1] < split and not moved & before:
            before |= moved
        else:
            out.append(t)
            before = moved
    return out


def step_count_ok(count, wanted, long):
    """Long steps: one more or less than the whole number, because the 25 s may begin or end on a step (52558189877:
    49 steps at 120.0x per minute, wanted 50.0x); one lost in between is a gap, see chase_check. Quick steps: two within one frame are not seen, so 3 % may be missing
    (measured 0.1 to 1.9 %; the code that lost beat lines missed 4.4 %), but only 1 % too many."""
    if long:
        return abs(count - round(wanted)) <= 1
    return wanted - 0.03 * wanted <= count <= wanted + max(1, 0.01 * wanted)


def on_the_beat(off, late):
    """off: seconds every step came after its beat (negative: before). One step in 20 may come up to twice as late:
    a busy computer holds a packet back now and then (52544828585: 75 ms in one fifth of the time, at most 55 in the
    others, with a chaser that did not change); nothing makes a packet early. A chaser that runs beside the beat is
    off with most of its steps (#36)."""
    return sum(x > late for x in off) <= len(off) // 20 and max(off) <= 2 * late and min(off) >= -late


def chase_check(exe, show, per_tap, given=False, cuelist=78, tap_every=0.5, taps=9, late=0.065, run=25.0):
    """0 = the steps of a tapped chaser cuelist (TIK-TAK on the LED bars) land on the tapped beat and are
    still on it after run seconds (#36). per_tap = steps per tap; late = seconds a step may be off: one
    DMX frame, one brain loop and the read (on_the_beat). Steps shorter than twice that are only counted. given = the
    tempo comes as a number instead of taps (#56)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    osc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        manager = find(client, "Cuelist", address="/cuelist")["handle"]
        items = client.call("organic_browse", {"scope": manager, "limit": 200})["items"]
        handle = next(i["handle"] for i in items if i["name"].split(" ")[0] == str(cuelist))
        options = next(i["handle"] for i in client.call("organic_browse", {"scope": handle, "limit": 200})["items"]
                       if i["name"].lower() == "chaser options")
        set_param(client, options, "Speed", 90)
        set_param(client, options, "Step per hits", per_tap)
        tap = children(client, options)["Tap tempo"]["handle"]
        osc.sendto(osc_message("/cuelist/11/go"), OSC_ADDR)  # Farby: without a colour the LED bars stay dark
        collect(socks, 4.0)
        osc.sendto(osc_message(f"/cuelist/{cuelist}/go"), OSC_ADDR)
        collect(socks, 1.3)
        tapped, first = [], time.perf_counter()
        if given:
            for _ in range(5):  # BK counts from the arrival of the call; a held up one would shift every step
                first = time.perf_counter()
                client.call("bk_tempo", {"bpm": 60 / tap_every, "beatIn": 0.31, "cuelists": [cuelist]})
                took = time.perf_counter() - first
                print(f"CHASE: the call took {took * 1000:.0f} ms", flush=True)
                if took < 0.02:
                    break
            tapped, taps = [first + 0.31], 1
        for n in range(0 if given else taps):
            while time.perf_counter() < first + n * tap_every:
                time.sleep(0.002)
            client.call("organic_trigger", {"handle": tap})
            tapped.append(time.perf_counter() - n * tap_every)
        beat = tap_every / per_tap  # one step
        middle = sum(tapped) / len(tapped) + (taps - 1) / 2 * tap_every
        collect(socks, 2 * tap_every)
        frames, end = {}, time.perf_counter() + run
        while time.perf_counter() < end:
            for port, uni, dmx in collect(socks, 0.005):
                frames.setdefault((port, uni), []).append((time.perf_counter(), dmx))
        # with long steps the second half of one may come as late as a late step; a real second one moves the same channels
        split = 2 * late if beat > 4 * late else 0.04
        steps = max((step_times(f, split=split) for f in frames.values()), key=len)
        speed = children(client, options)["Speed"]["value"]
        # The taps of this check are uneven by some ms (10 ms make up to 1 %), so the tempo BK takes from them is not
        # exactly the intended one, a given one is; and the steps are measured against the tempo BK took, from the middle of the taps on.
        if abs(speed * beat / 60 - 1) > (0.005 if given else 0.015):
            raise SystemExit(f"tapped {60 / beat:.1f} steps per minute, BK took {speed:.1f}")
        beat = 60 / speed
        lead = (taps - 1) / 2 * per_tap  # steps from the first tap to the middle one
        off = [((t - middle) / beat + lead + 0.5) % 1.0 - 0.5 for t in steps]
        print(f"CHASE: {len(steps)} steps in {run:.0f} s, the tempo gives {run / beat:.0f}, speed {speed:.1f} per minute", flush=True)
        moving = {f"{p}/{u}": sum(h - lo > 5 for lo, h in zip(*e[:2]))
                  for (p, u), f in frames.items() for e in envelope([(p, u, d) for _, d in f]).values()}
        print(f"CHASE: channels that move, by port and universe: {moving}", flush=True)
        if not off:
            raise SystemExit("the chaser made no step: nothing to check")
        parts = [off[i * len(off) // 5:(i + 1) * len(off) // 5] or [9.0] for i in range(5)]
        print("CHASE: off the beat, in beats, for every fifth of the time: "
              + ", ".join(f"{min(p):+.2f}..{max(p):+.2f}" for p in parts), flush=True)
        long = beat > 2 * late
        if long:
            print(f"CHASE: {sum(x * beat > late for x in off)} steps more than {late * 1000:.0f} ms late, "
                  f"the latest {max(off) * beat * 1000:.0f} ms", flush=True)
            gaps = [b - a for a, b in itertools.pairwise(steps)] or [0.0]
            print(f"CHASE: from step to step {min(gaps):.3f} to {max(gaps):.3f} s, wanted {beat:.3f}", flush=True)
        if not step_count_ok(len(steps), run / beat, long):
            raise SystemExit("the chaser does not make the tapped number of steps")
        if long and min(gaps) < beat / 2:
            raise SystemExit("a step is followed by another one at once")
        if long and max(gaps) > 1.5 * beat:
            raise SystemExit("a step is missing")
        if long and not on_the_beat([x * beat for x in off], late):
            raise SystemExit("the steps are not on the tapped beat")
        return 0
    except BaseException:
        bk_state(proc, "chase")
        raise
    finally:
        proc.kill()
        proc.wait()


def find(client, query, scope=None, address=None):
    args = {"query": query, "limit": 200}
    if scope:
        args["scope"] = scope
    items = client.call("organic_browse", args)["items"]
    for it in items:
        if address is None or it.get("address") == address:
            return it
    raise SystemExit(f"organic_browse found no {query!r} ({address}) in {[i.get('address') for i in items]}")


def mcp_starts(exe, show, times):
    """Start the patched BK with MCP enabled `times` times; each start must send DMX and answer
    tools/list. A crash at start (0xC0000409, runs 48420898795 and 48435218028, 2 of 6 starts)
    fails it, with the screenshot and the crash dump of that start."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    for n in range(1, times + 1):
        proc = launch(exe, show)
        try:
            wait_for_output(socks, proc)
            with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
                tools = bk_mcp.Client(f.read().strip()).connect().tools()
            print(f"start {n}/{times}: DMX and {len(tools)} MCP tools", flush=True)
        except BaseException:
            bk_state(proc, f"mcp-start-{n}")
            raise
        finally:
            proc.kill()
            proc.wait()
    return 0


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
    except BaseException:
        bk_state(proc, "mcp")
        raise
    finally:
        proc.kill()
        proc.wait()


def children(client, handle):
    return {i["name"]: i for i in client.call("organic_browse", {"scope": handle, "limit": 200})["items"]}


def set_param(client, handle, name, value):
    q = children(client, handle)[name]
    client.call("organic_set_value", {"handle": q["handle"], "revision": q["revision"], "value": value})


def create(client, manager, type_name, name):
    m = client.call("organic_inspect", {"handle": manager})
    return client.call("organic_create", {"handle": manager, "revision": m["revision"], "type": type_name,
                                          "name": name})["handle"]


def features_check(exe, show):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    sacn = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sacn.bind(("127.0.0.1", SACN_PORT))
    sacn.settimeout(0.5)
    osc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    proc = launch(exe, show)
    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()

        stamp = create(client, find(client, "Stamp", address="/stamp")["handle"], "", "CI stamp")
        set_param(client, stamp, "ID", 900)
        if children(client, stamp)["Smoothing"]["value"] != 0:
            raise SystemExit("Smoothing must be off by default")
        button = create(client, find(client, "VirtualButton", address="/virtualButton")["handle"], "", "CI button")
        for name, value in (("Page number", 9), ("Col number", 1), ("Row number", 1), ("Target type", "Stamp"),
                            ("Target ID", 900), ("Stamp Action", "Toggle")):
            set_param(client, button, name, value)
        for want in (True, False):
            osc.sendto(osc_message("/virtbutton/9/1/1", 1.0), OSC_ADDR)
            osc.sendto(osc_message("/virtbutton/9/1/1", 0.0), OSC_ADDR)
            time.sleep(1.0)
            got = children(client, stamp)["is ON"]["value"]
            print(f"stamp button pressed: is ON {got}", flush=True)
            if got is not want:
                raise SystemExit(f"stamp is ON {got} after the button press, expected {want}")

        interfaces = find(client, "Interfaces", address="/interfaces")["handle"]
        for universe in (3, 4):
            itf = create(client, interfaces, "DMX", f"CI sACN {universe}")
            set_param(client, itf, "DMX Type", "sACN")
            time.sleep(0.5)
            device = children(client, itf)["sACN"]["handle"]
            for name, value in (("Multicast", False), ("Remote Port", SACN_PORT), ("Universe", universe),
                                ("Remote Host", "localhost")):
                set_param(client, device, name, value)
        sources, end = {}, time.time() + 5
        while time.time() < end:
            try:
                got = parse_sacn(sacn.recv(1024))
            except TimeoutError:
                continue
            if got:
                sources[got[0]] = got[1:]
        print("sACN sources:", {u: (cid.hex(), name) for u, (cid, name) in sources.items()}, flush=True)
        cids = {sources[u][0] for u in (3, 4) if u in sources}
        if len(cids) != 2 or bytes(16) in cids:
            raise SystemExit("universes 3 and 4 must arrive at the host name, each with its own CID")
        if {name for _, name in sources.values()} != {"BlinderKitten"}:
            raise SystemExit("the sACN source name must be the Node Name")
        return 0
    except BaseException:
        bk_state(proc, "features")
        raise
    finally:
        proc.kill()
        proc.wait()


CTC = "/color/channelTypes/cTC"


def kelvin_range(show):
    """Give every colour temperature channel of the show the range of the SNV spots, 2680 to 7800 K (#46)."""
    found = 0
    for t in show["fixtureType"]["items"]:
        for c in t["containers"]["channels"]["items"]:
            ps = c.setdefault("parameters", [])
            if any(p.get("controlAddress") == "/channelType" and p.get("value") == CTC for p in ps):
                ps[:] = [p for p in ps if p.get("controlAddress") != "/physicalRange"]
                ps.append({"value": [2680.0, 7800.0], "controlAddress": "/physicalRange"})
                found += 1
    if not found:
        raise SystemExit("the test show has no colour temperature channel")


def kelvin_names(client):
    """A command says its colour temperature in kelvin and everything else as before; the value stays 0..1 (#46)."""
    cuelist = create(client, find(client, "Cuelist", address="/cuelist")["handle"], "", "")
    set_param(client, cuelist, "ID", 901)
    cues = children(client, cuelist)["Cues"]["handle"]
    data = {"items": [{"type": "Cue", "niceName": "biela", "containers": {"commands": {"items": [
        {"type": "Command", "niceName": "CI command", "containers": {
            "selections": {"items": [{"type": "BaseItem", "parameters": [{"controlAddress": "/id", "value": 2}]}]},
            "values": {"items": [{"type": "BaseItem", "niceName": "CI value", "parameters": [
                {"controlAddress": "/channelType", "value": channel}]}]}}} for channel in (CTC, "/color/channelTypes/red")]}}}]}
    m = client.call("organic_inspect", {"handle": cues})
    client.call("bk_configure", {"handle": cues, "revision": m["revision"], "data": data})
    cue = children(client, cues)["biela"]["handle"]
    for i, want in enumerate((" 5290K", " 0.51")):
        commands = children(client, cue)["Commands"]["handle"]
        command = list(children(client, commands).values())[i]["handle"]
        value = next(iter(children(client, children(client, command)["Values"]["handle"]).values()))["handle"]
        set_param(client, value, "Value", 0.51)
        time.sleep(0.5)
        name = list(children(client, commands))[i]
        got = children(client, value)["Value"]["value"]
        print(f"  command {name!r}, value {got}", flush=True)
        if not name.endswith(want) or abs(got - 0.51) > 1e-6:
            raise SystemExit(f"the command is called {name!r} with the value {got}, expected ...{want} with 0.51")


def scene_change(client, socks):
    """bk_go_cue takes the given fade, not the cue's own, and goes straight to the new colour; bk_cues tells
    our GO from another one (#49)."""
    def state():
        return {p: dmx for p, _, dmx in collect(socks, 1.0)}

    def scene(number, **colour):
        return {"type": "Cue", "niceName": f"scene {number}", "parameters": [
            {"controlAddress": "/id", "value": float(number)},
            {"controlAddress": "/cueText", "value": f"scene-0{number}"}], "containers": {"commands": {"items": [
                {"type": "Command", "containers": {
                    "selections": {"items": [{"type": "BaseItem", "parameters": [
                        {"controlAddress": "/targetType", "value": "Group"}, {"controlAddress": "/id", "value": 21}]}]},
                    "values": {"items": [{"type": "BaseItem", "parameters": [
                        {"controlAddress": "/channelType", "value": f"/color/channelTypes/{c}"},
                        {"controlAddress": "/value", "value": v}]} for c, v in colour.items()]}}}]}}}

    def new_cuelist(number, *cues):
        cuelist = create(client, find(client, "Cuelist", address="/cuelist")["handle"], "", "")
        set_param(client, cuelist, "ID", number)
        handle = children(client, cuelist)["Cues"]["handle"]
        m = client.call("organic_inspect", {"handle": handle})
        client.call("bk_configure", {"handle": handle, "revision": m["revision"], "data": {"items": list(cues)}})
        return cuelist, handle

    def press(cuelist, name):
        client.call("organic_trigger", {"handle": children(client, cuelist)[name]["handle"]})
        time.sleep(1.0)

    cuelist, cues = new_cuelist(902, scene(1, red=1.0, green=0.0, blue=0.4), scene(2, red=0.0, green=1.0, blue=0.4))
    lock, _ = new_cuelist(903, {"type": "Cue", "niceName": "lock"})
    if client.call("bk_cues", {"cuelist": 902})["cue"] is not None:
        raise SystemExit("bk_cues: a cue runs before any GO")
    client.call("bk_go_cue", {"cuelist": 902, "cue": 1, "fade": 0})
    wait_stable(socks)
    with scene_service() as ask:  # the whole way wall-songs goes, on the real BK
        press(lock, "GO")
        if ask({"id": "scene-02", "fade_s": 2}) != {"taken": False, "reason": "off"} or ask()["enabled"]:
            raise SystemExit("bk_scenes: the running lock cuelist does not lock")
        press(lock, "OFF")
        state_now = ask()
        if (state_now["id"], state_now["by"], state_now["enabled"]) != ("scene-01", "hand", True):
            raise SystemExit(f"bk_scenes: {state_now}")
        before, frames, answers = state(), [], []
        start = time.time()
        sender = threading.Thread(target=lambda: answers.append(ask({"id": "scene-02", "fade_s": 2})))
        sender.start()
        measure(socks, frames, start)
        sender.join()
        after, state_now = state(), ask()
        tempo_change(client, ask)
    if answers != [{"taken": True}] or (state_now["id"], state_now["by"]) != ("scene-02", "wall-songs"):
        raise SystemExit(f"bk_scenes: {answers} {state_now}")
    ours = client.call("bk_cues", {"cuelist": 902})
    first, last, astray = crossfade(before, frames, after)
    print(f"  bk_go_cue with 2 s: the light moved from {first} to {last} s, astray {astray[:8]}", flush=True)
    if first is None or first > 0.3 or not 1.6 < last - first < 2.4 or astray:
        raise SystemExit("bk_go_cue must go from one scene straight to the next in the given time")
    now = client.call("bk_cues", {"cuelist": 902, "content": True})
    if (now["cue"], now["goAt"], now["on"]) != (2, ours["goAt"], True) or not 3 < now["goAgo"] < 60 or now["run"] != ours["run"]:
        raise SystemExit(f"bk_cues: {now['cue']} {now['goAt']} {now['goAgo']} after the GO {ours}")
    if [c["text"] for c in now["cues"]] != ["scene-01", "scene-02"] or "commands" not in now["cues"][0]["data"]["containers"]:
        raise SystemExit("bk_cues: the cues do not carry their text and content")
    by_hand = children(client, children(client, cues)["scene 2"]["handle"])["Actions"]["handle"]
    client.call("organic_trigger", {"handle": children(client, by_hand)["GO"]["handle"]})
    if client.call("bk_cues", {"cuelist": 902})["goAt"] == ours["goAt"]:
        raise SystemExit("bk_cues: a GO by hand looks like ours")
    for wrong in ({"cuelist": 902, "cue": 3, "fade": 1}, {"cuelist": 999, "cue": 1, "fade": 1},
                  {"cuelist": 902, "cue": 1, "fade": -1}, {"cuelist": 902, "cue": 1, "fade": 1, "within": 0}):
        try:
            client.call("bk_go_cue", wrong)
        except bk_mcp_error():
            continue
        raise SystemExit(f"bk_go_cue took {wrong}")
    press(cuelist, "OFF")
    left = client.call("bk_cues", {"cuelist": 902})
    if left["on"] or left["cue"] is not None:
        raise SystemExit(f"bk_cues after OFF: {left}")


def tempo_change(client, ask):
    """The tempo of wall-songs through the service: taken, told as ours, and as the hand's after taps (#56)."""
    if ask()["tempo"] is not None:
        raise SystemExit(f"tempo before any was given: {ask()}")
    effect = create(client, find(client, "Effect", address="/effect")["handle"], "", "")
    import bk_scenes
    bk_scenes.TAPPED_EFFECTS = [children(client, effect)["ID"]["value"]]
    if ask({"bpm": 128.0, "beat_in_s": 0.31}, "tempo") != {"taken": True} or ask()["tempo"] != {"bpm": 128.0, "by": "wall-songs"}:
        raise SystemExit(f"tempo of wall-songs: {ask()}")
    speed = children(client, effect)["Speed"]["value"]
    if abs(speed - 128) > 0.01:
        raise SystemExit(f"the effect runs at {speed}, given 128")
    for _ in range(4):
        client.call("organic_trigger", {"handle": children(client, effect)["Tap tempo"]["handle"]})
        time.sleep(0.6)
    tempo = ask()["tempo"]
    print(f"  tempo 128 given, then tapped by hand: {tempo}", flush=True)
    if tempo["by"] != "hand" or not 85 < tempo["bpm"] < 105:
        raise SystemExit(f"tempo after taps by hand: {tempo}")


def measure(socks, frames, start):
    while time.time() - start < 3.5:
        frames.append((time.time() - start, {p: dmx for p, _, dmx in collect(socks, 0.02)}))


@contextlib.contextmanager
def scene_service():
    """tools/bk_scenes.py on the cuelists of this test -> ask(order) starts a scene, ask() tells the state"""
    import bk_scenes
    bk_scenes.SCENES, bk_scenes.LOCK = 902, 903
    server = bk_scenes.Server(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = bk_scenes.handler(bk_scenes.Scenes(bk_scenes.Bk()), port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(order=None, what="scene"):
        data = None if order is None else json.dumps(order).encode()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/{what}", data, timeout=10) as answer:
            return json.load(answer)
    try:
        yield ask
    finally:
        server.shutdown()
        server.server_close()


def bk_mcp_error():
    import bk_mcp
    return bk_mcp.McpError


def live_check(exe, show):
    """Every editing command of tools/bk_live.py on the running BK, read back from the saved show (#26)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_live
    import bk_mcp
    here = os.path.dirname(os.path.abspath(show))
    live_show = os.path.join(here, "show_live.olga")
    with open(show, encoding="utf-8") as f:
        doc = json.load(f)
    kelvin_range(doc)
    with open(live_show, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    socks = open_sockets()
    result = {}
    proc = launch(exe, live_show)

    def run(*args, code=0):
        print("bk_live", *args, flush=True)
        if bk_live.main([str(a) for a in args]) != code:
            raise SystemExit(f"bk_live {args}: expected exit code {code}")

    try:
        wait_for_output(socks, proc)
        collect(socks, 5.0)
        with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
            client = bk_mcp.Client(f.read().strip()).connect()
        cuelist = create(client, find(client, "Cuelist", address="/cuelist")["handle"], "", "")
        for name, value in (("ID", 900), ("Name", "CI live")):
            set_param(client, cuelist, name, value)
        cues = children(client, cuelist)["Cues"]["handle"]
        command = {"type": "Command", "niceName": "CI red", "containers": {
            "selections": {"items": [{"type": "BaseItem", "parameters": [
                {"controlAddress": "/targetType", "value": "Group"}, {"controlAddress": "/id", "value": 21}]}]},
            "values": {"items": [{"type": "BaseItem", "parameters": [
                {"controlAddress": "/channelType", "value": f"/color/channelTypes/{c}"},
                {"controlAddress": "/value", "value": 0.1}]} for c in ("red", "green", "blue")]}}}
        data = {"items": [{"type": "Cue", "niceName": name, "parameters": [{"controlAddress": "/id", "value": i}],
                           "containers": {"commands": {"items": [command]}}}
                          for i, name in ((1.0, "prva"), (2.0, "druha"), (3.0, "tretia"))]}
        m = client.call("organic_inspect", {"handle": cues})
        client.call("bk_configure", {"handle": cues, "revision": m["revision"], "data": data})
        for kind, address in (("effect", "/effect"), ("stamp", "/stamp")):
            item = create(client, find(client, kind, address=address)["handle"], "", "")
            for name, value in (("ID", 900), ("Name", f"CI {kind}")):
                set_param(client, item, name, value)
        button = create(client, find(client, "VirtualButton", address="/virtualButton")["handle"], "", "")
        for name, value in (("Page number", 9), ("Target ID", 900), ("Cuelist action", "Load and Go"), ("Cue ID", 3)):
            set_param(client, button, name, value)
        midi = create(client, find(client, "Interfaces", address="/interfaces")["handle"], "MIDI", "CI midi")
        m = client.call("organic_inspect", {"handle": midi})
        client.call("bk_configure", {"handle": midi, "revision": m["revision"], "data": {
            "containers": {"mappings": {"items": [{"type": "BaseItem", "niceName": "CI pad", "containers": {
                "actions": {"items": [{"type": "Load and Go", "niceName": "CI load", "parameters": [
                    {"controlAddress": "/cuelistID", "value": 900}, {"controlAddress": "/cueID", "value": 3.0}]}]}}}]}}}})
        itf = create(client, find(client, "Interfaces", address="/interfaces")["handle"], "DMX", "CI viz")
        set_param(client, itf, "DMX Type", "sACN")
        time.sleep(0.5)
        for name, value in (("Multicast", False), ("Remote Port", bk_live.SACN_ADDR[1]), ("Universe", 5),
                            ("Remote Host", "127.0.0.1")):
            set_param(client, children(client, itf)["sACN"]["handle"], name, value)
        time.sleep(1.0)

        kelvin_names(client)
        scene_change(client, socks)
        run("find", "ci live")
        run("dmx", 5, "1", "13-18")
        run("dmx", 77, "1", code=1)
        run("show", "effect", "ci effect")
        run("go", "ci live")
        if not children(client, cuelist)["is On"]["value"]:
            raise SystemExit("bk_live go: the cuelist is not on")
        run("go", "ci live", "prva", "--fade", 0.5)
        run("go", "ci live", "--fade", 0.5, code=1)  # a fade without a cue
        run("show", "cue", "ci live", "druha")
        run("colour", "ci live", "druha", 1, "1,0,0.5")
        run("colour", "ci live", "prva", 1, "#ff0000", "--to", "#0000ff", "--go")
        run("colour", "ci live", "prva", 1, "#00ff00", code=1)  # a gradient without its end
        run("colour", "ci live", "druha", 1, "0,0,0,1", code=1)  # no white in the command
        run("fade", "cue", "ci live", "druha", 3)
        run("rename", "cue", "ci live", "druha", "stvrta")
        run("reorder", "ci live", "tretia", 1, code=1)
        run("reorder", "ci live", "tretia", 1.5)
        run("autostart", "cuelist", "ci live", "off")
        run("off", "ci live")
        time.sleep(1.0)
        if children(client, cuelist)["is On"]["value"]:
            raise SystemExit("bk_live off: the cuelist is still on")
        for kind in ("effect", "stamp"):
            run("size", kind, f"ci {kind}", 0.4)
            run("fade", kind, f"ci {kind}", 1, 1.5)
            run("autostart", kind, f"ci {kind}", "off")
            run("start", kind, f"ci {kind}")
            run("stop", kind, f"ci {kind}")
            run("rename", kind, f"ci {kind}", f"CI {kind} novy")
        run("set", "effect", "ci effect novy", "Layer", 7)
        run("save", "ci", "--show", show + ".missing", "--backups", here, code=1)
        run("save", "ci", "--show", live_show, "--backups", here)
        run("save", "ci", "--show", live_show, "--backups", here, code=1)  # never over an older backup
        run("save", "ci2", "--show", show, "--backups", here, code=1)  # another file than the open one
    except BaseException:
        bk_state(proc, "live")
        raise
    finally:
        proc.kill()
        proc.wait()

    with open(live_show, encoding="utf-8") as f:
        saved = json.load(f)
    with open(os.path.join(here, "show_live.before-ci.olga"), encoding="utf-8") as f:
        if json.load(f) != doc:
            raise SystemExit("the backup is not the show from before the change")

    def params(item):
        return {p["controlAddress"]: p["value"] for p in item.get("parameters", [])}

    def item_900(kind):
        return next(i for i in saved[kind]["items"] if params(i).get("/id") == 900)

    cues = item_900("cuelist")["containers"]["cues"]["items"]
    result["cues"] = [(params(c)["/id"], c["niceName"]) for c in cues]

    def levels(cue):
        values = cue["containers"]["commands"]["items"][0]["containers"]["values"]["items"]
        return [(params(v).get("/value", 0), params(v).get("/valueTo", 0) if params(v).get("/thru") else None)
                for v in values]
    result["colour"] = levels(cues[2])
    result["gradient"] = levels(cues[0])
    result["fades"] = [params(cues[2]["containers"]["timing"]).get(a) for a in ("/htpInFade", "/htpOutFade", "/ltpFade")]
    for kind in ("effect", "stamp"):
        p = params(item_900(kind))
        result[kind] = [p.get(a) for a in ("/name", "/size", "/fadeIn", "/fadeOut", "/autoStart_Stop")]
    result["layer"] = params(item_900("effect")).get("/layer")
    result["button"] = [params(b).get("/cueID") for b in saved["virtualButton"]["items"]
                          if params(b).get("/targetID") == 900]
    pads = next(i for i in saved["interfaces"]["items"] if i["niceName"] == "CI midi")
    action = pads["containers"]["mappings"]["items"][0]["containers"]["actions"]["items"][0]
    result["pad"] = params(action).get("/cueID")
    want = {"cues": [(1.0, "prva"), (1.5, "tretia"), (2.0, "stvrta")],
            "colour": [(1.0, None), (0.0, None), (0.5, None)],
            "gradient": [(1.0, 0.0), (0.0, 0.0), (0.0, 1.0)],
            "fades": [3.0, 3.0, 3.0],
            "effect": ["CI effect novy", 0.4, 1.0, 1.5, False],
            "stamp": ["CI stamp novy", 0.4, 1.0, 1.5, False],
            "layer": 7, "button": [1.5], "pad": 1.5}
    bad = {}
    for key, value in want.items():
        got = json.loads(json.dumps(result[key]), parse_float=lambda x: round(float(x), 4))
        print(f"  {key}: {got}", flush=True)
        if got != json.loads(json.dumps(value)):
            bad[key] = got
    if bad:
        raise SystemExit(f"the saved show differs from what bk_live set: {bad}")
    return 0


def thru_check(exe, show, out):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import bk_mcp
    socks = open_sockets()
    copies = []
    for port in THRU_PORTS:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", port))
        s.setblocking(False)
        copies.append((port, s))

    def same_as_main(label):
        collect(socks + copies, 6.0)
        last = {p: dmx for p, _, dmx in collect(socks + copies, 1.5)}
        lit = sum(1 for v in last.get(PORTS[0], b"") if v)
        ok = [p for p in THRU_PORTS if last.get(p) == last.get(PORTS[0])]
        print(f"{label}: main universe {lit} channels lit, identical copies on {ok}", flush=True)
        if not lit or len(ok) != len(THRU_PORTS):
            raise SystemExit(f"{label}: every pass-through must send the main universe")

    if os.path.exists(out):
        os.remove(out)
    for label, path in (("added", show), ("after save and restart", out)):
        proc = launch(exe, path)
        try:
            wait_for_output(socks, proc)
            if path == show:
                collect(socks, 5.0)
                with open(bk_mcp.default_token_file(), encoding="utf-8") as f:
                    client = bk_mcp.Client(f.read().strip()).connect()
                interfaces = find(client, "Interfaces", address="/interfaces")["handle"]
                main_itf = children(client, interfaces)["HLAVNE SVETLA"]["handle"]
                for port in THRU_PORTS:
                    itf = create(client, interfaces, "DMX", f"CI copy {port}")
                    set_param(client, itf, "DMX Type", "Art-Net")
                    time.sleep(0.5)
                    output = children(client, children(client, itf)["ArtNet"]["handle"])["Output"]["handle"]
                    set_param(client, output, "Remote Port", port)
                    set_param(client, output, "Remote Host", "127.0.0.1")
                    thru = client.call("organic_inspect", {"handle": children(client, main_itf)["Pass-through"]["handle"]})
                    added = client.call("organic_add_controllable", {"handle": thru["handle"], "revision": thru["revision"],
                                                                     "type": "Default"})
                    target = client.call("organic_inspect", {"handle": itf})["address"]
                    client.call("organic_set_value", {"handle": added["handle"], "revision": added["revision"], "value": target})
            same_as_main(label)
            if path == show:
                client.call("bk_save", {"path": os.path.abspath(out)})
        except BaseException:
            bk_state(proc, "thru")
            raise
        finally:
            proc.kill()
            proc.wait()
    return 0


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
        return startup(argv[1], argv[2], float(argv[3]), argv[4] if len(argv) > 4 else "startup")
    if cmd == "mcp-starts":
        return mcp_starts(argv[1], argv[2], int(argv[3]))
    if cmd == "mcp":
        return mcp_check(argv[1], argv[2])
    if cmd == "go-tasks":
        with open(argv[1], encoding="utf-8") as f:
            d = json.load(f)
        add_go_tasks(d, int(argv[3]), [tuple(int(x) for x in r.split("-")) for r in argv[4:]])
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump(d, f)
        return 0
    if cmd == "thru":
        return thru_check(argv[1], argv[2], argv[3])
    if cmd == "features":
        return features_check(argv[1], argv[2])
    if cmd == "restart":
        return restart_check(argv[1], argv[2])
    if cmd == "phase":
        return phase_check(argv[1], argv[2])
    if cmd == "live":
        return live_check(argv[1], argv[2])
    if cmd == "midi-quit":
        return midi_quit_check(argv[1], argv[2])
    if cmd == "midi-port":
        return midi_port(argv[1])
    if cmd == "priority":
        return priority_check(argv[1], argv[2])
    if cmd == "midi-replug":
        return midi_replug_check(argv[1], argv[2])
    if cmd == "chase":
        return chase_check(argv[1], argv[2], float(argv[3]), given="given" in argv)
    if cmd == "glide":
        return glide_check(argv[1], argv[2])
    if cmd == "reload-stress":
        return reload_stress(argv[1], argv[2], int(argv[3]), int(argv[4]), int(argv[5]))
    if cmd == "reload":
        return reload_check(argv[1], argv[2])
    if cmd == "quit":
        return quit_check(argv[1], argv[2], argv[3] if len(argv) > 3 else "quit")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
