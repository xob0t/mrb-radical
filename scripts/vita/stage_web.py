# Layout after xob0t/t2d-radical and xob0t/rubinite-radical's scripts/vita/stage_web.py (MIT, (c) 2026 xob0t).
"""Stages Mother Russia Bleeds' 100% open-source, zero-encryption browser VPK builder (web/) into a static site.

Nothing from the player's game is ever hosted (encrypted or otherwise). Every file in `web/base/` is a
SHA-256-verified open-source artifact (or Unity 6000.3.23f1 reference module fetched from Unity's public CDN):
  - `param.sfo` & `radical-game.txt` (generated from `radical/pack.json`),
  - `cg/` custom Cg shaders & `builtin-cg.json` (extracted from Radical's C++ shader tables),
  - `first-use-hints.json` (zero-IP numeric preload table validated by `first_use_hints.validate_hints`),
  - `typetrees/6000.3.23f1.bin` (Unity 6000.3.23f1 type-tree schema),
  - `builds.json` (Steam 1390163 & GOG 2.4.0.6 install verification pins),
  - `livearea.json` + `store/*` (SHA-256-pinned Steam store images),
  - `trophies.json` + `trophy_icons.zip` (SHA-256-pinned trophy metadata & icons),
  - `aot/` (`sources.tar.gz`, `unity-6000.tar.gz`, `bcl-win-11.tar.gz`, `headers.tar.gz`, `sdk.tar.gz`,
    `llvm.wasm.gz`, `vita-elf-create.wasm`, and `mrb-aot-wasm/_framework/`).

The browser verifies the player's Steam or GOG copy locally, converts Unity 5.3 -> 6000.3 data, encodes the Vita
texture pack, builds `cg-jobs.bin`, LiveArea art, `TROPHY.TRP`, and compiles `eboot.bin` client-side in WebAssembly,
then streams `MotherRussiaBleeds.vpk` directly to disk.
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
STEAM_BUILDS_PATH = REPO / "radical" / "steam-builds.json"
GOG_BUILDS_PATH = REPO / "radical" / "gog-builds.json"
AOT_TOOLCHAIN_JSON = REPO / "web" / "aot-toolchain.json"
PACK_JSON = REPO / "radical" / "pack.json"
ASSEMBLY = f"{mrb_paths.DATA_DIR_NAME}/Managed/Assembly-CSharp.dll"
LIVEAREA_JSON = REPO / "radical" / "livearea.json"
FIRST_USE_HINTS_PATH = REPO / "radical" / "vita" / "first-use-hints.json"
SCHEMAS = ("6000.3.23f1",)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SITE_MARKERS = ("index.html", ".nojekyll", "web/index.html", "web/py/files.json")
BASE_MARKERS = ("base-manifest.json",)
STORE_DIR = "store"

# Exact Unity 6000.3.23f1 player modules needed by MrbUpgrade.Rewriter + RadicalDn2Cpp.
UNITY_6000_MODULES = (
    "UnityEngine.AnimationModule.dll",
    "UnityEngine.AudioModule.dll",
    "UnityEngine.CoreModule.dll",
    "UnityEngine.IMGUIModule.dll",
    "UnityEngine.InputLegacyModule.dll",
    "UnityEngine.ParticleSystemModule.dll",
    "UnityEngine.Physics2DModule.dll",
    "UnityEngine.PhysicsModule.dll",
    "UnityEngine.ScreenCaptureModule.dll",
    "UnityEngine.SharedInternalsModule.dll",
    "UnityEngine.TextCoreFontEngineModule.dll",
    "UnityEngine.TextCoreTextEngineModule.dll",
    "UnityEngine.TextRenderingModule.dll",
    "UnityEngine.UIModule.dll",
    "UnityEngine.VideoModule.dll",
    "UnityEngine.dll",
)
NETSTANDARD_FACADES = (
    "System.Core.dll",
    "System.Runtime.dll",
    "System.Xml.Linq.dll",
    "System.Xml.dll",
    "System.dll",
    "mscorlib.dll",
    "netstandard.dll",
)

REQUIRED_BASE_FILES = (
    "param.sfo",
    "radical-game.txt",
    "version.txt",
    "builds.json",
    "cg/cg-programs.txt",
    "builtin-cg.json",
    "first-use-hints.json",
    "typetrees/6000.3.23f1.bin",
    "livearea.json",
    "trophies.json",
    "trophy_icons.zip",
    "aot/sources.tar.gz",
    "aot/unity-6000.tar.gz",
    "aot/bcl-win-11.tar.gz",
    "aot/headers.tar.gz",
    "aot/sdk.tar.gz",
    "aot/llvm.wasm.gz",
    "aot/vita-elf-create.wasm",
)

FORBIDDEN_BASE_FILES = frozenset((
    "eboot.bin",
    "eboot.bin.enc",
    "plan.json",
    "first-use.txt",
    "layouts-5.3.json",
    "layouts-6000.3.json",
    "runtimeinitializeonloads.json",
    "scriptingassemblies.json",
    "app.info",
    "cg-jobs.bin",
    "shader-cache.bin",
))

# Python modules copied into web/py/ (site relative path -> this repo's path).
PORT_PY = {
    "builder.py": "web/builder.py",
    "texture_build.py": "tools/textures/texture_build.py",
    "texture_codecs.py": "tools/textures/texture_codecs.py",
    "rules.py": "tools/textures/rules.py",
    "mrb_livearea.py": "tools/mrb_livearea.py",
    "mrb_trophies.py": "tools/mrb_trophies.py",
    "convert/cil_layouts.py": "tools/upgrade/convert/cil_layouts.py",
    "convert/first_use_hints.py": "tools/upgrade/convert/first_use_hints.py",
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
    "cg_jobs.py": "tools/web-builder/cg_jobs.py",
    "unityfs.py": "tools/recovered/unityfs.py",
    "engine_classes.py": "tools/recovered/engine_classes.py",
    "persistent_calls.py": "tools/recovered/persistent_calls.py",
}
RADICAL_JS = (
    "zip_stream.js",
    "worker_helpers.js",
    "wasi_vfs.js",
    "relpack.js",
    "fself.js",
    "aot_tar.js",
    "aot_compile.js",
    "aot_pool.js",
    "aot_worker.js",
)
WEB_FILES = (
    "index.html",
    "style.css",
    "favicon.svg",
    "favicon-rec.svg",
    "app.js",
    "install.js",
    "worker.js",
    "aot_mrb_worker.js",
    "pyrun.js",
    "vpk.js",
    "dxt.js",
)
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
        raise SystemExit(f"{path}: malformed builds json")
    builds = doc.get("builds")
    if not isinstance(builds, list) or not builds:
        raise SystemExit(f"{path}: builds json has no builds")
    for b in builds:
        if not isinstance(b, dict) or not isinstance(b.get("name"), str) or not b["name"]:
            raise SystemExit(f"{path}: malformed build entry")
        files = b.get("files")
        if not isinstance(files, dict) or not files:
            raise SystemExit(f"{path}: build {b['name']!r} has an empty files map")
        for rel, sha in files.items():
            if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
                raise SystemExit(f"{path}: build {b['name']!r} has malformed pin for {rel!r}")
        if ASSEMBLY not in files:
            raise SystemExit(f"{path}: build {b['name']!r} is missing {ASSEMBLY} pin")
    return doc


def combined_builds_doc() -> dict:
    """Combines Steam and GOG install pin lists into one unified builds document."""
    builds = []
    for p in (STEAM_BUILDS_PATH, GOG_BUILDS_PATH):
        doc = load_builds(p)
        builds.extend(doc["builds"])
    return {"format": 1, "builds": builds}


def load_aot_toolchain_pin(path: Path | None = None) -> dict:
    pin_path = AOT_TOOLCHAIN_JSON if path is None else Path(path)
    doc = json.loads(pin_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("format") != 1:
        raise ValueError(f"{pin_path}: malformed aot-toolchain.json")
    artifacts = doc.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ValueError(f"{pin_path}: missing artifacts")
    for req in ("llvm.wasm.gz", "vita-elf-create.wasm", "headers.tar.gz", "sdk.tar.gz", "bcl-win-11.tar.gz"):
        spec = artifacts.get(req)
        if not isinstance(spec, dict) or not _is_nonneg_int(spec.get("size")) or not HEX64_RE.fullmatch(str(spec.get("sha256", ""))):
            raise ValueError(f"{pin_path}: invalid pin for {req}")
    return doc


def verify_install(game_dir: Path, builds_doc: dict | None = None) -> str:
    """Verifies a local Windows MRB game directory against Steam/GOG install pins."""
    doc = combined_builds_doc() if builds_doc is None else builds_doc
    if not isinstance(doc, dict) or doc.get("format") != 1 or not isinstance(doc.get("builds"), list) or not doc["builds"]:
        raise SystemExit("malformed builds document")
    game = Path(game_dir)
    asm = game / ASSEMBLY
    if not asm.is_file():
        raise SystemExit(f"{asm} is missing")
    asm_sha = sha256_file(asm)
    matched = None
    for b in doc["builds"]:
        if not isinstance(b, dict) or not isinstance(b.get("name"), str) or not b["name"]:
            raise SystemExit("malformed build entry in builds document")
        expected = b.get("files")
        if not isinstance(expected, dict) or not expected:
            raise SystemExit(f"build {b['name']!r} has an empty files map")
        for rel, sha in expected.items():
            if not isinstance(rel, str) or not rel or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
                raise SystemExit(f"build {b['name']!r} has malformed pin for {rel!r}")
        if ASSEMBLY not in expected:
            raise SystemExit(f"build {b['name']!r} is missing {ASSEMBLY} pin")
        if expected[ASSEMBLY] == asm_sha:
            matched = b
    if matched is None:
        raise SystemExit(f"{asm} does not match any supported Steam or GOG build")
    mismatches = []
    for rel, want in sorted(matched["files"].items()):
        p = game / rel
        if not p.is_file():
            mismatches.append(f"{rel}: missing")
        else:
            got = sha256_file(p)
            if got != want:
                mismatches.append(f"{rel}: sha256 {got} != expected {want}")
    if mismatches:
        raise SystemExit(
            f"Game install {game} does not match pinned {matched['name']}:\n  " + "\n  ".join(mismatches)
        )
    return matched["name"]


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


def _make_deterministic_tar_gz_bytes(entries: dict[str, bytes]) -> bytes:
    """Packs `{rel_path: bytes}` into a deterministic gzipped POSIX PAX tar archive."""
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for rel in sorted(entries):
            if not _is_safe_rel_path(rel):
                raise ValueError(f"unsafe tar entry path: {rel!r}")
            payload = entries[rel]
            ti = tarfile.TarInfo(name=rel)
            ti.size = len(payload)
            ti.mtime = 0
            ti.mode = 0o644
            ti.uid = 0
            ti.gid = 0
            ti.uname = ""
            ti.gname = ""
            tf.addfile(ti, io.BytesIO(payload))
    gz_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_buf, mtime=0) as gz:
        gz.write(tar_buf.getvalue())
    return gz_buf.getvalue()


def pack_mrb_aot_sources(repo_root: Path = REPO) -> bytes:
    """Packs MRB's open-source C# compat/diag sources and retarget JSON tables into a deterministic tar.gz."""
    root = Path(repo_root)
    entries: dict[str, bytes] = {}
    for name in ("retarget.json", "retarget-u2.json"):
        p = root / "tools" / "upgrade" / "code" / name
        if not p.is_file():
            raise FileNotFoundError(f"missing {p}")
        entries[f"tables/{name}"] = p.read_bytes()
    groups = (
        ("upgrade-compat", root / "tools" / "upgrade" / "compat"),
        ("diag", root / "tools" / "diag"),
        ("compat", root / "radical" / "compat"),
    )
    for prefix, folder in groups:
        cs_files = sorted(folder.glob("*.cs"))
        if not cs_files:
            raise FileNotFoundError(f"no .cs source files in {folder}")
        for p in cs_files:
            entries[f"{prefix}/{p.name}"] = p.read_bytes()
    return _make_deterministic_tar_gz_bytes(entries)


