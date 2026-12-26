"""Pure-Python ECMA-335 CLI metadata reader and Unity MonoBehaviour layout generator.

Replaces pre-baked encrypted `layouts-5.3.json` / `layouts-6000.3.json` in the browser VPK builder by reading
the player's own shipped Unity 5.3 `Managed/*.dll` assemblies directly (stdlib-only, Pyodide-safe).

Mirrors `tools/upgrade/code/Layouts.cs` for both Unity 5.3 (`unity6=False`) and Unity 6000.3 (`unity6=True`,
including U2's assembly renames, `UnityEngine.Events.PersistentCall.m_TargetAssemblyTypeName`, enum underlying
types, and generic `[Serializable]` types).
"""

import struct
from pathlib import Path

MAX_DEPTH = 7

# ECMA-335 II.23.1.15 TypeAttributes
TD_INTERFACE = 0x00000020
TD_ABSTRACT = 0x00000080
TD_SEALED = 0x00000100
TD_SERIALIZABLE = 0x00002000
TD_VISIBILITY_MASK = 0x00000007

# ECMA-335 II.23.1.5 FieldAttributes
FD_ACCESS_MASK = 0x0007
FD_PUBLIC = 0x0006
FD_STATIC = 0x0010
FD_INIT_ONLY = 0x0020
FD_LITERAL = 0x0040
FD_NOT_SERIALIZED = 0x0080

# ECMA-335 II.23.1.16 Element types
ET_VOID = 0x01
ET_BOOLEAN = 0x02
ET_CHAR = 0x03
ET_I1 = 0x04
ET_U1 = 0x05
ET_I2 = 0x06
ET_U2 = 0x07
ET_I4 = 0x08
ET_U4 = 0x09
ET_I8 = 0x0A
ET_U8 = 0x0B
ET_R4 = 0x0C
ET_R8 = 0x0D
ET_STRING = 0x0E
ET_PTR = 0x0F
ET_BYREF = 0x10
ET_VALUETYPE = 0x11
ET_CLASS = 0x12
ET_VAR = 0x13
ET_ARRAY = 0x14
ET_GENERICINST = 0x15
ET_TYPEDBYREF = 0x16
ET_I = 0x18
ET_U = 0x19
ET_FNPTR = 0x1B
ET_OBJECT = 0x1C
ET_SZARRAY = 0x1D
ET_MVAR = 0x1E
ET_CMOD_REQD = 0x1F
ET_CMOD_OPT = 0x20
ET_PINNED = 0x45

PRIMS = {
    "System.Boolean": "bool",
    "System.Byte": "UInt8",
    "System.SByte": "SInt8",
    "System.Char": "char",
    "System.Int16": "SInt16",
    "System.UInt16": "UInt16",
    "System.Int32": "int",
    "System.UInt32": "unsigned int",
    "System.Int64": "SInt64",
    "System.UInt64": "UInt64",
    "System.Single": "float",
    "System.Double": "double",
}

ET_TO_PRIM = {
    ET_BOOLEAN: "System.Boolean",
    ET_CHAR: "System.Char",
    ET_I1: "System.SByte",
    ET_U1: "System.Byte",
    ET_I2: "System.Int16",
    ET_U2: "System.UInt16",
    ET_I4: "System.Int32",
    ET_U4: "System.UInt32",
    ET_I8: "System.Int64",
    ET_U8: "System.UInt64",
    ET_R4: "System.Single",
    ET_R8: "System.Double",
    ET_STRING: "System.String",
    ET_OBJECT: "System.Object",
}

BUILTINS = {
    "UnityEngine.Vector2": ("Vector2f", ("x", "y"), "float"),
    "UnityEngine.Vector3": ("Vector3f", ("x", "y", "z"), "float"),
    "UnityEngine.Vector4": ("Vector4f", ("x", "y", "z", "w"), "float"),
    "UnityEngine.Quaternion": ("Quaternionf", ("x", "y", "z", "w"), "float"),
    "UnityEngine.Color": ("ColorRGBA", ("r", "g", "b", "a"), "float"),
    "UnityEngine.Color32": ("ColorRGBA", ("rgba",), "unsigned int"),
    "UnityEngine.Rect": ("Rectf", ("x", "y", "width", "height"), "float"),
    "UnityEngine.LayerMask": ("BitField", ("m_Bits",), "unsigned int"),
    "UnityEngine.Vector2Int": ("int2_storage", ("x", "y"), "int"),
    "UnityEngine.Vector3Int": ("int3_storage", ("x", "y", "z"), "int"),
    "UnityEngine.RectOffset": ("RectOffset", ("m_Left", "m_Right", "m_Top", "m_Bottom"), "int"),
    "UnityEngine.Matrix4x4": ("Matrix4x4f", tuple(f"e{i % 4}{i // 4}" for i in range(16)), "float"),
}

