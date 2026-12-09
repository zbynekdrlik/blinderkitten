"""Set the startup cuelist of a showfile (patched BK, bk-patch/0001-startup-cuelist.patch, #19).

The patched BlinderKitten starts this cuelist without fade as soon as the show is loaded and
holds DMX output until it runs, so the lights do not blink to black when BK starts.

usage: bk_startup.py in.olga out.olga <cuelist id>   (0 = none)
"""
import json
import sys

ADDRESS = "/startupCuelistID"  # OrganicUI short name of "Startup cuelist ID"


def set_startup(d, cuelist_id):
    ids = {p.get("value") for it in d["cuelist"].get("items", []) for p in it.get("parameters", [])
           if p.get("controlAddress") == "/id"}
    names = {it.get("niceName", "").split(" - ")[0] for it in d["cuelist"].get("items", [])}
    if cuelist_id and cuelist_id not in ids and str(cuelist_id) not in names:
        raise SystemExit(f"cuelist {cuelist_id} is not in the show")
    gen = (d.setdefault("projectSettings", {}).setdefault("containers", {})
           .setdefault("genericProjectSettings", {}))
    params = [p for p in gen.get("parameters", []) if p.get("controlAddress") != ADDRESS]
    if cuelist_id:
        params.append({"value": cuelist_id, "hexMode": False, "controlAddress": ADDRESS})
    gen["parameters"] = params
    return d


def main():
    src, dst, cid = sys.argv[1], sys.argv[2], int(sys.argv[3])
    with open(src, encoding="utf-8") as fh:
        d = json.load(fh)
    set_startup(d, cid)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)
    print(f"{dst}: startup cuelist {cid or 'none'}")


if __name__ == "__main__":
    main()
