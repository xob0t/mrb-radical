"""Shaders: a 5.3 Shader (compiled ShaderLab text + its GPU program blob) -> 6000.3's SerializedShader.

5.3 keeps each shader as text: properties, subshaders, passes with their render state, and `Program "vp"` blocks
whose `SubProgram "d3d11 "` entries point at programs in m_SubProgramBlob by index. Each program carries its
keywords, its code and its bindings (constant buffers, their parameters, textures). 6000.3 keeps the same as a
parsed form plus an LZ4 blob of program and parameter entries per platform.

Only the Direct3D 11 programs are kept (platform 4, what Radical draws with on PC). Their DXBC is the game's own,
copied unchanged. The bindings are re-encoded, with the engine uniforms 5.3 named differently renamed to their
6000.3 names (RENAMES) and 5.3's per-element listing of uniform arrays (unity_LightColor0..7) merged into one array.
unity_ColorSpaceLuminance, which 5.3's engine set and 6000.3's doesn't, becomes a hidden property whose default is
the game's (Gamma) value.

The formats were read off the game's 5.3 data and U0's 6000.3 player (docs/converter.md, "Shaders").
"""

import re
import struct

import lz4.block

D3D11_TYPES = {15, 16, 17, 18}  # DX11 vertex SM4/5, pixel SM4/5
VERTEX_TYPES = {15, 16}
PIXEL_TYPES = {17, 18}
BLOB_VERSION = 202012090  # 6000.3's program and parameter entry version
CODE_HEADER = 38  # bytes before the DXBC in a 6000.3 D3D11 program; 5 in 5.3

# 5.3 engine uniforms -> their 6000.3 names (U0's shaders rule renames the same in source).
RENAMES = {
    '_Object2World': 'unity_ObjectToWorld',
    '_World2Object': 'unity_WorldToObject',
    '_LightMatrix0': 'unity_WorldToLight',
    '_CameraToWorld': 'unity_CameraToWorld',
    '_WorldToCamera': 'unity_WorldToCamera',
    'unity_World2Shadow': 'unity_WorldToShadow',
}
# Uniform arrays 5.3 lists element by element (name0 .. nameN).
ARRAYS = ('unity_LightColor', 'unity_LightPosition', 'unity_LightAtten', 'unity_SpotDirection',
          'unity_World2Shadow', 'unity_ShadowSplitSpheres', '_ShadowOffsets')
# The Gamma colour space's value of unity_ColorSpaceLuminance (UnityCG.cginc).
COLOR_SPACE_LUMINANCE = (0.22, 0.707, 0.071, 0.0)

# 5.3 -> 6000.3 vertex channel enums (bind channels after the code; Radical reads the DXBC's own signature).
SOURCE_CHANNELS = {0: 0, 1: 1, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7, 7: 2}
TARGET_CHANNELS = {0: 0, 1: 3, 2: 1}

BLEND = {'zero': 0, 'one': 1, 'dstcolor': 2, 'srccolor': 3, 'oneminusdstcolor': 4, 'srcalpha': 5,
         'oneminussrccolor': 6, 'dstalpha': 7, 'oneminusdstalpha': 8, 'srcalphasaturate': 9, 'oneminussrcalpha': 10}
BLEND_OP = {'add': 0, 'sub': 1, 'revsub': 2, 'min': 3, 'max': 4}
COMPARE = {'disabled': 0, 'never': 1, 'less': 2, 'equal': 3, 'lequal': 4, 'greater': 5, 'notequal': 6,
           'gequal': 7, 'always': 8}
CULL = {'off': 0, 'front': 1, 'back': 2}
STENCIL_OP = {'keep': 0, 'zero': 1, 'replace': 2, 'incrsat': 3, 'decrsat': 4, 'invert': 5, 'incrwrap': 6,
              'decrwrap': 7}
