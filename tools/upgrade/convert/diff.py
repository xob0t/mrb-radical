"""Field-level comparison of U2's converted data with U0's editor-built player (docs/converter.md, "How U2 is
checked against U0").

    python -I tools/upgrade/convert/diff.py <U2 player>_Data <U0 player>_Data [--files level0,...] [--class 74]

Objects are paired per data file by class and name (assets with a name unique in the file on both sides). Each pair
is compared field by field with the 6000.3.23f1 layout; PPtrs are compared by whether they are set, since path IDs
differ between the two builds. Per class: pairs, pairs that differ, and the fields that differ most, with an example.
"""

import argparse
import collections
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import layouts  # noqa: E402
import sfile  # noqa: E402
import values  # noqa: E402
from inventory import TARGET, data_files  # noqa: E402

SKIP = {114, 115, 129}


def _named(path):
    sf = sfile.load(path)
    out = collections.defaultdict(list)
    for o in sf.objects.values():
        if o.class_id in SKIP:
            continue
        n = layouts.node(o.class_id, TARGET)
        if n is None or not n.m_Children or n.m_Children[0].m_Name != 'm_Name':
            continue
        try:
            v = values.read(n, o.get_raw_data())
        except Exception:  # noqa: BLE001
            continue
        name = v.get('m_Name') or (v.get('m_ParsedForm') or {}).get('m_Name', '')
        out[(o.class_id, name)].append(v)
    return out


def compare(a, b, path, diffs, limit=3):
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) == {'m_FileID', 'm_PathID'}:
            if bool(a['m_PathID']) != bool(b.get('m_PathID')):
                diffs.append((path + ' (set)', a, b))
            return
        for k in a:
            compare(a[k], b.get(k), f'{path}.{k}' if path else k, diffs)
        return
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and not isinstance(a, (bytes, bytearray)):
        if len(a) != len(b):
            diffs.append((path + ' (len)', len(a), len(b)))
            return
        for i, (x, y) in enumerate(zip(a, b)):
            compare(x, y, path + '[]', diffs)
        return
    if isinstance(a, float) and isinstance(b, float):
        if not (a == b or (math.isnan(a) and math.isnan(b)) or abs(a - b) <= 1e-5 * max(1.0, abs(a), abs(b))):
            diffs.append((path, a, b))
        return
    if a != b:
        diffs.append((path, a if not isinstance(a, (bytes, bytearray)) else f'<{len(a)} bytes>',
                      b if not isinstance(b, (bytes, bytearray)) else f'<{len(b)} bytes>'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('u2', type=Path)
    ap.add_argument('u0', type=Path)
    ap.add_argument('--files')
    ap.add_argument('--class', dest='cls', type=int, action='append')
    ap.add_argument('--top', type=int, default=6)
    args = ap.parse_args()
    files = [f.relative_to(args.u2) for f in data_files(args.u2)]
    if args.files:
        files = [f for f in files if f.as_posix() in args.files.split(',')]
    stats = collections.defaultdict(lambda: [0, 0, collections.Counter(), {}])
    for rel in files:
        if not (args.u0 / rel).is_file():
            continue
        a, b = _named(args.u2 / rel), _named(args.u0 / rel)
        for key, va in a.items():
            if args.cls and key[0] not in args.cls:
                continue
            vb = b.get(key)
            if not vb or len(va) != 1 or len(vb) != 1:
                continue
            diffs = []
            compare(va[0], vb[0], '', diffs)
            s = stats[key[0]]
            s[0] += 1
            if diffs:
                s[1] += 1
                for p, x, y in diffs:
                    s[2][p] += 1
                    s[3].setdefault(p, (key[1], x, y))
    for cid, (pairs, differ, fields, ex) in sorted(stats.items(), key=lambda kv: -kv[1][1]):
        name = layouts.node(cid, TARGET).m_Type
        print(f'{name} ({cid}): {pairs} pairs, {differ} differ')
        for p, c in fields.most_common(args.top):
            obj, x, y = ex[p]
            print(f'    {c:6d}  {p}   e.g. {obj}: U2 {str(x)[:70]}  U0 {str(y)[:70]}')


if __name__ == '__main__':
    main()
