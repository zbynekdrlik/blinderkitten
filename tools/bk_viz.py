#!/usr/bin/env python3
"""Build an Unreal Engine 3D preview of a BlinderKitten showfile.

Reads a BlinderKitten .olga and writes:
  - a copy of the .olga that also sends every used DMX interface as sACN
    unicast to 127.0.0.1:5568 (one sACN interface "vizN" per universe, fed by
    a pass-through target on the source interface). The real Art-Net
    outputs are left as they are.
  - an Unreal project folder: the .uproject (DMX + Python plugins), the DMX
    input port config, fixtures.json (the patch as the viewer needs it) and
    the viewer Python (tools/unreal/*.py) that builds the scene and drives it
    from the live DMX.

sACN, not Art-Net: on songs-snv Resolume Arena owns UDP 6454.

Usage: python bk_viz.py <in.olga> <out.olga> <unreal project dir>
"""
import json
import os
import re
import shutil
import sys

VIZ_PREFIXES = ("viz", "qlc")  # BK interfaces made by this tool (qlc*: the earlier QLC+ version)
VIZ_PREFIX = "viz"
SACN_HOST = "127.0.0.1"
SACN_PORT = 5568
PROJECT = "NewLevelChurchViz"
HERE = os.path.dirname(os.path.abspath(__file__))

COLOURS = ("red", "green", "blue", "white", "amber", "uv")
ROLES = {"intensity": "dimmer", "masterDimmer": "dimmer", "pan": "pan", "tilt": "tilt",
         "panFine": "panFine", "tiltFine": "tiltFine",
         "cTC": "ctc", "strobe": "strobe", "haze": "haze", **{c: c for c in COLOURS}}


def val(item, addr):
    for q in item.get("parameters", []):
        if q.get("controlAddress") == addr:
            return q.get("value")
    return None


ACCENTS = str.maketrans("âéèêàôçü", "aeeeaocu")


def short_name(name):
    """The control address BK makes of a nice name (OrganicUI's StringUtil::toShortName): "LED BAR 1-4" -> "ledBAR1_4"."""
    s = re.sub(r"[^A-Za-z0-9_# ]", "", re.sub(r"[-+()/\[\]{}<>^'@*$~\"]", "_", name).translate(ACCENTS))
    words = s.split()
    first = words[0].lower() if words[0].upper() == words[0] else words[0][0].lower() + words[0][1:]
    return first + "".join(w[0].upper() + w[1:] for w in words[1:])


# ---------------------------------------------------------------- BK patch

def bk_types(d):
    """type address -> (nice name, [(dmx channel, channel type, 16 bit)])"""
    types = {}
    for t in d["fixtureType"]["items"]:
        chans = []
        for c in t.get("containers", {}).get("channels", {}).get("items", []):
            ctype = (val(c, "/channelType") or "").split("/")[-1]
            chans.append((val(c, "/dmxChannel"), ctype, val(c, "/resolution") == "16bits"))
        types["/" + short_name(t["niceName"])] = (t["niceName"], sorted(chans))
    return types


def bk_patch(d):
    """[(fixture id, name, type address, interface address, dmx address)] of enabled patches."""
    out = []
    for f in d["fixture"]["items"]:
        for p in f["containers"]["patch"].get("items", []):
            if val(p, "/enabled") is False:
                continue
            out.append((val(f, "/id"), val(f, "/name"), val(f, "/fixtureType"),
                        val(p, "/interface"), val(p, "/address") or 1))
    return out


def bk_groups(d):
    """group name (without its "N - " prefix) -> set of fixture ids, from the group selections."""
    out = {}
    for g in d.get("group", {}).get("items", []):
        ids = set()
        for sel in g.get("containers", {}).get("selections", {}).get("items", []):
            first = val(sel, "/id")
            if first is None:
                continue
            last = val(sel, "/lastID") if val(sel, "/thru") else first
            ids.update(range(first, (last or first) + 1))
        out[re.sub(r"^\d+ - ", "", g.get("niceName", ""))] = ids
    return out


