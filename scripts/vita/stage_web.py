# Layout after xob0t/t2d-radical and xob0t/rubinite-radical's scripts/vita/stage_web.py (MIT, (c) 2026 xob0t).
"""Stages MRB's browser VPK builder (web/) with its provenance-verified, encrypted Vita base into work/web-site/
(docs/web-builder.md).

    RADICAL_ROOT=<radical> python -I scripts/vita/stage_web.py --staged <folder holding Mother Russia Bleeds_Data>
        [--vpk work/radical/recovered-build/armv7-dn2cpp/vpk/radical_vita_game.vpk]
        [--pack work/radical/pack] [--u2 work/u2] [--texture-pack work/textures/pack]
        [--schemas <radical>/work/typetrees] [--game <Windows game folder>] [--out work/web-site]
        [--store-images <folder>] [--trophies-cache <folder>] [--offline-trophies]
        [--allow-stale-radical] [--serve PORT]

Nothing the game ships goes into the site readable: all game-derived files in web/base/ (eboot.bin, shader-cache.bin,
plan.json, first-use.txt, layouts-5.3.json, layouts-6000.3.json, RuntimeInitializeOnLoads.json,
ScriptingAssemblies.json, app.info) are encrypted with Radical's tools/web-builder/base_crypto.py under a key derived
from the player's own shipped Managed/*.dll files (radical/steam-builds.json). The browser derives the same key
from the player's local copy, converts the Unity 5.3 serialized files to Unity 6000.3 with U2's pure-Python converter,
builds the Vita texture pack, composes LiveArea art and TROPHY.TRP, and streams MotherRussiaBleeds.vpk to disk.
"""

