"""Stages MRB's Unity 6 data and type-tree schema to the Vita host (Vita3K) or a PS Vita console (--console HOST).

Adapted from xob0t/rubinite-radical and xob0t/t2d-radical (MIT, (c) 2026 xob0t) scripts/vita/stage_data.py.

    RADICAL_ROOT=<radical> MRB_PLAYER=<player> python -I scripts/vita/stage_data.py
        [--game <player>] [--schemas <radical>/work/typetrees] [--texture-pack work/textures/pack | --full]
        [--console <host> [--probe]] [--local <dir>] [--dry-run] [--force] [--keep N]

- Stages `Mother Russia Bleeds_Data` without `Managed` and `Plugins` to `ux0:radical-data/mrb/Data` (from
  `radical/pack.json`'s `vita.data`) and the `6000.3.23f1` schema to `ux0:radical-data/mrb/typetrees`.
- Slim by default: includes `radical-textures/` and `radical-textures.required` from `tools/textures/build_pack.py`
  and leaves out every `.resS` stream file that only substituted textures read.
- On the Vita host: uploads to a temp folder, verifies every file's size and SHA-256, and publishes atomically under
  `flock` on `stage-mrb.lock` (writing `ux0:radical-data/mrb/stage.request`, updating symlinks, pruning old versions
  not held by running Vita3K sessions).
- On a real console (`--console HOST`): stages each part inside the console's own lock (`device.wrapper_env(host)`),
  verifies free space and every file's SHA-256 via Radical's console agent, and publishes via `device.publish`.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import posixpath
import shutil
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tools" / "upgrade"))
import locate  # noqa: E402
import paths  # noqa: E402

RADICAL = locate.radical_tools("recovered", "vita", "texture-subst", exe=False,
                               needs=("pipeline", "vita_target", "vita_staging", "texture_subst"))
import pack as packs  # noqa: E402
import subst  # noqa: E402
import vita_staging as staging  # noqa: E402
import vita  # noqa: E402

_spec = importlib.util.spec_from_file_location("mrb_port_build", REPO / "radical" / "build.py")
port_build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(port_build)

TEXTURE_PACK = REPO / "work" / "textures" / "pack"
TEXTURES_DIR = subst.DEFAULT_FOLDER
FIRST_USE_NAME = "radical-first-use.txt"
DEFAULT_FIRST_USE = REPO / "radical" / "vita" / FIRST_USE_NAME
_local_config = None


def local_config():
    global _local_config
    if _local_config is None:
        spec = importlib.util.spec_from_file_location("radical_local_config", RADICAL / "tools" / "local_config.py")
        _local_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_local_config)
    return _local_config


def vita_host():
    lc = local_config()
    try:
        return lc.vita_ssh()
    except lc.Missing as e:
        sys.exit(f"stage_data.py: {e}")


def ux0():
    lc = local_config()
    try:
        return f"{lc.vita_root()}/data/Vita3K/ux0"
    except lc.Missing as e:
        sys.exit(f"stage_data.py: {e}")


def dest():
    return f"{ux0()}/radical-data"


def port_dest():
    return f"{dest()}/mrb"


def request():
    return f"{port_dest()}/stage.request"


def __getattr__(name):
    lazy = {"HOST": vita_host, "UX0": ux0, "DEST": dest, "PORT_DEST": port_dest, "REQUEST": request}
    if name in lazy:
        return lazy[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


SCHEMAS = ("6000.3.23f1",)
LEFT_OUT = ("Managed", "Plugins")
KEEP = staging.KEEP
LOCK_NAME = "stage-mrb"

def is_under(p, root):
    try:
        Path(p).relative_to(root)
        return True
    except ValueError:
        return False


def data_files(root, data):
    data = data.resolve(strict=True)
    if not is_under(data, root):
        sys.exit(f"{data} is outside the install {root}")
    out = []
    for dirpath, dirnames, filenames in os.walk(data):
        d = Path(dirpath)
        if d == data:
            dirnames[:] = [n for n in dirnames if n not in LEFT_OUT]
        dirnames.sort()
        for n in dirnames:
            r = (d / n).resolve()
            if not is_under(r, data):
                sys.exit(f"{d / n} resolves to {r}, outside {data}")
        for n in sorted(filenames):
            f = d / n
            r = f.resolve(strict=True)
            if not is_under(r, data) or not stat.S_ISREG(os.stat(r).st_mode):
                sys.exit(f"{f} resolves to {r}: not a regular file inside {data}")
            out.append((r, (d / n).relative_to(data).as_posix()))
    return out


file_sha256 = staging.file_sha256


def build_stamp(data_dir: Path) -> str:
    managed = data_dir / "Managed"
    files = {f"{paths.DATA_DIR_NAME}/Managed/{f.name}": file_sha256(f) for f in sorted(managed.glob("*.dll"))}
    stamp = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    return f"player {stamp}"


def slim(files, pack_dir, build_name):
    pack_dir = Path(pack_dir)
    try:
        staging = json.loads((pack_dir / "staging.json").read_text(encoding="utf-8"))
        m, digests = subst.verify_pack(pack_dir / "manifest.bin")
        required = (pack_dir / subst.REQUIRED_NAME).read_text(encoding="ascii").strip()
    except (OSError, ValueError, subst.SubstError) as e:
        sys.exit(f"the texture pack in {pack_dir} isn't usable ({e}): run tools/textures/build_pack.py, or stage --full")
    if m.build != build_name or staging.get("build") != build_name:
        sys.exit(f"the texture pack is for {m.build!r}, the install is {build_name!r}: build the pack again")
    if staging.get("manifest_sha256") != digests["manifest.bin"] or required != digests["manifest.bin"]:
        sys.exit("the texture pack's staging.json or required marker is from another pack: build the pack again")
    recorded = staging["files"]
    top = {name.lower(): f for f, name in files if "/" not in name}
    other = sorted(set(top) ^ set(recorded))
    if other:
        sys.exit(f"the data's files aren't the ones the texture pack was built from ({', '.join(other[:5])}): "
                 "build the pack again")
    with ThreadPoolExecutor(max_workers=6) as pool:
        digests_now = dict(zip(top, pool.map(file_sha256, top.values())))
    changed = sorted(k for k, f in top.items()
                     if f.stat().st_size != recorded[k]["size"] or digests_now[k] != recorded[k]["sha256"])
    if changed:
        sys.exit(f"{', '.join(changed[:5])} changed since the texture pack was built: build the pack again")
    leave = set(staging.get("streams", [])) | set(staging.get("video", []))
    out = [(f, name) for f, name in files if name.lower() not in leave]
    left_out = sum(top[k].stat().st_size for k in leave if k in top)
    if any(n.lower().startswith(TEXTURES_DIR + "/") or n.lower() == subst.REQUIRED_NAME for _, n in files):
        sys.exit(f"the game's data already has a {TEXTURES_DIR} folder or {subst.REQUIRED_NAME}")
    pack = [((pack_dir / n).resolve(strict=True), f"{TEXTURES_DIR}/{n}") for n, _ in m.containers]
    pack.append(((pack_dir / "manifest.bin").resolve(strict=True), f"{TEXTURES_DIR}/manifest.bin"))
    pack.append(((pack_dir / subst.REQUIRED_NAME).resolve(strict=True), subst.REQUIRED_NAME))
    out += pack
    total_of = lambda lst: sum(f.stat().st_size for f, _ in lst)  # noqa: E731
    return out, {"before": total_of(files), "after": total_of(out), "left_out": left_out, "pack": total_of(pack),
                 "textures": len(m.textures)}


def write_local(files, folder):
    folder = Path(folder).resolve()
    if not is_under(folder, (REPO / "work").resolve()) or folder.exists():
        sys.exit(f"--local takes a new folder under {REPO / 'work'}: {folder}")
    for f, name in files:
        dst = folder / paths.DATA_DIR_NAME / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
    print(f"wrote {len(files)} files to {folder / paths.DATA_DIR_NAME}")


def checked_dest(remote):
    return staging.checked_dest(remote, port_dest())


def remote_dir(vp):
    if not packs.VITA_DIR.fullmatch(vp or "") or not vp.startswith("ux0:"):
        sys.exit(f"the pack's vita.data {vp!r} is not a plain folder on ux0:")
    return checked_dest(f"{ux0()}/{vp[len('ux0:'):]}")


def vita_path(remote):
    return "ux0:" + remote[len(ux0()) + 1:]


def lock_path():
    return f"{vita.remote_base()}/locks/{LOCK_NAME}.lock"


def destinations(vita_data):
    data_remote = remote_dir(vita_data)
    if not data_remote.endswith("/Data"):
        sys.exit(f"the pack's vita.data {vita_data} doesn't end in /Data: the schemas go beside it")
    return data_remote, checked_dest(posixpath.dirname(data_remote) + "/typetrees")


def pack_vita_data():
    doc = json.loads((REPO / "radical" / "pack.json").read_text(encoding="utf-8"))
    v = doc.get("vita") or {}
    if not v.get("data"):
        sys.exit("radical/pack.json has no vita.data")
    return v["data"]


CONSOLE_PARTS = ("data", "schemas")
CONSOLE_OWNER = "mrb-radical scripts/vita/stage_data.py"
CONSOLE_PORT_DEST = "ux0:radical-data/mrb"


def console_destinations(vita_data):
    data = vita_data or ""
    if not packs.VITA_DIR.fullmatch(data) or not data.startswith(CONSOLE_PORT_DEST + "/") or ".." in data.split("/"):
        sys.exit(f"the pack's vita.data {data!r} is not a plain folder in {CONSOLE_PORT_DEST}/")
    if not data.endswith("/Data"):
        sys.exit(f"the pack's vita.data {data} doesn't end in /Data: the schemas go beside it")
    return data, posixpath.dirname(data) + "/typetrees"


def first_use_files(given, disabled):
    """(file, name in data) for Radical's first-use list (docs/run-harness.md#first-use-lists; tools/first_use_list.py)."""
    if disabled:
        return []
    table = Path(given) if given else DEFAULT_FIRST_USE
    if not table.is_file():
        if given:
            sys.exit(f"no first-use list at {table}")
        print(f"no first-use list at {table} (tools/first_use_list.py makes it): first uses load on visible frames")
        return []
    return [(table.resolve(strict=True), FIRST_USE_NAME)]


