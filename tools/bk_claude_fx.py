#!/usr/bin/env python3
"""Add the "CLAUDE" effect pack to a BlinderKitten showfile (.olga, JSON).

Idempotent: effects with id in FX_IDS and virtual buttons on PAGE are
replaced on every run. Duplicate effect names get their target group
appended, so the operator can tell them apart (IDs, and so every button
and fader, stay unchanged).

Usage: python bk_claude_fx.py <in.olga> <out.olga>
"""
import json
import sys

PAGE = 3          # virtual button page used for the pack
LAYER = 5         # above the show's own effects (layer 1)

# group ids in NewLevelChurch
G_LEDBAR, G_PARKY, G_BEAM = 13, 9, 6

INT = "/dimmer/channelTypes/intensity"
R, G, B = "/color/channelTypes/red", "/color/channelTypes/green", "/color/channelTypes/blue"
W, A, UV = "/color/channelTypes/white", "/color/channelTypes/amber", "/color/channelTypes/uv"
PAN, TILT = "/position/channelTypes/pan", "/position/channelTypes/tilt"

# curve presets in NewLevelChurch: 1 Sin, 2 Cos
SIN, COS = 1, 2

# the show's "led bary" multiplicator: master for LED bar intensity
LED_MASTER = "/multiplicators/ledBary/multValue"


def p(addr, value):
    item = {"value": value, "controlAddress": addr}
    if isinstance(value, int) and not isinstance(value, bool):
        item["hexMode"] = False
    return item


def param(channel, mode="Absolute", size=1.0, base=0.0, first=0.0, spread=1.0,
          buddying=1, wings=1, random_offsets=False):
    if size != LED:
        size_p = p("/size", float(size))
    else:
        # curve size follows the "led bary" master (BK reference mode 2);
        # the value is replaced with the master's current value in main()
        size_p = {"value": 1.0, "controlMode": 2,
                  "reference": {"value": LED_MASTER, "controlAddress": "/reference"},
                  "controlAddress": "/size"}
    ps = [p("/channelType", channel), p("/effectMode", mode), size_p,
          p("/baseValue", float(base)), p("/firstElementPosition", float(first)),
          p("/elementsSpread", float(spread)), p("/buddying", buddying), p("/wings", wings)]
    if random_offsets:
        ps.append(p("/randomizeOffsets", True))
    return {"parameters": ps, "niceName": "Param", "type": "BaseItem"}


LED = "led"   # param(size=LED): the intensity curve is scaled by the LED master


def const(channel, value):
    """Channel held at a fixed value (absolute, curve size 0)."""
    return param(channel, size=0.0, base=value)


def drawn(keys):
    """A drawn curve from (position, value) points, linear between them.

    Values stay inside 0..1: BlinderKitten does not clamp a negative
    intensity to 0 (it comes out as full brightness), so a short pulse is
    drawn, never made with a negative base value."""
    items = []
    for i, (pos, value) in enumerate(keys):
        items.append({"parameters": [p("/position", float(pos)), p("/value", float(value)),
                                     p("/easingType", "Linear")],
                      "niceName": "Key" if i == 0 else f"Key {i}", "type": "Key"})
    return {"parameters": [p("/length", 1.0), p("/viewValueRange", [0.0, 1.0]),
                           {"value": [0.0, 1.0], "controlAddress": "/range", "enabled": True}],
            "items": items}


def row(group, params, curve="Preset", preset=SIN, direction="Forward", origin=0.0,
        chaser_fade=0.0, chaser_buddying=1, keys=None):
    if keys is not None:
        curve = "Drawed"
    cps = [p("/direction", direction), p("/curveType", curve)]
    if curve == "Preset":
        cps.append(p("/curvePresetID", preset))
    if curve == "Chaser":
        cps += [p("/chaserFade", float(chaser_fade)), p("/chaserBuddying", chaser_buddying)]
    if origin:
        cps.append(p("/curveOrigin", float(origin)))
    curve_container = {"parameters": cps}
    if keys is not None:
        curve_container["containers"] = {"curve": drawn(keys)}
    sel = {"parameters": [p("/targetType", "Group"), p("/id", group), p("/channelType", "")],
           "niceName": "Selection", "type": "BaseItem"}
    for i, prm in enumerate(params):
        prm["niceName"] = "Param" if i == 0 else f"Param {i}"
    return {"niceName": "EffectRow", "type": "BaseItem",
            "containers": {"curve": curve_container,
                           "selections": {"items": [sel]},
                           "parameters": {"items": params}}}