PROP_TYPES = {'color': 0, 'vector': 1, 'float': 2, 'range': 3, 'int': 5}
TEX_DIMS = {'2d': 2, '3d': 3, 'cube': 4, 'any': 1, '2darray': 5, 'cubearray': 6}
PROP_FLAGS = {'hideininspector': 1, 'perrendererdata': 2, 'noscaleoffset': 4, 'normal': 8, 'hdr': 16, 'gamma': 32,
              'nonmodifiabletexturedata': 64, 'maintexture': 128, 'maincolor': 256}


# ---- the 5.3 ShaderLab text ---------------------------------------------------------------------------------------

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\[[^\]]*\]|\d+[A-Za-z]\w*|-?\d*\.?\d+(?:[eE][-+]?\d+)?|[A-Za-z_][\w.]*|[{}(),=]')


class Tokens:
    def __init__(self, text):
        self.t = _TOKEN.findall(text)
        self.i = 0

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else None

    def next(self):
        x = self.t[self.i]
        self.i += 1
        return x

    def expect(self, x):
        got = self.next()
        if got != x:
            raise ValueError(f'shader text: expected {x!r}, got {got!r} at token {self.i}')

    def skip_block(self):
        """Skips a { ... } block (the next token must be '{')."""
        self.expect('{')
        depth = 1
        while depth:
            x = self.next()
            depth += x == '{'
            depth -= x == '}'


def _str(tok):
    return tok[1:-1] if tok.startswith('"') else tok


def _value(tok):
    """A state value: a number or keyword (the table maps it), or [property] (a reference)."""
    if tok.startswith('['):
        return None, tok[1:-1]
    return tok, None


def parse(text):
    tk = Tokens(text)
    tk.expect('Shader')
    sh = {'name': _str(tk.next()), 'props': [], 'subshaders': [], 'fallback': '', 'custom_editor': ''}
    tk.expect('{')
    while tk.peek() != '}':
        x = tk.next()
        if x == 'Properties':
            sh['props'] = _parse_props(tk)
        elif x == 'SubShader':
            sh['subshaders'].append(_parse_subshader(tk))
        elif x == 'Fallback':
            f = tk.next()
            sh['fallback'] = '' if f.lower() == 'off' else _str(f)
        elif x == 'CustomEditor':
            sh['custom_editor'] = _str(tk.next())
        elif x == 'Dependency':
            tk.next(), tk.expect('='), tk.next()
        else:
            raise ValueError(f'shader text: unexpected {x!r}')
    return sh


def _parse_props(tk):
    props = []
    tk.expect('{')
    while tk.peek() != '}':
        attrs = []
        while tk.peek().startswith('['):
            attrs.append(tk.next()[1:-1])
        name = tk.next()
        tk.expect('(')
        desc = _str(tk.next())
        tk.expect(',')
        kind = tk.next()
        rng = None
        if kind.lower() == 'range':
            tk.expect('(')
            lo = float(tk.next())
            tk.expect(',')
            hi = float(tk.next())
            tk.expect(')')
            rng = (lo, hi)
        tk.expect(')')
        tk.expect('=')
        p = {'name': name, 'desc': desc, 'attrs': attrs, 'kind': kind.lower(), 'range': rng}
        if tk.peek() == '(':
            tk.next()
            vals = []
            while tk.peek() != ')':
                x = tk.next()
                if x != ',':
                    vals.append(float(x))
            tk.next()
            p['value'] = vals
        elif tk.peek().startswith('"'):
            p['texture'] = _str(tk.next())
            if tk.peek() == '{':
                tk.skip_block()
        else:
            p['value'] = [float(tk.next())]
        props.append(p)
    tk.expect('}')
    return props


def _parse_tags(tk):
    tags = []
    tk.expect('{')
    while tk.peek() != '}':
        k = _str(tk.next())
        tk.expect('=')
        tags.append((k, _str(tk.next())))
    tk.expect('}')
    return tags


