"""Per-class rules of the 5.3 -> 6000.3 conversion: what a match by field name can't do (docs/converter.md).

RULES[class id](ctx, value, obj) runs on the value read with the 5.3 layout and returns it with 6000.3's field names
where they differ (or None to leave the object out); values.fit then shapes it to the 6000.3 layout, taking new fields
from defaults.json. A rule may set value['__class__'] to write the object as another class. TYPE_RULES (registered in
values.TYPE_RULES) convert a value by the type of the 6000.3 node it goes into, whatever class it is in. MonoBehaviours
go through monobehaviour() and SCRIPT_RULES.
"""

import math
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import layouts  # noqa: E402
import sfile  # noqa: E402
import values  # noqa: E402

# GUILayer (Unity removed it in 2019.3; it only drew GUIText/GUITexture, which the game doesn't have),
# NetworkManager and MasterServerInterface (legacy networking, gone).
DROP = {92, 149, 155}

# The game's assemblies are renamed, since Unity reserves Assembly-CSharp's names (upgrade.md, "code"); uGUI is the
# com.unity.ugui package's assembly, which has no .dll in its name.
ASSEMBLY_RENAMES = {
    'Assembly-CSharp.dll': 'MRB.Game.dll',
    'Assembly-CSharp-firstpass.dll': 'MRB.Firstpass.dll',
    'UnityEngine.UI.dll': 'UnityEngine.UI',
}

PARTIAL = {129}  # PlayerSettings: the TPK's 5.3 layout doesn't fit the Windows build past its first fields
POST = {}


def read_partial(node, raw):
    """The fields of node that read cleanly, in order, stopping at the first that doesn't."""
    from UnityPy.helpers.TypeTreeHelper import TypeTreeConfig, read_value
    from UnityPy.streams import EndianBinaryReader

    r = EndianBinaryReader(raw, endian='<')
    cfg = TypeTreeConfig(True, None, False)
    out = {}
    for c in node.m_Children:
        pos = r.Position
        try:
            v = read_value(c, r, cfg)
        except Exception:  # noqa: BLE001
            break
        if r.Position > len(raw):
            r.Position = pos
            break
        out[c.m_Name] = v
    return out


def load_scripts(data_dir: Path):
    """{MonoScript path id: (assembly, namespace, class)} from globalgamemanagers.assets."""
    sf = sfile.load(data_dir / 'globalgamemanagers.assets')
    out = {}
    n = layouts.node(115, '5.3.6p5')
    for pid, o in sf.objects.items():
        if o.class_id == 115:
            d = values.read(n, o.get_raw_data())
            out[pid] = (d['m_AssemblyName'], d['m_Namespace'], d['m_ClassName'])
    return out


def pptr(file_id=0, path_id=0):
    return {'m_FileID': file_id, 'm_PathID': path_id}


# ---- types (any class) ----------------------------------------------------------------------------------------------

EMPTY_CURVE = {'m_Curve': [], 'm_PreInfinity': 2, 'm_PostInfinity': 2, 'm_RotationOrder': 4}


def unpack_rgba(x):
    return {'r': (x & 255) / 255, 'g': (x >> 8 & 255) / 255, 'b': (x >> 16 & 255) / 255, 'a': (x >> 24 & 255) / 255}


def color_rgba(src, n=None):
    """5.3 packs some colours as one 32-bit RGBA (r in the low byte); 6000.3 stores four floats."""
    if isinstance(src, dict) and 'rgba' in src and 'r' not in src and (n is None or layouts.child(n, 'r') is not None):
        return unpack_rgba(src['rgba'])
    return src


def constant_curve(x):
    return {'minMaxState': 0, 'scalar': float(x), 'minScalar': float(x), 'maxCurve': dict(EMPTY_CURVE),
            'minCurve': dict(EMPTY_CURVE)}


def min_max_curve(src, n):
    """5.3's MinMaxCurve kept "two constants" as the scalar times each curve's first key; 2017.1 added minScalar and
    keeps the constants themselves (the editor's upgrade, as U0's data has it). A plain float became a constant."""
    if isinstance(src, (int, float)) and not isinstance(src, bool):
        return constant_curve(src)
    if not isinstance(src, dict) or 'minScalar' in src:
        return src
    out = dict(src)
    state = src.get('minMaxState', 0)

    def first(c):
        return c['m_Curve'][0]['value'] if c.get('m_Curve') else 1.0

    if state == 3:  # two constants
        out['minScalar'] = src['scalar'] * first(src['minCurve'])
        out['scalar'] = src['scalar'] * first(src['maxCurve'])
        out['maxCurve'] = dict(EMPTY_CURVE)
        out['minCurve'] = dict(EMPTY_CURVE)
    elif state == 0:  # constant
        out['minScalar'] = src['scalar']
        out['maxCurve'] = dict(EMPTY_CURVE)
        out['minCurve'] = dict(EMPTY_CURVE)
    else:
        out['minScalar'] = src['scalar']
    return out


