"""MonoBehaviour layouts: the trees `MrbUpgrade layouts` writes for the game's 5.3 assemblies and the retargeted
6000.3 ones (tools/upgrade/code/Layouts.cs), as type-tree nodes the value reader and writer take.

AnimationCurve and Gradient fields come as one placeholder node; they expand to the engine's own layout of the
struct for the version, taken from a class that has one (AudioSource's rolloffCustomCurve, ParticleSystem's
ColorModule gradient).
"""

import json
from functools import cache

from UnityPy.helpers.TypeTreeNode import TypeTreeNode

import layouts

ALIGN = 0x4000
# 5.3 assembly names -> the retargeted ones (upgrade.md, "code").
ASSEMBLY_RENAMES = {'Assembly-CSharp': 'MRB.Game', 'Assembly-CSharp-firstpass': 'MRB.Firstpass'}
# Where each version's AnimationCurve and Gradient layouts are found: (class id, path to a field of that type).
_STRUCT_SOURCES = {
    '@AnimationCurve': (82, ['rolloffCustomCurve']),
    '@Gradient': (198, ['ColorModule', 'gradient', 'maxGradient']),
}


@cache
def _struct_node(kind, version):
    cid, path = _STRUCT_SOURCES[kind]
    n = layouts.node(cid, version)
    for name in path:
        n = layouts.child(n, name)
    return n


def _clone(n, level, name=None, align=None):
    flag = n.m_MetaFlag or 0
    if align is not None:
        flag = (flag | ALIGN) if align else (flag & ~ALIGN)
    out = TypeTreeNode(m_Level=level, m_Type=n.m_Type, m_Name=name or n.m_Name, m_ByteSize=n.m_ByteSize,
                       m_Version=n.m_Version, m_MetaFlag=flag)
    out.m_Children = [_clone(c, level + 1) for c in n.m_Children]
    return out


def build(rows, version):
    """A type-tree root from Layouts.cs rows [[level, type, name, align], ...]."""
    root = None
    stack = []
    for level, typ, name, align in rows:
        if typ.startswith('@'):
            node = _clone(_struct_node(typ, version), level, name, align)
        else:
            node = TypeTreeNode(m_Level=level, m_Type=typ, m_Name=name, m_ByteSize=-1, m_Version=1,
                                m_MetaFlag=ALIGN if align else 0)
            node.m_Children = []
        while stack and stack[-1].m_Level >= level:
            stack.pop()
        if stack:
            stack[-1].m_Children.append(node)
        else:
            root = node
        stack.append(node)
    return root


def _shape(n):
    """A layout's shape for comparing two versions: PPtr targets don't matter, only the bytes."""
    t = 'PPtr' if n.m_Type.startswith('PPtr<') else n.m_Type
    return (t, n.m_Name, bool((n.m_MetaFlag or 0) & ALIGN), tuple(_shape(c) for c in n.m_Children))


class Layouts:
    """Both versions' script layouts, keyed 'assembly:namespace.class' (5.3 keys use the 5.3 assembly names)."""

    def __init__(self, old_json, new_json, renames):
        self.old_rows = json.loads(old_json)
        self.new_rows = json.loads(new_json)
        self.renames = renames  # 5.3 assembly name -> 6000.3's, without .dll
        self._old, self._new, self._same = {}, {}, {}

    def old_key(self, new_key):
        asm, rest = new_key.split(':', 1)
        back = {v: k for k, v in self.renames.items()}
        return f'{back.get(asm, asm)}:{rest}'

    def new_key(self, key):
        asm, rest = key.split(':', 1)
        return f'{self.renames.get(asm, asm)}:{rest}'

    def old(self, key):
        if key not in self._old:
            rows = self.old_rows.get(key)
            self._old[key] = build(rows, '5.3.6p5') if rows else None
        return self._old[key]

    def new(self, key):
        nk = self.new_key(key)
        if nk not in self._new:
            rows = self.new_rows.get(nk)
            self._new[nk] = build(rows, '6000.3.23f1') if rows else None
        return self._new[nk]

    def same(self, key):
        """Whether the class's data is laid out alike in both versions (then it is copied as it is)."""
        if key not in self._same:
            a, b = self.old(key), self.new(key)
            self._same[key] = a is not None and b is not None and _shape(a) == _shape(b)
        return self._same[key]