# Tables and their coded-index target tables (ECMA-335 II.24.2.6).
_CODED = {
    "TypeDefOrRef": (2, (0x02, 0x01, 0x1B)),
    "HasConstant": (2, (0x04, 0x08, 0x17)),
    "HasCustomAttribute": (
        5,
        (0x06, 0x04, 0x01, 0x02, 0x08, 0x09, 0x0A, 0x00, 0x0E, 0x17, 0x14, 0x11, 0x1A, 0x1B, 0x20, 0x23, 0x26, 0x27, 0x28, 0x2A, 0x2C, 0x2B),
    ),
    "HasFieldMarshal": (1, (0x04, 0x08)),
    "HasDeclSecurity": (2, (0x02, 0x06, 0x20)),
    "MemberRefParent": (3, (0x02, 0x01, 0x1A, 0x06, 0x1B)),
    "HasSemantics": (1, (0x14, 0x17)),
    "MethodDefOrRef": (1, (0x06, 0x0A)),
    "MemberForwarded": (1, (0x04, 0x06)),
    "Implementation": (2, (0x26, 0x23, 0x27)),
    "CustomAttributeType": (3, (-1, -1, 0x06, 0x0A, -1)),
    "ResolutionScope": (2, (0x00, 0x1A, 0x23, 0x01)),
    "TypeOrMethodDef": (1, (0x02, 0x06)),
}

# Column schemas for every ECMA-335 table 0x00..0x2C (only used to compute row byte sizes & parse needed tables).
_TABLE_SCHEMAS = {
    0x00: ("u2", "str", "guid", "guid", "guid"),                                # Module
    0x01: ("ResolutionScope", "str", "str"),                                    # TypeRef
    0x02: ("u4", "str", "str", "TypeDefOrRef", "tbl:4", "tbl:6"),               # TypeDef
    0x03: ("tbl:4",),                                                           # FieldPtr
    0x04: ("u2", "str", "blob"),                                                # Field
    0x05: ("tbl:6",),                                                           # MethodPtr
    0x06: ("u4", "u2", "u2", "str", "blob", "tbl:8"),                           # MethodDef
    0x07: ("tbl:8",),                                                           # ParamPtr
    0x08: ("u2", "u2", "str"),                                                  # Param
    0x09: ("tbl:2", "TypeDefOrRef"),                                            # InterfaceImpl
    0x0A: ("MemberRefParent", "str", "blob"),                                   # MemberRef
    0x0B: ("u2", "HasConstant", "blob"),                                        # Constant
    0x0C: ("HasCustomAttribute", "CustomAttributeType", "blob"),                # CustomAttribute
    0x0D: ("HasFieldMarshal", "blob"),                                          # FieldMarshal
    0x0E: ("u2", "HasDeclSecurity", "blob"),                                    # DeclSecurity
    0x0F: ("u2", "u4", "tbl:2"),                                                # ClassLayout
    0x10: ("u4", "tbl:4"),                                                      # FieldLayout
    0x11: ("blob",),                                                            # StandAloneSig
    0x12: ("tbl:2", "tbl:20"),                                                  # EventMap
    0x13: ("tbl:20",),                                                          # EventPtr
    0x14: ("u2", "str", "TypeDefOrRef"),                                        # Event
    0x15: ("tbl:2", "tbl:23"),                                                  # PropertyMap
    0x16: ("tbl:23",),                                                          # PropertyPtr
    0x17: ("u2", "str", "blob"),                                                # Property
    0x18: ("u2", "tbl:6", "HasSemantics"),                                      # MethodSemantics
    0x19: ("tbl:2", "MethodDefOrRef", "MethodDefOrRef"),                        # MethodImpl
    0x1A: ("str",),                                                             # ModuleRef
    0x1B: ("blob",),                                                            # TypeSpec
    0x1C: ("u2", "MemberForwarded", "str", "tbl:26"),                           # ImplMap
    0x1D: ("u4", "tbl:4"),                                                      # FieldRVA
    0x1E: ("u4", "u4"),                                                         # ENCLog
    0x1F: ("u4",),                                                              # ENCMap
    0x20: ("u4", "u2", "u2", "u2", "u2", "u4", "blob", "str", "str"),           # Assembly
    0x21: ("u4",),                                                              # AssemblyProcessor
    0x22: ("u4", "u4", "u4"),                                                   # AssemblyOS
    0x23: ("u2", "u2", "u2", "u2", "u4", "blob", "str", "str", "blob"),         # AssemblyRef
    0x24: ("u4", "tbl:35"),                                                     # AssemblyRefProcessor
    0x25: ("u4", "u4", "u4", "tbl:35"),                                         # AssemblyRefOS
    0x26: ("u4", "str", "blob"),                                                # File
    0x27: ("u4", "u4", "str", "str", "Implementation"),                         # ExportedType
    0x28: ("u4", "u4", "str", "Implementation"),                                # ManifestResource
    0x29: ("tbl:2", "tbl:2"),                                                   # NestedClass
    0x2A: ("u2", "u2", "TypeOrMethodDef", "str"),                               # GenericParam
    0x2B: ("MethodDefOrRef", "blob"),                                           # MethodSpec
    0x2C: ("tbl:42", "TypeDefOrRef"),                                           # GenericParamConstraint
}