def multi_mode_parameter(src, n):
    """A float that became a MultiModeParameter (ShapeModule radius and arc, 2017.1)."""
    if isinstance(src, (int, float)) and not isinstance(src, bool):
        return {'value': float(src), 'mode': 0, 'spread': 0.0, 'speed': constant_curve(1.0)}
    return src


def keyframe(src, n):
    """2018.1 keyframes gained weights; an unweighted key's are 1/3, as the editor writes them."""
    if isinstance(src, dict) and 'inWeight' not in src and 'value' in src:
        w = src['value']
        third = {'x': 1 / 3, 'y': 1 / 3, 'z': 1 / 3, 'w': 1 / 3} if isinstance(w, dict) else 1 / 3
        if isinstance(w, dict) and 'w' not in w:
            third = {'x': 1 / 3, 'y': 1 / 3, 'z': 1 / 3}
        return dict(src, weightedMode=0, inWeight=third, outWeight=dict(third) if isinstance(third, dict) else third)
    return src


values.TYPE_RULES.update({'Keyframe': keyframe, 'ColorRGBA': color_rgba, 'MinMaxCurve': min_max_curve,
                          'MultiModeParameter': multi_mode_parameter})


# ---- objects ----------------------------------------------------------------------------------------------------

def game_object(ctx, v, o):
    comps = []
    for cid, ref in v['m_Component']:
        if ref['m_FileID'] == 0 and ref['m_PathID'] in ctx.dropped:
            ctx.note(f'GameObject: removed component {cid}')
            continue
        comps.append({'component': ref})
    v['m_Component'] = comps
    return v


def mono_script(ctx, v, o):
    v['m_AssemblyName'] = ASSEMBLY_RENAMES.get(v['m_AssemblyName'], v['m_AssemblyName'])
    return v


def texture2d(ctx, v, o):
    ts = v['m_TextureSettings']
    w = ts.pop('m_WrapMode')
    ts['m_WrapU'] = ts['m_WrapV'] = ts['m_WrapW'] = w
    return v


def rigidbody2d(ctx, v, o):
    v['m_BodyType'] = 1 if v.pop('m_IsKinematic') else 0  # 0 dynamic, 1 kinematic
    v['m_LinearDamping'] = v.pop('m_LinearDrag')
    v['m_AngularDamping'] = v.pop('m_AngularDrag')
    v['m_Simulated'] = True
    return v


def renderer(ctx, v, o):
    """Fields every 5.3 Renderer had that 6000.3 renamed."""
    if 'm_UseLightProbes' in v:
        v['m_LightProbeUsage'] = 1 if v.pop('m_UseLightProbes') else 0
    v['m_SortingLayer'] = ctx.sorting_layer_index(v.get('m_SortingLayerID', 0))
    return v


def sprite_renderer(ctx, v, o):
    renderer(ctx, v, o)
    v['m_WasSpriteAssigned'] = bool(v['m_Sprite']['m_PathID'])
    return v


def material(ctx, v, o):
    sp = v['m_SavedProperties']
    for key in ('m_TexEnvs', 'm_Floats', 'm_Colors'):
        sp[key] = [(k['name'], x) for k, x in sp[key]]
    v['m_ValidKeywords'] = v.pop('m_ShaderKeywords').split()
    v['m_InvalidKeywords'] = []
    return v


def time_manager(ctx, v, o):
    rate = 141120000  # Unity's ticks per second for RationalTime
    v['Fixed Timestep'] = {'m_Count': int(v['Fixed Timestep'] * rate),
                           'm_Rate': {'m_Denominator': 1, 'm_Numerator': rate}}
    return v


def build_settings(ctx, v, o):
    v['m_Version'] = '6000.3.23f1'
    v['m_GraphicsAPIs'] = [2]  # Direct3D 11
    return v


