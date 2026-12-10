"""Animation bindings to script fields, by name.

A 5.3 build stores an animation curve's binding as a CRC32 of the property path. For engine classes AssetRipper knows
the names, but for a field of a script it writes a placeholder, `attribute: script_0x<CRC32>_<random>`, which binds
to nothing. 174 curves in 78 clips have one; all are uGUI Image.m_Sprite sprite swaps (the chapter title's blood drops,
menu and HUD flipbooks). In the Unity 6 build those curves did nothing, and the drops stood still where the animation
should have hidden and dripped them.

The rule finds the name: the CRC32 of each serialized field path of the curve's script class (its fields and its base
classes', and one level into struct fields, `m_Color.r`, read from the assemblies with the code tool's `types`) is
compared with the placeholder's. A placeholder that matches no name, or more than one, stops the stage.
"""

import re
import zlib

from common import log
from rules.assets import ScriptTypes

PLACEHOLDER = re.compile(r'^(\s*attribute: )script_0x([0-9A-Fa-f]{8})_\w*\n((?:[ \t]+path:.*\n)?\s+classID: 114\n\s+script: \{fileID: (-?\d+), guid: (\w+), type: \d\})', re.M)
VECTOR_PARTS = {
    'UnityEngine.Color': 'rgba', 'UnityEngine.Vector2': 'xy', 'UnityEngine.Vector3': 'xyz', 'UnityEngine.Vector4': 'xyzw',
    'UnityEngine.Quaternion': 'xyzw', 'UnityEngine.Rect': None,
}


def _paths(types, cls):
    out = []
    t = cls
    while t is not None:
        for name, ftype in t['fields'].items():
            out.append(name)
            parts = VECTOR_PARTS.get(ftype)
            if parts:
                out += [f'{name}.{p}' for p in parts]
            nested = types.by_full.get(ftype)
            if nested:
                out += [f'{name}.{n}' for n in nested['fields']]
        t = types.by_full.get(t['base'])
    return out


def apply(ctx):
    types = None
    fixed = files = 0
    for p in ctx.yaml_files():
        if p.suffix != '.anim':
            continue
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        if 'script_0x' not in text:
            continue
        types = types or ScriptTypes()

        def name_of(m):
            nonlocal fixed
            crc = int(m.group(2), 16)
            cls = types.cls(int(m.group(4)))
            if cls is None:
                raise SystemExit(f'clips: {rel}: no class for script file ID {m.group(4)}')
            hits = sorted({n for n in _paths(types, cls) if zlib.crc32(n.encode()) == crc})
            if len(hits) != 1:
                raise SystemExit(f'clips: {rel}: binding 0x{crc:08X} on {cls["full"]} matches {hits or "no field"}')
            fixed += 1
            return f'{m.group(1)}{hits[0]}\n{m.group(3)}'

        new = PLACEHOLDER.sub(name_of, text)
        if 'script_0x' in new:
            raise SystemExit(f'clips: {rel}: a script binding placeholder of another form is left')
        ctx.overlay[rel] = new
        files += 1
    log(f'  clips: {fixed} script bindings named in {files} clips')
