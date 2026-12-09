"""Record the Art-Net frames a BK loopback copy sends while it starts (#19).

Listens on 127.0.0.1:<port> (a mk_loopback.py interface), prints one line per frame change and a
summary: frames, all-zero frames, and whether any all-zero frame came before the first lit one.
Exit 1 when the lights would blink to black (a zero frame before the first lit frame) or nothing lit.

usage: startup_frames.py <port> <seconds>
"""
import socket
import sys
import time


def summary(frames):
    """frames: list of 512-byte DMX payloads in arrival order."""
    lit = next((i for i, f in enumerate(frames) if any(f)), None)
    zeros_before = sum(1 for f in frames[:lit if lit is not None else len(frames)] if not any(f))
    return {"frames": len(frames), "first_lit": lit, "zero_before_lit": zeros_before,
            "blink": lit is None or zeros_before > 0}


def main():
    port, secs = int(sys.argv[1]), float(sys.argv[2])
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    s.settimeout(0.5)
    frames, last, t0 = [], None, None
    end = time.time() + secs
    while time.time() < end:
        try:
            pkt = s.recv(1024)
        except TimeoutError:
            continue
        if not pkt.startswith(b"Art-Net\0") or pkt[8:10] != b"\x00\x50":
            continue
        dmx = pkt[18:18 + 512]
        t0 = t0 or time.time()
        frames.append(dmx)
        if dmx != last:
            nz = [i + 1 for i, v in enumerate(dmx) if v]
            print(f"{time.time() - t0:7.3f}s frame {len(frames)}: {len(nz)} channels on {nz[:12]}")
            last = dmx
    r = summary(frames)
    print(r)
    sys.exit(1 if r["blink"] else 0)


if __name__ == "__main__":
    main()