def audio_source(ctx, v, o):
    v['m_Resource'] = v.get('m_audioClip', pptr())
    return v


def light(ctx, v, o):
    # Mixed lights with nothing baked rendered in real time in 5.3; 6000.3 doesn't light with them (upgrade.md,
    # "lighting").
    if v.get('m_Lightmapping') == 1:
        v['m_Lightmapping'] = 4
        ctx.note('Light: Mixed -> Realtime')
    v['m_CookieSize2D'] = {'x': v.get('m_CookieSize', 10.0), 'y': v.get('m_CookieSize', 10.0)}
    # 2019.1's inner spot angle, as the editor sets it for an older light: the cone whose tangent is 46/64 of the
    # outer one's.
    v['m_InnerSpotAngle'] = math.degrees(2 * math.atan(math.tan(math.radians(v['m_SpotAngle'] / 2)) * 46 / 64))
    return v


def camera(ctx, v, o):
    """The first camera of a frame doesn't keep the last frame: "Don't Clear" becomes a black clear for a camera
    that draws first (the scene's lowest depth, the whole screen, to the screen). 5.3 started its intermediate
    texture from the last frame; 6000.3 leaves it undefined (upgrade.md, "cameras")."""
    r = v['m_NormalizedViewPortRect']
    full = (r['x'], r['y'], r['width'], r['height']) == (0, 0, 1, 1)
    if (v['m_ClearFlags'] == 4 and v['m_Depth'] == ctx.lowest_camera_depth() and full
            and not v['m_TargetTexture']['m_PathID']):
        v['m_ClearFlags'] = 2
        v['m_BackGroundColor'] = {'r': 0.0, 'g': 0.0, 'b': 0.0, 'a': 1.0}
        ctx.note('Camera: Don\'t Clear first camera cleared to black')
    return v


def lightmap_settings(ctx, v, o):
    v['m_Lightmaps'] = []
    v['m_LightProbes'] = pptr()
    v['m_LightingDataAsset'] = pptr()
    return v


def movie_texture(ctx, v, o):
    """A RenderTexture of the movie's size takes its place (upgrade.md, "movies"); Radical has no VideoPlayer."""
    ctx.note('MovieTexture -> RenderTexture')
    w, h = movie_size(bytes(v.get('m_MovieData', b'')))
    return {'__class__': 84, 'm_Name': v['m_Name'], 'm_Width': w, 'm_Height': h, 'm_AntiAliasing': 1,
            'm_MipCount': -1, 'm_ColorFormat': 8, 'm_GraphicsFormat': 8, 'm_DepthStencilFormat': 0,
            'm_DepthFormat': 0, 'm_Dimension': 2, 'm_VolumeDepth': 1, 'm_IsPowerOfTwo': False,
            'm_TextureSettings': {'m_FilterMode': 1, 'm_Aniso': 0, 'm_MipBias': 0.0, 'm_WrapU': 1, 'm_WrapV': 1,
                                  'm_WrapW': 1}}


def movie_size(ogg: bytes):
    """Width and height of the first Theora stream of an Ogg file (650x650 for both of MRB's)."""
    i = ogg.find(b'\x80theora')
    if i < 0:
        return 256, 256
    fmbw, fmbh = struct.unpack_from('>HH', ogg, i + 10)
    picw = int.from_bytes(ogg[i + 14:i + 17], 'big')
    pich = int.from_bytes(ogg[i + 17:i + 20], 'big')
    return (picw or fmbw * 16), (pich or fmbh * 16)


def sprite(ctx, v, o):
    """5.3's SpriteRenderData (a vertex list and 16-bit indices) as 6000.3's mesh form: positions in stream 0
    (channel 0, float3) and an all-zero UV stream (channel 4, float2), as the editor writes it for a sprite whose
    UVs come from uvTransform; the indices as bytes in one submesh. A 5.3 Sprite has no m_Pivot (5.4.2 added it):
    it is 0.5 + m_Offset / the rect's size."""
    rd = v['m_RD']
    verts = [(p['pos']['x'], p['pos']['y'], p['pos']['z']) for p in rd.pop('vertices')]
    indices = rd.pop('indices')
    n = len(verts)
    pos = b''.join(struct.pack('<3f', *p) for p in verts)
    pos += bytes((-len(pos)) % 16)
    data = pos + bytes(8 * n)
    channels = [{'stream': 0, 'offset': 0, 'format': 0, 'dimension': 0} for _ in range(14)]
    channels[0] = {'stream': 0, 'offset': 0, 'format': 0, 'dimension': 3}
    channels[4] = {'stream': 1, 'offset': 0, 'format': 0, 'dimension': 2}
    rd['m_VertexData'] = {'m_VertexCount': n, 'm_Channels': channels, 'm_DataSize': data}
    rd['m_IndexBuffer'] = struct.pack(f'<{len(indices)}H', *indices)
    rd['m_SubMeshes'] = [{'firstByte': 0, 'indexCount': len(indices), 'topology': 0, 'baseVertex': 0,
                          'firstVertex': 0, 'vertexCount': n}]
    r, off = v['m_Rect'], v['m_Offset']
    v['m_Pivot'] = {'x': 0.5 + off['x'] / r['width'] if r['width'] else 0.5,
                    'y': 0.5 + off['y'] / r['height'] if r['height'] else 0.5}
    return v