def is_viz(name):
    return name.startswith(VIZ_PREFIXES)


def universes(d, patch):
    """BK interface address -> sACN universe (1-based), in BK interface order."""
    used = {p[3] for p in patch}
    names = ["/" + short_name(i["niceName"]) for i in d["interfaces"]["items"]
             if i.get("type") == "DMX" and not is_viz(i["niceName"])]
    missing = used - set(names)
    if missing:
        sys.exit(f"fixtures patched to unknown DMX interfaces: {sorted(missing)}")
    return {n: i + 1 for i, n in enumerate(x for x in names if x in used)}


# ---------------------------------------------------------------- viewer patch

def layout(chans):
    """(channels before the pixels, [pixel heads]) as lists of indexes into chans.

    Pixels are the trailing run of equal colour blocks that start with red;
    a fixture with one red has no pixel heads."""
    reds = [i for i, c in enumerate(chans) if c[1] == "red"]
    if len(reds) < 2:
        return list(range(len(chans))), []
    size = len(chans) - reds[-1]
    starts = []
    for r in reversed(reds):
        block = chans[r:r + size]
        if r + size * (len(starts) + 1) != len(chans) or len(block) != size \
                or any(c[1] not in COLOURS for c in block):
            break
        starts.insert(0, r)
    if len(starts) < 2:
        return list(range(len(chans))), []
    return list(range(starts[0])), [list(range(s, s + size)) for s in starts]


def flatten(chans):
    """BK channels -> [(offset, channel type, is fine byte)]; a 16 bit channel takes two offsets."""
    flat = []
    for dmx, ctype, wide in chans:
        flat.append((dmx - 1, ctype, False))
        if wide:
            flat.append((dmx, ctype, True))
    return flat


def kind(flat, heads):
    kinds = {c[1] for c in flat}
    if {"pan", "tilt"} <= kinds:
        return "head"
    if heads:
        return "bar"
    if "haze" in kinds:
        return "hazer"
    if "red" in kinds:
        return "wash"
    return "spot"


def channel_map(flat, idxs):
    """role -> offset for the first channel of each role; fine bytes as <role>Fine."""
    out = {}
    for i in idxs:
        off, ctype, fine = flat[i]
        role = ROLES.get(ctype)
        if role:
            out.setdefault(role + ("Fine" if fine else ""), off)
    return out


# rough rig in metres: x across the stage (0 = centre), y depth (+ = towards the audience), z up
ROWS = {"bar": (0.5, 0.0, 0), "head": (1.5, 0.0, 0), "wash": (3.0, 5.0, -60),
        "spot": (4.5, 5.0, -60), "hazer": (0.0, 0.0, 0)}
WIDTH = 12.0
# real rig pieces (owner, #14): an aluminium truss gate on the floor, 6.5 m wide and 2 m high,
# behind the stage (GATE_Y < 0); the BK group in MOUNT sits on its top bar and shines straight at the
# viewer (yaw 0 = facing the audience). Owner: show only these PARs, the LED bars and the beams (+ haze);
# he moves them himself in Unreal.
# The other fixtures of the mounted group's types are not in the rig: the viewer leaves them out.
GATE_Y = -1.5
STRUCTURES = [{"name": "branka hlinik", "kind": "gate", "width": 6.5, "height": 2.0, "y": GATE_Y}]
# group 9 "PARKY" misses PAR 9-10 (#1): the 8 PARs are "PARKY vzadu" + "PARKY hore"
MOUNT = {"branka hlinik": ("PARKY vzadu", "PARKY hore")}
MOUNT_AIM = 0
SHOW_KINDS = ("head", "bar", "hazer")  # shown besides the mounted group