def _read_compressed_uint(buf, pos):
    if pos >= len(buf):
        raise ValueError("truncated ECMA-335 compressed uint")
    b0 = buf[pos]
    if (b0 & 0x80) == 0:
        return b0, pos + 1
    if (b0 & 0xC0) == 0x80:
        if pos + 2 > len(buf):
            raise ValueError("truncated 2-byte ECMA-335 compressed uint")
        return ((b0 & 0x3F) << 8) | buf[pos + 1], pos + 2
    if (b0 & 0xE0) == 0xC0:
        if pos + 4 > len(buf):
            raise ValueError("truncated 4-byte ECMA-335 compressed uint")
        return ((b0 & 0x1F) << 24) | (buf[pos + 1] << 16) | (buf[pos + 2] << 8) | buf[pos + 3], pos + 4
    raise ValueError(f"reserved ECMA-335 compressed uint prefix 0x{b0:02x}")


class AssemblyMeta:
    """Minimal ECMA-335 PE/CLI metadata reader for extracting serialized MonoBehaviour field layouts."""

    def __init__(self, data: bytes):
        self.data = data
        meta_off, meta_size = self._find_metadata(data)
        self.meta = memoryview(data)[meta_off:meta_off + meta_size]
        if bytes(self.meta[:4]) != b"BSJB":
            raise ValueError("invalid CLI metadata signature (expected BSJB)")
        ver_len = struct.unpack_from("<I", self.meta, 12)[0]
        pos = 16 + ver_len
        pos = (pos + 3) & ~3
        _flags, n_streams = struct.unpack_from("<HH", self.meta, pos)
        pos += 4
        streams = {}
        for _ in range(n_streams):
            s_off, s_size = struct.unpack_from("<II", self.meta, pos)
            pos += 8
            end = pos
            while self.meta[end] != 0:
                end += 1
            name = bytes(self.meta[pos:end]).decode("ascii")
            pos = ((end + 1) + 3) & ~3
            streams[name] = self.meta[s_off:s_off + s_size]
        self.strings = bytes(streams["#Strings"])
        self.blob = bytes(streams["#Blob"])
        tbl = streams.get("#~")
        if tbl is None:
            if "#-" in streams:
                raise ValueError("uncompressed #- CLI metadata stream is not supported")
            raise ValueError("CLI metadata missing #~ stream")
        self._parse_tables(tbl)
        self.name = self._assembly_name()
        self._build_indices()

    @staticmethod
    def _find_metadata(data: bytes):
        if data[:2] != b"MZ":
            raise ValueError("not a PE file")
        pe_off = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe_off:pe_off + 4] != b"PE\x00\x00":
            raise ValueError("invalid PE signature")
        n_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
        opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
        opt_off = pe_off + 24
        magic = struct.unpack_from("<H", data, opt_off)[0]
        dd_off = opt_off + (96 if magic == 0x10B else 112)
        clr_rva, clr_size = struct.unpack_from("<II", data, dd_off + 14 * 8)
        if not clr_rva or not clr_size:
            raise ValueError("PE file has no CLR header")
        sec_off = opt_off + opt_size
        sections = []
        for i in range(n_sections):
            s = sec_off + i * 40
            vsize, vrva, rsize, rptr = struct.unpack_from("<IIII", data, s + 8)
            sections.append((vrva, max(vsize, rsize), rptr))

        def rva_to_off(rva):
            for vrva, span, rptr in sections:
                if vrva <= rva < vrva + span:
                    return rptr + (rva - vrva)
            raise ValueError(f"RVA 0x{rva:x} outside PE sections")

        clr_off = rva_to_off(clr_rva)
        meta_rva, meta_size = struct.unpack_from("<II", data, clr_off + 8)
        return rva_to_off(meta_rva), meta_size

    def _get_str(self, idx: int) -> str:
        end = self.strings.find(b"\x00", idx)
        return self.strings[idx:end].decode("utf-8", errors="replace")

    def _get_blob(self, idx: int) -> bytes:
        length, start = _read_compressed_uint(self.blob, idx)
        return self.blob[start:start + length]

    def _parse_tables(self, tbl):
        heap_sizes = tbl[6]
        str_sz = 4 if (heap_sizes & 1) else 2
        guid_sz = 4 if (heap_sizes & 2) else 2
        blob_sz = 4 if (heap_sizes & 4) else 2
        valid = struct.unpack_from("<Q", tbl, 8)[0]
        pos = 24
        counts = {}
        for tid in range(64):
            if (valid >> tid) & 1:
                counts[tid] = struct.unpack_from("<I", tbl, pos)[0]
                pos += 4

        def col_size(col):
            if col == "u2":
                return 2
            if col == "u4":
                return 4
            if col == "str":
                return str_sz
            if col == "guid":
                return guid_sz
            if col == "blob":
                return blob_sz
            if col.startswith("tbl:"):
                t = int(col[4:])
                return 4 if counts.get(t, 0) >= 0x10000 else 2
            bits, targets = _CODED[col]
            max_rows = max((counts.get(t, 0) for t in targets if t >= 0), default=0)
            return 4 if max_rows >= (1 << (16 - bits)) else 2

        needed = {0x01, 0x02, 0x04, 0x06, 0x0A, 0x0C, 0x1B, 0x20, 0x23, 0x29, 0x2A}
        self.tables = {}
        for tid in range(64):
            n = counts.get(tid, 0)
            if not n:
                self.tables[tid] = []
                continue
            schema = _TABLE_SCHEMAS[tid]
            sizes = [col_size(c) for c in schema]
            row_sz = sum(sizes)
            if tid not in needed:
                pos += n * row_sz
                self.tables[tid] = []
                continue
            fmt = "<" + "".join("H" if s == 2 else "I" for s in sizes)
            st = struct.Struct(fmt)
            rows = [None]  # 1-indexed
            for _ in range(n):
                rows.append(st.unpack_from(tbl, pos))
                pos += row_sz
            self.tables[tid] = rows

    def _assembly_name(self) -> str:
        rows = self.tables[0x20]
        return self._get_str(rows[1][7]) if len(rows) > 1 else ""

    def _build_indices(self):
        # AssemblyRef names (1-indexed)
        self.asm_refs = [None] + [self._get_str(r[6]) for r in self.tables[0x23][1:]]

        # NestedClass: nested_td -> enclosing_td
        self.enclosing = {}
        for nested, encl in self.tables[0x29][1:]:
            self.enclosing[nested] = encl

        # GenericParam count per TypeDef
        self.td_has_gparams = set()
        for _num, _flags, owner, _name in self.tables[0x2A][1:]:
            if (owner & 1) == 0:  # TypeDef
                self.td_has_gparams.add(owner >> 1)

        # Field custom attributes: only need UnityEngine.SerializeField
        # CustomAttributeType coded index: tag 2 = MethodDef (0x06), tag 3 = MemberRef (0x0A)
        # HasCustomAttribute coded index: tag 1 = Field (0x04)
        self.serialize_fields = set()
        for parent, ca_type, _val in self.tables[0x0C][1:]:
            if (parent & 0x1F) != 1:  # not Field
                continue
            tag = ca_type & 7
            idx = ca_type >> 3
            attr_full = None
            if tag == 3 and 1 <= idx < len(self.tables[0x0A]):  # MemberRef
                mr_class, _mr_name, _mr_sig = self.tables[0x0A][idx]
                attr_full = self._member_ref_parent_fullname(mr_class)
            elif tag == 2:  # MethodDef in same assembly
                td = self._method_owner(idx)
                if td:
                    attr_full = self.typedef_fullname(td)
            if attr_full == "UnityEngine.SerializeField":
                self.serialize_fields.add(parent >> 5)

        # Map full name -> td index for fast resolution
        self.by_fullname = {}
        for td in range(1, len(self.tables[0x02])):
            self.by_fullname[self.typedef_fullname(td)] = td

    def _method_owner(self, md_idx: int):
        tds = self.tables[0x02]
        lo, hi = 1, len(tds) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            start = tds[mid][5]
            end = tds[mid + 1][5] if mid + 1 < len(tds) else len(self.tables[0x06])
            if md_idx < start:
                hi = mid - 1
            elif md_idx >= end:
                lo = mid + 1
            else:
                return mid
        return None

    def _member_ref_parent_fullname(self, coded: int):
        tag = coded & 7
        idx = coded >> 3
        if tag == 0:  # TypeDef
            return self.typedef_fullname(idx)
        if tag == 1:  # TypeRef
            return self.typeref_fullname(idx)
        return None

    def typedef_name_ns(self, td: int):
        _flags, name_i, ns_i, _ext, _fl, _ml = self.tables[0x02][td]
        return self._get_str(ns_i), self._get_str(name_i)

    def typedef_fullname(self, td: int) -> str:
        ns, name = self.typedef_name_ns(td)
        encl = self.enclosing.get(td)
        if encl:
            return f"{self.typedef_fullname(encl)}/{name}"
        return f"{ns}.{name}" if ns else name

    def typeref_fullname(self, tr: int) -> str:
        scope, name_i, ns_i = self.tables[0x01][tr]
        name = self._get_str(name_i)
        ns = self._get_str(ns_i)
        if (scope & 3) == 3:  # nested TypeRef
            return f"{self.typeref_fullname(scope >> 2)}/{name}"
        return f"{ns}.{name}" if ns else name

    def typeref_asm_name(self, tr: int):
        scope, _name_i, _ns_i = self.tables[0x01][tr]
        tag = scope & 3
        idx = scope >> 2
        if tag == 3:
            return self.typeref_asm_name(idx)
        if tag == 2 and 1 <= idx < len(self.asm_refs):
            return self.asm_refs[idx]
        return None

    def typedef_fields(self, td: int):
        tds = self.tables[0x02]
        start = tds[td][4]
        end = tds[td + 1][4] if td + 1 < len(tds) else len(self.tables[0x04])
        out = []
        for fi in range(start, end):
            flags, name_i, sig_i = self.tables[0x04][fi]
            out.append((fi, flags, self._get_str(name_i), self._get_blob(sig_i)))
        return out