def _parse_subshader(tk):
    sub = {'tags': [], 'lod': 0, 'passes': []}
    tk.expect('{')
    while tk.peek() != '}':
        x = tk.next()
        if x == 'Tags':
            sub['tags'] = _parse_tags(tk)
        elif x == 'LOD':
            sub['lod'] = int(tk.next())
        elif x == 'Pass':
            sub['passes'].append(_parse_pass(tk))
        elif x == 'GrabPass':
            tk.expect('{')
            g = {'type': 2, 'texture': '', 'tags': [], 'name': '', 'state': {}, 'programs': {}}
            while tk.peek() != '}':
                y = tk.next()
                if y.startswith('"'):
                    g['texture'] = _str(y)
                elif y == 'Tags':
                    g['tags'] = _parse_tags(tk)
                elif y == 'Name':
                    g['name'] = _str(tk.next())
            tk.next()
            sub['passes'].append(g)
        elif x == 'UsePass':
            sub['passes'].append({'type': 1, 'use': _str(tk.next()), 'tags': [], 'name': '', 'state': {},
                                  'programs': {}})
        else:
            raise ValueError(f'shader text: unexpected {x!r} in SubShader')
    tk.next()
    return sub


def _parse_pass(tk):
    p = {'type': 0, 'name': '', 'tags': [], 'state': {}, 'programs': {}}
    st = p['state']
    tk.expect('{')
    while tk.peek() != '}':
        x = tk.next()
        lx = x.lower()
        if x == 'Name':
            p['name'] = _str(tk.next())
        elif x == 'Tags':
            p['tags'] = _parse_tags(tk)
        elif x == 'Program':
            stage = _str(tk.next())
            p['programs'][stage] = _parse_program(tk)
        elif x == 'GpuProgramID':
            st['gpuProgramID'] = int(tk.next())
        elif lx in ('zwrite', 'ztest', 'cull', 'alphatomask', 'zclip', 'conservative'):
            st[lx] = _value(tk.next())
        elif lx == 'blend':
            _parse_blend(tk, st)
        elif lx == 'blendop':
            a = _value(tk.next())
            st['blendop'] = a
            if tk.peek() == ',':
                tk.next()
                st['blendopalpha'] = _value(tk.next())
        elif lx == 'colormask':
            st['colormask'] = _value(tk.next())
            if tk.peek() and tk.peek().isdigit() and tk.peek(1) != '{':
                tk.next()  # render target index
        elif lx == 'offset':
            st['offsetfactor'] = _value(tk.next())
            tk.expect(',')
            st['offsetunits'] = _value(tk.next())
        elif lx == 'stencil':
            st['stencil'] = _parse_stencil(tk)
        elif lx == 'fog':
            tk.skip_block()
        elif lx in ('lighting', 'separatespecular', 'colormaterial', 'alphatest'):
            st[lx] = _value(tk.next())
        else:
            raise ValueError(f'shader text: unexpected {x!r} in Pass')
    tk.next()
    return p


def _parse_blend(tk, st):
    a = tk.next()
    if a.lower() == 'off':
        st['blend'] = (('1', None), ('0', None), None, None)
        return
    b = tk.next()
    alpha = None
    if tk.peek() == ',':
        tk.next()
        alpha = (_value(tk.next()), _value(tk.next()))
    st['blend'] = (_value(a), _value(b)) + (alpha if alpha else (None, None))


def _parse_stencil(tk):
    out = {}
    tk.expect('{')
    while tk.peek() != '}':
        k = tk.next().lower()
        out[k] = _value(tk.next())
    tk.next()
    return out


def _parse_program(tk):
    subs = []
    tk.expect('{')
    while tk.peek() != '}':
        tk.expect('SubProgram')
        platform = _str(tk.next()).strip()
        tk.expect('{')
        index = None
        while tk.peek() != '}':
            x = tk.next()
            if x == 'GpuProgramIndex':
                index = int(tk.next())
        tk.next()
        subs.append((platform, index))
    tk.next()
    return subs


