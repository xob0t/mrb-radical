"""Synced animator layers: the per-state motions AssetRipper loses.

A synced layer reuses another layer's state machine and gives some of its states motions of its own (the layer's
m_Motions). AssetRipper 2.0.0 writes every synced layer's m_Motions empty. Six of the game's controllers have one:
the HUD avatar (Avatar: the "Hurt" faces, HurtSergei...), LifeGauge (IdlePoisoned, CriticalPoisoned) and the four
playable characters (Sergei, Ivan, Natasha, Boris). Without the motions, those overrides play nothing and the clips
and sprites they use aren't even built (60 objects missing from the Unity 6 build).

The game's compiled controllers keep them: each state constant lists a blend tree per motion set
(m_BlendTreeConstantIndexArray; -1 for none), and the leaves name clips by index into m_AnimationClips. The rule reads
them with UnityPy, finds each state in the export by name (the state constant's m_NameID is the CRC32 of the name),
and writes the layer's m_Motions:
- a single clip: a reference to the exported .anim of that clip;
- a blend tree: a copy of the base state's exported BlendTree, with its children's clips replaced by the override's,
  after checking that the two trees have the same shape (blend type, parameters, child count).
"""

import re
import zlib

import paths
from common import log
from rules.unityyaml import documents

ANIM_FILE_ID = 7400000


def game_controllers():
    """{name: [(controller typetree, {clip path ID: (clip name, sprite names it shows)})]} for controllers with a
    synced layer."""
    import UnityPy

    data = paths.game_data()
    found = {}
    for f in [data / 'resources.assets', *sorted(data.glob('sharedassets*.assets'))]:
        env = UnityPy.load(str(f))
        names = None
        for obj in env.objects:
            if obj.type.name != 'AnimatorController':
                continue
            t = obj.read_typetree()
            if not any(l['data']['m_StateMachineMotionSetIndex'] > 0 for l in t['m_Controller']['m_LayerArray']):
                continue
            if names is None:
                sprites = {o.path_id: o.peek_name() for o in env.objects if o.type.name == 'Sprite'}
                names = {}
                for o in env.objects:
                    if o.type.name == 'AnimationClip':
                        c = o.read_typetree()
                        shown = {sprites.get(r['m_PathID']) for r in c.get('m_ClipBindingConstant', {}).get('pptrCurveMapping', [])}
                        names[o.path_id] = (c['m_Name'], frozenset(shown - {None}))
            found.setdefault(t['m_Name'], []).append((t, names))
    return found


def apply(ctx):
    games = game_controllers()
    anims = {}
    sprite_names = _exported_sprite_names(ctx)
    for p in ctx.exported.joinpath('Assets').rglob('*.anim'):
        guid = re.search(r'^guid: (\w+)', (p.parent / (p.name + '.meta')).read_text(encoding='utf-8'), re.M).group(1)
        text = p.read_text(encoding='utf-8')
        name = re.search(r'^  m_Name: (.*)$', text, re.M).group(1)
        shown = frozenset(sprite_names.get((m.group(2), m.group(1)))
                          for m in re.finditer(r'value: \{fileID: (-?\d+), guid: (\w+), type: 3\}', text)) - {None}
        anims.setdefault(name, []).append((guid, shown))
    total = trees = 0
    for name, entries in sorted(games.items()):
        files = [p for p in ctx.exported.joinpath('Assets').rglob(f'{name}.controller')]
        if len(files) != 1:
            raise SystemExit(f'animators: {len(files)} exported controllers named {name}')
        rel = files[0].relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        t, clip_names = entries[0]
        motions, new_docs, n_trees = _overrides(name, text, t, clip_names, anims)
        layers = list(re.finditer(r'^  - serializedVersion: \d+\n    m_Name: (.*)\n(?:    .*\n)*?    m_Motions: \[\]\n', text, re.M))
        synced = [m for m in layers if re.search(r'^    m_SyncedLayerIndex: (\d+)', text[m.start():m.end() + 400], re.M)
                  and int(re.search(r'^    m_SyncedLayerIndex: (-?\d+)', text[m.start():], re.M).group(1)) >= 0]
        if len(synced) != len(motions):
            raise SystemExit(f'animators: {name}: {len(synced)} synced layers with empty motions, {len(motions)} in the game')
        for m, pairs in sorted(zip(synced, motions), key=lambda x: -x[0].start()):
            block = '    m_Motions:\n' + ''.join(f'    - m_State: {{fileID: {s}}}\n      m_Motion: {mo}\n' for s, mo in pairs)
            seg = m.group(0).replace('    m_Motions: []\n', block)
            text = text[:m.start()] + seg + text[m.end():]
            total += len(pairs)
        text = text.rstrip('\n') + '\n' + ''.join(new_docs)
        trees += n_trees
        ctx.overlay[rel] = text
    log(f'  animators: {len(games)} controllers with synced layers, {total} state motions restored ({trees} blend trees)')


