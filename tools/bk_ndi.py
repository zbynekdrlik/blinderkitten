"""Add the NDI colour Stamps to a showfile (#20): light colour taken from a Resolume NDI output.

Adds (additions only, the rest of the show is untouched):
- layout LAYOUT_ID "NDI": the LED bars on one line (their 18 pixels spread along it) in the lower
  part of the picture, the PARs on a line in the upper part. Move them in BK's layout editor.
- Stamp 1 "NDI pixel": each light takes the colour of the picture where it sits in the layout.
- Stamp 2 "NDI priemer": every light takes the average colour of the whole picture
  ("Average colour", bk-patch/0002-stamp-average-colour.patch).
  Both Stamps share solo pool 1, so starting one stops the other: that is the operator's switch.
- virtual buttons on page 1, column BUTTON_COL, rows 1 and 2: toggle the two Stamps.

The Stamps pull the light to the picture colour as their size (master) rises ("Attracted"):
red/green/blue from the pixel, intensity to full, white/amber/UV to 0, so a cue colour cannot
wash the picture out.

usage: bk_ndi.py in.olga out.olga [NDI source name]
"""
import json
import sys

NDI_SOURCE = "SONGS-SNV (Arena - BG)"  # Resolume Arena on songs-snv publishes Advanced Output screen "BG" as "<HOST> (Arena - BG)"
LAYOUT_ID = 2
BARS = (80, 84)  # LED BAR group, 18 pixels each
PARS = (64, 71)  # PARKY vzadu + PARKY hore, the 8 PARs
STAMPS = ((1, "NDI pixel", False), (2, "NDI priemer", True))
SOLO_POOL = 1
BUTTON_PAGE, BUTTON_COL = 1, 5
# the picture covers the layout from -10 to 10 in x, 16:9
VIDEO_SIZE = [20.0, 11.25]


def p(address, value, **extra):
    d = {"value": value, "controlAddress": address}
    d.update(extra)
    return d


def selection(first, last):
    return {"parameters": [p("/targetType", "Fixture"), p("/id", first, hexMode=False), p("/thru", True),
                           p("/lastID", last, hexMode=False), p("/channelType", "")],
            "niceName": "Selection", "type": "BaseItem"}


def line(name, first, last, start, end, spread):
    return {"parameters": [p("/type", "Line"), p("/position", start), p("/endPosition", end),
                           p("/spreadSubfixts", spread)],
            "niceName": name,
            "containers": {"selections": {"items": [selection(first, last)]}},
            "type": "BKPath"}


def layout():
    return {"parameters": [p("/id", LAYOUT_ID, hexMode=False), p("/name", "NDI"), p("/viewOutput", True)],
            "niceName": f"{LAYOUT_ID} - NDI",
            "containers": {"paths": {"items": [
                line("LED bary", *BARS, [-9.0, -3.0], [9.0, -3.0], True),
                line("Parky", *PARS, [-8.0, 3.0], [8.0, 3.0], False)]}},
            "type": "Layout"}


def mapping(name, channel, pixel, base, out=(0.0, 1.0)):
    return {"parameters": [p("/pixelValue", pixel), p("/channelType", channel), p("/stampMode", "Attracted"),
                           p("/baseValue", base), p("/outputRange", list(out))],
            "niceName": name, "type": "StampMapping"}


MAPPINGS = (
    ("Red", "/color/channelTypes/red", "Red", 0.0),
    ("Green", "/color/channelTypes/green", "Green", 0.0),
    ("Blue", "/color/channelTypes/blue", "Blue", 0.0),
    ("Intensity", "/dimmer/channelTypes/intensity", "Luma", 1.0, (0.0, 0.0)),
    ("White", "/color/channelTypes/white", "Luma", 0.0, (0.0, 0.0)),
    ("Amber", "/color/channelTypes/amber", "Luma", 0.0, (0.0, 0.0)),
    ("UV", "/color/channelTypes/uv", "Luma", 0.0, (0.0, 0.0)),
)


def stamp(sid, name, average, source):
    return {"parameters": [p("/id", sid, hexMode=False), p("/name", name), p("/ndiSource", source),
                           p("/layoutID", LAYOUT_ID, hexMode=False), p("/videoPosition", [0.0, 0.0]),
                           p("/videoSize", VIDEO_SIZE), p("/averageColour", average),
                           p("/soloPool", SOLO_POOL, hexMode=False)],
            "niceName": f"{sid} - {name}",
            "containers": {
                "selections": {"items": [selection(*BARS), selection(*PARS)]},
                "pixelMappings": {"items": [mapping(*m) for m in MAPPINGS]}},
            "type": "Stamp"}


def button(row, sid, name):
    # a Generic Actions button shows no text of its own: Custom Text names it
    return {"parameters": [p("/pageNumber", BUTTON_PAGE, hexMode=False), p("/rowNumber", row, hexMode=False),
                           p("/colNumber", BUTTON_COL, hexMode=False), p("/targetType", "Generic Actions"),
                           p("/customText", name)],
            "niceName": f"VirtualButton p{BUTTON_PAGE} c{BUTTON_COL} r{row} ",
            "containers": {"genericActions": {"hideInEditor": False, "items": [
                {"parameters": [p("/stampID", sid, hexMode=False)], "niceName": "Stamp Toggle",
                 "type": "Stamp Toggle"}]}},
            "type": "VirtualButton"}


def ids(items):
    return {q.get("value") for it in items for q in it.get("parameters", []) if q.get("controlAddress") == "/id"}


def add_ndi(d, source=NDI_SOURCE):
    plans = d.setdefault("2dPlans", {}).setdefault("items", [])
    if LAYOUT_ID in ids(plans):
        raise SystemExit(f"layout {LAYOUT_ID} already exists")
    stamps = d.setdefault("stamp", {}).setdefault("items", [])
    taken = ids(stamps) & {s[0] for s in STAMPS}
    if taken:
        raise SystemExit(f"stamp ids {sorted(taken)} already exist")
    buttons = d.setdefault("virtualButton", {}).setdefault("items", [])
    for b in buttons:
        q = {x["controlAddress"]: x.get("value") for x in b.get("parameters", [])}
        if (q.get("/pageNumber", 0), q.get("/colNumber", 0)) == (BUTTON_PAGE, BUTTON_COL):
            raise SystemExit(f"virtual button page {BUTTON_PAGE} column {BUTTON_COL} is not free")
    plans.append(layout())
    stamps.extend(stamp(sid, name, avg, source) for sid, name, avg in STAMPS)
    buttons.extend(button(row, sid, name) for row, (sid, name, _) in enumerate(STAMPS, start=1))
    return d


def main():
    src, dst = sys.argv[1], sys.argv[2]
    source = sys.argv[3] if len(sys.argv) > 3 else NDI_SOURCE
    with open(src, encoding="utf-8") as fh:
        d = json.load(fh)
    add_ndi(d, source)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)
    print(f"{dst}: layout {LAYOUT_ID} NDI, stamps {[s[1] for s in STAMPS]} from {source!r}, "
          f"buttons page {BUTTON_PAGE} column {BUTTON_COL}")


if __name__ == "__main__":
    main()