class Resolver:
    """Loads Managed/*.dll files lazily from a directory and resolves TypeDefOrRef tokens."""

    def __init__(self, managed_dir: Path):
        self.managed_dir = Path(managed_dir)
        self.by_name = {}
        self._files = {}
        for p in sorted(self.managed_dir.glob("*.dll")):
            self._files[p.stem.lower()] = p

    def load(self, name_or_path) -> AssemblyMeta | None:
        if isinstance(name_or_path, Path):
            key = name_or_path.stem.lower()
            if key not in self.by_name:
                self.by_name[key] = AssemblyMeta(name_or_path.read_bytes())
            return self.by_name[key]
        key = name_or_path.lower()
        if key in self.by_name:
            return self.by_name[key]
        p = self._files.get(key)
        if p is None:
            self.by_name[key] = None
            return None
        meta = AssemblyMeta(p.read_bytes())
        self.by_name[key] = meta
        return meta

    def resolve_td_or_ref(self, asm: AssemblyMeta, coded: int):
        """Returns (target_asm, td) or None."""
        if not coded:
            return None
        tag = coded & 3
        idx = coded >> 2
        if tag == 0:  # TypeDef
            return (asm, idx) if 1 <= idx < len(asm.tables[0x02]) else None
        if tag == 1:  # TypeRef
            if not (1 <= idx < len(asm.tables[0x01])):
                return None
            full = asm.typeref_fullname(idx)
            target_asm_name = asm.typeref_asm_name(idx)
            if target_asm_name:
                t_asm = self.load(target_asm_name)
                if t_asm is not None:
                    td = t_asm.by_fullname.get(full)
                    if td:
                        return (t_asm, td)
            # Fallback: search loaded/available assemblies (handles Unity 5.3 -> modularized refs)
            for candidate in ("UnityEngine", "mscorlib", "System", "System.Core"):
                t_asm = self.load(candidate)
                if t_asm is not None:
                    td = t_asm.by_fullname.get(full)
                    if td:
                        return (t_asm, td)
            return None
        if tag == 2:  # TypeSpec (generic base class, etc.)
            if not (1 <= idx < len(asm.tables[0x1B])):
                return None
            blob = asm._get_blob(asm.tables[0x1B][idx][0])
            tref, _ = _parse_type_sig(asm, blob, 0)
            if tref and tref[0] == "generic":
                return self.resolve_td_or_ref(tref[1], tref[2])
            if tref and tref[0] == "ref":
                return self.resolve_td_or_ref(tref[1], tref[2])
            return None
        return None


