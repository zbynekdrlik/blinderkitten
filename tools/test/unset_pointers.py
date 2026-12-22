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

MEMBER = re.compile(r"^([ \t]*(?:[\w:<>,]+)\s*\*\s*(\w+))(\s*;)", re.MULTILINE)
CALLBACK = re.compile(r"^void \w+::(?:onContainerParameterChanged|onControllableFeedbackUpdate|parameterValueChanged)"
                      r"\w*\([^)]*\)[^{;]*\{", re.MULTILINE)


def bodies(source):
    """The text of every parameter callback."""
    for m in CALLBACK.finditer(source):
        depth, end = 1, m.end()
        while depth and end < len(source):
            depth += {"{": 1, "}": -1}.get(source[end], 0)
            end += 1
        yield source[m.end():end]


def unset(header, source):
    """Pointer members of the header without a start value that a callback in the source reads."""
    words = set(re.findall(r"\w+", " ".join(bodies(source))))
    return [m[2] for m in MEMBER.finditer(header) if m[2] in words]


def fixed(header, names):
    return MEMBER.sub(lambda m: f"{m[1]} = nullptr{m[3]}" if m[2] in names else m[0], header)


def main(argv):
    fix, found = "--fix" in argv, 0
    sources = sorted(pathlib.Path(argv[0]).rglob("*.cpp"))
    if not sources:
        raise SystemExit(f"no sources in {argv[0]}")
    for cpp in sources:
        head = cpp.with_suffix(".h")
        if not head.exists():
            continue
        header = head.read_bytes().decode("utf-8", "surrogateescape")
        names = unset(header, cpp.read_bytes().decode("utf-8", "surrogateescape"))
        if names:
            found += len(names)
            print(f"{head}: {' '.join(names)}")
            if fix:
                head.write_bytes(fixed(header, names).encode("utf-8", "surrogateescape"))
    print(f"{found} members a callback can read before they are set{', now nullptr' if fix else ''}")
    return 1 if found and not fix else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
