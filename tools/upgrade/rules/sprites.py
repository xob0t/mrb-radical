"""Sprite geometry: every sprite gets the rect, pivot and pixels-per-unit the game's own Sprite has.

AssetRipper 2.0.0 loses two things for single sprites (spriteMode 1):
- the pivot: a 5.3 Sprite has no m_Pivot (it came in 5.4.2); the pivot is in m_Offset, as
  pivot = 0.5 + m_Offset / rect size. AssetRipper writes the centre (0.5, 0.5) for every single sprite. Held weapons
  (pivot at the handle), doors and props pivoted at their feet, thrown heads... are drawn off their place.
- the rect: the game's import scaled textures larger than their max size down to it, which left the sprite's rect a
  fraction of a texel short of the texture (Paralax: 2041.69 of 2048). A single sprite always covers the whole
  texture, so those become a sheet (spriteMode 2) with one sprite at the game's rect, under file ID 21300000, the ID
  of a single sprite, so every reference still finds it.
Sheet sprites (spriteMode 2) are checked against the game the same way and fixed where they differ.

AssetRipper also writes each sprite's mesh outline, re-derived from the game's mesh, into the importer settings
(`outline`, a custom outline since 2017.1). For trimmed sprites that outline is misplaced: Level 4-4's Rails1 has
opaque rows at +30..+86 and -58..-2 pixels from its centre and an outline at +14..+74 and -74..-14, so 6000.3 drew
the rails with their bright edges cut off. 5.3 had no custom outlines; its editor made each tight mesh from the
texture's alpha. The rule removes the outlines (3915 textures), so 6000.3 does the same.

The game's Sprites are read with UnityPy from its data files (read only) and matched to the exported textures by
the texture's name and size; same-named textures of the same size are told apart by their pixels.
"""

import io
import re
import struct

import paths
from common import log

EPS = 1e-3


def _png_size(path):
    with open(path, 'rb') as f:
        head = f.read(24)
    return struct.unpack('>II', head[16:24])


def game_sprites():
    """[{sprite, texture, tex_size, rect, pivot, ppu, file, tex_path_id}] for every Sprite in the game."""
    import UnityPy

    data = paths.game_data()
    out = []
    for f in [data / 'resources.assets', *sorted(data.glob('sharedassets*.assets'))]:
        env = UnityPy.load(str(f))
        textures = {}
        for obj in env.objects:
            if obj.type.name == 'Texture2D':
                textures[obj.path_id] = obj
        for obj in env.objects:
            if obj.type.name != 'Sprite':
                continue
            s = obj.read_typetree()
            ptr = s['m_RD']['texture']
            if ptr['m_FileID'] != 0 or ptr['m_PathID'] not in textures:
                continue  # a texture in another file: none in this game, checked by the count below
            tex = textures[ptr['m_PathID']]
            tt = tex.read_typetree()
            r, o = s['m_Rect'], s['m_Offset']
            pivot = (0.5 + o['x'] / r['width'] if r['width'] else 0.5, 0.5 + o['y'] / r['height'] if r['height'] else 0.5)
            out.append({'sprite': s['m_Name'], 'texture': tt['m_Name'], 'tex_size': (tt['m_Width'], tt['m_Height']),
                        'rect': (r['x'], r['y'], r['width'], r['height']), 'pivot': pivot, 'ppu': s['m_PixelsToUnits'],
                        'file': f.name, 'tex_path_id': ptr['m_PathID'], 'tex_obj': tex})
    return out


def _floats(meta, key):
    m = re.search(rf'^  {key}: \{{x: ([-\d.e]+), y: ([-\d.e]+)', meta, re.M)
    return (float(m.group(1)), float(m.group(2))) if m else None


def _scalar(meta, key):
    m = re.search(rf'^  {key}: ([-\d.e]+)', meta, re.M)
    return float(m.group(1)) if m else None