def _parse_type_sig(asm: AssemblyMeta, blob: bytes, pos: int):
    """Parses one ECMA-335 Type signature into a tagged tuple."""
    while pos < len(blob) and blob[pos] in (ET_CMOD_REQD, ET_CMOD_OPT, ET_PINNED):
        code = blob[pos]
        pos += 1
        if code in (ET_CMOD_REQD, ET_CMOD_OPT):
            _, pos = _read_compressed_uint(blob, pos)
    if pos >= len(blob):
        return None, pos
    et = blob[pos]
    pos += 1
    if et in ET_TO_PRIM:
        return ("prim", ET_TO_PRIM[et]), pos
    if et in (ET_CLASS, ET_VALUETYPE):
        coded, pos = _read_compressed_uint(blob, pos)
        return ("ref", asm, coded), pos
    if et == ET_SZARRAY:
        elem, pos = _parse_type_sig(asm, blob, pos)
        return ("array", elem), pos
    if et == ET_ARRAY:
        elem, pos = _parse_type_sig(asm, blob, pos)
        _rank, pos = _read_compressed_uint(blob, pos)
        num_sizes, pos = _read_compressed_uint(blob, pos)
        for _ in range(num_sizes):
            _, pos = _read_compressed_uint(blob, pos)
        num_lo, pos = _read_compressed_uint(blob, pos)
        for _ in range(num_lo):
            _, pos = _read_compressed_uint(blob, pos)
        return ("array", elem), pos
    if et == ET_GENERICINST:
        _kind = blob[pos]
        pos += 1
        coded, pos = _read_compressed_uint(blob, pos)
        argc, pos = _read_compressed_uint(blob, pos)
        args = []
        for _ in range(argc):
            arg, pos = _parse_type_sig(asm, blob, pos)
            args.append(arg)
        return ("generic", asm, coded, tuple(args)), pos
    if et == ET_VAR:
        idx, pos = _read_compressed_uint(blob, pos)
        return ("var", idx), pos
    if et == ET_MVAR:
        idx, pos = _read_compressed_uint(blob, pos)
        return ("mvar", idx), pos
    if et in (ET_PTR, ET_BYREF):
        _, pos = _parse_type_sig(asm, blob, pos)
        return ("other",), pos
    return ("other",), pos