def console_args(a):
    out = ["--console", a.console, "--keep", str(a.keep)]
    if a.schemas:
        out += ["--schemas", str(Path(a.schemas).resolve())]
    if a.game:
        out += ["--game", str(Path(a.game).resolve())]
    out += ["--full"] if a.full else ["--texture-pack", str(Path(a.texture_pack).resolve())]
    if a.first_use:
        out += ["--first-use", str(Path(a.first_use).resolve())]
    if a.no_first_use:
        out.append("--no-first-use")
    for flag, on in (("--dry-run", a.dry_run), ("--probe", a.probe), ("--force", a.force)):
        if on:
            out.append(flag)
    return out


def console_main(a):
    if staging.inside_lock() or (a.dry_run and not a.probe):
        return False
    staging.locked_parts(a.console, __file__, console_args(a),
                         [a.only] if a.only else CONSOLE_PARTS, CONSOLE_OWNER)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--console", metavar="HOST", help="stage to a PS Vita console instead of the Vita host")
    ap.add_argument("--only", choices=CONSOLE_PARTS, help=argparse.SUPPRESS)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--game", help="Unity 6 player folder (default: MRB_PLAYER or work/build/player)")
    ap.add_argument("--schemas", help="Radical's type-tree schemas folder (default: <Radical>/work/typetrees)")
    ap.add_argument("--texture-pack", type=Path, default=TEXTURE_PACK,
                    help="texture substitution pack folder from tools/textures/build_pack.py")
    ap.add_argument("--first-use", type=Path,
                    help="Radical first-use list (default: radical/vita/radical-first-use.txt from tools/first_use_list.py)")
    ap.add_argument("--no-first-use", action="store_true", help="omit radical-first-use.txt from staged data")
    ap.add_argument("--full", action="store_true", help="stage full data without texture substitution pack")
    ap.add_argument("--local", type=Path, help="write staged data locally under work/")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep", type=int, default=KEEP)
    a = ap.parse_args(argv)
    if a.keep < 1:
        sys.exit("--keep must be at least 1")
    if a.only and not a.console:
        sys.exit("--only is for --console")
    if a.probe and not (a.console and a.dry_run):
        sys.exit("--probe is for --console --dry-run")
    if a.console and a.local:
        sys.exit("--local and --console don't go together")
    if a.console and not staging.inside_lock():
        staging.console_lock_env(a.console)

    vita_data = pack_vita_data()
    data_remote, schemas_remote = console_destinations(vita_data) if a.console else destinations(vita_data)
    game = Path(a.game).resolve(strict=True) if a.game else port_build.player()
    data_dir = game / paths.DATA_DIR_NAME
    build_name = build_stamp(data_dir)
    print(f"build identity: {build_name} ({game})")

    files = None if a.only == "schemas" else data_files(game, data_dir)
    mib = lambda n: f"{n / 2**20:.1f} MiB"  # noqa: E731
    if files is None:
        pass
    elif a.full:
        print(f"full data, no texture pack: {mib(sum(f.stat().st_size for f, _ in files))}")
    else:
        files, sizes = slim(files, a.texture_pack, build_name)
        print(f"slim data: {mib(sizes['after'])}, from {mib(sizes['before'])}: {mib(sizes['left_out'])} of stream "
              f"files left out, texture pack {mib(sizes['pack'])} ({sizes['textures']} textures) in")

    if files is not None:
        extras = first_use_files(a.first_use, a.no_first_use)
        if extras:
            if any(n.lower() == FIRST_USE_NAME for _, n in files):
                sys.exit(f"the game's data already has {FIRST_USE_NAME}")
            files.extend(extras)
            print(f"first-use list: {extras[0][0]} ({extras[0][0].stat().st_size / 1024:.1f} KiB)")

    if a.local:
        write_local(files, a.local)
        return 0

    schemas = Path(a.schemas) if a.schemas else RADICAL / "work" / "typetrees"
    schema_files = []
    for ver in SCHEMAS:
        f = schemas / f"{ver}.bin"
        if not f.is_file():
            sys.exit(f"no schema {f}: generate it with Radical's tools/typetrees/gen_schema.py {ver}")
        schema_files.append((f.resolve(strict=True), f.name))

    if a.console:
        if console_main(a):
            return 0
        parts = {"data": (files, data_remote), "schemas": (schema_files, schemas_remote)}
        selected = [parts[k] for k in CONSOLE_PARTS if k == a.only or not a.only]
        staging.console_stage(a.console, selected, owner=CONSOLE_OWNER, texture_pack=(TEXTURES_DIR, subst.REQUIRED_NAME),
                              dry_run=a.dry_run, probe=a.probe, force=a.force, keep=a.keep)
        return 0

    host = staging.Host(vita_host(), port_dest(), lock_path())
    host.stage((files, data_remote), (schema_files, schemas_remote), dry_run=a.dry_run, force=a.force, keep=a.keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
