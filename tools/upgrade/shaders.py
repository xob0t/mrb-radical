"""shaders: the game's compiled shaders as ShaderLab source for Unity 6000.3, in work/shaders.

The game ships its 103 shaders compiled only (Direct3D 9 and others), and AssetRipper exports placeholders. The
earlier Vita port's translator (mother-russia-bleeds-vita, tools/shaders/translate.py; GPL, so it runs as a separate
program and none of it is copied here) rewrites each one from its Direct3D 9 programs as a CGPROGRAM, for Unity
5.3/2018.2, into work/shaders-53. The rules below turn that into Unity 6000.3 source (docs/upgrade.md, "Shaders"):

1. Only the game's own SubShader stays. The translator adds SubShaders and an LOD for the PS Vita (one-pass lit
   sprites, an overdraw counter, an empty stand-in for the GrabPass ones); the game has one SubShader per shader and
   the PC never runs the others. It also adds passes of its own, named MRB_..., inside the game's SubShader (fused
   berserk and delirium passes for the Vita: LensDistortionBlur's MRB_BERSERK and MRB_BERSERK_TINT, Wiggle's
   MRB_DELIRIUM); they go too. LensDistortionBlur blits with pass -1, which draws every pass, so a kept MRB_BERSERK
   pass drew over the effect on PC (a flat grey frame in berserk and delirium).
2. Renderer pragmas that name the PS Vita go (`exclude_renderers psp2`): Unity 6 has no such renderer.
3. Built-in uniforms Unity renamed since 5.3 get their new name (BUILTIN_RENAMES). Each translation declares the
   engine uniforms 5.3 didn't declare in UnityShaderVariables itself, so a stale name would compile and silently
   read zero: _LightMatrix0, which Unity 5.4 renamed unity_WorldToLight, is the point and spot lights' falloff.
4. Uniforms Unity no longer sets become the constants it now defines (BUILTIN_CONSTANTS): unity_ColorSpaceLuminance
   (UnityCG.cginc #defines it per colour space since 5.6; the game is Gamma).
5. `// UNITY_SHADER_NO_UPGRADE`, so the editor's own shader upgrader leaves the source alone.
The stage fails if a name from the 5.3 list (LEGACY) is left anywhere.
"""

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import paths
from common import log, write_if_changed

BUILTIN_RENAMES = {
    '_LightMatrix0': 'unity_WorldToLight',
    'unity_World2Shadow': 'unity_WorldToShadow',
    '_Object2World': 'unity_ObjectToWorld',
    '_World2Object': 'unity_WorldToObject',
    'glstate_matrix_mvp': 'UNITY_MATRIX_MVP',
    'glstate_matrix_modelview0': 'UNITY_MATRIX_MV',
    'glstate_matrix_invtrans_modelview0': 'UNITY_MATRIX_IT_MV',
    'glstate_matrix_transpose_modelview0': 'UNITY_MATRIX_T_MV',
}
# m_ActiveColorSpace 0 (Gamma) in the game's ProjectSettings: UnityCG.cginc's gamma value.
BUILTIN_CONSTANTS = {
    'unity_ColorSpaceLuminance': 'float4(0.22, 0.707, 0.071, 0.0)',
}
LEGACY = set(BUILTIN_RENAMES) | {'psp2'}
NO_UPGRADE = '// UNITY_SHADER_NO_UPGRADE (tools/upgrade/shaders.py: the source is already Unity 6000.3\'s)'


def translated() -> Path:
    return paths.work() / 'shaders-53'


def out_dir() -> Path:
    return paths.work() / 'shaders'


def _translator_digest(port: Path) -> str:
    h = hashlib.sha256()
    for f in sorted((port / 'tools' / 'shaders').rglob('*')):
        if f.is_file() and f.suffix in ('.py', '.cginc'):
            h.update(f.name.encode() + f.read_bytes())
    data = paths.game_data()
    for f in sorted([data / 'resources.assets', *data.glob('sharedassets*.assets')]):
        st = f.stat()
        h.update(f'{f.name}|{st.st_size}|{int(st.st_mtime)}'.encode())
    return h.hexdigest()


