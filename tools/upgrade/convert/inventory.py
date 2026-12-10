"""What the converter has to convert: every class in the game's 5.3 data, how its layout changes in 6000.3, and (with
--reference) how the U0 player's data compares.

    python -I tools/upgrade/convert/inventory.py [--reference <player>_Data] [--json <file>]

Per class: objects and bytes in the 5.3 data, the files they are in, and the layout change from 5.3.6p5 to 6000.3.23f1
(same; additive: only new fields; changed: fields removed or retyped), with counts of added (+), removed (-) and
changed (~) field paths. Every object is read with the 5.3 layout, so a class the TPK can't read shows up as
unreadable. With --reference, the U0 player's object count per class, and per script class whether the
MonoBehaviours' bytes match (same total size: the layout didn't change, so the converter copies them).
"""

import argparse
import collections
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import layouts  # noqa: E402
import sfile  # noqa: E402
import values  # noqa: E402

SOURCE, TARGET = '5.3.6p5', '6000.3.23f1'
SKIP_SUFFIXES = {'.resS', '.resource', '.txt', '.json', '.info', '.config', '.dll'}


def data_files(root: Path):
    files = [f for f in sorted(root.iterdir()) if f.is_file() and f.suffix not in SKIP_SUFFIXES]
    res = root / 'Resources'
    if res.is_dir():
        files += sorted(f for f in res.iterdir() if f.is_file())
    return files


def flat(n, path=''):
    out = {}
    p = f'{path}.{n.m_Name}' if path else n.m_Name
    out[p] = (n.m_Type, n.m_Version, n.m_ByteSize, (n.m_MetaFlag or 0) & layouts.ALIGN)
    for c in n.m_Children:
        out.update(flat(c, p))
    return out


def layout_change(cid):
    a, b = layouts.node(cid, SOURCE), layouts.node(cid, TARGET)
    if a is None:
        return 'no 5.3 layout', 0, 0, 0
    if b is None:
        return 'removed in 6000.3', 0, 0, 0
    fa, fb = flat(a), flat(b)
    added = sum(1 for k in fb if k not in fa)
    removed = sum(1 for k in fa if k not in fb)
    changed = sum(1 for k in fa if k in fb and fa[k] != fb[k] and '.' in k)
    kind = 'same' if not (added or removed or changed) else ('additive' if not (removed or changed) else 'changed')
    return kind, added, removed, changed


def scripts_of(root: Path):
    """{MonoScript path id: 'assembly:namespace.class'} from globalgamemanagers.assets, where the player keeps them."""
    sf = sfile.load(root / 'globalgamemanagers.assets')
    n = None
    out = {}
    for pid, o in sf.objects.items():
        if o.class_id == 115:
            d = o.read_typetree()
            asm = d['m_AssemblyName'].removesuffix('.dll')
            out[pid] = f"{asm}:{d['m_Namespace']}.{d['m_ClassName']}"
    return out


def scan(root: Path, read_with=None):
    """Per class: [objects, bytes, files, unreadable]; per script class: [objects, bytes]."""
    classes = collections.defaultdict(lambda: [0, 0, set(), 0])
    script_names = scripts_of(root)
    by_script = collections.defaultdict(lambda: [0, 0])
    for f in data_files(root):
        sf = sfile.load(f)
        for pid, o in sf.objects.items():
            c = classes[o.class_id]
            c[0] += 1
            c[1] += o.byte_size
            c[2].add(f.name)
            raw = o.get_raw_data()
            if o.class_id == sfile.MONOBEHAVIOUR:
                # m_GameObject PPtr (12), m_Enabled (4 with its align), then m_Script's path id.
                script = script_names.get(struct.unpack_from('<q', raw, 20)[0], '?')
                by_script[script][0] += 1
                by_script[script][1] += len(raw)
            elif read_with:
                n = layouts.node(o.class_id, read_with)
                try:
                    values.read(n, raw)
                except Exception:  # noqa: BLE001 - any failure means the layout doesn't fit
                    c[3] += 1
    return classes, by_script


ASSEMBLY_RENAMES = {'Assembly-CSharp': 'MRB.Game', 'Assembly-CSharp-firstpass': 'MRB.Firstpass'}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game-data', type=Path, help="the game's _Data folder (default: the installed game's)")
    ap.add_argument('--reference', type=Path, help="U0's player _Data folder, to compare with")
    ap.add_argument('--json', type=Path, help='also write the numbers as JSON')
    args = ap.parse_args()
    if args.game_data is None:
        import paths

        args.game_data = paths.game_data()

    classes, scripts = scan(args.game_data, read_with=SOURCE)
    ref_classes, ref_scripts = scan(args.reference) if args.reference else ({}, {})

    from UnityPy.enums import ClassIDType

    rows = []
    for cid, (n, size, files, bad) in sorted(classes.items(), key=lambda kv: -kv[1][0]):
        name = ClassIDType(cid).name if cid in ClassIDType._value2member_map_ else str(cid)
        kind, a, r, c = layout_change(cid)
        rows.append(dict(id=cid, name=name, objects=n, bytes=size, files=len(files), unreadable=bad, layout=kind,
                         added=a, removed=r, changed=c, reference=ref_classes[cid][0] if cid in ref_classes else None))
    print(f"{'id':>5} {'class':30} {'objects':>8} {'bytes':>11} {'files':>5} {'layout':10} {'+':>5} {'-':>4} {'~':>4}"
          + (f" {'U0':>8}" if args.reference else ''))
    for x in rows:
        print(f"{x['id']:5d} {x['name']:30} {x['objects']:8d} {x['bytes']:11d} {x['files']:5d} {x['layout']:10} "
              f"{x['added']:5d} {x['removed']:4d} {x['changed']:4d}"
              + (f" {x['reference'] if x['reference'] is not None else '-':>8}" if args.reference else '')
              + (f"  unreadable: {x['unreadable']}" if x['unreadable'] else ''))
    only_ref = sorted(set(ref_classes) - set(classes))
    if only_ref:
        print('only in U0:', ', '.join(f'{c} ({ref_classes[c][0]})' for c in only_ref))

    script_rows = []
    if args.reference:
        def renamed(k):
            if ':' not in k:
                return k
            asm, rest = k.split(':', 1)
            return f'{ASSEMBLY_RENAMES.get(asm, asm)}:{rest}'

        same = []
        for k, (n, size) in sorted(scripts.items(), key=lambda kv: -kv[1][0]):
            ref = ref_scripts.get(renamed(k))
            status = 'missing' if ref is None else ('same' if ref == [n, size] else 'differs')
            script_rows.append(dict(script=k, objects=n, bytes=size, status=status,
                                    reference_bytes=ref[1] if ref else None))
            if status == 'same':
                same.append(k)
        print(f'\nscript classes: {len(scripts)}; MonoBehaviour bytes the same as U0\'s: {len(same)}')
        for x in script_rows:
            if x['status'] != 'same':
                print(f"  {x['status']:8} {x['script']:60} {x['objects']:5d} objects, {x['bytes']} bytes"
                      + (f" (U0: {x['reference_bytes']})" if x['reference_bytes'] is not None else ''))
    if args.json:
        args.json.write_text(json.dumps(dict(classes=rows, scripts=script_rows), indent=1))


if __name__ == '__main__':
    main()
