"""Compare the CLAUDE pack in the file we wrote with the file BlinderKitten
saved (File > Save after loading it). Reports every parameter we wrote that
BlinderKitten dropped or changed, i.e. a controlAddress it did not recognise.

usage: roundtrip.py written.olga saved.olga
"""
import json
import sys

with open(sys.argv[1], encoding='utf-8') as fh:
    a = json.load(fh)
with open(sys.argv[2], encoding='utf-8') as fh:
    b = json.load(fh)


def v(i, k):
    return next((q.get('value') for q in i.get('parameters', []) if q.get('controlAddress') == k), None)


def flat(node, path, out):
    if isinstance(node, dict):
        for q in node.get('parameters', []):
            if isinstance(q, dict) and 'controlAddress' in q:
                out[path + q['controlAddress']] = q.get('value')
        for k, c in node.get('containers', {}).items():
            flat(c, path + '/' + k, out)
        for i, it in enumerate(node.get('items', [])):
            flat(it, f'{path}/[{i}]', out)
    return out


bad = 0
for sect in ('effect', 'virtualButton'):
    if sect == 'effect':
        def key(e):
            return v(e, '/id') if 201 <= (v(e, '/id') or 0) <= 211 else None
    else:
        def key(e):
            return (v(e, '/rowNumber'), v(e, '/colNumber')) if v(e, '/pageNumber') == 3 else None
    A = {key(e): e for e in a[sect]['items'] if key(e) is not None}
    B = {key(e): e for e in b[sect]['items'] if key(e) is not None}
    print(sect, 'written', len(A), 'saved', len(B))
    for k, e in A.items():
        fa, fb = flat(e, '', {}), flat(B.get(k, {}), '', {})
        for p, val in fa.items():
            got = fb.get(p, '<dropped>')
            same = got == val or (isinstance(val, float) and isinstance(got, (int, float))
                                  and abs(got - val) < 1e-4)
            if not same:
                bad += 1
                print(' ', sect, k, p, 'wrote', val, 'saved', got)
print('differences', bad)
sys.exit(1 if bad else 0)
