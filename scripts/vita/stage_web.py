# Layout after xob0t/t2d-radical and xob0t/rubinite-radical's scripts/vita/stage_web.py (MIT, (c) 2026 xob0t).
"""Stages MRB's browser VPK builder (web/) with its provenance-verified, encrypted Vita base into work/web-site/
(docs/web-builder.md).

    RADICAL_ROOT=<radical> python -I scripts/vita/stage_web.py --staged <folder holding Mother Russia Bleeds_Data>
        [--vpk work/radical/recovered-build/armv7-dn2cpp/vpk/radical_vita_game.vpk]
        [--pack work/radical/pack] [--u2 work/u2] [--texture-pack work/textures/pack]
        [--schemas <radical>/work/typetrees] [--game <Steam MRB folder>] [--out work/web-site]
        [--store-images <folder>] [--trophies-cache <folder>] [--offline-trophies]
        [--allow-stale-radical] [--serve PORT]

Nothing the game ships goes into the site readable: all game-derived files in web/base/ (eboot.bin, shader-cache.bin,
plan.json, first-use.txt, layouts-5.3.json, layouts-6000.3.json, RuntimeInitializeOnLoads.json,
ScriptingAssemblies.json, app.info) are encrypted with Radical's tools/web-builder/base_crypto.py under a key derived
from the player's own shipped Steam Managed/*.dll files (radical/steam-builds.json). The browser derives the same key
from the player's local copy, converts the Unity 5.3 serialized files to Unity 6000.3 with U2's pure-Python converter,
builds the Vita texture pack, composes LiveArea art and TROPHY.TRP, and streams MotherRussiaBleeds.vpk to disk.
"""

import argparse
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))

import locate  # noqa: E402
import mrb_livearea  # noqa: E402
import mrb_trophies  # noqa: E402
import paths as mrb_paths  # noqa: E402

DEFAULT_OUT = REPO / "work" / "web-site"
STEAM_BUILDS_PATH = REPO / "radical" / "steam-builds.json"
LIVEAREA_JSON = REPO / "radical" / "livearea.json"
FIRST_USE_PATH = REPO / "radical" / "vita" / "radical-first-use.txt"
SCHEMAS = ("6000.3.23f1",)
PLAN_FORMAT = 1
TEXTURE_FIELDS = [
    "file", "path_id", "name", "format", "width", "height", "mips",
    "texels_sha256", "source_sha256", "data_size", "inline",
    "asset_width", "asset_height", "texture_format", "mip_count",
    "complete_image_size", "stream_path", "data_offset", "readable",
]
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
STREAM_SUFFIXES = (".ress", ".resource")
BASE_DATA_FILES = ("RuntimeInitializeOnLoads.json", "ScriptingAssemblies.json", "app.info")
STORE_DIR = "store"