def animation_clip(ctx, v, o):
    """6000.3 counts a streamed clip's discrete (PPtr) curves apart from its continuous ones; 5.3's curveCount has
    both. The keys are the same bytes. Bindings: classID became typeID."""
    bindings = v['m_ClipBindingConstant']['genericBindings']
    discrete = 0
    for b in bindings:
        b['typeID'] = b.pop('classID')
        discrete += 1 if b['isPPtrCurve'] else 0
    streamed = v['m_MuscleClip']['m_Clip']['data']['m_StreamedClip']
    streamed['discreteCurveCount'] = discrete
    streamed['curveCount'] = streamed['curveCount'] - discrete
    v['m_HasGenericRootTransform'] = any(b['path'] == 0 and b['typeID'] == 4 and not b['isPPtrCurve']
                                         for b in bindings)
    return v


def animator_controller(ctx, v, o):
    """Synced layers: 5.3's motion sets were renamed to synchronized layers."""
    c = v['m_Controller']
    for layer in c['m_LayerArray']:
        d = layer['data']
        d['m_StateMachineSynchronizedLayerIndex'] = d.pop('m_StateMachineMotionSetIndex')
    for sm in c['m_StateMachineArray']:
        d = sm['data']
        d['m_SynchronizedLayerCount'] = d.pop('m_MotionSetCount')
    return v


def font(ctx, v, o):
    """m_Descent (new in 2018) is the font file's hhea descender at the font's size, as the importer reads it. A
    dynamic font's character spacing and padding are what the 6000.3 importer writes for one (0 and 1)."""
    data = bytes(v.get('m_FontData') or b'')
    if len(data) >= 12:
        try:
            tables = {}
            for i in range(struct.unpack_from('>H', data, 4)[0]):
                tag, _, off, _ = struct.unpack_from('>4sIII', data, 12 + 16 * i)
                tables[tag] = off
            upem = struct.unpack_from('>H', data, tables[b'head'] + 18)[0]
            descender = struct.unpack_from('>h', data, tables[b'hhea'] + 6)[0]
            v['m_Descent'] = descender * v['m_FontSize'] / upem
        except (KeyError, struct.error, ZeroDivisionError):
            ctx.note(f'Font: {v["m_Name"]}: no hhea descender')
        v['m_CharacterSpacing'], v['m_CharacterPadding'] = 0, 1
    return v


SHAPE_BOX = 5  # ParticleSystemShapeType.Box
MIN_LIFETIME = 1e-4  # the editor's floor for a particle's start lifetime
UV_LAST_FRAME = 0.9999  # float32 0.9998999834060669, as U0 has it


def procedural_53(v) -> bool:
    """Whether 5.3 could simulate this (local-space) system procedurally, and so cull it off screen."""
    def on(module):
        return bool(v.get(module, {}).get('enabled'))
    return not (on('SubModule') or on('CollisionModule') or on('ClampVelocityModule')
                or (on('ForceModule') and v['ForceModule'].get('randomizePerFrame')))




