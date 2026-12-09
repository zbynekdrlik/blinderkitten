"""Track the brightest LED pixel of the left half (pixels 0..44, the middle is
45) per 0.1 s sample, to tell the travel direction of a moving effect; and list
which PAR addresses (408..496 step 8) ever had intensity > 0.

usage: fx_head.py fxid
"""
import json
import sys

fx = int(sys.argv[1])
BARS = [(2, 1), (2, 121), (2, 241), (2, 361), (3, 361)]


def ch(fr, u, a):
    h = fr.get(f'u{u}', '')
    i = (a - 1) * 2
    return int(h[i:i + 2], 16) if len(h) >= i + 2 else 0


with open('fxtest.jsonl') as fh:
    rows = [r for r in map(json.loads, fh) if r['fx'] == fx]
heads = []
for fr in rows:
    pixels = [max(ch(fr, u, a + 12 + p * 6 + k) for k in range(4))
              for u, a in BARS for p in range(18)]
    left = pixels[:45]
    heads.append(left.index(max(left)) if max(left) > 0 else -1)
print('head(left half) per 0.1s:', heads)
lit = sorted({a for fr in rows for a in range(408, 497, 8) if ch(fr, 0, a) > 0})
print('PAR addresses lit:', lit)
