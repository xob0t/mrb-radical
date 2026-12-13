"""Builds MRB's texture substitution pack for the PS Vita (Radical's docs/texture-subst.md).

Adapted from xob0t/rubinite-radical (MIT, (c) 2026 xob0t) tools/textures/build_pack.py and texture_build.py.

    RADICAL_ROOT=<radical> MRB_PLAYER=<player> python -I tools/textures/build_pack.py
        [--game <player>] [--out work/textures/pack] [--jobs N] [--only REGEX] [--no-lz4]

Reads every non-readable Texture2D in the Unity 6 player's Mother Russia Bleeds_Data, decodes mip 0, resamples and
encodes to power-of-two GXM-native formats via tools/textures/rules.py, and writes:
  - <out>/manifest.bin and <out>/textures.bin (installed as Data/radical-textures/ by scripts/vita/stage_data.py)
  - <out>/radical-textures.required (manifest SHA-256)
  - <out>/staging.json (skippable .resS stream files + source file SHA-256s for slim staging)
  - <out>/report.json (per-texture sizing/format breakdown)
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
sys.path.insert(0, str(HERE))
import locate  # noqa: E402
import paths  # noqa: E402

RADICAL = locate.radical_tools("texture-subst", exe=False, needs=("texture_subst",))
import subst  # noqa: E402  (Radical's tools/texture-subst/subst.py)
import rules  # noqa: E402

FORMATS = {
    "DXT1": subst.DXT1,
    "DXT1A": subst.DXT1A,
    "DXT5": subst.DXT5,
    "RGBA4444": subst.RGBA4444,
    "RGBA8": subst.RGBA8,
    "A8": subst.A8,
    "R8": subst.R8,
}


def default_player() -> Path:
    return Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_stream(data_dir: Path, tex) -> bytes:
    sd = tex.m_StreamData
    with open(Path(data_dir) / sd.path, "rb") as f:
        f.seek(sd.offset)
        data = f.read(sd.size)
    if len(data) != sd.size:
        raise ValueError(f"{sd.path}: {len(data)} bytes at {sd.offset}, not {sd.size}")
    return data


def texture_bytes(data_dir: Path, tex) -> bytes:
    sd = tex.m_StreamData
    if sd is not None and sd.size:
        return read_stream(data_dir, tex)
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


def build_file(job):
    """Worker: decode and encode a chunk of Texture2Ds from one serialized file."""
    data_dir, name, only, path_ids, radical_root = job
    sys.path.insert(0, str(Path(radical_root) / "tools" / "texture-subst"))
    sys.path.insert(0, str(HERE))
    import subst as w_subst  # noqa: E402
    import rules as w_rules  # noqa: E402
    import UnityPy  # noqa: E402

    fmt_map = {
        "DXT1": w_subst.DXT1, "DXT1A": w_subst.DXT1A, "DXT5": w_subst.DXT5,
        "RGBA4444": w_subst.RGBA4444, "RGBA8": w_subst.RGBA8, "A8": w_subst.A8, "R8": w_subst.R8,
    }
    env = UnityPy.load(str(Path(data_dir) / name))
    out = []
    for obj in env.objects:
        if obj.assets_file.name != name or obj.type.name != "Texture2D":
            continue
        if path_ids is not None and obj.path_id not in path_ids:
            continue
        tex = obj.read()
        if only and not re.search(only, tex.m_Name):
            continue
        if tex.m_Width <= 0 or tex.m_Height <= 0 or tex.m_IsReadable:
            continue
        t0 = time.time()
        try:
            raw = texture_bytes(Path(data_dir), tex)
            rgba = decode_rgba(tex, raw)
        except Exception as e:  # noqa: BLE001
            out.append(((name, obj.path_id), None, None, 0, 0, 0, None, {"name": tex.m_Name, "error": str(e)}))
            continue
        sha = hashlib.sha256(raw).digest()
        info = w_subst.asset_info(tex, sha)
        fmt, w, h, mips, why = w_rules.decide(
            tex.m_Name, tex.m_Width, tex.m_Height, int(tex.m_TextureFormat),
            tex.m_MipCount, tex.m_TextureSettings.m_FilterMode, rgba,
        )
        level = w_rules.resample(rgba, w, h)
        texels = w_subst.mip_chain(level, fmt_map[fmt], mips)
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


def plan_jobs(textures, data_dir: Path, only, radical_root: Path, chunk_bytes=64 << 20):
    files = sorted({t["file"] for t in textures if not t["info"]["readable"]})
    weight = {f: 0 for f in files}
    sizes = {}
    for t in textures:
        if t["info"]["readable"]:
            continue
        weight[t["file"]] += t["info"]["data_size"]
        sizes[(t["file"], t["path_id"])] = t["info"]["data_size"]
    jobs = []
    for f in sorted(files, key=lambda x: -weight[x]):
        ids = sorted(t["path_id"] for t in textures if t["file"] == f and not t["info"]["readable"])
        chunk, size = [], 0
        for pid in ids:
            chunk.append(pid)
            size += sizes[(f, pid)]
            if size > chunk_bytes:
                jobs.append((str(data_dir), f, only, set(chunk), str(radical_root)))
                chunk, size = [], 0
        if chunk:
            jobs.append((str(data_dir), f, only, set(chunk), str(radical_root)))
    return jobs


def data_files(data_dir: Path):
    file_list = sorted(p for p in data_dir.iterdir() if p.is_file())
    with ThreadPoolExecutor(max_workers=6) as pool:
        digests = list(pool.map(file_sha256, file_list))
    return {p.name.lower(): {"name": p.name, "size": p.stat().st_size, "sha256": d} for p, d in zip(file_list, digests)}


def build_stamp(data_dir: Path) -> str:
    managed = data_dir / "Managed"
    files = {f"{paths.DATA_DIR_NAME}/Managed/{f.name}": file_sha256(f) for f in sorted(managed.glob("*.dll"))}
    stamp = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    return f"player {stamp}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--game", type=Path, default=default_player())
    ap.add_argument("--out", type=Path, default=REPO / "work" / "textures" / "pack")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--only", help="regex filter on texture name (for tests)")
    ap.add_argument("--no-lz4", action="store_true")
    a = ap.parse_args(argv)

    data_dir = a.game.resolve() / paths.DATA_DIR_NAME
    if not (data_dir / "globalgamemanagers").is_file():
        sys.exit(f"no {data_dir / 'globalgamemanagers'}")
    build_name = build_stamp(data_dir)
    print(f"build: {build_name}; data {data_dir}", flush=True)

    t0 = time.time()
    inv = subst.inventory(data_dir)
    print(f"inventory: {len(inv['textures'])} textures, {len(inv['streams'])} streamed ranges ({time.time() - t0:.0f} s)",
          flush=True)
    jobs = plan_jobs(inv["textures"], data_dir, a.only, RADICAL)

    writer = subst.Writer(build_name, lz4=not a.no_lz4)
    report, errors = [], []
    done = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as pool:
        for results in pool.map(build_file, jobs):
            for key, info, fmt, w, h, mips, texels, decision in results:
                decision.update({"file": key[0], "path_id": key[1]})
                if info is None:
                    errors.append(decision)
                    continue
                asset = subst.AssetInfo(**info)
                writer.add(key[0], key[1], asset, FORMATS[fmt], w, h, mips, texels, approved_readable=False)
                report.append(decision)
            done += 1
            if done % 5 == 0 or done == len(jobs):
                print(f"  {done}/{len(jobs)} jobs, {len(report)} textures ({time.time() - t0:.0f} s)", flush=True)
    if errors:
        for e in errors[:20]:
            print(f"  not decoded: {e['file']} {e['path_id']} {e['name']}: {e['error']}", file=sys.stderr)
    manifest = writer.write(a.out)
    m, digests = subst.verify_pack(manifest)
    skippable = subst.skippable_streams(m, inv)
    files = data_files(data_dir)
    (a.out / subst.REQUIRED_NAME).write_text(digests[manifest.name] + "\n", encoding="ascii", newline="\n")
    stored = sum(s for _, s in m.containers)
    (a.out / "report.json").write_text(json.dumps({"build": build_name, "textures": report, "errors": errors}, indent=0))
    (a.out / "staging.json").write_text(json.dumps({
        "build": build_name,
        "manifest_sha256": digests[manifest.name],
        "streams": skippable,
        "stripped": [],
        "trimmed": [],
        "files": files,
    }, indent=1))
    by = {}
    for r in report:
        by[r["format"]] = by.get(r["format"], 0) + r["texel_bytes"]
    print(f"pack: {len(m.textures)} textures, {stored / 2**20:.1f} MiB stored, "
          f"{sum(r['texel_bytes'] for r in report) / 2**20:.1f} MiB texels "
          f"({', '.join(f'{k} {v / 2**20:.1f}' for k, v in sorted(by.items()))}); "
          f"{len(errors)} errors; {len(skippable)} skippable stream files; {time.time() - t0:.0f} s")
    print(f"manifest SHA-256 {digests[manifest.name]}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