# ---- the 5.3 program blob -----------------------------------------------------------------------------------------

class Reader:
    def __init__(self, b, p=0):
        self.b, self.p = b, p

    def i32(self):
        x = struct.unpack_from('<i', self.b, self.p)[0]
        self.p += 4
        return x

    def str(self):
        n = self.i32()
        s = self.b[self.p:self.p + n].decode('utf-8')
        self.p += n
        self.p = (self.p + 3) & ~3
        return s


def blob_entries(v):
    data = bytes(v['m_SubProgramBlob'])
    if not data:
        return []
    raw = lz4.block.decompress(data, uncompressed_size=v['decompressedSize'])
    n = struct.unpack_from('<i', raw, 0)[0]
    return [raw[o:o + ln] for o, ln in (struct.unpack_from('<ii', raw, 4 + 8 * i) for i in range(n))]


def parse_program(entry):
    """A 5.3 GPU program entry: {type, stats, keywords, code, channels, source_map, cbs, binds}."""
    r = Reader(entry)
    version, ptype, alu, tex, flow = (r.i32() for _ in range(5))
    keywords = [r.str() for _ in range(r.i32())]
    n = r.i32()
    code = entry[r.p:r.p + n]
    r.p = (r.p + n + 3) & ~3
    prog = {'type': ptype, 'stats': (alu, tex, flow), 'keywords': keywords, 'code': code}
    if ptype not in D3D11_TYPES:
        return prog
    prog['source_map'] = r.i32()
    prog['channels'] = [(r.i32(), r.i32()) for _ in range(r.i32())]
    cbs = []
    for _ in range(r.i32()):
        name, size = r.str(), r.i32()
        params = [(r.str(),) + tuple(r.i32() for _ in range(6)) for _ in range(r.i32())]
        cbs.append((name, size, params))
    binds = []
    for _ in range(r.i32()):
        name, kind = r.str(), r.i32()
        binds.append((name, kind, r.i32(), r.i32()))
    if r.p != len(entry):
        raise ValueError(f'5.3 program entry: {len(entry) - r.p} bytes left after the bindings')
    prog['cbs'], prog['binds'] = cbs, binds
    return prog


def _renamed(name):
    return RENAMES.get(name, name)


def merge_arrays(params):
    """5.3's name0..nameN elements of an array (16 or 64 bytes apart) as one parameter with that array size."""
    out, i = [], 0
    while i < len(params):
        name, typ, rows, cols, mat, arr, off = params[i]
        base = next((a for a in ARRAYS if name == a + '0'), None)
        if base:
            stride = 16 * rows if mat else 16
            j = i + 1
            while j < len(params) and params[j][0] == f'{base}{j - i}' and params[j][6] == off + stride * (j - i):
                j += 1
            out.append((_renamed(base), typ, rows, cols, mat, j - i, off))
            i = j
            continue
        out.append((_renamed(name), typ, rows, cols, mat, 0 if arr <= 1 else arr, off))
        i += 1
    return out


# ---- the 6000.3 blob ----------------------------------------------------------------------------------------------

def _w_str(buf, s):
    b = s.encode('utf-8')
    buf += struct.pack('<i', len(b)) + b
    buf += bytes((-len(b)) % 4)


