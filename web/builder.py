# Layout after xob0t/rubinite-radical's web/builder.py and xob0t/t2d-radical's web/builder.py (MIT, (c) 2026 xob0t).
"""Builds Mother Russia Bleeds' PS Vita data, texture pack, LiveArea art, and 34-trophy TRP in the browser
from the player's own Steam copy of the game (docs/web-builder.md).

web/worker.js runs this under Pyodide next to:
- tools/textures/{texture_build, rules, texture_codecs}.py
- tools/mrb_livearea.py, tools/mrb_trophies.py
- tools/upgrade/convert/{inventory, layouts, md4, migrate, scripts, sfile, shaderlab, stage, values}.py + defaults.json
  (under /py/convert/)
- Radical's tools/texture-subst/subst.py and tools/web-builder/{livearea, trp}.py
- UnityPy's pure-Python reader + tpk_ar (unpacked from py/packages.zip)

What it makes is what scripts/vita/stage_data.py stages, for the self-contained VPK's app0:/data:
- "game": untouched audio stream files (.resource) copied directly from the player's install by streaming into the VPK;
- "convert": Unity 5.3.6p5 -> 6000.3.23f1 serialized files converted in-browser by U2's pure-Python converter
  (tools/upgrade/convert/stage.py) using the decrypted layouts-5.3.json / layouts-6000.3.json from base/;
- "pack": the texture substitution pack (radical-textures/manifest.bin + textures.bin), reading converted serialized
  files from out_dir/data and streaming `.resS` texel byte ranges on demand from the mounted Steam folder (never
  copying 2.7 GiB of .resS streams into memory), checked texture-by-texture against plan.json;
- "required": radical-textures.required (the manifest's SHA-256);
- "first-use": radical-first-use.txt (from encrypted base/first-use.txt);
- "base-data": U2 player metadata files (RuntimeInitializeOnLoads.json, ScriptingAssemblies.json, app.info) from
  encrypted base/.
Every generated file and every copied game file is verified by size and SHA-256 against plan.json.
"""

import collections
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

DATA_DIR = "Mother Russia Bleeds_Data"
PLAN_FORMAT = 1
STORE_DIR = "store"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REQUIRED_BASE_DATA = ("RuntimeInitializeOnLoads.json", "ScriptingAssemblies.json", "app.info")
FIRST_USE_NAME = "radical-first-use.txt"
REQUIRED_PACK_MARKER = "radical-textures.required"


class Refused(Exception):
    pass


def setup(stand_ins=None):
    """Installs tools/textures/texture_codecs.py stand-ins for etcpak and texture2ddecoder (and empty astc_encoder /
    fmod_toolkit) in Pyodide or when `stand_ins=True` on desktop Python (for headless/unit tests)."""
    import texture_codecs

    if stand_ins is None:
        stand_ins = sys.platform == "emscripten"
    if stand_ins:
        for name in ("etcpak", "texture2ddecoder", "astc_encoder", "fmod_toolkit"):
            mod = sys.modules.get(name)
            if mod is not None and not (getattr(mod, "__doc__", None) or "").startswith("tools/textures/texture_codecs.py"):
                del sys.modules[name]
        return texture_codecs.install()
    return []