def _parse_field_sig(asm: AssemblyMeta, blob: bytes):
    if not blob or blob[0] != 0x06:  # FIELD calling convention
        return None
    tref, _ = _parse_type_sig(asm, blob, 1)
    return tref


def _type_fullname(tref) -> str:
    if not tref:
        return ""
    kind = tref[0]
    if kind == "prim":
        return tref[1]
    if kind == "ref":
        _, asm, coded = tref
        tag, idx = coded & 3, coded >> 2
        if tag == 0:
            return asm.typedef_fullname(idx)
        if tag == 1:
            return asm.typeref_fullname(idx)
    if kind == "generic":
        _, asm, coded, _args = tref
        tag, idx = coded & 3, coded >> 2
        if tag == 0:
            return asm.typedef_fullname(idx)
        if tag == 1:
            return asm.typeref_fullname(idx)
    return ""


def _add_pptr(nodes, level, cls, name):
    nodes.append([level, f"PPtr<{cls}>", name, False])
    nodes.append([level + 1, "int", "m_FileID", False])
    nodes.append([level + 1, "SInt64", "m_PathID", False])


def _add_str(nodes, level, name):
    nodes.append([level, "string", name, False])
    nodes.append([level + 1, "Array", "Array", True])
    nodes.append([level + 2, "int", "size", False])
    nodes.append([level + 2, "char", "data", False])


def _base_ref(asm: AssemblyMeta, td: int):
    ext = asm.tables[0x02][td][3]
    return ext if ext else 0


def _script_kind(resolver: Resolver, asm: AssemblyMeta, td: int):
    cur_asm, cur_td = asm, td
    seen = set()
    while True:
        ext = _base_ref(cur_asm, cur_td)
        if not ext:
            return None
        tag, idx = ext & 3, ext >> 2
        if tag == 1:
            full = cur_asm.typeref_fullname(idx)
        elif tag == 0:
            full = cur_asm.typedef_fullname(idx)
        else:
            full = ""
        if full in ("UnityEngine.MonoBehaviour", "UnityEngine.ScriptableObject"):
            return "MonoBehaviour"
        resolved = resolver.resolve_td_or_ref(cur_asm, ext)
        if not resolved or resolved in seen:
            return None
        seen.add(resolved)
        cur_asm, cur_td = resolved


def _is_unity_object(resolver: Resolver, asm: AssemblyMeta, td: int) -> bool:
    cur = (asm, td)
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        c_asm, c_td = cur
        if c_asm.typedef_fullname(c_td) == "UnityEngine.Object":
            return True
        ext = _base_ref(c_asm, c_td)
        if not ext:
            return False
        tag, idx = ext & 3, ext >> 2
        if tag == 1 and c_asm.typeref_fullname(idx) == "UnityEngine.Object":
            return True
        cur = resolver.resolve_td_or_ref(c_asm, ext)
    return False


def _is_enum(asm: AssemblyMeta, td: int) -> bool:
    ext = _base_ref(asm, td)
    if not ext:
        return False
    tag, idx = ext & 3, ext >> 2
    if tag == 1:
        return asm.typeref_fullname(idx) == "System.Enum"
    if tag == 0:
        return asm.typedef_fullname(idx) == "System.Enum"
    return False


def _is_valuetype(asm: AssemblyMeta, td: int) -> bool:
    ext = _base_ref(asm, td)
    if not ext:
        return False
    tag, idx = ext & 3, ext >> 2
    full = asm.typeref_fullname(idx) if tag == 1 else (asm.typedef_fullname(idx) if tag == 0 else "")
    return full in ("System.ValueType", "System.Enum")