import argparse
import functools
import gzip
import hashlib
import http.server
import io
import json
import os
import posixpath
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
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
DEFAULT_BUNDLE = REPO / "work" / "web-base" / "mrb-web-base.tar.gz"
STEAM_BUILDS_PATH = REPO / "radical" / "steam-builds.json"
GOG_BUILDS_PATH = REPO / "radical" / "gog-builds.json"
ASSEMBLY = f"{mrb_paths.DATA_DIR_NAME}/Managed/Assembly-CSharp.dll"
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
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
RWEB_HEADER = struct.Struct("<4sB3xIQ16s")
RWEB_MAGIC = b"RWEB"
RWEB_VERSION = 1
RWEB_TAG = 16
RWEB_MAX_CHUNK = 64 << 20
SITE_MARKERS = ("index.html", ".nojekyll", "web/index.html", "web/py/files.json")
BASE_MARKERS = ("base-manifest.json",)
STREAM_SUFFIXES = (".ress", ".resource")
BASE_DATA_FILES = ("RuntimeInitializeOnLoads.json", "ScriptingAssemblies.json", "app.info")
STORE_DIR = "store"
REQUIRED_PLAIN_BASE_FILES = (
    "param.sfo",
    "radical-game.txt",
    "version.txt",
    "cg/cg-programs.txt",
    "typetrees/6000.3.23f1.bin",
    "livearea.json",
    "steam-builds.json",
    "trophies.json",
    "trophy_icons.zip",
)
REQUIRED_ENCRYPTED_BASE_FILES = (
    "eboot.bin",
    "plan.json",
    "first-use.txt",
    "layouts-5.3.json",
    "layouts-6000.3.json",
    *BASE_DATA_FILES,
)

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
WEB_FILES = ("index.html", "style.css", "favicon.svg", "favicon-rec.svg", "app.js", "install.js", "worker.js", "pyrun.js", "vpk.js", "dxt.js")
ENCRYPTED = (
    "eboot.bin",
    "shader-cache.bin",
    "cg-jobs.bin",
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


_file_sha256 = sha256_file


def git_version() -> str:
    r = subprocess.run(["git", "-C", str(REPO), "describe", "--tags", "--always", "--dirty"],
                       capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "dev"


class StoreImagesChanged(SystemExit):
    pass


def load_builds(path: Path = STEAM_BUILDS_PATH) -> dict:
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


def install_pins(game: Path) -> Path:
    """Select a pin set by assembly. The full install is still checked before staging."""
    assembly = game / ASSEMBLY
    if assembly.is_file():
        digest = sha256_file(assembly)
        for pins in (STEAM_BUILDS_PATH, GOG_BUILDS_PATH):
            if digest == load_builds(pins)["builds"][-1]["files"][ASSEMBLY]:
                return pins
    raise SystemExit(f"{assembly} is missing or does not match a supported Steam or GOG build")


def verify_install(game_dir: Path, builds_doc: dict | None = None) -> str:
    """Verify every pin of the selected store build."""
    if builds_doc is None:
        doc = load_builds(install_pins(game_dir))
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
            f"Game install {game} does not match pinned {newest['name']}:\n  " + "\n  ".join(mismatches)
        )
    return newest["name"]


def key_files(builds_path: Path = STEAM_BUILDS_PATH) -> list[str]:
    doc = load_builds(builds_path)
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


def make_plan(staged: Path, game_dir: Path, u2_dir: Path, pack_dir: Path, game_build: str, subst,
              first_use_path: Path = FIRST_USE_PATH) -> dict:
    """Builds `plan.json` classifying every file of `staged` (`Mother Russia Bleeds_Data`) by how the browser makes it."""
    staging = json.loads((pack_dir / "staging.json").read_text(encoding="utf-8"))
    m, records = texture_records(pack_dir, subst)
    manifest_sha = sha256_file(pack_dir / "manifest.bin")
    if manifest_sha != staging.get("manifest_sha256"):
        raise SystemExit("the texture pack's staging.json is from another pack")
    if staging.get("build") != m.build:
        raise SystemExit(f"texture pack manifest build {m.build!r} != staging.json {staging.get('build')!r}")

    game_data = Path(game_dir) / mrb_paths.DATA_DIR_NAME
    u2_player_data = Path(u2_dir) / "player" / mrb_paths.DATA_DIR_NAME
    sys.path.insert(0, str(REPO / "tools" / "upgrade" / "convert"))
    import inventory as conv_inv

    convertible = {f.relative_to(game_data).as_posix().lower(): f for f in conv_inv.data_files(game_data)}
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

    # Compute the complete expected untouched game stream files (matching convert/stage.py's copy_streams(), minus
    # streams left out by the texture pack's staging.json).
    skipped_streams = {s.lower() for s in (staging.get("streams") or ())} | {s.lower() for s in (staging.get("video") or ())}
    expected_game = {}
    for p in sorted(game_data.iterdir()):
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
            src = game_data / rel
            if not src.is_file() or src.stat().st_size != e["size"] or sha256_file(src) != e["sha256"]:
                raise SystemExit(f"{rel}: staged, but neither an untouched game file nor a U2-converted file")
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
            missing.append(src_53.relative_to(game_data).as_posix())
    for low, rel in sorted(expected_game.items()):
        if low not in seen_lower:
            missing.append(rel)
    if missing:
        raise SystemExit(
            f"{staged} is incomplete (missing {len(missing)} expected files, e.g. {', '.join(missing[:8])})"
        )

    return {
        "format": PLAN_FORMAT,
        "build": game_build,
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


def encrypt_base(base: Path, manifest: dict, game_dir: Path, base_crypto,
                 builds_path: Path = STEAM_BUILDS_PATH) -> list[str]:
    """Encrypts all game-derived files in `base/` under the key derived from `game_dir`'s pinned Managed DLLs."""
    files = key_files(builds_path)
    master, check = base_crypto.derive_key_from_files(game_dir, files)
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


def _populate_static_site(tmp: Path, radical: Path, bundle: bytes, versions: dict, *, local_pins=None):
    """Writes web/, web/py/ (with packages.zip + files.json), index.html, and .nojekyll into `tmp`."""
    web = tmp / "web"
    web.mkdir(parents=True, exist_ok=True)
    # Local staging serves one release under base/. Pages installs both independently verified bundles.
    pins = {"base": local_pins} if local_pins else {"base": STEAM_BUILDS_PATH, "base-gog": GOG_BUILDS_PATH}
    routes = {load_builds(path)["builds"][-1]["files"][ASSEMBLY]: folder for folder, path in pins.items()}
    (web / "builds.json").write_text(json.dumps(routes, indent=2) + "\n", encoding="utf-8")
    for name in WEB_FILES:
        shutil.copy2(REPO / "web" / name, web / name)
    for name in RADICAL_JS:
        shutil.copy2(radical / "tools" / "web-builder" / name, web / name)

    py = web / "py"
    py.mkdir(exist_ok=True)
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
    (tmp / "index.html").write_text('<!doctype html><meta http-equiv="refresh" content="0; url=web/">\n',
                                    encoding="utf-8")
    (tmp / ".nojekyll").write_text("", encoding="utf-8")


def _is_safe_rel_path(rel: str) -> bool:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return False
    if any(ord(ch) < 32 for ch in rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") or ":" in p for p in parts):
        return False
    return posixpath.normpath(rel) == rel


def _is_nonneg_int(val) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def _is_allowed_plain_base_path(rel: str) -> bool:
    """Explicit plaintext allowlist for `web/base/`: everything else must be encrypted."""
    if rel in REQUIRED_PLAIN_BASE_FILES:
        return True
    if rel.startswith("cg/") or rel.startswith("typetrees/"):
        return True
    if rel.startswith(f"{STORE_DIR}/") and "/" not in rel[len(STORE_DIR) + 1:]:
        return True
    return False


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _ensure_safe_output_dir(dst_dir: Path, *, kind: str, marker_files: tuple[str, ...]) -> Path:
    """Refuses to overwrite roots, cwd, repo ancestors, symlinks/junctions, or arbitrary non-empty directories."""
    abs_raw = Path(os.path.abspath(os.fspath(dst_dir)))
    for cur in (abs_raw, *abs_raw.parents):
        if _is_link_or_reparse(cur):
            raise ValueError(f"refusing to write {kind} through symlink or reparse point: {cur}")
    dst = abs_raw.resolve(strict=False)
    if dst.parent == dst:
        raise ValueError(f"refusing to write {kind} to filesystem root: {dst}")
    cwd = Path.cwd().resolve()
    repo = REPO.resolve()
    try:
        home = Path.home().resolve()
    except RuntimeError:
        home = None
    for protected in (cwd, repo, home):
        if protected is not None and (dst == protected or protected.is_relative_to(dst)):
            raise ValueError(f"refusing to overwrite protected directory {dst} for {kind}")
    if dst.exists():
        if not dst.is_dir():
            raise ValueError(f"destination exists and is not a directory: {dst}")
        if (dst / ".git").exists():
            raise ValueError(f"refusing to overwrite git checkout {dst} for {kind}")
        if any(dst.iterdir()):
            missing = [m for m in marker_files if not (dst / m).is_file()]
            if missing:
                raise ValueError(
                    f"refusing to overwrite non-empty {kind} directory {dst} without expected markers "
                    f"(missing {', '.join(missing)})"
                )
    return dst


def _replace_dir_atomically(src_dir: Path, dst_dir: Path):
    """Atomically swaps `src_dir` into `dst_dir` with rollback on Windows/POSIX."""
    dst = Path(dst_dir)
    if _is_link_or_reparse(dst):
        raise ValueError(f"destination is a symlink or reparse point: {dst}")
    had_dst = dst.exists()
    if had_dst and not dst.is_dir():
        raise ValueError(f"destination exists and is not a directory: {dst}")
    backup = dst.parent / f".{dst.name}.bak-{secrets.token_hex(6)}"
    if had_dst:
        os.replace(dst, backup)
    try:
        os.replace(src_dir, dst)
    except BaseException:
        if had_dst and backup.exists() and not dst.exists():
            os.replace(backup, dst)
        raise
    if had_dst and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def _validate_rweb_file(path: Path, rel: str, expected_plain_size: int, expected_enc_size: int):
    """Verifies a served `.enc` file matches Radical's RWEB v1 header and exact chunk-authenticated length."""
    if expected_enc_size < RWEB_HEADER.size + RWEB_TAG:
        raise ValueError(f"{path}: encrypted size {expected_enc_size} too small for RWEB v1")
    with open(path, "rb") as fh:
        hdr = fh.read(RWEB_HEADER.size)
    if len(hdr) != RWEB_HEADER.size:
        raise ValueError(f"{path}: truncated RWEB header")
    magic, version, chunk_size, plain_size, _salt = RWEB_HEADER.unpack(hdr)
    if magic != RWEB_MAGIC or version != RWEB_VERSION or hdr[5:8] != b"\x00\x00\x00":
        raise ValueError(f"{path}: not a valid RWEB v{RWEB_VERSION} encrypted file for {rel!r}")
    if not 1 <= chunk_size <= RWEB_MAX_CHUNK:
        raise ValueError(f"{path}: RWEB chunk size {chunk_size} out of range for {rel!r}")
    if plain_size != expected_plain_size:
        raise ValueError(f"{path}: RWEB plaintext size {plain_size} != manifest {expected_plain_size} for {rel!r}")
    chunks = max(1, -(-plain_size // chunk_size))
    want_enc = RWEB_HEADER.size + plain_size + chunks * RWEB_TAG
    if expected_enc_size != want_enc:
        raise ValueError(f"{path}: encrypted size {expected_enc_size} != RWEB expected {want_enc} for {rel!r}")


def validate_base_dir(base_dir: Path, *, allow_stale_radical: bool = False) -> dict:
    """Validates an encrypted MRB `web/base/` directory against `base-manifest.json`, browser and security invariants."""
    base = Path(base_dir)
    if _is_link_or_reparse(base) or not base.is_dir():
        raise ValueError(f"{base}: web base must be a real directory")
    manifest_path = base / "base-manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"{manifest_path}: missing base-manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError(f"{manifest_path}: manifest must be a JSON object")
    if manifest.get("format") != 2:
        raise ValueError(f"{manifest_path}: expected encrypted format 2, got {manifest.get('format')!r}")
    if manifest.get("title_id") != "MRBR00001":
        raise ValueError(f"{manifest_path}: expected title_id 'MRBR00001', got {manifest.get('title_id')!r}")
    if manifest.get("aot_backend") != "dn2cpp" or manifest.get("layout") != "app0":
        raise ValueError(
            f"{manifest_path}: expected dn2cpp/app0 base, got {manifest.get('aot_backend')!r}/{manifest.get('layout')!r}"
        )
    build_name = manifest.get("build")
    if not isinstance(build_name, str) or not build_name.strip():
        raise ValueError(f"{manifest_path}: missing or empty build identity")
    prov = manifest.get("provenance")
    if not isinstance(prov, dict):
        raise ValueError(f"{manifest_path}: missing provenance metadata")
    vpk_sha = prov.get("vpk_sha256")
    rad_src = prov.get("radical_sources")
    if not isinstance(vpk_sha, str) or not HEX64_RE.fullmatch(vpk_sha):
        raise ValueError(f"{manifest_path}: invalid provenance.vpk_sha256")
    if not isinstance(rad_src, str) or not rad_src.strip():
        raise ValueError(f"{manifest_path}: invalid provenance.radical_sources")
    web_meta = manifest.get("web")
    if not allow_stale_radical and isinstance(web_meta, dict) and web_meta.get("stale_radical"):
        raise ValueError(f"{manifest_path}: refusing base built with stale Radical sources")

    enc_meta = manifest.get("encryption")
    if not isinstance(enc_meta, dict):
        raise ValueError(f"{manifest_path}: missing encryption metadata")
    if enc_meta.get("format") != 1 or enc_meta.get("cipher") != "AES-256-GCM" or enc_meta.get("kdf") != "HKDF-SHA-256":
        raise ValueError(f"{manifest_path}: unsupported encryption parameters")
    kfiles = enc_meta.get("key_files")
    if not isinstance(kfiles, list) or not kfiles or not all(isinstance(k, str) and _is_safe_rel_path(k) for k in kfiles):
        raise ValueError(f"{manifest_path}: invalid encryption.key_files")
    if not any(k.endswith("/Assembly-CSharp.dll") for k in kfiles):
        raise ValueError(f"{manifest_path}: encryption.key_files must include Assembly-CSharp.dll")
    kcheck = enc_meta.get("key_check")
    if not isinstance(kcheck, str) or not HEX32_RE.fullmatch(kcheck):
        raise ValueError(f"{manifest_path}: invalid encryption.key_check")

    files_list = manifest.get("files")
    if not isinstance(files_list, list) or not files_list:
        raise ValueError(f"{manifest_path}: files list must be non-empty")

    required_enc_lower = {p.lower() for p in REQUIRED_ENCRYPTED_BASE_FILES}
    seen_logical = set()
    seen_logical_lower = set()
    served_by_lower = {}
    served_specs = {}
    encrypted_logical = set()
    encrypted_served = {}

    for entry in files_list:
        if not isinstance(entry, dict):
            raise ValueError(f"{manifest_path}: malformed file entry")
        rel = entry.get("path")
        size = entry.get("size")
        sha = entry.get("sha256")
        if not _is_safe_rel_path(rel):
            raise ValueError(f"{manifest_path}: unsafe manifest path {rel!r}")
        if not _is_nonneg_int(size) or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
            raise ValueError(f"{manifest_path}: invalid size/sha256 for {rel!r}")
        low = rel.lower()
        if low == "base-manifest.json":
            raise ValueError(f"{manifest_path}: base-manifest.json must not list itself")
        if low.startswith("il2cpp_data/"):
            raise ValueError(f"{manifest_path}: dn2cpp base must not contain {rel!r}")
        if low in seen_logical_lower:
            raise ValueError(f"{manifest_path}: duplicate manifest path {rel!r}")
        seen_logical.add(rel)
        seen_logical_lower.add(low)

        must_encrypt = low in required_enc_lower or low == "cg-jobs.bin" or low.startswith("shader-cache")
        enc = entry.get("encrypted")
        if enc is not None:
            if not isinstance(enc, dict):
                raise ValueError(f"{manifest_path}: malformed encrypted metadata for {rel!r}")
            enc_rel = enc.get("path")
            enc_size = enc.get("size")
            enc_sha = enc.get("sha256")
            if not _is_safe_rel_path(enc_rel) or enc_rel.lower() == "base-manifest.json":
                raise ValueError(f"{manifest_path}: unsafe encrypted path {enc_rel!r} for {rel!r}")
            if enc_rel != f"{rel}.enc":
                raise ValueError(f"{manifest_path}: encrypted path {enc_rel!r} must be {rel + '.enc'!r}")
            if enc_rel.lower().startswith("il2cpp_data/"):
                raise ValueError(f"{manifest_path}: dn2cpp base must not contain {enc_rel!r}")
            if not _is_nonneg_int(enc_size) or enc_size < RWEB_HEADER.size + RWEB_TAG or not isinstance(enc_sha, str) or not HEX64_RE.fullmatch(enc_sha):
                raise ValueError(f"{manifest_path}: invalid encrypted size/sha256 for {rel!r}")
            encrypted_logical.add(rel)
            encrypted_served[enc_rel] = (rel, size, enc_size)
            served_rel, served_size, served_sha = enc_rel, enc_size, enc_sha
        else:
            if must_encrypt or not _is_allowed_plain_base_path(rel):
                raise ValueError(f"{manifest_path}: {rel!r} must be encrypted in base")
            served_rel, served_size, served_sha = rel, size, sha

        served_low = served_rel.lower()
        if served_low in served_by_lower:
            raise ValueError(f"{manifest_path}: duplicate served path {served_rel!r}")
        served_by_lower[served_low] = served_rel
        served_specs[served_rel] = (served_size, served_sha)

    missing_enc = sorted(p for p in REQUIRED_ENCRYPTED_BASE_FILES if p not in encrypted_logical)
    if missing_enc:
        raise ValueError(f"{manifest_path}: missing required encrypted base files: {', '.join(missing_enc)}")
    missing_plain = sorted(p for p in REQUIRED_PLAIN_BASE_FILES if p not in seen_logical)
    if missing_plain:
        raise ValueError(f"{manifest_path}: missing required base files: {', '.join(missing_plain)}")

    actual_files = set()
    actual_lower = set()
    for p in base.rglob("*"):
        st = os.lstat(p)
        if _is_link_or_reparse(p):
            raise ValueError(f"{p}: symlinks and reparse points are not allowed in web base")
        if stat.S_ISDIR(st.st_mode):
            continue
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{p}: non-regular file in web base")
        rel = p.relative_to(base).as_posix()
        if not _is_safe_rel_path(rel):
            raise ValueError(f"{p}: unsafe relative path {rel!r}")
        low = rel.lower()
        if low in actual_lower:
            raise ValueError(f"{base}: case-colliding file {rel!r}")
        actual_lower.add(low)
        actual_files.add(rel)

    expected_files = set(served_specs) | {"base-manifest.json"}
    extra = sorted(actual_files - expected_files)
    if extra:
        raise ValueError(f"{base}: unexpected files not listed in base-manifest.json: {', '.join(extra)}")
    absent = sorted(expected_files - actual_files)
    if absent:
        raise ValueError(f"{base}: files listed in base-manifest.json are missing on disk: {', '.join(absent)}")

    for rel, (want_size, want_sha) in sorted(served_specs.items()):
        p = base / rel
        raw_size = p.stat().st_size
        if raw_size != want_size:
            raise ValueError(f"{p}: size {raw_size} != manifest {want_size}")
        got_sha = _file_sha256(p)
        if got_sha != want_sha:
            raise ValueError(f"{p}: sha256 {got_sha} != manifest {want_sha}")
        if rel in encrypted_served:
            logical_rel, plain_size, enc_size = encrypted_served[rel]
            _validate_rweb_file(p, logical_rel, plain_size, enc_size)

    # Validate pre-decryption plaintext inputs consumed by the browser.
    try:
        builds_doc = load_builds(base / "steam-builds.json")
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    if kfiles != sorted(builds_doc["key_files"]):
        raise ValueError(f"{manifest_path}: encryption.key_files must match canonical sorted steam-builds.json key_files")
    if not any(b.get("name") == build_name for b in builds_doc["builds"]):
        raise ValueError(f"{manifest_path}: build {build_name!r} is not present in steam-builds.json")

    try:
        la_cfg = mrb_livearea.load_config(base / "livearea.json")
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    want_store = {f"{STORE_DIR}/{name}": sha for name, (_remote, sha) in la_cfg["sources"].items()}
    actual_store = {rel for rel in seen_logical if rel.startswith(f"{STORE_DIR}/")}
    missing_store = sorted(set(want_store) - actual_store)
    if missing_store:
        raise ValueError(f"{base}: missing required LiveArea store images: {', '.join(missing_store)}")
    extra_store = sorted(actual_store - set(want_store))
    if extra_store:
        raise ValueError(f"{base}: unreferenced LiveArea store images: {', '.join(extra_store)}")
    for store_rel, want_sha in sorted(want_store.items()):
        got_sha = served_specs[store_rel][1]
        if got_sha != want_sha:
            raise ValueError(f"{base / store_rel}: sha256 {got_sha} != livearea.json pin {want_sha}")

    try:
        with zipfile.ZipFile(base / "trophy_icons.zip", "r") as zf:
            bad_zip = zf.testzip()
            if bad_zip is not None:
                raise ValueError(f"{base / 'trophy_icons.zip'}: corrupt archive member {bad_zip!r}")
        mrb_trophies.build_trp_from_web_base(base, log=None)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"{base / 'trophies.json'}: invalid trophy assets ({exc})") from None

    return manifest


def pack_base_bundle(base_dir: Path, bundle_path: Path) -> dict:
    """Validates `base_dir` and packs it deterministically into `<bundle_path>` (.tar.gz) plus `<bundle_path>.sha256`."""
    base = Path(base_dir)
    manifest = validate_base_dir(base)
    files = {e["path"]: e for e in manifest["files"]}
    if any(path.lower().startswith("shader-cache") for path in files):
        raise ValueError("Precompiled shaders are for local builds only. Rebuild with --first-launch-shaders.")
    if "cg-jobs.bin" not in files or not files["cg-jobs.bin"]["size"]:
        raise ValueError("Release bundle needs cg-jobs.bin. Rebuild with --first-launch-shaders.")
    out = Path(bundle_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    served = [
        (entry["encrypted"]["path"] if entry.get("encrypted") else entry["path"])
        for entry in manifest["files"]
    ]
    rel_paths = sorted(served + ["base-manifest.json"])
    tmp_out = out.parent / f".{out.name}.tmp-{secrets.token_hex(6)}"
    try:
        with open(tmp_out, "wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.USTAR_FORMAT) as tf:
                    for rel in rel_paths:
                        data = (base / rel).read_bytes()
                        info = tarfile.TarInfo(name=rel)
                        info.size = len(data)
                        info.mtime = 0
                        info.mode = 0o644
                        info.uid = 0
                        info.gid = 0
                        info.uname = ""
                        info.gname = ""
                        tf.addfile(info, io.BytesIO(data))
        os.replace(tmp_out, out)
    except BaseException:
        if tmp_out.exists():
            tmp_out.unlink()
        raise

    digest = sha256_file(out)
    sha_path = Path(str(out) + ".sha256")
    sha_path.write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    return {
        "bundle": str(out),
        "sha256_file": str(sha_path),
        "sha256": digest,
        "size": out.stat().st_size,
        "files": len(rel_paths),
        "aot_backend": manifest["aot_backend"],
        "title_id": manifest["title_id"],
    }


def parse_sha256_file(sha256_path: Path) -> str:
    """Parses a `<64-hex>  <filename>` checksum sidecar file and returns the lowercase SHA-256 hex digest."""
    lines = [ln.strip() for ln in Path(sha256_path).read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(lines) != 1:
        raise ValueError(f"{sha256_path}: expected 1 checksum line, got {len(lines)}")
    parts = lines[0].split()
    if len(parts) not in (1, 2):
        raise ValueError(f"{sha256_path}: malformed checksum line")
    token = parts[0].lower()
    if not HEX64_RE.fullmatch(token):
        raise ValueError(f"{sha256_path}: invalid SHA-256 digest {token!r}")
    return token


def verify_and_extract_base_bundle(bundle_path: Path, dest_dir: Path, *,
                                   expected_sha256: str | None = None,
                                   sha256_file: Path | None = None, store: str | None = None) -> dict:
    """Verifies a release `mrb-web-base.tar.gz` bundle and atomically extracts it into `dest_dir`."""
    bundle = Path(bundle_path)
    if not bundle.is_file():
        raise ValueError(f"bundle not found: {bundle}")
    want_sha = expected_sha256.lower() if expected_sha256 else None
    if sha256_file is not None:
        file_sha = parse_sha256_file(sha256_file)
        if want_sha and want_sha != file_sha:
            raise ValueError(f"expected_sha256 ({want_sha}) disagrees with {sha256_file} ({file_sha})")
        want_sha = file_sha
    if want_sha is not None:
        if not HEX64_RE.fullmatch(want_sha):
            raise ValueError(f"invalid expected_sha256: {want_sha!r}")
        got_sha = _file_sha256(bundle)
        if got_sha != want_sha:
            raise ValueError(f"{bundle}: sha256 {got_sha} != expected {want_sha}")

    dest = _ensure_safe_output_dir(Path(dest_dir), kind="web base", marker_files=BASE_MARKERS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = dest.parent / f".{dest.name}.tmp-{secrets.token_hex(6)}"
    try:
        tmp_dir.mkdir(parents=False, exist_ok=False)
        seen_lower = set()
        with tarfile.open(bundle, mode="r:gz") as tf:
            for member in tf.getmembers():
                raw_name = member.name
                while raw_name.startswith("./"):
                    raw_name = raw_name[2:]
                if member.isdir():
                    dir_name = raw_name.rstrip("/")
                    if dir_name and dir_name != "." and not _is_safe_rel_path(dir_name):
                        raise ValueError(f"{bundle}: unsafe archive directory path {member.name!r}")
                    continue
                if not member.isreg() or member.issym() or member.islnk():
                    raise ValueError(f"{bundle}: non-regular archive member {member.name!r}")
                name = raw_name
                if not _is_safe_rel_path(name):
                    raise ValueError(f"{bundle}: unsafe archive member path {member.name!r}")
                low = name.lower()
                if low in seen_lower:
                    raise ValueError(f"{bundle}: duplicate archive member {name!r}")
                seen_lower.add(low)
                if low.startswith("il2cpp_data/"):
                    raise ValueError(f"{bundle}: dn2cpp bundle must not contain {name!r}")
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise ValueError(f"{bundle}: unreadable archive member {name!r}")
                out_file = tmp_dir / name
                out_file.parent.mkdir(parents=True, exist_ok=True)
                with open(out_file, "wb") as out_fh:
                    shutil.copyfileobj(extracted, out_fh)

        manifest = validate_base_dir(tmp_dir)
        if store is not None:
            pins = {"steam": STEAM_BUILDS_PATH, "gog": GOG_BUILDS_PATH}.get(store)
            if pins is None:
                raise ValueError(f"unknown store {store!r}")
            expected = load_builds(pins)
            name = expected["builds"][-1]["name"]
            if manifest["build"] != name or load_builds(tmp_dir / "steam-builds.json") != expected:
                raise ValueError(f"expected {name} and its exact file pins for {store}")
        _replace_dir_atomically(tmp_dir, dest)
        tmp_dir = None
        return manifest
    finally:
        if tmp_dir is not None and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


def assemble_site(out_dir: Path, radical_root: Path | None = None) -> Path:
    """Assembles the clean static site UI + web/py/ bundle (without web/base/) into `out_dir`."""
    out = _ensure_safe_output_dir(Path(out_dir), kind="static site", marker_files=SITE_MARKERS)
    radical = Path(radical_root).resolve() if radical_root else locate.radical(needs=("web_builder",), exe=False)
    bundle, versions = python_bundle()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / f".{out.name}.tmp-{secrets.token_hex(6)}"
    try:
        tmp.mkdir(parents=False, exist_ok=False)
        _populate_static_site(tmp, radical, bundle, versions)
        _replace_dir_atomically(tmp, out)
        tmp = None
    finally:
        if tmp is not None and tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return out


def stage_site(a) -> Path:
    radical = locate.radical(needs=("pipeline", "vita_target", "texture_subst", "web_builder"), exe=False)
    sys.path.insert(0, str(radical / "tools" / "web-builder"))
    sys.path.insert(0, str(radical / "tools" / "texture-subst"))
    import base_crypto
    import export_base
    import subst

    game_dir = (Path(a.game) if a.game else mrb_paths.game()).resolve()
    pins = install_pins(game_dir)
    game_build = verify_install(game_dir, load_builds(pins))
    print(f"Game build identity: {game_build} ({game_dir})", flush=True)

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
    forbidden = [vpk.parent, staged, pack_dir, schemas, u2_dir, game_pack_dir, game_dir]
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
        plan = make_plan(staged, game_dir, u2_dir, pack_dir, game_build, subst)
        player_build = plan["texture_pack"]["build"]
        bundle, versions = python_bundle()

        def populate(tmp: Path):
            _populate_static_site(tmp, radical, bundle, versions, local_pins=pins)
            web = tmp / "web"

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
            manifest["build"] = game_build

            def record(rel: str, data: bytes):
                (base / rel).parent.mkdir(parents=True, exist_ok=True)
                (base / rel).write_bytes(data)
                manifest["files"].append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})

            record("plan.json", (json.dumps(plan, separators=(",", ":")) + "\n").encode("utf-8"))
            record("first-use.txt", FIRST_USE_PATH.read_bytes())
            record("livearea.json", LIVEAREA_JSON.read_bytes())
            record("steam-builds.json", pins.read_bytes())
            record("layouts-5.3.json", (u2_dir / "layouts-5.3.json").read_bytes())
            record("layouts-6000.3.json", (u2_dir / "layouts-6000.3.json").read_bytes())
            for name in BASE_DATA_FILES:
                record(name, (u2_player_data / name).read_bytes())
            record("trophies.json", trophies_json)
            record("trophy_icons.zip", trophy_icons_zip)
            for name, data in sorted(art.items()):
                record(f"{STORE_DIR}/{name}", data)

            manifest["web"] = {"version": version, "python": versions, "stale_radical": bool(a.allow_stale_radical)}
            encrypted = encrypt_base(base, manifest, game_dir, base_crypto, pins)
            print(
                f"encrypted {len(encrypted)} base files ({', '.join(encrypted)}) with key of "
                f"{len(manifest['encryption']['key_files'])} Managed DLLs",
                flush=True,
            )
            (base / "base-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            validate_base_dir(base, allow_stale_radical=bool(a.allow_stale_radical))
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
    ap.add_argument("--staged", help="folder stage_data.py --local wrote (holding Mother Russia Bleeds_Data)")
    ap.add_argument("--texture-pack", default=str(work_root / "textures" / "pack"))
    ap.add_argument("--schemas", help="Radical type-tree schemas folder (default <radical>/work/typetrees)")
    ap.add_argument("--game", help="Steam game folder or GOG windows_x64 (default: auto-detected from Steam)")
    ap.add_argument("--out", default=str(work_root / "web-site"))
    ap.add_argument("--allow-stale-radical", action="store_true",
                    help="export a VPK built from other Radical sources (test site only)")
    ap.add_argument("--store-images", metavar="FOLDER",
                    help="Steam store images from this folder instead of Steam CDN (verified against radical/livearea.json)")
    ap.add_argument("--trophies-cache", metavar="FOLDER", help="cached Steam trophy metadata/icons directory")
    ap.add_argument("--offline-trophies", action="store_true",
                    help="do not hit Steam for trophy metadata; use cache or trophies.lock placeholders")
    ap.add_argument("--bundle", nargs="?", const=str(DEFAULT_BUNDLE), metavar="TAR_GZ",
                    help="pack staged web/base/ into a deterministic .tar.gz + .sha256 release asset")
    ap.add_argument("--verify-bundle", metavar="TAR_GZ",
                    help="verify a prebuilt mrb-web-base.tar.gz release asset and extract it to --extract-to")
    ap.add_argument("--store", choices=("steam", "gog"), help="require the expected release pins when verifying a bundle")
    ap.add_argument("--extract-to", metavar="DIR",
                    help="destination directory for --verify-bundle (e.g. site/web/base)")
    ap.add_argument("--sha256-file", metavar="SHA256",
                    help="optional .sha256 sidecar checked by --verify-bundle")
    ap.add_argument("--assemble-site", metavar="DIR",
                    help="assemble the static site UI + web/py/ bundle (without web/base/) into DIR")
    ap.add_argument("--radical", help="Radical checkout path (optional override for --assemble-site)")
    ap.add_argument("--serve", nargs="?", const=8080, type=int, metavar="PORT",
                    help="serve the staged site on 127.0.0.1:PORT after staging")
    a = ap.parse_args(argv)

    if a.bundle and a.allow_stale_radical:
        sys.exit("refusing --bundle with --allow-stale-radical (release bundles must use current Radical sources)")

    if a.verify_bundle:
        if not a.extract_to:
            sys.exit("--verify-bundle requires --extract-to <dir>")
        try:
            manifest = verify_and_extract_base_bundle(
                Path(a.verify_bundle), Path(a.extract_to),
                sha256_file=Path(a.sha256_file) if a.sha256_file else None, store=a.store,
            )
        except (OSError, ValueError, tarfile.TarError) as exc:
            sys.exit(f"refusing web-base bundle {a.verify_bundle}: {exc}")
        print(
            f"Verified and extracted {len(manifest['files'])} base files into {a.extract_to} "
            f"(title {manifest['title_id']}, backend {manifest['aot_backend']})",
            flush=True,
        )
        return 0

    if a.assemble_site:
        try:
            out = assemble_site(Path(a.assemble_site), radical_root=Path(a.radical) if a.radical else None)
        except (OSError, ValueError) as exc:
            sys.exit(f"refusing --assemble-site {a.assemble_site}: {exc}")
        print(f"assembled static site into {out}", flush=True)
        return 0

    if not a.staged:
        sys.exit("--staged is required unless using --verify-bundle or --assemble-site")

    out = stage_site(a)
    if a.bundle:
        bundle_path = Path(a.bundle).resolve()
        base = out / "web" / "base"
        if bundle_path == DEFAULT_BUNDLE.resolve() and load_builds(base / "steam-builds.json") == load_builds(GOG_BUILDS_PATH):
            bundle_path = bundle_path.with_name("mrb-web-base-gog.tar.gz")
        info = pack_base_bundle(base, bundle_path)
        print(
            f"bundled {info['files']} base files -> {info['bundle']} ({info['size'] / 2**20:.2f} MiB, "
            f"sha256={info['sha256'][:12]}...)",
            flush=True,
        )
    if a.serve is not None:
        serve(out, a.serve)
    return 0


if __name__ == "__main__":
    sys.exit(main())