def effect(fx_id, name, speed, rows):
    for i, r in enumerate(rows):
        r["niceName"] = "EffectRow" if i == 0 else f"EffectRow {i}"
    return {"parameters": [p("/id", fx_id), p("/name", name), p("/layer", LAYER),
                           p("/speed", float(speed)), p("/fadeIn", 1.0), p("/fadeOut", 1.0),
                           p("/beatByCycles", float(BEATS[fx_id]))],
            "niceName": f"{fx_id} - {name}", "type": "Effect",
            "containers": {"speedMultiplicators": {}, "sizeMultiplicators": {},
                           "curves": {"items": rows}}}


def rainbow(extra=()):
    """R, G, B sines 120 degrees apart: a hue wheel spread over the group."""
    return [param(R, first=0.0), param(G, first=1 / 3), param(B, first=2 / 3), *extra]


NO_WAU = (const(W, 0.0), const(A, 0.0), const(UV, 0.0))

# (id, name, speed in cycles/min, rows)
PACK = [
    (201, "CL Duha", 8, [row(G_LEDBAR, rainbow(NO_WAU)),
                                # flat curve: intensity = the LED master
                                row(G_LEDBAR, [param(INT, size=LED)], keys=[(0, 1), (1, 1)])]),
    # comet: bright head, 25 % long fading tail, black elsewhere
    (202, "CL Kometa", 20, [row(G_LEDBAR, [param(INT, size=LED),
                                           const(R, 1.0), const(G, 0.55), const(B, 0.15),
                                           const(W, 1.0), const(A, 0.6), const(UV, 0.0)],
                                keys=[(0, 1), (0.25, 0), (1, 0)])]),
    # rings running out from the middle of the 5 bars (2 mirrored wings);
    # Backward makes them travel outward, the rising ramp keeps the tail
    # trailing towards the middle
    (203, "CL Stred-von", 30, [row(G_LEDBAR, [param(INT, size=LED, wings=2),
                                              const(R, 0.0), const(G, 0.35), const(B, 1.0),
                                              const(W, 0.0), const(A, 0.0), const(UV, 0.4)],
                                   keys=[(0, 0), (0.7, 0), (1, 1)], direction="Backward")]),
    (204, "CL Ohen", 40, [row(G_LEDBAR, [param(INT, size=LED, spread=6.0),
                                         param(R, size=0.25, base=0.75, spread=6.0),
                                         param(G, size=0.3, base=0.0, spread=6.0),
                                         const(B, 0.0), const(W, 0.0), const(A, 0.5),
                                         const(UV, 0.0)],
                              curve="Perlin")]),
    # sparkle: every pixel flashes for 12 % of the cycle at a random moment
    (205, "CL Iskry", 45, [row(G_LEDBAR, [param(INT, size=LED, random_offsets=True),
                                          const(R, 0.8), const(G, 0.85), const(B, 1.0),
                                          const(W, 1.0), const(A, 0.0), const(UV, 0.0)],
                               keys=[(0, 1), (0.12, 0), (1, 0)])]),
    (206, "CL Dychanie", 8, [row(G_LEDBAR, [param(INT, size=LED, buddying=18),
                                            const(R, 0.8), const(G, 0.0), const(B, 1.0),
                                            const(W, 0.0), const(A, 0.0), const(UV, 0.6)])]),
    # intensity only: runs over whatever colour the bars already have
    (211, "CL LED chase", 30, [row(G_LEDBAR, [param(INT, size=LED)], curve="Chaser",
                                   chaser_fade=1.0, chaser_buddying=6)]),
    (207, "CL PAR duha", 6, [row(G_PARKY, rainbow((const(W, 0.0), const(INT, 1.0))))]),
    # intensity only, like 211
    (208, "CL PAR chase", 30, [row(G_PARKY, [param(INT)], curve="Chaser", chaser_fade=0.5)]),
    (209, "CL Beam vejar", 8, [row(G_BEAM, [param(PAN, mode="Relative", size=0.15, wings=2)],
                                   origin=0.5)]),
    (210, "CL Beam kruh", 10, [row(G_BEAM, [param(PAN, mode="Relative", size=0.12, spread=0.5)],
                                   origin=0.5),
                               row(G_BEAM, [param(TILT, mode="Relative", size=0.12, spread=0.5)],
                                   preset=COS, origin=0.5)]),
]
FX_IDS = {e[0] for e in PACK}

# tap tempo: beats per effect cycle (BK default is 1, far too fast for a
# slow rainbow); at 120 BPM these land near the speeds above
BEATS = {201: 16, 202: 4, 203: 4, 204: 4, 205: 2, 206: 16, 211: 4,
         207: 16, 208: 4, 209: 16, 210: 16}
TEMPO_MAPPING = "tempo"   # the show's tap tempo MIDI mapping (APC mini note 119)

# button grid on PAGE: (row, col) per effect id
LAYOUT = {201: (1, 1), 202: (1, 2), 203: (1, 3), 204: (1, 4), 205: (1, 5), 206: (1, 6),
          211: (1, 7), 207: (2, 1), 208: (2, 2), 209: (3, 1), 210: (3, 2)}