def pack_unity_6000_bundle(unity_runtime_dir: Path) -> bytes:
    """Packs the 16 Unity 6000.3.23f1 player modules + 7 netstandard 2.1 facades into a deterministic tar.gz."""
    root = Path(unity_runtime_dir)
    entries: dict[str, bytes] = {}
    managed_dir = root / "Managed"
    for name in UNITY_6000_MODULES:
        p = managed_dir / name
        if not p.is_file():
            raise FileNotFoundError(f"missing Unity 6000.3 module {p}")
        entries[f"unity-6000/{name}"] = p.read_bytes()
    ns_dir = root / "netstandard"
    for name in NETSTANDARD_FACADES:
        p = ns_dir / name
        if not p.is_file():
            raise FileNotFoundError(f"missing netstandard facade {p}")
        entries[f"netstandard/{name}"] = p.read_bytes()
    return _make_deterministic_tar_gz_bytes(entries)


def _populate_static_site(tmp: Path, radical: Path, bundle: bytes, versions: dict):
    """Writes web/, web/py/ (with packages.zip + files.json), index.html, and .nojekyll into `tmp`."""
    web = tmp / "web"
    web.mkdir(parents=True, exist_ok=True)
    # Unified open-source base/ serves both Steam and GOG builds (eboot.bin is compiled client-side).
    routes = {
        load_builds(path)["builds"][-1]["files"][ASSEMBLY]: "base"
        for path in (STEAM_BUILDS_PATH, GOG_BUILDS_PATH)
    }
    (web / "builds.json").write_text(json.dumps(routes, indent=2) + "\n", encoding="utf-8")
    for name in WEB_FILES:
        shutil.copy2(REPO / "web" / name, web / name)
    shutil.copy2(REPO / "tools" / "web-aot" / "mrb_aot_wasm.mjs", web / "mrb_aot_wasm.mjs")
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


