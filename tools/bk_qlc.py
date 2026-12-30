#!/usr/bin/env python3
"""Build a QLC+ 5 3D preview of a BlinderKitten showfile.

Reads a BlinderKitten .olga and writes:
  - one QLC+ fixture definition (.qxf) per BK fixture type in use,
  - a QLC+ workspace (.qxw) with the same patch, placed in 3D, taking its DMX
    from BK as sACN (E1.31) on 127.0.0.1 with passthrough,
  - a copy of the .olga that also sends every used DMX interface to QLC+:
    one sACN interface per universe plus a pass-through target on the source
    interface. The real Art-Net outputs are left as they are.

sACN, not Art-Net: on songs-snv Resolume Arena owns UDP 6454.

Usage: python bk_qlc.py <in.olga> <out.olga> <out.qxw> <fixtures dir>
"""
import json
import os
import re
import sys
from xml.sax.saxutils import escape, quoteattr

MANUFACTURER = "BlinderKitten"
CREATOR = (" <Creator>\n  <Name>Q Light Controller Plus</Name>\n  <Version>5.3.1</Version>\n"
           "  <Author>bk_qlc.py</Author>\n </Creator>")
MODE = "BK"
QLC_PREFIX = "qlc"            # BK interfaces made by this tool: qlc1, qlc2, ...
SACN_HOST = "127.0.0.1"
SACN_PORT = 5568
QLC_LOOPBACK_LINE = "127.0.0.1"  # QLC+ E1.31 input lines are named by their IP

COLOURS = {"red": "IntensityRed", "green": "IntensityGreen", "blue": "IntensityBlue",
           "white": "IntensityWhite", "amber": "IntensityAmber", "uv": "IntensityUV"}
PRESETS = {"intensity": "IntensityMasterDimmer", "masterDimmer": "IntensityMasterDimmer",
           "pan": "PositionPan", "tilt": "PositionTilt",
           "panFine": "PositionPanFine", "tiltFine": "PositionTiltFine",
           "ptSpeed": "SpeedPanTiltFastSlow", "pTSpeed": "SpeedPanTiltFastSlow", **COLOURS}
GROUPS = {"color": "Colour", "cTC": "Colour", "colorCtrl": "Colour", "backColor": "Colour",
          "gobo": "Gobo", "gobo1": "Gobo", "gobo2": "Gobo", "goboShake": "Gobo",
          "gobo2Rot": "Gobo", "prism": "Prism", "prism1": "Prism", "prismRot": "Prism",
          "prism1Rot": "Prism", "zoom": "Beam", "focus": "Beam", "frost": "Beam",
          "haze": "Intensity", "": "Nothing"}
# owner (#17): show only these BK groups (when the show has them): the 8 PARs, the LED bars, the beams
SHOW_GROUPS = ("PARKY vzadu", "PARKY hore", "LED BAR", "Beam SNV")
# body size in mm, (width, height, depth), from QLC+'s own Shehds definitions of the same lights:
# LED Wall Wash 18x18W (1 m bar, 18 pixels), LED Flat Par 18x18W, 230W LED Beam Moving Head
SIZE = {"LED Bar (Beams)": (980, 82, 88), "Color Changer": (200, 265, 115), "Moving Head": (343, 537, 239)}


def val(item, addr):
    for q in item.get("parameters", []):
        if q.get("controlAddress") == addr:
            return q.get("value")
    return None


def short_name(name):
    """OrganicUI's control address for a nice name ("LED BAR 1-4" -> "ledBAR1_4")."""
    words = name.split()
    first = words[0].lower() if words[0].isupper() else words[0][0].lower() + words[0][1:]
    s = first + "".join(w[0].upper() + w[1:] for w in words[1:])
    return re.sub(r"[^A-Za-z0-9]", "_", s)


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


def shown(patch, groups):
    """The patch entries in SHOW_GROUPS; the whole patch when the show has none of them."""
    ids = set().union(*(groups.get(g, set()) for g in SHOW_GROUPS))
    return [p for p in patch if p[0] in ids] if ids else patch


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


