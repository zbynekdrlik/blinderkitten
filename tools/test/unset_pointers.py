"""Find item members that a parameter callback reads before the constructor has set them (#39).

A BlinderKitten item gets its own parameter changes already while its constructor runs. The callback
compares the parameter with members such as `differentChannels`; one that is not set yet holds whatever the
memory held before, often the pointers of an item of the show just closed. When they match, BK uses freed
objects and crashes (run 51163905613). A member that starts as nullptr never matches.

usage: unset_pointers.py <Source folder> [--fix]     exit 1 when it finds any; --fix sets them to nullptr
"""
import pathlib
import re
import sys

NAME = r"\*\s*\w+(?:\s*=(?:\([^()]*\)|[^,;()])+)?"
COMMA = r"\s*,(?:[ \t]*//[^\n]*)?\s*"
MEMBER = re.compile(rf"^([ \t]*(?:const\s+)?[\w:<>,]+\s*)({NAME}(?:{COMMA}{NAME})*)(?=\s*;)", re.MULTILINE)
UNSET = re.compile(r"(\*\s*(\w+))(?=\s*(?:,|$))")
CALLBACK = re.compile(r"\bvoid\s+(?:\w+::)*(?:on[A-Z]|parameterValueChanged)\w*\([^)]*\)[^{;]*\{")


def bodies(source):
    """The text of every parameter callback."""
    for m in CALLBACK.finditer(source):
        depth, end = 1, m.end()
        while depth and end < len(source):
            depth += {"{": 1, "}": -1}.get(source[end], 0)
            end += 1
        yield source[m.end():end]


def unset(header, source):
    """Pointer members of the header without a start value that a callback in the header or the source reads."""
    words = set(re.findall(r"\w+", " ".join([*bodies(header), *bodies(source)])))
    return [n[2] for m in MEMBER.finditer(header) for n in UNSET.finditer(m[2]) if n[2] in words]


def fixed(header, names):
    def start(n):
        return f"{n[1]} = nullptr" if n[2] in names else n[1]
    return MEMBER.sub(lambda m: m[1] + UNSET.sub(start, m[2]), header)


def main(argv):
    fix, found = "--fix" in argv, 0
    heads = sorted(pathlib.Path(argv[0]).rglob("*.h"))
    if not heads:
        raise SystemExit(f"no headers in {argv[0]}")
    for head in heads:
        cpp = head.with_suffix(".cpp")
        header = head.read_bytes().decode("utf-8", "surrogateescape")
        names = unset(header, cpp.read_bytes().decode("utf-8", "surrogateescape") if cpp.exists() else "")
        if names:
            found += len(names)
            print(f"{head}: {' '.join(names)}")
            if fix:
                head.write_bytes(fixed(header, names).encode("utf-8", "surrogateescape"))
    print(f"{found} members a callback can read before they are set{', now nullptr' if fix else ''}")
    return 1 if found and not fix else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
