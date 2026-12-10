"""Asset names as the game has them.

Unity names an imported texture or audio clip after its file, and one folder can't hold two files of the same name.
AssetRipper exports same-named assets of a type into one folder and tells them apart with a suffix: the game's two
Trophy_TheClaw textures (the achievement icon at 180 and 240 pixels) become Trophy_TheClaw_0.png and
Trophy_TheClaw_1.png, so the built game's objects are named Trophy_TheClaw_0 and so on (452 names differed in the first
Unity 6 build). Code that goes by name (Sprite.name, Texture.name) then sees other names than the game's.

The rule moves each such file, with its .meta (so its GUID and every reference stay), into a subfolder
<folder>/MrbSameName<n>/ under its original name. Only names the game doesn't have are restored: an export named X_1
stays X_1 when the game has an asset named X_1. Files under a Resources folder are left where they are, since their
path is how the game loads them.
"""

import re

import paths
from common import log
from rules.unityyaml import stable_guid

# Imported files (their object takes the file's name). Native YAML assets (.anim, .mat) keep the m_Name inside them.
TYPES = {'.png': 'Texture2D', '.ogg': 'AudioClip', '.wav': 'AudioClip'}
SUFFIX = re.compile(r'^(.*)_(\d+)$')


def game_names():
    import UnityPy

    data = paths.game_data()
    names = {t: set() for t in set(TYPES.values())}
    for f in [data / 'resources.assets', *sorted(data.glob('sharedassets*.assets'))]:
        for obj in UnityPy.load(str(f)).objects:
            if obj.type.name in names:
                try:
                    names[obj.type.name].add(obj.peek_name())
                except Exception:
                    pass
    return names


def _legal(name):
    return not re.search(r'[:;?*<>|"/\\]', name)


def folder_meta(rel):
    return (f'fileFormatVersion: 2\nguid: {stable_guid("folder", rel)}\nfolderAsset: yes\nDefaultImporter:\n'
            '  externalObjects: {}\n  userData: \n  assetBundleName: \n  assetBundleVariant: \n')


def apply(ctx):
    names = game_names()
    unsanitized = {k: {}for k in names}
    for k, ns in names.items():
        for n in ns:
            clean = re.sub(r'[,:;?*<>|"/\\]', '_', n)
            if clean != n:
                unsanitized[k][clean] = n
    moved = skipped = sanitized = 0
    folders = set()
    for p in sorted(ctx.exported.joinpath('Assets').rglob('*')):
        kind = TYPES.get(p.suffix.lower())
        if not kind or not p.is_file():
            continue
        rel = p.relative_to(ctx.exported).as_posix()
        if p.stem not in names[kind]:
            # AssetRipper writes characters it doesn't allow in file names as '_' (a comma in one clip's name);
            # Windows allows them, so the file gets the game's name back in place.
            restored = unsanitized[kind].get(p.stem)
            if restored and _legal(restored):
                new = f'{p.parent.relative_to(ctx.exported).as_posix()}/{restored}{p.suffix}'
                for old_rel, new_rel in ((rel, new), (rel + '.meta', new + '.meta')):
                    data = ctx.overlay.get(old_rel)
                    ctx.overlay[new_rel] = data if data is not None else (ctx.exported / old_rel).read_bytes()
                    ctx.overlay[old_rel] = None
                sanitized += 1
                continue
        m = SUFFIX.match(p.stem)
        if not m or p.stem in names[kind] or m.group(1) not in names[kind]:
            continue
        if '/Resources/' in f'/{rel}':
            skipped += 1
            continue
        if rel in ctx.overlay and ctx.overlay[rel] is None:
            continue
        folder = f'{p.parent.relative_to(ctx.exported).as_posix()}/MrbSameName{int(m.group(2)) + 1}'
        new = f'{folder}/{m.group(1)}{p.suffix}'
        for old_rel, new_rel in ((rel, new), (rel + '.meta', new + '.meta')):
            data = ctx.overlay.get(old_rel)
            if data is None:
                data = (ctx.exported / old_rel).read_bytes()
            ctx.overlay[new_rel] = data
            ctx.overlay[old_rel] = None
        folders.add(folder)
        moved += 1
    for folder in folders:
        ctx.overlay[folder + '.meta'] = folder_meta(folder)
    log(f'  names: {moved} assets back under their game names (in {len(folders)} MrbSameName folders), {sanitized} '
        f'with characters AssetRipper replaced; {skipped} under Resources left as exported')