def translate():
    """Runs the earlier port's translator, a separate GPL program, unless its output is current."""
    port = paths.legacy_port()
    out = translated()
    stamp = out / 'mrb-radical-stamp.json'
    if port is None:
        if (out / 'index.json').is_file():
            log(f'shaders: the earlier port\'s translator is not here; using the translations in {out}')
            return
        raise SystemExit('shaders: needs the earlier Vita port\'s tools/shaders/translate.py (MRB_LEGACY_PORT)')
    digest = _translator_digest(port)
    if stamp.is_file() and json.loads(stamp.read_text())['digest'] == digest:
        return
    python = port / '.venv' / 'Scripts' / 'python.exe'
    if not python.is_file():
        raise SystemExit(f'shaders: {python} not found (the earlier port\'s environment)')
    if out.exists():
        shutil.rmtree(out)
    editor = paths.unity(paths.GAME_VERSION).parent
    env = {k: v for k, v in __import__('os').environ.items()}
    env['PYTHONDONTWRITEBYTECODE'] = '1'  # that checkout is read-only
    r = subprocess.run([str(python), str(port / 'tools' / 'shaders' / 'translate.py'), '--game', str(paths.game_data()),
                        '--out', str(out), '--editor', str(editor)], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit(f'shaders: the translator failed:\n{r.stdout}{r.stderr}')
    log('shaders: ' + r.stdout.strip().splitlines()[0])
    stamp.write_text(json.dumps({'digest': digest}) + '\n')


def _blocks(source: str):
    """[(start, end)] of the top-level `SubShader {...}` blocks, by brace depth (strings hold no braces here)."""
    out = []
    for m in re.finditer(r'^SubShader \{', source, re.M):
        depth, i = 0, m.start()
        while True:
            c = source[i]
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    out.append((m.start(), i + 1))
                    break
            i += 1
    return out


def _close(source: str, start: int) -> int:
    """The index after the brace that closes the first '{' at or after start."""
    depth, i = 0, source.index('{', start)
    while True:
        c = source[i]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1


def drop_added_passes(source: str) -> str:
    """Removes the passes the translator added (Name "MRB_..."), with the line each one starts on."""
    while True:
        m = re.search(r'^[ \t]*Pass \{[ \t]*\n[ \t]*Name "MRB_[^"]*"', source, re.M)
        if not m:
            return source
        end = _close(source, m.start())
        if source[end:end + 1] == '\n':
            end += 1
        source = source[:m.start()] + source[end:]


def original_has_lod() -> dict:
    """{(data file, path ID): the first SubShader of the game's m_Script declares an LOD}."""
    import UnityPy

    found = {}
    data = paths.game_data()
    for f in [data / 'resources.assets', *sorted(data.glob('sharedassets*.assets'))]:
        for obj in UnityPy.load(str(f)).objects:
            if obj.type.name == 'Shader':
                script = obj.read_typetree()['m_Script']
                i = script.find('SubShader {')
                found[(f.name, obj.path_id)] = bool(re.match(r'SubShader \{\s*\n\s*LOD ', script[i:]))
    return found


def upgrade(source: str, has_lod: bool) -> str:
    blocks = _blocks(source)
    if not blocks:
        raise ValueError('no SubShader')
    # 1. The game's SubShader only.
    first_start, first_end = blocks[0]
    tail_start = blocks[-1][1]
    source = source[:first_end] + source[tail_start:]
    source = drop_added_passes(source)
    if not has_lod:
        source = re.sub(r'^(SubShader \{ *\n) LOD \d+\n', r'\1', source, count=1, flags=re.M)
    # 2. PS Vita renderer pragmas.
    def renderers(m):
        names = [n for n in m.group(2).split() if n != 'psp2']
        return f'{m.group(1)}{" ".join(names)}' if names else ''
    source = re.sub(r'(#pragma (?:exclude|only)_renderers )([^\n]*)', renderers, source)
    source = re.sub(r'\n[ \t]*(?=\n)', '\n', source)  # lines the pragma leaves empty
    # 3, 4. Built-ins.
    for old, new in BUILTIN_RENAMES.items():
        source = re.sub(rf'\b{old}\b', new, source)
    for name, value in BUILTIN_CONSTANTS.items():
        source = re.sub(rf'^(\s*)(?:uniform\s+)?\w+\s+{name}\s*;', rf'\1static const float4 {name} = {value};', source,
                        flags=re.M)
    # 5. The editor's upgrader stays out.
    first_line = source.index('\n')
    source = source[:first_line + 1] + NO_UPGRADE + '\n' + source[first_line + 1:]
    left = sorted(n for n in LEGACY if re.search(rf'\b{n}\b', source))
    if left:
        raise ValueError(f'5.3 names left: {left}')
    return source


def run():
    t0 = time.monotonic()
    translate()
    index = json.loads((translated() / 'index.json').read_text())
    lods = original_has_lod()
    out = out_dir()
    out.mkdir(parents=True, exist_ok=True)
    changed = 0
    for name, entry in sorted(index.items()):
        text = (translated() / name).read_text(encoding='utf-8')
        try:
            text = upgrade(text, lods[(entry['file'], entry['pathID'])])
        except ValueError as e:
            raise SystemExit(f'shaders: {name}: {e}')
        changed += write_if_changed(out / name, text)
    write_if_changed(out / 'index.json', json.dumps(index, indent=1, sort_keys=True) + '\n')
    for f in out.glob('*.shader'):
        if f.name not in index:
            f.unlink()
    log(f'shaders: {len(index)} shaders for 6000.3 in {out} ({changed} changed), {time.monotonic() - t0:.0f} s')
