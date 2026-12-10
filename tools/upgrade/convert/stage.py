"""U2's convert stage: the shipped 5.3 player data -> 6000.3.23f1 player data, without Unity (docs/converter.md).

    python -I tools/upgrade/convert/stage.py [--out <dir>] [--only level0,sharedassets0.assets,...]

Every serialized file of the game's _Data folder (and Resources/) is read object by object with the 5.3.6p5
layouts, each object goes through its class's rule (migrate.py) and the generic fit to the 6000.3.23f1 layout
(values.fit, with defaults.json), and the file is written in format 22. MonoBehaviours whose script layout didn't
change are copied byte for byte. The texture and audio streams (.resS, .resource) are copied unchanged. The game
folder is only read.
"""

import argparse
import collections
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import layouts  # noqa: E402
import migrate  # noqa: E402
import scripts  # noqa: E402
import sfile  # noqa: E402
import values  # noqa: E402
from inventory import SOURCE, TARGET, data_files  # noqa: E402

STREAM_SUFFIXES = ('.resS', '.resource')
EXTERNAL_PATHS = {
    'library/unity default resources': 'Library/unity default resources',
    'resources/unity_builtin_extra': 'Resources/unity_builtin_extra',
}


class Context:
    """What the rules know about the whole game while converting one file."""

    def __init__(self, data_dir: Path, defaults: values.Defaults, script_layouts):
        self.data_dir = data_dir
        self.script_layouts = script_layouts
        self.defaults = defaults
        self.missing = collections.defaultdict(collections.Counter)  # class -> path -> objects defaulted
        self.notes = collections.Counter()
        self.scripts = migrate.load_scripts(data_dir)  # MonoScript path id -> (assembly, namespace, class)
        tags = next(o for o in sfile.load(data_dir / 'globalgamemanagers').objects.values() if o.class_id == 78)
        layers = values.read(layouts.node(78, SOURCE), tags.get_raw_data())['m_SortingLayers']
        self.sorting_layers = {x['uniqueID']: i for i, x in enumerate(layers)}
        # set per file
        self.file = None
        self.src = None
        self.dropped = set()  # path ids left out of this file
        self._camera_file = None
        self._lowest_depth = None

    def sorting_layer_index(self, layer_id):
        return self.sorting_layers.get(layer_id, 0)

    def lowest_camera_depth(self):
        if self._camera_file is not self.src:
            n = layouts.node(20, SOURCE)
            depths = [values.read(n, o.get_raw_data())['m_Depth'] for o in self.src.objects.values() if o.class_id == 20]
            self._lowest_depth = min(depths) if depths else None
            self._camera_file = self.src
        return self._lowest_depth

    def note(self, what):
        self.notes[what] += 1


def fit(ctx, cid, value):
    n6 = layouts.node(cid, TARGET)
    missing = set()
    out = values.fit(value, n6, ctx.defaults, n6.m_Type, missing=missing)
    for p in missing:
        ctx.missing[n6.m_Type][p] += 1
    return n6, out


def convert_object(ctx, o):
    """(class id, bytes) of the converted object, or None to leave it out."""
    cid = o.class_id
    raw = o.get_raw_data()
    if cid == sfile.MONOBEHAVIOUR:
        return cid, migrate.monobehaviour(ctx, o, raw)
    n5 = layouts.node(cid, SOURCE)
    v = migrate.read_partial(n5, raw) if cid in migrate.PARTIAL else values.read(n5, raw)
    rule = migrate.RULES.get(cid)
    if rule:
        v = rule(ctx, v, o)
        if v is None:
            return None
    cid = v.pop('__class__', cid) if isinstance(v, dict) else cid
    n6, out = fit(ctx, cid, v)
    post = migrate.POST.get(cid)
    if post:
        post(ctx, out, o)
    return cid, values.write(out, n6)


