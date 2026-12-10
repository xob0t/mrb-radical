"""Asset rules: shaders, wav headers, duplicate object IDs, removed components."""

import json
import re
import struct

import shaders
from common import log
from rules.unityyaml import documents


def shader_sources(ctx):
    """Each exported placeholder shader is replaced by its translation (work/shaders), keeping its .meta.

    Placeholders are matched by asset name (the translator's index gives each translation's m_Name, data file and
    path ID). Same-named assets: AssetRipper names the second <name>_0 and so on in the order of their data file and
    path ID; that order is checked against the shader name written in each placeholder."""
    index = json.loads((shaders.out_dir() / 'index.json').read_text())
    by_asset = {}
    for file, e in index.items():
        by_asset.setdefault(e['asset'], []).append((e['file'], e['pathID'], file, e['shader']))
    placeholders = {}
    for p in ctx.exported.joinpath('Assets').rglob('*.shader'):
        placeholders[p.stem] = p
    done = 0
    for asset, entries in by_asset.items():
        entries.sort(key=lambda e: (_file_order(e[0]), e[1]))
        for n, (_, _, file, name) in enumerate(entries):
            stem = asset if n == 0 else f'{asset}_{n - 1}'
            target = placeholders.pop(stem, None)
            if target is None:
                raise SystemExit(f'shaders: no placeholder {stem}.shader for {file}')
            head = target.read_text(encoding='utf-8', errors='replace').split('\n', 1)[0]
            if head != f'Shader "{name}" {{':
                raise SystemExit(f'shaders: {target.name} is {head!r}, expected {name}')
            rel = target.relative_to(ctx.exported).as_posix()
            ctx.overlay[rel] = (shaders.out_dir() / file).read_text(encoding='utf-8')
            done += 1
    if placeholders:
        raise SystemExit(f'shaders: placeholders without a translation: {sorted(placeholders)}')
    log(f'  shaders: {done} placeholders replaced by their translation')


def _file_order(name):
    stem = name.split('.')[0]
    digits = re.sub(r'\D', '', stem)
    return (stem.rstrip('0123456789'), int(digits) if digits else -1)


def wav_headers(ctx):
    """AssetRipper writes some wav files with RIFF and data chunk sizes of 0, which the importer can't decode; the
    sizes are set from the file's length."""
    fixed = 0
    for p in ctx.exported.joinpath('Assets').rglob('*.wav'):
        b = bytearray(p.read_bytes())
        if b[:4] != b'RIFF' or b[8:12] != b'WAVE':
            continue
        i = b.find(b'data', 12)
        riff, data = struct.unpack_from('<I', b, 4)[0], struct.unpack_from('<I', b, i + 4)[0]
        if riff and data:
            continue
        struct.pack_into('<I', b, 4, len(b) - 8)
        struct.pack_into('<I', b, i + 4, len(b) - i - 8)
        ctx.overlay[p.relative_to(ctx.exported).as_posix()] = bytes(b)
        fixed += 1
    log(f'  wav headers: {fixed} files with zero sizes fixed')


# Unity classes 5.3 scenes have that 6000.3 doesn't: they are removed with their GameObject's reference to them.
REMOVED_CLASSES = {
    92: 'GUILayer (drew GUIText/GUITexture, removed in 2019.3; the game has none of those)',
}


def removed_components(ctx):
    count = 0
    for p in ctx.yaml_files():
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        gone = [(cls, fid, s, e) for cls, fid, s, e in documents(text) if cls in REMOVED_CLASSES]
        if not gone:
            continue
        for cls, fid, s, e in reversed(gone):
            text = text[:s] + text[e:]
        ids = '|'.join(re.escape(fid) for _, fid, _, _ in gone)
        text = re.sub(rf'^  - (?:component|\d+): \{{fileID: (?:{ids})\}}\n', '', text, flags=re.M)
        ctx.overlay[rel] = text
        count += len(gone)
    log(f'  removed components: {count} ({", ".join(v.split(" (")[0] for v in REMOVED_CLASSES.values())})')