def program_entry(prog):
    """A 6000.3 D3D11 program entry: header, keywords, the code (6000.3's code header + the game's DXBC), then the
    vertex bind channels."""
    buf = bytearray()
    alu, tex, flow = prog['stats']
    buf += struct.pack('<6i', BLOB_VERSION, prog['type'], alu, tex, flow, 0)
    buf += struct.pack('<i', len(prog['keywords']))
    for k in prog['keywords']:
        _w_str(buf, k)
    code = prog['code']
    d = code.find(b'DXBC')
    old_header = code[:d]
    header = bytes([2]) + old_header[1:4] + bytes(CODE_HEADER - 4) if len(old_header) >= 4 else bytes(CODE_HEADER)
    new_code = header + code[d:]
    buf += struct.pack('<i', len(new_code)) + new_code
    buf += bytes((-len(new_code)) % 4)
    channels = [(SOURCE_CHANNELS.get(s, s), TARGET_CHANNELS.get(t, t + 1 if t >= 3 else t))
                for s, t in prog['channels']]
    source_map = 0
    for s, _ in channels:
        source_map |= 1 << s
    buf += struct.pack('<ii', source_map, len(channels))
    for s, t in channels:
        buf += struct.pack('<ii', s, t)
    return bytes(buf)


def param_entry(prog):
    """A 6000.3 parameter entry: the constant buffers with their parameters, then the bindings."""
    buf = bytearray(struct.pack('<ii', BLOB_VERSION, len(prog['cbs'])))
    for name, size, params in prog['cbs']:
        _w_str(buf, name)
        merged = merge_arrays(params)
        buf += struct.pack('<ii', size, len(merged))
        for p in merged:
            _w_str(buf, p[0])
            buf += struct.pack('<6i', *p[1:])
        buf += struct.pack('<i', 0)  # struct parameters
    buf += struct.pack('<i', len(prog['binds']))
    for name, kind, a, b in prog['binds']:
        _w_str(buf, name)
        if kind == 0:  # texture: slot; 5.3 packs (dim | sampler << 8)
            dim, sampler = b & 0xFF, (b >> 8) & 0xFF
            buf += struct.pack('<4i', 0, a, sampler, dim << 1)
        else:  # constant buffer: slot, array size
            buf += struct.pack('<3i', kind, a, b)
    return bytes(buf)


# ---- the converted shader -----------------------------------------------------------------------------------------

def _fv(val, name=None):
    return {'val': float(val), 'name': name or '<noninit>'}


def _state_value(v, table, default):
    if v is None:
        return _fv(default)
    tok, prop = v
    if prop is not None:
        return _fv(default, prop)
    t = tok.lower()
    if t in table:
        return _fv(table[t])
    if t in ('on', 'true'):
        return _fv(1)
    if t in ('off', 'false'):
        return _fv(0)
    return _fv(float(tok))


def _color_mask(v):
    if v is None:
        return _fv(15)
    tok, prop = v
    if prop is not None:
        return _fv(15, prop)
    if tok.isdigit():
        return _fv(int(tok))
    m = 0
    for ch, bit in (('r', 8), ('g', 4), ('b', 2), ('a', 1)):
        if ch in tok.lower():
            m |= bit
    return _fv(m)


