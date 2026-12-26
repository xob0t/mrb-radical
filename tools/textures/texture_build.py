"""Shared per-texture half of MRB's PS Vita texture substitution pack (tools/textures/build_pack.py and web/builder.py).

Adapted from xob0t/rubinite-radical (MIT, (c) 2026 xob0t) tools/textures/texture_build.py.

Imports Radical's tools/texture-subst/subst.py as `subst` (placed on sys.path by build_pack.py or placed beside this
file in the Pyodide worker). Accepts an optional `stream_dir` separate from `data_dir` so the browser builder can read
converted Unity 6000.3 serialized files from `/out/data` while streaming `.resS` byte ranges directly from the player's
mounted Steam install without copying 2.7 GiB into memory.
"""

import hashlib
import importlib.util
import re
import sys
import time
from pathlib import Path

import subst  # noqa: E402  (Radical's tools/texture-subst/subst.py, on sys.path by caller)


# The browser worker supplies a zero-copy block encoder. The CLI, tests and
# standalone Pyodide callers can still use the shared reference implementation.
mrb_dxt = None
if sys.platform == "emscripten":
    try:
        import mrb_dxt
    except ImportError:
        pass


def _load_rules():
    """Loads sibling `rules.py` directly so `tools/upgrade/rules.py` on sys.path can never shadow it."""
    sibling = Path(__file__).resolve().parent / "rules.py"
    if sibling.is_file():
        spec = importlib.util.spec_from_file_location("_mrb_texture_rules", sibling)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    import rules as mod  # noqa: E402
    return mod


rules = _load_rules()

FORMATS = {
    "DXT1": subst.DXT1,
    "DXT1A": subst.DXT1A,
    "DXT5": subst.DXT5,
    "RGBA4444": subst.RGBA4444,
    "RGBA8": subst.RGBA8,
    "A8": subst.A8,
    "R8": subst.R8,
}


def _stream_index(root):
    # WORKERFS directory/stat calls cross the Python/JS boundary. Scan once per job,
    # keeping collisions so even exact-case requests still reject ambiguous names.
    index = {}
    if root.is_dir():
        for p in root.iterdir():
            if p.is_file():
                index.setdefault(p.name.lower(), []).append(p)
    return index


def read_stream(stream_dir: Path, tex, index=None) -> bytes:
    sd = tex.m_StreamData
    rel = sd.path.replace("\\", "/")
    root = Path(stream_dir)
    base = rel.rsplit("/", 1)[-1]
    if index is None:
        index = _stream_index(root)
    matches = index.get(base.lower(), ())
    if len(matches) > 1:
        raise ValueError(f"{sd.path}: ambiguous case-folded stream files in {root}")
    target = root / rel
    if not target.is_file():
        # Unity 5.3 / 6000.3 stream paths may carry archive:/ prefixes; resolve by basename when present.
        cand = root / base
        if cand.is_file():
            target = cand
        elif len(matches) == 1:
            target = matches[0]
    with open(target, "rb") as f:
        f.seek(sd.offset)
        data = f.read(sd.size)
    if len(data) != sd.size:
        raise ValueError(f"{sd.path}: {len(data)} bytes at {sd.offset}, not {sd.size}")
    return data


def texture_bytes(data_dir: Path, tex, stream_dir: Path | None = None, index=None) -> bytes:
    sd = tex.m_StreamData
    if sd is not None and sd.size:
        return read_stream(stream_dir if stream_dir is not None else data_dir, tex, index)
    return bytes(tex.image_data or b"")


def decode_rgba(tex, raw: bytes):
    import numpy as np
    from UnityPy.enums import BuildTarget
    from UnityPy.export.Texture2DConverter import parse_image_data

    reader = tex.object_reader
    image = parse_image_data(
        raw, tex.m_Width, tex.m_Height, tex.m_TextureFormat,
        getattr(reader, "version", (0, 0, 0, 0)),
        getattr(reader, "platform", BuildTarget.UnknownPlatform),
        getattr(tex, "m_PlatformBlob", None), True,
    )
    a = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    return np.ascontiguousarray(a[::-1])


def substitutable_dims(width: int, height: int, readable: bool) -> bool:
    return width > 0 and height > 0 and not readable


def substitutable(tex) -> bool:
    return substitutable_dims(tex.m_Width, tex.m_Height, bool(tex.m_IsReadable))