def _subst_gargs(tref, gargs):
    if not tref or gargs is None:
        return tref
    kind = tref[0]
    if kind == "var" and tref[1] < len(gargs):
        return gargs[tref[1]]
    if kind == "array":
        return ("array", _subst_gargs(tref[1], gargs))
    if kind == "generic":
        return ("generic", tref[1], tref[2], tuple(_subst_gargs(a, gargs) for a in tref[3]))
    return tref


def _resolve_base_with_gargs(resolver: Resolver, asm: AssemblyMeta, ext: int, cur_gargs):
    if not ext:
        return None
    tag, idx = ext & 3, ext >> 2
    if tag == 2:  # TypeSpec (generic base class, e.g. Base<T> or Base<int>)
        if not (1 <= idx < len(asm.tables[0x1B])):
            return None
        blob = asm._get_blob(asm.tables[0x1B][idx][0])
        tref, _ = _parse_type_sig(asm, blob, 0)
        if tref and tref[0] == "generic":
            resolved = resolver.resolve_td_or_ref(tref[1], tref[2])
            if not resolved:
                return None
            next_gargs = tuple(_subst_gargs(a, cur_gargs) for a in tref[3])
            return resolved[0], resolved[1], next_gargs
        if tref and tref[0] == "ref":
            resolved = resolver.resolve_td_or_ref(tref[1], tref[2])
            return (resolved[0], resolved[1], None) if resolved else None
        return None
    resolved = resolver.resolve_td_or_ref(asm, ext)
    return (resolved[0], resolved[1], None) if resolved else None


def _chain(resolver: Resolver, asm: AssemblyMeta, td: int, gargs=None):
    chain = []
    cur = (asm, td, gargs)
    seen = set()
    while cur and (cur[0], cur[1]) not in seen:
        c_asm, c_td, c_gargs = cur
        seen.add((c_asm, c_td))
        full = c_asm.typedef_fullname(c_td)
        if full in ("UnityEngine.MonoBehaviour", "UnityEngine.ScriptableObject", "System.Object", "System.ValueType"):
            break
        chain.append((c_asm, c_td, c_gargs))
        ext = _base_ref(c_asm, c_td)
        cur = _resolve_base_with_gargs(resolver, c_asm, ext, c_gargs)
    chain.reverse()
    return chain


def _is_list(tref) -> bool:
    return bool(tref and tref[0] == "generic" and _type_fullname(tref) == "System.Collections.Generic.List`1")


def _emit_fields(resolver: Resolver, nodes, asm: AssemblyMeta, td: int, level: int, depth: int,
                 unity6: bool, gargs=None):
    for c_asm, c_td, c_gargs in _chain(resolver, asm, td, gargs=gargs):
        c_full = c_asm.typedef_fullname(c_td)
        for fi, flags, fname, fsig in c_asm.typedef_fields(c_td):
            if flags & (FD_STATIC | FD_LITERAL | FD_INIT_ONLY | FD_NOT_SERIALIZED):
                continue
            is_pub = (flags & FD_ACCESS_MASK) == FD_PUBLIC
            if not is_pub and fi not in c_asm.serialize_fields:
                continue
            # Unity 6000.3 removes UnityEventBase.m_TypeName and inserts
            # PersistentCall.m_TargetAssemblyTypeName right before m_MethodName.
            if unity6 and c_full == "UnityEngine.Events.UnityEventBase" and fname == "m_TypeName":
                continue
            if unity6 and c_full == "UnityEngine.Events.PersistentCall" and fname == "m_MethodName":
                _add_str(nodes, level, "m_TargetAssemblyTypeName")
            ft = _subst_gargs(_parse_field_sig(c_asm, fsig), c_gargs)
            _emit_field(resolver, nodes, ft, fname, level, depth, unity6)


def _emit_field(resolver: Resolver, nodes, ft, name: str, level: int, depth: int, unity6: bool):
    if not ft:
        return
    if ft[0] == "array":
        elem = ft[1]
        if not elem or elem[0] == "array" or _is_list(elem):
            return
        _emit_vector(resolver, nodes, elem, name, level, depth, unity6)
        return
    if _is_list(ft):
        elem = ft[3][0]
        if not elem or elem[0] == "array" or _is_list(elem):
            return
        _emit_vector(resolver, nodes, elem, name, level, depth, unity6)
        return
    _emit_value(resolver, nodes, ft, name, level, depth, unity6, in_array=False)


def _emit_vector(resolver: Resolver, nodes, elem, name: str, level: int, depth: int, unity6: bool):
    mark = len(nodes)
    nodes.append([level, "vector", name, False])
    nodes.append([level + 1, "Array", "Array", True])
    nodes.append([level + 2, "int", "size", False])
    if _emit_value(resolver, nodes, elem, "data", level + 2, depth, unity6, in_array=True) is None:
        del nodes[mark:]