FIXED_AOT_ARTIFACTS = frozenset((
    "aot/sources.tar.gz",
    "aot/unity-6000.tar.gz",
    "aot/bcl-win-11.tar.gz",
    "aot/headers.tar.gz",
    "aot/sdk.tar.gz",
    "aot/llvm.wasm.gz",
    "aot/vita-elf-create.wasm",
))
FW_PREFIX = "aot/mrb-aot-wasm/_framework/"


def _declared_cg_files(cg_programs_path: Path) -> set[str]:
    """Parses `cg/cg-programs.txt` and returns the exact set of declared `cg/*` relative paths."""
    declared = {"cg/cg-programs.txt"}
    text = Path(cg_programs_path).read_text(encoding="utf-8")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("radical-cg-programs"):
            continue
        cols = raw_line.split("\t")
        if cols[0] != "program" or len(cols) < 6:
            raise ValueError(f"{cg_programs_path}: malformed program line {line!r}")
        for col in (cols[4], cols[5]):
            name = col.strip()
            if not name or name == "-":
                continue
            if "/" in name or "\\" in name or name in (".", "..") or not name.endswith(".cg"):
                raise ValueError(f"{cg_programs_path}: unsafe shader filename {name!r}")
            declared.add(f"cg/{name}")
    return declared


