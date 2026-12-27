# Layout after xob0t/rubinite-radical's web/builder.py and xob0t/t2d-radical's web/builder.py (MIT, (c) 2026 xob0t).
"""Builds Mother Russia Bleeds' PS Vita data, texture pack, first-launch shader jobs, LiveArea art, and 34-trophy
TRP in the browser from the player's own Windows copy of the game (docs/web-builder.md).

Zero non-executable game-derived files are hosted or decrypted:
- `layouts-5.3.json` & `layouts-6000.3.json` are extracted client-side from the player's 5.3 `Managed/*.dll` files
  by `convert/cil_layouts.py` (pure-Python ECMA-335 metadata reader);
- `app.info` is derived from the player's `globalgamemanagers` PlayerSettings (ClassID 129);
- `RuntimeInitializeOnLoads.json` and `ScriptingAssemblies.json` are generated from clean-room port constants;
- `radical-first-use.txt` is expanded client-side from plain zero-IP numeric `first-use-hints.json` using the
  player's own `globalgamemanagers` BuildSettings (ClassID 141);
- `cg-jobs.bin` is generated client-side from the converted Unity 6000.3 serialized files + plain `cg/` + plain
  `builtin-cg.json` using Radical's `cg_jobs.py`;
- convertible files, texture substitution jobs, and untouched `.resource` / unskipped `.resS` streams are discovered
  directly from the player's mounted game folder (no pre-baked `plan.json`).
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
from typing import NamedTuple

DATA_DIR = "Mother Russia Bleeds_Data"
STORE_DIR = "store"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
STREAM_SUFFIXES = (".ress", ".resource")
FIRST_USE_NAME = "radical-first-use.txt"
REQUIRED_PACK_MARKER = "radical-textures.required"
LAYOUT_ASSEMBLIES = (
    "Assembly-CSharp",
    "Assembly-CSharp-firstpass",
    "UnityEngine.UI",
    "Rewired_Core",
)
# Clean-room U2 RuntimeInitializeOnLoads.json (MRB's shipped 5.3 game DLLs contain zero
# [RuntimeInitializeOnLoadMethod] attributes; only open-source MrbCompat/MrbDiag carry them).
RUNTIME_INIT_JSON = (
    json.dumps(
        {
            "root": [
                {
                    "assemblyName": "MrbCompat",
                    "nameSpace": "MrbCompat",
                    "className": "Movies",
                    "methodName": "Preload",
                    "loadTypes": 1,
                    "isUnityClass": False,
                },
            ]
        },
        separators=(",", ":"),
    ).encode("utf-8")
)
# Standard deterministic Unity 6000.3 + U2 assembly table (not read by Radical's runtime).
SCRIPTING_ASSEMBLIES = [
    ("UnityEngine.AnimationModule.dll", 16),
    ("UnityEngine.AudioModule.dll", 16),
    ("UnityEngine.CoreModule.dll", 16),
    ("UnityEngine.IMGUIModule.dll", 16),
    ("UnityEngine.InputLegacyModule.dll", 16),
    ("UnityEngine.ParticleSystemModule.dll", 16),
    ("UnityEngine.Physics2DModule.dll", 16),
    ("UnityEngine.PhysicsModule.dll", 16),
    ("UnityEngine.ScreenCaptureModule.dll", 16),
    ("UnityEngine.SharedInternalsModule.dll", 16),
    ("UnityEngine.TextCoreFontEngineModule.dll", 16),
    ("UnityEngine.TextCoreTextEngineModule.dll", 16),
    ("UnityEngine.TextRenderingModule.dll", 16),
    ("UnityEngine.UI.dll", 16),
    ("UnityEngine.UIModule.dll", 16),
    ("UnityEngine.VideoModule.dll", 16),
    ("MRB.Firstpass.dll", 1),
    ("MRB.Game.dll", 1),
    ("MrbCompat.dll", 1),
    ("Rewired_Core.dll", 1),
    ("Rewired_Windows_Lib.dll", 1),
    ("System.Core.dll", 16),
    ("System.dll", 16),
    ("mscorlib.dll", 16),
    ("netstandard.dll", 16),
]
SCRIPTING_ASSEMBLIES_JSON = json.dumps(
    {
        "names": [n for n, _ in SCRIPTING_ASSEMBLIES],
        "types": [t for _, t in SCRIPTING_ASSEMBLIES],
    },
    separators=(",", ":"),
).encode("utf-8")


class Refused(Exception):
    pass


def _ensure_convert_path():
    conv_dir = Path(__file__).resolve().parent / "convert"
    if not conv_dir.is_dir():
        # Desktop test fallback: repo layout tools/upgrade/convert
        alt = Path(__file__).resolve().parents[1] / "tools" / "upgrade" / "convert"
        if alt.is_dir():
            conv_dir = alt
    if conv_dir.is_dir() and str(conv_dir) not in sys.path:
        sys.path.insert(0, str(conv_dir))
    return conv_dir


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
            raise Refused(
                f"game folder contains case-colliding files: "
                f"{index[low].relative_to(root_path).as_posix()!r} and {rel!r}"
            )
        index[low] = p
    return index


def _resolve_game_file(index: dict[str, Path], root: Path, rel: str) -> Path | None:
    direct = Path(root) / rel
    if direct.is_file():
        return direct
    return index.get(rel.replace("\\", "/").lower())


def _canonical_data_dir(game_dir: Path) -> Path:
    game = Path(game_dir)
    direct = game / DATA_DIR
    if direct.is_dir():
        return direct
    for p in sorted(game.iterdir()):
        if p.is_dir() and p.name.lower() == DATA_DIR.lower():
            return p
    return direct


def _managed_dir(steam_data: Path) -> Path:
    direct = steam_data / "Managed"
    if direct.is_dir():
        return direct
    for p in sorted(steam_data.iterdir()):
        if p.is_dir() and p.name.lower() == "managed":
            return p
    return direct


def inspect(game_dir, steam_builds_path, site_build=None):
    """Checks the player's install against the pinned builds in `builds.json` / `steam-builds.json`.

    When `site_build` is None (unified open-source base supporting both Steam and GOG), selects the matching
    build entry by `Assembly-CSharp.dll` SHA-256, then verifies every pinned file in that build.
    Returns {"ok": True, "build": name} or {"ok": False, "error": why}.
    """
    game = Path(game_dir)
    doc = json.loads(Path(steam_builds_path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("format") != 1 or not isinstance(doc.get("builds"), list) or not doc["builds"]:
        return {"ok": False, "error": "This site's builds.json is malformed. Reload the page."}
    for b in doc["builds"]:
        if not isinstance(b, dict) or not isinstance(b.get("name"), str) or not b["name"]:
            return {"ok": False, "error": "This site's builds.json has a malformed build entry. Reload the page."}
        files = b.get("files")
        if not isinstance(files, dict) or not files:
            return {"ok": False, "error": f"This site's builds.json has no file pins for {b['name']}. Reload the page."}
        for rel, sha in files.items():
            if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
                return {"ok": False, "error": f"This site's builds.json has a malformed pin for {rel!r}. Reload the page."}
    try:
        game_index = _index_game_files(game)
    except Refused as e:
        return {"ok": False, "error": str(e)}

    if site_build is not None:
        build = next((b for b in doc["builds"] if b.get("name") == site_build), None)
        if build is None:
            return {"ok": False, "error": f"This site's files don't agree ({site_build} isn't in builds.json). Reload the page."}
    else:
        asm_rel = f"{DATA_DIR}/Managed/Assembly-CSharp.dll"
        asm_path = _resolve_game_file(game_index, game, asm_rel)
        if asm_path is None or not asm_path.is_file():
            return {"ok": False, "error": f"Missing {asm_rel}. Select the Steam or GOG Mother Russia Bleeds folder."}
        asm_sha = sha256_file(asm_path)
        build = next((b for b in doc["builds"] if b["files"].get(asm_rel) == asm_sha), None)
        if build is None:
            supported = " or ".join(b["name"] for b in doc["builds"])
            return {
                "ok": False,
                "error": f"Unsupported copy of Mother Russia Bleeds. Select an unmodified {supported} folder.",
            }

    build_name = build["name"]
    expected = build["files"]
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
                f"Your copy doesn't match {build_name} ({why}). "
                "Verify your game files and select the folder again."
            ),
        }
    # Require every Managed DLL needed by client-side AOT up front (catches incomplete installs before data conversion).
    for dll in ("Assembly-CSharp.dll", "Assembly-CSharp-firstpass.dll", "Rewired_Core.dll",
                "Rewired_Windows_Lib.dll", "UnityEngine.UI.dll"):
        rel = f"{DATA_DIR}/Managed/{dll}"
        if rel not in expected:
            target = _resolve_game_file(game_index, game, rel)
            if target is None or not target.is_file():
                return {
                    "ok": False,
                    "error": f"Your copy doesn't match {build_name} ({rel} is missing). Verify your game files and select the folder again.",
                }
    return {"ok": True, "build": build_name}


def extract_script_layouts(game_dir) -> tuple[bytes, bytes]:
    """Extracts 5.3 and 6000.3 MonoBehaviour field layouts directly from the player's 5.3 `Managed/*.dll`."""
    _ensure_convert_path()
    import cil_layouts
    import scripts as u2_scripts

    managed = _managed_dir(_canonical_data_dir(Path(game_dir)))
    if not managed.is_dir():
        raise Refused(f"{DATA_DIR}/Managed is missing")
    try:
        l53 = cil_layouts.extract_layouts(managed, LAYOUT_ASSEMBLIES, unity6=False)
        l6 = cil_layouts.extract_layouts(managed, LAYOUT_ASSEMBLIES, unity6=True, renames=u2_scripts.ASSEMBLY_RENAMES)
    except (OSError, ValueError, FileNotFoundError) as exc:
        raise Refused(f"failed to read Managed/*.dll script layouts: {exc}") from None
    return (
        json.dumps(l53, separators=(",", ":")).encode("utf-8"),
        json.dumps(l6, separators=(",", ":")).encode("utf-8"),
    )