def _emit_value(resolver: Resolver, nodes, ft, name: str, level: int, depth: int, unity6: bool, in_array: bool = False):
    if not ft:
        return None
    align = not in_array
    full = _type_fullname(ft)
    if full in PRIMS:
        p = PRIMS[full]
        nodes.append([level, p, name, align])
        return p
    if full == "System.String":
        _add_str(nodes, level, name)
        return "string"
    if ft[0] not in ("ref", "generic"):
        return None
    if ft[0] == "ref":
        resolved = resolver.resolve_td_or_ref(ft[1], ft[2])
        gargs = None
    else:
        resolved = resolver.resolve_td_or_ref(ft[1], ft[2])
        gargs = ft[3]
    if not resolved:
        return None
    d_asm, d_td = resolved
    d_full = d_asm.typedef_fullname(d_td)
    d_flags = d_asm.tables[0x02][d_td][0]
    d_ns, d_name = d_asm.typedef_name_ns(d_td)

    if _is_enum(d_asm, d_td):
        p = "int"
        if unity6:
            for _fi, _fl, fn, fsig in d_asm.typedef_fields(d_td):
                if fn == "value__":
                    ut = _parse_field_sig(d_asm, fsig)
                    p = PRIMS[_type_fullname(ut)]
                    break
        nodes.append([level, p, name, align])
        return p
    if d_full in BUILTINS:
        btype, bfields, belem = BUILTINS[d_full]
        nodes.append([level, btype, name, align])
        for bf in bfields:
            nodes.append([level + 1, belem, bf, False])
        return btype
    if _is_unity_object(resolver, d_asm, d_td):
        # U2 retargets MovieTexture -> Texture in Unity 6000.3
        cls_name = "Texture" if (unity6 and d_full == "UnityEngine.MovieTexture") else d_name
        _add_pptr(nodes, level, "$" + cls_name, name)
        return "PPtr"
    if d_full in ("UnityEngine.AnimationCurve", "UnityEngine.Gradient"):
        nodes.append([level, "@" + d_name, name, align])
        return d_name
    if d_full == "UnityEngine.GUIStyle":
        raise ValueError(f"{name}: {d_full} is not modelled")
    if not (d_flags & TD_SERIALIZABLE) or (d_flags & (TD_ABSTRACT | TD_INTERFACE)):
        return None
    if d_td in d_asm.td_has_gparams and not (unity6 and gargs is not None):
        return None
    if d_asm.name == "mscorlib" or d_ns.startswith("System"):
        return None
    is_vt = _is_valuetype(d_asm, d_td)
    if not is_vt and depth >= MAX_DEPTH:
        return None
    nodes.append([level, d_name, name, align])
    _emit_fields(resolver, nodes, d_asm, d_td, level + 1, depth + (0 if is_vt else 1), unity6, gargs=gargs)
    return d_name


def extract_layouts(managed_dir: Path, assembly_names, *, unity6: bool = False, renames=None) -> dict:
    """Extracts MonoBehaviour/ScriptableObject serialized layouts from `managed_dir` for `assembly_names`.

    Returns `{"<asm>:<ns>.<class>": [[level, type, name, align], ...]}` sorted by key, matching `Layouts.cs`.
    """
    renames = renames or {}
    resolver = Resolver(managed_dir)
    result = {}
    for asm_name in assembly_names:
        asm = resolver.load(asm_name)
        if asm is None:
            raise FileNotFoundError(f"assembly {asm_name!r} not found in {managed_dir}")
        out_asm_name = renames.get(asm.name, asm.name) if unity6 else asm.name
        for td in range(1, len(asm.tables[0x02])):
            flags = asm.tables[0x02][td][0]
            if (flags & TD_INTERFACE) != 0:
                continue
            if (flags & TD_ABSTRACT) and (flags & TD_SEALED):
                continue
            if td in asm.td_has_gparams:
                continue
            # Layouts.cs skips <Module> (td == 1) naturally since it has no BaseType
            kind = _script_kind(resolver, asm, td)
            if kind is None:
                continue
            nodes = [[0, kind, "Base", False]]
            if kind == "MonoBehaviour":
                _add_pptr(nodes, 1, "GameObject", "m_GameObject")
                nodes.append([1, "UInt8", "m_Enabled", True])
            _add_pptr(nodes, 1, "MonoScript", "m_Script")
            _add_str(nodes, 1, "m_Name")
            try:
                _emit_fields(resolver, nodes, asm, td, 1, 0, unity6)
            except ValueError:
                continue
            ns, name = asm.typedef_name_ns(td)
            result[f"{out_asm_name}:{ns}.{name}"] = nodes
    return dict(sorted(result.items()))
