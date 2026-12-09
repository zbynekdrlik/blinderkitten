"""DMX -> what a fixture looks like. Pure Python, no Unreal import, so it is unit tested."""


def _byte(dmx, fx, off):
    if off is None:
        return None
    data = dmx.get(fx["universe"])
    i = fx["address"] - 1 + off
    return data[i] if data is not None and i < len(data) else 0


def _level(dmx, fx, chans, role, default=255):
    v = _byte(dmx, fx, chans.get(role))
    return (default if v is None else v) / 255.0


def colour(dmx, fx, chans):
    """RGB 0..1 from any of red/green/blue/white/amber/uv; None when the block has no colour."""
    if not any(c in chans for c in ("red", "green", "blue", "white", "amber", "uv")):
        return None
    r, g, b, w, a, uv = (_level(dmx, fx, chans, c, 0) for c in ("red", "green", "blue", "white", "amber", "uv"))
    return (min(1.0, r + w + a + 0.3 * uv), min(1.0, g + w + 0.5 * a), min(1.0, b + w + 0.6 * uv))


def _wide(dmx, fx, chans, role):
    hi = _byte(dmx, fx, chans.get(role))
    lo = _byte(dmx, fx, chans.get(role + "Fine"))
    return ((hi or 0) * 256 + (lo or 0)) / 65535.0 if lo is not None else (hi or 0) / 255.0


def look(fx, dmx):
    """{intensity, colour, pan, tilt, pixels} for one fixture. dmx: {universe: bytes}."""
    ch = fx["channels"]
    dim = _level(dmx, fx, ch, "dimmer")
    out = {"intensity": dim, "colour": colour(dmx, fx, ch) or (1.0, 1.0, 1.0), "pan": 0.0, "tilt": 0.0,
           "pixels": []}
    k = fx["kind"]
    if k == "head":
        out["pan"] = _wide(dmx, fx, ch, "pan") * 540.0 - 270.0
        out["tilt"] = _wide(dmx, fx, ch, "tilt") * 270.0 - 135.0
    elif k == "spot" and "ctc" in ch:
        t = _level(dmx, fx, ch, "ctc", 0)
        out["colour"] = (1.0 - 0.2 * t, 0.7 + 0.2 * t, 0.4 + 0.6 * t)
    elif k == "hazer":
        out["intensity"] = _level(dmx, fx, ch, "haze", 0)
    if fx["pixels"]:
        total = colour(dmx, fx, ch) or (0.0, 0.0, 0.0)
        for p in fx["pixels"]:
            c = colour(dmx, fx, p) or (0.0, 0.0, 0.0)
            out["pixels"].append(tuple(dim * max(a, b) for a, b in zip(c, total)))
    return out