def derive_app_info(steam_data_dir: Path) -> bytes:
    """Derives `app.info` (`companyName\\nproductName`) from Unity 5.3 PlayerSettings (ClassID 129)."""
    _ensure_convert_path()
    import layouts
    import migrate
    import sfile
    from inventory import SOURCE

    steam_root = Path(steam_data_dir)
    steam_index = _index_game_files(steam_root)
    ggm_path = _resolve_game_file(steam_index, steam_root, "globalgamemanagers")
    if ggm_path is None or not ggm_path.is_file():
        raise Refused(f"{DATA_DIR}/globalgamemanagers is missing")
    sf = sfile.load(ggm_path)
    ps = next((o for o in sf.objects.values() if o.class_id == 129), None)
    if ps is None:
        raise Refused("globalgamemanagers has no PlayerSettings (ClassID 129)")
    v = migrate.read_partial(layouts.node(129, SOURCE), ps.get_raw_data())
    company = v.get("companyName") or ""
    product = v.get("productName") or ""
    if not company or not product:
        raise Refused("PlayerSettings is missing companyName or productName")
    return f"{company}\n{product}".encode("utf-8")


def discover_convertible(steam_data_dir: Path) -> list[dict]:
    """Discovers every Unity 5.3 serialized file in `steam_data_dir` that U2 converts to 6000.3,
    verifying that every BuildSettings scene and serialized external dependency is present."""
    _ensure_convert_path()
    import inventory as conv_inv
    import layouts
    import migrate
    import sfile

    steam_root = Path(steam_data_dir)
    files = conv_inv.data_files(steam_root)
    if not files:
        raise Refused(f"{DATA_DIR} has no convertible Unity 5.3 serialized files")

    by_lower = {f.relative_to(steam_root).as_posix().lower(): f for f in files}
    for req in ("globalgamemanagers", "globalgamemanagers.assets"):
        if req not in by_lower:
            raise Refused(f"{DATA_DIR}/{req} is missing")

    try:
        ggm = sfile.load(by_lower["globalgamemanagers"])
    except Exception as exc:  # noqa: BLE001
        raise Refused(f"{DATA_DIR}/globalgamemanagers is unreadable ({exc})") from None
    bs = next((o for o in ggm.objects.values() if o.class_id == 141), None)
    if bs is None:
        raise Refused(f"{DATA_DIR}/globalgamemanagers has no BuildSettings (ClassID 141)")
    bs_val = migrate.read_partial(layouts.node(141, conv_inv.SOURCE), bs.get_raw_data())
    scenes = bs_val.get("scenes") or bs_val.get("m_Scenes")
    if not isinstance(scenes, list) or not scenes:
        raise Refused(f"{DATA_DIR}/globalgamemanagers BuildSettings declares no scenes")
    for idx in range(len(scenes)):
        level_name = f"level{idx}"
        if level_name not in by_lower:
            raise Refused(
                f"{DATA_DIR}/{level_name} is missing (BuildSettings declares {len(scenes)} scenes)"
            )

    for f in files:
        rel = f.relative_to(steam_root).as_posix()
        try:
            sf = ggm if rel.lower() == "globalgamemanagers" else sfile.load(f)
        except Exception as exc:  # noqa: BLE001
            raise Refused(f"{DATA_DIR}/{rel} is unreadable ({exc})") from None
        for ext in sf.externals:
            ext_path = (ext.path or "").replace("\\", "/").lstrip("/")
            if not ext_path:
                continue
            ext_low = ext_path.lower()
            check_low = ("resources/" + ext_low[len("library/"):]) if ext_low.startswith("library/") else ext_low
            if check_low not in by_lower:
                raise Refused(f"{DATA_DIR}/{ext_path} is missing (referenced by {rel})")

    return [
        {"path": f.relative_to(steam_root).as_posix(), "source_size": f.stat().st_size}
        for f in files
    ]


