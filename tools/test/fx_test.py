"""Drive BlinderKitten effects over OSC and record the Art-Net they produce.

Needs: the TEST showfile from mk_loopback.py loaded in BlinderKitten, and
OSC Remote Control enabled in BlinderKitten preferences (it listens on
UDP 42000). Interface order in NewLevelChurch: HLAVNE SVETLA (index 0),
LED BAR 1-4 (1), LED BAR 5-8 (2).

For each group of ids: start them, record REC s, stop, settle.
"201+211" starts both and records under the last id.
Writes fxtest.jsonl lines {fx, t, u0, u2, u3} (hex DMX per universe).

usage: fx_test.py id[+id][,id...] [rec_seconds]
"""
import json
import select
import socket
import sys
import time

OSC = ('127.0.0.1', 42000)
PORTS = {16454: 0, 16455: 2, 16456: 3}  # loopback port -> real universe


def osc(addr):
    def pad(b):
        return b + b'\x00' * (4 - len(b) % 4)
    return pad(addr.encode()) + pad(b',')


ids = [[int(y) for y in x.split('+')] for x in sys.argv[1].split(',')]
REC = float(sys.argv[2]) if len(sys.argv) > 2 else 4.0
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
rxs = []
for port in PORTS:
    r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    r.bind(('127.0.0.1', port))
    rxs.append(r)
last = {}
count = {}


def pump(sec, fx, f, sample):
    t0 = time.time()
    nxt = 0.0
    while time.time() - t0 < sec:
        ready, _, _ = select.select(rxs, [], [], 0.02)
        for r in ready:
            d, _ = r.recvfrom(1024)
            if d[:8] == b'Art-Net\x00':
                u = PORTS[r.getsockname()[1]]
                last[u] = d[18:18 + int.from_bytes(d[16:18], 'big')].hex()
                count[u] = count.get(u, 0) + 1
        t = time.time() - t0
        if sample and t >= nxt:
            f.write(json.dumps({'fx': fx, 't': round(t, 2), 'u0': last.get(0, ''),
                                'u2': last.get(2, ''), 'u3': last.get(3, '')}) + '\n')
            nxt += 0.1


with open('fxtest.jsonl', 'w') as f:
    pump(1.0, 0, f, True)  # baseline
    for group in ids:
        key = group[-1]
        for j in group:
            tx.sendto(osc(f'/effect/{j}/start'), OSC)
        pump(1.2, key, f, False)  # let the 1 s fade-in finish
        pump(REC, key, f, True)
        for j in group:
            tx.sendto(osc(f'/effect/{j}/stop'), OSC)
        pump(1.5, key, f, False)
    pump(1.0, -1, f, True)  # after all stopped
if not count:
    sys.exit('no Art-Net received: is the TEST showfile loaded?')
print('done', ids, 'packets per universe', count)