def universes(d, patch):
    """BK interface address -> QLC+ universe index, in BK interface order."""
    used = {p[3] for p in patch}
    names = ["/" + short_name(i["niceName"]) for i in d["interfaces"]["items"]
             if i.get("type") == "DMX" and not i["niceName"].startswith(QLC_PREFIX)]
    missing = used - set(names)
    if missing:
        sys.exit(f"fixtures patched to unknown DMX interfaces: {sorted(missing)}")
    return {n: i for i, n in enumerate(x for x in names if x in used)}


# ---------------------------------------------------------------- QLC+ fixture definitions

def layout(chans):
    """Split channels into (master channels, [pixel heads]).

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
    heads = [list(range(s, s + size)) for s in starts]
    return list(range(starts[0])), heads


def fixture_kind(chans, heads):
    kinds = {c[1] for c in chans}
    if {"pan", "tilt"} & kinds:
        return "Moving Head"
    if heads:
        return "LED Bar (Beams)"
    if "haze" in kinds:
        return "Hazer"
    if "red" in kinds:
        return "Color Changer"
    return "Dimmer"


def channel_xml(name, ctype, fine=False):
    attr = f"Name={quoteattr(name)}"
    preset = PRESETS.get(ctype)
    if fine and preset in ("PositionPan", "PositionTilt"):
        preset += "Fine"
    if preset:
        return f' <Channel {attr} Preset="{preset}"/>'
    if ctype == "strobe":
        return (f' <Channel {attr}>\n  <Group Byte="0">Shutter</Group>\n'
                '  <Capability Min="0" Max="9" Preset="ShutterOpen">Open</Capability>\n'
                '  <Capability Min="10" Max="255" Preset="StrobeSlowToFast">Strobe</Capability>\n'
                ' </Channel>')
    group = GROUPS.get(ctype, "Maintenance")
    byte = 1 if fine else 0
    return (f' <Channel {attr}>\n  <Group Byte="{byte}">{group}</Group>\n'
            f'  <Capability Min="0" Max="255">{escape(ctype or "unused")}</Capability>\n'
            ' </Channel>')


def qxf(model, chans):
    # a 16 bit BK channel takes two DMX channels: coarse, then fine
    flat = []
    for dmx, ctype, wide in chans:
        flat.append((dmx, ctype, False))
        if wide:
            flat.append((dmx + 1, ctype, True))
    names = [f"{dmx} {ctype or 'unused'}{' fine' if fine else ''}" for dmx, ctype, fine in flat]
    _, heads = layout(flat)
    kind = fixture_kind(flat, heads)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<!DOCTYPE FixtureDefinition>",
             '<FixtureDefinition xmlns="http://www.qlcplus.org/FixtureDefinition">',
             CREATOR,
             f" <Manufacturer>{MANUFACTURER}</Manufacturer>", f" <Model>{escape(model)}</Model>",
             f" <Type>{kind}</Type>"]
    lines += [channel_xml(n, c[1], c[2]) for n, c in zip(names, flat)]
    lines.append(f" <Mode Name={quoteattr(MODE)}>")
    lines += [f'  <Channel Number="{i}">{escape(n)}</Channel>' for i, n in enumerate(names)]
    for h in heads:
        lines.append("  <Head>\n" + "\n".join(f"   <Channel>{i}</Channel>" for i in h) + "\n  </Head>")
    lines.append(" </Mode>")
    width = len(heads) or 1
    pan = ' PanMax="540" TiltMax="270"' if kind == "Moving Head" else ' PanMax="0" TiltMax="0"'
    lens = {"Moving Head": (2, 4), "LED Bar (Beams)": (15, 15)}.get(kind, (25, 25))
    w, h, dpt = SIZE.get(kind, (300, 300, 300))
    lines.append(" <Physical>\n  <Bulb Type=\"LED\" Lumens=\"0\" ColourTemperature=\"0\"/>\n"
                 f"  <Dimensions Weight=\"5\" Width=\"{w}\" Height=\"{h}\" Depth=\"{dpt}\"/>\n"
                 f"  <Lens Name=\"Other\" DegreesMin=\"{lens[0]}\" DegreesMax=\"{lens[1]}\"/>\n"
                 f"  <Focus Type=\"{'Head' if kind == 'Moving Head' else 'Fixed'}\"{pan}/>\n"
                 f"  <Layout Width=\"{width}\" Height=\"1\"/>\n </Physical>")
    lines.append("</FixtureDefinition>\n")
    return "\n".join(lines), len(flat)


def qxf_file(model):
    return re.sub(r"[^A-Za-z0-9]+", "-", f"{MANUFACTURER} {model}").strip("-") + ".qxf"


# ---------------------------------------------------------------- QLC+ workspace

def place(patch, types):
    """Rough 3D layout in mm (x across, y up, z depth). The operator can move them in QLC+."""
    by_kind = {}
    for fx in patch:
        kind = fixture_kind(types[fx[2]][1], layout(types[fx[2]][1])[1])
        by_kind.setdefault(kind, []).append(fx)
    # kind: (y = height, z = depth from the back of the stage, x rotation, row width), all in mm.
    # QLC+ 3D (as in its 3D demo): YPos 80 is on the floor, XRot 0 points down, 180 up.
    # The PARs hang at 2 m on the 6.5 m gate at the back (#14) and the bars stand on the stage, both
    # shining at the audience (XRot 90 = forward); the beams stand on the stage pointing up.
    # LED bars are "LED Bar (Beams)": QLC+ draws one beam per head on a bar body of the declared width.
    rows = {"Color Changer": (2000, 300, 80, 6500), "LED Bar (Beams)": (80, 1500, 90, 10000),
            "Moving Head": (80, 2500, 180, 8000), "Dimmer": (3000, 300, 0, 10000),
            "Hazer": (80, 300, 0, 10000)}
    pos = {}
    for kind, fxs in by_kind.items():
        y, z, rot, width = rows.get(kind, (80, 1000, 0, 10000))
        step = width / len(fxs)
        x0 = 6000 - width / 2 + step / 2  # centred on the 12 m grid
        for i, fx in enumerate(sorted(fxs, key=lambda f: f[0])):
            pos[fx[0]] = (round(x0 + step * i), y, z, rot)
    return pos


def qxw(patch, types, unis, names):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<!DOCTYPE Workspace>",
             '<Workspace xmlns="http://www.qlcplus.org/Workspace" CurrentWindow="FixtureManager">',
             CREATOR, " <Engine>", "  <InputOutputMap>"]
    for itf, u in sorted(unis.items(), key=lambda x: x[1]):
        lines.append(f'   <Universe Name={quoteattr(names[itf])} ID="{u}" Passthrough="True">\n'
                     f'    <Input Plugin="E1.31" Name="{QLC_LOOPBACK_LINE}" UID="{QLC_LOOPBACK_LINE}" Line="0">\n'
                     f'     <PluginParameters multicast="0" ucastPort="{SACN_PORT}" universe="{u + 1}"/>\n'
                     "    </Input>\n   </Universe>")
    lines.append("  </InputOutputMap>")
    for fid, name, tkey, itf, addr in patch:
        model, chans = types[tkey]
        n = qxf(model, chans)[1]
        lines.append(f"  <Fixture>\n   <Manufacturer>{MANUFACTURER}</Manufacturer>\n"
                     f"   <Model>{escape(model)}</Model>\n   <Mode>{MODE}</Mode>\n"
                     f"   <ID>{fid}</ID>\n   <Name>{escape(name)}</Name>\n"
                     f"   <Universe>{unis[itf]}</Universe>\n   <Address>{addr - 1}</Address>\n"
                     f"   <Channels>{n}</Channels>\n  </Fixture>")
    lines.append('  <Monitor DisplayMode="1" ShowLabels="1">\n   <ChannelStyle>0</ChannelStyle>\n'
                 '   <ValueStyle>0</ValueStyle>\n   <Grid Width="12" Height="6" Depth="8" Units="0" POV="1"/>')
    for fid, (x, y, z, rot) in sorted(place(patch, types).items()):
        r = f' XRot="{rot}"' if rot else ""
        lines.append(f'   <FxItem ID="{fid}" XPos="{x}" YPos="{y}" ZPos="{z}"{r}/>')
    lines += ["  </Monitor>", " </Engine>", "</Workspace>\n"]
    return "\n".join(lines)


# ---------------------------------------------------------------- BK: send to QLC+

def target(n, value):
    """The n-th pass-through of an interface. BK makes the address from the nice name when it saves, so
    two of the same name are one after the next load, and the operator's own output is lost (#59)."""
    return {"value": value, "controlAddress": f"/outputUniverse{n or ''}", "enabled": True, "type": "Target",
            "niceName": f"Output Universe {n}" if n else "Output Universe", "customizable": False, "removable": True,
            "description": "Target module to send the raw data to", "hideInEditor": False,
            "feedbackOnly": False}