def mount(fixtures, tkeys, groups):
    """Place the MOUNT groups on their structures; drop the rest of their fixture types."""
    by_name = {s["name"]: s for s in STRUCTURES}
    mounted_types, keep = set(), []
    for sname, gnames in MOUNT.items():
        ids = set().union(*(groups.get(g, set()) for g in gnames))
        on = [f for f in fixtures if f["id"] in ids]
        if not on:
            continue
        st = by_name[sname]
        step = st["width"] / len(on)
        for i, f in enumerate(on):
            f["pos"] = [round(-st["width"] / 2 + step * (i + 0.5), 2), st["y"], st["height"]]
            f["aim"] = MOUNT_AIM
            f["yaw"] = 0
            f["mounted"] = True
        mounted_types |= {tkeys[f["id"]] for f in on}
    if not mounted_types:  # no MOUNT group in this show: keep every fixture
        return fixtures
    for f in fixtures:
        if f.pop("mounted", False) or (f["kind"] in SHOW_KINDS and tkeys[f["id"]] not in mounted_types):
            keep.append(f)
    return keep


def viewer_patch(patch, types, unis):
    by_kind = {}
    out = []
    for fid, name, tkey, itf, addr in sorted(patch, key=lambda p: p[0]):
        flat = flatten(types[tkey][1])
        master, heads = layout(flat)
        k = kind(flat, heads)
        fx = {"id": fid, "name": name, "kind": k, "universe": unis[itf], "address": addr,
              "channels": channel_map(flat, master), "pixels": [channel_map(flat, h) for h in heads]}
        by_kind.setdefault(k, []).append(fx)
        out.append(fx)
    for k, fxs in by_kind.items():
        y, z, tilt = ROWS[k]
        step = WIDTH / (len(fxs) + 1)
        for i, fx in enumerate(fxs):
            fx["pos"] = [round(-WIDTH / 2 + step * (i + 1), 2), y, z]
            fx["aim"] = tilt
    return out


# ---------------------------------------------------------------- BK: send to the viewer

def target(n, value):
    """The n-th pass-through of an interface."""
    return {"value": value, "controlAddress": f"/outputUniverse{n or ''}", "enabled": True, "type": "Target",
            "niceName": f"Output Universe {n}" if n else "Output Universe", "customizable": False, "removable": True,
            "description": "Target module to send the raw data to", "hideInEditor": False,
            "feedbackOnly": False}


def with_copy(ps, value):
    """The pass-throughs of an interface and one more, each with its own name. BK makes the address from the
    name when it saves: two of one name are one after the next load, and the operator's own output is lost (#59)."""
    out, taken = [], set()
    for q in [*ps, target(0, value)]:
        if q.get("niceName") in taken:
            n = next(i for i in range(1, len(ps) + 2) if f"Output Universe {i}" not in
                     taken | {p.get("niceName") for p in ps})
            q = {**q, **{k: target(n, value)[k] for k in ("niceName", "controlAddress")}}
        taken.add(q.get("niceName"))
        out.append(q)
    return out


def add_sacn(d, unis):
    """Add one sACN interface per universe and pass every source interface through to it."""
    items = [i for i in d["interfaces"]["items"] if not is_viz(i["niceName"])]
    for itf in items:
        thru = itf.setdefault("containers", {}).setdefault("pass_through", {})
        ps = [q for q in thru.get("parameters", [])
              if not str(q.get("value", "")).startswith(tuple(f"/interfaces/{p}" for p in VIZ_PREFIXES))]
        key = "/" + short_name(itf["niceName"])
        if key in unis:
            ps = with_copy(ps, f"/interfaces/{VIZ_PREFIX}{unis[key]}")
        if ps:
            thru["parameters"] = ps
        else:
            thru.pop("parameters", None)
    for u in sorted(unis.values()):
        items.append({"parameters": [{"value": True, "controlAddress": "/enabled"},
                                     {"value": "sACN", "controlAddress": "/dmxType"}],
                      "niceName": f"{VIZ_PREFIX}{u}", "type": "DMX",
                      "containers": {"sACN": {"parameters": [
                          {"value": u, "hexMode": False, "controlAddress": "/universe"},
                          {"value": False, "controlAddress": "/multicast"},
                          {"value": SACN_HOST, "controlAddress": "/remoteHost"},
                          {"value": SACN_PORT, "hexMode": False, "controlAddress": "/remotePort"}]}}})
    d["interfaces"]["items"] = items


