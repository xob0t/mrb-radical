"""Unity SerializedFile: what the converter needs to read (through UnityPy) and to write (format 22, Unity 2022+).

Written fresh from the format as Unity's players read it. The writer emits a player-style file: no embedded type
trees, every engine class with its OldTypeHash (layouts.type_hash), so Radical reads it through its schema for the
target version, exactly as it reads an editor-built player.
"""

import struct
from dataclasses import dataclass, field

import UnityPy

FORMAT = 22
MONOBEHAVIOUR = 114


@dataclass
class Type:
    class_id: int
    script_type_index: int = -1
    script_id: bytes = bytes(16)
    old_type_hash: bytes = bytes(16)
    stripped: bool = False

    def key(self):
        return (self.class_id, self.script_type_index, self.script_id, self.old_type_hash, self.stripped)


@dataclass
class Object:
    path_id: int
    type_index: int
    data: bytes


@dataclass
class External:
    path: str
    guid: bytes = bytes(16)
    type: int = 0


@dataclass
class File:
    unity_version: str
    platform: int
    types: list = field(default_factory=list)
    objects: list = field(default_factory=list)
    scripts: list = field(default_factory=list)  # (file index, path id)
    externals: list = field(default_factory=list)
    user_information: str = ''

    def type_index(self, t: Type) -> int:
        """Index of t in the type table, adding it if new."""
        k = t.key()
        for i, x in enumerate(self.types):
            if x.key() == k:
                return i
        self.types.append(t)
        return len(self.types) - 1


def load(path):
    """The UnityPy SerializedFile of a data file."""
    env = UnityPy.load(str(path))
    for f in env.files.values():
        if hasattr(f, 'objects'):
            return f
    raise ValueError(f'{path}: not a serialized file')


def _cstr(s: str) -> bytes:
    return s.encode('utf-8') + b'\0'


def _align(buf: bytearray, n: int):
    buf += bytes((-len(buf)) % n)


def write(f: File) -> bytes:
    """The bytes of f as a little-endian format-22 SerializedFile."""
    meta = bytearray()
    meta += _cstr(f.unity_version)
    meta += struct.pack('<i', f.platform)
    meta += b'\0'  # no embedded type trees
    meta += struct.pack('<i', len(f.types))
    for t in f.types:
        meta += struct.pack('<iBh', t.class_id, 1 if t.stripped else 0, t.script_type_index)
        if t.class_id == MONOBEHAVIOUR:
            meta += t.script_id
        meta += t.old_type_hash

    objects = sorted(f.objects, key=lambda o: o.path_id)
    data = bytearray()
    table = bytearray()
    for o in objects:
        _align(data, 8)
        _align(table, 4)
        table += struct.pack('<qQIi', o.path_id, len(data), len(o.data), o.type_index)
        data += o.data
    meta += struct.pack('<i', len(objects))
    _align(meta, 4)
    meta += table

    meta += struct.pack('<i', len(f.scripts))
    for file_index, path_id in f.scripts:
        meta += struct.pack('<i', file_index)
        _align(meta, 4)
        meta += struct.pack('<q', path_id)

    meta += struct.pack('<i', len(f.externals))
    for e in f.externals:
        meta += _cstr('') + e.guid + struct.pack('<i', e.type) + _cstr(e.path)

    meta += struct.pack('<i', 0)  # ref types (SerializeReference): none in a 5.3 game
    meta += _cstr(f.user_information)

    header_size = 16 + 4 + 28
    data_offset = header_size + len(meta)
    data_offset += (-data_offset) % 16
    file_size = data_offset + len(data)
    out = bytearray()
    out += struct.pack('>IIII', 0, 0, FORMAT, 0)
    out += b'\0\0\0\0'  # little-endian, reserved
    out += struct.pack('>IQQQ', len(meta), file_size, data_offset, 0)
    out += meta
    _align(out, 16)
    assert len(out) == data_offset
    out += data
    return bytes(out)
