"""Make defaults.json, the values the converter gives fields that 5.3 doesn't have, from U0's player.

    python -I tools/upgrade/convert/learn_defaults.py <U0 player>_Data [--out tools/upgrade/convert/defaults.json]

For every class in the player, every field path of the 6000.3.23f1 layout that the 5.3.6p5 layout lacks gets its
values counted over all of the player's objects of that class. A path with one value everywhere is a default the
editor wrote: it goes into the table. A path whose value varies is reported and left out; it needs a rule
(docs/converter.md, "Defaults for the new fields"). A PPtr to an object is never a default.

The table is committed; the conversion itself never reads U0's player.
"""

import argparse
import collections
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import layouts  # noqa: E402
import sfile  # noqa: E402
import values  # noqa: E402
from inventory import SOURCE, TARGET, data_files, scripts_of  # noqa: E402
import scripts  # noqa: E402

LEAF = ('pair', 'string', 'TypelessData')
# Values that describe U0's build, not a default: the script and class hashes of its assemblies.
NOT_DEFAULTS = {'MonoManager.m_ScriptHashes', 'MonoManager.m_RuntimeClassHashes', 'BuildSettings.m_GraphicsAPIs'}


def paths(n, p=''):
    out = {}
    if p:
        out[p] = n
    if n.m_Type in LEAF or not n.m_Children:
        return out
    if values.is_vector(n):
        out.update(paths(n.m_Children[0].m_Children[1], p + '[]'))
        return out
    for c in n.m_Children:
        out.update(paths(c, f'{p}.{c.m_Name}' if p else c.m_Name))
    return out


def _key(v):
    return json.dumps(v, sort_keys=True, default=lambda o: {'bytes': bytes(o).hex()})


def walk(v, n, p, acc, want):
    if p in want:
        acc[p][_key(v)] += 1
    if n.m_Type in LEAF or not n.m_Children:
        return
    if values.is_vector(n):
        if isinstance(v, list):
            for e in v:
                walk(e, n.m_Children[0].m_Children[1], p + '[]', acc, want)
        return
    for c in n.m_Children:
        walk(v[c.m_Name], c, f'{p}.{c.m_Name}' if p else c.m_Name, acc, want)


def learn_script(o, sl, script_names, per, new_paths):
    """The same for a MonoBehaviour whose script's layout changed, keyed by its 5.3 class key."""
    raw = o.get_raw_data()
    new_key = script_names.get(struct.unpack_from('<q', raw, 20)[0])
    old_key = sl.old_key(new_key) if new_key else None
    if not old_key or sl.same(old_key):
        return
    n6 = sl.new(old_key)
    if old_key not in new_paths:
        new_paths[old_key] = {q for q in paths(n6) if q not in set(paths(sl.old(old_key)))}
    walk(values.read(n6, raw), n6, '', per[old_key], new_paths[old_key])


def has_object_ref(v):
    if isinstance(v, dict):
        if 'm_PathID' in v and v.get('m_PathID'):
            return True
        return any(has_object_ref(x) for x in v.values())
    if isinstance(v, list):
        return any(has_object_ref(x) for x in v)
    return False


def learn(root: Path, script_layouts=None):
    per = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    new_paths = {}
    script_names = scripts_of(root) if script_layouts else {}
    for f in data_files(root):
        sf = sfile.load(f)
        for o in sf.objects.values():
            cid = o.class_id
            if cid == sfile.MONOBEHAVIOUR:
                if script_layouts:
                    learn_script(o, script_layouts, script_names, per, new_paths)
                continue
            n6 = layouts.node(cid, TARGET)
            if n6 is None:
                continue
            if cid not in new_paths:
                n5 = layouts.node(cid, SOURCE)
                old = set(paths(n5)) if n5 else set()
                new_paths[cid] = {q for q in paths(n6) if q not in old}
            if not new_paths[cid]:
                continue
            try:
                v = values.read(n6, o.get_raw_data())
            except Exception:  # noqa: BLE001 - a class whose TPK layout doesn't fit this player (PlayerSettings)
                continue
            walk(v, n6, '', per[n6.m_Type], new_paths[cid])
    table, varying = {}, {}
    for cls, d in sorted(per.items()):
        for p, counts in sorted(d.items()):
            key = f'{cls}.{p}'
            if key in NOT_DEFAULTS:
                continue
            if len(counts) == 1:
                v = json.loads(next(iter(counts)))
                if not has_object_ref(v):
                    table[key] = v
            else:
                varying[key] = len(counts)
    return table, varying


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('player_data', type=Path)
    ap.add_argument('--out', type=Path, default=Path(__file__).resolve().parent / 'defaults.json')
    ap.add_argument('--layouts', nargs=2, type=Path, metavar=('OLD', 'NEW'),
                    help="`MrbUpgrade layouts` of the 5.3 and the 6000.3 assemblies: also learn script fields")
    args = ap.parse_args()
    sl = scripts.Layouts(args.layouts[0].read_text(), args.layouts[1].read_text(), scripts.ASSEMBLY_RENAMES) \
        if args.layouts else None
    table, varying = learn(args.player_data, sl)
    args.out.write_text(json.dumps(table, indent=0, sort_keys=True) + '\n')
    print(f'{len(table)} defaults -> {args.out}; {len(varying)} varying paths (need rules):')
    for k, n in varying.items():
        print(f'  {k} ({n} values)')


if __name__ == '__main__':
    main()