def substitutable_inventory_entry(entry: dict) -> bool:
    info = entry["info"]
    return substitutable_dims(info["width"], info["height"], bool(info.get("readable", False)))


def build_file(job):
    """Decodes and encodes a chunk of non-readable Texture2Ds from one serialized file.

    job: (data_dir, file_name, only_regex_or_None, path_ids_or_None[, stream_dir_or_None])
    Returns [(key, AssetInfo dict or None, format, w, h, mips, texels, decision), ...].
    """
    if len(job) == 5:
        data_dir, name, only, path_ids, stream_dir = job
    else:
        data_dir, name, only, path_ids = job
        stream_dir = None
    import UnityPy

    data_path = Path(data_dir)
    stream_path = Path(stream_dir) if stream_dir is not None else data_path
    streams = _stream_index(stream_path)
    env = UnityPy.load(str(data_path / name))
    out = []
    for obj in env.objects:
        if obj.assets_file.name != name or obj.type.name != "Texture2D":
            continue
        if path_ids is not None and obj.path_id not in path_ids:
            continue
        tex = obj.read()
        if only and not re.search(only, tex.m_Name):
            continue
        if not substitutable(tex):
            continue
        t0 = time.time()
        try:
            raw = texture_bytes(data_path, tex, stream_dir=stream_path, index=streams)
            rgba = decode_rgba(tex, raw)
        except MemoryError:
            raise  # Let the browser retry with a single Python heap.
        except Exception as e:  # noqa: BLE001
            out.append(((name, obj.path_id), None, None, 0, 0, 0, None, {"name": tex.m_Name, "error": str(e)}))
            continue
        sha = hashlib.sha256(raw).digest()
        info = subst.asset_info(tex, sha)
        fmt, w, h, mips, why = rules.decide(
            tex.m_Name, tex.m_Width, tex.m_Height, int(tex.m_TextureFormat),
            tex.m_MipCount, tex.m_TextureSettings.m_FilterMode, rgba,
        )
        level = rules.resample(rgba, w, h)
        if mrb_dxt is not None and mips == 1 and fmt in ("DXT1", "DXT1A", "DXT5") and not (w % 4 or h % 4):
            # Borrow the contiguous bottom-first RGBA array directly in JS. Multi-level
            # and padded textures still use the shared reference encoder.
            texels = bytearray(subst.level_bytes(FORMATS[fmt], w, h))
            mrb_dxt.encode(memoryview(level), w, h, fmt, memoryview(texels))
        else:
            texels = subst.mip_chain(level, FORMATS[fmt], mips)
        decision = {
            "name": tex.m_Name,
            "logical": [tex.m_Width, tex.m_Height],
            "source_format": int(tex.m_TextureFormat),
            "filter": tex.m_TextureSettings.m_FilterMode,
            "source_bytes": info.data_size,
            "stored": [w, h],
            "format": fmt,
            "mips": mips,
            "why": why,
            "texel_bytes": len(texels),
            "seconds": round(time.time() - t0, 3),
        }
        out.append(((name, obj.path_id), info.__dict__, fmt, w, h, mips, texels, decision))
        del rgba, level, raw
    return out


def plan_jobs(textures, data_dir: Path, only=None, chunk_bytes=64 << 20, stream_dir: Path | None = None):
    """Groups substitutable Texture2Ds per serialized file into ~chunk_bytes jobs, biggest files first."""
    eligible = [t for t in textures if substitutable_inventory_entry(t)]
    files = sorted({t["file"] for t in eligible})
    weight = {f: 0 for f in files}
    sizes = {}
    for t in eligible:
        weight[t["file"]] += t["info"]["data_size"]
        sizes[(t["file"], t["path_id"])] = t["info"]["data_size"]
    jobs = []
    sdir = str(stream_dir) if stream_dir is not None else None
    for f in sorted(files, key=lambda x: -weight[x]):
        ids = sorted(t["path_id"] for t in eligible if t["file"] == f)
        chunk, size = [], 0
        for pid in ids:
            chunk.append(pid)
            size += sizes[(f, pid)]
            if size > chunk_bytes:
                jobs.append((str(data_dir), f, only, set(chunk), sdir))
                chunk, size = [], 0
        if chunk:
            jobs.append((str(data_dir), f, only, set(chunk), sdir))
    return jobs