def convert_file(ctx, src: Path, dst: Path):
    sf = sfile.load(src)
    ctx.file, ctx.src = src, sf
    ctx.dropped = {pid for pid, o in sf.objects.items() if o.class_id in migrate.DROP}
    out = sfile.File(TARGET, sf.target_platform, user_information=sf.userInformation or '')
    out.scripts = [(s.local_serialized_file_index, s.local_identifier_in_file) for s in sf.script_types]
    out.externals = [sfile.External(EXTERNAL_PATHS.get(e.path, e.path), e.guid or bytes(16), e.type)
                     for e in sf.externals]
    counts = collections.Counter()
    for pid, o in sf.objects.items():
        if pid in ctx.dropped:
            counts['dropped'] += 1
            continue
        res = convert_object(ctx, o)
        if res is None:
            counts['dropped'] += 1
            continue
        cid, data = res
        t = o.serialized_type
        if cid == sfile.MONOBEHAVIOUR:
            typ = sfile.Type(cid, t.script_type_index, t.script_id or bytes(16), t.old_type_hash or bytes(16))
        else:
            typ = sfile.Type(cid, -1, bytes(16), layouts.type_hash(cid, TARGET))
        out.objects.append(sfile.Object(pid, out.type_index(typ), data))
        counts['objects'] += 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + '.tmp')
    tmp.write_bytes(sfile.write(out))
    tmp.replace(dst)
    return counts


def copy_streams(src_dir: Path, dst_dir: Path):
    n = 0
    for f in sorted(src_dir.iterdir()):
        if f.is_file() and f.suffix in STREAM_SUFFIXES:
            d = dst_dir / f.name
            st = f.stat()
            if d.is_file() and d.stat().st_size == st.st_size and int(d.stat().st_mtime) == int(st.st_mtime):
                continue
            shutil.copy2(f, d)
            n += 1
    return n


def run(data_dir: Path, out_data: Path, layouts_old: Path, layouts_new: Path, only=None, log=print):
    defaults = values.Defaults(json.loads((HERE / 'defaults.json').read_text()))
    sl = scripts.Layouts(layouts_old.read_text(), layouts_new.read_text(), scripts.ASSEMBLY_RENAMES)
    ctx = Context(data_dir, defaults, sl)
    out_data.mkdir(parents=True, exist_ok=True)
    total = collections.Counter()
    t0 = time.monotonic()
    for f in data_files(data_dir):
        rel = f.relative_to(data_dir)
        if only and rel.as_posix() not in only:
            continue
        c = convert_file(ctx, f, out_data / rel)
        total.update(c)
    copied = copy_streams(data_dir, out_data)
    migrate.write_side_files(ctx, out_data)
    log(f'converted {total["objects"]} objects ({total["dropped"]} left out), copied {copied} stream files, '
        f'{time.monotonic() - t0:.0f} s')
    return ctx


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game-data', type=Path)
    ap.add_argument('--out', type=Path, help='the player folder to write (default: work/u2/player)')
    ap.add_argument('--only', help='comma-separated data files to convert (paths relative to _Data)')
    ap.add_argument('--report', action='store_true', help='list the fields that took a zero default, per class')
    ap.add_argument('--layouts', nargs=2, type=Path, metavar=('OLD', 'NEW'), required=True,
                    help='`MrbUpgrade layouts` of the 5.3 and the retargeted assemblies')
    args = ap.parse_args()
    import paths

    data_dir = args.game_data or paths.game_data()
    out = args.out or paths.work() / 'u2' / 'player'
    ctx = run(data_dir, out / paths.DATA_DIR_NAME, args.layouts[0], args.layouts[1],
              set(args.only.split(',')) if args.only else None)
    for k, n in sorted(ctx.notes.items()):
        print(f'  {k}: {n}')
    if args.report:
        for cls, d in sorted(ctx.missing.items()):
            unknown = [p for p in d if f'{cls}.{p}' not in ctx.defaults.table]
            if unknown:
                print(f'{cls}: {len(unknown)} fields defaulted to zero: {", ".join(sorted(unknown)[:40])}')


if __name__ == '__main__':
    main()