def sha256_file(path, chunk=4 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def load_plan(base_dir):
    plan = json.loads((Path(base_dir) / "plan.json").read_text(encoding="utf-8"))
    if plan.get("format") != PLAN_FORMAT:
        raise Refused(f"plan.json format {plan.get('format')!r}, this builder reads {PLAN_FORMAT}")
    return plan


def _index_game_files(root: Path) -> dict[str, Path]:
    """Maps lowercased POSIX paths under `root` to their on-disk Paths, refusing case-folded duplicates."""
    index = {}
    root_path = Path(root)
    if not root_path.is_dir():
        return index
    for p in sorted(root_path.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root_path).as_posix()
        low = rel.lower()
        if low in index:
            raise Refused(f"game folder contains case-colliding files: {index[low].relative_to(root_path).as_posix()!r} and {rel!r}")
        index[low] = p
    return index


def _resolve_game_file(index: dict[str, Path], root: Path, rel: str) -> Path | None:
    direct = Path(root) / rel
    if direct.is_file():
        return direct
    return index.get(rel.replace("\\", "/").lower())


def inspect(game_dir, steam_builds_path, site_build):
    """Checks the player's Steam install against the pinned build `site_build` in `steam-builds.json`.

    Returns {"ok": True, "build": name} or {"ok": False, "error": why}.
    """
    game = Path(game_dir)
    doc = json.loads(Path(steam_builds_path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("format") != 1 or not isinstance(doc.get("builds"), list):
        return {"ok": False, "error": "This site's steam-builds.json is malformed. Reload the page."}
    keys = doc.get("key_files")
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
        return {"ok": False, "error": "This site's steam-builds.json has no key_files. Reload the page."}
    if not any(k.endswith("/Assembly-CSharp.dll") for k in keys):
        return {"ok": False, "error": "This site's steam-builds.json key_files is incomplete. Reload the page."}
    build = next((b for b in doc["builds"] if isinstance(b, dict) and b.get("name") == site_build), None)
    if build is None:
        return {"ok": False, "error": f"This site's files don't agree ({site_build} isn't in steam-builds.json). Reload the page."}
    expected = build.get("files")
    if not isinstance(expected, dict) or not expected:
        return {"ok": False, "error": f"This site's steam-builds.json has no file pins for {site_build}. Reload the page."}
    for rel, sha in expected.items():
        if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
            return {"ok": False, "error": f"This site's steam-builds.json has a malformed pin for {rel!r}. Reload the page."}
    if any(k not in expected for k in keys):
        return {"ok": False, "error": f"This site's steam-builds.json does not pin every key file for {site_build}. Reload the page."}
    try:
        game_index = _index_game_files(game)
    except Refused as e:
        return {"ok": False, "error": str(e)}
    # Check the small identifying files first (Assembly-CSharp.dll, globalgamemanagers) before the 20 MB exe.
    order = sorted(
        expected,
        key=lambda rel: (not rel.endswith(("Assembly-CSharp.dll", "globalgamemanagers")), rel),
    )
    for rel in order:
        target = _resolve_game_file(game_index, game, rel)
        if target is None or not target.is_file():
            why = f"{rel} is missing"
        elif sha256_file(target) != expected[rel]:
            why = f"{rel} differs"
        else:
            continue
        return {
            "ok": False,
            "error": (
                f"This builder supports {site_build} of Mother Russia Bleeds. Your copy doesn't match ({why}). "
                "Verify the game files in Steam (Library, Mother Russia Bleeds, Properties, Installed Files) "
                "and select the folder again."
            ),
        }
    return {"ok": True, "build": site_build}


def _texture_records(plan):
    keys = plan["texture_pack"]["fields"]
    return {(r[0], r[1]): dict(zip(keys, r)) for r in plan["texture_pack"]["records"]}


def _check_texture(key, rec, fmt, w, h, mips, texels, info, subst_mod):
    got = {
        "name": info["name"],
        "format": fmt,
        "width": w,
        "height": h,
        "mips": mips,
        "texels_sha256": hashlib.sha256(texels).hexdigest(),
        "source_sha256": info["source_sha256"].hex(),
        "data_size": info["data_size"],
        "inline": info["data_kind"] == subst_mod.INLINE,
        "asset_width": info["width"],
        "asset_height": info["height"],
        "texture_format": info["texture_format"],
        "mip_count": info["mip_count"],
        "complete_image_size": info["complete_image_size"],
        "stream_path": info["stream_path"],
        "data_offset": info["data_offset"],
        "readable": bool(info["readable"]),
    }
    diff = [f"{k} {got[k]!r} (want {rec.get(k)!r})" for k in got if k in rec and got[k] != rec[k]]
    missing_fields = [k for k in got if k not in rec]
    if missing_fields:
        raise Refused(f"{key[0]} {key[1]} ({rec.get('name', '?')}): plan.json missing fields {missing_fields}")
    if diff:
        raise Refused(f"{key[0]} {key[1]} ({rec['name']}): " + ", ".join(diff))


def _write_checked(path, data, entry):
    sha = hashlib.sha256(data).hexdigest()
    if len(data) != entry["size"] or sha != entry["sha256"]:
        raise Refused(
            f"{entry['path']}: made {len(data)} bytes, SHA-256 {sha[:12]}..., the command-line build has "
            f"{entry['size']} bytes, {entry['sha256'][:12]}..."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def convert_data(steam_data_dir, base_dir, out_data_dir, entries, log, progress, frac=(0.08, 0.28)):
    """Runs U2's pure-Python 5.3 -> 6000.3 converter on every `how == 'convert'` serialized file in `entries`,
    checking both the input 5.3 file and the converted 6000.3 output against `plan.json`."""
    conv_dir = Path(__file__).resolve().parent / "convert"
    if conv_dir.is_dir() and str(conv_dir) not in sys.path:
        sys.path.insert(0, str(conv_dir))
    import scripts as u2_scripts
    import stage as u2_stage
    import values as u2_values

    base = Path(base_dir)
    defaults_path = conv_dir / "defaults.json"
    if not defaults_path.is_file():
        defaults_path = Path(u2_stage.__file__).resolve().parent / "defaults.json"
    defaults = u2_values.Defaults(json.loads(defaults_path.read_text(encoding="utf-8")))
    sl = u2_scripts.Layouts(
        (base / "layouts-5.3.json").read_text(encoding="utf-8"),
        (base / "layouts-6000.3.json").read_text(encoding="utf-8"),
        u2_scripts.ASSEMBLY_RENAMES,
    )
    steam_root = Path(steam_data_dir)
    steam_index = _index_game_files(steam_root)
    out_root = Path(out_data_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    # Context reads globalgamemanagers and globalgamemanagers.assets by exact lowercase name; resolve via steam_index
    # so mixed-case mounts work on case-sensitive filesystems (Emscripten WORKERFS, Linux).
    if (steam_root / "globalgamemanagers").is_file() and (steam_root / "globalgamemanagers.assets").is_file():
        ctx = u2_stage.Context(steam_root, defaults, sl)
    else:
        with tempfile.TemporaryDirectory(prefix=".u2-ctx-", dir=str(out_root)) as ctx_tmp_str:
            ctx_dir = Path(ctx_tmp_str)
            for req_name in ("globalgamemanagers", "globalgamemanagers.assets"):
                found = _resolve_game_file(steam_index, steam_root, req_name)
                if found is None or not found.is_file():
                    raise Refused(f"{DATA_DIR}/{req_name} is missing")
                (ctx_dir / req_name).write_bytes(found.read_bytes())
            ctx = u2_stage.Context(ctx_dir, defaults, sl)

    total = sum(e["source_size"] for e in entries) or 1
    done = 0
    t0 = time.time()
    lo, hi = frac
    converted = []
    for i, e in enumerate(entries):
        rel = e["path"]
        src = _resolve_game_file(steam_index, Path(steam_data_dir), rel)
        if src is None or not src.is_file():
            raise Refused(f"{DATA_DIR}/{rel} is missing")
        if src.stat().st_size != e["source_size"] or sha256_file(src) != e["source_sha256"]:
            raise Refused(f"{DATA_DIR}/{rel} isn't the expected Unity 5.3 source file")
        dst = out_root / rel
        u2_stage.convert_file(ctx, src, dst)
        got_size = dst.stat().st_size
        got_sha = sha256_file(dst)
        if got_size != e["size"] or got_sha != e["sha256"]:
            raise Refused(
                f"converted {rel}: got {got_size} bytes ({got_sha[:12]}...), expected {e['size']} ({e['sha256'][:12]}...)"
            )
        converted.append([f"data/{rel}", "out", str(dst)])
        done += e["source_size"]
        progress(lo + (hi - lo) * done / total, f"Converting game data: {i + 1} of {len(entries)}")
    log(f"converted {len(entries)} serialized files (5.3 -> 6000.3) in {time.time() - t0:.0f} s")
    return converted


def build_texture_pack(converted_data_dir, stream_dir, plan, out_dir, log, progress, frac=(0.28, 0.94), only_files=None):
    """Builds MRB's texture substitution pack from `converted_data_dir` (6000.3 serialized files) and `stream_dir`
    (the player's mounted `.resS` files), checking every texture against `plan.json`."""
    import subst
    import texture_build

    want = _texture_records(plan)
    textures = [
        {"file": f, "path_id": pid, "info": {"data_size": r["data_size"], "readable": False}}
        for (f, pid), r in sorted(want.items())
        if only_files is None or f in only_files
    ]
    jobs = texture_build.plan_jobs(textures, converted_data_dir, only=None, stream_dir=stream_dir)
    pack_spec = plan.get("texture_pack") or {}
    pack_build = pack_spec.get("build")
    if not isinstance(pack_build, str) or not pack_build:
        raise Refused("plan.json is missing texture_pack.build; reload the page")
    want_containers = pack_spec.get("containers")
    if not isinstance(want_containers, list) or not want_containers or not all(isinstance(c, str) and c for c in want_containers):
        raise Refused("plan.json is missing texture_pack.containers; reload the page")
    writer = subst.Writer(pack_build, lz4=True)
    total = sum(t["info"]["data_size"] for t in textures) or 1
    done_bytes = 0
    t0 = time.time()
    seen = set()
    by_format = collections.Counter()
    lo, hi = frac
    for i, job in enumerate(jobs):
        for key, info, fmt, w, h, mips, texels, decision in texture_build.build_file(job):
            rec = want.get(key)
            if info is None:
                raise Refused(f"{key[0]} {key[1]} ({decision['name']}): not decoded: {decision['error']}")
            if rec is None:
                raise Refused(f"{key[0]} {key[1]} ({decision['name']}): not in the command-line pack")
            _check_texture(key, rec, fmt, w, h, mips, texels, info, subst)
            asset = subst.AssetInfo(**info)
            writer.add(key[0], key[1], asset, texture_build.FORMATS[fmt], w, h, mips, texels, approved_readable=False)
            seen.add(key)
            by_format[fmt] += len(texels)
            done_bytes += rec["data_size"]
        progress(lo + (hi - lo) * done_bytes / total, f"Textures: {len(seen)} of {len(textures)}")
        if i % 4 == 0 or i == len(jobs) - 1:
            log(f"  {i + 1}/{len(jobs)} jobs, {len(seen)} textures ({time.time() - t0:.0f} s)")
    missing = sorted({(t["file"], t["path_id"]) for t in textures} - seen)
    if missing:
        raise Refused(f"{len(missing)} textures of the command-line pack weren't made, first {missing[0]}")
    return _finish_pack(writer, plan, out_dir, by_format, t0)


def _finish_pack(writer, plan, out_dir, by_format, t0):
    import subst

    pack_build = plan["texture_pack"]["build"]
    want_containers = plan["texture_pack"]["containers"]
    order = {(r[0], r[1]): i for i, r in enumerate(plan["texture_pack"]["records"])}
    writer.items.sort(key=lambda it: order[(it[0], it[1])])
    manifest = writer.write(out_dir)
    m, digests = subst.verify_pack(manifest)
    if m.build != pack_build:
        raise Refused(f"rebuilt pack build {m.build!r} != expected {pack_build!r}")
    got_containers = [cname for cname, _ in m.containers]
    if got_containers != want_containers:
        raise Refused(f"rebuilt pack containers {got_containers!r} != expected {want_containers!r}")
    return digests[manifest.name], {
        "textures": len(m.textures),
        "containers": got_containers,
        "seconds": round(time.time() - t0, 1),
        "texel_bytes": dict(by_format),
        "stored": sum(s for _, s in m.containers),
    }


def split_work(plan, count):
    """Keep each serialized file with its textures. Schedule the largest bundles first."""
    files = [e for e in plan["data"] if e["how"] == "convert"]
    # On the release build, conversion costs roughly 20 times as much per input
    # byte as texture processing. This is only a scheduling hint.
    weights = {e["path"]: 20 * e["source_size"] for e in files}
    for (name, _), rec in _texture_records(plan).items():
        weights[name] += rec["data_size"]
    groups = [[] for _ in range(count)]
    loads = [0] * len(groups)
    for name in sorted(weights, key=weights.get, reverse=True):
        i = min(range(len(groups)), key=loads.__getitem__)
        groups[i].append(name)
        loads[i] += weights[name]
    return groups


def prepare_part(game_dir, base_dir, out_dir, index, count, log, progress):
    """Convert a disjoint set of files and compress their verified textures in one Web Worker."""
    plan = load_plan(base_dir)
    names = set(split_work(plan, count)[index])
    if not names:
        return []
    entries = [e for e in plan["data"] if e["how"] == "convert" and e["path"] in names]
    steam = Path(game_dir) / DATA_DIR
    data = Path(out_dir) / "data"
    converted = convert_data(steam, base_dir, data, entries, log, progress, (0, 0.25))
    paths = [path for _, _, path in converted]
    if any(row[0] in names for row in plan["texture_pack"]["records"]):
        pack = Path(out_dir) / f"part-{index}"
        _, stats = build_texture_pack(data, steam, plan, pack, log, progress, (0.25, 1), only_files=names)
        paths.extend(str(pack / name) for name in ["manifest.bin", *stats["containers"]])
    progress(1, "Batch complete")
    return paths


def merge_parts(plan, out, count, progress):
    """Consume temporary worker packs in release order without recompressing their LZ4 blocks."""
    import subst

    start = time.time()
    writer = subst.Writer(plan["texture_pack"]["build"])
    expected = _texture_records(plan)
    by_format = collections.Counter()
    for i in range(count):
        folder = out / f"part-{i}"
        if not folder.exists():
            continue  # A part containing only levels has no texture pack.
        manifest = subst.read_manifest((folder / "manifest.bin").read_bytes())
        if manifest.build != writer.build or [name for name, _ in manifest.containers] != [subst.CONTAINER]:
            raise Refused(f"unexpected texture pack from worker {i + 1}")
        with (folder / subst.CONTAINER).open("rb") as f:
            for r in manifest.textures:
                if expected.pop((r.file, r.path_id), None) is None:
                    raise Refused(f"unexpected or duplicate texture {r.file} {r.path_id}")
                f.seek(r.offset)
                block = f.read(r.stored_size)
                if hashlib.sha256(block).digest() != r.sha256:
                    raise Refused(f"damaged texture {r.file} {r.path_id}")
                writer.items.append((r.file, r.path_id, r.asset, r.fmt, r.codec, r.mips, r.width, r.height,
                                     block, r.texel_bytes))
                by_format[subst.FORMAT_NAMES[r.fmt]] += r.texel_bytes
        # The writer owns the blocks now. Release the temporary MEMFS copy
        # before allocating the combined container.
        (folder / subst.CONTAINER).unlink()
        (folder / "manifest.bin").unlink()
        folder.rmdir()
        progress(0.28 + 0.42 * (i + 1) / count, "Joining texture packs")
    if expected:
        raise Refused(f"{len(expected)} missing textures from workers")
    progress(0.70, "Verifying texture pack")
    return _finish_pack(writer, plan, out / "data" / "radical-textures", by_format, start)


def make_livearea(base_dir, out_dir, log=print):
    """Generates LiveArea art from the site's SHA-256-pinned `base/store/` images and `base/livearea.json`."""
    import livearea
    import mrb_livearea

    base = Path(base_dir)
    cfg = mrb_livearea.load_config(base / "livearea.json")
    sources = {}
    for name, (_remote, sha) in cfg["sources"].items():
        p = base / STORE_DIR / name
        if not p.is_file():
            raise Refused(f"the site has no {STORE_DIR}/{name}; reload the page")
        blob = p.read_bytes()
        if hashlib.sha256(blob).hexdigest() != sha:
            raise Refused(f"the site's {STORE_DIR}/{name} isn't the pinned image; reload the page")
        sources[name] = blob
    entries = []
    for name, data in mrb_livearea.make_livearea_files(sources, cfg, log=log).items():
        vpk_name = livearea.FLAT_LIVEAREA_MAP[name]
        dst = Path(out_dir) / vpk_name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        entries.append([vpk_name, "out", str(dst)])
    return entries


def make_trophies(base_dir, out_dir, log=print):
    """Packs `sce_sys/trophy/MRBR00001_00/TROPHY.TRP` from staged `base/trophies.json` + `base/trophy_icons.zip`."""
    import mrb_trophies

    base = Path(base_dir)
    if not (base / "trophies.json").is_file():
        raise Refused("the site has no trophies.json; reload the page")
    trp_bytes = mrb_trophies.build_trp_from_web_base(base, log=log)
    vpk_name = f"sce_sys/trophy/{mrb_trophies.NP_COMM_ID}/TROPHY.TRP"
    dst = Path(out_dir) / vpk_name
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(trp_bytes)
    return [[vpk_name, "out", str(dst)]]


def build(game_dir, base_dir, out_dir, log=print, progress=lambda f, t: None, only_textures=None):
    """Builds all VPK data, LiveArea art, and trophy entries from the mounted Steam install + decrypted base.

    Returns {"entries": [[vpk_path, "game"|"out", path], ...], "summary": {...}}.
    """
    inputs = check_inputs(game_dir, base_dir, log, progress)
    return finish_build(inputs, out_dir, log, progress, only_textures=only_textures)


def check_inputs(game_dir, base_dir, log, progress):
    """Reject a bad plan or audio stream before starting expensive conversion workers."""
    t_start = time.time()
    game = Path(game_dir)
    steam_data = game / DATA_DIR
    base = Path(base_dir)
    plan = load_plan(base)

    entries_by_how = collections.defaultdict(list)
    for e in plan["data"]:
        entries_by_how[e["how"]].append(e)
    allowed = {"game", "convert", "pack", "required", "first-use", "base-data"}
    unknown = set(entries_by_how) - allowed
    if unknown:
        raise Refused(f"plan.json names files this builder can't make ({sorted(unknown)}); reload the page")

    vpk = []

    # 1. Verify untouched audio stream files (.resource) in place (streamed straight from player disk into VPK).
    progress(0.01, "Checking audio streams")
    steam_index = _index_game_files(steam_data)
    copies = entries_by_how["game"]
    if not copies:
        raise Refused("plan.json has no game audio stream entries; reload the page")
    if not entries_by_how["convert"]:
        raise Refused("plan.json has no convertible Unity 5.3 entries; reload the page")
    base_data_paths = {e["path"].lower() for e in entries_by_how["base-data"]}
    want_base_data = {n.lower() for n in REQUIRED_BASE_DATA}
    if base_data_paths != want_base_data:
        raise Refused(
            f"plan.json base-data entries {sorted(base_data_paths)!r} != required {sorted(want_base_data)!r}; reload the page"
        )
    first_use_paths = [e["path"].lower() for e in entries_by_how["first-use"]]
    if first_use_paths != [FIRST_USE_NAME]:
        raise Refused(f"plan.json must list exactly [{FIRST_USE_NAME!r}] for first-use, got {first_use_paths!r}")
    req_paths = [e["path"].lower() for e in entries_by_how["required"]]
    if req_paths != [REQUIRED_PACK_MARKER]:
        raise Refused(f"plan.json must list exactly [{REQUIRED_PACK_MARKER!r}] for required, got {req_paths!r}")
    total = sum(e["size"] for e in copies) or 1
    done = 0
    t0 = time.time()
    for e in copies:
        src = _resolve_game_file(steam_index, steam_data, e["path"])
        if src is None or not src.is_file():
            raise Refused(f"{DATA_DIR}/{e['path']} is missing")
        if src.stat().st_size != e["size"] or sha256_file(src) != e["sha256"]:
            raise Refused(f"{DATA_DIR}/{e['path']} doesn't match {plan['build']}")
        done += e["size"]
        progress(0.01 + 0.07 * done / total, "Checking audio streams")
        rel_in_game = src.relative_to(game).as_posix()
        vpk.append([f"data/{e['path']}", "game", rel_in_game])
    log(f"{len(copies)} audio/game files verified, {total / 2**20:.1f} MiB ({time.time() - t0:.0f} s)")

    return t_start, steam_data, base, plan, entries_by_how, vpk


def finish_build(inputs, out_dir, log, progress, parts=0, only_textures=None):
    """Use worker outputs if available, otherwise convert locally."""
    t_start, steam_data, base, plan, entries_by_how, vpk = inputs
    out = Path(out_dir)
    out_data = out / "data"
    summary = {"build": plan["build"]}

    # 2. Convert Unity 5.3 serialized files to Unity 6000.3.23f1 (U2 pure-Python converter).
    if parts:
        for e in entries_by_how["convert"]:
            path = out_data / e["path"]
            if path.stat().st_size != e["size"] or sha256_file(path) != e["sha256"]:
                raise Refused(f"invalid converted file from workers: {e['path']}")
            vpk.append([f"data/{e['path']}", "out", str(path)])
    else:
        vpk += convert_data(steam_data, base, out_data, entries_by_how["convert"], log, progress, (0.08, 0.28))

    # 3. Copy U2 metadata & first-use list from decrypted base.
    for e in entries_by_how["base-data"]:
        src = base / e["path"]
        if not src.is_file():
            raise Refused(f"base is missing {e['path']}; reload the page")
        dst = out_data / e["path"]
        _write_checked(dst, src.read_bytes(), e)
        vpk.append([f"data/{e['path']}", "out", str(dst)])
    for e in entries_by_how["first-use"]:
        dst = out_data / e["path"]
        _write_checked(dst, (base / "first-use.txt").read_bytes(), e)
        vpk.append([f"data/{e['path']}", "out", str(dst)])

    # 4. Build Vita texture substitution pack (reading converted serialized files from out_data, .resS from steam_data).
    pack_dir = out_data / "radical-textures"
    if parts:
        manifest_sha, stats = merge_parts(plan, out, parts, progress)
    else:
        manifest_sha, stats = build_texture_pack(
            out_data, steam_data, plan, pack_dir, log, progress, (0.28, 0.94), only_files=only_textures,
        )
    same_manifest = manifest_sha == plan["texture_pack"]["manifest_sha256"]
    summary["texture_pack"] = stats | {"manifest_sha256": manifest_sha, "same_as_command_line": same_manifest}
    log(
        f"texture pack: {stats['textures']} textures, {stats['stored'] / 2**20:.1f} MiB stored, "
        f"manifest {manifest_sha[:12]}... ({'exact match' if same_manifest else 'matching texels & metadata, different LZ4 framing'}; "
        f"{'merge and verification ' if parts else ''}{stats['seconds']:.0f} s)"
    )
    expected_pack_paths = {"radical-textures/manifest.bin"} | {f"radical-textures/{c}".lower() for c in stats["containers"]}
    listed_pack_paths = {e["path"].lower() for e in entries_by_how["pack"]}
    if listed_pack_paths != expected_pack_paths:
        raise Refused(
            f"plan.json texture pack entries {sorted(listed_pack_paths)!r} != expected {sorted(expected_pack_paths)!r}"
        )
    for e in entries_by_how["pack"]:
        p = out_data / e["path"]
        if not p.is_file():
            raise Refused(f"the texture pack has no {e['path']}")
        if same_manifest and sha256_file(p) != e["sha256"]:
            raise Refused(f"{e['path']}: doesn't match the command-line pack")
        vpk.append([f"data/{e['path']}", "out", str(p)])
    for e in entries_by_how["required"]:
        p = out_data / e["path"]
        # Match manifest_sha written by build_texture_pack (identical to command-line when same_manifest).
        req_bytes = (manifest_sha + "\n").encode("ascii")
        if same_manifest:
            _write_checked(p, req_bytes, e)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(req_bytes)
        vpk.append([f"data/{e['path']}", "out", str(p)])

    # 5. LiveArea artwork from pinned store images.
    progress(0.95, "LiveArea art")
    vpk += make_livearea(base, out, log)

    # 6. Native PS Vita trophies (TROPHY.TRP).
    progress(0.98, "PS Vita trophies")
    trophy_entries = make_trophies(base, out, log)
    vpk += trophy_entries
    summary["trophies"] = {
        "path": trophy_entries[0][0],
        "bytes": os.path.getsize(trophy_entries[0][2]),
    }

    names = [v[0] for v in vpk]
    dup = [n for n, c in collections.Counter(n.lower() for n in names).items() if c > 1]
    if dup:
        raise Refused(f"two files named {dup[0]}")
    summary["seconds"] = round(time.time() - t_start, 1)
    summary["data_bytes"] = sum(os.path.getsize(v[2]) if v[1] == "out" else 0 for v in vpk)
    progress(1.0, "Ready to save the VPK")
    return {"entries": vpk, "summary": summary}