def particle_system(ctx, v, o):
    """The modules 5.3 -> 2017+ restructured, as the editor upgrades them (U0's data)."""
    v['simulationSpeed'] = v.pop('speed')
    v['autoRandomSeed'] = v['randomSeed'] == 0
    local = bool(v['moveWithTransform'])  # 5.3: true = local simulation space
    v['moveWithTransform'] = 0 if local else 1
    # 5.5 added these; the editor's upgrade keeps how 5.3 behaved. 5.3 culled a system off screen only when it could
    # simulate it procedurally: local space, and none of sub-emitters, collision, a force randomized per frame or a
    # velocity limit. Such a system gets Pause and Catch-up (1); any other always simulates (3). It inherits its
    # Rigidbody's velocity when local and its Transform's when world. U0's data: of 6 local systems, the 2 procedural
    # ones get 1, and the 3 with sub-emitters and 1 with a per-frame random force get 3; all 158 world ones get 3.
    v['cullingMode'] = 1 if local and procedural_53(v) else 3
    v['emitterVelocityMode'] = 1 if local else 0
    # Two constants with a 0 lower bound: the editor raises it to its floor (U0's data: 7 systems, 0 -> 0.0001).
    life = min_max_curve(v['InitialModule']['startLifetime'], None)
    if life.get('minMaxState') == 3:
        life['minScalar'] = max(life['minScalar'], MIN_LIFETIME)
    v['InitialModule']['startLifetime'] = life
    # The texture sheet's frame over time at 1.0 wraps to the first frame; the editor's upgrade sets it to 0.9999,
    # the value 5.x itself saved later (U0's data: 201 systems 1.0 -> 0.9999; 16 shipped with 0.9999 already).
    frames = min_max_curve(v['UVModule']['frameOverTime'], None)
    for key in ('scalar', 'minScalar'):
        if frames.get(key) == 1.0:
            frames[key] = UV_LAST_FRAME
    v['UVModule']['frameOverTime'] = frames
    e = v['EmissionModule']
    rate = e.pop('rate')
    if e.pop('m_Type') == 1:
        e['rateOverDistance'], e['rateOverTime'] = rate, constant_curve(0.0)
    else:
        e['rateOverTime'], e['rateOverDistance'] = rate, constant_curve(0.0)
    bursts = []
    for i in range(min(e['m_BurstCount'], 4)):
        lo, hi = e[f'cnt{i}'], e[f'cntmax{i}']
        count = constant_curve(lo) if lo == hi else dict(constant_curve(hi), minMaxState=3, minScalar=float(lo))
        bursts.append({'time': e[f'time{i}'], 'countCurve': count, 'cycleCount': 1, 'repeatInterval': 0.01,
                       'probability': 1.0})
    e['m_Bursts'] = bursts
    s = v['ShapeModule']
    # 2017.1 made the box size the shape's scale, which applies to every shape. 5.3 read boxX/Y/Z only for Box
    # (type 5) and kept stale values on the others (a cone with box 2 x 4), so the editor's upgrade carries the box
    # size over for Box only and gives the rest scale 1 (U0's data: 58 Box systems keep theirs, the 28 others whose
    # box wasn't 1 x 1 x 1 get 1).
    box = {'x': s.pop('boxX'), 'y': s.pop('boxY'), 'z': s.pop('boxZ')}
    s['m_Scale'] = box if s['type'] == SHAPE_BOX else {'x': 1.0, 'y': 1.0, 'z': 1.0}
    s['randomDirectionAmount'] = 1.0 if s.pop('randomDirection') else 0.0
    sub = v['SubModule']
    emitters = []
    for kind, names in ((0, ('subEmitterBirth', 'subEmitterBirth1')),
                        (1, ('subEmitterCollision', 'subEmitterCollision1')),
                        (2, ('subEmitterDeath', 'subEmitterDeath1'))):
        for name in names:
            ref = sub.pop(name)
            if ref['m_PathID']:
                emitters.append({'emitter': ref, 'type': kind, 'properties': 0, 'emitProbability': 1.0})
    sub['subEmitters'] = emitters or [{'emitter': pptr(), 'type': 0, 'properties': 0, 'emitProbability': 1.0}]
    c = v['CollisionModule']
    planes = [c.pop(f'plane{i}') for i in range(6)]
    c['m_Planes'] = [p for p in planes if p['m_PathID']]
    v['ExternalForcesModule']['multiplierCurve'] = v['ExternalForcesModule'].pop('multiplier')
    uv = v['UVModule']
    uv['rowMode'] = 1 if uv.pop('randomRow') else 0
    return v


def width_curve(start, end):
    key = lambda t, x: {'time': t, 'value': x, 'inSlope': 0.0, 'outSlope': 0.0, 'weightedMode': 0,  # noqa: E731
                        'inWeight': 1 / 3, 'outWeight': 1 / 3}
    return {'m_Curve': [key(0.0, start), key(1.0, end)], 'm_PreInfinity': 2, 'm_PostInfinity': 2,
            'm_RotationOrder': 4}