def apply(ctx):
    sprites = game_sprites()
    # Exported textures by (name, size).
    exported = {}
    for meta in ctx.exported.joinpath('Assets').rglob('*.png.meta'):
        png = meta.with_suffix('')
        text = meta.read_text(encoding='utf-8')
        mode = re.search(r'^  spriteMode: (\d)', text, re.M)
        if not mode or mode.group(1) == '0':
            continue
        stem = png.stem
        base = re.sub(r'_\d+$', '', stem)
        size = _png_size(png)
        for name in {stem, base}:
            exported.setdefault((name, size), []).append(png)
    by_texture = {}
    for s in sprites:
        by_texture.setdefault((s['file'], s['tex_path_id']), []).append(s)
    pivots = rects = sheet_fixes = unmatched = 0
    ambiguous_resolved = 0
    claimed = set()
    outlines = 0
    for meta in ctx.exported.joinpath('Assets').rglob('*.png.meta'):
        rel = meta.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        new = _drop_outlines(text)
        if new != text:
            ctx.overlay[rel] = new
            outlines += 1
    for key, group in sorted(by_texture.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        g0 = group[0]
        candidates = [p for p in exported.get((g0['texture'], g0['tex_size']), []) if p not in claimed]
        candidates = list(dict.fromkeys(candidates))
        if len(candidates) > 1:
            candidates = _by_pixels(g0['tex_obj'], candidates)
            ambiguous_resolved += 1
        if len(candidates) != 1:
            unmatched += 1
            if unmatched <= 8:
                allc = exported.get((g0['texture'], g0['tex_size']), [])
                log(f'    unmatched {g0["file"]}:{g0["tex_path_id"]} {g0["texture"]} {g0["tex_size"]} '
                    f'{len(group)} sprites; candidates {[c.name for c in allc]}, free {[c.name for c in candidates]}')
            continue
        png = candidates[0]
        claimed.add(png)
        rel = png.relative_to(ctx.exported).as_posix() + '.meta'
        meta = ctx.text(rel)
        mode = re.search(r'^  spriteMode: (\d)', meta, re.M).group(1)
        w, h = g0['tex_size']
        if mode == '1':
            if len(group) != 1:
                raise SystemExit(f'sprites: {png.name} is a single sprite in the export but has {len(group)} in the game')
            s = group[0]
            full = abs(s['rect'][0]) < EPS and abs(s['rect'][1]) < EPS and abs(s['rect'][2] - w) < EPS and abs(s['rect'][3] - h) < EPS
            new = meta
            if not full:
                new = _single_to_sheet(new, s)
                rects += 1
            else:
                old = _floats(new, 'spritePivot')
                if old is None or abs(old[0] - s['pivot'][0]) > EPS or abs(old[1] - s['pivot'][1]) > EPS:
                    new = re.sub(r'^  alignment: \d+', '  alignment: 9', new, flags=re.M)
                    new = re.sub(r'^  spritePivot: \{[^}]*\}', f'  spritePivot: {{x: {_f(s["pivot"][0])}, y: {_f(s["pivot"][1])}}}', new, flags=re.M)
                    pivots += 1
            ppu = _scalar(new, 'spritePixelsToUnits')
            if ppu is None or abs(ppu - s['ppu']) > EPS:
                new = re.sub(r'^  spritePixelsToUnits: [-\d.e]+', f'  spritePixelsToUnits: {_f(s["ppu"])}', new, flags=re.M)
            if new != meta:
                ctx.overlay[rel] = new
        else:
            new, n = _check_sheet(meta, group)
            if n:
                ctx.overlay[rel] = new
                sheet_fixes += n
    log(f'  sprites: custom outlines removed from {outlines} textures')
    log(f'  sprites: {len(sprites)} game sprites on {len(by_texture)} textures; {pivots} single-sprite pivots and '
        f'{rects} rects set from the game, {sheet_fixes} sheet sprites fixed; {ambiguous_resolved} same-named '
        f'textures told apart by pixels; {unmatched} textures not matched')
    if unmatched:
        raise SystemExit(f'sprites: {unmatched} game textures with sprites have no exported match')


def _drop_outlines(meta):
    """Each `outline:` block (the sheet's and each sprite's) becomes `outline: []`."""
    out, skip = [], None
    for line in meta.splitlines(keepends=True):
        if skip is not None:
            if line.startswith(' ' * (skip + 1)) or line.startswith(' ' * skip + '- '):
                continue
            skip = None
        m = re.match(r'^( *)outline:\s*$', line)
        if m:
            out.append(f'{m.group(1)}outline: []\n')
            skip = len(m.group(1))
            continue
        out.append(line)
    return ''.join(out)


def _f(v):
    return f'{v:.6f}'.rstrip('0').rstrip('.') if v != int(v) else str(int(v))


def _single_to_sheet(meta, s):
    """A single sprite at the game's rect: spriteMode 2 with one sprite, file ID 21300000 (5.3's form: the name in
    fileIDToRecycleName)."""
    x, y, w, h = s['rect']
    name = s['sprite']
    meta = re.sub(r'^  fileIDToRecycleName: \{\}', f'  fileIDToRecycleName:\n    21300000: {name}', meta, flags=re.M)
    meta = re.sub(r'^  spriteMode: 1', '  spriteMode: 2', meta, flags=re.M)
    entry = (f'    - serializedVersion: 2\n      name: {name}\n      rect:\n        serializedVersion: 2\n        x: {_f(x)}\n        y: {_f(y)}\n'
             f'        width: {_f(w)}\n        height: {_f(h)}\n      alignment: 9\n'
             f'      pivot: {{x: {_f(s["pivot"][0])}, y: {_f(s["pivot"][1])}}}\n      border: {{x: 0, y: 0, z: 0, w: 0}}\n'
             f'      outline: []\n      tessellationDetail: 0\n')
    meta, n = re.subn(r'^    sprites: \[\]\n', '    sprites:\n' + entry, meta, flags=re.M)
    if n != 1:
        raise SystemExit(f'sprites: unexpected spriteSheet in the meta of {name}')
    return meta


def _check_sheet(meta, group):
    """Rect and pivot of each named sheet sprite against the game's."""
    fixed = 0
    for s in group:
        m = re.search(rf'^    - serializedVersion: 2\n      name: {re.escape(s["sprite"])}\n((?:      (?!- ).*\n|        .*\n)+)', meta, re.M)
        if not m:
            continue
        body = m.group(1)
        new = body
        piv = re.search(r'      pivot: \{x: ([-\d.e]+), y: ([-\d.e]+)\}', body)
        if piv and (abs(float(piv.group(1)) - s['pivot'][0]) > EPS or abs(float(piv.group(2)) - s['pivot'][1]) > EPS):
            new = new.replace(piv.group(0), f'      pivot: {{x: {_f(s["pivot"][0])}, y: {_f(s["pivot"][1])}}}')
            new = re.sub(r'      alignment: \d+', '      alignment: 9', new)
        for k, v in zip(('x', 'y', 'width', 'height'), s['rect']):
            r = re.search(rf'        {k}: ([-\d.e]+)\n', new)
            if r and abs(float(r.group(1)) - v) > EPS:
                new = new.replace(r.group(0), f'        {k}: {_f(v)}\n', 1)
        if new != body:
            meta = meta.replace(body, new, 1)
            fixed += 1
    return meta, fixed


def _by_pixels(tex_obj, candidates):
    """The candidates whose pixels are closest to the game texture's (decoders differ by a little on compressed
    formats, so the closest wins, not an exact match). Equally close ones (the same image twice) stay, in order."""
    from PIL import Image, ImageChops, ImageStat

    try:
        img = tex_obj.read().image.convert('RGBA')
    except Exception:
        return candidates
    scored = []
    for c in candidates:
        other = Image.open(c).convert('RGBA')
        if other.size != img.size:
            continue
        diff = min(sum(ImageStat.Stat(ImageChops.difference(other, v)).mean)
                   for v in (img, img.transpose(Image.FLIP_TOP_BOTTOM)))
        scored.append((round(diff, 3), c))
    if not scored:
        return candidates
    best = min(d for d, _ in scored)
    return [c for d, c in scored if d == best][:1]
