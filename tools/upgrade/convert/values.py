"""Serialized values against type trees: read, fit one version's value to another version's layout, write.

A value is what UnityPy's read_typetree(as_dict=True) gives: a dict per class node keyed by the field's own name, a
list per vector, a (first, second) tuple per pair, bytes for TypelessData, Python numbers, bools and strings.

fit() is the generic part of the conversion. It walks the target layout and takes each field from the source value
by name; a field the source doesn't have gets its default (Defaults). Per-class rules run before it and do what a
name match can't (renames, changed meanings, new structures).
"""

import struct

from UnityPy.helpers.TypeTreeHelper import read_typetree
from UnityPy.streams import EndianBinaryReader

ALIGN = 0x4000

_PRIM = {
    'SInt8': 'b', 'UInt8': 'B', 'char': 'B', 'short': 'h', 'SInt16': 'h', 'unsigned short': 'H', 'UInt16': 'H',
    'int': 'i', 'SInt32': 'i', 'unsigned int': 'I', 'UInt32': 'I', 'Type*': 'I', 'long long': 'q', 'SInt64': 'q',
    'unsigned long long': 'Q', 'UInt64': 'Q', 'FileSize': 'Q', 'float': 'f', 'double': 'd', 'bool': '?',
}
_INT = {k for k, v in _PRIM.items() if v not in 'fd?'}


def read(node, raw: bytes):
    """The value of an object's bytes under node; raises if the layout doesn't consume them exactly."""
    return read_typetree(node, EndianBinaryReader(raw, endian='<'), as_dict=True, byte_size=len(raw))


def _aligned(n):
    return bool((n.m_MetaFlag or 0) & ALIGN)


def is_vector(n):
    return bool(n.m_Children) and n.m_Children[0].m_Type == 'Array'


def _pad(buf):
    buf += bytes((-len(buf)) % 4)


def write(value, node) -> bytes:
    buf = bytearray()
    _write(value, node, buf)
    return bytes(buf)


def _write(v, n, buf):
    t = n.m_Type
    fmt = _PRIM.get(t)
    if fmt:
        buf += struct.pack('<' + fmt, v)
    elif t == 'string':
        b = v.encode('utf-8') if isinstance(v, str) else bytes(v)
        buf += struct.pack('<i', len(b)) + b
        _pad(buf)
    elif t == 'TypelessData':
        b = bytes(v)
        buf += struct.pack('<i', len(b)) + b
    elif t == 'pair':
        _write(v[0], n.m_Children[0], buf)
        _write(v[1], n.m_Children[1], buf)
    elif is_vector(n):
        arr = n.m_Children[0]
        sub = arr.m_Children[1]
        buf += struct.pack('<i', len(v))
        sfmt = _PRIM.get(sub.m_Type)
        if sfmt and not sub.m_Children:
            if isinstance(v, (bytes, bytearray)):
                buf += v
            else:
                buf += struct.pack(f'<{len(v)}{sfmt}', *v)
            if _aligned(sub):
                _pad(buf)
        else:
            for x in v:
                _write(x, sub, buf)
        if _aligned(arr):
            _pad(buf)
    else:
        for c in n.m_Children:
            _write(v[c.m_Name], c, buf)
    if _aligned(n):
        _pad(buf)


class Defaults:
    """Values for fields the source version doesn't have, by class name and field path ('m_RD.m_SubMeshes').

    A path missing from the table gets the type's zero: 0, false, an empty string or vector, a struct of zeros.
    """

    def __init__(self, table=None):
        self.table = table or {}

    def get(self, cls, path, node):
        key = f'{cls}.{path}'
        if key in self.table:
            return _decode(self.table[key])
        return zero(node, self, cls, path)


def _decode(v):
    """A table value: JSON, with bytes as {"bytes": hex}; copied, since callers may change it."""
    if isinstance(v, dict):
        if len(v) == 1 and 'bytes' in v:
            return bytes.fromhex(v['bytes'])
        return {k: _decode(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_decode(x) for x in v]
    return v


def zero(n, defaults=None, cls='', path=''):
    t = n.m_Type
    if t in _PRIM:
        return 0.0 if _PRIM[t] in 'fd' else (False if t == 'bool' else 0)
    if t == 'string':
        return ''
    if t == 'TypelessData':
        return b''
    if is_vector(n):
        return []
    if t == 'pair':
        return (zero(n.m_Children[0]), zero(n.m_Children[1]))
    out = {}
    for c in n.m_Children:
        p = f'{path}.{c.m_Name}' if path else c.m_Name
        out[c.m_Name] = defaults.get(cls, p, c) if defaults else zero(c)
    return out


# Conversions by the target node's type, run before a value is fitted to a node of that type (whatever class it is
# in): {type name: function(source value, target node) -> source value}. migrate.py fills it.
TYPE_RULES = {}


def fit(src, n, defaults: Defaults, cls: str, path: str = '', missing=None):
    """src (a value of the old layout, or None) shaped to node n of the new layout.

    missing, if a set, collects the paths that took a default (for the stage's report)."""
    if src is None:
        if missing is not None and path:
            missing.add(path)
        return defaults.get(cls, path, n) if path else zero(n, defaults, cls, path)
    t = n.m_Type
    rule = TYPE_RULES.get(t)
    if rule is not None:
        src = rule(src, n)
    if (t in _PRIM or t == 'string') and isinstance(src, (dict, list, tuple)):
        if missing is not None:
            missing.add(path + ' (retyped)')
        return defaults.get(cls, path, n)
    if t in _PRIM:
        if t == 'bool':
            return bool(src)
        if t in _INT:
            return int(src)
        return float(src)
    if t in ('string', 'TypelessData'):
        return src
    if is_vector(n):
        sub = n.m_Children[0].m_Children[1]
        if not isinstance(src, (list, bytes, bytearray)):
            if missing is not None:
                missing.add(path + ' (retyped)')
            return defaults.get(cls, path, n)
        if isinstance(src, (bytes, bytearray)) or (sub.m_Type in _PRIM and not sub.m_Children):
            return src
        ep = f'{path}[]'
        return [fit(x, sub, defaults, cls, ep, missing) for x in src]
    if t == 'pair':
        a, b = n.m_Children
        return (fit(src[0], a, defaults, cls, f'{path}.first', missing),
                fit(src[1], b, defaults, cls, f'{path}.second', missing))
    if not isinstance(src, dict):
        # A field that changed type (a 5.3 float that became a curve, ...) without a rule: it takes the default,
        # and the report lists it under the missing fields, as a rule to write.
        if missing is not None:
            missing.add(path + ' (retyped)')
        return defaults.get(cls, path, n)
    out = {}
    for c in n.m_Children:
        p = f'{path}.{c.m_Name}' if path else c.m_Name
        out[c.m_Name] = fit(src.get(c.m_Name), c, defaults, cls, p, missing)
    return out