# Duplicate object IDs (AssetRipper gave two pairs of GlobalObject.prefab's MonoBehaviours the same file ID).
class ScriptTypes:
    """The classes of the plugins and uGUI by their script file ID, with their base type and fields' types (the code
    tool's `types` command), to tell what a serialized reference field may point at."""

    def __init__(self):
        import subprocess
        import code_stage
        m = code_stage.managed()
        files = [m / 'MRB.Game.dll', m / 'MRB.Firstpass.dll', m / 'Rewired_Core.dll', code_stage.ugui()]
        args = [str(__import__('paths').dotnet()), str(code_stage.tool()), 'types', *map(str, files)]
        for d in code_stage.search_dirs():
            args += ['--search', str(d)]
        r = subprocess.run(args, capture_output=True, text=True, check=True)
        from rules.unityyaml import script_file_id
        self.by_full, self.by_id = {}, {}
        for asm in json.loads(r.stdout):
            for t in asm['types']:
                self.by_full[t['full']] = t
                self.by_id.setdefault(script_file_id(t['ns'], t['name']), []).append(t)

    def cls(self, file_id):
        found = self.by_id.get(file_id, [])
        return found[0] if len(found) == 1 else None

    def is_a(self, t, base_full):
        while t is not None:
            if t['full'] == base_full:
                return True
            t = self.by_full.get(t['base'])
        return False

    def field_type(self, t, field, depth=0):
        """The declared type of a field of t (or its bases), or of a field of one of its struct fields (as Selectable's
        m_Navigation.m_SelectOnDown)."""
        nested = []
        while t is not None:
            if field in t['fields']:
                return t['fields'][field]
            nested += [self.by_full[v] for v in t['fields'].values() if v in self.by_full]
            t = self.by_full.get(t['base'])
        if depth == 0:
            found = {self.field_type(n, field, 1) for n in nested} - {None}
            if len(found) == 1:
                return found.pop()
        return None


def duplicate_ids(ctx):
    """The second document of each duplicate pair gets a new ID, and each reference to the old one goes to the
    document it meant, decided in this order: the document on the referrer's own GameObject; a Selectable for a
    navigation field; the candidate whose GameObject name shares a word with the field's name. Anything still
    ambiguous stops the stage."""
    total = 0
    for p in ctx.yaml_files():
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        docs = documents(text)
        seen, dups = {}, {}
        for cls, fid, s, e in docs:
            if fid in seen:
                dups.setdefault(fid, [seen[fid]]).append((cls, fid, s, e))
            else:
                seen[fid] = (cls, fid, s, e)
        if not dups:
            continue
        types = ScriptTypes()
        used = {int(f) for _, f, _, _ in docs}
        names = {fid: re.search(r'm_Name: (.*)', text[s:e]).group(1) for cls, fid, s, e in docs if cls == 1}
        new_text = text
        replacements = []  # (start, end, new string)
        for fid, group in dups.items():
            candidates = []
            for k, (cls, _, s, e) in enumerate(group):
                body = text[s:e]
                go = re.search(r'm_GameObject: \{fileID: (-?\d+)\}', body).group(1)
                script = re.search(r'm_Script: \{fileID: (-?\d+)', body)
                new_id = fid if k == 0 else str(max(used) + 1)
                used.add(int(new_id))
                candidates.append({'id': new_id, 'go': go, 'script': int(script.group(1)) if script else None, 'start': s})
                if k:
                    replacements.append((s, s + len(f'--- !u!{cls} &{fid}'), f'--- !u!{cls} &{new_id}'))
            # Each reference.
            for cls, rfid, s, e in docs:
                body = text[s:e]
                own_go = (re.search(r'm_GameObject: \{fileID: (-?\d+)\}', body) or [None, rfid if cls == 1 else None])[1]
                rscript = re.search(r'm_Script: \{fileID: (-?\d+)', body)
                rcls = types.cls(int(rscript.group(1))) if rscript else None
                for m in re.finditer(rf'^(\s*-?\s*)([\w]+): \{{fileID: {fid}\}}', body, re.M):
                    field = m.group(2)
                    ftype = types.field_type(rcls, field) if rcls else None
                    pick = _resolve(field, own_go, candidates, names, types, ftype)
                    if pick is None:
                        raise SystemExit(f'duplicate ids: {rel}: reference {field} -> {fid} in &{rfid} is ambiguous')
                    if pick['id'] != fid:
                        a = s + m.start() + m.group(0).rindex(fid)
                        replacements.append((a, a + len(fid), pick['id']))
            total += 1
        for a, b, new in sorted(replacements, reverse=True):
            new_text = new_text[:a] + new + new_text[b:]
        ctx.overlay[rel] = new_text
    log(f'  duplicate ids: {total} fixed')


def _resolve(field, own_go, candidates, names, types, ftype):
    own = [c for c in candidates if c['go'] == own_go]
    if len(own) == 1:
        return own[0]
    if ftype:
        fit = [c for c in candidates if c['script'] is not None and types.is_a(types.cls(c['script']), ftype)]
        if len(fit) == 1:
            return fit[0]
        candidates = fit or candidates
    words = {w for w in re.split(r'[_\W\d]+', field.lower()) if len(w) > 2}
    named = [c for c in candidates if words & {w for w in re.split(r'[_\W\d]+', names.get(c['go'], '').lower()) if w}]
    if len(named) == 1:
        return named[0]
    return None
