"""Builds MRB's texture substitution pack for the PS Vita (Radical's docs/texture-subst.md).

Adapted from xob0t/rubinite-radical (MIT, (c) 2026 xob0t) tools/textures/build_pack.py and texture_build.py.

    RADICAL_ROOT=<radical> MRB_PLAYER=<player> python -I tools/textures/build_pack.py
        [--game <player>] [--out work/textures/pack] [--jobs N] [--only REGEX] [--no-lz4]

Reads every non-readable Texture2D in the Unity 6 player's Mother Russia Bleeds_Data, decodes mip 0, resamples and
encodes to power-of-two GXM-native formats via tools/textures/rules.py and tools/textures/texture_build.py (shared with
the browser builder, web/builder.py), and writes:
  - <out>/manifest.bin and <out>/textures.bin (installed as Data/radical-textures/ by scripts/vita/stage_data.py)
  - <out>/radical-textures.required (manifest SHA-256)
  - <out>/staging.json (skippable .resS stream files + source file SHA-256s for slim staging)
  - <out>/report.json (per-texture sizing/format breakdown)
"""

import argparse
import hashlib
import json
import os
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
import texture_build  # noqa: E402
from texture_build import FORMATS, decode_rgba, read_stream, texture_bytes  # noqa: E402,F401


def default_player() -> Path:
    return Path(os.environ["MRB_PLAYER"]) if os.environ.get("MRB_PLAYER") else paths.work() / "build" / "player"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _worker_build_file(job):
    """Multiprocessing worker wrapper: puts Radical's texture-subst and tools/textures on sys.path before calling
    texture_build.build_file()."""
    data_dir, name, only, path_ids, stream_dir, radical_root = job
    subst_dir = str(Path(radical_root) / "tools" / "texture-subst")
    if subst_dir not in sys.path:
        sys.path.insert(0, subst_dir)
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import texture_build as tb  # noqa: E402

    return tb.build_file((data_dir, name, only, path_ids, stream_dir))


def build_file(job):
    """Backward-compatible wrapper supporting 4-tuple, legacy 5-tuple `(data_dir, name, only, path_ids, radical_root)`,
    5-tuple `(data_dir, name, only, path_ids, stream_dir)`, and 6-tuple `(..., stream_dir, radical_root)` jobs."""
    if len(job) == 6:
        return _worker_build_file(job)
    if len(job) == 5 and job[4] is not None and (Path(job[4]) / "tools" / "texture-subst" / "subst.py").is_file():
        data_dir, name, only, path_ids, radical_root = job
        return _worker_build_file((data_dir, name, only, path_ids, None, radical_root))
    return texture_build.build_file(job)


def plan_jobs(textures, data_dir: Path, only, radical_root: Path, chunk_bytes=64 << 20):
    base_jobs = texture_build.plan_jobs(textures, data_dir, only=only, chunk_bytes=chunk_bytes)
    return [(*j, str(radical_root)) for j in base_jobs]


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
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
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
        for results in pool.map(_worker_build_file, jobs):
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
