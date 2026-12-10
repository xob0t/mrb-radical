"""Class layouts (release type trees) per Unity version, from the TPK type-tree package that ships inside UnityPy.

Player builds strip the type trees of engine classes, so both sides of the conversion take them from the TPK: the
game's 5.3.6p5 layouts to read, 6000.3.23f1's to write. Radical's own schemas (tools/typetrees/gen_schema.py) come
from the same package.
"""

import struct
from functools import cache

from UnityPy.helpers.Tpk import get_typetree_node
from UnityPy.helpers.UnityVersion import UnityVersion

from md4 import md4

ALIGN = 0x4000


@cache
def _version(v: str) -> UnityVersion:
    return UnityVersion.from_str(v)


@cache
def node(class_id: int, version: str):
    """The release type tree root of class_id in Unity version, or None if the TPK has no layout for it."""
    try:
        return get_typetree_node(class_id, _version(version))
    except (ValueError, KeyError, IndexError):
        return None


def traverse(n):
    yield n
    for c in n.m_Children:
        yield from traverse(c)


@cache
def type_hash(class_id: int, version: str) -> bytes:
    """Unity's OldTypeHash of a class layout: MD4 over the tree's nodes in pre-order (type, name, byte size, whether
    it is an Array, version, align flag). Radical compares it with its schema's (runtime/serialize/typetree.cpp)."""
    n = node(class_id, version)
    if n is None:
        return bytes(16)
    buf = bytearray()
    for x in traverse(n):
        buf += x.m_Type.encode() + x.m_Name.encode()
        buf += struct.pack('<iiii', x.m_ByteSize, 1 if x.m_Type == 'Array' else 0, x.m_Version, (x.m_MetaFlag or 0) & ALIGN)
    return md4(bytes(buf))


def child(n, name):
    for c in n.m_Children:
        if c.m_Name == name:
            return c
    return None