def gradient(colors):
    """Colour keys spread evenly over 0..1 (5.3's fixed lists of colours) as a Gradient."""
    g = {'m_Mode': 0, 'm_ColorSpace': -1, 'm_NumColorKeys': len(colors), 'm_NumAlphaKeys': len(colors)}
    for i in range(8):
        c = colors[i] if i < len(colors) else {'r': 0.0, 'g': 0.0, 'b': 0.0, 'a': 0.0}
        t = int(round(65535 * i / (len(colors) - 1))) if i < len(colors) and len(colors) > 1 else 0
        g[f'key{i}'] = c
        g[f'ctime{i}'] = t
        g[f'atime{i}'] = t
    return g


def line_renderer(ctx, v, o):
    """5.3's start/end widths and colours as 5.5's width curve and colour gradient."""
    renderer(ctx, v, o)
    p = v['m_Parameters']
    p['widthMultiplier'] = 1.0
    p['widthCurve'] = width_curve(p.pop('startWidth'), p.pop('endWidth'))
    p['colorGradient'] = gradient([color_rgba(p.pop('m_StartColor')), color_rgba(p.pop('m_EndColor'))])
    return v


def trail_renderer(ctx, v, o):
    renderer(ctx, v, o)
    cols = v.pop('m_Colors')
    v['m_Parameters'] = {'widthMultiplier': 1.0, 'widthCurve': width_curve(v.pop('m_StartWidth'), v.pop('m_EndWidth')),
                         'colorGradient': gradient([color_rgba(cols[f'm_Color[{i}]']) for i in range(5)])}
    return v


def shader(ctx, v, o):
    import shaderlab

    return shaderlab.convert(v, log=lambda m: ctx.note(f'Shader: {m}'))


RULES = {
    1: game_object,
    5: time_manager,
    20: camera,
    21: material,
    28: texture2d,
    48: shader,
    50: rigidbody2d,
    74: animation_clip,
    82: audio_source,
    91: animator_controller,
    96: trail_renderer,
    108: light,
    115: mono_script,
    120: line_renderer,
    128: font,
    141: build_settings,
    152: movie_texture,
    157: lightmap_settings,
    198: particle_system,
    199: renderer,
    212: sprite_renderer,
    213: sprite,
}


# ---- MonoBehaviours ---------------------------------------------------------------------------------------------

def script_key(ctx, raw):
    """'assembly:namespace.class' (5.3 names) of a MonoBehaviour's script, or None if it isn't one of the game's."""
    file_id, path_id = struct.unpack_from('<iq', raw, 16)
    if file_id == 0:
        here = ctx.file.name == 'globalgamemanagers.assets'
    else:
        ext = ctx.src.externals[file_id - 1].path if file_id - 1 < len(ctx.src.externals) else ''
        here = ext.endswith('globalgamemanagers.assets')
    s = ctx.scripts.get(path_id) if here else None
    return f'{s[0].removesuffix(".dll")}:{s[1]}.{s[2]}' if s else None


# Rules for script data a name match can't convert. None are needed: U2 runs the game's own uGUI, so only the
# UnityEvent layout (from the engine module) changes, and its new field takes its default.
SCRIPT_RULES = []


def monobehaviour(ctx, o, raw):
    """The script data, as Unity 6 lays it out for the retargeted assemblies (docs/converter.md, "MonoBehaviours").
    Copied while the class's layout is the same in both versions; otherwise read with the 5.3 layout, upgraded by
    SCRIPT_RULES and fitted to the 6000.3 layout with the class's defaults."""
    key = script_key(ctx, raw)
    sl = ctx.script_layouts
    if key is None or sl.same(key):
        return raw
    old, new = sl.old(key), sl.new(key)
    if old is None or new is None:
        ctx.note(f'MonoBehaviour: no layout for {key}, copied')
        return raw
    v = values.read(old, raw)
    for rule in SCRIPT_RULES:
        rule(v)
    missing = set()
    out = values.fit(v, new, ctx.defaults, key, missing=missing)
    for p in missing:
        ctx.missing[key][p] += 1
    ctx.note(f'MonoBehaviour converted: {key}')
    return values.write(out, new)


# ---- side files ---------------------------------------------------------------------------------------------------

def write_side_files(ctx, out_data: Path):
    pass