# Python modules copied into web/py/ (site relative path -> this repo's path).
PORT_PY = {
    "builder.py": "web/builder.py",
    "texture_build.py": "tools/textures/texture_build.py",
    "texture_codecs.py": "tools/textures/texture_codecs.py",
    "rules.py": "tools/textures/rules.py",
    "mrb_livearea.py": "tools/mrb_livearea.py",
    "mrb_trophies.py": "tools/mrb_trophies.py",
    "convert/inventory.py": "tools/upgrade/convert/inventory.py",
    "convert/layouts.py": "tools/upgrade/convert/layouts.py",
    "convert/md4.py": "tools/upgrade/convert/md4.py",
    "convert/migrate.py": "tools/upgrade/convert/migrate.py",
    "convert/scripts.py": "tools/upgrade/convert/scripts.py",
    "convert/sfile.py": "tools/upgrade/convert/sfile.py",
    "convert/shaderlab.py": "tools/upgrade/convert/shaderlab.py",
    "convert/stage.py": "tools/upgrade/convert/stage.py",
    "convert/values.py": "tools/upgrade/convert/values.py",
    "convert/defaults.json": "tools/upgrade/convert/defaults.json",
}
RADICAL_PY = {
    "subst.py": "tools/texture-subst/subst.py",
    "livearea.py": "tools/web-builder/livearea.py",
    "trp.py": "tools/web-builder/trp.py",
}
RADICAL_JS = ("zip_stream.js", "worker_helpers.js", "base_crypto.js")
WEB_FILES = ("index.html", "style.css", "favicon.svg", "favicon-rec.svg", "app.js", "worker.js", "pyrun.js", "vpk.js")
ENCRYPTED = (
    "eboot.bin",
    "shader-cache.bin",
    "plan.json",
    "first-use.txt",
    "layouts-5.3.json",
    "layouts-6000.3.json",
    "RuntimeInitializeOnLoads.json",
    "ScriptingAssemblies.json",
    "app.info",
)
ENCRYPTED_DIRS = ("shader-cache/",)
PY_PACKAGES = ("UnityPy", "tpk_ar")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_version() -> str:
    r = subprocess.run(["git", "-C", str(REPO), "describe", "--tags", "--always", "--dirty"],
                       capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "dev"


class StoreImagesChanged(SystemExit):
    pass


def load_steam_builds(path: Path = STEAM_BUILDS_PATH) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("format") != 1:
        raise SystemExit(f"{path}: malformed steam-builds.json")
    builds = doc.get("builds")
    if not isinstance(builds, list) or not builds:
        raise SystemExit(f"{path}: steam-builds.json has no builds")
    keys = doc.get("key_files")
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
        raise SystemExit(f"{path}: key_files must be a non-empty list of paths")
    if not any(k.endswith("/Assembly-CSharp.dll") for k in keys):
        raise SystemExit(f"{path}: key_files must include Assembly-CSharp.dll")
    for b in builds:
        if not isinstance(b, dict) or not isinstance(b.get("name"), str) or not b["name"]:
            raise SystemExit(f"{path}: malformed build entry in steam-builds.json")
        files = b.get("files")
        if not isinstance(files, dict) or not files:
            raise SystemExit(f"{path}: build {b['name']!r} has an empty files map")
        for rel, sha in files.items():
            if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
                raise SystemExit(f"{path}: build {b['name']!r} has malformed pin for {rel!r}")
        missing_keys = [k for k in keys if k not in files]
        if missing_keys:
            raise SystemExit(f"{path}: build {b['name']!r} is missing key_files pins: {missing_keys}")
    return doc


def verify_steam_install(game_dir: Path, builds_doc: dict | None = None) -> str:
    """Verifies `game_dir` against the newest pinned Steam build in `radical/steam-builds.json`."""
    if builds_doc is None:
        doc = load_steam_builds()
    else:
        doc = builds_doc
        if not isinstance(doc, dict) or doc.get("format") != 1 or not isinstance(doc.get("builds"), list) or not doc["builds"]:
            raise SystemExit("malformed steam-builds document")
        keys = doc.get("key_files")
        if not isinstance(keys, list) or not keys or not any(isinstance(k, str) and k.endswith("/Assembly-CSharp.dll") for k in keys):
            raise SystemExit("steam-builds document has invalid key_files")
    newest = doc["builds"][-1]
    expected = newest.get("files") if isinstance(newest, dict) else None
    if not isinstance(expected, dict) or not expected:
        raise SystemExit("steam-builds newest build has an empty files map")
    for k in doc["key_files"]:
        if k not in expected:
            raise SystemExit(f"steam-builds newest build is missing key_file pin {k!r}")
    for rel, sha in expected.items():
        if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
            raise SystemExit(f"steam-builds newest build has malformed pin for {rel!r}")
    game = Path(game_dir)
    mismatches = []
    for rel, want in sorted(expected.items()):
        p = game / rel
        if not p.is_file():
            mismatches.append(f"{rel}: missing")
        else:
            got = sha256_file(p)
            if got != want:
                mismatches.append(f"{rel}: sha256 {got} != expected {want}")
    if mismatches:
        raise SystemExit(
            f"Steam install {game} does not match pinned {newest['name']}:\n  " + "\n  ".join(mismatches)
        )
    return newest["name"]


def key_files(builds_path: Path = STEAM_BUILDS_PATH) -> list[str]:
    doc = load_steam_builds(builds_path)
    return sorted(doc["key_files"])


def store_images(livearea_json: Path, from_dir=None, cache_dir=None, opener=None, log=print) -> dict[str, bytes]:
    """Returns `{source_name: bytes}` of MRB's pinned Steam store images, verified against `radical/livearea.json`."""
    cfg = mrb_livearea.load_config(livearea_json)
    fix = (
        "Nothing was staged or deployed; the site already online is unchanged. Inspect the updated image, "
        "update its SHA-256 in radical/livearea.json, verify tools/mrb_livearea.py, and stage again."
    )
    out = {}
    if from_dir is not None:
        folder = Path(from_dir)
        for name, (remote, pinned) in cfg["sources"].items():
            path = next((folder / n for n in (name, remote) if (folder / n).is_file()), None)
            if path is None:
                raise StoreImagesChanged(f"STORE IMAGE MISSING: {folder} has no {name} (Steam's {remote}). {fix}")
            data = path.read_bytes()
            got = sha256_bytes(data)
            if got != pinned:
                raise StoreImagesChanged(
                    f"STORE IMAGE CHANGED: {path} has SHA-256 {got}, radical/livearea.json pins {pinned} "
                    f"for Steam's {remote}. {fix}"
                )
            out[name] = data
        return out
    if cache_dir is None:
        raise ValueError("store_images needs cache_dir to download into")
    try:
        paths_map = mrb_livearea.fetch_sources(cfg, cache_dir, force=True, log=log, opener=opener)
    except mrb_livearea.StoreImageError as e:
        if e.changed:
            url, got = e.changed[0]
            raise StoreImagesChanged(
                f"STORE IMAGE CHANGED: Steam's {e.remote_name} ({url}) has SHA-256 {got}, "
                f"radical/livearea.json pins {e.pinned}. {fix}"
            ) from None
        raise StoreImagesChanged(
            f"STORE IMAGE MISSING: no Steam CDN served {e.remote_name} for app {e.app_id} ("
            + "; ".join(f"{url}: {err}" for url, err in e.failed)
            + "). Nothing was staged or deployed."
        ) from None
    for name, path in paths_map.items():
        data = Path(path).read_bytes()
        if sha256_bytes(data) != cfg["sources"][name][1]:
            raise StoreImagesChanged(f"STORE IMAGE CHANGED: {path} isn't the pinned {name}. {fix}")
        out[name] = data
    return out


def trophy_assets(out_dir: Path, *, cache_dir=None, offline=False) -> tuple[bytes, bytes]:
    dst = Path(out_dir)
    dst.mkdir(parents=True, exist_ok=True)
    meta_path = dst / "trophies.json"
    zip_path = dst / "trophy_icons.zip"
    mrb_trophies.export_meta(
        out_path=meta_path,
        icons_zip=zip_path,
        lock_path=mrb_trophies.DEFAULT_LOCK,
        cache_dir=Path(cache_dir) if cache_dir is not None else None,
        offline=offline,
    )
    return meta_path.read_bytes(), zip_path.read_bytes()


def texture_records(pack_dir: Path, subst):
    import lz4.block

    m = subst.read_manifest((pack_dir / "manifest.bin").read_bytes())
    containers = [(pack_dir / name).read_bytes() for name, _ in m.containers]
    out = []
    for r in m.textures:
        stored = containers[r.container][r.offset:r.offset + r.stored_size]
        texels = lz4.block.decompress(stored, uncompressed_size=r.texel_bytes) if r.codec == subst.CODEC_LZ4 else stored
        out.append([
            r.file, r.path_id, r.asset.name, subst.FORMAT_NAMES[r.fmt], r.width, r.height, r.mips,
            sha256_bytes(texels), r.asset.source_sha256.hex(), r.asset.data_size,
            r.asset.data_kind == subst.INLINE,
            r.asset.width, r.asset.height, r.asset.texture_format, r.asset.mip_count,
            r.asset.complete_image_size, r.asset.stream_path, r.asset.data_offset,
            bool(r.asset.readable),
        ])
    return m, out


def make_plan(staged: Path, steam_game: Path, u2_dir: Path, pack_dir: Path, steam_build: str, subst,
              first_use_path: Path = FIRST_USE_PATH) -> dict:
    """Builds `plan.json` classifying every file of `staged` (`Mother Russia Bleeds_Data`) by how the browser makes it."""
    staging = json.loads((pack_dir / "staging.json").read_text(encoding="utf-8"))
    m, records = texture_records(pack_dir, subst)
    manifest_sha = sha256_file(pack_dir / "manifest.bin")
    if manifest_sha != staging.get("manifest_sha256"):
        raise SystemExit("the texture pack's staging.json is from another pack")
    if staging.get("build") != m.build:
        raise SystemExit(f"texture pack manifest build {m.build!r} != staging.json {staging.get('build')!r}")

    steam_data = Path(steam_game) / mrb_paths.DATA_DIR_NAME
    u2_player_data = Path(u2_dir) / "player" / mrb_paths.DATA_DIR_NAME
    sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
    import inventory as conv_inv

    convertible = {f.relative_to(steam_data).as_posix().lower(): f for f in conv_inv.data_files(steam_data)}
    base_data_map = {n.lower(): n for n in BASE_DATA_FILES}
    if not first_use_path.is_file():
        raise SystemExit(f"missing required first-use list {first_use_path}")
    first_use_sha = sha256_file(first_use_path)
    first_use_size = first_use_path.stat().st_size

    expected_pack = {f"{subst.DEFAULT_FOLDER}/manifest.bin": pack_dir / "manifest.bin"}
    for cname, _csize in m.containers:
        cpath = pack_dir / cname
        if not cpath.is_file():
            raise SystemExit(f"texture pack {pack_dir} is missing container {cname}")
        expected_pack[f"{subst.DEFAULT_FOLDER}/{cname}"] = cpath
    expected_pack_lower = {k.lower(): (k, v) for k, v in expected_pack.items()}
    expected_required_bytes = (manifest_sha + "\n").encode("ascii")

    # Compute the complete expected untouched Steam stream files (matching convert/stage.py's copy_streams(), minus
    # streams left out by the texture pack's staging.json).
    skipped_streams = {s.lower() for s in (staging.get("streams") or ())} | {s.lower() for s in (staging.get("video") or ())}
    expected_game = {}
    for p in sorted(steam_data.iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() not in STREAM_SUFFIXES:
            continue
        low = p.name.lower()
        if low in skipped_streams:
            continue
        expected_game[low] = p.name

    entries = []
    seen_lower = set()
    for p in sorted(Path(staged).rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(staged).as_posix()
        low = rel.lower()
        if low in seen_lower:
            raise SystemExit(f"{staged}: duplicate case-folded staged path {rel!r}")
        seen_lower.add(low)
        e = {"path": rel, "size": p.stat().st_size, "sha256": sha256_file(p)}
        if low.startswith(subst.DEFAULT_FOLDER + "/"):
            if low not in expected_pack_lower:
                raise SystemExit(f"{rel}: unexpected file inside staged {subst.DEFAULT_FOLDER}/")
            _, src_pack = expected_pack_lower[low]
            if e["size"] != src_pack.stat().st_size or e["sha256"] != sha256_file(src_pack):
                raise SystemExit(f"{rel}: staged texture pack file doesn't match {src_pack}")
            e["how"] = "pack"
        elif low == subst.REQUIRED_NAME.lower():
            got_bytes = p.read_bytes()
            if got_bytes != expected_required_bytes:
                raise SystemExit(f"{rel}: staged {subst.REQUIRED_NAME} doesn't match texture pack manifest {manifest_sha[:12]}...")
            e["how"] = "required"
        elif low == "radical-first-use.txt":
            if e["size"] != first_use_size or e["sha256"] != first_use_sha:
                raise SystemExit(f"{rel}: staged first-use list doesn't match {first_use_path}")
            e["how"] = "first-use"
        elif low in base_data_map:
            src_u2 = u2_player_data / base_data_map[low]
            if not src_u2.is_file() or src_u2.stat().st_size != e["size"] or sha256_file(src_u2) != e["sha256"]:
                raise SystemExit(f"{rel}: staged U2 metadata doesn't match {src_u2}")
            e["how"] = "base-data"
        elif low in convertible:
            src_53 = convertible[low]
            e.update(how="convert", source_size=src_53.stat().st_size, source_sha256=sha256_file(src_53))
        else:
            src = steam_data / rel
            if not src.is_file() or src.stat().st_size != e["size"] or sha256_file(src) != e["sha256"]:
                raise SystemExit(f"{rel}: staged, but neither an untouched Steam file nor a U2-converted file")
            e["how"] = "game"
        entries.append(e)

    # Verify completeness: nothing expected may be missing from `staged`.
    missing = []
    for low, (canonical, _) in sorted(expected_pack_lower.items()):
        if low not in seen_lower:
            missing.append(canonical)
    if subst.REQUIRED_NAME.lower() not in seen_lower:
        missing.append(subst.REQUIRED_NAME)
    if "radical-first-use.txt" not in seen_lower:
        missing.append("radical-first-use.txt")
    for name in BASE_DATA_FILES:
        if name.lower() not in seen_lower:
            missing.append(name)
    for low, src_53 in sorted(convertible.items()):
        if low not in seen_lower:
            missing.append(src_53.relative_to(steam_data).as_posix())
    for low, rel in sorted(expected_game.items()):
        if low not in seen_lower:
            missing.append(rel)
    if missing:
        raise SystemExit(
            f"{staged} is incomplete (missing {len(missing)} expected files, e.g. {', '.join(missing[:8])})"
        )

    return {
        "format": PLAN_FORMAT,
        "build": steam_build,
        "texture_pack": {
            "build": m.build,
            "manifest_sha256": manifest_sha,
            "containers": [cname for cname, _ in m.containers],
            "fields": TEXTURE_FIELDS,
            "records": records,
        },
        "data": entries,
    }


def python_bundle() -> tuple[bytes, dict]:
    """Zips the pure-Python packages Pyodide doesn't ship (`UnityPy` without native extensions, `tpk_ar`)."""
    import importlib
    import importlib.metadata as md

    buf = io.BytesIO()
    versions = {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in PY_PACKAGES:
            mod = importlib.import_module(name)
            root = Path(mod.__file__).parent
            for f in sorted(root.rglob("*")):
                if f.is_dir() or "__pycache__" in f.parts or f.suffix in (".pyd", ".so", ".pyc", ".dll"):
                    continue
                info = zipfile.ZipInfo(f"{name}/{f.relative_to(root).as_posix()}", (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, f.read_bytes())
            dist = md.distribution(name)
            versions[name] = dist.version
            for lic in [p for p in (dist.files or []) if "LICENSE" in str(p).upper() or "COPYING" in str(p).upper()]:
                info = zipfile.ZipInfo(f"licenses/{name}/{Path(str(lic)).name}", (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, Path(dist.locate_file(lic)).read_bytes())
    return buf.getvalue(), versions


def encrypt_base(base: Path, manifest: dict, steam_game: Path, base_crypto,
                 builds_path: Path = STEAM_BUILDS_PATH) -> list[str]:
    """Encrypts all game-derived files in `base/` under the key derived from `steam_game`'s pinned Managed DLLs."""
    files = key_files(builds_path)
    master, check = base_crypto.derive_key_from_files(steam_game, files)
    encrypted_lower = {p.lower() for p in ENCRYPTED}
    paths = [
        e["path"] for e in manifest["files"]
        if e["path"].lower() in encrypted_lower or e["path"].lower().startswith("shader-cache")
    ]
    paths_lower = {p.lower() for p in paths}
    required_encrypted = (
        "eboot.bin",
        "plan.json",
        "first-use.txt",
        "layouts-5.3.json",
        "layouts-6000.3.json",
        *BASE_DATA_FILES,
    )
    for must in required_encrypted:
        if must.lower() not in paths_lower:
            raise SystemExit(f"the base has no {must} to encrypt")
    plain = {p: sha256_file(base / p) for p in paths}
    base_crypto.encrypt_base(base, manifest, paths, master, check, files)
    for p in paths:
        if (base / p).exists() or sha256_bytes(base_crypto.decrypt_base_file(base, manifest, p, master)) != plain[p]:
            raise SystemExit(f"base/{p}: the encrypted copy didn't verify")
    return paths


def stage_site(a) -> Path:
    radical = locate.radical(needs=("pipeline", "vita_target", "texture_subst", "web_builder"), exe=False)
    sys.path.insert(0, str(radical / "tools" / "web-builder"))
    sys.path.insert(0, str(radical / "tools" / "texture-subst"))
    import base_crypto
    import export_base
    import subst

    steam_game = (Path(a.game) if a.game else mrb_paths.game()).resolve()
    steam_build = verify_steam_install(steam_game)
    print(f"Steam build identity: {steam_build} ({steam_game})", flush=True)

    vpk = Path(a.vpk).resolve()
    u2_dir = Path(a.u2).resolve()
    pack_dir = Path(a.texture_pack).resolve()
    game_pack_dir = Path(a.pack).resolve() if a.pack else (vpk.parents[3] / "pack").resolve()
    if not (game_pack_dir / "game-pack.json").is_file():
        raise SystemExit(f"no game-pack.json in {game_pack_dir}: pass --pack pointing to the VPK build's pack folder")
    for req in ("layouts-5.3.json", "layouts-6000.3.json"):
        if not (u2_dir / req).is_file():
            raise SystemExit(f"missing {u2_dir / req}: run tools/upgrade/pipeline.py u2 first")
    u2_player_data = u2_dir / "player" / mrb_paths.DATA_DIR_NAME
    for req in BASE_DATA_FILES:
        if not (u2_player_data / req).is_file():
            raise SystemExit(f"missing {u2_player_data / req}: run tools/upgrade/pipeline.py u2 first")

    staged = Path(a.staged).resolve()
    if (staged / mrb_paths.DATA_DIR_NAME).is_dir():
        staged = staged / mrb_paths.DATA_DIR_NAME
    schemas = Path(a.schemas).resolve() if a.schemas else radical / "work" / "typetrees"
    out_cand = Path(a.out).resolve()
    work_roots = [mrb_paths.work().resolve(), (REPO / "work").resolve()]
    work_root = next((r for r in work_roots if out_cand.is_relative_to(r)), work_roots[0])
    forbidden = [vpk.parent, staged, pack_dir, schemas, u2_dir, game_pack_dir, steam_game]
    if a.store_images:
        forbidden.append(Path(a.store_images).resolve())
    if a.trophies_cache:
        forbidden.append(Path(a.trophies_cache).resolve())
    out = export_base.strict_inside_work(a.out, work_root, forbidden_roots=forbidden)
    version = git_version()
    env = dict(os.environ, MRB_RADICAL=str(REPO / "radical"), MRB_CECIL=str(mrb_paths.cecil()))

    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".web-stage-tmp-", dir=str(work_root)) as stage_tmp_str:
        stage_tmp = Path(stage_tmp_str)

        # 1. Verify Steam store images against radical/livearea.json pins before doing slow work.
        art = store_images(LIVEAREA_JSON, from_dir=a.store_images, cache_dir=stage_tmp / "store")
        print(f"store images: {len(art)} checked against radical/livearea.json", flush=True)

        # 2. Export trophy metadata + icons zip.
        trophies_json, trophy_icons_zip = trophy_assets(
            stage_tmp / "trophies", cache_dir=a.trophies_cache, offline=a.offline_trophies,
        )

        # 3. Build plan.json + pure-Python UnityPy/tpk_ar bundle.
        plan = make_plan(staged, steam_game, u2_dir, pack_dir, steam_build, subst)
        player_build = plan["texture_pack"]["build"]
        bundle, versions = python_bundle()

        def populate(tmp: Path):
            web = tmp / "web"
            web.mkdir(parents=True)
            for name in WEB_FILES:
                shutil.copy2(REPO / "web" / name, web / name)
            for name in RADICAL_JS:
                shutil.copy2(radical / "tools" / "web-builder" / name, web / name)

            py = web / "py"
            py.mkdir()
            listing = []
            for site_rel, src_rel in list(PORT_PY.items()) + [(k, None) for k in RADICAL_PY]:
                data = (REPO / src_rel).read_bytes() if src_rel else (radical / RADICAL_PY[site_rel]).read_bytes()
                dst_f = py / site_rel
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                dst_f.write_bytes(data)
                listing.append({"path": site_rel, "size": len(data), "sha256": sha256_bytes(data)})
            (py / "packages.zip").write_bytes(bundle)
            listing.append({"path": "packages.zip", "size": len(bundle), "sha256": sha256_bytes(bundle)})
            (py / "files.json").write_text(json.dumps({"files": listing, "packages": versions}, indent=1) + "\n",
                                           encoding="utf-8")

            base = web / "base"
            manifest = export_base.export_web_base(
                game_pack_dir, vpk, player_build, schemas, SCHEMAS, base, radical_root=radical, version=version,
                require_current_radical=not a.allow_stale_radical, layout="app0", env=env,
            )
            if manifest.get("aot_backend") != "dn2cpp" or manifest.get("layout") != "app0":
                raise SystemExit(
                    f"exported base must be dn2cpp/app0, got {manifest.get('aot_backend')!r}/{manifest.get('layout')!r}"
                )
            if any(e["path"].lower().startswith("il2cpp_data/") for e in manifest.get("files", ())):
                raise SystemExit("exported dn2cpp base must not contain Unity il2cpp_data/ files")
            manifest["player_build"] = player_build
            manifest["build"] = steam_build

            def record(rel: str, data: bytes):
                (base / rel).parent.mkdir(parents=True, exist_ok=True)
                (base / rel).write_bytes(data)
                manifest["files"].append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})

            record("plan.json", (json.dumps(plan, separators=(",", ":")) + "\n").encode("utf-8"))
            record("first-use.txt", FIRST_USE_PATH.read_bytes())
            record("livearea.json", LIVEAREA_JSON.read_bytes())
            record("steam-builds.json", STEAM_BUILDS_PATH.read_bytes())
            record("layouts-5.3.json", (u2_dir / "layouts-5.3.json").read_bytes())
            record("layouts-6000.3.json", (u2_dir / "layouts-6000.3.json").read_bytes())
            for name in BASE_DATA_FILES:
                record(name, (u2_player_data / name).read_bytes())
            record("trophies.json", trophies_json)
            record("trophy_icons.zip", trophy_icons_zip)
            for name, data in sorted(art.items()):
                record(f"{STORE_DIR}/{name}", data)

            manifest["web"] = {"version": version, "python": versions, "stale_radical": bool(a.allow_stale_radical)}
            encrypted = encrypt_base(base, manifest, steam_game, base_crypto)
            print(
                f"encrypted {len(encrypted)} base files ({', '.join(encrypted)}) with key of "
                f"{len(manifest['encryption']['key_files'])} Steam Managed DLLs",
                flush=True,
            )
            (base / "base-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (tmp / "index.html").write_text('<!doctype html><meta http-equiv="refresh" content="0; url=web/">\n',
                                            encoding="utf-8")
            (tmp / ".nojekyll").write_text("", encoding="utf-8")
            return manifest

        manifest = export_base.stage_into_temp_and_swap(out, populate)
    files = [f for f in out.rglob("*") if f.is_file()]
    hows = {}
    for e in plan["data"]:
        hows.setdefault(e["how"], [0, 0])
        hows[e["how"]][0] += 1
        hows[e["how"]][1] += e["size"]
    print(
        f"plan: {len(plan['data'])} data files, {sum(e['size'] for e in plan['data']) / 2**20:.1f} MiB: "
        + ", ".join(f"{k} {n} ({b / 2**20:.1f} MiB)" for k, (n, b) in sorted(hows.items()))
        + f"; {len(plan['texture_pack']['records'])} textures",
        flush=True,
    )
    print(
        f"staged {len(files)} files ({sum(f.stat().st_size for f in files) / 2**20:.1f} MiB) into {out} "
        f"(title {manifest['title_id']}, backend {manifest.get('aot_backend')}, version {version}"
        + (", STALE Radical sources: test site" if a.allow_stale_radical else "") + ")",
        flush=True,
    )
    return out


def serve(site: Path, port_num: int):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port_num), functools.partial(Handler, directory=str(site)))
    print(f"serving {site} at http://127.0.0.1:{port_num}/web/ (Ctrl+C stops)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv=None) -> int:
    work_root = mrb_paths.work()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vpk", default=str(work_root / "radical" / "recovered-build" / "armv7-dn2cpp" / "vpk" / "radical_vita_game.vpk"))
    ap.add_argument("--pack", help="generated pack dir holding game-pack.json (default: <vpk>/../../../pack)")
    ap.add_argument("--u2", default=str(work_root / "u2"), help="U2 work folder holding layouts-*.json and player/")
    ap.add_argument("--staged", required=True, help="folder stage_data.py --local wrote (holding Mother Russia Bleeds_Data)")
    ap.add_argument("--texture-pack", default=str(work_root / "textures" / "pack"))
    ap.add_argument("--schemas", help="Radical type-tree schemas folder (default <radical>/work/typetrees)")
    ap.add_argument("--game", help="Steam Mother Russia Bleeds install (default: auto-detected from Steam)")
    ap.add_argument("--out", default=str(work_root / "web-site"))
    ap.add_argument("--allow-stale-radical", action="store_true",
                    help="export a VPK built from other Radical sources (test site only)")
    ap.add_argument("--store-images", metavar="FOLDER",
                    help="Steam store images from this folder instead of Steam CDN (verified against radical/livearea.json)")
    ap.add_argument("--trophies-cache", metavar="FOLDER", help="cached Steam trophy metadata/icons directory")
    ap.add_argument("--offline-trophies", action="store_true",
                    help="do not hit Steam for trophy metadata; use cache or trophies.lock placeholders")
    ap.add_argument("--serve", nargs="?", const=8080, type=int, metavar="PORT",
                    help="serve the staged site on 127.0.0.1:PORT after staging")
    a = ap.parse_args(argv)
    out = stage_site(a)
    if a.serve is not None:
        serve(out, a.serve)
    return 0


if __name__ == "__main__":
    sys.exit(main())