def add_sacn(d, unis):
    """Add one sACN interface per QLC+ universe and pass every source interface through to it."""
    items = [i for i in d["interfaces"]["items"] if not i["niceName"].startswith(QLC_PREFIX)]
    for itf in items:
        thru = itf.setdefault("containers", {}).setdefault("pass_through", {})
        ps = [q for q in thru.get("parameters", [])
              if not str(q.get("value", "")).startswith(f"/interfaces/{QLC_PREFIX}")]
        key = "/" + short_name(itf["niceName"])
        if key in unis:
            taken = {q["controlAddress"] for q in ps}
            n = next(i for i in range(len(ps) + 1) if f"/outputUniverse{i or ''}" not in taken)
            ps.append(target(n, f"/interfaces/{QLC_PREFIX}{unis[key] + 1}"))
        if ps:
            thru["parameters"] = ps
        else:
            thru.pop("parameters", None)
    for u in sorted(unis.values()):
        items.append({"parameters": [{"value": True, "controlAddress": "/enabled"},
                                     {"value": "sACN", "controlAddress": "/dmxType"}],
                      "niceName": f"{QLC_PREFIX}{u + 1}", "type": "DMX",
                      "containers": {"sACN": {"parameters": [
                          {"value": u + 1, "hexMode": False, "controlAddress": "/universe"},
                          {"value": False, "controlAddress": "/multicast"},
                          {"value": SACN_HOST, "controlAddress": "/remoteHost"},
                          {"value": SACN_PORT, "hexMode": False, "controlAddress": "/remotePort"}]}}})
    d["interfaces"]["items"] = items


