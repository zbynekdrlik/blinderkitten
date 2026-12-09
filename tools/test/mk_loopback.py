"""Make a TEST copy of a showfile that cannot touch anything real.

- every Art-Net interface sends to 127.0.0.1, port 16454 + its index
  (never 6454: Resolume Arena listens there on the show PCs)
- MIDI interfaces (APC mini / APC40) are disabled, so the test never grabs
  the controllers

usage: mk_loopback.py in.olga out.olga
"""
import json
import sys

PORT = 16454
with open(sys.argv[1], encoding='utf-8') as fh:
    d = json.load(fh)


def walk(o, fn):
    if isinstance(o, dict):
        fn(o)
        for v in o.values():
            walk(v, fn)
    elif isinstance(o, list):
        for v in o:
            walk(v, fn)


for idx, it in enumerate(d['interfaces']['items']):
    s = json.dumps(it)
    if '"/dmxType"' in s:
        hosts, ports = [], []

        def fix(o, hosts=hosts, ports=ports, idx=idx):
            if o.get('controlAddress') == '/remoteHost':
                hosts.append(o['value'])
                o['value'] = '127.0.0.1'
            if o.get('controlAddress') == '/remotePort':
                ports.append(o['value'])
                o['value'] = PORT + idx
        walk(it, fix)
        if not ports:
            # the default port is not saved: add it next to every remoteHost
            def add(o, ports=ports, idx=idx):
                ps = o.get('parameters')
                if isinstance(ps, list) and any(p.get('controlAddress') == '/remoteHost' for p in ps):
                    ps.append({'value': PORT + idx, 'hexMode': False, 'controlAddress': '/remotePort'})
                    ports.append('added')
            walk(it, add)
        print('artnet', it['niceName'], hosts, '->127.0.0.1', ports, '->', PORT + idx)
    else:
        ps = it.setdefault('parameters', [])
        en = [p for p in ps if p.get('controlAddress') == '/enabled']
        if en:
            en[0]['value'] = False
        else:
            ps.insert(0, {'value': False, 'controlAddress': '/enabled'})
        print('midi disabled', it['niceName'])
with open(sys.argv[2], 'w', encoding='utf-8') as fh:
    json.dump(d, fh, ensure_ascii=False)
