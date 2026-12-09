#!/usr/bin/env python3
"""Send a test frame as sACN unicast to QLC+ on 127.0.0.1:5568 for a few seconds.

usage: sacn_send.py universe addr=value[,lo-hi=value...] [seconds] [priority]

Priority defaults to 100 (as BlinderKitten). Use 200 to win over BK in a
receiver that takes the highest priority source (Unreal: PriorityStrategy=Highest).

The universe is the sACN universe (QLC+ universe + 1). Never send to port 6454:
Resolume Arena owns Art-Net on songs-snv.
"""
import socket
import struct
import sys
import time
import uuid


def parse(spec):
    dmx = bytearray(512)
    for kv in spec.split(','):
        a, v = kv.split('=')
        if '-' in a:
            lo, hi = map(int, a.split('-'))
            for i in range(lo, hi + 1):
                dmx[i - 1] = int(v)
        else:
            dmx[int(a) - 1] = int(v)
    return dmx


def packet(cid, uni, dmx, seq, priority=100):
    """One E1.31 data packet. The framing vector is 2 (data); QLC+ drops anything else."""
    data = b'\x00' + bytes(dmx)
    dmp = struct.pack('>HBBHHH', 0x7000 | (10 + len(data)), 0x02, 0xa1, 0, 1, len(data)) + data
    frame = struct.pack('>HI', 0x7000 | (77 + len(dmp)), 2) + b'claude test'.ljust(64, b'\x00') \
        + struct.pack('>BHBBH', priority, 0, seq & 255, 0, uni) + dmp
    return struct.pack('>HH', 0x0010, 0) + b'ASC-E1.17\x00\x00\x00' \
        + struct.pack('>HI', 0x7000 | (22 + len(frame)), 4) + cid + frame


def main():
    uni, dmx = int(sys.argv[1]), parse(sys.argv[2])
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 3
    prio = int(sys.argv[4]) if len(sys.argv) > 4 else 100
    cid = uuid.uuid4().bytes
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t0, seq = time.time(), 0
    while time.time() - t0 < secs:
        s.sendto(packet(cid, uni, dmx, seq, prio), ('127.0.0.1', 5568))
        seq += 1
        time.sleep(0.04)
    print('sent', seq, 'frames to universe', uni)


if __name__ == '__main__':
    main()
