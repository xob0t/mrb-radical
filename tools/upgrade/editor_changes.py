"""What the editor changed in work/project on import: the files whose bytes differ from what the project stage wrote
(its manifest), grouped by kind, with the YAML keys that appeared and disappeared. For U2, which has to make these
changes itself (docs/upgrade.md, "What the editor changes on import").

    python -I tools/upgrade/editor_changes.py [--samples N]
    python -I tools/upgrade/editor_changes.py --reserialize [<asset path>...]

--reserialize has the editor write sample assets (a scene, a prefab, an animation, a controller, a material, an audio
clip's settings) in 6000.3's form (unity/MrbReserialize.cs), keeps those files in work/editor-changes and puts the
project's files back, then prints what changed against the export: the editor upgrades these in memory on import and
never writes them, so this is how to see what U2 has to do.
"""

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths  # noqa: E402
import project  # noqa: E402
import rip  # noqa: E402

KEY = re.compile(r'^(\s*)([A-Za-z_][\w]*):', re.M)


def keys(text):
    return {m.group(2) for m in KEY.finditer(text)}


SAMPLES = ['Assets/Scenes/Menu.unity', 'Assets/Scenes/Level 4-4.unity', 'Assets/Resources/GlobalObject.prefab',
           'Assets/AnimationClip/Chapter1.anim', 'Assets/AnimatorController/Avatar.controller',
           'Assets/Material/SpritesDiffuse.mat']


def reserialize(assets):
    import shutil
    import subprocess

    import build

    proj = project.out_dir()
    out = paths.work() / 'editor-changes'
    backup = out / 'backup'
    if out.exists():
        shutil.rmtree(out)
    files = [a for a in assets] + [a + '.meta' for a in assets]
    for rel in files:
        (backup / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(proj / rel, backup / rel)
    try:
        r = subprocess.run([str(paths.unity()), '-batchmode', '-nographics', '-quit', '-projectPath', str(proj),
                            '-buildTarget', 'win64', '-disable-assembly-updater', '-executeMethod', 'MrbReserialize.Assets',
                            '-mrbAssets', ';'.join(assets), '-logFile', str(out / 'editor.log')],
                           creationflags=build.BELOW_NORMAL | build.CREATE_NO_WINDOW)
        for rel in files:
            (out / 'upgraded' / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(proj / rel, out / 'upgraded' / rel)
    finally:
        for rel in files:
            shutil.copy2(backup / rel, proj / rel)
    print(f'editor exit {r.returncode}; upgraded copies in {out / "upgraded"}')
    exported = rip.exported()
    for rel in files:
        before, after = (exported / rel), (out / 'upgraded' / rel)
        if not before.is_file():
            before = backup / rel
        bt, at = before.read_text(encoding='utf-8', errors='replace'), after.read_text(encoding='utf-8', errors='replace')
        heads_b = collections.Counter(re.findall(r'^--- !u!(\d+)', bt, re.M))
        heads_a = collections.Counter(re.findall(r'^--- !u!(\d+)', at, re.M))
        print(f'{rel}: {len(bt)} -> {len(at)} bytes')
        if heads_b != heads_a:
            print(f'    classes before {dict(heads_b)}')
            print(f'    classes after  {dict(heads_a)}')
        kb, ka = keys(bt), keys(at)
        print(f'    keys added: {sorted(ka - kb)[:40]}')
        print(f'    keys removed: {sorted(kb - ka)[:40]}')
        guids_b = set(re.findall(r'guid: (\w{32})', bt))
        guids_a = set(re.findall(r'guid: (\w{32})', at))
        if guids_b != guids_a:
            print(f'    GUIDs referenced only before: {sorted(guids_b - guids_a)[:6]}; only after: {sorted(guids_a - guids_b)[:6]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--samples', type=int, default=3)
    ap.add_argument('--reserialize', nargs='*')
    a = ap.parse_args()
    if a.reserialize is not None:
        reserialize(a.reserialize or SAMPLES)
        return
    proj = project.out_dir()
    manifest = json.loads((proj / 'mrb-sync.json').read_text())
    exported = rip.exported()
    groups = collections.defaultdict(list)
    added = collections.defaultdict(collections.Counter)
    removed = collections.defaultdict(collections.Counter)
    for rel, sig in manifest.items():
        f = proj / rel
        if not f.is_file():
            groups['deleted'].append(rel)
            continue
        if sig.startswith('src:'):
            size, mtime = sig.split(':')[1:]
            st = f.stat()
            if st.st_size == int(size) and int(st.st_mtime) == int(mtime):
                continue
            original = (exported / rel).read_bytes()
        else:
            raw = f.read_bytes()
            if 'sha:' + hashlib.sha256(raw).hexdigest() == sig:
                continue
            original = None
        now = f.read_bytes()
        if original is not None and original == now:
            continue
        kind = rel.rsplit('.', 2)[-2] + '.meta' if rel.endswith('.meta') else rel.rsplit('.', 1)[-1]
        if rel.startswith('ProjectSettings/'):
            kind = rel
        groups[kind].append(rel)
        if original is not None and len(now) < 4_000_000:
            try:
                ko, kn = keys(original.decode('utf-8')), keys(now.decode('utf-8'))
            except UnicodeDecodeError:
                continue
            added[kind].update(kn - ko)
            removed[kind].update(ko - kn)
    new_files = [p.relative_to(proj).as_posix() for p in (proj / 'Assets').rglob('*')
                 if p.is_file() and p.relative_to(proj).as_posix() not in manifest]
    for kind, files in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f'{kind}: {len(files)} changed, e.g. {files[:a.samples]}')
        if added[kind]:
            print(f'    keys added: {[k for k, _ in added[kind].most_common(25)]}')
        if removed[kind]:
            print(f'    keys removed: {[k for k, _ in removed[kind].most_common(25)]}')
    print(f'new files in Assets: {len(new_files)}, e.g. {new_files[:a.samples]}')


if __name__ == '__main__':
    main()