# ---------------------------------------------------------------- Unreal project

UPROJECT = {"FileVersion": 3, "EngineAssociation": "5.8", "Category": "", "Description": "",
            "Plugins": [{"Name": n, "Enabled": True} for n in
                        ("DMXEngine", "DMXProtocol", "PythonScriptPlugin", "EditorScriptingUtilities")]}

PORT_GUID = "5A1C0DE0B1D64B7C9E0F0B1A2C3D4E5F"


def engine_ini(n_universes):
    return ("[/Script/DMXProtocol.DMXProtocolSettings]\n"
            "bDefaultReceiveDMXEnabled=True\n"
            "bAllFixturePatchesReceiveDMXInEditor=True\n"
            '+InputPortConfigs=(PortName="BlinderKitten",ProtocolName="sACN",'
            f'CommunicationType=Unicast,DeviceAddress="{SACN_HOST}",LocalUniverseStart=1,'
            f"NumUniverses={n_universes},ExternUniverseStart=1,PriorityStrategy=Highest,Priority=0,"
            f"PortGuid={PORT_GUID})\n\n"
            "[/Script/EngineSettings.GameMapsSettings]\n"
            "EditorStartupMap=/Game/Church.Church\n\n"
            "[/Script/PythonScriptPlugin.PythonScriptPluginSettings]\n"
            "bDeveloperMode=False\n")


def write_project(root, fixtures, n_universes, structures=()):
    os.makedirs(os.path.join(root, "Config"), exist_ok=True)
    py = os.path.join(root, "Content", "Python")
    os.makedirs(py, exist_ok=True)
    with open(os.path.join(root, PROJECT + ".uproject"), "w", encoding="utf-8") as f:
        json.dump(UPROJECT, f, indent=1)
    with open(os.path.join(root, "Config", "DefaultEngine.ini"), "w", encoding="utf-8") as f:
        f.write(engine_ini(n_universes))
    with open(os.path.join(py, "fixtures.json"), "w", encoding="utf-8") as f:
        json.dump(fixtures, f, indent=1, ensure_ascii=False)
    with open(os.path.join(py, "structures.json"), "w", encoding="utf-8") as f:
        json.dump(list(structures), f, indent=1, ensure_ascii=False)
    for name in ("init_unreal.py", "viz_look.py", "viz_scene.py"):
        shutil.copy(os.path.join(HERE, "unreal", name), os.path.join(py, name))


def main(src, dst_olga, project_dir):
    with open(src, encoding="utf-8") as f:
        d = json.load(f)
    types = bk_types(d)
    patch = bk_patch(d)
    unknown = {p[2] for p in patch} - set(types)
    if unknown:
        sys.exit(f"fixtures use unknown fixture types: {sorted(unknown)}")
    unis = universes(d, patch)
    groups = bk_groups(d)
    fixtures = mount(viewer_patch(patch, types, unis), {p[0]: p[2] for p in patch}, groups)
    used = {s for s, gs in MOUNT.items() if any(groups.get(g) for g in gs)}
    write_project(project_dir, fixtures, len(unis), [s for s in STRUCTURES if s["name"] in used])
    add_sacn(d, unis)
    with open(dst_olga, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    names = {"/" + short_name(i["niceName"]): i["niceName"] for i in d["interfaces"]["items"]}
    print(f"{len(patch)} fixtures, sACN universes "
          + ", ".join(f"{names[k]}={v}" for k, v in sorted(unis.items(), key=lambda x: x[1])))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
