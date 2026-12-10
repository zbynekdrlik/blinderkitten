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

PAGE = 1          # virtual button page used for the pack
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
        # curve size follows the LED master; main() writes its current value
        size_p = led_link()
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


def over(**kw):
    """Relative intensity at curve size 2, as the show's own LED effects use it."""
    return param(INT, mode="Relative", size=2.0, **kw)


# effects whose master (effect /size) follows the LED master
LED_FX = {202, 203, 204, 205, 206, 211}


def led_link(value=1.0, addr="/size"):
    """A parameter that follows the "led bary" master (BK reference mode 2)."""
    return {"value": value, "controlMode": 2,
            "reference": {"value": LED_MASTER, "controlAddress": "/reference"},
            "controlAddress": addr}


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
    # size follows the "Sila led" master; Auto Start / Stop off, or moving the fader up from 0
    # starts every LED effect at once (owner, songs-snv 2026-12-10)
    master = [led_link(), p("/autoStart_Stop", False)] if fx_id in LED_FX else []
    return {"parameters": [p("/id", fx_id), p("/name", name), p("/layer", LAYER), *master,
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
    # colour effect: absolute R/G/B; intensity is added on top (relative), scaled
    # by the LED master on that param only, so the colours keep full strength
    (201, "CL Duha", 8, [row(G_LEDBAR, rainbow(NO_WAU)),
                         row(G_LEDBAR, [param(INT, mode="Relative", size=LED)],
                             keys=[(0, 1), (1, 1)])]),
    # the rest are intensity-only and Relative, like the show's own LED effects
    # (41-46): they add brightness over the colour of the running cue, and the
    # LED master on the effect size sets how strong they are (0 = no effect)
    # comet: bright head, 25 % long fading tail
    (202, "CL Kometa", 20, [row(G_LEDBAR, [over()], keys=[(0, 1), (0.25, 0), (1, 0)])]),
    # rings running out from the middle of the 5 bars (2 mirrored wings);
    # Backward makes them travel outward, the rising ramp keeps the tail
    # trailing towards the middle
    (203, "CL Stred-von", 30, [row(G_LEDBAR, [over(wings=2)],
                                   keys=[(0, 0), (0.7, 0), (1, 1)], direction="Backward")]),
    (204, "CL Ohen", 40, [row(G_LEDBAR, [over(spread=6.0)], curve="Perlin")]),
    # sparkle: every pixel flashes for 12 % of the cycle at a random moment
    (205, "CL Iskry", 45, [row(G_LEDBAR, [over(random_offsets=True)],
                               keys=[(0, 1), (0.12, 0), (1, 0)])]),
    (206, "CL Dychanie", 8, [row(G_LEDBAR, [over(buddying=18)])]),
    (211, "CL LED chase", 30, [row(G_LEDBAR, [over()], curve="Chaser",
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

# button grid on PAGE: (row, col) per effect id. Page 1 is laid out over the
# faders below it: col 1 beams, col 2 PARs, cols 3-4 LED bars, col 6 movements
# (above the speed fader). Only free cells: some invisible buttons point at
# cuelists that do not exist (col 1 rows 5-8, col 3 row 8, col 4 rows 5-6).
LAYOUT = {207: (1, 2), 208: (2, 2),
          201: (1, 4), 202: (2, 4), 203: (3, 4), 204: (4, 4), 205: (7, 4), 206: (8, 4),
          211: (7, 3),
          209: (1, 6), 210: (2, 6)}


def button(fx_id, name):
    # no custom colour: BK's own on/off colouring must stay visible
    r, c = LAYOUT[fx_id]
    return {"parameters": [p("/pageNumber", PAGE), p("/rowNumber", r), p("/colNumber", c),
                           p("/customText", name.removeprefix("CL ")),
                           p("/targetType", "Effect"), p("/targetID", fx_id),
                           p("/effectAction", "Toggle")],
            "niceName": f"VirtualButton p{PAGE} c{c} r{r} ",
            "containers": {"genericActions": {}}, "type": "VirtualButton"}


def is_pack_button(b):
    return val(b, "/targetType") == "Effect" and val(b, "/targetID") in FX_IDS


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
        holders = [e] + [prm for r in e["containers"]["curves"]["items"]
                         for prm in r["containers"]["parameters"]["items"]]
        for h in holders:
            for q in h["parameters"]:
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
    # drop the pack's own buttons (any page), keep every other button
    vb = [b for b in d["virtualButton"]["items"] if not is_pack_button(b)]
    used = {(val(b, "/pageNumber") or 1, val(b, "/rowNumber") or 1, val(b, "/colNumber") or 1)
            for b in vb}
    taken = sorted((r, c) for r, c in LAYOUT.values() if (PAGE, r, c) in used)
    if taken:
        sys.exit(f"page {PAGE}: cells (row, col) {taken} already hold a foreign button")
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