def main(src, dst_olga, dst_qxw, fixtures_dir):
    with open(src, encoding="utf-8") as f:
        d = json.load(f)
    types = bk_types(d)
    patch = bk_patch(d)
    unknown = {p[2] for p in patch} - set(types)
    if unknown:
        sys.exit(f"fixtures use unknown fixture types: {sorted(unknown)}")
    unis = universes(d, patch)  # from the whole patch: QLC+ universe n reads BK sACN universe n + 1
    patch = shown(patch, bk_groups(d))
    names = {"/" + short_name(i["niceName"]): i["niceName"] for i in d["interfaces"]["items"]}
    os.makedirs(fixtures_dir, exist_ok=True)
    for tkey in sorted({p[2] for p in patch}):
        model, chans = types[tkey]
        with open(os.path.join(fixtures_dir, qxf_file(model)), "w", encoding="utf-8") as f:
            f.write(qxf(model, chans)[0])
    with open(dst_qxw, "w", encoding="utf-8") as f:
        f.write(qxw(patch, types, unis, names))
    add_sacn(d, unis)
    with open(dst_olga, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    print(f"{len(patch)} fixtures, {len({p[2] for p in patch})} types, universes "
          + ", ".join(f"{names[k]}={v}" for k, v in sorted(unis.items(), key=lambda x: x[1])))


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
