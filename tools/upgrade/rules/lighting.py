"""Lighting: the game's lights render in real time, as they did in 5.3.

The game has no baked lighting: every scene's lights are realtime (8) or Mixed (457, the 5.3 default), ambient is a
flat black colour, and no scene has lightmaps. In 5.3 a Mixed light with nothing baked lights everything in real time.
The 5.3 scenes also point at a LightingDataAsset (Enlighten data of the 5.3 format) that 6000.3 can't read ("Lighting
data asset ... is incompatible with the current Unity version", once per scene in the build).

So, for every scene:
- Mixed lights (m_Lightmapping 1) become Realtime (4), what they rendered as;
- LightmapSettings drops its LightingDataAsset reference and baked lightmaps (m_EnableBakedLightmaps 0), and the 49
  LightingData assets are left out of the project.
"""

import re

from common import log
from rules.unityyaml import documents


def apply(ctx):
    lights = scenes = 0
    for p in ctx.yaml_files():
        if p.suffix not in ('.unity', '.prefab'):
            continue
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        out, last = [], 0
        changed = False
        for cls, fid, s, e in documents(text):
            body = text[s:e]
            if cls == 108:
                new, n = re.subn(r'^  m_Lightmapping: 1$', '  m_Lightmapping: 4', body, flags=re.M)
                lights += n
            elif cls == 157:
                new = re.sub(r'^  m_LightingDataAsset: \{[^}]*\}$', '  m_LightingDataAsset: {fileID: 0}', body, flags=re.M)
                new = re.sub(r'^    m_EnableBakedLightmaps: 1$', '    m_EnableBakedLightmaps: 0', new, flags=re.M)
                scenes += new != body
            else:
                continue
            if new != body:
                out.append(text[last:s] + new)
                last = e
                changed = True
        if changed:
            out.append(text[last:])
            ctx.overlay[rel] = ''.join(out)
    dropped = 0
    for p in ctx.exported.joinpath('Assets').rglob('LightingData.asset'):
        rel = p.relative_to(ctx.exported).as_posix()
        if 'LightingDataAsset:' in p.read_text(encoding='utf-8', errors='replace')[:400]:
            ctx.overlay[rel] = None
            ctx.overlay[rel + '.meta'] = None
            dropped += 1
    log(f'  lighting: {lights} Mixed lights made Realtime, {scenes} scenes without lighting data, {dropped} LightingData assets left out')


def cameras(ctx):
    """The first camera of a frame doesn't keep the last frame ("Don't Clear" becomes a solid black clear).

    Level 4-4's and 7-2's main cameras have m_ClearFlags 4 ("Don't Clear"); every other scene's clear to black. Those
    cameras draw first (the lowest depth, the whole screen, to the screen) and run image effects, so they render
    into an intermediate texture. 5.3 started that texture from the last frame; 6000.3 doesn't (its contents are
    undefined, stencil included), and in 4-4 the rails and the blob shadows then drew wrong. Sprites and particles
    don't write depth and the scenes' backgrounds cover the screen, so a black clear gives the picture 5.3 drew. The
    rule applies to every such camera; one that draws on top of another (a higher depth) keeps Don't Clear."""
    changed = []
    for p in ctx.yaml_files():
        if p.suffix != '.unity':
            continue
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        cams = [(fid, s, e) for cls, fid, s, e in documents(text) if cls == 20]
        if not cams:
            continue
        def depth(body):
            return float(re.search(r'^  m_Depth: (-?[\d.]+)', body, re.M).group(1))
        lowest = min(depth(text[s:e]) for _, s, e in cams)
        new = text
        for fid, s, e in sorted(cams, key=lambda c: -c[1]):
            body = text[s:e]
            full = re.search(r'm_NormalizedViewPortRect:\s+serializedVersion: 2\s+x: 0\s+y: 0\s+width: 1\s+height: 1', body)
            to_screen = re.search(r'^  m_TargetTexture: \{fileID: 0\}', body, re.M)
            if re.search(r'^  m_ClearFlags: 4$', body, re.M) and depth(body) == lowest and full and to_screen:
                body = re.sub(r'^  m_ClearFlags: 4$', '  m_ClearFlags: 2', body, flags=re.M)
                body = re.sub(r'^  m_BackGroundColor: \{[^}]*\}', '  m_BackGroundColor: {r: 0, g: 0, b: 0, a: 1}', body, flags=re.M)
                new = new[:s] + body + new[e:]
                changed.append(p.stem)
        if new != text:
            ctx.overlay[rel] = new
    log(f'  cameras: Don\'t Clear first cameras cleared to black in {sorted(changed)}')