def button(fx_id, name):
    # no custom colour: BK's own on/off colouring must stay visible
    r, c = LAYOUT[fx_id]
    return {"parameters": [p("/pageNumber", PAGE), p("/rowNumber", r), p("/colNumber", c),
                           p("/customText", name.removeprefix("CL ")),
                           p("/targetType", "Effect"), p("/targetID", fx_id),
                           p("/effectAction", "Toggle")],
            "niceName": f"VirtualButton p{PAGE} c{c} r{r} ",
            "containers": {"genericActions": {}}, "type": "VirtualButton"}


def val(item, addr):
    for q in item.get("parameters", []):
        if q.get("controlAddress") == addr:
            return q.get("value")
    return None


def set_val(item, addr, value):
    for q in item["parameters"]:
        if q.get("controlAddress") == addr:
            q["value"] = value
            return
    item["parameters"].append(p(addr, value))


def rename_duplicates(d):
    groups = {val(g, "/id"): val(g, "/name") for g in d["group"]["items"]}
    effects = d["effect"]["items"]
    names = {}
    for e in effects:
        names.setdefault(val(e, "/name") or "New effect", []).append(e)
    renamed = []
    for name, items in names.items():
        if len(items) < 2:
            continue
        for e in items:
            targets = []
            for r in e["containers"]["curves"].get("items", []):
                for s in r["containers"]["selections"].get("items", []):
                    gname = groups.get(val(s, "/id")) if val(s, "/targetType") == "Group" else None
                    targets.append(gname or f"fixture {val(s, '/id')}")
            new = f"{name} ({', '.join(dict.fromkeys(targets)) or 'bez cieľa'}) #{val(e, '/id')}"
            set_val(e, "/name", new)
            e["niceName"] = f"{val(e, '/id')} - {new}"
            renamed.append(e["niceName"])
    return renamed


def master_value(d):
    """Current value of the "led bary" multiplicator; exit when the show has none."""
    name = LED_MASTER.split("/")[2]
    for m in d.get("multiplicators", {}).get("items", []):
        if m["niceName"].replace(" ", "").lower() == name.lower():
            return val(m, "/multValue")
    sys.exit(f"multiplicator {name!r} not found: the LED effects need it")


def fill_master(effects, value):
    """Write the master's current value into every linked param, as BK saves it."""
    for e in effects:
        if val(e, "/id") not in FX_IDS:
            continue
        for r in e["containers"]["curves"]["items"]:
            for prm in r["containers"]["parameters"]["items"]:
                for q in prm["parameters"]:
                    if q.get("controlMode") == 2:
                        q["value"] = value


def add_to_tempo(d):
    """Let the show's tap tempo button also tap the pack (an extra FX action)."""
    lo, hi = min(FX_IDS), max(FX_IDS)
    found = False
    for itf in d["interfaces"]["items"]:
        for m in itf.get("containers", {}).get("mappings", {}).get("items", []):
            if m.get("niceName") != TEMPO_MAPPING:
                continue
            actions = m["containers"]["actions"].setdefault("items", [])
            found = True
            if any(a.get("type") == "FX" and val(a, "/firstID") == lo for a in actions):
                continue
            actions.append({"parameters": [p("/firstID", lo), p("/lastID", hi)],
                            "niceName": "FX CLAUDE", "type": "FX"})
    if not found:
        sys.exit(f"no {TEMPO_MAPPING!r} MIDI mapping: tap tempo would miss the pack")


def main(src, dst):
    with open(src, encoding="utf-8") as f:
        d = json.load(f)
    led_master = master_value(d)
    renamed = rename_duplicates(d)
    add_to_tempo(d)
    fx = [e for e in d["effect"]["items"] if val(e, "/id") not in FX_IDS]
    used = {val(e, "/id") for e in fx}
    clash = used & FX_IDS
    if clash:
        sys.exit(f"effect id clash: {sorted(clash)}")
    fx += [effect(i, n, s, rows) for i, n, s, rows in PACK]
    fill_master(fx, led_master)
    fx.sort(key=lambda e: val(e, "/id"))
    d["effect"]["items"] = fx
    vb = [b for b in d["virtualButton"]["items"] if val(b, "/pageNumber") != PAGE]
    taken = [b for b in d["virtualButton"]["items"] if val(b, "/pageNumber") == PAGE
             and val(b, "/customText") is None]
    if taken:
        sys.exit(f"page {PAGE} already holds {len(taken)} foreign buttons")
    vb += [button(i, n) for i, n, _, _ in PACK]
    d["virtualButton"]["items"] = vb
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    print(f"added {len(PACK)} effects, {len(PACK)} buttons on page {PAGE}")
    for r in renamed:
        print("renamed:", r)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