def _make_u2_context(steam_data_dir: Path, out_data_dir: Path, layouts_53: bytes, layouts_6000: bytes):
    conv_dir = _ensure_convert_path()
    import scripts as u2_scripts
    import stage as u2_stage
    import values as u2_values

    defaults_path = conv_dir / "defaults.json"
    if not defaults_path.is_file():
        defaults_path = Path(u2_stage.__file__).resolve().parent / "defaults.json"
    defaults = u2_values.Defaults(json.loads(defaults_path.read_text(encoding="utf-8")))
    sl = u2_scripts.Layouts(
        layouts_53.decode("utf-8"),
        layouts_6000.decode("utf-8"),
        u2_scripts.ASSEMBLY_RENAMES,
    )
    steam_root = Path(steam_data_dir)
    steam_index = _index_game_files(steam_root)
    out_root = Path(out_data_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    if (steam_root / "globalgamemanagers").is_file() and (steam_root / "globalgamemanagers.assets").is_file():
        return u2_stage.Context(steam_root, defaults, sl), steam_index
    with tempfile.TemporaryDirectory(prefix=".u2-ctx-", dir=str(out_root)) as ctx_tmp_str:
        ctx_dir = Path(ctx_tmp_str)
        for req_name in ("globalgamemanagers", "globalgamemanagers.assets"):
            found = _resolve_game_file(steam_index, steam_root, req_name)
            if found is None or not found.is_file():
                raise Refused(f"{DATA_DIR}/{req_name} is missing")
            (ctx_dir / req_name).write_bytes(found.read_bytes())
        return u2_stage.Context(ctx_dir, defaults, sl), steam_index


def convert_data(steam_data_dir, layouts_53, layouts_6000, out_data_dir, entries, log, progress, frac=(0.08, 0.28)):
    """Runs U2's pure-Python 5.3 -> 6000.3 converter on `entries` using client-extracted script layouts."""
    _ensure_convert_path()
    import stage as u2_stage

    ctx, steam_index = _make_u2_context(steam_data_dir, out_data_dir, layouts_53, layouts_6000)
    out_root = Path(out_data_dir)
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
        dst = out_root / rel
        u2_stage.convert_file(ctx, src, dst)
        converted.append([f"data/{rel}", "out", str(dst)])
        done += e["source_size"]
        progress(lo + (hi - lo) * done / total, f"Converting game data: {i + 1} of {len(entries)}")
    log(f"converted {len(entries)} serialized files (5.3 -> 6000.3) in {time.time() - t0:.0f} s")
    return converted


def _finish_pack(writer, out_dir, by_format, t0):
    import subst

    writer.items.sort(key=lambda it: (it[0].lower(), it[1]))
    manifest = writer.write(out_dir)
    m, digests = subst.verify_pack(manifest)
    got_containers = [cname for cname, _ in m.containers]
    return m, digests[manifest.name], {
        "textures": len(m.textures),
        "containers": got_containers,
        "seconds": round(time.time() - t0, 1),
        "texel_bytes": dict(by_format),
        "stored": sum(s for _, s in m.containers),
    }


def build_texture_pack(converted_data_dir, stream_dir, pack_build, out_dir, log, progress,
                       frac=(0.28, 0.90), only_files=None, inv=None):
    """Discovers every non-readable Texture2D in `converted_data_dir` and builds the Vita texture substitution pack."""
    import subst
    import texture_build

    if inv is None:
        inv = subst.inventory(converted_data_dir)
    textures = [
        t for t in inv["textures"]
        if (only_files is None or t["file"] in only_files)
        and texture_build.substitutable_inventory_entry(t)
    ]
    if not textures:
        return None, None, None, inv["streams"]
    expected_keys = {(t["file"], t["path_id"]) for t in textures}
    jobs = texture_build.plan_jobs(textures, converted_data_dir, only=None, stream_dir=stream_dir)
    writer = subst.Writer(pack_build, lz4=True)
    total = sum(t["info"]["data_size"] for t in textures) or 1
    done_bytes = 0
    t0 = time.time()
    seen = set()
    by_format = collections.Counter()
    lo, hi = frac
    for i, job in enumerate(jobs):
        for key, info, fmt, w, h, mips, texels, decision in texture_build.build_file(job):
            if info is None:
                raise Refused(f"{key[0]} {key[1]} ({decision['name']}): not decoded: {decision['error']}")
            asset = subst.AssetInfo(**info)
            writer.add(key[0], key[1], asset, texture_build.FORMATS[fmt], w, h, mips, texels, approved_readable=False)
            seen.add(key)
            by_format[fmt] += len(texels)
            done_bytes += info["data_size"]
        progress(lo + (hi - lo) * done_bytes / total, f"Textures: {len(seen)} of {len(textures)}")
        if i % 4 == 0 or i == len(jobs) - 1:
            log(f"  {i + 1}/{len(jobs)} jobs, {len(seen)} textures ({time.time() - t0:.0f} s)")
    missing_keys = sorted(expected_keys - seen)
    extra_keys = sorted(seen - expected_keys)
    if missing_keys or extra_keys:
        raise Refused(
            f"texture pack key mismatch: {len(seen)} encoded vs {len(expected_keys)} discovered "
            f"(missing {len(missing_keys)}, unexpected {len(extra_keys)})"
        )
    m, manifest_sha, stats = _finish_pack(writer, out_dir, by_format, t0)
    return m, manifest_sha, stats, inv["streams"]


def split_work(entries, count, stream_sizes=None):
    """Distribute convertible files across `count` workers, scheduling the heaviest bundles first."""
    stream_sizes = stream_sizes or {}
    weights = {}
    for e in entries:
        rel = e["path"]
        # Paired .resS streams (e.g. sharedassets5.assets.resS) estimate texture encoding work for that file.
        ress = stream_sizes.get((rel + ".resS").lower(), 0)
        weights[rel] = 20 * e["source_size"] + ress
    groups = [[] for _ in range(count)]
    loads = [0] * len(groups)
    for name in sorted(weights, key=weights.get, reverse=True):
        i = min(range(len(groups)), key=loads.__getitem__)
        groups[i].append(name)
        loads[i] += weights[name]
    return groups


def _stream_file_sizes(steam_data: Path) -> dict[str, int]:
    out = {}
    if not steam_data.is_dir():
        return out
    for p in steam_data.iterdir():
        if p.is_file() and p.suffix.lower() in STREAM_SUFFIXES:
            out[p.name.lower()] = p.stat().st_size
    return out


class BuildInputs(NamedTuple):
    started: float
    game: Path
    steam_data: Path
    base: Path
    build_name: str
    pack_build: str
    layouts_53: bytes
    layouts_6000: bytes
    entries: list
    prepared: dict


def worker_batches(inputs, count):
    """Partition the coordinator's validated inventory once, preserving conversion order within a batch."""
    entries = inputs.entries
    groups = split_work(entries, count, _stream_file_sizes(inputs.steam_data))
    owner = {name: i for i, group in enumerate(groups) for name in group}
    batches = [[] for _ in groups]
    for entry in entries:
        batches[owner[entry["path"]]].append(entry)
    inputs.prepared["expected_parts"] = [i for i, batch in enumerate(batches) if batch]
    return json.dumps(batches)


def prepare_part(game_dir, layouts_53, layouts_6000, pack_build, out_dir, index, batch_json, log, progress,
                 on_converted):
    """Send converted files to the coordinator before packing textures from the same files locally."""
    import subst
    import texture_build

    entries = json.loads(batch_json)
    if not entries:
        on_converted([])
        return []
    steam = _canonical_data_dir(Path(game_dir))
    data = Path(out_dir) / "data"
    converted = convert_data(steam, layouts_53, layouts_6000, data, entries, log, progress, (0, 0.25))
    on_converted([path for _, _, path in converted])
    paths = []
    pack = Path(out_dir) / f"part-{index}"
    pack.mkdir(parents=True, exist_ok=True)
    inv = subst.inventory(data)
    expected_keys = sorted(
        [t["file"], int(t["path_id"])]
        for t in inv["textures"]
        if texture_build.substitutable_inventory_entry(t)
    )
    m, _sha, stats, streams = build_texture_pack(
        data, steam, pack_build, pack, log, progress, (0.25, 1), inv=inv,
    )
    part_meta = {
        "textures": len(expected_keys),
        "texture_keys": expected_keys,
        "streams": streams,
    }
    meta_path = pack / "part.json"
    meta_path.write_text(json.dumps(part_meta, separators=(",", ":")), encoding="utf-8")
    paths.append(str(meta_path))
    if m is not None and stats is not None:
        paths.extend(str(pack / name) for name in ["manifest.bin", *stats["containers"]])
    progress(1, "Batch complete")
    return paths


def merge_parts(pack_build, out, count, progress, expected_parts=None):
    """Join worker partial packs without recompressing LZ4 blocks, verifying part completeness and stream inventories."""
    import subst

    start = time.time()
    writer = subst.Writer(pack_build)
    seen = set()
    by_format = collections.Counter()
    all_streams = []
    expected_total_textures = 0
    nonempty = set(range(count)) if expected_parts is None else set(expected_parts)
    for i in range(count):
        folder = out / f"part-{i}"
        if i not in nonempty:
            if folder.exists():
                raise Refused(f"unexpected output folder from empty worker batch {i + 1}")
            continue
        meta_file = folder / "part.json"
        if not folder.is_dir() or not meta_file.is_file():
            raise Refused(f"missing texture pack metadata from worker {i + 1}")
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        want_tex = meta.get("textures")
        part_keys_raw = meta.get("texture_keys")
        part_streams = meta.get("streams")
        if (not isinstance(want_tex, int) or isinstance(want_tex, bool) or want_tex < 0
                or not isinstance(part_keys_raw, list) or not isinstance(part_streams, list)):
            raise Refused(f"malformed part metadata from worker {i + 1}")
        part_keys = set()
        for item in part_keys_raw:
            if (not isinstance(item, list) or len(item) != 2
                    or not isinstance(item[0], str) or not isinstance(item[1], int) or isinstance(item[1], bool)):
                raise Refused(f"malformed texture_keys in part metadata from worker {i + 1}")
            key = (item[0], item[1])
            if key in part_keys:
                raise Refused(f"duplicate expected texture {item[0]} {item[1]} from worker {i + 1}")
            part_keys.add(key)
        if len(part_keys) != want_tex:
            raise Refused(
                f"worker {i + 1} texture_keys length {len(part_keys)} != expected count {want_tex}"
            )
        expected_total_textures += want_tex
        all_streams.extend(part_streams)
        meta_file.unlink()
        manifest_file = folder / "manifest.bin"
        if want_tex > 0:
            if not manifest_file.is_file() or not (folder / subst.CONTAINER).is_file():
                raise Refused(f"missing texture pack files from worker {i + 1}")
            manifest = subst.read_manifest(manifest_file.read_bytes())
            if manifest.build != writer.build or [name for name, _ in manifest.containers] != [subst.CONTAINER]:
                raise Refused(f"unexpected texture pack from worker {i + 1}")
            got_keys = {(r.file, r.path_id) for r in manifest.textures}
            if len(manifest.textures) != want_tex or got_keys != part_keys:
                raise Refused(
                    f"worker {i + 1} texture keys mismatch ({len(manifest.textures)} encoded != {want_tex} expected)"
                )
            with (folder / subst.CONTAINER).open("rb") as f:
                for r in manifest.textures:
                    key = (r.file, r.path_id)
                    if key in seen:
                        raise Refused(f"duplicate texture {r.file} {r.path_id}")
                    seen.add(key)
                    f.seek(r.offset)
                    block = f.read(r.stored_size)
                    if hashlib.sha256(block).digest() != r.sha256:
                        raise Refused(f"damaged texture {r.file} {r.path_id}")
                    writer.items.append((r.file, r.path_id, r.asset, r.fmt, r.codec, r.mips, r.width, r.height,
                                         block, r.texel_bytes))
                    by_format[subst.FORMAT_NAMES[r.fmt]] += r.texel_bytes
            (folder / subst.CONTAINER).unlink()
            manifest_file.unlink()
        elif manifest_file.is_file():
            raise Refused(f"unexpected manifest.bin from 0-texture worker {i + 1}")
        folder.rmdir()
        progress(0.28 + 0.42 * (i + 1) / count, "Joining texture packs")
    if len(writer.items) != expected_total_textures:
        raise Refused(f"merged {len(writer.items)} textures != expected {expected_total_textures}")
    progress(0.70, "Verifying texture pack")
    m, manifest_sha, stats = _finish_pack(writer, out / "data" / "radical-textures", by_format, start)
    return m, manifest_sha, stats, all_streams


def make_first_use(base_dir: Path, steam_data_dir: Path, out_data_dir: Path) -> list:
    """Expands plain zero-IP `base/first-use-hints.json` using the player's `globalgamemanagers` BuildSettings."""
    _ensure_convert_path()
    import first_use_hints

    hints_path = Path(base_dir) / "first-use-hints.json"
    if not hints_path.is_file():
        raise Refused("the site has no first-use-hints.json; reload the page")
    doc = json.loads(hints_path.read_text(encoding="utf-8"))
    steam_index = _index_game_files(steam_data_dir)
    if (steam_data_dir / "globalgamemanagers").is_file():
        data = first_use_hints.expand_hints(doc, steam_data_dir)
    else:
        found = _resolve_game_file(steam_index, steam_data_dir, "globalgamemanagers")
        if found is None or not found.is_file():
            raise Refused(f"{DATA_DIR}/globalgamemanagers is missing")
        with tempfile.TemporaryDirectory(prefix=".fu-ggm-", dir=str(out_data_dir)) as tmp_dir:
            (Path(tmp_dir) / "globalgamemanagers").write_bytes(found.read_bytes())
            data = first_use_hints.expand_hints(doc, Path(tmp_dir))
    dst = Path(out_data_dir) / FIRST_USE_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return [[f"data/{FIRST_USE_NAME}", "out", str(dst)]]


def make_cg_jobs(base_dir: Path, out_data_dir: Path, out_dir: Path, log=print) -> tuple[list, int]:
    """Generates `cg-jobs.bin` (RCGJ v1) client-side from converted 6000.3 data + plain `cg/` + `builtin-cg.json`."""
    import cg_jobs

    base = Path(base_dir)
    cg_manifest = base / "cg" / "cg-programs.txt"
    builtin_cg = base / "builtin-cg.json"
    if not cg_manifest.is_file():
        raise Refused("the site has no cg/cg-programs.txt; reload the page")
    if not builtin_cg.is_file():
        raise Refused("the site has no builtin-cg.json; reload the page")
    t0 = time.time()
    jobs = cg_jobs.generate_cg_jobs_from_data_dir(
        out_data_dir,
        cg_manifest=cg_manifest,
        builtin_cg=builtin_cg,
    )
    blob = cg_jobs.encode_cg_jobs(jobs)
    dst = Path(out_dir) / "cg-jobs.bin"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(blob)
    log(f"shader jobs: {len(jobs)} jobs ({len(blob) / 1024:.0f} KiB) generated in {time.time() - t0:.1f} s")
    return [["cg-jobs.bin", "out", str(dst)]], len(jobs)


def make_aot_hints(base_dir: Path, out_data_dir: Path, out_dir: Path, log=print) -> dict:
    """Computes `engine-classes.txt` and `persistent-calls.tsv` client-side from converted 6000.3 data
    for RadicalDn2Cpp's in-browser AOT transpilation (not packed into the VPK)."""
    import engine_classes
    import persistent_calls

    base = Path(base_dir)
    schema_path = base / "typetrees" / "6000.3.23f1.bin"
    if not schema_path.is_file():
        raise Refused("the site has no typetrees/6000.3.23f1.bin; reload the page")

    t0 = time.time()
    names, unreadable = engine_classes.scan(out_data_dir)
    if unreadable:
        first_file, why = unreadable[0]
        raise Refused(f"engine_classes scan failed on {first_file}: {why}")
    class_names = persistent_calls.schema_class_names(schema_path)
    targets, unresolved = persistent_calls.scan(out_data_dir, class_names)
    if unresolved:
        u_file, u_at, u_method, u_why = unresolved[0]
        raise Refused(f"persistent_calls scan unresolved ({u_file}@{u_at} {u_method}: {u_why})")

    hints_dir = Path(out_dir) / "aot-hints"
    hints_dir.mkdir(parents=True, exist_ok=True)
    ec_path = hints_dir / "engine-classes.txt"
    pc_path = hints_dir / "persistent-calls.tsv"
    engine_classes.write_list(names, ec_path)
    persistent_calls.write_tsv(targets, pc_path)
    log(
        f"AOT reflection hints: {len(names)} engine classes, {len(targets)} persistent call targets "
        f"({time.time() - t0:.1f} s)"
    )
    return {
        "engine_classes": str(ec_path),
        "persistent_calls": str(pc_path),
        "engine_class_count": len(names),
        "persistent_call_count": len(targets),
    }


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


def _discover_and_verify_streams(game_dir: Path, steam_data: Path, all_streams: list, skippable: set[str], subst_mod) -> list:
    """Verifies every non-skippable referenced stream exists and covers all referenced byte ranges,
    and returns VPK stream entries for every untouched non-skippable stream file."""
    on_disk = {}
    for p in sorted(steam_data.iterdir()):
        if p.is_file() and p.suffix.lower() in STREAM_SUFFIXES:
            on_disk[p.name.lower()] = (p, p.stat().st_size)

    # Validate every non-skippable referenced stream range (catches missing or truncated .resource / .resS files).
    for ref in all_streams:
        key = subst_mod.stream_key(ref["path"])
        if key in skippable:
            continue
        found = on_disk.get(key)
        if found is None:
            raise Refused(f"{DATA_DIR}/{ref['path']} is missing (referenced by {ref['file']} #{ref['path_id']})")
        _path, fsize = found
        off = int(ref.get("offset", 0))
        sz = int(ref.get("size", 0))
        if off < 0 or sz < 0 or off + sz > fsize:
            raise Refused(
                f"{DATA_DIR}/{found[0].name} is truncated ({fsize} bytes < required {off + sz} "
                f"for {ref['file']} #{ref['path_id']})"
            )

    out = []
    has_audio = False
    for low, (p, _sz) in sorted(on_disk.items()):
        if low in skippable:
            continue
        if p.suffix.lower() == ".resource":
            has_audio = True
        rel_in_game = p.relative_to(game_dir).as_posix()
        out.append([f"data/{p.name}", "game", rel_in_game])
    if not has_audio:
        raise Refused(f"{DATA_DIR} has no audio stream files (.resource)")
    return out


def build(game_dir, base_dir, out_dir, log=print, progress=lambda f, t: None,
          build_name="MRB", pack_build=None, only_textures=None):
    """Builds all VPK data, shader jobs, LiveArea art, and trophy entries locally from the player's install."""
    inputs = check_inputs(game_dir, base_dir, log, progress, build_name=build_name, pack_build=pack_build)
    return finish_build(inputs, out_dir, log, progress, only_textures=only_textures)


def check_inputs(game_dir, base_dir, log, progress, build_name="MRB", pack_build=None):
    """Extracts script layouts and discovers convertible files before launching conversion workers."""
    t_start = time.time()
    game = Path(game_dir)
    steam_data = _canonical_data_dir(game)
    base = Path(base_dir)
    if not steam_data.is_dir():
        raise Refused(f"{DATA_DIR} folder is missing")

    progress(0.02, "Reading script layouts")
    t0 = time.time()
    layouts_53, layouts_6000 = extract_script_layouts(game)
    log(f"extracted 5.3 & 6000.3 script layouts from Managed/*.dll in {time.time() - t0:.1f} s")

    entries = discover_convertible(steam_data)
    effective_pack_build = pack_build or f"web {build_name}"
    return BuildInputs(t_start, game, steam_data, base, build_name, effective_pack_build,
                       layouts_53, layouts_6000, entries, {})


def prepare_art(inputs, out_dir, log):
    """Use the coordinator while workers load Pyodide and convert scenes."""
    base, prepared = inputs.base, inputs.prepared
    prepared["art"] = make_livearea(base, out_dir, log), make_trophies(base, out_dir, log)


def prepare_converted(inputs, out_dir, log, on_hints):
    """Scan the complete Unity 6 tree while workers are still encoding textures."""
    base, entries, prepared = inputs.base, inputs.entries, inputs.prepared
    out = Path(out_dir)
    data = out / "data"
    for entry in entries:
        if not (data / entry["path"]).is_file():
            raise Refused(f"missing converted file from workers: {entry['path']}")
    hints = make_aot_hints(base, data, out, log)
    prepared["hints"] = hints
    on_hints(hints["engine_classes"], hints["persistent_calls"])
    prepared["cg"] = make_cg_jobs(base, data, out, log)


def finish_build(inputs, out_dir, log, progress, parts=0, only_textures=None):
    """Use worker outputs if available, otherwise convert and pack locally, then generate metadata & cg-jobs."""
    import subst

    t_start, game, steam_data, base, build_name, pack_build, layouts_53, layouts_6000, entries, prepared = inputs
    if not parts:
        # Helper startup or packing may have failed after speculative work.
        # The serial retry starts with a clean output directory.
        prepared.clear()
    out = Path(out_dir)
    out_data = out / "data"
    out_data.mkdir(parents=True, exist_ok=True)
    summary = {"build": build_name}
    vpk = []

    # 1. Convert Unity 5.3 serialized files to Unity 6000.3.23f1 (U2 pure-Python converter).
    if parts:
        for e in entries:
            path = out_data / e["path"]
            if not path.is_file():
                raise Refused(f"missing converted file from workers: {e['path']}")
            vpk.append([f"data/{e['path']}", "out", str(path)])
    else:
        vpk += convert_data(steam_data, layouts_53, layouts_6000, out_data, entries, log, progress, (0.06, 0.26))

    # 2. Client-derived Unity 6 player metadata (app.info, RuntimeInitializeOnLoads.json, ScriptingAssemblies.json).
    meta_files = (
        ("app.info", derive_app_info(steam_data)),
        ("RuntimeInitializeOnLoads.json", RUNTIME_INIT_JSON),
        ("ScriptingAssemblies.json", SCRIPTING_ASSEMBLIES_JSON),
    )
    for name, payload in meta_files:
        dst = out_data / name
        dst.write_bytes(payload)
        vpk.append([f"data/{name}", "out", str(dst)])

    # 3. Expand plain zero-IP first-use hints using the player's own globalgamemanagers BuildSettings.
    vpk += make_first_use(base, steam_data, out_data)

    # 4. Build Vita texture substitution pack & compute skippable .resS streams dynamically.
    pack_dir = out_data / "radical-textures"
    if parts:
        manifest, manifest_sha, stats, all_streams = merge_parts(
            pack_build, out, parts, progress, expected_parts=prepared["expected_parts"],
        )
    else:
        manifest, manifest_sha, stats, all_streams = build_texture_pack(
            out_data, steam_data, pack_build, pack_dir, log, progress, (0.26, 0.88), only_files=only_textures,
        )
    if manifest is None or stats is None:
        raise Refused("no Texture2D assets found in converted game data")
    summary["texture_pack"] = stats | {"manifest_sha256": manifest_sha}
    log(
        f"texture pack: {stats['textures']} textures, {stats['stored'] / 2**20:.1f} MiB stored, "
        f"manifest {manifest_sha[:12]}... ({'merge ' if parts else ''}{stats['seconds']:.0f} s)"
    )
    vpk.append(["data/radical-textures/manifest.bin", "out", str(pack_dir / "manifest.bin")])
    for cname in stats["containers"]:
        vpk.append([f"data/radical-textures/{cname}", "out", str(pack_dir / cname)])
    req_path = out_data / REQUIRED_PACK_MARKER
    req_path.write_bytes((manifest_sha + "\n").encode("ascii"))
    vpk.append([f"data/{REQUIRED_PACK_MARKER}", "out", str(req_path)])

    skippable = {s.lower() for s in subst.skippable_streams(manifest, {"streams": all_streams})}
    stream_entries = _discover_and_verify_streams(game, steam_data, all_streams, skippable, subst)
    vpk += stream_entries
    log(f"streams: verified {len(stream_entries)} files, skipping {len(skippable)} substituted .resS files")

    # 5. Generate first-launch shader jobs (cg-jobs.bin) client-side when builtin-cg.json is present.
    if (base / "builtin-cg.json").is_file():
        progress(0.90, "Preparing shader job list")
        cg_entries, n_jobs = prepared.get("cg") or make_cg_jobs(base, out_data, out, log=log)
        vpk += cg_entries
        summary["cg_jobs"] = n_jobs

    # 5b. Compute client-side engine-classes.txt & persistent-calls.tsv for in-browser dn2cpp AOT.
    aot_hints = None
    if (base / "typetrees" / "6000.3.23f1.bin").is_file():
        progress(0.93, "Scanning reflection hints for AOT")
        aot_hints = prepared.get("hints") or make_aot_hints(base, out_data, out, log=log)
        summary["aot_hints"] = {
            "engine_classes": aot_hints["engine_class_count"],
            "persistent_calls": aot_hints["persistent_call_count"],
        }

    # 6. LiveArea artwork from pinned store images.
    progress(0.95, "LiveArea art")
    if "art" not in prepared:
        prepare_art(inputs, out, log)
    livearea_entries, trophy_entries = prepared["art"]
    vpk += livearea_entries

    # 7. Native PS Vita trophies (TROPHY.TRP).
    progress(0.98, "PS Vita trophies")
    vpk += trophy_entries
    summary["trophies"] = {
        "path": trophy_entries[0][0],
        "bytes": os.path.getsize(trophy_entries[0][2]),
    }

    summary["seconds"] = round(time.time() - t_start, 1)
    progress(1.0, "Data & assets ready")
    result = {"entries": vpk, "summary": summary}
    if aot_hints is not None:
        result["aot_hints"] = {
            "engine_classes": aot_hints["engine_classes"],
            "persistent_calls": aot_hints["persistent_calls"],
        }
    return result