def _is_allowed_base_path(rel: str) -> bool:
    """Strict open-source allowlist for `web/base/` matching web/vpk.js."""
    if rel in REQUIRED_BASE_FILES or rel in FIXED_AOT_ARTIFACTS:
        return True
    if rel.startswith("cg/"):
        rest = rel[len("cg/"):]
        return "/" not in rest and (rest == "cg-programs.txt" or rest.endswith(".cg"))
    if rel.startswith(f"{STORE_DIR}/"):
        rest = rel[len(STORE_DIR) + 1:]
        return bool(rest) and "/" not in rest
    if rel.startswith(FW_PREFIX):
        rest = rel[len(FW_PREFIX):]
        return bool(rest) and "/" not in rest and (rest.endswith(".js") or rest.endswith(".wasm"))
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


def validate_base_dir(base_dir: Path, *, radical_root: Path | None = None) -> dict:
    """Validates a 100% open-source format 3 MRB `web/base/` directory against `base-manifest.json`."""
    base = Path(base_dir)
    if _is_link_or_reparse(base) or not base.is_dir():
        raise ValueError(f"{base}: web base must be a real directory")
    manifest_path = base / "base-manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"{manifest_path}: missing base-manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError(f"{manifest_path}: manifest must be a JSON object")
    if manifest.get("format") != 3 or manifest.get("aot_mode") != "browser":
        raise ValueError(
            f"{manifest_path}: expected format 3 browser-AOT base, got format={manifest.get('format')!r}, "
            f"aot_mode={manifest.get('aot_mode')!r}"
        )
    if manifest.get("encryption") is not None:
        raise ValueError(f"{manifest_path}: format 3 open-source base must not declare encryption")
    if manifest.get("title_id") != "MRBR00001":
        raise ValueError(f"{manifest_path}: expected title_id 'MRBR00001', got {manifest.get('title_id')!r}")
    if manifest.get("aot_backend") != "dn2cpp" or manifest.get("layout") != "app0":
        raise ValueError(
            f"{manifest_path}: expected dn2cpp/app0 base, got {manifest.get('aot_backend')!r}/{manifest.get('layout')!r}"
        )
    tc_meta = manifest.get("aot_toolchain")
    llvm_unc = tc_meta.get("llvm_uncompressed") if isinstance(tc_meta, dict) else None
    if (not isinstance(llvm_unc, dict)
            or not _is_nonneg_int(llvm_unc.get("size")) or llvm_unc["size"] <= 0
            or not isinstance(llvm_unc.get("sha256"), str) or not HEX64_RE.fullmatch(llvm_unc["sha256"])):
        raise ValueError(f"{manifest_path}: missing valid aot_toolchain.llvm_uncompressed size/sha256")

    files_list = manifest.get("files")
    if not isinstance(files_list, list) or not files_list:
        raise ValueError(f"{manifest_path}: files list must be non-empty")

    seen_logical = set()
    seen_logical_lower = set()
    served_specs = {}

    for entry in files_list:
        if not isinstance(entry, dict):
            raise ValueError(f"{manifest_path}: malformed file entry")
        if entry.get("encrypted") is not None:
            raise ValueError(f"{manifest_path}: encrypted entries are forbidden in format 3 base")
        rel = entry.get("path")
        size = entry.get("size")
        sha = entry.get("sha256")
        if not _is_safe_rel_path(rel):
            raise ValueError(f"{manifest_path}: unsafe manifest path {rel!r}")
        if not _is_nonneg_int(size) or not isinstance(sha, str) or not HEX64_RE.fullmatch(sha):
            raise ValueError(f"{manifest_path}: invalid size/sha256 for {rel!r}")
        low = rel.lower()
        base_name = low.rsplit("/", 1)[-1]
        if low == "base-manifest.json":
            raise ValueError(f"{manifest_path}: base-manifest.json must not list itself")
        if (low.endswith(".enc") or low.startswith("il2cpp_data/") or low.startswith("shader-cache")
                or low in FORBIDDEN_BASE_FILES or base_name in FORBIDDEN_BASE_FILES):
            raise ValueError(f"{manifest_path}: forbidden game-derived or encrypted entry {rel!r}")
        if not _is_allowed_base_path(rel):
            raise ValueError(f"{manifest_path}: unlisted path {rel!r} not in open-source base allowlist")
        if low in seen_logical_lower:
            raise ValueError(f"{manifest_path}: duplicate manifest path {rel!r}")
        seen_logical.add(rel)
        seen_logical_lower.add(low)
        served_specs[rel] = (size, sha)

    missing = sorted(p for p in REQUIRED_BASE_FILES if p not in seen_logical)
    if missing:
        raise ValueError(f"{manifest_path}: missing required base files: {', '.join(missing)}")
    if f"{FW_PREFIX}dotnet.js" not in seen_logical:
        raise ValueError(f"{manifest_path}: missing {FW_PREFIX}dotnet.js runtime entrypoint")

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

    # Validate param.sfo, zero-IP first-use-hints.json, builtin-cg.json, builds.json, LiveArea, and trophies.
    rad = Path(radical_root).resolve() if radical_root else locate.radical(needs=("web_builder",), exe=False)
    for extra_dir in (str(rad / "tools" / "web-builder"), str(rad / "tools" / "recovered"), str(REPO / "tools" / "upgrade" / "convert")):
        if extra_dir not in sys.path:
            sys.path.insert(0, extra_dir)

    import cg_jobs as rad_cg_jobs
    import export_base as rad_export_base
    import first_use_hints as fu_hints

    sfo_tid = rad_export_base.read_sfo_title_id((base / "param.sfo").read_bytes())
    if sfo_tid != "MRBR00001":
        raise ValueError(f"{base / 'param.sfo'}: TITLE_ID {sfo_tid!r} != 'MRBR00001'")

    try:
        fu_hints.validate_hints(json.loads((base / "first-use-hints.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"{base / 'first-use-hints.json'}: invalid first-use hints ({exc})") from None

    try:
        builtin_cg_doc = rad_cg_jobs.load_builtin_cg(base / "builtin-cg.json")
        if not builtin_cg_doc.programs:
            raise ValueError("missing built-in Cg programs list")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{base / 'builtin-cg.json'}: invalid builtin-cg.json ({exc})") from None

    declared_cg = _declared_cg_files(base / "cg" / "cg-programs.txt")
    actual_cg = {rel for rel in seen_logical if rel.startswith("cg/")}
    if actual_cg != declared_cg:
        extra_cg = sorted(actual_cg - declared_cg)
        missing_cg = sorted(declared_cg - actual_cg)
        raise ValueError(
            f"{base / 'cg'}: shader files do not match cg-programs.txt "
            f"(undeclared={extra_cg}, missing={missing_cg})"
        )

    try:
        builds_doc = load_builds(base / "builds.json")
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    if len(builds_doc["builds"]) < 2:
        raise ValueError(f"{base / 'builds.json'}: expected both Steam and GOG builds")

    try:
        la_cfg = mrb_livearea.load_config(base / "livearea.json")
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    want_store = {f"{STORE_DIR}/{name}": sha for name, (_remote, sha) in la_cfg["sources"].items()}
    actual_store = {rel for rel in seen_logical if rel.startswith(f"{STORE_DIR}/")}
    if actual_store != set(want_store):
        raise ValueError(f"{base}: store images mismatch (expected {sorted(want_store)}, got {sorted(actual_store)})")
    for store_rel, want_sha in sorted(want_store.items()):
        if served_specs[store_rel][1] != want_sha:
            raise ValueError(f"{base / store_rel}: sha256 != livearea.json pin {want_sha}")

    try:
        with zipfile.ZipFile(base / "trophy_icons.zip", "r") as zf:
            bad_zip = zf.testzip()
            if bad_zip is not None:
                raise ValueError(f"{base / 'trophy_icons.zip'}: corrupt archive member {bad_zip!r}")
        mrb_trophies.build_trp_from_web_base(base, log=None)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"{base / 'trophies.json'}: invalid trophy assets ({exc})") from None

    return manifest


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


def stage_open_base(
    base_out_dir: Path,
    *,
    radical_root: Path,
    aot_toolchain_dir: Path,
    mrb_aot_wasm_dir: Path,
    unity_runtime_dir: Path,
    schemas_dir: Path,
    store_images_dir: Path | None = None,
    trophies_cache: Path | None = None,
    offline_trophies: bool = False,
    version: str | None = None,
) -> dict:
    """Stages a 100% open-source, zero-encryption format 3 `web/base/` directory and verifies every file."""
    rad = Path(radical_root).resolve()
    for extra_dir in (str(rad / "tools" / "web-builder"), str(rad / "tools" / "recovered"), str(REPO / "tools" / "upgrade" / "convert")):
        if extra_dir not in sys.path:
            sys.path.insert(0, extra_dir)
    import export_base as rad_export_base
    import export_builtin_cg
    import first_use_hints
    import pack as rad_pack

    dest = _ensure_safe_output_dir(Path(base_out_dir), kind="open web base", marker_files=BASE_MARKERS)
    dest.parent.mkdir(parents=True, exist_ok=True)

    tc_pin = load_aot_toolchain_pin()
    tc_dir = Path(aot_toolchain_dir).resolve()
    wasm_fw_dir = Path(mrb_aot_wasm_dir).resolve()
    if (wasm_fw_dir / "wwwroot" / "_framework").is_dir():
        wasm_fw_dir = wasm_fw_dir / "wwwroot" / "_framework"
    elif (wasm_fw_dir / "_framework").is_dir():
        wasm_fw_dir = wasm_fw_dir / "_framework"
    if not (wasm_fw_dir / "dotnet.js").is_file():
        raise FileNotFoundError(f"missing dotnet.js under {mrb_aot_wasm_dir}")

    schema_src = Path(schemas_dir).resolve() / f"{SCHEMAS[0]}.bin"
    if not schema_src.is_file():
        raise FileNotFoundError(f"missing type-tree schema {schema_src}")

    pack_doc = json.loads(PACK_JSON.read_text(encoding="utf-8"))
    # Create a minimal synthetic GamePack object for export_base.make_packaged_game_txt
    loaded_pack = rad_pack.load(str(REPO / "radical"), pack_file=PACK_JSON.name) if hasattr(rad_pack, "load") and "pack_file" in getattr(rad_pack.load, "__code__", type("x", (), {"co_varnames": ()})()).co_varnames else None
    if loaded_pack is not None:
        game_txt_bytes = rad_export_base.make_packaged_game_txt(
            loaded_pack, layout="app0", texture_pack_rel="data/radical-textures/manifest.bin",
        )
    else:
        v = pack_doc["vita"]
        lines = [
            "# Self-contained VPK configuration (generated by Radical tools/web-builder).",
            f"title_id {v['title_id']}",
            f"title {v['title']}",
            "data app0:/data",
            "schemas app0:/typetrees",
            f"platform {v['platform']}",
            "texture_pack app0:/data/radical-textures/manifest.bin",
            "cg_programs app0:/cg/cg-programs.txt",
        ]
        for k in sorted(v.get("env") or {}):
            lines.append(f"env {k}={v['env'][k]}")
        lines.append("")
        game_txt_bytes = "\n".join(lines).encode("utf-8")

    param_sfo_bytes = rad_export_base.make_param_sfo(pack_doc["vita"]["title"], pack_doc["vita"]["title_id"])
    builtin_cg_bytes = (json.dumps(export_builtin_cg.extract_builtin_cg(rad), separators=(",", ":")) + "\n").encode("utf-8")
    hints_doc = json.loads(FIRST_USE_HINTS_PATH.read_text(encoding="utf-8"))
    first_use_hints.validate_hints(hints_doc)
    hints_bytes = (json.dumps(hints_doc, separators=(",", ":")) + "\n").encode("utf-8")
    builds_bytes = (json.dumps(combined_builds_doc(), indent=2) + "\n").encode("utf-8")
    sources_tar_gz = pack_mrb_aot_sources(REPO)
    unity_tar_gz = pack_unity_6000_bundle(Path(unity_runtime_dir))
    ver_str = version or git_version()
    rad_src_digest = rad_export_base._radical_sources_digest(rad)

    tmp_stage = dest.parent / f".{dest.name}.tmp-{secrets.token_hex(6)}"
    try:
        tmp_stage.mkdir(parents=False, exist_ok=False)
        with tempfile.TemporaryDirectory(prefix=".open-stage-aux-", dir=str(dest.parent)) as aux_str:
            aux = Path(aux_str)
            art = store_images(LIVEAREA_JSON, from_dir=store_images_dir, cache_dir=aux / "store")
            trophies_json, trophy_icons_zip = trophy_assets(
                aux / "trophies", cache_dir=trophies_cache, offline=offline_trophies,
            )

        manifest_files = []

        def record(rel: str, data: bytes):
            p = tmp_stage / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            manifest_files.append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})

        record("param.sfo", param_sfo_bytes)
        record("radical-game.txt", game_txt_bytes)
        record("version.txt", (ver_str + "\n").encode("utf-8"))
        record("builds.json", builds_bytes)
        record("builtin-cg.json", builtin_cg_bytes)
        record("first-use-hints.json", hints_bytes)
        record(f"typetrees/{SCHEMAS[0]}.bin", schema_src.read_bytes())
        record("livearea.json", LIVEAREA_JSON.read_bytes())
        record("trophies.json", trophies_json)
        record("trophy_icons.zip", trophy_icons_zip)
        for name, data in sorted(art.items()):
            record(f"{STORE_DIR}/{name}", data)

        # Copy only cg-programs.txt and the exact .cg shader files declared by it.
        cg_dir = REPO / "radical" / "cg"
        declared_cg = _declared_cg_files(cg_dir / "cg-programs.txt")
        for rel in sorted(declared_cg):
            src = cg_dir / rel[len("cg/"):]
            if not src.is_file():
                raise FileNotFoundError(f"missing declared shader file {src}")
            record(rel, src.read_bytes())

        # Stage MRB AOT source bundle + Unity 6000.3 module bundle.
        record("aot/sources.tar.gz", sources_tar_gz)
        record("aot/unity-6000.tar.gz", unity_tar_gz)

        # Verify & copy pinned open-source Radical AOT toolchain artifacts.
        for dst_name, spec in sorted(tc_pin["artifacts"].items()):
            src = tc_dir / spec["asset"]
            if not src.is_file():
                src = tc_dir / dst_name
            if not src.is_file():
                raise FileNotFoundError(f"missing AOT toolchain artifact {spec['asset']} in {tc_dir}")
            data = src.read_bytes()
            if len(data) != spec["size"]:
                raise ValueError(f"{src}: size {len(data)} != pinned {spec['size']}")
            got_sha = sha256_bytes(data)
            if got_sha != spec["sha256"]:
                raise ValueError(f"{src}: sha256 {got_sha} != pinned {spec['sha256']}")
            record(f"aot/{dst_name}", data)

        # Copy .NET 11 Browser WASM MrbAotWasm runtime (flat .js and .wasm files only; skip sidecars/junk).
        fw_count = 0
        for p in sorted(wasm_fw_dir.iterdir()):
            if not p.is_file() or p.suffix.lower() not in (".js", ".wasm"):
                continue
            record(f"{FW_PREFIX}{p.name}", p.read_bytes())
            fw_count += 1
        if fw_count == 0 or not (tmp_stage / f"{FW_PREFIX}dotnet.js").is_file():
            raise ValueError(f"missing .NET WASM runtime files (dotnet.js / *.wasm) in {wasm_fw_dir}")

        llvm_pin = tc_pin["artifacts"]["llvm.wasm.gz"]
        manifest = {
            "format": 3,
            "aot_mode": "browser",
            "aot_backend": "dn2cpp",
            "layout": "app0",
            "title_id": pack_doc["vita"]["title_id"],
            "provenance": {
                "radical_sources": rad_src_digest,
            },
            "aot_toolchain": {
                "repo": tc_pin["repo"],
                "tag": tc_pin["tag"],
                "sdk_variant": tc_pin["sdk_variant"],
                "llvm_uncompressed": {
                    "size": llvm_pin["uncompressed_size"],
                    "sha256": llvm_pin["uncompressed_sha256"],
                },
            },
            "web": {
                "version": ver_str,
            },
            "files": sorted(manifest_files, key=lambda e: e["path"]),
        }
        (tmp_stage / "base-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        validate_base_dir(tmp_stage, radical_root=rad)
        _replace_dir_atomically(tmp_stage, dest)
        tmp_stage = None
        return manifest
    finally:
        if tmp_stage is not None and tmp_stage.exists():
            shutil.rmtree(tmp_stage, ignore_errors=True)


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
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--assemble-site", metavar="DIR",
                    help="assemble the static site UI + web/py/ bundle (without web/base/) into DIR")
    ap.add_argument("--stage-open-base", metavar="DIR",
                    help="stage a 100%% open-source format 3 web/base/ directory into DIR")
    ap.add_argument("--verify-base", metavar="DIR",
                    help="verify an existing format 3 web/base/ directory")
    ap.add_argument("--radical", help="Radical checkout path")
    ap.add_argument("--aot-toolchain", metavar="DIR", help="directory holding Radical's aot-toolchain-v1 artifacts")
    ap.add_argument("--mrb-aot-wasm", metavar="DIR", help="published tools/web-aot/MrbAotWasm output directory")
    ap.add_argument("--unity-runtime", metavar="DIR", help="directory produced by tools/upgrade/convert/runtime.py")
    ap.add_argument("--schemas", metavar="DIR", help="directory holding 6000.3.23f1.bin")
    ap.add_argument("--store-images", metavar="FOLDER",
                    help="Steam store images from this folder instead of Steam CDN (verified against radical/livearea.json)")
    ap.add_argument("--trophies-cache", metavar="FOLDER", help="cached Steam trophy metadata/icons directory")
    ap.add_argument("--offline-trophies", action="store_true",
                    help="do not hit Steam for trophy metadata; use cache or trophies.lock placeholders")
    ap.add_argument("--version", help="override version string written to version.txt")
    ap.add_argument("--serve", nargs="?", const=8080, type=int, metavar="PORT",
                    help="serve the assembled site on 127.0.0.1:PORT")
    a = ap.parse_args(argv)

    radical = Path(a.radical).resolve() if a.radical else locate.radical(needs=("web_builder",), exe=False)

    if a.verify_base:
        try:
            manifest = validate_base_dir(Path(a.verify_base), radical_root=radical)
        except (OSError, ValueError) as exc:
            sys.exit(f"refusing web base {a.verify_base}: {exc}")
        print(
            f"Verified open-source base {a.verify_base}: {len(manifest['files'])} files "
            f"(title {manifest['title_id']}, format {manifest['format']}, aot_mode {manifest['aot_mode']})",
            flush=True,
        )
        return 0

    site_out = None
    if a.assemble_site:
        try:
            site_out = assemble_site(Path(a.assemble_site), radical_root=radical)
        except (OSError, ValueError) as exc:
            sys.exit(f"refusing --assemble-site {a.assemble_site}: {exc}")
        print(f"assembled static site into {site_out}", flush=True)

    if a.stage_open_base:
        for flag, val in (
            ("--aot-toolchain", a.aot_toolchain),
            ("--mrb-aot-wasm", a.mrb_aot_wasm),
            ("--unity-runtime", a.unity_runtime),
            ("--schemas", a.schemas),
        ):
            if not val:
                sys.exit(f"--stage-open-base requires {flag}")
        try:
            manifest = stage_open_base(
                Path(a.stage_open_base),
                radical_root=radical,
                aot_toolchain_dir=Path(a.aot_toolchain),
                mrb_aot_wasm_dir=Path(a.mrb_aot_wasm),
                unity_runtime_dir=Path(a.unity_runtime),
                schemas_dir=Path(a.schemas),
                store_images_dir=Path(a.store_images) if a.store_images else None,
                trophies_cache=Path(a.trophies_cache) if a.trophies_cache else None,
                offline_trophies=bool(a.offline_trophies),
                version=a.version,
            )
        except (OSError, ValueError) as exc:
            sys.exit(f"refusing --stage-open-base {a.stage_open_base}: {exc}")
        total_bytes = sum(e["size"] for e in manifest["files"])
        print(
            f"staged {len(manifest['files'])} open-source base files ({total_bytes / 2**20:.1f} MiB) into {a.stage_open_base}",
            flush=True,
        )

    if a.serve is not None:
        serve(site_out or DEFAULT_OUT, a.serve)
    return 0


if __name__ == "__main__":
    sys.exit(main())