def _overrides(name, text, t, clip_names, anims):
    tos = dict(t['m_TOS'])
    docs = documents(text)
    states = {}
    for cls, fid, s, e in docs:
        if cls == 1102:
            body = text[s:e]
            states[re.search(r'^  m_Name: (.*)$', body, re.M).group(1)] = (fid, body)
    trees = {fid: text[s:e] for cls, fid, s, e in docs if cls == 206}
    used = {int(fid) for _, fid, _, _ in docs}
    clips = [c['m_PathID'] for c in t['m_AnimationClips']]

    def clip_ref(clip_id):
        # Same-named clips (each character has an IdleHurt) are told apart by the sprites they show.
        cname, shown = clip_names[clips[clip_id]]
        found = anims.get(cname, [])
        if len(found) > 1:
            found = [f for f in found if f[1] == shown]
        if len(found) != 1:
            raise SystemExit(f'animators: {name}: clip {cname} matches {len(found)} exported files')
        return f'{{fileID: {ANIM_FILE_ID}, guid: {found[0][0]}, type: 2}}'

    result, new_docs, n_trees = [], [], 0
    sm_of_layer = [(l['data']['m_StateMachineIndex'], l['data']['m_StateMachineMotionSetIndex'])
                   for l in t['m_Controller']['m_LayerArray']]
    for sm_index, motion_set in sm_of_layer:
        if motion_set == 0:
            continue
        pairs = []
        sm = t['m_Controller']['m_StateMachineArray'][sm_index]['data']
        for st in sm['m_StateConstantArray']:
            s = st['data']
            idx = s['m_BlendTreeConstantIndexArray']
            if len(idx) <= motion_set or idx[motion_set] < 0:
                continue
            state_name = tos[s['m_NameID']]
            if zlib.crc32(state_name.encode()) != s['m_NameID'] or state_name not in states:
                raise SystemExit(f'animators: {name}: state {state_name} not found in the export')
            state_id, state_body = states[state_name]
            nodes = s['m_BlendTreeConstantArray'][idx[motion_set]]['data']['m_NodeArray']
            if len(nodes) == 1 and not nodes[0]['data']['m_ChildIndices']:
                pairs.append((state_id, clip_ref(nodes[0]['data']['m_ClipID'])))
                continue
            # A blend tree: the base state's exported tree, with the override's clips.
            base = re.search(r'^  m_Motion: \{fileID: (-?\d+)\}', state_body, re.M)
            if not base or base.group(1) not in trees:
                raise SystemExit(f'animators: {name}: {state_name} overrides a blend tree but its base motion is not one')
            tree = trees[base.group(1)]
            root = nodes[0]['data']
            leaves = [nodes[i]['data']['m_ClipID'] for i in root['m_ChildIndices']]
            children = list(re.finditer(r'^    m_Motion: \{[^}]*\}$', tree, re.M))
            base_root = _base_root(t, sm, s)
            if len(children) != len(leaves) or base_root['m_BlendType'] != root['m_BlendType'] or \
                    base_root['m_BlendEventID'] != root['m_BlendEventID'] or \
                    base_root['m_BlendDirectData']['data']['m_ChildBlendEventIDArray'] != root['m_BlendDirectData']['data']['m_ChildBlendEventIDArray'] or \
                    base_root['m_Blend1dData']['data']['m_ChildThresholdArray'] != root['m_Blend1dData']['data']['m_ChildThresholdArray']:
                raise SystemExit(f'animators: {name}: {state_name}: the override tree differs in shape from the base tree')
            new_id = max(used) + 1
            used.add(new_id)
            copy = tree
            for m, leaf in sorted(zip(children, leaves), key=lambda x: -x[0].start()):
                copy = copy[:m.start()] + f'    m_Motion: {clip_ref(leaf)}' + copy[m.end():]
            copy = re.sub(r'^--- !u!206 &-?\d+', f'--- !u!206 &{new_id}', copy, count=1, flags=re.M)
            new_docs.append(copy if copy.endswith('\n') else copy + '\n')
            pairs.append((state_id, f'{{fileID: {new_id}}}'))
            n_trees += 1
        result.append(pairs)
    return result, new_docs, n_trees


def _exported_sprite_names(ctx):
    """{(texture GUID, file ID): sprite name} from the exported textures' importer settings (5.3 form)."""
    out = {}
    for meta in ctx.exported.joinpath('Assets').rglob('*.png.meta'):
        text = meta.read_text(encoding='utf-8')
        guid = re.search(r'^guid: (\w+)', text, re.M).group(1)
        out[(guid, '21300000')] = meta.name[:-len('.png.meta')]
        block = re.search(r'^  fileIDToRecycleName:\n((?:    .*\n)+)', text, re.M)
        if block:
            for fid, nm in re.findall(r'^    (-?\d+): (.*)$', block.group(1), re.M):
                out[(guid, fid)] = nm
    return out


def _base_root(t, sm, s):
    return s['m_BlendTreeConstantArray'][s['m_BlendTreeConstantIndexArray'][0]]['data']['m_NodeArray'][0]['data']