def serialized_state(p):
    st = p['state']
    blend = st.get('blend')
    src = _state_value(blend[0] if blend else None, BLEND, 1)
    dst = _state_value(blend[1] if blend else None, BLEND, 0)
    src_a = _state_value(blend[2], BLEND, 1) if blend and blend[2] else dict(src)
    dst_a = _state_value(blend[3], BLEND, 0) if blend and blend[3] else dict(dst)
    op = _state_value(st.get('blendop'), BLEND_OP, 0)
    rt = {'srcBlend': src, 'destBlend': dst, 'srcBlendAlpha': src_a, 'destBlendAlpha': dst_a, 'blendOp': op,
          'blendOpAlpha': _state_value(st.get('blendopalpha'), BLEND_OP, 0) if 'blendopalpha' in st else dict(op),
          'colMask': _color_mask(st.get('colormask'))}
    out = {f'rtBlend{i}': {k: dict(x) for k, x in rt.items()} for i in range(8)}
    out['m_Name'] = p.get('name', '')
    out['rtSeparateBlend'] = False
    out['zClip'] = _state_value(st.get('zclip'), {}, 1)
    out['zTest'] = _state_value(st.get('ztest'), COMPARE, 4)
    out['zWrite'] = _state_value(st.get('zwrite'), {}, 1)
    out['culling'] = _state_value(st.get('cull'), CULL, 2)
    out['conservative'] = _state_value(st.get('conservative'), {}, 0)
    out['offsetFactor'] = _state_value(st.get('offsetfactor'), {}, 0)
    out['offsetUnits'] = _state_value(st.get('offsetunits'), {}, 0)
    out['alphaToMask'] = _state_value(st.get('alphatomask'), {}, 0)
    s = st.get('stencil', {})
    ops = lambda suffix: {  # noqa: E731
        'pass': _state_value(s.get('pass' + suffix, s.get('pass')), STENCIL_OP, 0),
        'fail': _state_value(s.get('fail' + suffix, s.get('fail')), STENCIL_OP, 0),
        'zFail': _state_value(s.get('zfail' + suffix, s.get('zfail')), STENCIL_OP, 0),
        'comp': _state_value(s.get('comp' + suffix, s.get('comp')), COMPARE, 8),
    }
    out['stencilOp'] = ops('')
    out['stencilOpFront'] = ops('front')
    out['stencilOpBack'] = ops('back')
    out['stencilReadMask'] = _state_value(s.get('readmask'), {}, 255)
    out['stencilWriteMask'] = _state_value(s.get('writemask'), {}, 255)
    out['stencilRef'] = _state_value(s.get('ref'), {}, 0)
    out['fogStart'] = _fv(0, 'unity_FogStart')
    out['fogEnd'] = _fv(0, 'unity_FogEnd')
    out['fogDensity'] = _fv(0, 'unity_FogDensity')
    out['fogColor'] = {'x': _fv(0), 'y': _fv(0), 'z': _fv(0), 'w': _fv(0), 'name': 'unity_FogColor'}
    out['fogMode'] = -1
    out['gpuProgramID'] = st.get('gpuProgramID', 0)
    out['m_Tags'] = {'tags': p.get('tags', [])}
    out['m_LOD'] = 0
    lighting = st.get('lighting')
    out['lighting'] = bool(lighting and lighting[0] and lighting[0].lower() == 'on')
    return out


def serialized_prop(p):
    flags, attrs = 0, []
    for a in p['attrs']:
        f = PROP_FLAGS.get(a.lower())
        if f:
            flags |= f
        else:
            attrs.append(a)
    out = {'m_Name': p['name'], 'm_Description': p['desc'], 'm_Attributes': attrs, 'm_Flags': flags,
           'm_DefTexture': {'m_DefaultName': '', 'm_TexDim': 1}}
    kind = p['kind']
    vals = [0.0] * 4
    if kind in TEX_DIMS:
        out['m_Type'] = 4
        out['m_DefTexture'] = {'m_DefaultName': p.get('texture', ''), 'm_TexDim': TEX_DIMS[kind]}
    else:
        out['m_Type'] = PROP_TYPES.get(kind, 2)
        v = p.get('value', [0.0])
        if kind == 'range':
            vals = [v[0], p['range'][0], p['range'][1], 0.0]
        else:
            vals[:len(v)] = v[:4]
    for i in range(4):
        out[f'm_DefValue[{i}]'] = float(vals[i])
    return out


