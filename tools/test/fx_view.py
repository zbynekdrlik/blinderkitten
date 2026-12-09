"""Render fxtest.jsonl as text: the 5 LED bars as 90 pixels, plus PARs and beams.

Pixel char = brightness (max of R,G,B,W) ' .:-=+*#%@'; colour letter =
dominant colour (R G B W, M magenta, Y yellow, C cyan).

usage: fx_view.py fxid [every_n_samples] [x = also PARs and beams]
"""
import json
import sys

fx = int(sys.argv[1])
every = int(sys.argv[2]) if len(sys.argv) > 2 else 5
RAMP = ' .:-=+*#%@'
BARS = [(2, 1), (2, 121), (2, 241), (2, 361), (3, 361)]  # LED BAR 1..5 (universe, address)
PARS = [(0, a) for a in range(440, 497, 8)]               # fixtures 64..71
BEAMS = [(0, a) for a in (344, 360, 376, 392)]           # Beam SNV 21..24


def ch(fr, u, a):
    h = fr.get(f'u{u}', '')
    i = (a - 1) * 2
    return int(h[i:i + 2], 16) if len(h) >= i + 2 else -1


def px(fr, u, base):
    r, g, b, w = (ch(fr, u, base + k) for k in range(4))
    m = max(r, g, b, w)
    c = 'RGBW'[[r, g, b, w].index(m)] if m > 20 else ' '
    if m > 20 and min(r, g, b) > 0.6 * m:
        c = 'W'
    elif m > 20 and r > 0.5 * m and b > 0.5 * m and g < 0.4 * m:
        c = 'M'
    elif m > 20 and r > 0.5 * m and g > 0.4 * m and b < 0.3 * m:
        c = 'Y'
    elif m > 20 and g > 0.5 * m and b > 0.5 * m and r < 0.4 * m:
        c = 'C'
    return RAMP[min(9, m * 10 // 256)], c


with open('fxtest.jsonl') as fh:
    rows = [r for r in map(json.loads, fh) if r['fx'] == fx]
for k, fr in enumerate(rows):
    if k % every:
        continue
    bright, col = '', ''
    for u, a in BARS:
        for p in range(18):  # pixel p: fixture base + 12 + p*6 = R,G,B,W,A,UV
            b, c = px(fr, u, a + 12 + p * 6)
            bright += b
            col += c
        bright += '|'
        col += '|'
    print(f"t={fr['t']:4.1f} LED [{bright}]")
    print(f"         col [{col}]")
    if len(sys.argv) > 3:
        pars = ' '.join(f"{ch(fr, 0, a):3d}:{ch(fr, 0, a + 1):3d},{ch(fr, 0, a + 2):3d},"
                        f"{ch(fr, 0, a + 3):3d}" for _, a in PARS)
        beams = ' '.join(f"p{ch(fr, 0, a):3d} t{ch(fr, 0, a + 1):3d}" for _, a in BEAMS)
        print(f"         PAR {pars}\n         BEAM {beams}")