def convert(v, log=None):
    """The 6000.3 Shader value (to be fitted) for a 5.3 Shader value."""
    sh = parse(v['m_Script'])
    progs = {}
    for i, e in enumerate(blob_entries(v)):
        try:
            progs[i] = parse_program(e)
        except (ValueError, struct.error, UnicodeDecodeError) as ex:
            if log:
                log(f'{sh["name"]}: program {i}: {ex}')

    keywords = []
    entries, entry_index = [], {}

    def add_entry(data):
        if data not in entry_index:
            entry_index[data] = len(entries)
            entries.append(data)
        return entry_index[data]

    uses_luminance = False
    subshaders = []
    for sub in sh['subshaders']:
        passes = []
        for p in sub['passes']:
            sp = {'m_Type': p['type'], 'm_NameIndices': [], 'm_State': serialized_state(p),
                  'm_UseName': p.get('use', ''), 'm_TextureName': p.get('texture', ''), 'm_Name': '',
                  'm_Tags': {'tags': []}, 'm_ProgramMask': 0}
            names = {}
            for stage, key, types in (('vp', 'progVertex', VERTEX_TYPES), ('fp', 'progFragment', PIXEL_TYPES)):
                players, params = [], []
                for platform, index in p['programs'].get(stage, []):
                    prog = progs.get(index)
                    if platform != 'd3d11' or prog is None or prog['type'] not in types:
                        continue
                    kw_idx = []
                    for k in prog['keywords']:
                        if k not in keywords:
                            keywords.append(k)
                        kw_idx.append(keywords.index(k))
                    for cb in prog['cbs']:
                        names.setdefault(cb[0], len(names))
                        for prm in cb[2]:
                            uses_luminance |= prm[0] == 'unity_ColorSpaceLuminance'
                    players.append({'m_BlobIndex': add_entry(program_entry(prog)), 'm_KeywordIndices': kw_idx,
                                    'm_ShaderRequirements': 1, 'm_GpuProgramType': prog['type']})
                    params.append(add_entry(param_entry(prog)))
                if players:
                    sp['m_ProgramMask'] |= 2 if stage == 'vp' else 4
                sp[key] = {'m_SubPrograms': [], 'm_PlayerSubPrograms': [[], [], [], players],
                           'm_ParameterBlobIndices': [[], [], [], params],
                           'm_SerializedKeywordStateMask': [], 'm_CommonParameters': {}}
            sp['m_NameIndices'] = sorted(names.items())
            passes.append(sp)
        subshaders.append({'m_Passes': passes, 'm_Tags': {'tags': sub['tags']}, 'm_LOD': sub['lod']})

    props = [serialized_prop(p) for p in sh['props']]
    if uses_luminance:
        luminance = {'m_Name': 'unity_ColorSpaceLuminance', 'm_Description': 'unity_ColorSpaceLuminance',
                     'm_Attributes': [], 'm_Type': 1, 'm_Flags': PROP_FLAGS['hideininspector'],
                     'm_DefTexture': {'m_DefaultName': '', 'm_TexDim': 1}}
        for i, x in enumerate(COLOR_SPACE_LUMINANCE):
            luminance[f'm_DefValue[{i}]'] = x
        props.append(luminance)

    # The blob: entry count, {offset, length, segment} per entry, then the entries; one segment.
    blob = bytearray(struct.pack('<i', len(entries)))
    offset = 4 + 12 * len(entries)
    for e in entries:
        blob += struct.pack('<iii', offset, len(e), 0)
        offset += len(e)
    for e in entries:
        blob += e
    compressed = lz4.block.compress(bytes(blob), mode='high_compression', store_size=False) if entries else b''

    return {
        'm_Name': '',
        'm_ParsedForm': {
            'm_PropInfo': {'m_Props': props},
            'm_SubShaders': subshaders,
            'm_KeywordNames': keywords,
            'm_KeywordFlags': [0] * len(keywords),
            'm_Name': sh['name'],
            'm_CustomEditorName': sh['custom_editor'],
            'm_FallbackName': sh['fallback'],
            'm_Dependencies': [],
            'm_CustomEditorForRenderPipelines': [],
            'm_DisableNoSubshadersMessage': False,
        },
        'platforms': [4] if entries else [],
        'offsets': [[0]] if entries else [],
        'compressedLengths': [[len(compressed)]] if entries else [],
        'decompressedLengths': [[len(blob)]] if entries else [],
        'compressedBlob': compressed,
        'stageCounts': [2] if entries else [],
        'm_Dependencies': v.get('m_Dependencies', []),
        'm_NonModifiableTextures': [],
        'm_ShaderIsBaked': True,
    }
